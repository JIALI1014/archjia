"""Executable distribution contract. Integrity and production identity are distinct."""
from __future__ import annotations
import argparse,hashlib,json,os,re,struct,sys
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
SCHEMA='archjia-release-contract/1'
FLAVORS=('core','full','optional-interop','optional-engineering','optional-scene','optional-render')
HEX=re.compile(r'[0-9a-f]{64}')
VERSION=re.compile(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z.-]+))?')
PRIVATE=re.compile(r'(?m)^\s*-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|<RSAKeyValue>.*?<D>[^<]+</D>',re.S)
TOKEN=re.compile(r'''(?i)(?:api[_-]?key|access[_-]?token|password)\s*[=:]\s*["'](?:sk-|ghp_|github_pat_)[A-Za-z0-9_\-]{12,}''')
# The npm source lock retains this exact upstream TypeScript configuration.
# JSONC is a byte-bound exception, never a fallback for arbitrary JSON members.
PINNED_JSONC={'providers/presentation/node_modules/jszip/tsconfig.json':'513defa2eb1fc4aed9407b2b08fb21ab1c9c54b043609fe6c2b344891392606d'}

def digest(raw):return hashlib.sha256(raw).hexdigest()
def encoded(value):return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode('utf-8')
def _pairs(items):
 result={}
 for key,value in items:
  if key in result:raise ValueError('Duplicate release JSON field: '+key)
  result[key]=value
 return result
def decode(raw):return json.loads(raw.decode('utf-8-sig'),object_pairs_hook=_pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('Nonfinite release JSON')))

def _jsonc_text(text):
 """Remove comments/trailing commas outside JSON strings, retaining newlines."""
 result=[];index=0;quoted=False;escaped=False
 while index<len(text):
  char=text[index]
  if quoted:
   result.append(char)
   if escaped:escaped=False
   elif char=='\\':escaped=True
   elif char=='"':quoted=False
   index+=1;continue
  if char=='"':quoted=True;result.append(char);index+=1;continue
  if text.startswith('//',index):
   result.extend('  ');index+=2
   while index<len(text) and text[index] not in '\r\n':result.append(' ');index+=1
   continue
  if text.startswith('/*',index):
   result.extend('  ');index+=2
   while index<len(text) and not text.startswith('*/',index):
    result.append(text[index] if text[index] in '\r\n' else ' ');index+=1
   if index>=len(text):raise ValueError('Unterminated pinned JSONC comment')
   result.extend('  ');index+=2;continue
  result.append(char);index+=1
 cleaned=''.join(result);result=list(cleaned);quoted=False;escaped=False
 for index,char in enumerate(cleaned):
  if quoted:
   if escaped:escaped=False
   elif char=='\\':escaped=True
   elif char=='"':quoted=False
  elif char=='"':quoted=True
  elif char==',':
   following=index+1
   while following<len(cleaned) and cleaned[following] in ' \t\r\n':following+=1
   if following<len(cleaned) and cleaned[following] in '}]':result[index]=' '
 return ''.join(result)

def decode_member(name,raw):
 """Decode a scanned JSON member without mutating its distributed bytes."""
 text=raw.decode('utf-8-sig')
 # Scan the original text, including comments, before normalization or pin checks.
 if PRIVATE.search(text) or TOKEN.search(text):raise ValueError('Private key/credential material in release: '+name)
 expected=PINNED_JSONC.get(name)
 if expected is not None:
  if digest(raw)!=expected:raise ValueError('Pinned JSONC member content differs: '+name)
  value=decode(_jsonc_text(text).encode('utf-8'))
 else:value=decode(raw)
 _scan_json(value,name)
 return value
def content(value):return value if isinstance(value,bytes) else Path(value).read_bytes()
def relative(name):
 if not isinstance(name,str) or not name:raise ValueError('Unsafe contract member path')
 p=PurePosixPath(name)
 if p.is_absolute() or p.as_posix()!=name or '\\' in name or any(part in ('.','..') or re.search(r'[<>:"|?*\x00-\x1f]',part) or re.fullmatch(r'(?:con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?',part,re.I) or part.endswith((' ','.')) for part in p.parts):raise ValueError('Unsafe contract member path')
 return name
def _object(value,label):
 if not isinstance(value,dict):raise ValueError(label+' must be an object')
 return value
def _hash(value,label):
 if not isinstance(value,str) or not HEX.fullmatch(value):raise ValueError(label+' must be a SHA-256')
 return value
def _paths(value,label):
 if not isinstance(value,list) or not value or len(set(value))!=len(value):raise ValueError(label+' must contain unique required paths')
 return [relative(p) for p in value]

def validate_contract(value):
 value=_object(value,'Release contract')
 if value.get('schema_version')!=SCHEMA or value.get('product')!='ArchJIA' or type(value.get('contract_revision')) is not int or value['contract_revision']!=1:raise ValueError('Unsupported release contract')
 if not VERSION.fullmatch(str(value.get('release_version',''))) or value.get('platform')!='windows-x64':raise ValueError('Invalid contract release/platform')
 compatibility=_object(value.get('compatibility'),'Compatibility')
 expected={'bridge_protocol':'archjia.bridge/1','project_config_contract':'archjia-project-config/1','managed_layout_version':1,'python_abi':'cp313-win_amd64','runtime_cohort':'code-python-node-native-slot/1','native_document_handshake_required':True}
 if any(type(compatibility.get(k)) is not type(v) or compatibility[k]!=v for k,v in expected.items()):raise ValueError('Unsupported protocol/config/runtime compatibility')
 for field in ('required_common','required_application','required_full'):_paths(value.get(field),field)
 packs=_object(value.get('optional_packs'),'Optional packs')
 if set(packs)!={'interop','engineering','scene','render'}:raise ValueError('Optional pack set is incomplete')
 for name,pack in packs.items():
  _object(pack,'Optional pack');requires=pack.get('requires_packs')
  if not isinstance(requires,list) or len(set(requires))!=len(requires) or set(requires)-set(packs) or name in requires:raise ValueError('Invalid optional dependency contract')
  if name=='engineering' and requires!=['interop']:raise ValueError('Engineering requires the matching interop ABI')
  prefixes=pack.get('prefixes')
  if not isinstance(prefixes,list) or not prefixes or any(not isinstance(p,str) or not p.endswith('/') for p in prefixes):raise ValueError('Optional prefixes required')
  for prefix in prefixes:relative(prefix.rstrip('/'))
  exact=pack.get('exact_paths')
  if not isinstance(exact,list) or len(set(exact))!=len(exact):raise ValueError('Optional exact payload paths required')
  for name in exact:relative(name)
 channels=_object(value.get('channels'),'Channels')
 if set(channels)!={'developer-preview','stable'}:raise ValueError('Preview and stable channel policies are required')
 if channels['developer-preview'].get('code_tests_required') is not True or channels['developer-preview'].get('final_integrity_required') is not True:raise ValueError('Preview cannot skip tests or final integrity')
 if channels['stable'].get('code_tests_required') is not True or channels['stable'].get('final_integrity_required') is not True:raise ValueError('Stable cannot skip tests or final integrity')
 for key in ('independent_windows_required','native_matrix_required','production_https_required','publisher_signing_required'):
  if channels['stable'].get(key) is not True:raise ValueError('Stable promotion cannot bypass external acceptance')
 if value.get('operational_status',{}).get('cryptographic_self_test_is_production_identity') is not False:raise ValueError('Self-test must not certify production publisher identity')
 return value

def _scan_json(value,path):
 if isinstance(value,dict):
  if value.get('kty') in ('RSA','EC','OKP') and any(isinstance(value.get(k),str) and value[k] for k in ('d','p','q','dp','dq','qi')):raise ValueError('Private JWK material in release member: '+path)
  for key,item in value.items():
   normalized=re.sub(r'([a-z0-9])([A-Z])',r'\1_\2',key).lower().replace('-','_')
   # Tokenizer vocabularies map arbitrary words (including these names) to
   # integer IDs. Integers/bools do not contain private signing material.
   if normalized in ('private_key','private_key_pem','rsa_private_key','private_exponent') and isinstance(item,(str,dict,list)) and item not in ('',{},[]):raise ValueError('Private signing material in release member: '+path)
   if normalized in ('bridge_token','api_key','access_token','password') and isinstance(item,str) and len(item)>16 and not item.startswith(('${','REPLACE_','YOUR_')):raise ValueError('Credential literal in release member: '+path)
   _scan_json(item,path)
 elif isinstance(value,list):
  for item in value:_scan_json(item,path)
def scan_private(files):
 for name,value in files.items():
  relative(name)
  if name.casefold().split('/')[-1] in ('bridge-token','id_rsa','id_ed25519') or name.casefold().endswith(('.pfx','.p12','.key')):raise ValueError('Private key/credential file in release: '+name)
  raw=content(value)
  if name.casefold().endswith('.json'):
   decode_member(name,raw);continue
  try:text=raw.decode('utf-8-sig')
  except UnicodeError:continue
  if PRIVATE.search(text) or TOKEN.search(text):raise ValueError('Private key/credential material in release: '+name)

def _pe(raw,label):
 if len(raw)<64 or raw[:2]!=b'MZ':raise ValueError('Required Windows runtime is not PE: '+label)
 offset=struct.unpack_from('<I',raw,0x3c)[0]
 if offset+6>len(raw) or raw[offset:offset+4]!=b'PE\x00\x00' or struct.unpack_from('<H',raw,offset+4)[0]!=0x8664:raise ValueError('Required runtime is not Windows x64 PE: '+label)

def validate_evidence(evidence,version,files,flavor):
 evidence=_object(evidence,'Release evidence')
 if evidence.get('schema_version')!='archjia-release-evidence/1' or evidence.get('version')!=version:raise ValueError('Missing/mismatched release acceptance evidence')
 tests=_object(evidence.get('code_tests'),'Code tests')
 if tests.get('ok') is not True or type(tests.get('tests')) is not int or tests['tests']<1 or tests.get('failures')!=0 or tests.get('errors')!=0 or type(tests.get('failures')) is not int or type(tests.get('errors')) is not int or type(tests.get('skipped')) is not int or not 0<=tests['skipped']<tests['tests'] or tests.get('source_files_changed_during_run')!=[]:raise ValueError('Code tests/source freeze are incomplete or failed')
 _hash(tests.get('code_source_sha256'),'Code source digest');_hash(tests.get('receipt_sha256'),'Test receipt digest')
 sources=_object(evidence.get('source_files'),'Frozen source members')
 if flavor in ('core','full') and not {'core/native.py','scripts/setup.py','mcp/archjia_server.py'}<=set(sources):raise ValueError('Critical runtime source freeze is missing')
 for name,sha in sources.items():
  relative(name);_hash(sha,'Frozen member digest')
  if name in files and digest(content(files[name]))!=sha:raise ValueError('Source changed after accepted tests: '+name)
 return {'tests':tests['tests'],'skipped':tests['skipped'],'source_members_checked':sum(p in files for p in sources),'declared_test_receipt_sha256':tests['receipt_sha256'],'test_provenance_independently_authenticated':False}

def validate_selection(files,version,flavor='full',evidence=None):
 if flavor not in FLAVORS:raise ValueError('Unsupported package flavor')
 if not isinstance(files,dict) or not files:raise ValueError('Selected payload is empty')
 if 'release-contract.json' not in files:raise ValueError('RELEASE_CONTRACT_REQUIRED: production builds need release-contract.json')
 contract=validate_contract(decode(content(files['release-contract.json'])))
 if version!=contract['release_version']:raise ValueError('Build version differs from release contract')
 missing=[p for p in contract['required_common']+(contract['required_application'] if flavor in ('core','full') else ['optional-pack.json'])+(contract['required_full'] if flavor=='full' else []) if p not in files]
 if missing:raise ValueError('Required release members are missing: '+', '.join(missing))
 release=_object(decode(content(files['release-config.json'])),'Release metadata')
 if release.get('product')!='ArchJIA' or release.get('version')!=version or release.get('platform','').lower()!='windows-x64' or release.get('channel') not in contract['channels']:raise ValueError('Release metadata version/platform/channel mismatch')
 for name,expected in contract['compatibility'].items():
  if type(release.get(name)) is not type(expected) or release[name]!=expected:raise ValueError('Release metadata compatibility mismatch: '+name)
 channel=release['channel'];prerelease=VERSION.fullmatch(version).group(4) is not None
 if prerelease!=(channel=='developer-preview'):raise ValueError('Version prerelease and release channel disagree')
 if channel=='stable':raise ValueError('STABLE_PROMOTION_BLOCKED: independent Windows, native matrix, production HTTPS and publisher signing require a separately reviewed promotion policy; current tools issue preview artifacts only')
 embedded=decode(content(files['release-evidence.json']))
 if evidence is not None and encoded(evidence)!=encoded(embedded):raise ValueError('Embedded and requested release evidence differ')
 accepted=validate_evidence(embedded,version,files,flavor)
 scan_private(files)
 if flavor in ('core','full'):
  project=_object(decode(content(files['config/archjia.json'])),'Project configuration');plugin=_object(decode(content(files['.codex-plugin/plugin.json'])),'Plugin metadata')
  if project.get('product')!='ArchJIA' or project.get('version')!=version or project.get('protocol')!=contract['compatibility']['bridge_protocol'] or plugin.get('version')!=version:raise ValueError('Project/plugin/config version or protocol mismatch')
  for name in ('runtime/python/python.exe','runtime/python/python313.dll'):_pe(content(files[name]),name)
  if flavor=='full':_pe(content(files['runtime/node/node.exe']),'runtime/node/node.exe')
 else:
  pack=_object(decode(content(files['optional-pack.json'])),'Optional pack metadata');identifier=flavor[len('optional-'):]
  if pack.get('schema_version')!='archjia-optional-pack/1' or pack.get('id')!=identifier or pack.get('version')!=version or pack.get('python_abi')!=contract['compatibility']['python_abi'] or pack.get('requires_packs')!=contract['optional_packs'][identifier]['requires_packs']:raise ValueError('Optional pack/version/ABI/dependencies mismatch')
  spec=contract['optional_packs'][identifier];prefixes=spec['prefixes'];exact=spec['exact_paths']
  if pack.get('payload_prefixes')!=prefixes or pack.get('exact_payload_paths')!=exact:raise ValueError('Optional pack cannot extend its isolation contract')
  metadata=set(contract['required_common'])|{'optional-pack.json','package-manifest.json','checksums.sha256','sbom.spdx.json'}|set(exact)
  outside=[name for name in files if name not in metadata and not name.startswith(tuple(prefixes)) and not name.startswith('licenses/')]
  if outside:raise ValueError('Optional pack contains files outside its isolation prefixes: '+', '.join(outside[:10]))
  if not any(name.startswith(tuple(prefixes)) for name in files):raise ValueError('Optional pack payload is empty')
 return {'ok':True,'contract_revision':1,'version':version,'flavor':flavor,'channel':channel,'compatibility':contract['compatibility'],'code_evidence':accepted,'production_https_feed':contract['operational_status']['production_https_feed'],'publisher_identity_verified':False,'all_host_behavior_verified':False,'final_artifact_integrity_verified':False}

def verify_artifact(root,manifest_sha256=None,evidence=None):
 """Validate actual final bytes, not an embedded 'integrity passed' assertion."""
 root=Path(root).absolute()
 if root.is_symlink() or (hasattr(root,'is_junction') and root.is_junction()):raise ValueError('Linked artifact root refused')
 manifest_path=root/'package-manifest.json';raw=manifest_path.read_bytes()
 if manifest_sha256 is not None and digest(raw)!=_hash(manifest_sha256,'Manifest digest'):raise ValueError('Final manifest hash differs')
 manifest=_object(decode(raw),'Final manifest')
 if manifest.get('schema_version')!='archjia-distribution/1' or manifest.get('product')!='ArchJIA' or manifest.get('release_contract_checked') is not True:raise ValueError('Final package was not checked as a distributable release')
 records=manifest.get('files')
 if not isinstance(records,list) or not records:raise ValueError('Final manifest is empty')
 files={};expected={}
 for row in records:
  _object(row,'Manifest row');name=relative(row.get('path'));_hash(row.get('sha256'),'Member digest')
  if name in files or name in ('package-manifest.json','checksums.sha256'):raise ValueError('Duplicate or self-referential manifest row')
  target=root
  for part in PurePosixPath(name).parts:
   target=target/part
   if target.is_symlink() or (hasattr(target,'is_junction') and target.is_junction()):raise ValueError('Linked final member refused')
  data=target.read_bytes()
  if digest(data)!=row['sha256'] or type(row.get('bytes')) is not int or len(data)!=row['bytes']:raise ValueError('Final member bytes differ: '+name)
  files[name]=data;expected[name]=row['sha256']
 found=set()
 for parent,dirs,names in os.walk(root,followlinks=False):
  for name in dirs+names:
   target=Path(parent)/name
   if target.is_symlink() or (hasattr(target,'is_junction') and target.is_junction()):raise ValueError('Linked final inventory refused')
  found.update((Path(parent)/name).relative_to(root).as_posix() for name in names)
 if found!=set(files)|{'package-manifest.json','checksums.sha256'}:raise ValueError('Final artifact inventory differs')
 expected['package-manifest.json']=digest(raw)
 checks=(root/'checksums.sha256').read_text(encoding='utf-8').splitlines();parsed={}
 for line in checks:
  sha,separator,name=line.partition('  ')
  if not separator or name in parsed:raise ValueError('Invalid final checksum list')
  parsed[relative(name)]=_hash(sha,'Checksum digest')
 if parsed!=expected or 'sbom.spdx.json' not in files:raise ValueError('Final checksums/SBOM are incomplete')
 result=validate_selection(files,manifest.get('version'),manifest.get('flavor','full'),evidence)
 result.update(final_artifact_integrity_verified=True,file_count=len(files),manifest_sha256=digest(raw),scope='Exact final payload, contract and freeze checks; no production publisher identity, clean Windows or native-host certification.')
 return result

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('validate-contract','verify-artifact'));p.add_argument('--contract',type=Path,default=ROOT/'release-contract.json' if (ROOT/'release-contract.json').is_file() else ROOT/'assets/distribution/release-contract.json');p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--manifest-sha256');a=p.parse_args()
 if a.action=='validate-contract':value=validate_contract(decode(a.contract.read_bytes()));return {'ok':True,'version':value['release_version'],'stable_promotion_supported':False,'status':value['operational_status']}
 return verify_artifact(a.root,a.manifest_sha256)
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:result=main()
 except Exception as error:result={'ok':False,'error':str(error)}
 print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result['ok'] else 1)
