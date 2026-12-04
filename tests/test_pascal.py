"""Pascal protocol/isolation tests; real writes use a disposable PASCAL_HOME."""
from __future__ import annotations
from contextlib import contextmanager
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("archjia_pascal_test", ROOT / "extensions/pascal.py")
pascal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pascal)

FAKE_SERVER = r'''
import json,os,sys,time
from pathlib import Path
log=Path(os.environ['FAKE_LOG']);mode=os.environ.get('FAKE_MODE','normal');count=0;pending=None
catalog=[
 {'name':'get_scene','inputSchema':{'type':'object'},'annotations':{'readOnlyHint':True,'openWorldHint':False}},
 {'name':'add_wall','inputSchema':{'type':'object'},'annotations':{'readOnlyHint':False,'openWorldHint':False}},
 {'name':'get_project_status','inputSchema':{'type':'object'},'annotations':{'readOnlyHint':False,'destructiveHint':True,'openWorldHint':False}},
 {'name':'view_assets','inputSchema':{'type':'object'},'annotations':{'readOnlyHint':True,'openWorldHint':False}},
 {'name':'analyze_room_photo','inputSchema':{'type':'object'},'annotations':{'readOnlyHint':True,'openWorldHint':True}}]
def emit(value):print(json.dumps(value),flush=True)
for line in sys.stdin:
 m=json.loads(line)
 with log.open('a',encoding='utf8') as h:h.write(json.dumps(m)+'\n')
 if m.get('id')=='reverse-sampling' and 'error' in m:
  emit({'jsonrpc':'2.0','id':pending,'result':{'content':[],'structuredContent':{'count':count,'reverse_request_rejected':True}}});continue
 if 'id' not in m:continue
 method=m.get('method')
 if method=='initialize':
  version=[] if mode=='bad_init' else '2025-11-25'
  emit({'jsonrpc':'2.0','id':m['id'],'result':{'protocolVersion':version,'capabilities':{'tools':{}},'serverInfo':{'name':'fake-pascal','version':'1'}}});continue
 if method=='tools/list':
  if mode=='pages':result={'tools':catalog[2:]} if m.get('params',{}).get('cursor') else {'tools':catalog[:2],'nextCursor':'next'}
  else:result={'tools':catalog}
  emit({'jsonrpc':'2.0','id':m['id'],'result':result});continue
 if method=='tools/call':
  tool=m['params']['name']
  if tool in ('add_wall','get_project_status'):count+=1
  if mode=='timeout':time.sleep(0.8)
  if mode=='closed':sys.exit(0)
  if mode=='rpc_error':emit({'jsonrpc':'2.0','id':m['id'],'error':{'code':-32602,'message':'invalid input'}});continue
  if mode=='bad_json':print('not JSON',flush=True);continue
  if mode=='reverse':pending=m['id'];emit({'jsonrpc':'2.0','id':'reverse-sampling','method':'sampling/createMessage','params':{'messages':[]}});continue
  emit({'jsonrpc':'2.0','id':999999,'result':{'wrong':'must ignore'}})
  emit({'jsonrpc':'2.0','method':'notifications/message','params':{'level':'info','data':'test'}})
  emit({'jsonrpc':'2.0','id':m['id'],'result':{'content':[],'structuredContent':{'count':count},'isError':mode=='tool_error'}})
'''


class PascalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="archjia-pascal-test-")
        self.root = Path(self.temp.name)
        self.script = self.root / "fake.py"
        self.script.write_text(FAKE_SERVER, encoding="utf-8")
        self.log = self.root / "requests.jsonl"
        self.context = {"root": self.root, "persistent_session": True}

    def tearDown(self):
        pascal.close_sessions(self.root)
        self.temp.cleanup()

    def events(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.is_file() else []

    @contextmanager
    def fake(self, mode="normal", timeout=None, initialize=True):
        env = {**os.environ, "FAKE_LOG": str(self.log), "FAKE_MODE": mode}
        command = [sys.executable, "-B", str(self.script)]
        with mock.patch.object(pascal, "_config", return_value=(command, env)):
            if timeout is None:
                if initialize:
                    self.start()
                yield
            else:
                actual = pascal.Session
                with mock.patch.object(pascal, "Session", side_effect=lambda *args: actual(*args, timeout=timeout)):
                    if initialize:
                        self.start()
                    yield

    def start(self):
        result = pascal.call("archjia_pascal_tools", {"reset_active_scene": True, "confirmed": True}, self.context)
        self.assertTrue(result["ok"], result)
        return result

    def call(self, tool="get_scene", arguments=None, **flags):
        return pascal.call("archjia_pascal_call", {"tool": tool, "arguments": arguments or {}, **flags}, self.context)

    def test_config_cleans_foreign_pascal_and_node_execution_overrides(self):
        cli = self.root / "runtime/pascal/node_modules/@pascal-app/cli/dist/bin/pascal.js"
        service = cli.parent.parent / "services/pascal-mcp.mjs"
        cli.parent.mkdir(parents=True)
        service.parent.mkdir()
        cli.write_text("// fixture")
        service.write_text("// fixture")
        hostile = {"PASCAL_HOME": "C:/foreign", "PASCAL_DB_PATH": "C:/foreign.db", "PASCAL_MCP_SERVICE_PATH": "C:/foreign.mjs",
                   "PASCAL_NODE_BINARY": "foreign-node", "PASCAL_EDITOR_ORIGIN": "https://example.invalid", "PASCAL_BLENDER": "foreign-blender",
                   "PASCAL_SERVER_SCRIPT_COMPILE": "1", "NODE_OPTIONS": "--require foreign.js", "NODE_PATH": "C:/foreign-modules",
                   "NODE_V8_COVERAGE": "C:/foreign-output", "SAFE_TEST_SETTING": "preserve"}
        with mock.patch.dict(os.environ, hostile), mock.patch.object(pascal.shutil, "which", return_value=sys.executable):
            before = dict(os.environ)
            command, env = pascal._config(self.root)
            self.assertEqual(dict(os.environ), before)
        self.assertEqual(command[1], str(cli.resolve()))
        self.assertEqual(env["PASCAL_HOME"], str(self.root / "state/pascal"))
        self.assertEqual(env["PASCAL_DB_PATH"], str(self.root / "state/pascal/data/pascal.db"))
        self.assertEqual(env["PASCAL_MCP_SERVICE_PATH"], str(service.resolve()))
        self.assertEqual(env["PASCAL_SERVER_SCRIPT_COMPILE"], "0")
        self.assertEqual(env["SAFE_TEST_SETTING"], "preserve")
        for name in ("NODE_OPTIONS", "NODE_PATH", "NODE_V8_COVERAGE", "PASCAL_BLENDER", "PASCAL_EDITOR_ORIGIN"):
            self.assertNotIn(name, env)

    def test_foreign_recorded_managed_service_is_preserved_and_refused(self):
        cli = self.root / "runtime/pascal/node_modules/@pascal-app/cli/dist/bin/pascal.js"
        service = cli.parent.parent / "services/pascal-mcp.mjs"
        cli.parent.mkdir(parents=True)
        service.parent.mkdir()
        cli.write_text("// fixture")
        service.write_text("// fixture")
        state = self.root / "state/pascal/run/mcp.json"
        state.parent.mkdir(parents=True)
        original = json.dumps({"servicePath": "C:/foreign-service.mjs", "pid": 1})
        state.write_text(original)
        with mock.patch.object(pascal.shutil, "which", return_value=sys.executable), self.assertRaises(pascal.PascalError) as caught:
            pascal._config(self.root)
        self.assertEqual(caught.exception.code, "SERVICE_IDENTITY_MISMATCH")
        self.assertEqual(state.read_text(), original)

    def test_bundled_node_works_without_system_node_and_stays_project_local(self):
        cli = self.root / "runtime/pascal/node_modules/@pascal-app/cli/dist/bin/pascal.js"
        service = cli.parent.parent / "services/pascal-mcp.mjs"
        cli.parent.mkdir(parents=True)
        service.parent.mkdir()
        cli.write_text("// fixture")
        service.write_text("// fixture")
        node = self.root / "runtime/node" / ("node.exe" if os.name == "nt" else "bin/node")
        node.parent.mkdir(parents=True)
        node.write_bytes(b"fixture")
        with mock.patch.object(pascal.shutil,"which",return_value=None) as external:
            command,env=pascal._config(self.root)
        external.assert_not_called()
        self.assertEqual(command[0],str(node.resolve()))
        self.assertEqual(env["PASCAL_NODE_BINARY"],str(node.resolve()))
        self.assertTrue(Path(env["PASCAL_HOME"]).is_relative_to(self.root))

    def test_cli_short_lifetime_refuses_every_connector_operation(self):
        with self.fake(initialize=False), mock.patch.object(pascal, "Session") as session:
            for name, params in (("archjia_pascal_tools", {}), ("archjia_pascal_call", {"tool": "get_scene", "arguments": {}}),
                                 ("archjia_pascal_call", {"tool": "add_wall", "arguments": {}, "confirmed": True})):
                result = pascal.call(name, params, {"root": self.root, "persistent_session": False})
                self.assertEqual(result["status"], "PERSISTENT_SESSION_REQUIRED")
            session.assert_not_called()

    def test_healthy_service_status_does_not_claim_initialized_modeling_session(self):
        completed = subprocess.CompletedProcess([], 0, json.dumps({"running": True, "healthy": True, "port": 12345}).encode(), b"")
        with self.fake(initialize=False), mock.patch.object(pascal.subprocess, "run", return_value=completed), mock.patch.object(pascal, "Session") as session:
            result = pascal.call("archjia_pascal_status", {}, {"root": self.root, "persistent_session": False})
            self.assertTrue(result["service_healthy"])
            self.assertFalse(result["connected"])
            self.assertEqual(result["status"], "SESSION_INITIALIZATION_REQUIRED")
            session.assert_not_called()

    def test_invalid_initialize_releases_owned_connector_and_lease(self):
        with self.fake("bad_init", initialize=False):
            result = pascal.call("archjia_pascal_tools", {"reset_active_scene": True, "confirmed": True}, self.context)
            self.assertEqual(result["status"], "PROTOCOL_ERROR", result)
        self.assertNotIn(os.path.normcase(str(self.root.resolve())), pascal._SESSION_CACHE)
        lease = pascal.Lease(self.root)
        lease.close()

    def test_first_connector_requires_specific_reset_consent_not_generic_confirmation(self):
        with self.fake(initialize=False), mock.patch.object(pascal, "Session") as session:
            for flags in ({}, {"confirmed": True}, {"reset_active_scene": True}):
                for name, params in (("archjia_pascal_tools", flags), ("archjia_pascal_call", {"tool": "get_scene", "arguments": {}, **flags})):
                    result = pascal.call(name, params, self.context)
                    self.assertEqual(result["status"], "SESSION_INITIALIZATION_REQUIRED", result)
            session.assert_not_called()
        with self.fake():
            self.assertTrue(self.call()["ok"])
        self.assertEqual(len([event for event in self.events() if event.get("method") == "initialize"]), 1)

    def test_real_stdio_protocol_pagination_correlation_and_cache_continuity(self):
        with self.fake("pages"):
            catalog = pascal.call("archjia_pascal_tools", {}, self.context)
            self.assertTrue(catalog["ok"], catalog)
            self.assertEqual(len(catalog["tools"]), 5)
            added = self.call("add_wall", {"start": [0, 0], "end": [5, 0]}, confirmed=True)
            self.assertTrue(added["ok"], added)
            read = self.call()
            self.assertEqual(read["result"]["structuredContent"]["count"], 1)
        events = self.events()
        self.assertEqual(len([event for event in events if event.get("method") == "initialize"]), 1)
        notification = next(event for event in events if event.get("method") == "notifications/initialized")
        self.assertNotIn("id", notification)
        initialization = next(event for event in events if event.get("method") == "initialize")
        self.assertEqual(initialization["params"]["capabilities"], {})

    def test_mutation_and_project_switch_require_actual_confirmation(self):
        with self.fake():
            for tool in ("add_wall", "get_project_status"):
                result = self.call(tool)
                self.assertEqual(result["status"], "CONFIRMATION_REQUIRED")
        self.assertFalse(any(event.get("method") == "tools/call" for event in self.events()))

    def test_network_intent_and_sampling_limits_are_explicit(self):
        with self.fake():
            self.assertEqual(self.call("view_assets")["status"], "NETWORK_INTENT_REQUIRED")
            self.assertEqual(self.call("add_wall", {"texture": "https://example.invalid/private.png"}, confirmed=True)["status"], "NETWORK_INTENT_REQUIRED")
            self.assertEqual(self.call("analyze_room_photo", {"image": "private-pixels"})["status"], "NETWORK_INTENT_REQUIRED")
            allowed = self.call("analyze_room_photo", {"image": "private-pixels"}, allow_network=True)
            self.assertEqual(allowed["status"], "SAMPLING_UNSUPPORTED")
        self.assertFalse(any(event.get("method") == "tools/call" for event in self.events()))

    def test_reverse_sampling_request_is_answered_as_unsupported(self):
        with self.fake("reverse"):
            result = self.call()
            self.assertTrue(result["ok"], result)
        answer = next(event for event in self.events() if event.get("id") == "reverse-sampling" and "error" in event)
        self.assertEqual(answer["error"]["code"], -32601)

    def test_timeout_never_replays_and_marks_unknown_write(self):
        with self.fake("timeout", timeout=0.3):
            result = self.call("add_wall", confirmed=True)
            self.assertEqual(result["status"], "CALL_OUTCOME_UNKNOWN", result)
            self.assertFalse(result["automatic_retry"])
            follow_up = self.call("add_wall", confirmed=True, reset_active_scene=True)
            self.assertEqual(follow_up["status"], "SESSION_UNCERTAIN", follow_up)
        calls = [event for event in self.events() if event.get("method") == "tools/call"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(len([event for event in self.events() if event.get("method") == "initialize"]), 1)

    def test_closed_or_malformed_response_is_unknown_after_dispatch(self):
        for mode in ("closed", "bad_json"):
            with self.subTest(mode=mode):
                pascal.close_sessions(self.root)
                with self.fake(mode):
                    result = self.call("add_wall", confirmed=True)
                    self.assertEqual(result["status"], "CALL_OUTCOME_UNKNOWN", result)
                    self.assertEqual(self.call(confirmed=True, reset_active_scene=True)["status"], "SESSION_UNCERTAIN")

    def test_native_tool_error_is_not_reported_successful(self):
        with self.fake("tool_error"):
            result = self.call()
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "TOOL_ERROR")

    def test_unknown_tool_is_not_forwarded(self):
        with self.fake():
            result = self.call("invented_tool", confirmed=True)
            self.assertEqual(result["status"], "UNKNOWN_REMOTE_TOOL")
        self.assertFalse(any(event.get("method") == "tools/call" for event in self.events()))

    def test_other_process_is_refused_by_lifetime_lease(self):
        with self.fake():
            self.assertTrue(self.call()["ok"])
            code = '''import importlib.util,json,os,sys\nfrom pathlib import Path\ns=importlib.util.spec_from_file_location('p',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)\nroot=Path(sys.argv[2]);m._config=lambda r:([sys.executable,'-B',sys.argv[3]],{**os.environ,'FAKE_LOG':sys.argv[4]})\nprint(json.dumps(m.call('archjia_pascal_tools',{'reset_active_scene':True,'confirmed':True}, {'root':root,'persistent_session':True})))\n'''
            completed = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT / "extensions/pascal.py"), str(self.root), str(self.script), str(self.log)], capture_output=True, timeout=15)
            self.assertEqual(completed.returncode, 0, completed.stderr.decode(errors="replace"))
            self.assertEqual(json.loads(completed.stdout)["status"], "SESSION_IN_USE")
        pascal.close_sessions(self.root)
        lease = pascal.Lease(self.root)
        lease.close()

    def test_real_pascal_temporary_scene_create_save_reload_continuity(self):
        # Real runtime, but EVERY project and service file is under this temp
        # root. The existing ArchJIA Pascal service is not initialized or edited.
        command, env = pascal._config(ROOT)
        home = self.root / "state/pascal"
        env.update(PASCAL_HOME=str(home), PASCAL_DATA_DIR=str(home / "data"), PASCAL_DB_PATH=str(home / "data/pascal.db"))
        try:
            with mock.patch.object(pascal, "_config", return_value=(command, env)):
                catalog = self.start()
                self.assertTrue(catalog["ok"], catalog)
                self.assertEqual(len(catalog["tools"]), 89)
                created = self.call("create_from_template", {"id": "empty-studio", "save": False}, confirmed=True)
                self.assertTrue(created["ok"], created)
                before = self.call()
                graph = before["result"]["structuredContent"]
                self.assertTrue(graph["nodes"])
                saved = self.call("save_scene", {"name": "ArchJIA disposable test", "saveMode": "checkpoint"}, confirmed=True)
                self.assertTrue(saved["ok"], saved)
                payload = saved["result"].get("structuredContent")
                if payload is None:
                    payload = json.loads(saved["result"]["content"][0]["text"])
                scene_id = payload.get("id") or payload.get("sceneId")
                self.assertTrue(scene_id, payload)
                pascal.close_sessions(self.root)
                loaded = self.call("load_scene", {"id": scene_id}, confirmed=True, reset_active_scene=True)
                self.assertTrue(loaded["ok"], loaded)
                after = self.call()
                self.assertEqual(after["result"]["structuredContent"]["nodes"], graph["nodes"])
        finally:
            pascal.close_sessions(self.root)
            self.assertNotEqual(home.resolve(), (ROOT / "state/pascal").resolve())
            stopped = subprocess.run(command + ["stop"], env=env, cwd=str(self.root), capture_output=True, timeout=20,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(stopped.returncode, 0, stopped.stderr.decode(errors="replace"))
            checked = subprocess.run(command + ["mcp", "status", "--json"], env=env, cwd=str(self.root), capture_output=True, timeout=15,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertFalse(json.loads(checked.stdout).get("running"), "Disposable service must be stopped before temp cleanup")


if __name__ == "__main__":
    unittest.main(verbosity=2)
