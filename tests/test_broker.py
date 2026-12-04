"""Independent broker tests: argument boundary, MCP and protocol correlation."""
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'mcp'))
import archjia_server as broker
from core.native import NativeClient,NativeError,PROTOCOL
from core.schema import validate_arguments


class BrokerTests(unittest.TestCase):
    def test_catalog_unique_and_complete(self):
        self.assertGreaterEqual(len(broker.CATALOG),103)
        self.assertEqual(len(broker.SCHEMAS),len(broker.CATALOG))
        self.assertTrue(all(x['name'].startswith('archjia_') for x in broker.CATALOG))

    def test_bad_args_never_access_host(self):
        with mock.patch.object(broker,'native_call',side_effect=AssertionError('host must not be accessed')):
            for args in ({'confirmed':False},{'confirmed':1},{'surprise':1}):
                with self.assertRaises(ValueError):broker.call('archjia_sketchup_create_box',args)

    def test_script_aliases_use_own_method(self):
        with mock.patch.object(broker,'native_call',return_value={'ok':True}) as native:
            for action in ('run_archjia_script','run_modeling_script','run_script'):
                broker.dispatch_native('archjia_sketchup_'+action,{'confirmed':True})
                self.assertEqual(native.call_args.args,('sketchup','run_script',{'confirmed':True}))

    def test_cad_writes_require_confirmation(self):
        for name in ('archjia_cad_draw_image_plan','archjia_cad_export_pdf_proof'):
            self.assertIn('confirmed',broker.SCHEMAS[name]['required'])
            self.assertEqual(broker.SCHEMAS[name]['properties']['confirmed'],{'const':True})

    def test_initialize_and_notification(self):
        reply=broker.handle({'jsonrpc':'2.0','id':3,'method':'initialize','params':{'protocolVersion':'2025-06-18'}})
        self.assertEqual(reply['result']['serverInfo']['version'],broker.VERSION)
        self.assertEqual(reply['result']['protocolVersion'],'2025-06-18')
        self.assertIsNone(broker.handle({'jsonrpc':'2.0','method':'notifications/initialized'}))

    def test_mcp_errors_and_tools(self):
        self.assertEqual(broker.handle([])['error']['code'],-32600)
        self.assertEqual(broker.handle({'jsonrpc':'2.0','id':1,'method':'ping','params':[]})['error']['code'],-32602)
        response=broker.handle({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'unknown'}})
        self.assertTrue(response['result']['isError'])
        self.assertEqual(len(broker.handle({'jsonrpc':'2.0','id':2,'method':'tools/list'})['result']['tools']),len(broker.advertised_tools()))

    def test_discovery_profile_can_execute_validated_hidden_tool(self):
        with mock.patch.dict('os.environ',{'ARCHJIA_TOOL_PROFILE':'discovery'}):
            advertised=broker.handle({'jsonrpc':'2.0','id':2,'method':'tools/list'})['result']['tools']
            self.assertEqual({x['name'] for x in advertised},broker.GATEWAY_NAMES)
            self.assertEqual(len(advertised),4)
            with mock.patch.object(broker,'native_call',return_value={'ok':True,'result':{'process_id':12}}) as native:
                reply=broker.call('archjia_execute_tool',{'tool_name':'archjia_sketchup_bridge_status','arguments':{}})
                self.assertTrue(reply['ok']);native.assert_called_once_with('sketchup','bridge_status',{})

    def test_gateway_preserves_target_confirmation_and_blocks_recursion(self):
        with mock.patch.object(broker,'native_call',side_effect=AssertionError('host must not be accessed')):
            with self.assertRaises(ValueError):broker.call('archjia_execute_tool',{'tool_name':'archjia_sketchup_create_box','arguments':{'confirmed':False}})
            with self.assertRaises(ValueError):broker.call('archjia_execute_tool',{'tool_name':'archjia_execute_tool','arguments':{}})

    def test_schema_rejects_nonfinite_and_bool_numbers(self):
        for value in (float('nan'),float('inf'),True):
            with self.assertRaises(ValueError):validate_arguments(value,{'type':'number'})
        with self.assertRaises(ValueError):validate_arguments({'a':2,'b':4},{'type':'object','additionalProperties':False,'properties':{'a':{'type':'integer'}}})
        with self.assertRaises(ValueError):validate_arguments('wrong',{'pattern':'^[0-9]{3}$'})


class NativeProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-protocol-')
        self.root=Path(self.temp.name);(self.root/'state/native').mkdir(parents=True)
        self.token=self.root/'state/native/token';self.token.write_text('a'*64)
        self.server=socket.socket();self.server.bind(('127.0.0.1',0));self.server.listen(4)
        self.server.settimeout(4)
        config={'protocol':PROTOCOL,'token_file':str(self.token),'script_roots':[str(self.root)],
            'endpoints':{'sketchup':{'host':'127.0.0.1','port':self.server.getsockname()[1]}}}
        (self.root/'state/native/bridge.json').write_text(json.dumps(config))
        self.client=NativeClient(self.root,'sketchup');self.requests=[];self.errors=[]

    def tearDown(self):
        self.server.close();self.temp.cleanup()

    def launch(self, responses):
        def serve():
            try:
                for response in responses:
                    conn,_=self.server.accept()
                    with conn:
                        raw=b''
                        while b'\n' not in raw:raw+=conn.recv(65536)
                        req=json.loads(raw);self.requests.append(req)
                        reply={'protocol':PROTOCOL,'request_id':req['request_id'],'ok':True,'result':response}
                        if response=='wrong-id':reply['request_id']='mismatched'
                        conn.sendall((json.dumps(reply)+'\n').encode())
            except Exception as exc:self.errors.append(exc)
        thread=threading.Thread(target=serve,daemon=True);thread.start();return thread

    def test_read_authentication_and_correlation(self):
        thread=self.launch([{'process_id':123}])
        self.assertEqual(self.client.call('bridge_status')['result']['process_id'],123)
        thread.join(2);self.assertFalse(self.errors)
        self.assertEqual(self.requests[0]['token'],'a'*64)
        self.assertNotIn('expected',self.requests[0])

    def test_write_exact_binding_and_single_attempt(self):
        identity={'process_id':123,'document_key':'f'*64,'path':'x.skp'}
        thread=self.launch([identity,{'created_id':45}])
        reply=self.client.call('create_box',{'confirmed':True,'expected_process_id':123})
        thread.join(2)
        self.assertEqual(reply['result']['created_id'],45)
        self.assertEqual(self.requests[1]['expected'],{'process_id':123,'document_key':'f'*64})
        self.assertNotEqual(self.requests[0]['request_id'],self.requests[1]['request_id'])

    def test_changed_binding_blocks_write(self):
        thread=self.launch([{'process_id':123,'document_key':'f'*64}])
        with self.assertRaisesRegex(NativeError,'DOCUMENT_CHANGED'):
            self.client.call('delete_entity',{'confirmed':True,'expected_process_id':456})
        thread.join(2);self.assertEqual(len(self.requests),1)

    def test_mismatched_reply_is_not_accepted(self):
        thread=self.launch(['wrong-id'])
        with self.assertRaisesRegex(NativeError,'REPLY_MISMATCH'):self.client.call('bridge_status')
        thread.join(2)

    def test_missing_confirmation_blocks_network(self):
        with mock.patch('socket.create_connection',side_effect=AssertionError('no network')):
            with self.assertRaisesRegex(NativeError,'CONFIRMATION_REQUIRED'):self.client.call('delete_entity',{})

    def test_unavailable_host_is_not_retried(self):
        with mock.patch('socket.create_connection',side_effect=ConnectionRefusedError('closed')) as connector:
            with self.assertRaisesRegex(NativeError,'HOST_UNAVAILABLE'):self.client.call('bridge_status')
            self.assertEqual(connector.call_count,1)


if __name__=='__main__':unittest.main()
