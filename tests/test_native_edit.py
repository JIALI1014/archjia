"""Pure geometry invariants and fake-bridge workflow tests; no host mutation."""
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import tempfile
import types
import unittest


SPEC = importlib.util.spec_from_file_location("native_edit_under_test", Path(__file__).resolve().parents[1] / "extensions/native_edit.py")
native_edit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(native_edit)


def solid(identifier, volume, maximum):
    return {"id": identifier, "type": "Group", "name": str(identifier), "manifold": True,
            "volume_mm3": volume, "geometry_sha256": hashlib.sha256(str(identifier).encode()).hexdigest(),
            "bounds_mm": {"min": [0.0, 0.0, 0.0], "max": maximum}}


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.runs = 0
        self.pid = 12345
        self.key = "a" * 64
        self.scene = {"path": "", "title": "", "modified": False, "top_level_entity_count": 3,
                      "camera": {"eye_mm": [1, 2, 3], "perspective": True, "fov_degrees": 35},
                      "scenes": [], "selected_scene": None, "selection_count": 0}
        self.transport_error = None
        self.omit_native_receipt = False
        self.native_error = None
        self.receipt_change = None
        self.after_key = None
        self.active_edit_count = 0

    def application_client(self, app):
        assert app == "sketchup"
        return types.SimpleNamespace(call=self.native_read)

    def native_read(self, action, params):
        assert action == "get_document_info" and params == {}
        self.calls.append((action, params))
        scene = self.current_scene()
        return {"ok": True, "result": {
            "process_id": self.pid, "document_key": self.after_key if self.runs and self.after_key else self.key,
            "model_guid": "guid", "model_path": "", "model_title": "",
            "active_edit_path_count": self.active_edit_count, "geometry_export_ready": self.active_edit_count == 0,
            "modified": scene["modified"], "top_level_entity_count": scene["top_level_entity_count"]}}

    def current_scene(self):
        result = copy.deepcopy(self.scene)
        if self.runs and not self.native_error:
            result.update(modified=True, top_level_entity_count=result["top_level_entity_count"] + 1)
        return result

    def __call__(self, tool, params):
        self.calls.append((tool, copy.deepcopy(params)))
        if tool == "sketchup_bridge_status":
            return {"structuredContent": {"ok": True, "result": {"process_id": self.pid}}}
        if tool == "sketchup_get_scene_info":
            return {"ok": True, "result": self.current_scene()}
        if tool != "sketchup_run_modeling_script":
            raise AssertionError(tool)
        self.runs += 1
        script = Path(params["script_path"])
        assert hashlib.sha256(script.read_bytes()).hexdigest() == params["sha256"]
        assert params["confirmed"] is True
        request = json.loads((script.parent / "request.json").read_text(encoding="utf-8"))
        arguments = request["arguments"]
        native_before = {"process_id": self.pid, "document_key": self.key, "object_count": 3,
                         "modified": False, "scene_count": 0, "camera": {"eye": [1, 2, 3]}}
        after_scene = self.current_scene()
        native_after = {**copy.deepcopy(native_before), "modified": after_scene["modified"],
                        "object_count": after_scene["top_level_entity_count"]}
        native = {"schema": "archjia-native-edit/1", "tool": request["tool"], "job_id": request["job_id"],
                  "request_sha256": request["request_sha256"], "ok": not bool(self.native_error),
                  "committed": not bool(self.native_error), "aborted": bool(self.native_error),
                  "before": native_before, "after": native_after}
        if request["tool"] == native_edit.BOOLEAN:
            inputs = [solid(arguments["target_id"], 1000.0, [10, 10, 10]), solid(arguments["other_id"], 2000.0, [20, 10, 10])]
            native.update(originals_before=inputs, originals_after=copy.deepcopy(inputs), originals_preserved=True)
            volume = {"union": 2500.0, "subtract": 400.0, "intersect": 500.0}[arguments["operation"]]
            native["result"] = solid(999, volume, [25, 10, 10])
        else:
            expected = request["expected_geometry"]
            native["result"] = solid(999, expected["volume_mm3"], [1, 1, 1])
            native["result"]["bounds_mm"] = expected["bounds_mm"]
        if self.native_error:
            native["error"] = self.native_error
        if self.receipt_change:
            self.receipt_change(native)
        if not self.omit_native_receipt:
            Path(request["native_receipt"]).write_text(json.dumps(native), encoding="utf-8")
        if self.transport_error:
            raise self.transport_error
        return {"ok": True, "result": {"script_path": str(script), "sha256": params["sha256"]}}


class NativeEditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="archjia-native-edit-test-")
        self.root = Path(self.temporary.name)
        self.fake = FakeBridge()
        self.context = {"root": self.root, "upstream": self.fake, "call_upstream": self.fake}
        self.boolean = {"job_id": "boolean-test-001", "confirmed": True, "operation": "subtract", "target_id": 100, "other_id": 200}
        self.profile = {"job_id": "profile-test-001", "confirmed": True, "profile": "fillet", "name": "Profile box",
                        "position_mm": [10, 20, 30], "dimensions_mm": [100, 80, 50], "corner_mm": 10}

    def tearDown(self):
        self.temporary.cleanup()

    def call_boolean(self, **changes):
        return native_edit.call(native_edit.BOOLEAN, {**self.boolean, **changes}, self.context)

    def call_profile(self, **changes):
        return native_edit.call(native_edit.PROFILE_BOX, {**self.profile, **changes}, self.context)

    def test_boolean_success_preserves_inputs_and_returns_new_entity(self):
        result = self.call_boolean()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fake.runs, 1)
        self.assertEqual(result["result"]["id"], 999)
        self.assertEqual(result["native_receipt"]["originals_before"], result["native_receipt"]["originals_after"])
        self.assertEqual(result["after"]["scene"]["top_level_entity_count"], 4)
        self.assertTrue((Path(result["job_path"]) / "dispatch-started.json").is_file())

    def test_profile_success_checks_native_volume_and_bounds(self):
        result = self.call_profile()
        self.assertTrue(result["ok"], result)
        bounds = result["result"]["bounds_mm"]
        self.assertEqual(bounds, {"min": [10, 20, 30], "max": [110, 100, 80]})
        self.assertLess(result["result"]["volume_mm3"], 100 * 80 * 50)

    def test_successful_job_is_cached_without_upstream_calls_or_replay(self):
        first = self.call_boolean()
        count = len(self.fake.calls)
        second = self.call_boolean()
        self.assertTrue(first["ok"] and second["ok"])
        self.assertTrue(second["cached"])
        self.assertFalse(second["live_verification"])
        self.assertEqual(len(self.fake.calls), count)
        self.assertEqual(self.fake.runs, 1)

    def test_same_job_different_arguments_is_conflict_without_replay(self):
        self.assertTrue(self.call_boolean()["ok"])
        count = len(self.fake.calls)
        second = self.call_boolean(operation="union")
        self.assertEqual(second["code"], "E_JOB_CONFLICT")
        self.assertEqual(len(self.fake.calls), count)

    def test_timeout_is_not_replayed_even_if_native_receipt_exists(self):
        self.fake.transport_error = TimeoutError("write may already have committed")
        first = self.call_boolean()
        self.assertEqual(first["code"], "E_EXECUTION_UNKNOWN")
        second = self.call_boolean()
        self.assertFalse(second["ok"])
        self.assertTrue(second["cached"])
        self.assertEqual(self.fake.runs, 1)

    def test_false_success_from_sketchup_load_is_rejected(self):
        self.fake.omit_native_receipt = True
        result = self.call_boolean()
        self.assertEqual(result["code"], "E_NATIVE_RECEIPT_MISSING")
        self.assertFalse(result["ok"])
        self.assertEqual(self.fake.runs, 1)
        self.assertFalse(self.call_boolean()["ok"])
        self.assertEqual(self.fake.runs, 1)

    def test_abort_receipt_is_failure_with_preserved_count(self):
        self.fake.native_error = "Input is non-manifold; operation aborted"
        result = self.call_boolean()
        self.assertEqual(result["code"], "E_NATIVE")
        self.assertTrue(result["native_receipt"]["aborted"])
        self.assertEqual(result["before"]["scene"], result["after"]["scene"])

    def test_receipt_identity_fingerprint_and_source_preservation_checks(self):
        changes = [
            ("E_RECEIPT", lambda r: r.update(job_id="wrong-job")),
            ("E_RESULT", lambda r: r["result"].update(manifold=False)),
            ("E_ORIGINALS_CHANGED", lambda r: r["originals_after"][0].update(geometry_sha256="b"*64)),
            ("E_RESULT", lambda r: r["result"].update(id=100)),
            ("E_GEOMETRY", lambda r: r["result"].update(volume_mm3=1500.0)),
        ]
        for index, (code, change) in enumerate(changes):
            with self.subTest(code=code, index=index):
                self.fake = FakeBridge()
                self.fake.receipt_change = change
                self.context.update(upstream=self.fake, call_upstream=self.fake)
                result = self.call_boolean(job_id="receipt-test-" + str(index))
                self.assertEqual(result["code"], code, result)

    def test_document_change_after_write_is_reported_without_retry(self):
        self.fake.after_key = "b" * 64
        result = self.call_boolean()
        self.assertEqual(result["code"], "E_BINDING_CHANGED")
        self.assertEqual(self.fake.runs, 1)

    def test_pid_document_and_active_edit_preflight(self):
        for change in ({"expected_process_id": 8}, {"expected_document_key": "b"*64}):
            with self.subTest(change=change):
                result = self.call_boolean(**change)
                self.assertEqual(result["code"], "E_BINDING")
        self.fake.active_edit_count = 1
        self.assertEqual(self.call_boolean()["code"], "E_EDIT_CONTEXT")
        self.assertEqual(self.fake.runs, 0)

    def test_invalid_or_destructive_requests_do_not_reach_bridge(self):
        cases = [{"confirmed": 1}, {"preserve_inputs": False}, {"target_id": 200},
                 {"target_id": True}, {"operation": "slice"}, {"job_id": "../../outside"}, {"edge_ids": [3]}]
        for change in cases:
            with self.subTest(change=change):
                self.assertFalse(self.call_boolean(**change)["ok"])
        self.assertFalse(self.call_profile(object_id=9)["ok"])
        self.assertFalse(self.call_profile(dimensions_mm=[0, 80, 50])["ok"])
        self.assertFalse(self.call_profile(corner_mm=float("nan"))["ok"])
        self.assertFalse(self.call_profile(position_mm=[False, 0, 0])["ok"])
        self.assertFalse(self.call_profile(segments_per_corner=True)["ok"])
        self.assertEqual(self.fake.calls, [])

    def test_profile_native_wrong_geometry_is_rejected(self):
        self.fake.receipt_change = lambda r: r["result"]["bounds_mm"]["max"].__setitem__(0, 200.0)
        self.assertEqual(self.call_profile()["code"], "E_GEOMETRY")

    def test_generated_ruby_contract_protects_originals_and_document(self):
        result = self.call_boolean()
        script = (Path(result["job_path"]) / "edit.rb").read_text(encoding="utf-8")
        self.assertTrue(script.startswith("# Generated by ArchJIA\n"))
        for contract in ("duplicate.make_unique", "other_copy.subtract(target_copy)", "model.entities.include?(entity)",
                         "entity.definition.respond_to?(:manifold?)", "entity.manifold?", "model.abort_operation", "model.commit_operation",
                         "sources[0].parent == sources[1].parent", "$archjia_native_edit_jobs", "native_claim",
                         "document_key.call == spec.fetch('binding').fetch('document_key')", "receipt['originals_before'] == receipt['originals_after']"):
            self.assertIn(contract, script)
        self.assertNotIn("sources.each { |source| source.erase!", script)
        self.assertNotIn("model.save", script)
        self.assertNotIn("view.camera =", script)
        self.assertIn("Copyright (c) 2026 Alexander Zinin", script)


class ProfileGeometryTests(unittest.TestCase):
    def test_chamfer_area_bounds_and_convexity(self):
        for width, depth, radius in ((100, 80, 10), (20, 40, 3), (1000, 2000, 150)):
            points = native_edit.profile_polygon(width, depth, radius, "chamfer")
            self.assertEqual(len(points), 8)
            self.assertAlmostEqual(native_edit.polygon_area(points), width * depth - 2 * radius**2)
            self.assertEqual(min(x for x, y in points), 0)
            self.assertEqual(max(x for x, y in points), width)
            self.assertEqual(min(y for x, y in points), 0)
            self.assertEqual(max(y for x, y in points), depth)
            self.check_polygon(points)

    def check_polygon(self, points):
        self.assertEqual(len(points), len(set(points)))
        for i, a in enumerate(points):
            b, c = points[(i+1) % len(points)], points[(i+2) % len(points)]
            self.assertGreaterEqual(math.dist(a, b), native_edit.MIN_EDGE_MM)
            cross = (b[0]-a[0])*(c[1]-b[1])-(b[1]-a[1])*(c[0]-b[0])
            self.assertGreaterEqual(cross, -1e-7)

    def test_fillet_converges_to_analytic_rounded_rectangle_from_inside(self):
        width, depth, radius = 100, 80, 10
        true_area = width * depth - (4-math.pi) * radius**2
        areas = []
        for segments in (2, 4, 8, 16, 32):
            points = native_edit.profile_polygon(width, depth, radius, "fillet", segments)
            self.assertEqual(len(points), 4 * (segments + 1))
            self.check_polygon(points)
            area = native_edit.polygon_area(points)
            self.assertLess(area, true_area)
            areas.append(area)
        self.assertEqual(areas, sorted(areas))
        self.assertLess(true_area-areas[-1], 1.0)

    def test_unsupported_tiny_degenerate_and_unbounded_profiles_are_refused(self):
        cases = [(100, 80, 40, "fillet", 8), (100, 80, 0, "chamfer", 8),
                 (100, 80, 0.01, "fillet", 32), (100, 80, 10, "freeform", 8),
                 (float("inf"), 80, 10, "fillet", 8), (100, 80, 10, "fillet", 100)]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(native_edit.NativeEditError):
                native_edit.profile_polygon(*case)

    def test_boolean_volume_bounds_catch_reversed_difference(self):
        native_edit._check_boolean_volume("subtract", 1000, 2000, 400)
        with self.assertRaises(native_edit.NativeEditError):
            native_edit._check_boolean_volume("subtract", 1000, 2000, 1400)
        with self.assertRaises(native_edit.NativeEditError):
            native_edit._check_boolean_volume("intersect", 1000, 2000, 1200)
        with self.assertRaises(native_edit.NativeEditError):
            native_edit._check_boolean_volume("union", 1000, 2000, 1500)


if __name__ == "__main__":
    unittest.main()
