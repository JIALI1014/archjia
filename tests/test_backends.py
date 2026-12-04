"""Real isolated SDK tests plus loopback fake MCP/Speckle services.

No commercial host, real remote account, simulator engine or model download is
used. The HTTP fakes exercise the actual installed Speckle Python SDK.
"""
from __future__ import annotations
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("archjia_backends_test", ROOT / "extensions/backends.py")
backend = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backend)


@contextmanager
def fake_mcp_http(sse=False):
    events = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            events.append({"message": message, "session": self.headers.get("Mcp-Session-Id")})
            method = message["method"]
            if "id" not in message:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if method == "initialize":
                result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake-mcp", "version": "1"}}
            elif method == "tools/list":
                result = {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}
            else:
                result = {"content": [], "structuredContent": message["params"]["arguments"], "isError": False}
            value = json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode("utf-8")
            if sse:
                value = b"event: message\ndata: " + value + b"\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if sse else "application/json")
            self.send_header("Content-Length", str(len(value)))
            self.send_header("Mcp-Session-Id", "test-session")
            self.end_headers()
            self.wfile.write(value)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/mcp", events
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@contextmanager
def fake_speckle(mode="normal"):
    events, objects = [], {}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, value, status=200, content_type="application/json"):
            data = json.dumps(value).encode() if content_type == "application/json" else value
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            events.append({"path": self.path, "method": "GET"})
            if self.path.startswith("/objects/"):
                identifier = self.path.split("/")[-2]
                return self.respond(objects[identifier])
            return self.respond({"error": "not found"}, 404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            event = {"path": self.path, "method": "POST", "has_authorization": bool(self.headers.get("Authorization"))}
            events.append(event)
            if self.path == "/graphql":
                request = json.loads(body)
                query = "".join(request["query"].split())
                event["query"] = query
                if "data:version" in query and "mutation" not in query:
                    return self.respond({"data": {"data": {"data": "2.31.14"}}})
                if "activeUser" in query:
                    user = None if mode == "no_profile" else {"id": "local-user", "name": "Local Test", "email": "local@example.invalid"}
                    return self.respond({"data": {"data": user}})
                if "serverInfo" in query:
                    return self.respond({"data": {"data": {"name": "Loopback Test Server", "version": "2.31.14", "scopes": [], "authStrategies": []}}})
                if "versionMutations" in query and "data:create(" in query:
                    event["variables"] = request.get("variables")
                    if mode == "version_fail":
                        return self.respond({"errors": [{"message": "temporary server failure"}]}, 503)
                    identifier = request["variables"]["input"]["objectId"]
                    version = {"id": "version-001", "referencedObject": identifier, "message": "test", "sourceApplication": "ArchJIA",
                               "createdAt": "2026-11-17T00:00:00Z", "previewUrl": "", "authorUser": None}
                    return self.respond({"data": {"data": {"data": version}}})
                return self.respond({"errors": [{"message": "Unexpected test query"}]}, 400)
            if self.path.startswith("/api/diff/"):
                ids = json.loads(parse_qs(body.decode())["objects"][0])
                return self.respond({identifier: False for identifier in ids})
            if self.path.startswith("/objects/"):
                if mode == "upload_fail":
                    return self.respond({"error": "temporary upload failure"}, 503)
                envelope = ("Content-Type: " + self.headers["Content-Type"] + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + body
                message = BytesParser(policy=policy.default).parsebytes(envelope)
                for part in message.iter_parts():
                    for item in json.loads(gzip.decompress(part.get_payload(decode=True))):
                        objects[item["id"]] = item
                return self.respond([], 201)
            if self.path.startswith("/api/getobjects/"):
                return self.respond(b"", content_type="text/plain")
            return self.respond({"error": "not found"}, 404)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", events, objects
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="archjia-backend-test-")
        self.root = Path(self.temp.name)
        self.context = {"root": self.root}
        self.source = self.root / "input.json"
        self.payload = {"project": {"id": "semantic-project-1", "name": "Model A"}, "walls": [{"id": "wall-1", "length": 5}]}
        self.source.write_text(json.dumps(self.payload), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def call(self, name, params=None):
        return backend.call(name, params or {}, self.context)

    def config(self, provider, settings):
        path = self.root / "backends.json"
        path.write_text(json.dumps({"mcp_providers": {provider: settings}}), encoding="utf-8")
        return str(path)

    def test_real_honeybee_model_analysis_and_engine_input_exports(self):
        created = self.call("archjia_honeybee_create_model", {"rooms": [{"identifier": "Office", "width": 5, "depth": 4, "height": 3}], "window_ratio": 0.3, "confirmed": True})
        self.assertTrue(created["ok"], created)
        path = Path(created["model_path"])
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        hbjson = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("energy", hbjson["properties"])
        self.assertIn("radiance", hbjson["properties"])
        for value in created["exports"].values():
            output = Path(value["path"])
            self.assertTrue(output.is_file())
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), value["sha256"])
        self.assertIn("polygon", Path(created["exports"]["scene.rad"]["path"]).read_text())
        analyzed = self.call("archjia_honeybee_analyze", {"model_path": str(path), "solar": {"latitude": 39.1, "longitude": 117.2, "time_zone": 8, "month": 6, "day": 21, "hours": [9, 12, 15]}})
        self.assertTrue(analyzed["ok"], analyzed)
        self.assertEqual(analyzed["issues"], [])
        self.assertAlmostEqual(analyzed["metrics"]["floor_area_m2"], 20)
        self.assertAlmostEqual(analyzed["metrics"]["volume_m3"], 60)
        self.assertAlmostEqual(analyzed["metrics"]["exterior_aperture_area_m2"], 16.2)
        self.assertGreater(analyzed["metrics"]["opaque_envelope_ua_w_k"], 0)
        self.assertGreater(analyzed["solar_positions"][1]["altitude_deg"], 70)
        self.assertFalse(analyzed["annual_energy_simulated"])
        self.assertFalse(analyzed["radiance_illuminance_simulated"])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_honeybee_invalid_geometry_and_missing_confirmation_do_not_create_jobs(self):
        for params in ({"rooms": [{"width": -1, "depth": 4, "height": 3}], "confirmed": True},
                       {"rooms": [{"width": 5, "depth": 4, "height": 3}], "confirmed": False}):
            result = self.call("archjia_honeybee_create_model", params)
            self.assertFalse(result["ok"])
        self.assertFalse((self.root / "jobs").exists())

    def test_real_speckle_local_roundtrip_preserves_semantic_ids_and_diff(self):
        before = self.source.read_bytes()
        serialized = self.call("archjia_speckle_serialize", {"input_path": str(self.source), "confirmed": True})
        self.assertTrue(serialized["ok"], serialized)
        data = json.loads(Path(serialized["output_path"]).read_text(encoding="utf-8"))
        self.assertEqual(data["data"], self.payload)
        self.assertEqual(data["id"], serialized["object_id"])
        right = self.root / "revised.json"
        revised = json.loads(json.dumps(self.payload))
        revised["project"]["name"] = "Model B"
        right.write_text(json.dumps(revised), encoding="utf-8")
        diff = self.call("archjia_speckle_diff", {"left_path": serialized["output_path"], "right_path": str(right)})
        self.assertTrue(diff["ok"], diff)
        self.assertEqual(diff["change_count"], 1)
        self.assertEqual(diff["changes"][0]["path"], "/project/name")
        self.assertEqual(diff["changes"][0]["before"], "Model A")
        self.assertEqual(self.source.read_bytes(), before)

    def test_speckle_remote_missing_credentials_is_auth_required(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("ARCHJIA_TEST_CREDENTIAL", None)
            for tool, extras in (("archjia_speckle_connect", {}), ("archjia_speckle_send", {"confirmed": True, "project_id": "test", "input_path": str(self.source)})):
                result = self.call(tool, {"server": "https://example.invalid", "token_env": "ARCHJIA_TEST_CREDENTIAL", **extras})
                self.assertEqual(result["status"], "AUTH_REQUIRED")

    def test_real_sdk_authenticated_send_version_receive_over_loopback_fake(self):
        secret = "fake-speckle-test-token-do-not-echo"
        with fake_speckle() as (server, events, objects), mock.patch.dict(os.environ, {"ARCHJIA_TEST_CREDENTIAL": secret}):
            common = {"server": server, "token_env": "ARCHJIA_TEST_CREDENTIAL"}
            connected = self.call("archjia_speckle_connect", common)
            self.assertTrue(connected["ok"], connected)
            self.assertEqual(connected["user_id"], "local-user")
            sent = self.call("archjia_speckle_send", {**common, "project_id": "project-1", "model_id": "model-1", "input_path": str(self.source), "confirmed": True})
            self.assertTrue(sent["ok"], sent)
            self.assertEqual(sent["status"], "VERSION_CREATED")
            self.assertEqual(sent["version_id"], "version-001")
            self.assertIn(sent["object_id"], objects)
            versions = [event for event in events if "versionMutations" in event.get("query", "") and "data:create(" in event.get("query", "")]
            self.assertEqual(len(versions), 1)
            self.assertEqual(versions[0]["variables"]["input"]["objectId"], sent["object_id"])
            received = self.call("archjia_speckle_receive", {**common, "project_id": "project-1", "object_id": sent["object_id"], "confirmed": True})
            self.assertTrue(received["ok"], received)
            data = json.loads(Path(received["output_path"]).read_text(encoding="utf-8"))
            self.assertEqual(data["data"], self.payload)
            self.assertNotIn(secret, json.dumps([connected, sent, received]))
        for path in self.root.rglob("*.json"):
            self.assertNotIn(secret, path.read_text(encoding="utf-8"))

    def test_sdk_upload_failure_is_not_retried_and_is_unknown(self):
        with fake_speckle("upload_fail") as (server, events, _), mock.patch.dict(os.environ, {"ARCHJIA_TEST_CREDENTIAL": "local-test-token"}):
            result = self.call("archjia_speckle_send", {"server": server, "token_env": "ARCHJIA_TEST_CREDENTIAL", "project_id": "project-1", "input_path": str(self.source), "confirmed": True})
            self.assertFalse(result["ok"], result)
            self.assertEqual(result["status"], "REMOTE_WRITE_OUTCOME_UNKNOWN")
            self.assertFalse(result["automatic_retry"])
            self.assertEqual(len([event for event in events if event["path"] == "/objects/project-1"]), 1)

    def test_sdk_version_failure_is_not_retried_and_preserves_sent_object(self):
        with fake_speckle("version_fail") as (server, events, objects), mock.patch.dict(os.environ, {"ARCHJIA_TEST_CREDENTIAL": "local-test-token"}):
            result = self.call("archjia_speckle_send", {"server": server, "token_env": "ARCHJIA_TEST_CREDENTIAL", "project_id": "project-1", "model_id": "model-1", "input_path": str(self.source), "confirmed": True})
            self.assertEqual(result["status"], "REMOTE_WRITE_OUTCOME_UNKNOWN", result)
            self.assertIn(result["object_id"], objects)
            versions = [event for event in events if "versionMutations" in event.get("query", "")]
            self.assertEqual(len(versions), 1)

    def test_known_environment_credentials_are_not_serialized_as_model_data(self):
        secret = "test-secret-not-for-model-data"
        self.source.write_text(json.dumps({"accidental_credential": secret}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"SPECKLE_TOKEN": secret}):
            result = self.call("archjia_speckle_serialize", {"input_path": str(self.source), "confirmed": True})
        self.assertEqual(result["status"], "CREDENTIAL_IN_PAYLOAD")
        self.assertNotIn(secret, json.dumps(result))
        self.assertFalse((self.root / "jobs").exists())

    def test_bundle_only_object_is_explicitly_unsupported(self):
        result = self.call("archjia_speckle_receive", {"server": "https://example.invalid", "project_id": "test", "object_id": "bundle.test", "confirmed": True})
        self.assertEqual(result["status"], "UNSUPPORTED_REMOTE_FORMAT")

    def test_profile_without_auth_evidence_is_not_reported_authenticated(self):
        with fake_speckle("no_profile") as (server, _, _), mock.patch.dict(os.environ, {"ARCHJIA_TEST_CREDENTIAL": "local-test-token"}):
            result = self.call("archjia_speckle_connect", {"server": server, "token_env": "ARCHJIA_TEST_CREDENTIAL"})
            self.assertEqual(result["status"], "AUTH_SCOPE_REQUIRED")

    def test_mcp_streamable_http_and_sse_handshake_and_one_call(self):
        for sse in (False, True):
            with self.subTest(sse=sse), fake_mcp_http(sse) as (url, events):
                config = self.config("test", {"transport": "http", "url": url, "timeout": 3})
                discovered = self.call("archjia_mcp_backend_discover", {"provider": "test", "config_path": config})
                self.assertTrue(discovered["ok"], discovered)
                self.assertFalse(discovered["native_document_ready"])
                self.assertEqual(discovered["tools"][0]["name"], "echo")
                called = self.call("archjia_mcp_backend_call", {"provider": "test", "config_path": config, "tool": "echo", "arguments": {"value": 42}, "confirmed": True})
                self.assertTrue(called["ok"], called)
                self.assertEqual(called["result"]["structuredContent"], {"value": 42})
                calls = [event for event in events if event["message"]["method"] == "tools/call"]
                self.assertEqual(len(calls), 1)
                self.assertEqual(calls[0]["session"], "test-session")

    def test_mcp_stdio_real_handshake_and_catalog(self):
        script = self.root / "fake_mcp.py"
        script.write_text('''import json,sys\nfor line in sys.stdin:\n m=json.loads(line)\n if 'id' not in m:continue\n if m['method']=='initialize':r={'protocolVersion':'2025-06-18','serverInfo':{'name':'stdio-fake','version':'1'},'capabilities':{}}\n elif m['method']=='tools/list':r={'tools':[{'name':'echo','inputSchema':{'type':'object'}}]}\n else:r={'content':[],'structuredContent':m['params']['arguments'],'isError':False}\n print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r}),flush=True)\n''', encoding="utf-8")
        config = self.config("test", {"transport": "stdio", "command": sys.executable, "args": ["-B", str(script)], "timeout": 3})
        result = self.call("archjia_mcp_backend_call", {"provider": "test", "config_path": config, "tool": "echo", "arguments": {"local": True}, "confirmed": True})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["result"]["structuredContent"], {"local": True})

    def test_mcp_timeout_records_unknown_outcome_without_replay(self):
        script = self.root / "slow_mcp.py"
        calls = self.root / "calls.log"
        script.write_text('''import json,sys,time\nfrom pathlib import Path\nfor line in sys.stdin:\n m=json.loads(line)\n if 'id' not in m:continue\n if m['method']=='initialize':r={'protocolVersion':'2025-06-18','serverInfo':{'name':'slow','version':'1'},'capabilities':{}}\n elif m['method']=='tools/list':r={'tools':[{'name':'slow','inputSchema':{'type':'object'}}]}\n else:\n  with Path(sys.argv[1]).open('a') as f:f.write('called\\n')\n  time.sleep(2)\n  r={'content':[],'isError':False}\n print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r}),flush=True)\n''', encoding="utf-8")
        config = self.config("test", {"transport": "stdio", "command": sys.executable, "args": ["-B", str(script), str(calls)], "timeout": 1})
        result = self.call("archjia_mcp_backend_call", {"provider": "test", "config_path": config, "tool": "slow", "confirmed": True})
        self.assertEqual(result["status"], "CALL_OUTCOME_UNKNOWN", result)
        self.assertFalse(result["error"]["automatic_retry"])
        self.assertEqual(calls.read_text().splitlines(), ["called"])

    def test_mcp_unknown_tool_never_reaches_remote_call(self):
        with fake_mcp_http() as (url, events):
            config = self.config("test", {"transport": "http", "url": url})
            result = self.call("archjia_mcp_backend_call", {"provider": "test", "config_path": config, "tool": "absent", "confirmed": True})
            self.assertEqual(result["status"], "UNKNOWN_REMOTE_TOOL")
            self.assertFalse(any(event["message"]["method"] == "tools/call" for event in events))

    def test_rhino7_blocks_rhinoai_before_starting_any_process(self):
        config = self.config("rhinoai", {"transport": "stdio", "command": "must-never-start", "args": [], "requires_rhino_major": 8})
        with mock.patch.object(backend, "_rhino_installations", return_value=[{"major": 7, "executable": "existing-rhino7"}]), mock.patch.object(backend.subprocess, "Popen") as process:
            result = backend._execute("archjia_mcp_backend_discover", {"provider": "rhinoai", "config_path": config}, self.root)
            self.assertEqual(result["status"], "HOST_VERSION_UNSUPPORTED")
            process.assert_not_called()

    def test_mcp_external_http_endpoint_and_unconfirmed_calls_are_refused(self):
        config = self.config("test", {"transport": "http", "url": "https://example.invalid/mcp"})
        result = self.call("archjia_mcp_backend_discover", {"provider": "test", "config_path": config})
        self.assertEqual(result["status"], "INVALID_ENDPOINT")
        result = self.call("archjia_mcp_backend_call", {"provider": "test", "config_path": config, "tool": "echo", "confirmed": False})
        self.assertEqual(result["status"], "CONFIRMATION_REQUIRED")

    def test_dependency_inventory_is_real_and_no_engine_is_claimed_simulated(self):
        result = self.call("archjia_backend_status")
        self.assertTrue(result["ok"], result)
        for name in ("honeybee-core", "honeybee-energy", "honeybee-radiance", "specklepy"):
            self.assertEqual(result["libraries"][name]["status"], "IMPORT_VERIFIED")
        self.assertFalse(result["rhinoai"]["connected"])
        self.assertFalse(result["grasshopper_mcp"]["connected"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
