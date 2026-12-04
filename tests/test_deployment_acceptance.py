"""Target isolation, real readiness aggregation and reversible owned deployment."""
import contextlib,hashlib,io,json,os,shutil,subprocess,sys,tempfile,types,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import connect_hosts as c,install_bridge as install,archjia,owned_components

class DeploymentAcceptanceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='archjia-deploy-');self.base=Path(self.tmp.name);self.root=self.base/'project';self.root.mkdir();self.profile=self.base/'profiles';self.profile.mkdir()
 def tearDown(self):self.tmp.cleanup()

 def test_requested_readiness_never_probes_excluded_host(self):
  calls=[]
  class Native:
   def __init__(self,root,host):self.host=host
   def call(self,method,params):
    calls.append((self.host,method));return {'ok':True,'result':{'process_id':123,'document_key':'actual-instance','mutation_ready':self.host!='blender'}}
  result=c.check_hosts(['sketchup','blender','revit'],self.root,['revit'],Native)
  self.assertEqual(result['exit_code'],2);self.assertFalse(result['modeling_ready']);self.assertEqual(set(result['hosts']),{'sketchup','blender'});self.assertFalse(any(x[0]=='revit' for x in calls))
  self.assertEqual(c.check_hosts(['sketchup'],self.root,native_factory=Native)['exit_code'],0)

 def test_default_targets_and_discovery_are_isolated(self):
  self.assertNotIn('revit',c.targets())
  with mock.patch.object(c,'registry_locations',return_value=[]) as registry,mock.patch.object(c,'processes',return_value=[]) as procs:
   result=c.discover(self.root,hosts=['blender','revit'],exclude=['revit'])
  self.assertEqual(list(result['hosts']),['blender']);registry.assert_called_once_with(['blender']);procs.assert_called_once_with(['blender'])
  with self.assertRaises(ValueError):c.targets(['revit'],['revit'])

 def test_cad_file_backend_never_probes_interactive_com(self):
  (self.root/'config').mkdir();(self.root/'config/archjia.json').write_text(json.dumps({'cad_backend':'file','cad_file_engine':'explicit-engine'}))
  import cad_file_job
  class NoNative:
   def __init__(self,*args):raise AssertionError('No interactive COM request is authorized')
  with mock.patch.object(cad_file_job,'verify_executable',return_value={'path':'explicit-engine','authenticode':{'status':'Valid'}}) as verify:
   result=c.check_hosts(['cad'],self.root,native_factory=NoNative)
  verify.assert_called_once_with('explicit-engine');self.assertEqual(result['exit_code'],0);self.assertTrue(result['requested_workflows_ready']);self.assertFalse(result['modeling_ready'])
  cad=result['hosts']['cad'];self.assertTrue(cad['file_backend_ready']);self.assertEqual(cad['interactive_com'],{'requested':False,'verified':False});self.assertFalse(cad['connected'])

 def test_file_engine_deployment_does_not_require_interactive_cad_installation(self):
  inventory={'hosts':{'cad':{'installed':False,'executables':[]}}}
  with mock.patch.object(c,'cad_file_status',return_value={'ok':True,'file_backend_ready':True,'connected':False,'modeling_ready':False}) as check:
   result=c.deploy(['cad'],self.root,inventory=inventory,cad_backend='file',cad_executable='explicit-coreconsole')
  self.assertEqual(result['exit_code'],0);check.assert_called_once_with(self.root,'explicit-coreconsole')
  self.assertFalse(result['deployments']['cad']['connected']);self.assertFalse(result['deployments']['cad']['profile_changed'])

 def test_multiversion_blender_enable_uses_each_actual_binary_version(self):
  (self.root/'bridges/blender').mkdir(parents=True);(self.root/'bridges/blender/start.py').write_text('# fixture')
  inventory={'hosts':{'blender':{'installed':True,'executables':[{'path':'portable-a/blender.exe'},{'path':'portable-b/blender.exe'}]}}}
  with mock.patch.object(c,'executable_version',side_effect=lambda path:(5,0,0,0) if 'portable-a' in path else (4,3,0,0)),mock.patch.object(install,'install_blender',return_value={'ok':True}),mock.patch.object(install,'enable_blender',return_value={'ok':True}) as enable:
   result=c.deploy(['blender'],self.root,inventory=inventory,enable_blender=True,confirmed=True)
  self.assertEqual(result['exit_code'],0)
  self.assertEqual(enable.call_args_list,[mock.call('4.3','portable-b/blender.exe',confirmed=True),mock.call('5.0','portable-a/blender.exe',confirmed=True)])
  with mock.patch.object(c,'executable_version',return_value=None),mock.patch.object(install,'install_blender') as deploy:
   result=c.deploy(['blender'],self.root,inventory=inventory,dry_run=True)
  self.assertEqual(result['exit_code'],2);self.assertEqual(result['deployments']['blender']['state'],'BLENDER_VERSION_NOT_VERIFIED');deploy.assert_not_called()

 def test_changed_identity_during_handshake_is_not_ready(self):
  class Native:
   def __init__(self,*args):pass
   def call(self,method,params):return {'ok':True,'result':{'process_id':123,'document_key':'first' if method=='bridge_status' else 'second'}}
  with mock.patch.object(c,'discover',return_value={'hosts':{'blender':{'installed':False,'running_processes':[]}}}):
   result=c.connect('blender',self.root,native_factory=Native,process_provider=lambda:[])
  self.assertFalse(result['modeling_ready']);self.assertIn('DOCUMENT_CHANGED_DURING_CHECK',result['error']['message'])

 def test_cli_has_ready_blocked_and_error_exit_meaning(self):
  for status in (0,2):
   with mock.patch.object(sys,'argv',['archjia.py','--check','--hosts','blender','--exclude','revit']),mock.patch.object(c,'check_hosts',return_value={'ok':status==0,'exit_code':status,'hosts':{}}),contextlib.redirect_stdout(io.StringIO()):
    self.assertEqual(archjia.main(),status)
  proc=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-X','utf8','-B',str(ROOT/'scripts/archjia.py'),'--check','--hosts','nonexistent'],capture_output=True,text=True,encoding='utf-8',timeout=15)
  self.assertEqual(proc.returncode,1);self.assertFalse(json.loads(proc.stdout)['ok'])

 @unittest.skipUnless(os.name=='nt' and shutil.which('powershell.exe'),'Windows PowerShell wrapper integration')
 def test_setup_preserves_pending_deployment_and_forwards_file_backend(self):
  shutil.copy2(ROOT/'ArchJIA.Setup.ps1',self.root/'ArchJIA.Setup.ps1')
  runtime=self.root/'runtime/python';runtime.mkdir(parents=True)
  for name in ('python.exe','python3.dll','python313.dll','python313.zip','vcruntime140.dll','vcruntime140_1.dll'):
   shutil.copy2(ROOT/'runtime/python'/name,runtime/name)
  (runtime/'python313._pth').write_text('python313.zip\n.\n')
  scripts=self.root/'scripts';scripts.mkdir()
  (scripts/'setup.py').write_text('raise SystemExit(0)\n')
  (scripts/'connect_hosts.py').write_text("import sys,json,os\nfrom pathlib import Path\nwith Path(__file__).with_name('calls.jsonl').open('a') as stream:stream.write(json.dumps(sys.argv[1:])+'\\n')\nraise SystemExit(int(os.environ.get('ARCHJIA_TEST_DEPLOY_CODE','2')) if sys.argv[1]=='deploy' else 0)\n")
  # Match Install ArchJIA.cmd's process-scoped policy; change no machine/user policy.
  command=[shutil.which('powershell.exe'),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(self.root/'ArchJIA.Setup.ps1'),'-Targets','cad','-CadBackend','file','-CadExecutable','F:/private-file-engine/accoreconsole.exe']
  with mock.patch.dict(os.environ,{'ARCHJIA_TEST_DEPLOY_CODE':'2'}):
   result=subprocess.run(command,capture_output=True,text=True,errors='replace',timeout=30)
  self.assertEqual(result.returncode,2,result.stdout+result.stderr)
  calls=[json.loads(x) for x in (scripts/'calls.jsonl').read_text().splitlines()]
  self.assertEqual([x[0] for x in calls],['deploy','connect'])
  for call in calls:
   self.assertEqual(call[call.index('--hosts')+1],'cad');self.assertNotIn('revit',call)
   self.assertEqual(call[call.index('--cad-backend')+1],'file');self.assertEqual(call[call.index('--cad-executable')+1],'F:/private-file-engine/accoreconsole.exe')

 def test_owned_entry_upgrade_keeps_baseline_and_rejects_manual_edits(self):
  destination=self.profile/'McNeel/Rhinoceros/8.0/scripts/ArchJIA-start.py'
  with mock.patch.object(install,'ROOT',self.root),mock.patch.dict(os.environ,{'APPDATA':str(self.profile)}):
   first=install._install_owned('rhino','8.0',destination,'first')
   second=install._install_owned('rhino','8.0',destination,'second')
   self.assertTrue(first['changed']);self.assertTrue(second['changed']);self.assertEqual(destination.read_text(),'second')
   destination.write_text('manual change')
   with self.assertRaisesRegex(ValueError,'preserved for review'):install._install_owned('rhino','8.0',destination,'third')
   self.assertEqual(destination.read_text(),'manual change')

 def _sketchup_fixture(self):
  for relative in ['LICENSE','NOTICE','THIRD_PARTY_NOTICES.md','bridges/sketchup/extension_loader.rb','bridges/sketchup/extension_main.rb','bridges/sketchup/default_startup.rb','bridges/sketchup/pairing.rb','bridges/sketchup/bridge.rb','bridges/sketchup/workbench.rb','assets/workbench/index.html']:
   path=self.root/relative;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/relative,path)
  config=self.root/'state/native';config.mkdir(parents=True);(config/'bridge-token').write_text('a'*64)
  (self.root/'config').mkdir();(self.root/'config/archjia.json').write_text(json.dumps({'product':'ArchJIA'}))
  (config/'bridge.json').write_text(json.dumps({'protocol':'archjia.bridge/1','token_file':str(config/'bridge-token'),'script_roots':[str(self.root)],'endpoints':{'sketchup':{'host':'127.0.0.1','port':19877}}}))
  plugins=self.profile/'SketchUp/SketchUp 2025/SketchUp/Plugins';plugins.mkdir(parents=True)
  env={'APPDATA':str(self.profile),'LOCALAPPDATA':str(self.profile),'ARCHJIA_SKETCHUP_PAIRING_FILE':str(self.profile/'ArchJIA/sketchup-pairing.json')}
  return plugins,env

 def _package_manifest(self,members):
  result=dict(members);name='archjia_bridge/package.json';manifest=json.loads(result[name])
  manifest['files']={path:hashlib.sha256(raw).hexdigest() for path,raw in result.items() if path!=name}
  result[name]=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode()
  return result

 def test_self_contained_sketchup_deployment_is_complete_and_idempotent(self):
  plugins,env=self._sketchup_fixture()
  with mock.patch.object(install,'ROOT',self.root),mock.patch.dict(os.environ,env):
   first=install.install_sketchup('2025');second=install.install_sketchup('2025')
  from scripts.build_sketchup_rbz import package_members
  self.assertEqual({row['path'] for row in first['members']},set(package_members(self.root)));self.assertTrue(first['changed']);self.assertFalse(second['changed'])
  self.assertTrue((plugins/'archjia_bridge/bridge.rb').is_file());self.assertTrue((plugins/'archjia_bridge/pairing.rb').is_file())
  self.assertTrue((plugins/'archjia_bridge/workbench.rb').is_file());self.assertTrue((plugins/'archjia_bridge/workbench.html').is_file())
  components=owned_components._registry(self.root)['components']
  self.assertEqual(len(components['sketchup-2025']['expected']),8)
  self.assertEqual(len(components['sketchup-2025-startup']['expected']),1)
  self.assertEqual(len(components['sketchup-2025-workbench']['expected']),2)
  loader=(plugins/'archjia_bridge.rb').read_text();self.assertNotIn(str(self.root),loader)
  restored=owned_components.restore(self.root,'sketchup-2025',confirmed=True)
  self.assertTrue(restored['ok']);self.assertFalse((plugins/'archjia_bridge.rb').exists())
  startup_restored=owned_components.restore(self.root,'sketchup-2025-startup',confirmed=True)
  self.assertTrue(startup_restored['ok']);self.assertFalse((plugins/'archjia_startup.rb').exists())
  workbench_restored=owned_components.restore(self.root,'sketchup-2025-workbench',confirmed=True)
  self.assertTrue(workbench_restored['ok']);self.assertFalse((plugins/'archjia_bridge/workbench.rb').exists());self.assertFalse((plugins/'archjia_bridge/workbench.html').exists())

 def test_sketchup_legacy_nine_member_upgrade_preserves_component_baseline(self):
  plugins,env=self._sketchup_fixture()
  import build_sketchup_rbz as rbz
  complete=rbz.package_members(self.root)
  legacy=self._package_manifest({path:raw for path,raw in complete.items() if path not in ('archjia_bridge/workbench.rb','archjia_bridge/workbench.html')})
  foreign=plugins/'other-plugin.rb';foreign.write_bytes(b'foreign plugin')
  # A pre-existing, byte-identical owned loader remains the very first
  # baseline; upgrading must not quietly reset that baseline to our release.
  (plugins/'archjia_bridge.rb').write_bytes(legacy['archjia_bridge.rb'])
  with mock.patch.object(install,'ROOT',self.root),mock.patch.dict(os.environ,env):
   with mock.patch.object(rbz,'package_members',return_value=legacy):first=install.install_sketchup('2025')
   before=owned_components._registry(self.root)['components']['sketchup-2025']
   upgrade=install.install_sketchup('2025');again=install.install_sketchup('2025')
  after=owned_components._registry(self.root)['components']['sketchup-2025']
  self.assertEqual(before['baseline'],after['baseline']);self.assertEqual({x['path'] for x in before['expected']},{x['path'] for x in after['expected']})
  self.assertEqual(len(first['members']),9);self.assertEqual(len(upgrade['members']),11);self.assertTrue(upgrade['changed']);self.assertFalse(again['changed'])
  self.assertEqual((plugins/'archjia_bridge/package.json').read_bytes(),complete['archjia_bridge/package.json'])
  owned_components.restore(self.root,'sketchup-2025',upgrade['checkpoint_id'],confirmed=True)
  owned_components.restore(self.root,'sketchup-2025-workbench',upgrade['workbench_checkpoint_id'],confirmed=True)
  self.assertEqual((plugins/'archjia_bridge/package.json').read_bytes(),legacy['archjia_bridge/package.json'])
  self.assertFalse((plugins/'archjia_bridge/workbench.rb').exists());self.assertFalse((plugins/'archjia_bridge/workbench.html').exists())
  owned_components.restore_all_baselines(self.root,confirmed=True)
  self.assertEqual((plugins/'archjia_bridge.rb').read_bytes(),legacy['archjia_bridge.rb']);self.assertEqual(foreign.read_bytes(),b'foreign plugin')

 def test_sketchup_manual_workbench_change_is_preserved_before_upgrade(self):
  plugins,env=self._sketchup_fixture()
  with mock.patch.object(install,'ROOT',self.root),mock.patch.dict(os.environ,env):
   install.install_sketchup('2025')
   path=plugins/'archjia_bridge/workbench.rb';path.write_bytes(b'manual workbench change')
   original=(plugins/'archjia_bridge/bridge.rb').read_bytes()
   with self.assertRaisesRegex(ValueError,'differs from its owned receipt'):install.install_sketchup('2025')
  self.assertEqual(path.read_bytes(),b'manual workbench change');self.assertEqual((plugins/'archjia_bridge/bridge.rb').read_bytes(),original)
  self.assertEqual(owned_components.status(self.root)['pending_count'],0)

 def test_sketchup_workbench_failure_recovers_original_groups_and_old_receipt(self):
  plugins,env=self._sketchup_fixture()
  import build_sketchup_rbz as rbz
  complete=rbz.package_members(self.root)
  legacy=self._package_manifest({path:raw for path,raw in complete.items() if path not in ('archjia_bridge/workbench.rb','archjia_bridge/workbench.html')})
  with mock.patch.object(install,'ROOT',self.root),mock.patch.dict(os.environ,env):
   with mock.patch.object(rbz,'package_members',return_value=legacy):install.install_sketchup('2025')
   receipt=self.root/'state/native/deployments/sketchup-2025.json';original_receipt=receipt.read_bytes()
   write=Path.write_bytes
   def fail_workbench(path,data):
    if path==plugins/'archjia_bridge/workbench.rb':raise OSError('injected workbench deployment failure')
    return write(path,data)
   with mock.patch.object(Path,'write_bytes',fail_workbench):
    with self.assertRaisesRegex(RuntimeError,'recovery restored'):install.install_sketchup('2025')
   self.assertEqual(receipt.read_bytes(),original_receipt)
   self.assertTrue(all((plugins/name).read_bytes()==raw for name,raw in legacy.items()))
   self.assertFalse((plugins/'archjia_bridge/workbench.rb').exists());self.assertFalse((plugins/'archjia_bridge/workbench.html').exists())
   self.assertEqual(owned_components.status(self.root)['pending_count'],0)
   recovery=json.loads(next((self.root/'state/native').glob('sketchup-deployment-recovery-*.json')).read_text())
   self.assertEqual(recovery['state'],'restored');self.assertTrue(all(x['ok'] for x in recovery['checkpoints']))
   self.assertTrue(install.install_sketchup('2025')['ok'])

 def test_sketchup_unknown_partial_write_is_preserved_and_requires_review(self):
  plugins,env=self._sketchup_fixture()
  import build_sketchup_rbz as rbz
  complete=rbz.package_members(self.root)
  legacy=self._package_manifest({path:raw for path,raw in complete.items() if path not in ('archjia_bridge/workbench.rb','archjia_bridge/workbench.html')})
  with mock.patch.object(install,'ROOT',self.root),mock.patch.dict(os.environ,env):
   with mock.patch.object(rbz,'package_members',return_value=legacy):install.install_sketchup('2025')
   write=Path.write_bytes;target=plugins/'archjia_bridge/workbench.rb'
   def partial_write(path,data):
    if path==target:
     write(path,b'unknown partial native plugin bytes')
     raise OSError('injected partial write')
    return write(path,data)
   with mock.patch.object(Path,'write_bytes',partial_write):
    with self.assertRaisesRegex(RuntimeError,'incomplete_requires_review'):install.install_sketchup('2025')
  self.assertEqual(target.read_bytes(),b'unknown partial native plugin bytes')
  self.assertTrue(all((plugins/name).read_bytes()==raw for name,raw in legacy.items()))
  state=owned_components.status(self.root);self.assertEqual(state['pending_count'],1)
  pending=[row for row in state['components'] if row['pending']]
  self.assertEqual([row['component'] for row in pending],['sketchup-2025-workbench'])
  recovery=json.loads(next((self.root/'state/native').glob('sketchup-deployment-recovery-*.json')).read_text())
  self.assertEqual(recovery['state'],'incomplete_requires_review')
  self.assertTrue(next(row for row in recovery['checkpoints'] if row['component']=='sketchup-2025-workbench')['requires_review'])

 def test_running_blender_without_bridge_never_starts_second_process(self):
  exe=self.root/'blender.exe';exe.write_bytes(b'fixture')
  class Offline:
   def __init__(self,*args):pass
   def call(self,*args):raise RuntimeError('listener unavailable')
  with mock.patch.object(install,'ROOT',self.root),mock.patch.object(install,'install_blender',return_value={'entry':'unused'}),mock.patch.object(c,'processes',return_value=[{'host':'blender','process_id':123}]),mock.patch('core.native.NativeClient',Offline),mock.patch.object(install,'_background_blender') as background:
   result=install.enable_blender('5.0',exe,confirmed=True)
  self.assertFalse(result['ok']);self.assertEqual(result['code'],'EXISTING_HOST_REQUIRES_UI');background.assert_not_called()

 def test_running_enabled_blender_probe_does_not_write_preferences_or_scene(self):
  exe=self.root/'blender.exe';exe.write_bytes(b'fixture');pref=self.profile/'userpref.blend';pref.write_bytes(b'original preferences')
  fake=types.SimpleNamespace(app=types.SimpleNamespace(version=(5,0,0),version_string='5.0.0'),utils=types.SimpleNamespace(user_resource=lambda *a,**k:str(pref)),context=types.SimpleNamespace(preferences=types.SimpleNamespace(addons={'archjia_native_bridge':object(),'other':object()})),data=types.SimpleNamespace(filepath='private.blend',is_dirty=True,objects=[]))
  class Native:
   def __init__(self,*args):pass
   def call(self,method,params):
    if method=='get_document_info':return {'ok':True,'result':{'process_id':123,'document_key':'current'}}
    path=Path(params['script_path']);namespace={};exec(compile(path.read_text(),str(path),'exec'),namespace);return {'ok':True,'result':namespace['ARCHJIA_RESULT']}
  with mock.patch.object(install,'ROOT',self.root),mock.patch.object(install,'install_blender',return_value={'entry':'unused'}),mock.patch.object(c,'processes',return_value=[{'host':'blender','process_id':123}]),mock.patch('core.native.NativeClient',Native),mock.patch.dict(sys.modules,{'bpy':fake}),mock.patch.object(install,'_background_blender') as background:
   result=install.enable_blender('5.0',exe,confirmed=True)
  self.assertTrue(result['ok']);self.assertTrue(result['already_enabled']);self.assertFalse(result['preferences_changed']);self.assertEqual(pref.read_bytes(),b'original preferences');background.assert_not_called()

 def test_rhino8_and_older_runtime_routes_use_actual_executable_version(self):
  exe=self.root/'Rhino.exe';exe.write_bytes(b'fixture');(self.root/'bridges/rhino').mkdir(parents=True);(self.root/'bridges/rhino/start.py').write_text('#! python 3\n')
  with mock.patch.object(c,'executable_major',return_value=8):self.assertIn('ScriptEditor',c.launch_command('rhino',exe,self.root)[-1])
  with mock.patch.object(c,'executable_major',return_value=7):self.assertIn('RunPythonScript',c.launch_command('rhino',exe,self.root)[-1])
  with mock.patch.object(c,'executable_major',return_value=None):
   with self.assertRaisesRegex(ValueError,'VERSION_UNKNOWN'):c.launch_command('rhino',exe,self.root)

 def test_sketchup_startup_path_with_spaces_and_existing_session_protection(self):
  project=self.base/'Project With Spaces';startup=project/'bridges/sketchup/start.rb';startup.parent.mkdir(parents=True);startup.write_text('# own bootstrap fixture\n')
  executable=self.base/'Application With Spaces/SketchUp.exe';executable.parent.mkdir();executable.write_bytes(b'fixture')
  plugin=self.profile/'SketchUp/SketchUp 2025/SketchUp/Plugins/other-plugin.rb';plugin.parent.mkdir(parents=True);plugin.write_bytes(b'preserve foreign plugin')
  self.assertEqual(c.launch_command('sketchup',executable,project),[str(executable.resolve()),'-RubyStartup',str(startup.resolve())])
  class Offline:
   def __init__(self,*args):pass
   def call(self,*args):raise RuntimeError('Existing session bridge unavailable')
  child=mock.Mock(side_effect=AssertionError('Must not create another SketchUp process'))
  with mock.patch.object(c,'registry_locations',return_value=[]):
   result=c.connect('sketchup',project,start=True,confirmed=True,executable=executable,process_provider=lambda:[{'host':'sketchup','process_id':321,'path':str(executable)}],popen=child,native_factory=Offline)
  self.assertEqual(result['code'],'EXISTING_HOST_REQUIRES_UI');self.assertFalse(result['modeling_ready']);child.assert_not_called()
  startup.unlink()
  with self.assertRaisesRegex(ValueError,'HOST_ADAPTER_MISSING'):c.launch_command('sketchup',executable,project)
  self.assertEqual(plugin.read_bytes(),b'preserve foreign plugin')

if __name__=='__main__':unittest.main()
