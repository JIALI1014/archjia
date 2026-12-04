"""Reviewed removal exercises only independent temporary installation roots."""
import hashlib,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import lifecycle,maintenance,owned_components as owned,remove_installation as removal

class RemovalTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-remove-');self.base=Path(self.temp.name).resolve();self.root=self.base/'安装 中文 space';self.root.mkdir();self.backup=self.base/'外置备份';self.plan_file=self.base/'review.json'
  self.owned={'core/file.py':b'print("owned")\n','runtime/python/python.exe':b'owned fixture, not executed','skills/example/SKILL.md':b'# example\n','README.md':b'ArchJIA preview\n'}
  for name,raw in self.owned.items():self.file(self.root/name,raw)
  self.file(self.root/'jobs/work.skp',b'user model');self.file(self.root/'notes.txt',b'user notes')
  self.file(self.root/'.mcp.json',b'{"mcpServers":{"archjia":{"command":"old"},"foreign":{"command":"preserve"}}}')
  self.file(self.root/'.codex/config.toml',b'[mcp_servers.foreign]\ncommand="preserve"\n')
  native=self.root/'state/native';self.file(native/'bridge-token',b'a'*64)
  self.file(native/'bridge.json',removal.encoded({'protocol':'archjia.bridge/1','token_file':str(native/'bridge-token')}))
  self.profile=self.base/'profile';self.profile.mkdir();self.loader=self.profile/'owned.rb';self.loader.write_bytes(b'original')
  c=owned.capture(self.root,'test-loader',[str(self.loader)],[str(self.profile)]);self.loader.write_bytes(b'installed');owned.record_after(self.root,c['checkpoint_id'])
  self.write_manifest()
 def tearDown(self):self.temp.cleanup()
 def file(self,path,data):path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
 def write_manifest(self,extra=()):
  records=[{'path':name,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)} for name,raw in self.owned.items()]+list(extra)
  self.file(self.root/'package-manifest.json',removal.encoded({'schema_version':'archjia-distribution/1','product':'ArchJIA','version':'test','files':records}));self.file(self.root/'checksums.sha256',b'recorded package metadata')
 def preview(self,revoke=False):return removal.plan(self.root,self.backup,revoke,self.plan_file)
 def execute(self,review=None):
  review=review or self.preview();return removal.apply(review['plan_path'],review['plan_sha256'],True)
 def test_preview_then_external_backup_and_remove_preserves_models_unknown_and_other_config(self):
  review=self.preview(True);self.assertFalse(self.backup.exists());self.assertEqual(self.loader.read_bytes(),b'installed')
  result=self.execute(review);self.assertTrue(result['ok']);self.assertTrue(result['disk_credential_removed']);self.assertFalse(result['running_listener_credentials_revoked'])
  self.assertEqual(self.loader.read_bytes(),b'original');self.assertEqual((self.root/'jobs/work.skp').read_bytes(),b'user model');self.assertEqual((self.root/'notes.txt').read_bytes(),b'user notes')
  for name,raw in self.owned.items():self.assertFalse((self.root/name).exists());self.assertEqual((self.backup/'payload'/name).read_bytes(),raw)
  self.assertEqual((self.backup/'payload/state/native/bridge-token').read_bytes(),b'a'*64)
  settings=json.loads((self.root/'.mcp.json').read_text());self.assertTrue(settings['mcpServers']['archjia']['disabled']);self.assertEqual(settings['mcpServers']['foreign']['command'],'preserve')
  receipt=removal.load(result['receipt_path']);self.assertEqual(receipt['state'],'owned_payload_removed');self.assertTrue(self.root.is_dir());self.assertTrue((self.backup/'protected-state/state/owned-components/registry.json').is_file())
 def test_no_confirmation_wrong_hash_and_changed_payload_are_zero_write(self):
  review=self.preview();before=self.loader.read_bytes()
  for confirmed,sha in ((False,review['plan_sha256']),(True,'0'*64)):
   with self.assertRaises(ValueError):removal.apply(self.plan_file,sha,confirmed)
  (self.root/'core/file.py').write_bytes(b'user edit')
  with self.assertRaisesRegex(ValueError,'targets changed'):self.execute(review)
  self.assertEqual(self.loader.read_bytes(),before);self.assertFalse(self.backup.exists())
 def test_changed_owned_host_component_refuses_before_payload_or_backup(self):
  review=self.preview();self.loader.write_bytes(b'manual edit')
  with self.assertRaisesRegex(ValueError,'changed'):self.execute(review)
  self.assertFalse(self.backup.exists());self.assertTrue((self.root/'core/file.py').exists())
 def test_manifest_models_and_modified_payload_preserved(self):
  path=self.root/'assets/model.dwg';self.file(path,b'protected model')
  self.write_manifest([{'path':'assets/model.dwg','sha256':hashlib.sha256(b'protected model').hexdigest(),'bytes':len(b'protected model')}]);(self.root/'README.md').write_bytes(b'custom readme')
  self.execute();self.assertEqual(path.read_bytes(),b'protected model');self.assertEqual((self.root/'README.md').read_bytes(),b'custom readme')
 def test_forged_new_hash_cannot_expand_removal_to_unknown_file(self):
  review=self.preview();value=removal.load(self.plan_file);value['files'].append({'path':'notes.txt',**removal.regular(self.root/'notes.txt'),'kind':'package-payload'});self.plan_file.write_bytes(removal.encoded(value))
  with self.assertRaisesRegex(ValueError,'targets changed'):removal.apply(self.plan_file,hashlib.sha256(self.plan_file.read_bytes()).hexdigest(),True)
  self.assertEqual((self.root/'notes.txt').read_bytes(),b'user notes');self.assertFalse(self.backup.exists())
 def test_external_backup_must_be_new_unlinked_and_outside_installation(self):
  for target in (self.root/'backup',self.base,self.root.parent):
   with self.assertRaises(ValueError):removal.plan(self.root,target)
  self.assertEqual(self.loader.read_bytes(),b'installed')
 def test_backup_io_failure_precedes_host_restore_and_all_deletions(self):
  review=self.preview()
  with mock.patch.object(removal,'_copy_verified',side_effect=OSError('injected backup failure')):
   with self.assertRaisesRegex(OSError,'backup failure'):self.execute(review)
  self.assertEqual(self.loader.read_bytes(),b'installed');self.assertTrue((self.root/'core/file.py').exists());self.assertEqual(removal.load(self.backup/'removal-receipt.json')['removed_files'],[])
 def test_host_restore_failure_does_not_enter_payload_deletion(self):
  review=self.preview();original=maintenance.uninstall_loader
  def fail(root,confirmed=False):
   if confirmed:raise OSError('injected host restore failure')
   return original(root,False)
  with mock.patch.object(maintenance,'uninstall_loader',side_effect=fail):
   with self.assertRaisesRegex(OSError,'host restore'):self.execute(review)
  self.assertEqual(self.loader.read_bytes(),b'installed');self.assertTrue((self.root/'core/file.py').exists());self.assertEqual(removal.load(self.backup/'removal-receipt.json')['removed_files'],[])
 def test_self_runtime_lock_leaves_partial_receipt_with_verified_backup(self):
  review=self.preview();original=removal._delete_file
  def locked(path):
   if path.name=='python.exe':raise PermissionError('injected running Python lock')
   original(path)
  with mock.patch.object(removal,'_delete_file',side_effect=locked):
   with self.assertRaisesRegex(PermissionError,'Python lock'):self.execute(review)
  receipt=removal.load(self.backup/'removal-receipt.json');self.assertFalse(receipt['ok']);self.assertEqual(receipt['state'],'incomplete_requires_review');self.assertTrue((self.root/'runtime/python/python.exe').exists());self.assertEqual((self.backup/'payload/core/file.py').read_bytes(),self.owned['core/file.py']);self.assertEqual((self.root/'jobs/work.skp').read_bytes(),b'user model')
  with self.assertRaisesRegex(ValueError,'NEW'):self.execute(review)
 @unittest.skipUnless(os.name=='nt','Windows junction contract')
 def test_manifest_directory_junction_refuses_outside_target(self):
  directory=self.root/'runtime';shutil.rmtree(directory);outside=self.base/'foreign runtime';outside.mkdir();foreign=outside/'important.py';foreign.write_bytes(b'foreign')
  quote=lambda p:"'"+str(p).replace("'","''")+"'";subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(directory)+' -Target '+quote(outside)+' | Out-Null'],check=True,capture_output=True)
  try:
   with self.assertRaises(lifecycle.LifecycleError):self.preview()
   self.assertEqual(foreign.read_bytes(),b'foreign');self.assertFalse(self.backup.exists())
  finally:directory.rmdir()
 def test_unknown_new_file_created_after_preview_is_preserved(self):
  review=self.preview();self.file(self.root/'core/new-user.py',b'late user work');self.execute(review);self.assertEqual((self.root/'core/new-user.py').read_bytes(),b'late user work')

class RestoreGroupFailureTests(unittest.TestCase):
 def test_registry_commit_failure_keeps_pending_restore_and_blocks_healthy_snapshot(self):
  with tempfile.TemporaryDirectory(prefix='archjia-commit-') as temp:
   base=Path(temp);root=base/'installation';root.mkdir();profile=base/'profile';profile.mkdir();path=profile/'loader.rb';path.write_bytes(b'original')
   check=owned.capture(root,'single',[str(path)],[str(profile)]);path.write_bytes(b'installed');owned.record_after(root,check['checkpoint_id'])
   original=owned._save;registry_writes=[]
   def fail(root,relative,value):
    if relative=='state/owned-components/registry.json':
     registry_writes.append(relative)
     if len(registry_writes)==2:raise OSError('injected registry commit failure')
    return original(root,relative,value)
   with mock.patch.object(owned,'_save',side_effect=fail),self.assertRaisesRegex(OSError,'registry commit'):owned.restore(root,'single',confirmed=True)
   self.assertEqual(path.read_bytes(),b'original');self.assertEqual(owned.status(root)['pending_count'],1)
   receipt=removal.load(next((root/'state/owned-components/recovery').glob('*/receipt.json')));self.assertTrue(receipt['registry_commit_failed']);self.assertEqual(receipt['state'],'incomplete_requires_review')
   with self.assertRaisesRegex(ValueError,'pending'):lifecycle.snapshot(root)
   with self.assertRaisesRegex(ValueError,'prior component'):owned.capture(root,'single',[str(path)],[str(profile)])
   with self.assertRaisesRegex(ValueError,'pending'):owned.restore(root,'single',confirmed=True)
 def test_restore_and_recovery_failures_preserve_pending_and_foreign_model(self):
  with tempfile.TemporaryDirectory(prefix='archjia-recovery-') as temp:
   base=Path(temp);root=base/'installation';root.mkdir();profile=base/'profile';profile.mkdir();loader=profile/'loader.rb';pref=profile/'userpref.blend';loader.write_bytes(b'original-loader');pref.write_bytes(b'original-pref')
   model=profile/'work.blend';model.write_bytes(b'foreign model')
   check=owned.capture(root,'two',[str(loader),{'path':str(pref),'kind':'preferences'}],[str(profile)]);loader.write_bytes(b'installed-loader');pref.write_bytes(b'installed-pref');owned.record_after(root,check['checkpoint_id'])
   original=owned._replace
   def fail(path,wanted,data,expected,identifier):
    if path==pref or identifier.endswith('-recovery'):raise OSError('injected restore/recovery lock')
    return original(path,wanted,data,expected,identifier)
   with mock.patch.object(owned,'_replace',side_effect=fail),self.assertRaisesRegex(OSError,'lock'):owned.restore(root,'two',confirmed=True)
   self.assertEqual(model.read_bytes(),b'foreign model');self.assertEqual(owned.status(root)['pending_count'],1)
   receipt=removal.load(next((root/'state/owned-components/recovery').glob('*/receipt.json')));self.assertEqual(receipt['state'],'incomplete_requires_review');self.assertTrue(receipt['recovery_conflicts'])
   with self.assertRaisesRegex(ValueError,'pending'):lifecycle.snapshot(root)
 def test_second_component_failure_records_partial_group_without_claiming_atomic_restore(self):
  with tempfile.TemporaryDirectory(prefix='archjia-group-') as temp:
   base=Path(temp);root=base/'installation';root.mkdir();profile=base/'profile';profile.mkdir()
   paths=[]
   for name in ('a','b'):
    path=profile/(name+'.rb');path.write_bytes(b'original');check=owned.capture(root,name,[str(path)],[str(profile)]);path.write_bytes(b'installed');owned.record_after(root,check['checkpoint_id']);paths.append(path)
   original=owned._restore
   def fail(root,component,*args,**kwargs):
    if component=='b':raise OSError('injected second component failure')
    return original(root,component,*args,**kwargs)
   with mock.patch.object(owned,'_restore',side_effect=fail),self.assertRaisesRegex(OSError,'second component'):owned.restore_all_baselines(root,True)
   receipt=removal.load(next((root/'state/owned-components/recovery').glob('*/group-receipt.json')))
   self.assertEqual(receipt['state'],'incomplete_requires_review');self.assertFalse(receipt['whole_group_atomic']);self.assertEqual([p['component'] for p in receipt['completed']],['a']);self.assertEqual(receipt['current_component'],'b');self.assertEqual(paths[0].read_bytes(),b'original');self.assertEqual(paths[1].read_bytes(),b'installed')

if __name__=='__main__':unittest.main()
