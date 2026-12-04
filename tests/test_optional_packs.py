import copy,json,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'tests')]
import optional_packs as packs,build_distribution as dist
from phase3_fixtures import optional,write
class OptionalPackTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-optional-');self.base=Path(self.temp.name).resolve();self.root=self.base/'core 中文';self.root.mkdir()
  write(self.root/'package-manifest.json',{'schema_version':'archjia-distribution/1','product':'ArchJIA','version':'0.4.3-preview','flavor':'core','release_contract_checked':True,'files':[]});write(self.root/'release-config.json',dist._release_metadata('0.4.3-preview','core'))
  write(self.root/'jobs/user.skp',b'user-model');self.bundle=optional(self.base,'interop')
 def tearDown(self):self.temp.cleanup()
 def install(self,bundle=None,**kwargs):
  bundle=bundle or self.bundle;return packs.install(self.root,bundle['zip'],bundle['zip_sha256'],True,**kwargs)
 def test_install_remove_roundtrip_preserves_core_and_models(self):
  before=(self.root/'release-config.json').read_bytes();self.assertTrue(self.install()['ok']);self.assertTrue(packs.status(self.root)['packs']['interop']['available'])
  plan=packs.plan_remove(self.root,'interop');self.assertTrue(packs.remove(plan['plan_path'],plan['sha256'],True)['ok']);self.assertFalse(packs.status(self.root)['packs']['interop']['available']);self.assertEqual(before,(self.root/'release-config.json').read_bytes());self.assertEqual((self.root/'jobs/user.skp').read_bytes(),b'user-model')
  self.assertFalse((self.root/'runtime/site-packages').exists())
 def test_dependency_order_and_removal_guard(self):
  engineering=optional(self.base,'engineering')
  with self.assertRaisesRegex(ValueError,'REQUIRED_PACK_MISSING'):self.install(engineering)
  self.install();self.install(engineering)
  with self.assertRaisesRegex(ValueError,'dependent'):packs.plan_remove(self.root,'interop')
 def test_wrong_hash_version_and_existing_file_do_not_overwrite(self):
  with self.assertRaises(ValueError):packs.install(self.root,self.bundle['zip'],'0'*64,True)
  wrong=optional(self.base,'interop','0.4.4-preview','-wrong')
  with self.assertRaisesRegex(ValueError,'version/ABI'):self.install(wrong)
  write(self.root/'runtime/site-packages/fixture_dependency.py',b'foreign')
  with self.assertRaisesRegex(ValueError,'collides'):self.install()
  self.assertEqual((self.root/'runtime/site-packages/fixture_dependency.py').read_bytes(),b'foreign')
 def test_install_failure_recovers_known_created_files(self):
  def fail(point):raise OSError('injected install failure')
  with self.assertRaisesRegex(OSError,'injected'):self.install(fault=fail)
  self.assertFalse((self.root/'runtime/site-packages/fixture_dependency.py').exists());self.assertIsNone(packs.registry(self.root)['pending'])
 def test_changed_file_blocks_remove_and_injected_delete_failure_restores(self):
  self.install();plan=packs.plan_remove(self.root,'interop');target=self.root/'runtime/site-packages/fixture_dependency.py';raw=target.read_bytes();target.write_bytes(b'edited')
  with self.assertRaisesRegex(ValueError,'changed'):packs.remove(plan['plan_path'],plan['sha256'],True)
  target.write_bytes(raw)
  def fail(point):raise OSError('injected remove failure')
  with self.assertRaisesRegex(OSError,'injected'):packs.remove(plan['plan_path'],plan['sha256'],True,fault=fail)
  self.assertEqual(target.read_bytes(),raw);self.assertTrue(packs.status(self.root)['packs']['interop']['available'])
if __name__=='__main__':unittest.main()
