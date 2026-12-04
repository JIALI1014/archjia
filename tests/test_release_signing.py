import base64,copy,json,os,subprocess,sys,tempfile,unittest,zipfile
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
import release_signing as signing

class SigningCommandLineTests(unittest.TestCase):
 def test_real_embedded_cli_imports_its_own_helper_and_reports_unconfigured(self):
  executable=ROOT/'runtime/python/python.exe' if os.name=='nt' else Path(sys.executable)
  with tempfile.TemporaryDirectory(prefix='archjia-signing-cli-') as folder:
   root=Path(folder).resolve()
   result=subprocess.run([str(executable),'-B',str(ROOT/'scripts/release_signing.py'),'status','--root',str(root)],cwd=str(root),capture_output=True,text=True,encoding='utf-8',timeout=20)
   self.assertEqual(result.returncode,0,result.stdout+result.stderr)
   value=json.loads(result.stdout);self.assertTrue(value['ok']);self.assertEqual(value['production_https_feed'],'NOT_CONFIGURED');self.assertFalse(value['automatic_remote_apply']);self.assertFalse(value['remote_installation_or_production_service_verified'])
   self.assertEqual(list(root.iterdir()),[])

@unittest.skipUnless(os.name=='nt','Windows offline crypto provider')
class SigningTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.keys=tempfile.TemporaryDirectory(prefix='archjia-test-only-keys-');base=Path(cls.keys.name).resolve();script=base/'temporary-test-keys.ps1'
  script.write_text("param([string]$Destination)\n$ErrorActionPreference='Stop'\nfor($i=0;$i -lt 2;$i++){ $rsa=New-Object System.Security.Cryptography.RSACryptoServiceProvider 2048; $rsa.PersistKeyInCsp=$false; try { [IO.File]::WriteAllText((Join-Path $Destination ('test-only-'+$i+'.xml')),$rsa.ToXmlString($true)); $p=$rsa.ExportParameters($false); @{modulus_base64=[Convert]::ToBase64String($p.Modulus);exponent_base64=[Convert]::ToBase64String($p.Exponent)} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $Destination ('public-'+$i+'.json')) -Encoding UTF8 } finally {$rsa.Clear()} }",encoding='utf-8')
  shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
  result=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),'-Destination',str(base)],capture_output=True,timeout=45,creationflags=0x08000000)
  if result.returncode:raise AssertionError('Temporary test key generation failed: '+result.stderr.decode('utf-8',errors='replace'))
  cls.private=[base/f'test-only-{i}.xml' for i in range(2)];cls.public=[signing.decode((base/f'public-{i}.json').read_bytes()) for i in range(2)]
 @classmethod
 def tearDownClass(cls):cls.keys.cleanup()
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(prefix='archjia-signing-');self.base=Path(self.temp.name).resolve();self.at=datetime(2026,11,23,12,tzinfo=timezone.utc);self.artifact=self.base/'artifact.zip'
  with zipfile.ZipFile(self.artifact,'w') as z:z.writestr('package-manifest.json',signing.encoded({'version':'0.4.3-preview','flavor':'full'}))
  with zipfile.ZipFile(self.artifact) as z:self.manifest_sha=signing.digest(z.read('package-manifest.json'))
  self.trust={'schema_version':'archjia-release-trust/1','product':'ArchJIA','revision':1,'feed_url':'https://publisher.example/feed.json','artifact_hosts':['files.example'],'channels':['developer-preview'],'keys':{signing.key_id(self.public[0]):{'public_key':self.public[0],'state':'active'}},'publisher_identity_independently_verified':False,'automatic_apply':False}
  self.trust_path=self.base/'trust.json';self.trust_path.write_bytes(signing.encoded(self.trust))
 def tearDown(self):self.temp.cleanup()
 def feed(self,sequence=1,version='0.4.3-preview',index=0,**kwargs):
  body=signing.unsigned_feed(self.artifact,kwargs.get('url','https://files.example/release.zip'),version,'developer-preview',sequence,signing.key_id(self.public[index]),self.manifest_sha,at=self.at)
  return signing.sign_feed(body,self.private[index],self.public[index])
 def test_real_offline_signature_passes_but_not_publisher_or_official_signature(self):
  feed=self.feed();value=signing.verify_feed(feed,self.trust,at=self.at);self.assertTrue(value['signature_verified']);self.assertFalse(value['publisher_identity_independently_verified']);self.assertFalse(value['authenticode_verified']);self.assertFalse(value['sketchup_official_signature_verified'])
  feed['version']='0.4.4-preview'
  with self.assertRaisesRegex(ValueError,'signature'):signing.verify_feed(feed,self.trust,at=self.at)
 def test_wrong_key_wrong_host_and_expiry_are_rejected(self):
  body=signing.unsigned_feed(self.artifact,'https://files.example/x','0.4.3-preview','developer-preview',1,signing.key_id(self.public[0]),self.manifest_sha,at=self.at)
  # A wrong-key representative may be >= the pinned modulus and must be rejected
  # before exponentiation, or be in range and fail the encoded digest check.
  with self.assertRaisesRegex(ValueError,'signature (?:verification|size)'):signing.sign_feed(body,self.private[1],self.public[0])
  with self.assertRaisesRegex(ValueError,'hosts'):signing.verify_feed(self.feed(url='https://other.example/release.zip'),self.trust,at=self.at)
  with self.assertRaisesRegex(ValueError,'expired'):signing.verify_feed(self.feed(),self.trust,at=datetime(2026,11,25,tzinfo=timezone.utc))
 def test_signature_length_and_out_of_range_representative_are_rejected(self):
  feed=self.feed();raw=base64.b64decode(feed['signature']['value_base64']);modulus,_,size=signing.public_key(self.public[0])
  for invalid in (raw[:-1],modulus.to_bytes(size,'big')):
   with self.subTest(length=len(invalid)):
    changed=copy.deepcopy(feed);changed['signature']['value_base64']=base64.b64encode(invalid).decode('ascii')
    with self.assertRaisesRegex(ValueError,'signature size'):signing.verify_signature(changed,self.public[0])
 def test_download_size_hash_and_midflight_revocation_are_fail_closed(self):
  feed=self.feed();blob=self.artifact.read_bytes();target=self.base/'download.zip'
  def good(url,limit,hosts):return signing.encoded(feed) if url.endswith('feed.json') else blob
  result=signing.download_update(self.trust_path,None,target,True,good,self.at);self.assertTrue(result['ok']);self.assertFalse(result['applied']);self.assertEqual(target.read_bytes(),blob)
  for suffix,raw in [('short',blob[:-1]),('changed',bytes([blob[0]^1])+blob[1:])]:
   out=self.base/(suffix+'.zip')
   def bad(url,limit,hosts):return signing.encoded(feed) if url.endswith('feed.json') else raw
   with self.assertRaisesRegex(ValueError,'size/hash'):signing.download_update(self.trust_path,None,out,True,bad,self.at)
   self.assertFalse(out.exists())
  out=self.base/'revoked.zip'
  def revoke(url,limit,hosts):
   if url.endswith('feed.json'):return signing.encoded(feed)
   changed=copy.deepcopy(self.trust);changed['revision']=2;changed['keys'][signing.key_id(self.public[0])]['state']='revoked';self.trust_path.write_bytes(signing.encoded(changed));return blob
  with self.assertRaisesRegex(ValueError,'revoked'):signing.download_update(self.trust_path,None,out,True,revoke,self.at)
  self.assertFalse(out.exists())
 def test_operator_rotation_and_revocation_keep_history_and_reject_old_key(self):
  desired=copy.deepcopy(self.trust);desired['revision']=2;desired['keys'][signing.key_id(self.public[0])]['state']='revoked';desired['keys'][signing.key_id(self.public[1])]={'public_key':self.public[1],'state':'active'}
  plan=signing.plan_trust(self.trust_path,desired);path=self.base/'review.json';path.write_bytes(signing.encoded(plan));result=signing.apply_trust(path,signing.sha_file(path),True);self.assertEqual(result['revision'],2);self.assertTrue((Path(result['history'])/'before.json').is_file())
  with self.assertRaisesRegex(ValueError,'revoked'):signing.verify_feed(self.feed(),desired,at=self.at)
  self.assertTrue(signing.verify_feed(self.feed(index=1),desired,at=self.at)['ok'])
  bad=copy.deepcopy(desired);bad['revision']=3;bad['keys'][signing.key_id(self.public[0])]['state']='active'
  with self.assertRaisesRegex(ValueError,'reactivated'):signing.plan_trust(self.trust_path,bad)
 def test_acknowledgement_blocks_replay_and_downgrade_without_claiming_install(self):
  feed=self.feed(sequence=2);path=self.base/'signed-feed.json';path.write_bytes(signing.encoded(feed));state_path=self.base/'sequence.json'
  result=signing.acknowledge(self.trust_path,state_path,path,self.artifact,True,self.at);self.assertFalse(result['installation_verified']);state=signing.decode(state_path.read_bytes())
  for bad in (self.feed(sequence=1),self.feed(sequence=3,version='0.4.2-preview')):
   with self.assertRaisesRegex(ValueError,'replay/downgrade'):signing.verify_feed(bad,self.trust,state,self.at)
  with self.assertRaisesRegex(ValueError,'already acknowledged'):signing.acknowledge(self.trust_path,state_path,path,self.artifact,True,self.at)
 def test_no_operated_feed_or_automatic_production_identity(self):
  result=signing.operational_status(self.base);self.assertEqual(result['production_https_feed'],'NOT_CONFIGURED');self.assertEqual(result['authenticode'],'UNSIGNED');self.assertFalse(result['remote_installation_or_production_service_verified'])
if __name__=='__main__':unittest.main()
