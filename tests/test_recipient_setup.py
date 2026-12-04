"""Recipient install selection, fresh identities and relocated Windows wrappers."""
import contextlib,io,json,os,shutil,subprocess,sys,tempfile,tomllib,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import connect_hosts as c,setup

class RecipientSetupTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='archjia-recipient-');self.base=Path(self.tmp.name);self.root=self.base/'recipient 中文 folder';self.root.mkdir()
 def tearDown(self):self.tmp.cleanup()
 def inventory(self,installed=(),running=()):
  return {'hosts':{h:{'installed':h in installed,'executables':[],'file_engines':[],'running_processes':[123] if h in running else []} for h in c.HOSTS}}
 def test_no_installed_host_is_pending_without_deployment_or_probe(self):
  with mock.patch.object(c,'discover',return_value=self.inventory()) as discover,mock.patch.object(c,'connect') as native,mock.patch.object(c,'deploy') as deploy:
   result=c.setup_plan(self.root,exclude=['revit'])
  self.assertEqual(result['exit_code'],2);self.assertEqual(result['code'],'NO_INSTALLED_HOSTS');self.assertEqual(result['selected_hosts'],[])
  self.assertNotIn('revit',discover.call_args.kwargs['hosts']);native.assert_not_called();deploy.assert_not_called();self.assertFalse(result['modeling_ready'])
 def test_recipient_detects_only_installed_hosts_but_explicit_target_is_strict(self):
  inventory=self.inventory(['sketchup','blender','revit'])
  result=c.setup_plan(self.root,exclude=['revit'],inventory=inventory)
  self.assertEqual(result['selected_hosts'],['sketchup','blender']);self.assertFalse(result['deployment_complete'])
  self.assertEqual(c.setup_plan(self.root,['rhino'],auto_targets=False,inventory=inventory)['selected_hosts'],['rhino'])
 def test_signed_file_engine_precedes_running_com_and_unsigned_never_becomes_ready(self):
  signed={'ok':True,'engine':{'path':'Q:/recipient CAD/accoreconsole.exe'}}
  with mock.patch.object(c,'cad_file_status',return_value=signed):
   route=c.cad_route(self.root,'auto',observed={'running_processes':[123]})
  self.assertEqual(route['backend'],'file');self.assertEqual(route['engine'],signed['engine']['path']);self.assertFalse(route['active_com_document_verified'])
  with mock.patch.object(c,'cad_file_status',return_value={'ok':False,'code':'CAD_FILE_ENGINE_NOT_VERIFIED'}):
   idle=c.cad_route(self.root,'auto',observed={'running_processes':[]});active=c.cad_route(self.root,'auto',observed={'running_processes':[123]})
   explicit=c.cad_route(self.root,'file',observed={'running_processes':[123]})
  self.assertEqual(idle['backend'],'file');self.assertEqual(active['backend'],'interactive');self.assertEqual(explicit['backend'],'file')
 def test_coreconsole_discovered_without_desktop_binary(self):
  engine=self.base/'Autodesk CAD only/accoreconsole.exe';engine.parent.mkdir();engine.write_bytes(b'fixture file, never executed')
  with mock.patch.object(c,'registry_locations',return_value=[{'host':'cad','path':str(engine.parent),'name':'AutoCAD'}]),mock.patch.object(c,'processes',return_value=[]):
   observed=c.discover(self.root,hosts=['cad'])['hosts']['cad']
  self.assertTrue(observed['installed']);self.assertFalse(observed['interactive_installed']);self.assertEqual(observed['executables'],[]);self.assertEqual(observed['file_engines'][0]['path'],str(engine))
 def test_auto_route_uses_recipient_engine_and_never_carries_developer_path(self):
  inventory=self.inventory(['cad'])
  with mock.patch.object(c,'cad_file_status',return_value={'ok':True,'engine':{'path':str(self.base/'CAD/accoreconsole.exe')}}):
   result=c.setup_plan(self.root,inventory=inventory)
  self.assertEqual(result['selected_hosts'],['cad']);self.assertEqual(result['cad_backend'],'file');self.assertNotIn('F:/ArchJIA',json.dumps(result))
 def test_revit_runtime_selection_uses_metadata_and_rejects_conflicting_installs(self):
  import revit_runtime,install_bridge
  inventory=self.inventory(['revit']);inventory['hosts']['revit']['executables']=[{'path':'R:/Revit 2026/Revit.exe'}]
  record={'ok':True,'year':2026,'runtime':'net10.0','executable':'R:/Revit 2026/Revit.exe'}
  with mock.patch.object(revit_runtime,'inspect_installation',return_value=record),mock.patch.object(install_bridge,'install_revit',return_value={'ok':True}) as deploy:
   result=c.deploy(['revit'],self.root,True,inventory)
  self.assertEqual(result['exit_code'],0);deploy.assert_called_once_with('2026',True,'net10.0',executable=record['executable'])
  inventory['hosts']['revit']['executables'].append({'path':'S:/Revit 2026/Revit.exe'})
  with mock.patch.object(revit_runtime,'inspect_installation',side_effect=[record,{**record,'runtime':'net8.0','executable':'S:/Revit 2026/Revit.exe'}]),mock.patch.object(install_bridge,'install_revit') as deploy:
   result=c.deploy(['revit'],self.root,True,inventory)
  self.assertEqual(result['exit_code'],2);self.assertEqual(result['deployments']['revit']['state'],'AMBIGUOUS_RUNTIME');deploy.assert_not_called()
 def run_setup(self,root):
  (root/'scripts').mkdir();shutil.copy2(ROOT/'scripts/setup.py',root/'scripts/setup.py');(root/'skills').mkdir()
  return subprocess.run([str(ROOT/'runtime/python/python.exe'),'-X','utf8','-B',str(root/'scripts/setup.py')],capture_output=True,text=True,encoding='utf-8',timeout=20)
 def cli_fixture(self):
  (self.root/'scripts').mkdir();shutil.copy2(ROOT/'scripts/setup.py',self.root/'scripts/setup.py')
  skill=self.root/'skills/fixture-skill';skill.mkdir(parents=True);(skill/'SKILL.md').write_text('# fixture skill\n',encoding='utf-8')
  runtime=self.root/'runtime/python';runtime.mkdir(parents=True)
  for name in ('python.exe','python3.dll','python313.dll','python313.zip','vcruntime140.dll','vcruntime140_1.dll'):shutil.copy2(ROOT/'runtime/python'/name,runtime/name)
  (runtime/'python313._pth').write_text('python313.zip\n.\n',encoding='utf-8')
 def active_bytes(self,root):
  return {name:(root/name).read_bytes() for name in ('config/archjia.json','.mcp.json','.codex/config.toml','.codex-plugin/plugin.json','state/native/bridge.json','state/native/bridge-token')}
 def backup_bytes(self):
  base=self.root/'_audit/setup-backups'
  return {str(p.relative_to(base)):p.read_bytes() for p in base.rglob('*') if p.is_file()} if base.exists() else {}
 def three_cli_initializations(self):
  self.cli_fixture();source_before=self.active_bytes(ROOT)
  outputs=[];active=None;backups=None
  for index in range(3):
   process=subprocess.run([str(self.root/'runtime/python/python.exe'),'-X','utf8','-B',str(self.root/'scripts/setup.py'),'--skills'],cwd=str(self.root),capture_output=True,text=True,encoding='utf-8',timeout=25)
   self.assertEqual(process.returncode,0,process.stdout+process.stderr);outputs.append(json.loads(process.stdout));self.assertFalse(outputs[-1]['global_config_changed'])
   if index==0:active=self.active_bytes(self.root);backups=self.backup_bytes()
   else:self.assertEqual(self.active_bytes(self.root),active);self.assertEqual(self.backup_bytes(),backups)
   link=self.root/'.agents/skills/fixture-skill';self.assertEqual(link.resolve(),self.root/'skills/fixture-skill')
   self.assertTrue(link.is_junction() if os.name=='nt' else link.is_symlink())
  self.assertEqual(self.active_bytes(ROOT),source_before)
  return active,backups
 def test_fresh_root_real_cli_three_initializations_are_byte_identical_without_new_backups(self):
  active,backups=self.three_cli_initializations();self.assertEqual(backups,{})
  self.assertEqual(len(active['state/native/bridge-token']),64)
  self.assertTrue(tomllib.loads(active['.codex/config.toml'].decode())['mcp_servers']['archjia']['enabled'])
 def test_foreign_toml_comments_multiline_literals_and_env_survive_three_real_cli_runs(self):
  prefix='\n# foreign heading 中文\n[mcp_servers.foreign]\ncommand = "foreign-tool" # foreign inline\nnotes = \'\'\'\n[mcp_servers.archjia]\ncommand = "not a table"\n[mcp_servers.archjia.env]\nUNCHANGED = "literal text"\n\'\'\'\n\n[mcp_servers.foreign.env]\nFOREIGN = "leave # this" # foreign env\n\n'
  custom='custom = "custom # value" # custom setting\n'
  footer='\n# preserve footer and other project\n[projects."D:/foreign project"]\ntrust_level = "untrusted" # keep trust\n\n'
  owned='[mcp_servers.archjia] # owned header comment\ncommand = "old#program" # keep command comment\nargs = [] # keep args comment\ncwd = "old"\nstartup_timeout_sec = 30 # keep timeout comment\nenabled = 1 # keep enabled comment\n'+custom+'\n[mcp_servers.archjia.env] # env header\nCUSTOM_ENV = \'keep # literal\' # custom env comment\nARCHJIA_TOOL_PROFILE = \'all\' # keep profile comment\nPYTHONDONTWRITEBYTECODE = "1" # keep unchanged comment\n'
  (self.root/'.codex').mkdir();(self.root/'.codex/config.toml').write_text(prefix+owned+footer,encoding='utf-8')
  mcp={'mcpServers':{'foreign':{'command':'foreign-tool','env':{'FOREIGN':'leave'}},'archjia':{'env':{'CUSTOM_ENV':'keep'}}}}
  (self.root/'.mcp.json').write_text(json.dumps(mcp),encoding='utf-8');before=tomllib.loads(prefix+owned+footer)
  active,backups=self.three_cli_initializations();text=active['.codex/config.toml'].decode().replace('\r\n','\n');after=tomllib.loads(text)
  self.assertTrue(text.startswith(prefix));self.assertTrue(text.endswith(footer));self.assertIn(custom,text)
  self.assertEqual(after['mcp_servers']['foreign'],before['mcp_servers']['foreign']);self.assertEqual(after['projects'],before['projects'])
  self.assertIs(after['mcp_servers']['archjia']['enabled'],True);self.assertEqual(after['mcp_servers']['archjia']['env']['CUSTOM_ENV'],'keep # literal')
  for comment in ('# owned header comment','# keep command comment','# keep args comment','# keep timeout comment','# keep enabled comment','# env header','# custom env comment','# keep profile comment','# keep unchanged comment'):self.assertIn(comment,text)
  config=json.loads(active['.mcp.json']);self.assertEqual(config['mcpServers']['foreign'],mcp['mcpServers']['foreign']);self.assertEqual(config['mcpServers']['archjia']['env']['CUSTOM_ENV'],'keep')
  self.assertEqual(len(backups),2)
 def test_owned_toml_scalar_types_are_not_confused_and_eof_header_is_supported(self):
  self.assertEqual(setup.merge_toml_block('enabled = 1 # keep\n',{'enabled':'true'},{'enabled':1}),'enabled = true # keep\n')
  self.assertEqual(setup.merge_toml_block('startup_timeout_sec = true\n',{'startup_timeout_sec':'1'},{'startup_timeout_sec':True}),'startup_timeout_sec = 1\n')
  text='[mcp_servers.archjia]';self.assertEqual(setup.toml_table_bounds(text,'mcp_servers.archjia'),(len(text),len(text)))
 def test_fresh_recipient_unique_token_portable_mcp_foreign_config_preserved(self):
  (self.root/'.codex').mkdir();(self.root/'.codex/config.toml').write_text('[mcp_servers.foreign]\ncommand="foreign-tool"\n',encoding='utf-8')
  (self.root/'.mcp.json').write_text(json.dumps({'mcpServers':{'foreign':{'command':'foreign-tool'}}}),encoding='utf-8')
  one=self.run_setup(self.root);self.assertEqual(one.returncode,0,one.stdout+one.stderr)
  token=(self.root/'state/native/bridge-token').read_text();self.assertRegex(token,r'^[0-9a-f]{64}$')
  cfg=json.loads((self.root/'state/native/bridge.json').read_text(encoding='utf-8'));self.assertEqual(Path(cfg['token_file']),self.root/'state/native/bridge-token')
  mcp=json.loads((self.root/'.mcp.json').read_text(encoding='utf-8'));self.assertEqual(mcp['mcpServers']['foreign']['command'],'foreign-tool');self.assertEqual(mcp['mcpServers']['archjia']['cwd'],str(self.root))
  toml=tomllib.loads((self.root/'.codex/config.toml').read_text(encoding='utf-8'));self.assertEqual(toml['mcp_servers']['foreign']['command'],'foreign-tool')
  reply=json.loads(one.stdout);self.assertFalse(reply['mcp_loaded_in_ai_client']);self.assertFalse(reply['global_config_changed']);self.assertFalse(reply['project_trust_changed'])
  second=self.base/'other recipient';second.mkdir();two=self.run_setup(second);self.assertEqual(two.returncode,0,two.stdout+two.stderr);self.assertNotEqual(token,(second/'state/native/bridge-token').read_text())
  again=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-X','utf8','-B',str(self.root/'scripts/setup.py')],capture_output=True,text=True,encoding='utf-8',timeout=20)
  self.assertEqual(again.returncode,0);self.assertEqual(token,(self.root/'state/native/bridge-token').read_text())
 def test_stale_native_references_refused_before_any_new_configuration_write(self):
  native=self.root/'state/native';native.mkdir(parents=True);path=native/'bridge.json';path.write_text(json.dumps({'protocol':'archjia.bridge/1','token_file':str(self.base/'original/state/native/bridge-token')}))
  original=path.read_bytes();result=self.run_setup(self.root)
  self.assertEqual(result.returncode,1);self.assertIn('RELOCATION_REQUIRED',result.stdout);self.assertEqual(original,path.read_bytes());self.assertFalse((native/'bridge-token').exists());self.assertFalse((self.root/'.mcp.json').exists())

@unittest.skipUnless(os.name=='nt' and shutil.which('powershell.exe'),'Windows wrapper execution')
class RecipientPowerShellTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='archjia-recipient-wrapper-');self.root=Path(self.tmp.name)/'中文 new user package';self.root.mkdir()
  for name in ('ArchJIA.Setup.ps1','ArchJIA.AutoConfigure.ps1'):shutil.copy2(ROOT/name,self.root/name)
  runtime=self.root/'runtime/python';runtime.mkdir(parents=True)
  for name in ('python.exe','python3.dll','python313.dll','python313.zip','vcruntime140.dll','vcruntime140_1.dll'):shutil.copy2(ROOT/'runtime/python'/name,runtime/name)
  (runtime/'python313._pth').write_text('python313.zip\n.\n');scripts=self.root/'scripts';scripts.mkdir()
  (scripts/'setup.py').write_text('raise SystemExit(0)\n')
  (scripts/'connect_hosts.py').write_text('''import os,sys,json
from pathlib import Path
with Path(__file__).with_name('calls.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(sys.argv[1:])+'\\n')
if sys.argv[1]=='plan':
 print(json.dumps({'selected_hosts':[] if os.environ.get('NO_HOSTS') else ['sketchup'],'cad_backend':None,'cad_executable':None}))
 raise SystemExit(2)
print(json.dumps({'ok':True,'exit_code':0}))
''')
 def tearDown(self):self.tmp.cleanup()
 def run_wrapper(self,args=(),env=None):
  return subprocess.run([shutil.which('powershell.exe'),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(self.root/'ArchJIA.AutoConfigure.ps1'),*args],env={**os.environ,**(env or {})},capture_output=True,text=True,encoding='utf-8',timeout=25)
 def calls(self):return [json.loads(x) for x in (self.root/'scripts/calls.jsonl').read_text(encoding='utf-8').splitlines()]
 def test_default_wrapper_installs_only_detected_target_and_respects_exclusion(self):
  result=self.run_wrapper(['-Exclude','revit']);self.assertEqual(result.returncode,0,result.stdout+result.stderr)
  calls=self.calls();self.assertEqual([c[0] for c in calls],['plan','deploy','connect']);self.assertIn('--auto-targets',calls[0]);self.assertIn('--exclude',calls[0]);self.assertEqual(calls[1][calls[1].index('--hosts')+1],'sketchup');self.assertNotIn('--start',calls[2])
 def test_no_host_is_pending_and_plan_never_applies(self):
  result=self.run_wrapper(env={'NO_HOSTS':'1'});self.assertEqual(result.returncode,2,result.stdout+result.stderr);self.assertEqual([c[0] for c in self.calls()],['plan'])
  (self.root/'scripts/calls.jsonl').unlink();result=self.run_wrapper(['-Plan']);self.assertEqual(result.returncode,2,result.stdout+result.stderr);self.assertEqual([c[0] for c in self.calls()],['plan'])
 def test_unreadable_plan_is_program_failure_not_pending(self):
  (self.root/'scripts/connect_hosts.py').write_text('print("not-json")\nraise SystemExit(2)\n')
  result=self.run_wrapper(['-Plan'])
  self.assertEqual(result.returncode,1,result.stdout+result.stderr)
  self.assertIn('readable setup plan',result.stderr)

if __name__=='__main__':unittest.main()
