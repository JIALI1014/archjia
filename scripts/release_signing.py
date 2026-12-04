"""Reviewed publisher feed preparation, pinned trust and bounded HTTPS downloads.

No production keys, feed URL or publisher certificate are supplied. RSA feed
verification is not Authenticode, official RBZ signing or identity proof.
"""
from __future__ import annotations
import argparse,base64,copy,hashlib,hmac,json,os,re,shutil,subprocess,sys,tempfile,urllib.parse,uuid
from datetime import datetime,timezone,timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from release_contract import decode,digest,encoded,VERSION,HEX
MAX_ARTIFACT=512*1024*1024

def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')
def now():return datetime.now(timezone.utc)
def utc(value):
 if not isinstance(value,str):raise ValueError('Explicit UTC timestamp required')
 try:result=datetime.fromisoformat(value.replace('Z','+00:00'))
 except ValueError:raise ValueError('Invalid UTC timestamp') from None
 if result.tzinfo is None or result.utcoffset()!=timedelta(0):raise ValueError('Timestamp must be UTC')
 return result
def timestamp(value):return value.astimezone(timezone.utc).isoformat().replace('+00:00','Z')
def local(path):
 path=Path(path).absolute()
 for part in [*path.parents,path]:
  if part.is_symlink() or (hasattr(part,'is_junction') and part.is_junction()):raise ValueError('Linked signing/trust path refused')
 return path
def sha_file(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def write_new(path,value):
 path=local(path)
 if path.exists():raise ValueError('Use a NEW output; evidence is never overwritten')
 path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('xb') as stream:stream.write(encoded(value))
 return path
def https(url,hosts=None):
 if not isinstance(url,str) or any(ord(c)<32 for c in url):raise ValueError('Explicit HTTPS URL required')
 try:p=urllib.parse.urlsplit(url);port=p.port
 except ValueError:raise ValueError('Invalid HTTPS authority') from None
 if p.scheme!='https' or not p.hostname or p.username or p.password or p.fragment or '\\' in url:raise ValueError('HTTPS without credentials/fragment is required')
 host=p.hostname.lower()
 if hosts is not None and host not in hosts:raise ValueError('Release URL leaves the explicitly pinned hosts')
 return host
def public_key(value):
 if not isinstance(value,dict) or set(value)!={'modulus_base64','exponent_base64'}:raise ValueError('Only a public RSA modulus/exponent is accepted in trust')
 try:
  modulus=base64.b64decode(value['modulus_base64'],validate=True);exponent=base64.b64decode(value['exponent_base64'],validate=True)
  n=int.from_bytes(modulus,'big');e=int.from_bytes(exponent,'big')
 except (ValueError,TypeError,KeyError):raise ValueError('Invalid RSA public key encoding') from None
 if not 2048<=n.bit_length()<=8192 or n%2!=1 or not 65537<=e<2**32 or e%2!=1 or modulus[:1]==b'\x00' or exponent[:1]==b'\x00':raise ValueError('Unsupported RSA public key')
 return n,e,(n.bit_length()+7)//8
def key_id(key):public_key(key);return digest(canonical(key))
def version_key(version):
 match=VERSION.fullmatch(version) if isinstance(version,str) else None
 if not match:raise ValueError('Explicit semantic version required')
 tail=match.group(4);parts=[]
 if tail is not None:
  for item in tail.split('.'):
   if not item or item.isdigit() and len(item)>1 and item.startswith('0'):raise ValueError('Invalid semantic prerelease identifier')
   parts.append((0,int(item)) if item.isdigit() else (1,item))
 return tuple(int(match.group(i)) for i in (1,2,3))+(tail is None,tuple(parts))
def validate_trust(value):
 if not isinstance(value,dict) or value.get('schema_version')!='archjia-release-trust/1' or value.get('product')!='ArchJIA' or type(value.get('revision')) is not int or value['revision']<1:raise ValueError('Invalid release trust document')
 https(value.get('feed_url'));hosts=value.get('artifact_hosts')
 if not isinstance(hosts,list) or not hosts or len(set(hosts))!=len(hosts):raise ValueError('Explicit unique artifact host allowlist required')
 for host in hosts:
  if not isinstance(host,str) or host!=host.lower() or https('https://'+host)!=host or any(c in host for c in '/:@'):raise ValueError('Bare lowercase HTTPS hostnames required')
 if not isinstance(value.get('channels'),list) or not value['channels'] or set(value['channels'])-{'developer-preview','stable'}:raise ValueError('Explicit release channels required')
 keys=value.get('keys')
 if not isinstance(keys,dict) or not keys:raise ValueError('Pinned public key ring required')
 for identifier,row in keys.items():
  if not isinstance(row,dict) or key_id(row.get('public_key'))!=identifier or row.get('state') not in ('active','revoked'):raise ValueError('Invalid key ring identity/state')
 if value.get('publisher_identity_independently_verified') is not False or value.get('automatic_apply') is not False:raise ValueError('Trust configuration cannot self-certify publisher identity or authorize unattended apply')
 return value

def plan_trust(path,desired):
 path=local(path);desired=validate_trust(copy.deepcopy(desired));previous=decode(path.read_bytes()) if path.is_file() else None
 if previous:
  validate_trust(previous)
  if desired['revision']!=previous['revision']+1:raise ValueError('Trust revision must advance exactly once')
  for identifier,row in previous['keys'].items():
   if identifier not in desired['keys']:raise ValueError('Keep old key IDs; explicitly mark them revoked')
   if row['state']=='revoked' and desired['keys'][identifier]['state']!='revoked':raise ValueError('A revoked key cannot be silently reactivated')
 elif desired['revision']!=1:raise ValueError('Initial trust revision must be one')
 return {'schema_version':'archjia-trust-change-plan/1','id':uuid.uuid4().hex,'target':str(path),'before_sha256':sha_file(path) if previous else None,'after':desired,'after_sha256':digest(encoded(desired)),'automatic_apply':False,'publisher_identity_independently_verified':False,'scope':'Explicit local operator trust change; not a remote proof of publisher ownership.'}
def apply_trust(plan_path,sha,confirmed=False):
 if confirmed is not True or not isinstance(sha,str) or not HEX.fullmatch(sha):raise ValueError('Explicit trust change intent and reviewed plan hash required')
 plan_path=local(plan_path);raw=plan_path.read_bytes()
 if digest(raw)!=sha:raise ValueError('Reviewed trust plan changed')
 plan=decode(raw)
 if not isinstance(plan,dict) or plan.get('schema_version')!='archjia-trust-change-plan/1' or not re.fullmatch('[0-9a-f]{32}',str(plan.get('id',''))):raise ValueError('Invalid trust change plan')
 target=local(plan['target']);previous=sha_file(target) if target.exists() else None
 if previous!=plan.get('before_sha256'):raise ValueError('Trust changed since review; no writes')
 reviewed=plan_trust(target,plan['after'])
 if reviewed['after_sha256']!=plan.get('after_sha256'):raise ValueError('Trust plan payload changed')
 folder=local(target.parent/(target.name+'.history')/plan['id']);folder.mkdir(parents=True,exist_ok=False)
 if target.exists():(folder/'before.json').write_bytes(target.read_bytes())
 (folder/'plan.json').write_bytes(raw);temporary=local(target.with_name('.'+target.name+'-'+plan['id']+'.tmp'));target.parent.mkdir(parents=True,exist_ok=True)
 with temporary.open('xb') as stream:stream.write(encoded(plan['after']))
 if (sha_file(target) if target.exists() else None)!=previous:raise ValueError('Trust changed during write; temporary and history retained')
 os.replace(temporary,target)
 result={'ok':True,'trust_path':str(target),'revision':plan['after']['revision'],'trust_sha256':sha_file(target),'history':str(folder),'automatic_apply':False,'publisher_identity_independently_verified':False}
 write_new(folder/'receipt.json',result);return result

def unsigned_feed(artifact,url,version,channel,sequence,identifier,manifest_sha256,flavor='full',at=None,lifetime_hours=24):
 artifact=local(artifact);https(url);version_key(version)
 if channel not in ('developer-preview','stable') or ('-' in version)!=(channel=='developer-preview'):raise ValueError('Version and channel disagree')
 if type(sequence) is not int or sequence<1 or not isinstance(identifier,str) or not HEX.fullmatch(identifier) or not isinstance(manifest_sha256,str) or not HEX.fullmatch(manifest_sha256):raise ValueError('Sequence, key ID and manifest digest required')
 if flavor not in ('core','full','optional-interop','optional-engineering','optional-scene','optional-render') or type(lifetime_hours) is not int or not 1<=lifetime_hours<=168:raise ValueError('Invalid feed flavor or lifetime')
 size=artifact.stat().st_size
 if not 1<=size<=MAX_ARTIFACT:raise ValueError('Artifact exceeds bounded full-package size')
 at=at or now()
 return {'schema_version':'archjia-release-feed/1','product':'ArchJIA','version':version,'channel':channel,'sequence':sequence,'issued_at':timestamp(at),'expires_at':timestamp(at+timedelta(hours=lifetime_hours)),
         'signing_key_id':identifier,'artifact':{'url':url,'size_bytes':size,'sha256':sha_file(artifact),'manifest_sha256':manifest_sha256,'flavor':flavor},'automatic_apply':False}

SIGNER=r'''param([string]$KeyPath,[string]$DataPath)
$ErrorActionPreference='Stop'
$rsa=New-Object System.Security.Cryptography.RSACryptoServiceProvider
$rsa.PersistKeyInCsp=$false
try {
 $rsa.FromXmlString([System.IO.File]::ReadAllText($KeyPath,[System.Text.Encoding]::UTF8))
 if($rsa.KeySize -lt 2048 -or $rsa.KeySize -gt 8192){throw 'Unsupported key size'}
 $signature=$rsa.SignData([System.IO.File]::ReadAllBytes($DataPath),[System.Security.Cryptography.CryptoConfig]::MapNameToOID('SHA256'))
 [System.Console]::Write([Convert]::ToBase64String($signature))
} finally {$rsa.Clear()}
'''
def sign_feed(body,key_file,pinned_public):
 """Use the Windows crypto provider; private bytes never enter JSON outputs."""
 public_key(pinned_public)
 if body.get('signing_key_id')!=key_id(pinned_public) or 'signature' in body:raise ValueError('Feed signing key ID differs from supplied public key')
 key_file=local(key_file)
 if not key_file.is_file() or not 128<=key_file.stat().st_size<=128*1024:raise ValueError('Supply your own RSA XML private key file outside the distribution')
 shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
 if os.name!='nt' or not shell.is_file():raise ValueError('Windows RSA signing provider unavailable; use an external signer and verify its result')
 with tempfile.TemporaryDirectory(prefix='archjia-offline-sign-') as temporary:
  folder=Path(temporary);script=folder/'sign.ps1';data=folder/'canonical-feed.json';script.write_text(SIGNER,encoding='utf-8');data.write_bytes(canonical(body))
  result=subprocess.run([str(shell),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),'-KeyPath',str(key_file),'-DataPath',str(data)],capture_output=True,timeout=45,creationflags=0x08000000)
  if result.returncode:raise ValueError('Windows signing provider failed; private key material was not logged')
  signature=result.stdout.decode('ascii').strip()
 signed=copy.deepcopy(body);signed['signature']={'algorithm':'RSA-SHA256','key_id':key_id(pinned_public),'value_base64':signature}
 verify_signature(signed,pinned_public);return signed
def verify_signature(feed,key):
 n,e,size=public_key(key)
 if not isinstance(feed,dict) or feed.get('schema_version')!='archjia-release-feed/1' or feed.get('product')!='ArchJIA':raise ValueError('Invalid release feed envelope')
 row=feed.get('signature')
 if not isinstance(row,dict) or row.get('algorithm')!='RSA-SHA256' or row.get('key_id')!=key_id(key) or feed.get('signing_key_id')!=row['key_id']:raise ValueError('Feed signature identity differs from pinned public key')
 try:signature=base64.b64decode(row['value_base64'],validate=True)
 except (KeyError,ValueError,TypeError):raise ValueError('Invalid signature encoding') from None
 if len(signature)!=size or int.from_bytes(signature,'big')>=n:raise ValueError('Invalid RSA signature size')
 body=canonical({k:v for k,v in feed.items() if k!='signature'});value=pow(int.from_bytes(signature,'big'),e,n).to_bytes(size,'big')
 info=bytes.fromhex('3031300d060960864801650304020105000420')+hashlib.sha256(body).digest();expected=b'\x00\x01'+b'\xff'*(size-len(info)-3)+b'\x00'+info
 if not hmac.compare_digest(value,expected):raise ValueError('Feed signature verification failed')
 return {'signature_verified':True,'algorithm':'RSA-SHA256','key_id':key_id(key),'publisher_identity_independently_verified':False,'authenticode_verified':False,'sketchup_official_signature_verified':False}

def verify_feed(feed,trust,state=None,at=None):
 trust=validate_trust(trust);identifier=feed.get('signing_key_id') if isinstance(feed,dict) else None;row=trust['keys'].get(identifier)
 if row is None or row['state']!='active':raise ValueError('Feed key is unknown or revoked')
 result=verify_signature(feed,row['public_key']);channel=feed.get('channel');sequence=feed.get('sequence');version=feed.get('version');current=version_key(version)
 if channel not in trust['channels'] or ('-' in version)!=(channel=='developer-preview') or type(sequence) is not int or sequence<1 or feed.get('automatic_apply') is not False:raise ValueError('Feed channel, sequence or apply policy invalid')
 at=at or now();issued=utc(feed.get('issued_at'));expiry=utc(feed.get('expires_at'))
 if issued>at+timedelta(minutes=5) or expiry<=at or not timedelta(0)<expiry-issued<=timedelta(days=7):raise ValueError('Feed expired, not yet valid or exceeds its bounded lifetime')
 artifact=feed.get('artifact')
 if not isinstance(artifact,dict):raise ValueError('Artifact metadata missing')
 https(artifact.get('url'),set(trust['artifact_hosts']));size=artifact.get('size_bytes')
 if type(size) is not int or not 1<=size<=MAX_ARTIFACT or any(not isinstance(artifact.get(k),str) or not HEX.fullmatch(artifact[k]) for k in ('sha256','manifest_sha256')):raise ValueError('Invalid artifact size/digest')
 if artifact.get('flavor') not in ('core','full','optional-interop','optional-engineering','optional-scene','optional-render'):raise ValueError('Unknown artifact flavor')
 previous=None
 if state is not None:
  if not isinstance(state,dict) or state.get('schema_version')!='archjia-update-sequence-state/1' or state.get('source_id')!=digest(trust['feed_url'].encode()):raise ValueError('Update sequence state belongs to another source')
  channels=state.get('channels')
  if not isinstance(channels,dict):raise ValueError('Invalid update sequence state')
  previous=channels.get(channel)
  if previous:
   if not isinstance(previous,dict) or type(previous.get('sequence')) is not int or not isinstance(previous.get('feed_sha256'),str) or not HEX.fullmatch(previous['feed_sha256']):raise ValueError('Invalid previous acknowledgement')
   if sequence<previous['sequence'] or current<version_key(previous.get('version')):raise ValueError('Feed replay/downgrade rejected')
   if sequence==previous['sequence'] and digest(canonical(feed))!=previous['feed_sha256']:raise ValueError('A release sequence cannot be reused for different content')
 result.update(ok=True,version=version,channel=channel,sequence=sequence,artifact=artifact,already_acknowledged=bool(previous and sequence==previous['sequence']),automatic_apply=False,production_https_operated=False)
 return result

def check_update(trust_path,state_path=None,fetcher=None,at=None):
 trust_path=local(trust_path)
 if not trust_path.is_file():return {'ok':False,'code':'RELEASE_SOURCE_NOT_CONFIGURED','production_https_operated':False,'automatic_apply':False,'publisher_identity_independently_verified':False}
 trust=validate_trust(decode(trust_path.read_bytes()));state=decode(local(state_path).read_bytes()) if state_path and Path(state_path).is_file() else None
 if fetcher is None:
  from maintenance import fetch_https
  fetcher=fetch_https
 raw=fetcher(trust['feed_url'],1024*1024,[https(trust['feed_url'])])
 if not isinstance(raw,bytes) or len(raw)>1024*1024:raise ValueError('Feed exceeds bounded size')
 feed=decode(raw);review=verify_feed(feed,trust,state,at);review.update(trust_sha256=sha_file(trust_path),feed_sha256=digest(canonical(feed)),feed=feed)
 return review
def download_update(trust_path,state_path,output,confirmed=False,fetcher=None,at=None):
 if confirmed is not True:raise ValueError('Explicit download intent required')
 output=local(output)
 if output.exists():raise ValueError('Download destination already exists; no replay')
 review=check_update(trust_path,state_path,fetcher,at)
 if not review['ok']:return review
 trust=validate_trust(decode(Path(trust_path).read_bytes()))
 if sha_file(trust_path)!=review['trust_sha256']:raise ValueError('Trust changed during download review')
 if fetcher is None:
  from maintenance import fetch_https
  fetcher=fetch_https
 artifact=review['artifact'];raw=fetcher(artifact['url'],artifact['size_bytes'],trust['artifact_hosts'])
 if not isinstance(raw,bytes) or len(raw)!=artifact['size_bytes'] or digest(raw)!=artifact['sha256']:raise ValueError('Downloaded artifact size/hash mismatch; no output written')
 # Trust revocation during the network request must take effect before storage.
 if sha_file(trust_path)!=review['trust_sha256']:raise ValueError('Trust changed/revoked during network request')
 output.parent.mkdir(parents=True,exist_ok=True)
 with output.open('xb') as stream:stream.write(raw)
 receipt=output.with_name(output.name+'.verified-feed.json');write_new(receipt,{k:v for k,v in review.items() if k!='feed'}|{'signed_feed':review['feed'],'downloaded':True,'applied':False,'local_artifact':str(output)})
 return {'ok':True,'artifact':str(output),'receipt':str(receipt),'applied':False,'automatic_apply':False,'publisher_identity_independently_verified':False}
def acknowledge(trust_path,state_path,feed_path,artifact_path,confirmed=False,at=None):
 if confirmed is not True:raise ValueError('Explicit acknowledgement intent required')
 trust_path=local(trust_path);state_path=local(state_path);feed_path=local(feed_path);artifact_path=local(artifact_path)
 trust=validate_trust(decode(trust_path.read_bytes()));before=sha_file(state_path) if state_path.exists() else None;state=decode(state_path.read_bytes()) if before else None;feed=decode(feed_path.read_bytes())
 review=verify_feed(feed,trust,state,at)
 if review['already_acknowledged']:raise ValueError('Sequence already acknowledged; no replay write')
 if sha_file(artifact_path)!=review['artifact']['sha256'] or artifact_path.stat().st_size!=review['artifact']['size_bytes']:raise ValueError('Acknowledged artifact does not match signed bytes')
 import zipfile
 with zipfile.ZipFile(artifact_path) as archive:
  if digest(archive.read('package-manifest.json'))!=review['artifact']['manifest_sha256']:raise ValueError('Acknowledged package manifest differs from signed feed')
  manifest=decode(archive.read('package-manifest.json'))
  if manifest.get('version')!=review['version'] or manifest.get('flavor','full')!=review['artifact']['flavor']:raise ValueError('Package identity differs from signed feed')
 value=copy.deepcopy(state) if state else {'schema_version':'archjia-update-sequence-state/1','source_id':digest(trust['feed_url'].encode()),'channels':{}}
 value['channels'][review['channel']]={'sequence':review['sequence'],'version':review['version'],'feed_sha256':digest(canonical(feed)),'trust_revision':trust['revision']}
 state_path.parent.mkdir(parents=True,exist_ok=True);temporary=local(state_path.with_name('.'+state_path.name+'-'+uuid.uuid4().hex+'.tmp'))
 with temporary.open('xb') as stream:stream.write(encoded(value))
 if (sha_file(state_path) if state_path.exists() else None)!=before:raise ValueError('Sequence state changed; no acknowledgement overwrite')
 os.replace(temporary,state_path);return {'ok':True,'sequence':review['sequence'],'state_sha256':sha_file(state_path),'installation_verified':False,'scope':'Receipt acceptance prevents feed replay; it does not execute or certify an installation.'}

def operational_status(root=ROOT):
 root=Path(root);trust=root/'config/release-trust.json'
 return {'ok':True,'production_https_feed':'NOT_CONFIGURED' if not trust.is_file() else 'CONFIGURED_NOT_OPERATIONALLY_CERTIFIED','publisher_identity':'NOT_INDEPENDENTLY_VERIFIED','authenticode':'UNSIGNED','sketchup_official_rbz_signing':'UNSIGNED','official_signing_provided':False,'feed_signing_tool':'Windows RSA-SHA256 with user-provided private key; public verification is portable','automatic_remote_apply':False,'remote_installation_or_production_service_verified':False,'legacy_code_update_route':'maintenance.py is separate, code-only and bounded to 64 MiB; this tool downloads signed full/optional artifacts up to 512 MiB for separate reviewed inspection.'}
def main():
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
 s=sub.add_parser('status');s.add_argument('--root',type=Path,default=ROOT)
 s=sub.add_parser('prepare-feed');s.add_argument('--artifact',type=Path,required=True);s.add_argument('--url',required=True);s.add_argument('--version',required=True);s.add_argument('--channel',choices=('developer-preview','stable'),required=True);s.add_argument('--sequence',type=int,required=True);s.add_argument('--key-id',required=True);s.add_argument('--manifest-sha256',required=True);s.add_argument('--flavor',default='full');s.add_argument('--output',type=Path,required=True)
 s=sub.add_parser('sign-feed');s.add_argument('--request',type=Path,required=True);s.add_argument('--private-key',type=Path,required=True);s.add_argument('--public-key',type=Path,required=True);s.add_argument('--output',type=Path,required=True)
 s=sub.add_parser('plan-trust');s.add_argument('--trust',type=Path,required=True);s.add_argument('--desired',type=Path,required=True);s.add_argument('--output',type=Path,required=True)
 s=sub.add_parser('apply-trust');s.add_argument('--plan',type=Path,required=True);s.add_argument('--sha256',required=True);s.add_argument('--confirmed',action='store_true')
 for action in ('check','download','acknowledge'):
  s=sub.add_parser(action);s.add_argument('--trust',type=Path,required=True);s.add_argument('--state',type=Path)
  if action=='download':s.add_argument('--output',type=Path,required=True);s.add_argument('--confirmed',action='store_true')
  if action=='acknowledge':s.add_argument('--feed',type=Path,required=True);s.add_argument('--artifact',type=Path,required=True);s.add_argument('--confirmed',action='store_true')
 a=p.parse_args()
 if a.action=='status':return operational_status(a.root)
 if a.action=='prepare-feed':value=unsigned_feed(a.artifact,a.url,a.version,a.channel,a.sequence,a.key_id,a.manifest_sha256,a.flavor);write_new(a.output,value);return {'ok':True,'request':str(a.output),'signed':False,'publisher_identity_verified':False}
 if a.action=='sign-feed':value=sign_feed(decode(local(a.request).read_bytes()),a.private_key,decode(local(a.public_key).read_bytes()));write_new(a.output,value);return {'ok':True,'feed':str(a.output),'key_id':value['signing_key_id'],'publisher_identity_verified':False,'authenticode_verified':False}
 if a.action=='plan-trust':value=plan_trust(a.trust,decode(local(a.desired).read_bytes()));write_new(a.output,value);return {'ok':True,'plan':str(a.output),'sha256':sha_file(a.output),'applied':False}
 if a.action=='apply-trust':return apply_trust(a.plan,a.sha256,a.confirmed)
 if a.action=='check':return check_update(a.trust,a.state)
 if a.action=='download':return download_update(a.trust,a.state,a.output,a.confirmed)
 if not a.state:raise ValueError('Acknowledgement requires an explicit local sequence state path')
 return acknowledge(a.trust,a.state,a.feed,a.artifact,a.confirmed)
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:result=main()
 except Exception as error:result={'ok':False,'error':str(error),'automatic_apply':False}
 print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result['ok'] else 1)
