import copy,importlib.util,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import recipient_acceptance as recipient

class RecipientAcceptanceTests(unittest.TestCase):
 def test_invalid_release_configuration_never_spawns_or_contacts_hosts(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);self.fixture(root)
   for raw in (b'{',b'[]',b'{"flavor":"optional-interop"}'):
    (root/'release-config.json').write_bytes(raw)
    with mock.patch.object(recipient.subprocess,'run') as spawn:result=recipient.collect(root,inspect_hosts=True)
    spawn.assert_not_called();self.assertFalse(result['automated_checks_passed']);self.assertNotIn('hosts',result)
 def fixture(self,root):
  native=root/'state/native';native.mkdir(parents=True);token=native/'bridge-token';token.write_text('a'*64)
  cfg={'protocol':'archjia.bridge/1','token_file':str(token),'script_roots':[str(root)],'endpoints':{h:{'host':'127.0.0.1','port':19877+i} for i,h in enumerate(('sketchup','rhino','blender','revit'))}}
  mcp={'mcpServers':{'archjia':{'command':str(root/'runtime/python/python.exe'),'args':['-B',str(root/'scripts/archjia.py'),'--serve'],'cwd':str(root)}}}
  (native/'bridge.json').write_text(json.dumps(cfg));(root/'.mcp.json').write_text(json.dumps(mcp));return cfg,mcp
 def test_external_mcp_command_and_stale_native_root_are_not_accepted(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);native=root/'state/native';native.mkdir(parents=True);token=native/'bridge-token';secret='a'*64;token.write_text(secret)
   cfg={'protocol':'archjia.bridge/1','token_file':str(token),'script_roots':[str(root)],'endpoints':{h:{'host':'127.0.0.1','port':19877+i} for i,h in enumerate(('sketchup','rhino','blender','revit'))}};(native/'bridge.json').write_text(json.dumps(cfg))
   mcp={'mcpServers':{'archjia':{'command':str(root/'runtime/python/python.exe'),'args':['-B',str(root/'scripts/archjia.py'),'--serve'],'cwd':str(root)}}}
   (root/'.mcp.json').write_text(json.dumps(mcp));valid=recipient.configured_paths(root);self.assertTrue(valid['ok']);self.assertNotIn(secret,json.dumps(valid))
   mcp['mcpServers']['archjia']['command']='C:/foreign-program.exe';(root/'.mcp.json').write_text(json.dumps(mcp));self.assertFalse(recipient.configured_paths(root)['ok'])
   cfg['token_file']=str(root.parent/'another-project/state/native/bridge-token');(native/'bridge.json').write_text(json.dumps(cfg));self.assertFalse(recipient.configured_paths(root)['native_paths_local'])
 def test_invalid_protocol_remote_bool_duplicate_ports_and_roots_are_structured_failures(self):
  import copy
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);native=root/'state/native';native.mkdir(parents=True);token=native/'bridge-token';token.write_text('a'*64)
   base={'protocol':'archjia.bridge/1','token_file':str(token),'script_roots':[str(root)],'endpoints':{h:{'host':'127.0.0.1','port':19877+i} for i,h in enumerate(('sketchup','rhino','blender','revit'))}}
   cases=[]
   value=copy.deepcopy(base);value['protocol']='wrong-protocol';cases.append(value)
   value=copy.deepcopy(base);value['endpoints']['rhino']['host']='0.0.0.0';cases.append(value)
   value=copy.deepcopy(base);value['endpoints']['rhino']['port']=True;cases.append(value)
   value=copy.deepcopy(base);value['endpoints']['rhino']['port']=1;cases.append(value)
   value=copy.deepcopy(base);value['endpoints']['rhino']['port']=19877;cases.append(value)
   value=copy.deepcopy(base);value['script_roots']=None;cases.append(value)
   cases.append([])
   for value in cases:
    (native/'bridge.json').write_text(json.dumps(value));result=recipient.configured_paths(root)
    self.assertFalse(result['ok']);self.assertEqual(result['state'],'NATIVE_CONFIG_INVALID')
 def test_missing_configuration_does_not_initialize_or_claim_clean_windows(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);before=list(root.iterdir());result=recipient.collect(root,'after-install','independent-windows')
   self.assertEqual(list(root.iterdir()),before);self.assertFalse(result['automated_checks_passed']);self.assertFalse(result['clean_windows_verified']);self.assertFalse(result['independent_machine_verified']);self.assertFalse(result['full_delivery_acceptance_passed'])
 def test_malformed_or_disabled_mcp_cannot_claim_recipient_readiness(self):
  import copy
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);native=root/'state/native';native.mkdir(parents=True);token=native/'bridge-token';token.write_text('a'*64)
   (native/'bridge.json').write_text(json.dumps({'protocol':'archjia.bridge/1','token_file':str(token),'script_roots':[str(root)],'endpoints':{h:{'host':'127.0.0.1','port':19877+i} for i,h in enumerate(('sketchup','rhino','blender','revit'))}}))
   base={'command':str(root/'runtime/python/python.exe'),'args':['-B',str(root/'scripts/archjia.py'),'--serve'],'cwd':str(root)}
   for name,value in [('command',None),('command',[]),('cwd',None),('args',None),('args',[None]),('disabled',None),('disabled',True),('env',[])]:
    mcp=copy.deepcopy(base);mcp[name]=value;(root/'.mcp.json').write_text(json.dumps({'mcpServers':{'archjia':mcp}}))
    self.assertFalse(recipient.configured_paths(root)['ok'])
 def test_malformed_native_shapes_paths_and_credential_are_read_only_failures(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);base,_=self.fixture(root);path=root/'state/native/bridge.json';token=root/'state/native/bridge-token'
   cases=[None,[],False,42,'config']
   for field,value in [('endpoints',None),('endpoints',[]),('script_roots',[]),('script_roots','root'),('script_roots',[None]),('script_roots',['relative']),('script_roots',['\x00']),('token_file',None),('token_file',[]),('token_file','\x00')]:
    item=copy.deepcopy(base);item[field]=value;cases.append(item)
   for value in (None,[],{},'endpoint'):
    item=copy.deepcopy(base);item['endpoints']['rhino']=value;cases.append(item)
   for value in (None,False,1.5,'19878',0,1023,65536):
    item=copy.deepcopy(base);item['endpoints']['rhino']['port']=value;cases.append(item)
   for item in cases:
    with self.subTest(item=item):
     path.write_text(json.dumps(item));before={p:p.read_bytes() for p in (path,token,root/'.mcp.json')};result=recipient.configured_paths(root)
     self.assertFalse(result['ok']);self.assertEqual({p:p.read_bytes() for p in before},before);self.assertNotIn('a'*64,json.dumps(result))
   for raw in (b'{',b'\xff'):
    path.write_bytes(raw);self.assertEqual(recipient.configured_paths(root)['state'],'NATIVE_CONFIG_INVALID')
   path.write_text(json.dumps(base))
   for value in ('short','g'*64,'a'*65):
    token.write_text(value);self.assertFalse(recipient.configured_paths(root)['ok'])
   token.write_bytes(b'\xff');self.assertEqual(recipient.configured_paths(root)['state'],'NATIVE_CONFIG_INVALID')
 def test_malformed_mcp_shapes_environment_and_unicode_are_read_only_failures(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);_,base=self.fixture(root);path=root/'.mcp.json';owned=base['mcpServers']['archjia'];cases=[None,[],False,42,'config',{}, {'mcpServers':None},{'mcpServers':[]},{'mcpServers':{'archjia':None}},{'mcpServers':{'archjia':[]}}]
   for field,value in [('command','\x00'),('command',''),('cwd','\x00'),('cwd',False),('args',[True]),('args',['-B','\x00','--serve']),('env',None),('env',{'X':None}),('env',{'X':False}),('env',{'X':[]}),('env',{'':'x'}),('env',{'X=Y':'x'}),('env',{'X\x00':'x'}),('env',{'X':'\x00'}),('env',{'ARCHJIA_TOOL_PROFILE':'bad'}),('env',{'archjia_tool_profile':'bad'}),('env',{'X':'a','x':'b'})]:
    item=copy.deepcopy(owned);item[field]=value;cases.append({'mcpServers':{'archjia':item}})
   for item in cases:
    with self.subTest(item=item):
     path.write_text(json.dumps(item));before=path.read_bytes();result=recipient.configured_paths(root);self.assertFalse(result['ok']);self.assertEqual(path.read_bytes(),before)
   for raw in (b'{',b'\xff'):
    path.write_bytes(raw);self.assertEqual(recipient.configured_paths(root)['state'],'MCP_CONFIG_INVALID')
 def test_missing_runtime_files_produce_report_checks_without_host_inspection(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);self.fixture(root)
   with mock.patch.object(recipient.subprocess,'run',side_effect=FileNotFoundError('missing portable executable')):
    result=recipient.collect(root)
   self.assertFalse(result['automated_checks_passed'])
   for name in ('mcp_stdio','portable_python_imports','portable_node'):self.assertFalse(result['checks'][name]['ok'])
   for name in ('clean_windows_verified','independent_machine_verified','ai_client_loaded_verified','full_delivery_acceptance_passed','host_processes_started'):self.assertFalse(result[name])
 def test_malformed_subprocess_output_and_timeout_are_structured(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);self.fixture(root)
   outputs=[SimpleNamespace(returncode=0,stdout=b'[]\n',stderr=b''),SimpleNamespace(returncode=0,stdout=b'{}',stderr=b''),subprocess.TimeoutExpired('node',15)]
   with mock.patch.object(recipient.subprocess,'run',side_effect=outputs):result=recipient.collect(root)
   self.assertFalse(result['automated_checks_passed']);self.assertTrue(all(not result['checks'][name]['ok'] for name in ('mcp_stdio','portable_python_imports','portable_node')))
 def test_invalid_native_state_never_imports_or_contacts_hosts(self):
  with tempfile.TemporaryDirectory() as folder:
   with mock.patch.object(recipient.subprocess,'run',side_effect=AssertionError('must not spawn')) as run:
    result=recipient.collect(Path(folder),inspect_hosts=True)
   run.assert_not_called();self.assertNotIn('hosts',result);self.assertFalse(result['automated_checks_passed'])
 def test_malformed_package_manifest_is_structured_without_clean_system_claim(self):
  import build_distribution
  with tempfile.TemporaryDirectory() as folder:
   with mock.patch.object(build_distribution,'verify',side_effect=ValueError('malformed manifest')):result=recipient.collect(Path(folder),'before-install','independent-windows')
   self.assertEqual(result['checks']['package_integrity']['state'],'PACKAGE_INTEGRITY_CHECK_FAILED');self.assertFalse(result['automated_checks_passed']);self.assertFalse(result['clean_windows_verified']);self.assertFalse(result['full_delivery_acceptance_passed'])
if __name__=='__main__':unittest.main()
