"""Rhino startup failure isolation without requiring or launching Rhino."""
import importlib.util
import json
import os
import queue
from pathlib import Path
import socket
import sys
import threading
import time
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class Event:
    def __init__(self): self.callbacks = []
    def __iadd__(self, callback): self.callbacks.append(callback); return self
    def __isub__(self, callback): self.callbacks.remove(callback); return self

class Timer:
    def __init__(self): self.Elapsed=Event(); self.started=False; self.disposed=False
    def Start(self): self.started=True
    def Stop(self): self.started=False
    def Dispose(self): self.disposed=True

class RhinoStartupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        (self.folder/'token').write_text('c'*64)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); self.port=sock.getsockname()[1]
        self.config=self.folder/'bridge.json'
        self.config.write_text(json.dumps({'protocol':'archjia.bridge/1',
            'token_file':str(self.folder/'token'),'script_roots':[str(self.folder)],
            'endpoints':{'rhino':{'host':'127.0.0.1','port':self.port}}}))
        self.bridge=load('rhino_startup_test',ROOT/'bridges/rhino/bridge.py')
        self.ui_calls=queue.Queue()
        sdk=types.SimpleNamespace(RhinoApp=types.SimpleNamespace(InvokeOnUiThread=self.ui_calls.put))
        self.sdk=mock.patch.object(self.bridge,'_sdk',return_value=sdk); self.sdk.start()
        self.identity=mock.patch.object(self.bridge,'identity',return_value={'process_id':123,'document_key':'d'*64}); self.identity.start()
        self.system=types.ModuleType('System');self.system.Action=lambda callback:callback
        self.modules=mock.patch.dict(sys.modules,{'System':self.system}); self.modules.start()

    def tearDown(self):
        self.bridge.stop(); self.modules.stop(); self.identity.stop(); self.sdk.stop(); self.tmp.cleanup()

    def assert_port_free(self):
        with socket.socket() as probe:
            self.assertNotEqual(probe.connect_ex(('127.0.0.1',self.port)),0)

    def test_delegate_constructor_failure_never_leaves_listener(self):
        def broken(callback): raise RuntimeError('UI delegate initialization failed')
        self.system.Action=broken
        with self.assertRaisesRegex(RuntimeError,'UI delegate'):
            self.bridge.start(str(self.config))
        self.assert_port_free(); self.assertIsNone(self.bridge._server)

    def test_notifier_start_failure_releases_socket(self):
        original=threading.Thread
        def factory(*args,**kwargs):
            if kwargs.get('name')=='ArchJIA-Rhino-UI-wakeup':raise RuntimeError('UI notifier unavailable')
            return original(*args,**kwargs)
        with mock.patch.object(self.bridge.threading,'Thread',side_effect=factory):
            with self.assertRaisesRegex(RuntimeError,'UI notifier'):
                self.bridge.start(str(self.config))
        self.assert_port_free();self.assertIsNone(self.bridge._server)

    def test_document_failure_precedes_listener_and_timer(self):
        self.identity.stop()
        self.identity=mock.patch.object(self.bridge,'identity',side_effect=RuntimeError('no document')); self.identity.start()
        with self.assertRaisesRegex(RuntimeError,'no document'):
            self.bridge.start(str(self.config))
        self.assert_port_free(); self.assertTrue(self.ui_calls.empty())

    def test_repeat_start_preserves_existing_listener_and_stop_cleans_all(self):
        self.assertTrue(self.bridge.start(str(self.config))['started'])
        server=self.bridge._server
        self.assertTrue(self.bridge.start(str(self.config))['already_running'])
        self.assertIs(self.bridge._server,server)
        state=self.bridge._ui_dispatcher
        self.assertTrue(state['worker'].is_alive())
        self.bridge.stop()
        self.assert_port_free();self.assertFalse(state['worker'].is_alive())
        self.assertIsNone(server.work_available)

    def task(self,identifier):
        server=self.bridge._server
        request={'protocol':'archjia.bridge/1','request_id':identifier,'token':'c'*64,
                 'method':'get_document_info','params':{},'timeout_seconds':3}
        task=server.validate(request);server.pending.put_nowait(task);return task

    def test_network_notification_posts_sdk_work_to_main_thread_without_idle_polling(self):
        self.bridge.start(str(self.config));server=self.bridge._server
        time.sleep(.1);self.assertTrue(self.ui_calls.empty())
        calls=[];server.dispatch=lambda *args:(calls.append(threading.current_thread().ident) or {'read':True})
        task=self.task('main_ui_dispatch_001');server.work_available()
        callback=self.ui_calls.get(timeout=3)
        self.assertEqual(calls,[])
        callback()
        self.assertTrue(task.event.is_set());self.assertTrue(task.response['ok'])
        self.assertEqual(calls,[threading.current_thread().ident])

    def test_late_ui_callback_after_stop_never_touches_sdk(self):
        self.bridge.start(str(self.config));server=self.bridge._server
        server.dispatch=mock.Mock()
        task=self.task('late_ui_dispatch_001');server.work_available()
        callback=self.ui_calls.get(timeout=3);self.bridge.stop();callback()
        server.dispatch.assert_not_called()
        self.assertEqual(task.response['error']['code'],'BRIDGE_STOPPED')

    def test_reentrant_ui_callback_does_not_nest_sdk_execution(self):
        self.bridge.start(str(self.config));server=self.bridge._server
        first=self.task('reentrant_dispatch_001');second=self.task('reentrant_dispatch_002')
        depth=[0];maximum=[0];calls=[]
        def dispatch(*args):
            depth[0]+=1;maximum[0]=max(maximum[0],depth[0]);calls.append(args[0])
            self.bridge._ui_dispatcher['delegate']()
            depth[0]-=1
            return {'read':True}
        server.dispatch=dispatch;server.work_available();self.ui_calls.get(timeout=3)()
        self.assertEqual(maximum[0],1);self.assertEqual(len(calls),2)
        self.assertTrue(first.response['ok']);self.assertTrue(second.response['ok'])

class RhinoBootstrapTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.host=self.root/'bridges/rhino'; self.host.mkdir(parents=True)
        self.bootstrap=load('rhino_bootstrap_test',ROOT/'bridges/rhino/bootstrap.py')

    def tearDown(self): self.tmp.cleanup()

    def test_managed_inner_exception_and_secret_are_bounded(self):
        error=RuntimeError('initializer failed'); error.InnerException=ValueError('secret '+'a'*64)
        chain=self.bootstrap.error_chain(error)
        self.assertEqual(len(chain),2)
        self.assertEqual(chain[1]['type'],'ValueError')
        self.assertNotIn('a'*64,json.dumps(chain))
        self.assertIn('[redacted-hex]',chain[1]['message'])

    def test_start_failure_writes_cause_without_retaining_sticky(self):
        (self.host/'bridge.py').write_text('def start(config):\n raise ValueError("engine problem")\ndef stop():\n pass\n')
        sticky={}
        with self.assertRaisesRegex(ValueError,'engine problem'):
            self.bootstrap.load(str(self.root),sticky=sticky)
        self.assertEqual(sticky,{})
        data=json.loads((self.root/'state/native/diagnostics'/('rhino-start-'+str(os.getpid())+'.json')).read_text())
        self.assertEqual(data['phase'],'START_FAILED')
        self.assertFalse(data['listener_started'])
        self.assertEqual(data['errors'][0]['type'],'ValueError')

    def test_success_same_root_repeat_and_other_root_conflict(self):
        (self.host/'bridge.py').write_text('class S:\n running=True\n_server=S()\ndef start(config):\n return {"started":True}\ndef stop():\n _server.running=False\n')
        sticky={}
        result=self.bootstrap.load(str(self.root),sticky=sticky)
        self.assertTrue(result['started']); existing=sticky[self.bootstrap.KEY]
        self.bootstrap.load(str(self.root),sticky=sticky)
        self.assertIs(sticky[self.bootstrap.KEY],existing)
        with self.assertRaisesRegex(RuntimeError,'ROOT_CONFLICT'):
            self.bootstrap.load(str(self.root),config_path=str(self.root/'other.json'),sticky=sticky)
        self.assertIs(sticky[self.bootstrap.KEY],existing)
        self.assertTrue(existing._server.running)

if __name__=='__main__': unittest.main()
