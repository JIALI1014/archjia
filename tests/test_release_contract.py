import copy,json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'tests')]
import release_contract as contract,build_distribution as dist
from phase3_fixtures import optional
class ReleaseContractTests(unittest.TestCase):
 def test_vocabulary_integer_ids_are_not_private_key_contents(self):
  contract.scan_private({'vocab.json':b'{"private_key":12345,"password":443,"privateKeyPem":77}'})
  with self.assertRaisesRegex(ValueError,'Private'):contract.scan_private({'vocab.json':b'{"private_key":"simulated-private-content"}'})
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-contract-');self.base=Path(self.temp.name).resolve();self.bundle=optional(self.base,'interop');self.files=self.bundle['files']
 def tearDown(self):self.temp.cleanup()
 def validate(self,files=None):return contract.validate_selection(files or self.files,'0.4.3-preview','optional-interop')
 def test_contract_and_final_actual_bytes_pass_without_production_claim(self):
  result=self.validate();self.assertTrue(result['ok']);self.assertFalse(result['publisher_identity_verified']);self.assertTrue(contract.verify_artifact(self.bundle['directory'])['final_artifact_integrity_verified'])
 def test_missing_required_member_evidence_and_bad_version_fail(self):
  for name in ('LICENSE','release-contract.schema.json','release-evidence.json'):
   data=dict(self.files);data.pop(name)
   with self.subTest(name=name),self.assertRaises(ValueError):self.validate(data)
  data=dict(self.files);value=json.loads(data['release-config.json']);value['version']='0.4.2-preview';data['release-config.json']=dist.encoded(value)
  with self.assertRaisesRegex(ValueError,'metadata'):self.validate(data)
 def test_private_material_and_credential_files_block_release(self):
  for name,raw in [('secret.key',b'fake'),('extra.pem',b'-----BEGIN PRIVATE KEY-----\nsimulated-test-data\n'),('secret.json',b'{"private_key":"simulated-only"}')]:
   data=dict(self.files);data[name]=raw
   with self.subTest(name=name),self.assertRaisesRegex(ValueError,'Private'):self.validate(data)
 def test_private_key_after_sixteen_megabytes_is_still_scanned(self):
  # A payload-size shortcut must not turn a large source or JSON file into a
  # private-material bypass. This is a deliberately fake marker, not a key.
  raw=b'x'*(16*1024*1024+17)+b'\n-----BEGIN PRIVATE KEY-----\nsimulated-large-file-only\n'
  with self.assertRaisesRegex(ValueError,'Private'):contract.scan_private({'runtime/site-packages/large-source.txt':raw})
 def test_camelcase_secrets_and_private_jwk_components_are_rejected(self):
  examples=[{'privateKey':'simulation-only'},{'privateKeyPem':'simulation-only'},
   {'rsaPrivateKey':'simulation-only'},{'privateExponent':'simulation-only'},
   {'kty':'RSA','n':'public-example','e':'AQAB','d':'private-example'},
   {'kty':'EC','crv':'P-256','x':'public-example','y':'public-example','d':'private-example'},
   {'kty':'OKP','crv':'Ed25519','x':'public-example','d':'private-example'}]
  for value in examples:
   for suffix in ('.json','.JSON'):
    with self.subTest(keys=sorted(value),suffix=suffix),self.assertRaisesRegex(ValueError,'Private'):
     contract.scan_private({'runtime/site-packages/fixture'+suffix:json.dumps({'nested':[value]}).encode()})
 def test_contract_paths_reject_devices_and_non_strings_before_filesystem_io(self):
  for name in ('CON','a/nul.txt','runtime/COM1.dll','runtime/lpt9.json','runtime/COM¹.dll','LPT².txt','AUX','PRN.txt',None,123):
   with self.subTest(name=name),self.assertRaises(ValueError):contract.relative(name)
 def test_namespace_and_abi_mismatch_fail(self):
  for key,value in [('python_abi','cp314-win_amd64'),('payload_prefixes',['core/'])]:
   data=dict(self.files);meta=json.loads(data['optional-pack.json']);meta[key]=value;data['optional-pack.json']=dist.encoded(meta)
   with self.subTest(key=key),self.assertRaises(ValueError):self.validate(data)
  data=dict(self.files);data['core/arbitrary.py']=b'not permitted'
  with self.assertRaisesRegex(ValueError,'outside'):self.validate(data)
 def test_tamper_after_seal_fails(self):
  path=Path(self.bundle['directory'])/'runtime/site-packages/fixture_dependency.py';path.write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'bytes differ'):contract.verify_artifact(self.bundle['directory'])
 def test_stable_cannot_be_self_certified(self):
  data=dict(self.files);cfg=json.loads(data['release-config.json']);cfg['version']='0.4.3';cfg['channel']='stable';data['release-config.json']=dist.encoded(cfg)
  spec=json.loads(data['release-contract.json']);spec['release_version']='0.4.3';data['release-contract.json']=dist.encoded(spec)
  with self.assertRaisesRegex(ValueError,'STABLE_PROMOTION_BLOCKED'):contract.validate_selection(data,'0.4.3','optional-interop')
if __name__=='__main__':unittest.main()
