"""Offline layout geometry/constraint/export checks; no native host calls."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from extensions import layout, model_sync
from core import plans


def request(count=4):
    return dict(model_id="house", width_mm=10000, depth_mm=12000, corridor_width_mm=1200, max_candidates=5, seed=12,
                rooms=[dict(id="room-" + str(i), name="Room " + str(i), min_area_m2=12, target_area_m2=22,
                            min_width_mm=2000, min_depth_mm=2200) for i in range(count)])


class LayoutTests(unittest.TestCase):
    def test_multiple_valid_scored_layouts(self):
        result = layout.generate(request())
        self.assertTrue(result["ok"], result)
        self.assertGreaterEqual(len(result["candidates"]), 3)
        scores = [c["score"] for c in result["candidates"]]
        self.assertEqual(scores, sorted(scores))
        for candidate in result["candidates"]:
            self.assertTrue(layout.validate_candidate(result["constraints"], candidate))

    def test_deterministic_for_same_seed(self):
        self.assertEqual(layout.generate(request()), layout.generate(request()))

    def test_single_room_edge_corridor(self):
        result = layout.generate(request(1))
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(layout.validate_candidate(result["constraints"], c) for c in result["candidates"]))

    def test_minimum_area_infeasible_is_explicit(self):
        data = request()
        for room in data["rooms"]:
            room["min_area_m2"] = room["target_area_m2"] = 40
        result = layout.generate(data)
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "INFEASIBLE_AREA")
        self.assertEqual(result["candidates"], [])

    def test_no_solution_family_is_not_global_infeasibility_claim(self):
        data = request(2)
        for room in data["rooms"]:
            room["min_width_mm"] = room["min_depth_mm"] = 7000
        result = layout.generate(data)
        self.assertEqual(result["code"], "NO_SOLUTION_IN_V1_FAMILY")
        self.assertIn("not proof", result["error"])
        self.assertGreater(result["search_trials"], 0)

    def test_maximum_areas_respected(self):
        data = request(4)
        for room in data["rooms"]:
            room["max_area_m2"] = 31
        result = layout.generate(data)
        self.assertTrue(result["ok"], result)
        self.assertTrue(all(r["area_m2"] <= 31.000001 for c in result["candidates"] for r in c["rooms"]))

    def test_invalid_dimensions_corridor_and_duplicate_ids(self):
        for modify in (lambda d: d.update(width_mm=float("nan")), lambda d: d.update(corridor_width_mm=10000),
                       lambda d: d["rooms"][0].update(id=d["rooms"][1]["id"]), lambda d: d["rooms"][0].update(min_width_mm=True)):
            data = request(); modify(data)
            with self.assertRaises(layout.LayoutError):
                layout.generate(data)

    def test_detects_overlapping_tampered_candidate(self):
        result = layout.generate(request())
        bad = copy.deepcopy(result["candidates"][0])
        bad["rooms"][1].update(x_mm=bad["rooms"][0]["x_mm"], y_mm=bad["rooms"][0]["y_mm"])
        self.assertFalse(layout.validate_candidate(result["constraints"], bad))

    def test_boxes_export_matches_sync_schema_and_origin(self):
        data = request(); data["origin_mm"] = [100, 200, 300]
        result = layout.generate(data)
        source = layout.boxes(result["constraints"], result["candidates"][0], "house-c1")
        normalized = model_sync.validate_source(source)
        self.assertEqual(len(normalized["elements"]), 5)
        self.assertTrue(all(e["origin_mm"][2] == 300 for e in normalized["elements"]))

    def test_building_model_geometry_agrees_with_native_plan_and_semantic_boxes(self):
        # Independent invariants span three formats: building polygons, semantic
        # boxes and the new plan validator. No legacy runtime is imported.
        data = request(); data["origin_mm"] = [-375, 1250, 4200]
        result = layout.generate(data)
        constraints = result["constraints"]
        def area(points):
            return abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(points,points[1:]+points[:1]))) / 2
        for candidate in result["candidates"]:
            source = layout.building_model(constraints, candidate, "house-c1")
            boxes = model_sync.validate_source(layout.boxes(constraints,candidate,"house-c1"))
            boxes = {entry["source_id"]:entry for entry in boxes["elements"]}
            self.assertEqual("mm",source["units"])
            level = source["storeys"][0]
            self.assertEqual(4200,level["z_mm"])
            self.assertEqual([],level["walls"])
            self.assertTrue(source["unresolved"])
            boundary = source["site"]["boundary"]
            self.assertEqual(boundary,level["slabs"][0]["polygon"])
            xmin,xmax = min(p[0] for p in boundary),max(p[0] for p in boundary)
            ymin,ymax = min(p[1] for p in boundary),max(p[1] for p in boundary)
            self.assertAlmostEqual(10000*12000,area(boundary))
            plan = plans.template("Layout export invariant")
            rects=[]
            for space in level["spaces"]:
                polygon = space["polygon"]
                self.assertEqual(4,len(polygon))
                self.assertTrue(all(xmin<=x<=xmax and ymin<=y<=ymax for x,y in polygon))
                x0,x1 = min(p[0] for p in polygon),max(p[0] for p in polygon)
                y0,y1 = min(p[1] for p in polygon),max(p[1] for p in polygon)
                self.assertAlmostEqual((x1-x0)*(y1-y0),area(polygon))
                for a,b,c,d in rects:
                    overlap=max(0,min(x1,c)-max(x0,a))*max(0,min(y1,d)-max(y0,b))
                    self.assertAlmostEqual(0,overlap)
                rects.append((x0,y0,x1,y1))
                native_box=boxes[space["id"]]
                self.assertEqual([x0,y0,4200],native_box["origin_mm"])
                self.assertEqual([x1-x0,y1-y0],native_box["size_mm"][:2])
                plan["entities"].append({"id":space["id"],"type":"polyline","closed":True,"points_mm":polygon})
                if space["usage"]=="room":
                    self.assertGreaterEqual(area(polygon)/1e6,12-1e-8)
                    self.assertEqual(constraints["room_height_mm"],native_box["size_mm"][2])
                else:
                    self.assertEqual("circulation",space["usage"])
            self.assertAlmostEqual(area(boundary),sum(area(s["polygon"]) for s in level["spaces"]))
            self.assertTrue(plans.validate(plan)["ready_to_draw"])

    def test_tool_exports_sources_without_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "request.json"
            path.write_text(json.dumps(request()), encoding="utf-8")
            result = layout.call(layout.NAME, {"request_path": str(path)}, {"root": root})
            self.assertTrue(result["ok"], result)
            for candidate in result["candidates"]:
                self.assertTrue(Path(candidate["source_path"]).is_file())
                model_sync.validate_source(json.loads(Path(candidate["source_path"]).read_text()))
                self.assertTrue(Path(candidate["building_model_path"]).is_file())
                self.assertTrue(Path(candidate["preview_svg_path"]).is_file())
                self.assertEqual(ET.fromstring(Path(candidate["preview_svg_path"]).read_text(encoding="utf-8")).tag, "{http://www.w3.org/2000/svg}svg")
            self.assertTrue(Path(result["result_path"]).is_file())

    def test_varied_rectangles_keep_all_hard_constraints(self):
        for width in (8000, 10000, 14000):
            for depth in (9000, 15000):
                data = request(3); data.update(width_mm=width, depth_mm=depth)
                result = layout.generate(data)
                self.assertTrue(result["ok"], result)
                self.assertTrue(all(layout.validate_candidate(result["constraints"], c) for c in result["candidates"]))

    def test_svg_contains_chinese_labels_area_and_outline_dimensions(self):
        data = request(2); data["rooms"][0]["name"] = "卧室甲"
        result = layout.generate(data)
        svg = layout.plan_svg(result["constraints"], result["candidates"][0])
        node = ET.fromstring(svg)
        words = " ".join(node.itertext())
        for expected in ("卧室甲", "m²", "10000 mm", "12000 mm", "非墙体", "概念设计"):
            self.assertIn(expected, words)

    def test_svg_escapes_room_text_and_never_emits_executable_nodes(self):
        data = request(2)
        attack = '</text><script onload="bad()">中文 & "quoted"</script>'
        data["rooms"][0]["name"] = attack
        result = layout.generate(data)
        svg = layout.plan_svg(result["constraints"], result["candidates"][0])
        node = ET.fromstring(svg)
        self.assertIn(attack, " ".join(node.itertext()))
        self.assertIn("&lt;/text&gt;", svg)
        self.assertIn("&amp;", svg)
        self.assertIn("&quot;", svg)
        self.assertEqual({n.tag.split("}")[-1] for n in node.iter()} - {"svg", "title", "desc", "rect", "g", "text", "line"}, set())
        self.assertFalse(any("onload" in n.attrib for n in node.iter()))


if __name__ == "__main__":
    unittest.main()
