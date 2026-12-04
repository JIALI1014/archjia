"""Native client failure boundaries; tests never connect to a modeling host."""
import json
from pathlib import Path
import sys
import tempfile
import subprocess
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import cad,native
from core.native import NativeClient,NativeError,PROTOCOL
from core.schema import validate_arguments


class Connection:
    def __init__(self, reply):self.reply=reply;self.payload=None
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def settimeout(self,value):self.timeout=value
    def sendall(self,data):
        self.payload=json.loads(data)
        if self.reply=='partial-send':raise ConnectionResetError('prefix transmitted')
    def recv(self,size):
        if isinstance(self.reply,bytes):
            raw,self.reply=self.reply,b''
            return raw
        body=self.reply(self.payload)
        self.reply=b''
        return body


class ClientBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-native-boundary-')
        self.root=Path(self.temp.name);(self.root/'state/native').mkdir(parents=True)
        self.token=self.root/'state/native/token';self.token.write_text('a'*64)
        self.config={'protocol':PROTOCOL,'token_file':str(self.token),
                     'endpoints':{'sketchup':{'host':'127.0.0.1','port':19877}}}
        self.path=self.root/'state/native/bridge.json';self.save_config()
        self.client=NativeClient(self.root,'sketchup')

    def tearDown(self):self.temp.cleanup()
    def save_config(self):self.path.write_text(json.dumps(self.config))
    def response(self,payload,**fields):
        return (json.dumps({'protocol':PROTOCOL,'request_id':payload['request_id'],'ok':True,'result':{},**fields})+'\n').encode()

    def test_timeout_is_sent_at_transport_level(self):
        connection=Connection(self.response)
        with mock.patch('socket.create_connection',return_value=connection):self.client.call('bridge_status',{'timeout_seconds':123})
        self.assertEqual(connection.payload['timeout_seconds'],123)
        self.assertEqual(connection.timeout,123)

    def test_copied_project_cannot_contact_another_roots_credential(self):
        foreign=self.root.parent/(self.root.name+'-foreign-token')
        self.config['token_file']=str(foreign);self.save_config()
        with mock.patch('socket.create_connection') as connection:
            with self.assertRaises(NativeError) as error:self.client.call('bridge_status')
            self.assertEqual(error.exception.code,'CONFIG_RELOCATION_REQUIRED');connection.assert_not_called()

    def test_nonfinite_timeouts_and_non_object_params_never_connect(self):
        with mock.patch('socket.create_connection',side_effect=AssertionError('must stay local')):
            for value in (True,float('nan'),0,3601,10**1000,'60'):
                with self.assertRaises(NativeError):self.client.call('bridge_status',{'timeout_seconds':value})
            for value in ([],[('confirmed',True)],True,'request'):
                with self.assertRaisesRegex(NativeError,'INVALID_ARGUMENTS'):self.client.call('create_box',value)

    def test_loopback_port_and_token_rejected_before_network(self):
        for port in (True,0,65536,'19877'):
            self.config['endpoints']['sketchup']['port']=port;self.save_config()
            with mock.patch('socket.create_connection',side_effect=AssertionError('must stay local')):
                with self.assertRaisesRegex(NativeError,'CONFIG_INVALID'):self.client.call('bridge_status')

    def test_oversize_request_is_never_transmitted(self):
        with mock.patch('socket.create_connection',side_effect=AssertionError('must stay local')):
            with self.assertRaisesRegex(NativeError,'REQUEST_TOO_LARGE'):
                self.client.call('bridge_status',{'payload':'x'*native.MAX_REQUEST})

    def test_partial_write_transmission_is_uncertain_and_single_attempt(self):
        connection=Connection('partial-send')
        with mock.patch('socket.create_connection',return_value=connection) as connector:
            with self.assertRaisesRegex(NativeError,'EXECUTION_UNCERTAIN'):
                self.client._send('create_box',{'confirmed':True},{'process_id':123,'document_key':'f'*64})
            self.assertEqual(connector.call_count,1)

    def test_bad_reply_is_rejected(self):
        bad=[b'not json\n',b'{"ok":true,"ok":false}\n',b'{"result":NaN}\n',
             b'{"result":1e400}\n',b'[]\n',b'{}\n',b'{}\n{}\n']
        for body in bad:
            with self.subTest(body=body),mock.patch('socket.create_connection',return_value=Connection(body)) as connector:
                with self.assertRaises(NativeError):self.client.call('bridge_status')
                self.assertEqual(connector.call_count,1)

    def test_malformed_error_is_rejected_and_credentials_are_redacted(self):
        for error in ('error',{'message':'oops'}):
            with mock.patch('socket.create_connection',return_value=Connection(lambda p:self.response(p,ok=False,error=error))):
                with self.assertRaisesRegex(NativeError,'INVALID_REPLY'):self.client.call('bridge_status')
        with mock.patch('socket.create_connection',return_value=Connection(lambda p:self.response(p,ok=False,error={'code':'AUTH','message':'echo '+'a'*64}))):
            with self.assertRaises(NativeError) as caught:self.client.call('bridge_status')
        self.assertNotIn('a'*64,str(caught.exception))

    def test_public_rhino_and_revit_binding_fields_match_adapter_identity(self):
        for app,field,key in [('rhino','expected_document_runtime_serial_number','document_runtime_serial_number'),
                              ('revit','expected_document_runtime_id','document_runtime_id')]:
            client=NativeClient(self.root,app)
            identity={'process_id':123,'document_key':'f'*64,key:15,'path':'owned-model'}
            with mock.patch.object(client,'_send',side_effect=[{'ok':True,'result':identity},{'ok':True,'result':{'completed':True}}]) as sender:
                client.call('create_box',{'confirmed':True,field:15})
                self.assertEqual(sender.call_args.args[2],{'process_id':123,'document_key':'f'*64})
            with mock.patch.object(client,'_send',return_value={'ok':True,'result':identity}) as sender:
                with self.assertRaisesRegex(NativeError,'DOCUMENT_CHANGED'):client.call('create_box',{'confirmed':True,field:16})
                self.assertEqual(sender.call_count,1)

    def test_invalid_identity_prevents_mutation(self):
        for identity in ({'process_id':0,'document_key':'f'*64},{'process_id':123,'document_key':'key'},{}):
            with mock.patch.object(self.client,'_send',return_value={'ok':True,'result':identity}) as sender:
                with self.assertRaisesRegex(NativeError,'DOCUMENT_IDENTITY_MISSING'):self.client.call('delete_entity',{'confirmed':True})
                self.assertEqual(sender.call_count,1)

    def test_argument_schema_numeric_semantics_and_overflow(self):
        validate_arguments(20.0,{'enum':[20,50]})
        validate_arguments(20,{'const':20.0})
        for value,schema in [(True,{'enum':[1]}),(1,{'const':True}),(10**1000,{'type':'number'}),
                             ([20,20.0],{'type':'array','uniqueItems':True}),
                             ([{'a':1,'b':2},{'b':2,'a':1}],{'type':'array','uniqueItems':True})]:
            with self.assertRaises(ValueError):validate_arguments(value,schema)

    def test_cad_worker_non_utf8_diagnostics_do_not_break_reader(self):
        failure=mock.Mock(returncode=1,stdout=b'',stderr='禁止运行脚本'.encode('gb18030'))
        with mock.patch.object(cad.subprocess,'run',return_value=failure):
            with self.assertRaisesRegex(NativeError,'WORKER_FAILURE') as caught:cad.call(self.root,'get_document_info',{})
        self.assertIn('禁止运行脚本',str(caught.exception))

    def test_cad_worker_invalid_envelopes_are_refused(self):
        for reply in ([],{'ok':'true'}, {'ok':False,'error':'oops'},{'ok':True}):
            response=mock.Mock(returncode=0,stdout=json.dumps(reply).encode(),stderr=b'')
            with mock.patch.object(cad.subprocess,'run',return_value=response):
                with self.assertRaisesRegex(NativeError,'WORKER_FAILURE'):cad.call(self.root,'get_document_info',{})

    @unittest.skipUnless(Path('C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe').is_file(),'Windows PowerShell unavailable')
    def test_actual_cad_dimension_math_handles_horizontal_vertical_and_zero_length(self):
        # Parse and invoke the function from the actual worker, without loading
        # any COM objects or duplicating its geometry implementation in the test.
        source=ROOT/'bridges/cad/worker.ps1'
        command=r'''
$ErrorActionPreference='Stop'
$errorsFound=$null;$tokensFound=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile($env:ARCHJIA_CAD_TEST_SOURCE,[ref]$tokensFound,[ref]$errorsFound)
if ($errorsFound.Count) {throw 'Worker parse failed'}
$definition=$ast.Find({param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'DimensionLocation'},$true)
. ([ScriptBlock]::Create($definition.Extent.Text))
function Reject($code,$message) {throw ($code+'|'+$message)}
$horizontal=DimensionLocation ([double[]]@(0,0,0)) ([double[]]@(1000,0,0)) 200
$vertical=DimensionLocation ([double[]]@(0,0,0)) ([double[]]@(0,1000,0)) 200
$degenerate=$false
try {DimensionLocation ([double[]]@(0,0,0)) ([double[]]@(0,0,0)) 200 | Out-Null} catch {$degenerate=$_.Exception.Message.StartsWith('DEGENERATE_DIMENSION|')}
@{horizontal=$horizontal;vertical=$vertical;degenerate_rejected=$degenerate} | ConvertTo-Json -Compress
'''
        import os
        environment=dict(os.environ,ARCHJIA_CAD_TEST_SOURCE=str(source))
        completed=subprocess.run(['C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe','-NoProfile','-NonInteractive','-Command',command],
            capture_output=True,env=environment,timeout=15)
        self.assertEqual(completed.returncode,0,cad._decode_diagnostic(completed.stderr))
        result=json.loads(completed.stdout)
        self.assertEqual(result['horizontal'],[500,200,0])
        self.assertEqual(result['vertical'],[-200,500,0])
        self.assertTrue(result['degenerate_rejected'])


if __name__=='__main__':unittest.main()
