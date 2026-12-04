"""Real loopback HTTP integration tests; no ComfyUI or model downloads required."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest import mock


_MODULE_PATH = Path(__file__).resolve().parents[1] / "extensions" / "providers.py"
_SPEC = importlib.util.spec_from_file_location("archjia_test_providers", _MODULE_PATH)
providers = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(providers)


@contextmanager
def comfy_server(mode="normal"):
    events = []
    prompt_id = "fake-prompt-001"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, status, value, headers=None):
            data = json.dumps(value).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            events.append(("GET", self.path, None))
            if mode == "redirect":
                return self.respond(302, {"message": "moved"}, {"Location": "https://example.com/"})
            if self.path == "/system_stats":
                if mode == "wrong_service":
                    return self.respond(200, {"message": "not ComfyUI"})
                return self.respond(200, {"system": {"os": "test"}, "devices": [{"name": "fake CPU"}]})
            if self.path == "/history/" + prompt_id:
                if mode == "pending":
                    return self.respond(200, {})
                execution = {"status_str": "error" if mode == "failed" else "success", "completed": True}
                return self.respond(200, {prompt_id: {"status": execution, "outputs": {
                    "9": {"images": [{"filename": "test.png", "subfolder": "", "type": "output"}],
                          "external_url": "https://example.com/do-not-download.png"}}}})
            return self.respond(404, {"error": "not found"})

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            events.append(("POST", self.path, data))
            if mode == "drop_after_submit":
                # The remote side accepted the request before the response was lost.
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
            if mode == "reject":
                return self.respond(400, {"error": "invalid_prompt", "node_errors": {"1": "missing model"}})
            if mode == "missing_prompt_id":
                return self.respond(200, {"unexpected": True})
            return self.respond(200, {"prompt_id": prompt_id, "number": 1, "node_errors": {}})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", events, prompt_id
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.context = {"root": self.root}
        self.workflow = self.root / "workflow.json"
        self.workflow.write_text(json.dumps({
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "user-owned-model.safetensors"}},
            "9": {"class_type": "SaveImage", "inputs": {"images": ["1", 0], "filename_prefix": "Archjia"}},
        }), encoding="utf-8")

    def tearDown(self):
        self.temporary.cleanup()

    def submit(self, url):
        return providers.call("archjia_comfy_submit", {
            "workflow_path": str(self.workflow), "confirmed": True, "comfy_url": url, "timeout": 2,
        }, self.context)

    def test_submission_and_history_are_real_http_and_metadata_only(self):
        source_hash = hashlib.sha256(self.workflow.read_bytes()).hexdigest()
        with comfy_server() as (url, events, prompt_id):
            submitted = self.submit(url)
            self.assertTrue(submitted["ok"])
            self.assertEqual(submitted["status"], "SUBMITTED")
            self.assertEqual(submitted["prompt_id"], prompt_id)
            record = json.loads(Path(submitted["job_file"]).read_text(encoding="utf-8"))
            self.assertEqual(record["workflow_sha256"], source_hash)
            self.assertEqual(events[0][0:2], ("POST", "/prompt"))
            self.assertEqual(events[0][2]["prompt"]["9"]["class_type"], "SaveImage")
            history = providers.call("archjia_comfy_history", {"job_id": submitted["job_id"]}, self.context)
            self.assertTrue(history["ok"])
            self.assertEqual(history["status"], "COMPLETED")
            self.assertFalse(history["downloaded_outputs"])
            self.assertEqual(history["output_metadata"]["9"]["images"][0]["filename"], "test.png")
            self.assertTrue(Path(history["history_file"]).is_file())
            self.assertEqual([event[:2] for event in events], [("POST", "/prompt"), ("GET", "/history/" + prompt_id)])
        self.assertFalse(list(self.root.rglob("*.png")))
        self.assertEqual(hashlib.sha256(self.workflow.read_bytes()).hexdigest(), source_hash)

    def test_lost_response_is_persisted_as_unknown_and_never_retried(self):
        with comfy_server("drop_after_submit") as (url, events, _):
            result = self.submit(url)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "SUBMISSION_UNKNOWN")
            self.assertFalse(result["automatic_retry"])
            self.assertEqual(len([x for x in events if x[0] == "POST"]), 1)
            saved = json.loads(Path(result["job_file"]).read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "SUBMISSION_UNKNOWN")
            self.assertNotIn("prompt_id", saved)

    def test_missing_prompt_id_is_unknown_not_fake_success(self):
        with comfy_server("missing_prompt_id") as (url, events, _):
            result = self.submit(url)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "SUBMISSION_UNKNOWN")
            self.assertEqual(len(events), 1)

    def test_unknown_submission_stays_unknown_if_record_update_fails(self):
        write_json = providers._write_json

        def full_disk_for_unknown(path, value):
            if value.get("status") == "SUBMISSION_UNKNOWN":
                raise OSError("disk full")
            return write_json(path, value)

        with comfy_server("drop_after_submit") as (url, events, _):
            with mock.patch.object(providers, "_write_json", side_effect=full_disk_for_unknown):
                result = self.submit(url)
            self.assertEqual(result["status"], "SUBMISSION_UNKNOWN")
            self.assertEqual(result["recording_error"], "disk full")
            self.assertFalse(result["automatic_retry"])
            self.assertEqual(len(events), 1)

    def test_recording_failure_after_submission_preserves_prompt_id(self):
        write_json = providers._write_json

        def full_disk_after_submission(path, value):
            if value.get("status") == "SUBMITTED":
                raise OSError("disk full")
            return write_json(path, value)

        with comfy_server() as (url, events, prompt_id):
            with mock.patch.object(providers, "_write_json", side_effect=full_disk_after_submission):
                result = self.submit(url)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "SUBMITTED_RECORDING_FAILED")
            self.assertEqual(result["prompt_id"], prompt_id)
            self.assertFalse(result["automatic_retry"])
            self.assertEqual(len(events), 1)

    def test_http_rejection_keeps_remote_node_error_without_retry(self):
        with comfy_server("reject") as (url, events, _):
            result = self.submit(url)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "REJECTED")
            self.assertEqual(result["error"]["response"]["node_errors"], {"1": "missing model"})
            self.assertEqual(len(events), 1)

    def test_ui_graph_and_envelope_are_rejected_before_http(self):
        with comfy_server() as (url, events, _):
            for graph in ({"nodes": [], "links": []}, {"prompt": {"1": {"class_type": "SaveImage", "inputs": {}}}}, {}):
                with self.subTest(graph=graph):
                    self.workflow.write_text(json.dumps(graph), encoding="utf-8")
                    result = self.submit(url)
                    self.assertFalse(result["ok"])
            self.assertEqual(events, [])
            self.assertFalse((self.root / "jobs").exists())

    def test_authorization_is_required_before_submission(self):
        with comfy_server() as (url, events, _):
            result = providers.call("archjia_comfy_submit", {
                "workflow_path": str(self.workflow), "confirmed": False, "comfy_url": url,
            }, self.context)
            self.assertEqual(result["status"], "CONFIRMATION_REQUIRED")
            self.assertEqual(events, [])

    def test_external_hosts_credentials_paths_and_bad_ports_are_rejected(self):
        for url in ("https://example.com", "http://192.168.1.2:8188", "ftp://127.0.0.1:8188",
                    "http://user:password@127.0.0.1:8188", "http://127.0.0.1:8188/other",
                    "http://127.0.0.1:8188?url=https://example.com", "http://127.0.0.1:99999", "http://127.0.0.1:0"):
            with self.subTest(url=url):
                result = self.submit(url)
                self.assertFalse(result["ok"])
                self.assertIn(result["status"], ("LOOPBACK_REQUIRED", "INVALID_URL"))
        self.assertFalse((self.root / "jobs").exists())

    def test_redirect_is_never_followed(self):
        with comfy_server("redirect") as (url, events, prompt_id):
            result = providers.call("archjia_comfy_history", {"prompt_id": prompt_id, "comfy_url": url}, self.context)
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"]["http_status"], 302)
            self.assertEqual([event[:2] for event in events], [("GET", "/history/" + prompt_id)])

    def test_empty_history_does_not_claim_job_completed_or_queued(self):
        with comfy_server("pending") as (url, _, prompt_id):
            result = providers.call("archjia_comfy_history", {"prompt_id": prompt_id, "comfy_url": url}, self.context)
            self.assertTrue(result["ok"])
            self.assertEqual(result["status"], "PENDING_OR_UNKNOWN")
            self.assertEqual(result["output_metadata"], {})

    def test_failure_history_reports_failure(self):
        with comfy_server("failed") as (url, _, prompt_id):
            result = providers.call("archjia_comfy_history", {"prompt_id": prompt_id, "comfy_url": url}, self.context)
            self.assertEqual(result["status"], "FAILED")

    def test_job_server_and_prompt_binding_are_checked_before_request(self):
        with comfy_server() as (url, events, _):
            job = self.submit(url)
            changed_server = providers.call("archjia_comfy_history", {
                "job_id": job["job_id"], "comfy_url": "http://127.0.0.1:1",
            }, self.context)
            self.assertEqual(changed_server["status"], "SERVER_MISMATCH")
            changed_id = providers.call("archjia_comfy_history", {
                "job_id": job["job_id"], "prompt_id": "different-prompt",
            }, self.context)
            self.assertEqual(changed_id["status"], "JOB_MISMATCH")
            self.assertEqual(len(events), 1)
        result = providers.call("archjia_comfy_history", {"job_id": "../outside"}, self.context)
        self.assertEqual(result["status"], "INVALID_ARGUMENT")

    def test_missing_ifc_dependency_is_actionable_and_never_ready(self):
        ifc_path = self.root / "dummy.ifc"
        ifc_path.write_text("ISO-10303-21; END-ISO-10303-21;", encoding="utf-8")
        original = providers.importlib.import_module

        def missing(name, *args, **kwargs):
            if name == "ifcopenshell":
                raise ModuleNotFoundError("No module named 'ifcopenshell'", name="ifcopenshell")
            return original(name, *args, **kwargs)

        with mock.patch.object(providers.importlib, "import_module", side_effect=missing):
            result = providers.call("archjia_ifc_inspect", {"path": str(ifc_path)}, self.context)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "DEPENDENCY_MISSING")
            self.assertIn("installation", result["error"])
            with comfy_server() as (url, _, _):
                status = providers.call("archjia_provider_status", {"comfy_url": url}, self.context)
                self.assertTrue(status["providers"]["comfyui"]["available"])
                self.assertFalse(status["providers"]["ifcopenshell"]["available"])
                self.assertEqual(status["providers"]["ifcopenshell"]["status"], "DEPENDENCY_MISSING")

    def test_other_local_service_is_not_reported_as_comfyui(self):
        with comfy_server("wrong_service") as (url, _, _):
            status = providers.call("archjia_provider_status", {"comfy_url": url}, self.context)
            self.assertFalse(status["providers"]["comfyui"]["available"])
            self.assertEqual(status["providers"]["comfyui"]["status"], "UNAVAILABLE")

    def test_optional_real_ifc_inspection_is_read_only(self):
        try:
            import ifcopenshell
            import ifcopenshell.guid
        except ImportError:
            self.skipTest("Optional IfcOpenShell is not installed; missing-dependency behavior is tested separately.")
        model = ifcopenshell.file(schema="IFC4")
        project = model.create_entity("IfcProject", GlobalId=ifcopenshell.guid.new(), Name="Test Project")
        metre = model.create_entity("IfcSIUnit", UnitType="LENGTHUNIT", Name="METRE", Prefix="MILLI")
        project.UnitsInContext = model.create_entity("IfcUnitAssignment", Units=[metre])
        storey = model.create_entity("IfcBuildingStorey", GlobalId=ifcopenshell.guid.new(), Name="Ground")
        space = model.create_entity("IfcSpace", GlobalId=ifcopenshell.guid.new(), Name="Room 101")
        model.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=project, RelatedObjects=[storey])
        model.create_entity("IfcRelAggregates", GlobalId=ifcopenshell.guid.new(), RelatingObject=storey, RelatedObjects=[space])
        wall = model.create_entity("IfcWall", GlobalId=ifcopenshell.guid.new(), Name="Wall A")
        model.create_entity("IfcRelContainedInSpatialStructure", GlobalId=ifcopenshell.guid.new(), RelatedElements=[wall], RelatingStructure=storey)
        prop = model.create_entity("IfcPropertySingleValue", Name="FireRating", NominalValue=model.create_entity("IfcLabel", "EI60"))
        pset = model.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="Pset_WallCommon", HasProperties=[prop])
        model.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[wall], RelatingPropertyDefinition=pset)
        path = self.root / "sample.ifc"
        model.write(str(path))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        result = providers.call("archjia_ifc_inspect", {"path": str(path), "guids": [wall.GlobalId]}, self.context)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["read_only"])
        self.assertEqual(result["element_type_counts"], {"IfcWall": 1})
        self.assertEqual(result["spatial_tree"][0]["children"][0]["children"][0]["name"], "Room 101")
        self.assertEqual(result["requested_elements"][0]["property_sets"]["Pset_WallCommon"]["FireRating"], "EI60")
        self.assertEqual(result["length_unit_to_meters"], 0.001)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
