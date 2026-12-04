"""Unit checks use a fake bridge and never start or control SketchUp."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zlib


MODULE = Path(__file__).resolve().parents[1] / "extensions" / "capture.py"
spec = importlib.util.spec_from_file_location("capture_under_test", MODULE)
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)


def png(width, height):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = (b"\x00" + b"\x11\x22\x33" * width) * height
    return capture.PNG_SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class FakeBridge:
    def __init__(self):
        self.calls = []
        self.pid = 12345
        self.after_pid = None
        self.scene = {"path": "", "title": "", "modified": False, "top_level_entity_count": 1,
                      "top_level_entity_types": {"ComponentInstance": 1}, "scenes": [],
                      "selected_scene": None, "camera": {"eye_mm": [1.0, 2.0, 3.0], "perspective": True}}
        self.post_change = None
        self.transport_error = None
        self.native_restore = True
        self.native_camera_mismatch = False
        self.image_bad = False
        self.race_output = False
        self.runs = 0

    def __call__(self, tool, params):
        self.calls.append((tool, copy.deepcopy(params)))
        if tool == "sketchup_bridge_status":
            pid = self.after_pid if self.runs and self.after_pid else self.pid
            return {"structuredContent": {"ok": True, "result": {"process_id": pid}}}
        if tool == "sketchup_get_scene_info":
            state = copy.deepcopy(self.scene)
            if self.runs and self.post_change:
                state.update(self.post_change)
            return {"ok": True, "result": state}
        if tool != "sketchup_run_modeling_script":
            raise AssertionError("Unexpected upstream tool " + tool)
        self.runs += 1
        script = Path(params["script_path"])
        assert params["sha256"] == hashlib.sha256(script.read_bytes()).hexdigest()
        assert params["confirmed"] is True
        request = json.loads((script.parent / "request.json").read_text(encoding="utf-8"))
        native_state = {"process_id": self.pid, "document_object_id": 900, "modified": False,
                        "object_count": 1, "scene_count": 0, "selected_page_id": None, "camera": {"eye": [1, 2, 3]}}
        native = {"ok": True, "process_id": self.pid, "before": native_state, "after": copy.deepcopy(native_state),
                  "camera_restored": self.native_restore, "selected_page_restored": True}
        if self.native_camera_mismatch:
            native["after"]["camera"] = {"eye": [9, 9, 9]}
        Path(request["native_receipt"]).write_text(json.dumps(native), encoding="utf-8")
        Path(request["stage_image"]).write_bytes(b"not png" if self.image_bad else png(request["width"], request["height"]))
        if self.race_output:
            Path(request["output_path"]).write_bytes(b"existing file from someone else")
        if self.transport_error:
            raise self.transport_error
        return {"ok": True, "result": {"script_path": str(script), "sha256": params["sha256"]}}


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="archjia-capture-test-")
        self.root = Path(self.temp.name)
        self.fake = FakeBridge()
        self.context = {"root": self.root, "upstream": None, "call_upstream": self.fake}
        self.params = {"confirmed": True, "output_path": str(self.root / "output.png"), "width": 320, "height": 321}

    def tearDown(self):
        self.temp.cleanup()

    def run_capture(self, **changes):
        return capture.call(capture.NAME, {**self.params, **changes}, self.context)

    def test_schema_requires_confirmation(self):
        schema = capture.tools()[0]["inputSchema"]
        self.assertIn("confirmed", schema["required"])
        self.assertEqual(schema["properties"]["confirmed"], {"const": True, "description": "Records the user's request to create this image."})

    def test_invalid_requests_do_not_call_bridge(self):
        for change in ({"confirmed": False}, {"confirmed": 1}, {"width": True}, {"height": 4097},
                       {"view": "rear"}, {"output_path": "relative.png"}, {"output_path": str(self.root / "out.jpg")},
                       {"expected_process_id": False}, {"extra": 1}):
            with self.subTest(change=change):
                self.assertFalse(self.run_capture(**change)["ok"])
        self.assertEqual(self.fake.calls, [])

    def test_existing_output_is_preserved(self):
        Path(self.params["output_path"]).write_bytes(b"precious")
        result = self.run_capture()
        self.assertEqual(result["code"], "E_OUTPUT_EXISTS")
        self.assertEqual(Path(self.params["output_path"]).read_bytes(), b"precious")
        self.assertEqual(self.fake.runs, 0)

    def test_expected_pid_blocks_before_dispatch(self):
        result = self.run_capture(expected_process_id=999)
        self.assertEqual(result["code"], "E_BINDING")
        self.assertEqual(self.fake.runs, 0)

    def test_success_archives_and_validates_png(self):
        result = self.run_capture(view="front", expected_process_id=self.fake.pid)
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.fake.runs, 1)
        self.assertEqual(result["image"]["width"], 320)
        self.assertEqual(result["image"]["height"], 321)
        job = Path(result["job_path"])
        self.assertEqual(job.parent, self.root / "jobs" / "capture")
        self.assertEqual((job / "capture.png").read_bytes(), Path(self.params["output_path"]).read_bytes())
        self.assertEqual(json.loads((job / "receipt.json").read_text(encoding="utf-8"))["execution_state"], "succeeded")
        self.assertEqual(self.fake.scene["modified"], False)

    def test_pid_change_is_reported_without_replay(self):
        self.fake.after_pid = 777
        result = self.run_capture()
        self.assertEqual(result["code"], "E_BINDING_CHANGED")
        self.assertEqual(self.fake.runs, 1)
        self.assertFalse(Path(self.params["output_path"]).exists())

    def test_model_changes_are_reported(self):
        for key, value in (("modified", True), ("top_level_entity_count", 2), ("selected_scene", "New Scene"),
                           ("camera", {"eye_mm": [9, 9, 9]})):
            with self.subTest(key=key):
                self.fake = FakeBridge()
                self.context["call_upstream"] = self.fake
                self.fake.post_change = {key: value}
                result = self.run_capture()
                self.assertEqual(result["code"], "E_SCENE_CHANGED")
                self.assertEqual(self.fake.runs, 1)

    def test_timeout_does_not_replay_even_if_native_file_exists(self):
        self.fake.transport_error = TimeoutError("timed out; outcome unknown")
        result = self.run_capture()
        self.assertEqual(result["code"], "E_EXECUTION_UNKNOWN")
        self.assertEqual(result["execution_state"], "unknown")
        self.assertFalse(result["retry_safe"])
        self.assertEqual(self.fake.runs, 1)
        self.assertFalse(Path(self.params["output_path"]).exists())

    def test_bad_png_is_not_published(self):
        self.fake.image_bad = True
        result = self.run_capture()
        self.assertEqual(result["code"], "E_PNG")
        self.assertFalse(Path(self.params["output_path"]).exists())

    def test_native_restore_failure_is_reported(self):
        self.fake.native_restore = False
        result = self.run_capture()
        self.assertEqual(result["code"], "E_RESTORE")
        self.assertFalse(Path(self.params["output_path"]).exists())

    def test_native_camera_values_are_verified_independently_of_success_flags(self):
        # Regression: an aliased View#camera can contain the temporary view even
        # when transport succeeds. Never trust only camera_restored: true.
        self.fake.native_camera_mismatch = True
        result = self.run_capture(view="front")
        self.assertEqual(result["code"], "E_NATIVE_CHANGED")
        self.assertFalse(Path(self.params["output_path"]).exists())

    def test_output_collision_after_preflight_is_never_overwritten(self):
        self.fake.race_output = True
        result = self.run_capture()
        self.assertFalse(result["ok"])
        self.assertEqual(Path(self.params["output_path"]).read_bytes(), b"existing file from someone else")

    def test_png_checks_dimensions_and_chunk_integrity(self):
        path = self.root / "test.png"
        path.write_bytes(png(320, 321))
        with self.assertRaises(capture.CaptureError):
            capture._png_info(path, 321, 320)
        damaged = bytearray(path.read_bytes())
        damaged[29] ^= 1
        path.write_bytes(damaged)
        with self.assertRaises(capture.CaptureError):
            capture._png_info(path, 320, 321)

    def test_generated_ruby_uses_no_geometry_scene_or_save_commands(self):
        result = self.run_capture(view="axon")
        ruby = (Path(result["job_path"]) / "capture.rb").read_text(encoding="utf-8")
        self.assertTrue(ruby.startswith("# Generated by ArchJIA\n"))
        self.assertIn("ensure", ruby)
        self.assertIn("view.camera = saved_camera", ruby)
        self.assertIn("view.write_image", ruby)
        self.assertIn("Sketchup::Camera.new", ruby)
        for command in (".add_face", ".add_group", "pages.add", "model.save", "model.export", "Sketchup.send_action"):
            self.assertNotIn(command, ruby)

    def test_unicode_quote_and_interpolation_path_is_only_json_data(self):
        path = self.root / "中文'#{danger}.png"
        result = self.run_capture(output_path=str(path))
        self.assertTrue(result["ok"], result)
        ruby = (Path(result["job_path"]) / "capture.rb").read_text(encoding="utf-8")
        self.assertIn("spec = JSON.parse('", ruby)
        self.assertIn("\\'#{danger}", ruby)

    def test_camera_restore_contract_uses_value_snapshot_not_bound_reference(self):
        spec = {"view": "front"}
        ruby = capture._render_ruby(spec)
        # These assertions specifically exclude the reference-aliasing bug found
        # in live SU2025. Native restoration still requires a real host test.
        self.assertNotRegex(ruby, r"saved_camera\s*=\s*view\.camera")
        self.assertIn("saved_camera = camera_from_state.call(before.fetch('camera'))", ruby)
        self.assertIn("Geom::Point3d.new(state.fetch('eye'))", ruby)
        self.assertIn("Geom::Point3d.new(state.fetch('target'))", ruby)
        self.assertIn("Geom::Vector3d.new(state.fetch('up'))", ruby)
        self.assertIn("restored.aspect_ratio = state.fetch('aspect_ratio')", ruby)
        self.assertIn("restored.fov = state.fetch('fov')", ruby)
        self.assertIn("restored.height = state.fetch('height')", ruby)
        self.assertIn("if state['is_2d']", ruby)
        self.assertIn("view.camera = saved_camera if camera_changed", ruby)
        # Reconstruction and exact-value verification must finish before View changes.
        self.assertLess(ruby.index("saved_camera = camera_from_state.call"), ruby.index("camera_changed = true"))


if __name__ == "__main__":
    unittest.main()
