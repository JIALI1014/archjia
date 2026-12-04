"""Clean allowlist, exact archive inventory and byte-integrity behavior."""
import importlib.util,json,sys,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import build_distribution as dist

class DistributionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='archjia-distribution-');self.base=Path(self.tmp.name)
  self.root=self.base/'source';self.root.mkdir();(self.root/'core').mkdir();(self.root/'core/value.py').write_text('VALUE=1\n')
  for name in ('LICENSE','NOTICE','THIRD_PARTY_NOTICES.md'):(self.root/name).write_text(name)
  (self.root/'state/native').mkdir(parents=True);(self.root/'state/native/bridge-token').write_text('private-credential-must-not-ship')
  (self.root/'jobs').mkdir();(self.root/'jobs/user-model.skp').write_bytes(b'private')
  (self.root/'runtime/hosts').mkdir(parents=True);(self.root/'runtime/hosts/blender.exe').write_bytes(b'host-application')
  self.out=self.base/'recipient 中文 folder';self.zip=self.base/'release.zip'
 def tearDown(self):self.tmp.cleanup()
 def build(self):return dist.build(self.out,self.zip,self.root,version='0.4.1-preview',include_runtime=False)
 def test_clean_build_and_archive_roundtrip_exclude_private_state_and_hosts(self):
  result=self.build();self.assertTrue(result['ok']);names=set(zipfile.ZipFile(self.zip).namelist())
  self.assertFalse(any(p.startswith(('state/','jobs/','runtime/hosts/')) for p in names))
  self.assertEqual(json.loads((self.out/'config/archjia.json').read_text())['cad_backend'],'auto')
  self.assertNotIn('F:/ArchJIA',(self.out/'.mcp.json').read_text())
  extracted=self.base/'fresh extraction';self.assertTrue(dist.extract_verified(self.zip,extracted)['ok'])
  self.assertEqual((extracted/'core/value.py').read_bytes(),(self.root/'core/value.py').read_bytes())
 def test_modified_payload_and_unlisted_private_file_are_rejected(self):
  self.build();payload=self.out/'core/value.py';original=payload.read_bytes();payload.write_text('modified')
  with self.assertRaisesRegex(ValueError,'differs'):dist.verify(self.out)
  payload.write_bytes(original);private=self.out/'state/native/token';private.parent.mkdir(parents=True);private.write_text('secret')
  with self.assertRaisesRegex(ValueError,'inventory differs'):dist.verify(self.out)
 def test_unsafe_archive_member_rejected_before_destination_created(self):
  for index,name in enumerate(('../escape','C:/escape','a/CON.txt','state/../escape')):
   archive=self.base/('bad'+str(index)+'.zip')
   with zipfile.ZipFile(archive,'w') as z:z.writestr(name,'bad')
   destination=self.base/('bad-output'+str(index))
   with self.assertRaises(ValueError):dist.extract_verified(archive,destination)
   self.assertFalse(destination.exists())
 def test_overlay_cannot_smuggle_runtime_and_existing_release_is_preserved(self):
  overlay=self.base/'overlay/runtime';overlay.mkdir(parents=True);(overlay/'node.exe').write_bytes(b'unreviewed')
  with self.assertRaisesRegex(ValueError,'Overlay'):dist.select_files(self.root,overlay.parent,include_runtime=False)
  self.build();before=(self.out/'core/value.py').read_bytes()
  with self.assertRaisesRegex(ValueError,'NEW output'):self.build()
  self.assertEqual((self.out/'core/value.py').read_bytes(),before)
 def test_private_profile_reference_is_rejected_without_hardcoded_owner_name(self):
  raw=json.dumps({'path':str(Path.home()/'private/model.json')}).encode()
  with self.assertRaisesRegex(ValueError,'privacy/ownership'):dist.inspect_selection({'config/private.json':raw})
 def test_attributed_compiler_source_and_original_notices_bind_sbom(self):
  import hashlib
  raw=b'# attributed pure compiler\n';notice=b'original author notice\n'
  origin={'adapted_source_sha256':hashlib.sha256(raw).hexdigest(),'upstream_source_sha256':'1'*64,'copyright':'Original author','notice_files':{'NOTICE':hashlib.sha256(notice).hexdigest()}}
  selected={'core/orthographic.py':raw,'core/orthographic-notices/NOTICE':notice,'core/orthographic-notices/source.json':json.dumps(origin).encode()}
  value=dist._sbom(selected,'0.4.2-preview')
  self.assertTrue(any(p['SPDXID']=='SPDXRef-AnnotatedOrthographic' and p['licenseDeclared']=='Apache-2.0' for p in value['packages']))
  selected['core/orthographic.py']=raw+b'# later edit\n'
  with self.assertRaisesRegex(ValueError,'source differs'):dist._sbom(selected,'0.4.2-preview')

if __name__=='__main__':unittest.main()
