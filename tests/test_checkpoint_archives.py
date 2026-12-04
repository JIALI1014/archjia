"""Exact external checkpoint units, rollback compatibility and failure recovery."""
import contextlib,copy,hashlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT)]
import lifecycle,owned_components as owned,managed_install as managed,relocate

class CheckpointArchiveTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-checkpoint-vault-');self.base=Path(self.temp.name).resolve();self.root=self.base/'project';self.root.mkdir();self.profile=self.base/'profile';self.profile.mkdir();self.loader=self.profile/'owned.rb';self.loader.write_bytes(b'original bytes')
  (self.root/'core').mkdir();(self.root/'core/value.py').write_text('value=1\n',encoding='utf-8');(self.root/'scripts').mkdir()
  (self.root/'scripts/owned_components.py').write_text('ARCHIVE_READER_VERSION=1\n',encoding='utf-8');(self.root/'scripts/lifecycle.py').write_text('ARCHIVED_CHECKPOINT_ROLLBACK_GUARD_VERSION=1\n',encoding='utf-8')
  captured=owned.capture(self.root,'test-loader',[str(self.loader)],[str(self.profile)]);self.identifier=captured['checkpoint_id'];self.loader.write_bytes(b'installed bytes');owned.record_after(self.root,self.identifier)
  self.folder=self.root/'state/owned-components/checkpoints'/self.identifier;self.original={p.name:p.read_bytes() for p in self.folder.iterdir()};self.registry=(self.root/'state/owned-components/registry.json').read_bytes();self.links=[]
 def tearDown(self):
  for link in reversed(self.links):
   if managed.native.linked(link):self.assertTrue(link.resolve().is_relative_to(self.base));managed.unlink(link)
  self.temp.cleanup()
 def archive(self):
  plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'archive-plan.json',self.base/'vault')
  result=owned.checkpoint_archive_apply(plan['plan_path'],plan['sha256'],True);self.assertTrue(result['ok']);return result
 def test_complete_unit_archive_restore_and_snapshot_references(self):
  self.archive();self.assertFalse(self.folder.exists());self.assertEqual((self.root/'state/owned-components/registry.json').read_bytes(),self.registry)
  external=self.base/'vault/checkpoints'/self.identifier;self.assertEqual({p.name:p.read_bytes() for p in external.iterdir()},self.original)
  references=owned.snapshot_references(self.root);self.assertEqual(references[0]['checkpoint_id'],self.identifier)
  snapshot=lifecycle.snapshot(self.root);manifest=json.loads(Path(snapshot['manifest_path']).read_text(encoding='utf-8'));self.assertEqual(manifest['owned_components'],references)
  owned.restore(self.root,'test-loader',confirmed=True);self.assertEqual(self.loader.read_bytes(),b'original bytes');self.assertTrue(owned.status(self.root)['ok'])
  owned.restore_all_baselines(self.root,True);self.assertEqual(self.loader.read_bytes(),b'original bytes')
 def test_materialization_restores_original_paths_and_allows_old_reader_rollback(self):
  source=self.root/'scripts/owned_components.py';source.write_text('LEGACY_READER=1\n',encoding='utf-8');old=lifecycle.snapshot(self.root)
  source.write_text('ARCHIVE_READER_VERSION=1\n',encoding='utf-8');self.archive();before=source.read_bytes();snapshots=set((self.root/'state/snapshots').iterdir())
  with self.assertRaisesRegex(ValueError,'ARCHIVED_CHECKPOINT_READER_REQUIRED'):lifecycle.rollback(old['snapshot_id'],self.root)
  self.assertEqual(source.read_bytes(),before);self.assertEqual(set((self.root/'state/snapshots').iterdir()),snapshots)
  plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'materialize-plan.json',materialize=True);self.assertTrue(owned.checkpoint_archive_apply(plan['plan_path'],plan['sha256'],True)['ok'])
  self.assertEqual({p.name:p.read_bytes() for p in self.folder.iterdir()},self.original)
  self.assertTrue(lifecycle.rollback(old['snapshot_id'],self.root)['ok']);self.assertEqual(source.read_text(encoding='utf-8'),'LEGACY_READER=1\n')
  legacy=json.loads((self.folder/'checkpoint.json').read_text(encoding='utf-8'))
  for entry in legacy['entries']:
   for phase in ('before','after'):
    state=entry[phase]
    if state['exists']:self.assertEqual(hashlib.sha256((self.root/state['backup']).read_bytes()).hexdigest(),state['sha256'])
  self.assertFalse((self.root/owned.ARCHIVE_INDEX).exists())
 def test_compatible_code_snapshot_and_component_restore_still_work(self):
  saved=lifecycle.snapshot(self.root);self.archive();(self.root/'core/value.py').write_text('value=2\n',encoding='utf-8');owned.restore(self.root,'test-loader',confirmed=True)
  result=lifecycle.rollback(saved['snapshot_id'],self.root,restore_components=True)
  self.assertTrue(result['ok']);self.assertEqual(self.loader.read_bytes(),b'installed bytes');self.assertEqual((self.root/'core/value.py').read_text(),'value=1\n')
 def test_old_lifecycle_guard_cannot_be_selected_with_archives(self):
  path=self.root/'scripts/lifecycle.py';path.write_text('OLD_LIFECYCLE=1\n');old=lifecycle.snapshot(self.root);path.write_text('ARCHIVED_CHECKPOINT_ROLLBACK_GUARD_VERSION=1\n');self.archive()
  with self.assertRaisesRegex(ValueError,'ARCHIVED_CHECKPOINT_READER_REQUIRED'):lifecycle.rollback(old['snapshot_id'],self.root)
 def test_corrupt_archive_or_manifest_blocks_restore_before_host_write(self):
  self.archive();external=self.base/'vault/checkpoints'/self.identifier;blob=external/'before-0.bin';original=blob.read_bytes();blob.write_bytes(b'corrupted')
  with self.assertRaisesRegex(ValueError,'SHA-256'):owned.restore(self.root,'test-loader',confirmed=True)
  self.assertEqual(self.loader.read_bytes(),b'installed bytes');blob.write_bytes(original)
  manifest=self.base/'vault/checkpoint-archive.json';manifest.write_bytes(manifest.read_bytes()+b' ')
  with self.assertRaisesRegex(ValueError,'manifest SHA-256'):owned.plan_restore(self.root,'test-loader')
 def test_registry_mapping_cannot_add_checkpoint_or_change_original_root(self):
  self.archive();path=self.root/owned.ARCHIVE_INDEX;value=json.loads(path.read_text(encoding='utf-8'));original=copy.deepcopy(value)
  value['checkpoints']['e'*32]=copy.deepcopy(value['checkpoints'][self.identifier]);path.write_text(json.dumps(value))
  with self.assertRaisesRegex(ValueError,'expand registered'):owned.plan_restore(self.root,'test-loader')
  original['root']=str(self.base/'different-root');path.write_text(json.dumps(original))
  with self.assertRaisesRegex(ValueError,'moved checkpoint archive index'):owned.plan_restore(self.root,'test-loader')
  original['root']=str(self.root);manifest=self.base/'vault/checkpoint-archive.json';document=json.loads(manifest.read_text());document['original_root']=str(self.base/'different-root');manifest.write_text(json.dumps(document));original['checkpoints'][self.identifier]['manifest_sha256']=hashlib.sha256(manifest.read_bytes()).hexdigest();path.write_text(json.dumps(original))
  with self.assertRaisesRegex(ValueError,'original root/identity'):owned.plan_restore(self.root,'test-loader')
 def test_archive_redirect_is_refused_without_reading_foreign_payload(self):
  self.archive();alias=self.base/'vault-alias';managed.link(alias,self.base/'vault');self.links.append(alias)
  path=self.root/owned.ARCHIVE_INDEX;value=json.loads(path.read_text());value['checkpoints'][self.identifier]['archive_root']=str(alias);path.write_text(json.dumps(value))
  with self.assertRaisesRegex(ValueError,'reparse'):owned.plan_restore(self.root,'test-loader')
  self.assertEqual(self.loader.read_bytes(),b'installed bytes')
 def test_unknown_unit_file_and_wrong_plan_hash_are_zero_write_rejections(self):
  (self.folder/'unknown.bin').write_bytes(b'foreign')
  with self.assertRaisesRegex(ValueError,'inventory'):owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'bad-plan.json',self.base/'vault')
  (self.folder/'unknown.bin').unlink();plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'plan.json',self.base/'vault')
  with self.assertRaisesRegex(ValueError,'plan hash'):owned.checkpoint_archive_apply(plan['plan_path'],'0'*64,True)
  self.assertFalse((self.base/'vault').exists());self.assertTrue(self.folder.exists())
 def test_registry_changed_since_review_blocks_archive(self):
  plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'plan.json',self.base/'vault');path=self.root/'state/owned-components/registry.json';path.write_bytes(path.read_bytes()+b' ')
  with self.assertRaisesRegex(ValueError,'changed since review'):owned.checkpoint_archive_apply(plan['plan_path'],plan['sha256'],True)
  self.assertTrue(self.folder.is_dir());self.assertFalse((self.base/'vault').exists())
 def test_copy_failure_leaves_local_recovery_and_registry_unchanged(self):
  plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'plan.json',self.base/'vault');real=lifecycle._exclusive
  def fail(path,data):
   if Path(path).is_relative_to(self.base/'vault/checkpoints'):raise OSError('injected external copy failure')
   return real(path,data)
  with mock.patch.object(lifecycle,'_exclusive',side_effect=fail),self.assertRaisesRegex(OSError,'injected'):owned.checkpoint_archive_apply(plan['plan_path'],plan['sha256'],True)
  self.assertEqual({p.name:p.read_bytes() for p in self.folder.iterdir()},self.original);self.assertEqual((self.root/'state/owned-components/registry.json').read_bytes(),self.registry);self.assertFalse((self.root/owned.ARCHIVE_INDEX).exists())
 def test_retirement_failure_keeps_verified_archive_readable_without_replay(self):
  plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'plan.json',self.base/'vault');real=Path.unlink
  def fail(path,*args,**kwargs):
   if Path(path).is_relative_to(self.folder):raise OSError('injected local retirement failure')
   return real(path,*args,**kwargs)
  with mock.patch.object(Path,'unlink',fail),self.assertRaisesRegex(OSError,'retirement'):owned.checkpoint_archive_apply(plan['plan_path'],plan['sha256'],True)
  self.assertTrue(owned.plan_restore(self.root,'test-loader')['ok']);receipts=list(self.base.glob('plan-receipt-*.json'));self.assertEqual(json.loads(receipts[-1].read_text())['state'],'incomplete_requires_review')
 def test_nested_archive_unknown_file_and_materialize_collision_are_rejected(self):
  self.archive();external=self.base/'vault/checkpoints'/self.identifier;(external/'foreign.bin').write_bytes(b'unknown')
  with self.assertRaisesRegex(ValueError,'inventory'):owned.plan_restore(self.root,'test-loader')
  (external/'foreign.bin').unlink();self.folder.mkdir();(self.folder/'before-0.bin').write_bytes(b'manual newer data')
  with self.assertRaisesRegex(ValueError,'collides'):owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'materialize.json',materialize=True)
 def test_managed_old_slot_is_blocked_before_pointer_or_native_config_change(self):
  self.archive();base=self.base/'managed';base.mkdir();active=base/'active.json';active.write_text(json.dumps({'slot':'a'*24,'generation':'b'*32,'disabled':False}));candidate=base/'versions'/('c'*24);(candidate/'scripts').mkdir(parents=True);(candidate/'scripts/owned_components.py').write_text('OLD_READER=1\n')
  native=base/'data/state/native/bridge.json';native.parent.mkdir(parents=True);native.write_bytes(b'unchanged private configuration')
  original=active.read_bytes();native_before=native.read_bytes();seen=[]
  real=owned.require_code_archive_compatibility
  def check(root,path,**flags):seen.append((root,path));return real(self.root,path,**flags)
  with mock.patch.object(managed,'installation',return_value=(base,{'slots':{'c'*24:{}}})),mock.patch.object(managed,'lease',return_value=contextlib.nullcontext()),mock.patch.object(managed,'verify_slot'),mock.patch.object(owned,'require_code_archive_compatibility',side_effect=check),mock.patch.object(managed,'_activate') as switch,mock.patch.object(managed,'health') as health:
   with self.assertRaisesRegex(ValueError,'ARCHIVED_CHECKPOINT_READER_REQUIRED'):managed.activate(base,'c'*24,True,health_checker=health)
  self.assertEqual(active.read_bytes(),original);self.assertEqual(native.read_bytes(),native_before);switch.assert_not_called();health.assert_not_called();self.assertEqual(len(seen),1)
 def test_no_archive_has_no_old_code_compatibility_restriction(self):
  candidate=self.base/'old';(candidate/'scripts').mkdir(parents=True);(candidate/'scripts/owned_components.py').write_text('OLD=1\n');owned.require_code_archive_compatibility(self.root,candidate)
  self.assertFalse((self.root/owned.ARCHIVE_INDEX).exists())
 def test_real_cli_plan_apply_materialize_and_no_host_change(self):
  script=ROOT/'scripts/checkpoint_archive.py';environment={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1'}
  def call(*arguments):
   process=subprocess.run([sys.executable,'-B',str(script),*map(str,arguments)],capture_output=True,env=environment,timeout=30)
   self.assertEqual(process.returncode,0,process.stdout.decode('utf-8',errors='replace')+process.stderr.decode('utf-8',errors='replace'));return json.loads(process.stdout.decode('utf-8-sig'))
  plan=call('plan-archive','--root',self.root,'--checkpoints',self.identifier,'--destination',self.base/'cli-vault','--output',self.base/'cli-plan.json')
  archived=call('apply','--plan',plan['plan_path'],'--sha256',plan['sha256'],'--confirmed');self.assertEqual(archived['state'],'archived');self.assertEqual(self.loader.read_bytes(),b'installed bytes')
  plan=call('plan-materialize','--root',self.root,'--checkpoints',self.identifier,'--output',self.base/'cli-materialize.json')
  result=call('apply','--plan',plan['plan_path'],'--sha256',plan['sha256'],'--confirmed');self.assertEqual(result['state'],'materialized');self.assertEqual({p.name:p.read_bytes() for p in self.folder.iterdir()},self.original);self.assertEqual(self.loader.read_bytes(),b'installed bytes')
 def test_relocation_plan_and_reviewed_apply_reject_nonempty_archive_index(self):
  self.archive();original=self.loader.read_bytes()
  with self.assertRaisesRegex(ValueError,'CHECKPOINT_ARCHIVE_MATERIALIZE_REQUIRED'):relocate.plan(self.root,self.base/'previous')
  folder=self.root/'state/relocations'/('f'*32);folder.mkdir(parents=True);path=folder/'plan.json';document={'schema_version':relocate.SCHEMA,'root':str(self.root)};raw=json.dumps(document).encode();path.write_bytes(raw)
  with self.assertRaisesRegex(ValueError,'CHECKPOINT_ARCHIVE_MATERIALIZE_REQUIRED'):relocate.apply(path,hashlib.sha256(raw).hexdigest(),True)
  self.assertEqual(self.loader.read_bytes(),original);self.assertFalse((folder/'receipt.json').exists())
  plan=owned.checkpoint_archive_plan(self.root,[self.identifier],self.base/'materialize-relocation.json',materialize=True);owned.checkpoint_archive_apply(plan['plan_path'],plan['sha256'],True)
  relocate._checkpoint_archive_guard(self.root);self.assertFalse((self.root/owned.ARCHIVE_INDEX).exists())

if __name__=='__main__':unittest.main()
