"""Synthetic measurement and artifact tests. No connected application required."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from core.dimension_review import review, SCHEMA


class DimensionReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.key = {"member_id": "W01", "floor": "3F", "dimension": "width"}
        self.data = {"schema_version": SCHEMA, "revision": "R02", "tolerance_mm": 1,
                     "required_hosts": ["CAD", "SU", "Rhino"], "checks": [dict(self.key, target_mm=1270)],
                     "sources": []}
        for name, unit, value in (("AutoCAD", "mm", 1270), ("SketchUp", "in", 50), ("Rhino", "m", 1.27)):
            path = self.base / (name + ".csv")
            contents = f"{name},W01,3F,width,{unit},{value}".encode()
            path.write_bytes(contents)
            self.data["sources"].append({"host": name, "path": path.name, "revision": "R02",
                                         "unit": unit, "sha256": hashlib.sha256(contents).hexdigest(),
                                         "measurements": [dict(self.key, value=value)]})
        self.cad, self.su, self.rhino = self.data["sources"]

    def check(self):
        return review(self.data, self.base)

    def test_same_span_three_units_does_not_mutate(self):
        initial = copy.deepcopy(self.data)
        artifacts = {p.name: p.read_bytes() for p in self.base.iterdir()}
        report = self.check()
        self.assertTrue(report["ok"])
        self.assertFalse(report["native_geometry_verified"])
        self.assertEqual([item["value_mm"] for item in report["comparisons"][0]["observations"]], [1270]*3)
        self.assertEqual(initial, self.data)
        self.assertEqual(artifacts, {p.name: p.read_bytes() for p in self.base.iterdir()})
        json.dumps(report, allow_nan=False)

    def test_exact_tolerance_boundary_and_override(self):
        self.rhino["measurements"][0]["value"] = 1.271
        self.assertTrue(self.check()["passed"])
        self.data["checks"][0]["tolerance_mm"] = 0.999
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(report["comparisons"][0]["observations"][2]["delta_cad_mm"], 1)
        self.assertIn("Rhino", report["corrective_actions"][0])

    def test_agreement_cannot_override_design_target(self):
        self.data["checks"][0]["target_mm"] = 1300
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["blocks"]), 3)

    def test_two_models_within_target_still_differ_from_cad(self):
        self.cad["measurements"][0]["value"] = 1271
        self.rhino["measurements"][0]["value"] = 1.269
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(report["comparisons"][0]["observations"][2]["delta_cad_mm"], -2)

    def test_matching_member_other_floor_or_other_dimension_does_not_count(self):
        self.rhino["measurements"][0]["floor"] = "4F"
        self.su["measurements"][0]["dimension"] = "height"
        report = self.check()
        self.assertEqual(len(report["blocks"]), 2)
        self.assertEqual(sum("未列入" in item for item in report["warnings"]), 2)
        self.assertFalse(report["comparisons"][0]["passed"])

    def test_missing_cad_and_unverified_sources(self):
        self.data["sources"].remove(self.cad)
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(report["comparisons"][0]["observations"][1]["status"], "NO_CAD_BASELINE")
        self.data["sources"].clear()
        self.assertEqual(len(self.check()["blocks"]), 3)

    def test_changed_version_hash_or_missing_file(self):
        self.su["revision"] = "R01"
        (self.base / self.cad["path"]).write_bytes(b"changed")
        (self.base / self.rhino["path"]).unlink()
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["blocks"]), 3)
        self.assertTrue(all(not row["verified"] for row in report["sources"]))

    def test_one_file_reused_across_hosts_cannot_pass(self):
        self.su.update(path=self.cad["path"], sha256=self.cad["sha256"])
        self.assertFalse(self.check()["ok"])

    def test_malformed_inputs_rejected(self):
        for row, key, invalid in (
            (self.data,"checks",[]), (self.data,"required_hosts",["CAD"]),
            (self.data,"required_hosts",["CAD","SU","SketchUp"]), (self.data,"tolerance_mm",-1),
            (self.data,"tolerance_mm",float("inf")), (self.data,"checks",[self.key]*2),
            (self.cad,"measurements",self.cad["measurements"]*2), (self.cad,"unit","cm"),
            (self.su["measurements"][0],"value",True), (self.su["measurements"][0],"value",float("nan")),
        ):
            with self.subTest(key=key, value=invalid):
                previous = row[key]
                row[key] = invalid
                with self.assertRaises(ValueError):
                    self.check()
                row[key] = previous

    def test_remote_and_traversal_paths_rejected(self):
        for name in (r"\\server\share\cad.dwg", "../outside.csv", "https://example.org/a",
                     "file://example.org/b", str(self.base.parent / "external.csv")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.cad["path"] = name
                self.check()

    def test_no_target_can_compare_with_cad(self):
        del self.data["checks"][0]["target_mm"]
        self.assertTrue(self.check()["ok"])
        self.su["measurements"][0]["value"] = 51
        self.assertFalse(self.check()["ok"])

    def export(self, source):
        contents = {k:source[k] for k in ("host", "unit", "revision")}
        contents["measurements"] = source.pop("measurements")
        source["path"] = source["host"] + ".json"
        self.save(source, json.dumps(contents))
        return contents

    def save(self, source, text):
        payload = text.encode("utf-8-sig")
        (self.base / source["path"]).write_bytes(payload)
        source["sha256"] = hashlib.sha256(payload).hexdigest()

    def test_direct_json_uses_authenticated_bytes_for_actual_values(self):
        for source in self.data["sources"]:
            content = self.export(source)
        report = self.check()
        self.assertTrue(report["ok"])
        self.assertTrue(all(item["mode"] == "verified_json" for item in report["sources"]))
        self.assertEqual(report["warnings"], [])
        content["measurements"][0]["value"] = 1.275
        self.save(self.rhino, json.dumps(content))
        report = self.check()
        self.assertFalse(report["ok"])
        self.assertEqual(report["comparisons"][0]["observations"][2]["delta_cad_mm"], 5)

    def test_bad_json_metadata_or_nested_duplicate_fields_block(self):
        content = self.export(self.cad)
        text = json.dumps(content)
        for candidate in (
            json.dumps(dict(content,host="SU")),
            json.dumps(dict(content,revision="R01")),
            json.dumps(dict(content,unit="m")),
            json.dumps(dict(content,extra="wrong")),
            text.replace('"value":', '"value":0,"value":'),
            text.replace('"host":', '"host":"AutoCAD","host":'),
            text[:-3],
        ):
            self.save(self.cad, candidate)
            with self.subTest(payload=candidate):
                report = self.check()
                self.assertFalse(report["ok"])
                self.assertFalse(report["sources"][0]["verified"])
                self.assertIsNone(report["comparisons"][0]["observations"][0]["value_mm"])

    def test_mixed_json_and_inline_cannot_read_changed_export(self):
        self.export(self.su)
        result = self.check()
        self.assertTrue(result["passed"])
        self.assertEqual(result["sources"][0]["mode"], "inline")
        (self.base/self.su["path"]).write_bytes(b"broken")
        report = self.check()
        self.assertIn("摘要不符", report["blocks"][0])
        self.assertFalse(report["passed"])

    def test_json_only_no_network_or_non_json_fallback(self):
        self.export(self.cad)
        for filename in ("cad.csv", "https://example.org/cad.json", "../cad.json"):
            self.cad["path"] = filename
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                self.check()


if __name__ == "__main__":
    unittest.main()
