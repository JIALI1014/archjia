import hashlib,json,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'tests'),str(ROOT)]
import managed_install as m,owned_components as owned,install_bridge,remove_installation as removal
from core import managed_runtime as native
from core.native import NativeClient,NativeError
from phase3_fixtures import source,package,write

class StagingPromotionTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-promotion-test-');self.base=Path(self.temp.name).resolve()
  self.stage=self.base/'staging';self.stage.mkdir();(self.stage/'package-manifest.json').write_bytes(b'{"verified":true}')
  self.target=self.base/'versions'/'candidate';self.target.parent.mkdir();self.digest=m.sha(self.stage/'package-manifest.json')
 def tearDown(self):self.temp.cleanup()
 @staticmethod
 def denied(code):
  error=PermissionError('Injected Windows rename failure');error.winerror=code;return error
 @unittest.skipUnless(os.name=='nt','Windows transient handle errors')
 def test_transient_windows_errors_retry_only_the_same_rename(self):
  original=Path.rename;calls=[];errors=[self.denied(c) for c in (5,32,33)]
  def rename(path,target):
   calls.append((path,target))
   if errors:raise errors.pop(0)
   return original(path,target)
  with mock.patch.object(Path,'rename',autospec=True,side_effect=rename),mock.patch.object(m.time,'sleep') as sleep:
   result=m._promote_staging(self.stage,self.target,self.digest)
  self.assertEqual(calls,[(self.stage,self.target)]*4);self.assertEqual(result,{'rename_attempts':4,'transient_windows_errors':[5,32,33],'automatic_apply_replay':False})
  self.assertEqual([c.args[0] for c in sleep.call_args_list],[.1,.2,.4]);self.assertFalse(self.stage.exists());self.assertEqual(m.sha(self.target/'package-manifest.json'),self.digest)
 @unittest.skipUnless(os.name=='nt','Windows transient handle errors')
 def test_persistent_access_denied_is_bounded_and_preserves_stage(self):
  error=self.denied(5)
  with mock.patch.object(Path,'rename',side_effect=error) as rename,mock.patch.object(m.time,'sleep') as sleep:
   with self.assertRaises(PermissionError) as raised:m._promote_staging(self.stage,self.target,self.digest)
  self.assertIs(raised.exception,error);self.assertEqual(rename.call_count,5);self.assertEqual([c.args[0] for c in sleep.call_args_list],[.1,.2,.4,.8]);self.assertTrue(self.stage.is_dir());self.assertFalse(self.target.exists())
 def test_non_windows_or_non_transient_error_is_not_retried(self):
  for error in (OSError('ordinary failure'),self.denied(2)):
   with self.subTest(error=error),mock.patch.object(Path,'rename',side_effect=error) as rename,mock.patch.object(m.time,'sleep') as sleep:
    with self.assertRaises(OSError) as raised:m._promote_staging(self.stage,self.target,self.digest)
    self.assertIs(raised.exception,error);self.assertEqual(rename.call_count,1);sleep.assert_not_called()
 @unittest.skipUnless(os.name=='nt','Windows transient handle errors')
 def test_destination_appearing_during_wait_is_preserved(self):
  def appeared(delay):self.target.mkdir();(self.target/'user-model.skp').write_bytes(b'preserved unknown model')
  with mock.patch.object(Path,'rename',side_effect=self.denied(32)) as rename,mock.patch.object(m.time,'sleep',side_effect=appeared):
   with self.assertRaisesRegex(ValueError,'destination appeared'):m._promote_staging(self.stage,self.target,self.digest)
  self.assertEqual(rename.call_count,1);self.assertEqual((self.target/'user-model.skp').read_bytes(),b'preserved unknown model');self.assertTrue(self.stage.is_dir())
 @unittest.skipUnless(os.name=='nt','Windows transient handle errors')
 def test_stage_replaced_during_wait_is_not_promoted(self):
  original=Path.rename;preserved=self.base/'preserved-stage'
  def replaced(delay):original(self.stage,preserved);self.stage.mkdir();(self.stage/'package-manifest.json').write_bytes((preserved/'package-manifest.json').read_bytes())
  with mock.patch.object(Path,'rename',side_effect=self.denied(5)) as rename,mock.patch.object(m.time,'sleep',side_effect=replaced):
   with self.assertRaisesRegex(ValueError,'staging identity changed'):m._promote_staging(self.stage,self.target,self.digest)
  self.assertEqual(rename.call_count,1);self.assertFalse(self.target.exists());self.assertTrue(preserved.is_dir())
 @unittest.skipUnless(os.name=='nt','Windows transient handle errors')
 def test_manifest_changed_during_wait_is_not_promoted(self):
  def changed(delay):(self.stage/'package-manifest.json').write_bytes(b'{"unknown":true}')
  with mock.patch.object(Path,'rename',side_effect=self.denied(33)) as rename,mock.patch.object(m.time,'sleep',side_effect=changed):
   with self.assertRaisesRegex(ValueError,'staging identity changed'):m._promote_staging(self.stage,self.target,self.digest)
  self.assertEqual(rename.call_count,1);self.assertFalse(self.target.exists());self.assertEqual((self.stage/'package-manifest.json').read_bytes(),b'{"unknown":true}')

class ManagedInstallTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-managed-test-');self.base=Path(self.temp.name).resolve();self.src=source(self.base/'source');self.built=package(self.base,self.src);self.home=self.base/'托管 安装';self.extra_homes=[];self.install(self.built)
 def tearDown(self):
  for home in (self.home,*self.extra_homes):
   for path in home.glob('versions/*'):
    for name in ('config','jobs','state/native'):
     link=path/name
     if native.linked(link):self.assertTrue(link.resolve().is_relative_to(self.base));m.unlink(link)
  self.temp.cleanup()
 def install(self,built,checker=m.health):
  plan=m.plan(built['zip'],self.home);return m.apply(plan['plan_path'],plan['sha256'],True,checker)
 def current(self):return self.home/'versions'/m.read(self.home/'active.json')['slot']
 def next_package(self,broken=False):
  src=source(self.base/'source-next','0.4.3-preview.2',broken);return package(self.base,src,'0.4.3-preview.2','next')
 def test_real_embedded_runtime_slot_identity_and_stable_data(self):
  root=self.current();health=m.health(root);self.assertEqual(Path(health['python']),root/'runtime/python/python.exe');self.assertEqual(Path(health['python_dll']),root/'runtime/python/python313.dll');self.assertEqual(native.status(root,'blender')['state'],'pending')
  self.assertEqual((root/'jobs').resolve(),self.home/'data/jobs');self.assertFalse(native.status(root,'blender')['required'] is False)
 def test_successful_upgrade_and_explicit_joint_rollback_preserve_private_data(self):
  old=self.current();token=(self.home/'data/state/native/bridge-token').read_bytes();write(self.home/'data/jobs/user.blend',b'user model');cfg=(self.home/'data/config/archjia.json').read_bytes()
  self.install(self.next_package());new=self.current();self.assertNotEqual(old,new)
  self.assertEqual(native.status(old,'blender')['state'],'inactive_managed_slot');self.assertTrue(native.status(new,'blender')['required']);m.rollback(self.home,True)
  self.assertEqual(self.current(),old);self.assertEqual((self.home/'data/state/native/bridge-token').read_bytes(),token);self.assertEqual((self.home/'data/config/archjia.json').read_bytes(),cfg);self.assertEqual((self.home/'data/jobs/user.blend').read_bytes(),b'user model')
 def test_dependency_import_failure_before_activation_keeps_old_pointer_and_runtime(self):
  before=(self.home/'active.json').read_bytes();cfg=(self.home/'data/state/native/bridge.json').read_bytes()
  with self.assertRaisesRegex(ValueError,'HEALTH_FAILED'):self.install(self.next_package(True))
  self.assertEqual((self.home/'active.json').read_bytes(),before);self.assertEqual((self.home/'data/state/native/bridge.json').read_bytes(),cfg);self.assertTrue(m.health(self.current())['ok'])
 def failed_first_install(self):
  home=self.base/'首次安装 失败后重试';self.extra_homes.append(home);broken=self.next_package(True);review=m.plan(broken['zip'],home)
  with self.assertRaisesRegex(ValueError,'HEALTH_FAILED'):m.apply(review['plan_path'],review['sha256'],True)
  receipt=home/'transactions'/Path(review['plan_path']).parent.name/'receipt.json'
  self.assertEqual(m.read(receipt)['state'],'failed_before_activation');self.assertFalse((home/'managed.json').exists());self.assertFalse((home/'data').exists())
  return home,receipt
 def test_first_real_import_failure_can_retry_valid_package_at_same_owned_root(self):
  home,receipt=self.failed_first_install();before=receipt.read_bytes();original_token=(self.home/'data/state/native/bridge-token').read_bytes()
  review=m.plan(self.built['zip'],home);self.assertRegex(review['sha256'],'^[0-9a-f]{64}$');result=m.apply(review['plan_path'],review['sha256'],True)
  self.assertTrue(result['ok']);self.assertEqual(receipt.read_bytes(),before);root=home/'versions'/m.read(home/'active.json')['slot'];healthy=m.health(root)
  self.assertEqual(Path(healthy['python']),root/'runtime/python/python.exe');self.assertEqual(native.status(root,'blender')['state'],'pending');self.assertEqual((self.home/'data/state/native/bridge-token').read_bytes(),original_token)
 def test_failed_first_install_unknown_root_or_nested_evidence_blocks_retry_without_writes(self):
  home,receipt=self.failed_first_install();marker=home/'bootstrap.json';before={str(p):p.read_bytes() for p in (receipt,marker)}
  # Inject each unknown file AFTER the recorded failure, then remove only that
  # exact fixture file. Existing evidence and original installation stay intact.
  for path in (home/'user-model.skp',home/'transactions/user-model.skp',home/'staging/user-model.skp'):
   path.write_bytes(b'preserved unknown user model')
   with self.subTest(path=path),self.assertRaisesRegex(ValueError,'(?i)(unknown|changed)'):m.plan(self.built['zip'],home)
   self.assertTrue(path.is_file());self.assertEqual(path.read_bytes(),b'preserved unknown user model')
   for name,raw in before.items():self.assertEqual(Path(name).read_bytes(),raw)
   path.unlink()
  reviewed=m.plan(self.built['zip'],home);unknown=home/'staging/late-user-model.skp';unknown.write_bytes(b'late file')
  with self.assertRaisesRegex(ValueError,'(?i)(unknown|changed)'):m.apply(reviewed['plan_path'],reviewed['sha256'],True)
  self.assertEqual(unknown.read_bytes(),b'late file')
  for name,raw in before.items():self.assertEqual(Path(name).read_bytes(),raw)
 def test_post_switch_failure_restores_old_code_runtime_and_pending_gate(self):
  old=self.current();cfg=(self.home/'data/state/native/bridge.json').read_bytes();token=(self.home/'data/state/native/bridge-token').read_bytes();before=hashlib.sha256((self.home/'data/config/archjia.json').read_bytes()).hexdigest();calls=[]
  def fail(root):
   result=m.health(root);calls.append(str(root))
   if Path(root).parent.name=='versions' and Path(root)!=old:raise ValueError('injected post activation dependency failure')
   return result
  with self.assertRaisesRegex(ValueError,'injected'):self.install(self.next_package(),fail)
  self.assertEqual(self.current(),old);self.assertEqual((self.home/'data/state/native/bridge.json').read_bytes(),cfg);self.assertEqual((self.home/'data/state/native/bridge-token').read_bytes(),token);self.assertEqual(hashlib.sha256((self.home/'data/config/archjia.json').read_bytes()).hexdigest(),before);self.assertTrue(m.health(old)['ok']);self.assertEqual(native.status(old,'blender')['state'],'pending')
 def test_inactive_old_client_and_stable_data_cannot_write_before_socket(self):
  old=self.current();self.install(self.next_package())
  for root in (old,self.current(),self.home/'data'):
   with self.subTest(root=root),mock.patch('core.native.socket.create_connection') as connection:
    with self.assertRaises(NativeError) as e:NativeClient(root,'blender')._send('create_box',{'confirmed':True},{'process_id':5,'document_key':'d'*64})
    self.assertEqual(e.exception.code,'MANAGED_RUNTIME_VERIFICATION_REQUIRED');connection.assert_not_called()
 def test_controller_component_context_preserves_original_baseline_across_slots(self):
  profile=self.base/'profile';profile.mkdir();loader=profile/'owned.py';loader.write_bytes(b'original');root=self.current()
  with mock.patch.object(install_bridge,'ROOT',root),self.assertRaisesRegex(ValueError,'CONTROLLER_REQUIRED'):install_bridge.install_rhino('8.0')
  with m.component_context(root):
   check=owned.capture(root,'test',[str(loader)],[str(profile)]);loader.write_bytes(b'first');owned.record_after(root,check['checkpoint_id'])
  self.install(self.next_package());new=self.current()
  with m.component_context(new):
   second=owned.capture(new,'test',[str(loader)],[str(profile)]);loader.write_bytes(b'second');owned.record_after(new,second['checkpoint_id']);self.assertEqual(owned.status(new)['components'][0]['baseline'],check['checkpoint_id'])
  m.deactivate(self.home,True);self.assertEqual(loader.read_bytes(),b'original');self.assertEqual(native.status(new,'blender')['state'],'inactive_managed_slot')
 def test_registration_preserves_other_project_configuration_and_requires_explicit_choice(self):
  project=self.base/'design';project.mkdir();write(project/'.mcp.json',{'mcpServers':{'foreign':{'command':'keep'}}});(project/'.codex').mkdir();(project/'.codex/config.toml').write_text('[mcp_servers.foreign]\ncommand="keep"\n',encoding='utf-8')
  with self.assertRaises(ValueError):m.register(self.home,project,confirmed=False)
  result=m.register(self.home,project,confirmed=True);self.assertFalse(result['ai_client_loaded_verified']);self.assertEqual(json.loads((project/'.mcp.json').read_text(encoding='utf-8'))['mcpServers']['foreign']['command'],'keep');self.assertIn('[mcp_servers.foreign]',(project/'.codex/config.toml').read_text(encoding='utf-8'))
  artifact=self.base/'user-mcp.json';result=m.register(self.home,user_artifact=artifact,confirmed=True);self.assertFalse(result['user_configuration_applied'])
 def test_full_managed_removal_preview_and_external_execution_preserve_model(self):
  write(self.home/'data/jobs/user.skp',b'user model');plan=removal.plan(self.home,self.base/'external-backup',True,self.base/'removal-plan.json');self.assertTrue(plan['remove_files']>0)
  result=removal.apply(plan['plan_path'],plan['plan_sha256'],True);self.assertTrue(result['ok']);self.assertEqual((self.home/'data/jobs/user.skp').read_bytes(),b'user model');self.assertTrue(m.read(self.home/'active.json')['disabled']);self.assertFalse((self.current()/'runtime/python/python.exe').exists())
 @unittest.skipUnless(os.name=='nt','Windows own-runtime lock')
 def test_own_python_cli_queues_external_worker_and_completes_after_parent_exit(self):
  target=Path(self.built['directory']);backup=self.base/'self-removal-backup';plan_file=self.base/'self-removal.json';profile=self.base/'private-profile';profile.mkdir();scratch=self.base/'worker-temp';scratch.mkdir()
  env={**os.environ,'APPDATA':str(profile),'LOCALAPPDATA':str(profile),'TEMP':str(scratch),'TMP':str(scratch),'PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1'}
  with mock.patch.dict(os.environ,env):plan=removal.plan(target,backup,False,plan_file)
  process=subprocess.run([str(target/'runtime/python/python.exe'),'-B',str(target/'scripts/remove_installation.py'),'apply','--plan',str(plan_file),'--sha256',plan['plan_sha256'],'--confirmed'],cwd=str(target),env=env,capture_output=True,timeout=30)
  self.assertEqual(process.returncode,0,process.stderr.decode('utf-8',errors='replace'));queued=json.loads(process.stdout.decode('utf-8-sig'));self.assertFalse(queued['removal_completed']);result_file=Path(queued['worker_result']);deadline=time.monotonic()+45
  while not result_file.exists() and time.monotonic()<deadline:time.sleep(.1)
  self.assertTrue(result_file.exists(),queued);result=json.loads(result_file.read_text(encoding='utf-8'));self.assertTrue(result['ok'],result);self.assertFalse((target/'runtime/python/python.exe').exists());self.assertTrue((backup/'removal-receipt.json').is_file())
  import ctypes
  kernel=ctypes.WinDLL('kernel32');kernel.OpenProcess.restype=ctypes.c_void_p;kernel.WaitForSingleObject.argtypes=(ctypes.c_void_p,ctypes.c_uint32);kernel.CloseHandle.argtypes=(ctypes.c_void_p,)
  handle=kernel.OpenProcess(0x100000,False,queued['worker_pid'])
  if handle:
   try:self.assertEqual(kernel.WaitForSingleObject(handle,10000),0)
   finally:kernel.CloseHandle(handle)
if __name__=='__main__':unittest.main()
