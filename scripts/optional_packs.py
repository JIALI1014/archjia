"""Hash-bound optional dependencies inside one portable core installation.

No pip/global Python modification, host launch or automatic network download.
Managed installations switch complete slots instead of editing a slot in place.
"""
from __future__ import annotations
import argparse,contextlib,copy,hashlib,json,os,shutil,subprocess,sys,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import build_distribution as dist,lifecycle,package_layout as layout
from release_contract import decode
SCHEMA='archjia-optional-installations/1'

def encoded(value):return dist.encoded(value)
def sha(path):
 with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def load(path):return decode(Path(path).read_bytes())
def safe(root,name):return lifecycle._safe_path(root,name)
def atomic(path,value):
 path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name('.'+path.name+'-'+uuid.uuid4().hex+'.tmp')
 with tmp.open('xb') as f:f.write(encoded(value))
 os.replace(tmp,path)
def base(root):
 root=lifecycle._root(root)
 from core.managed_runtime import location
 if location(root) is not None:raise ValueError('MANAGED_SLOT_IMMUTABLE: switch a complete managed core/full slot; optional overlays are portable-only')
 manifest=load(safe(root,'package-manifest.json'));release=load(safe(root,'release-config.json'))
 if manifest.get('schema_version')!='archjia-distribution/1' or manifest.get('product')!='ArchJIA' or manifest.get('flavor') not in ('core','full') or manifest.get('release_contract_checked') is not True:raise ValueError('Select a contract-checked core/full installation')
 if release.get('version')!=manifest['version'] or release.get('python_abi')!=layout.ABI:raise ValueError('Base version/ABI mismatch')
 return root,manifest,release
def registry(root):
 path=safe(root,'state/optional-packs/registry.json')
 value=load(path) if path.is_file() else {'schema_version':SCHEMA,'base_manifest_sha256':sha(root/'package-manifest.json'),'packs':{},'pending':None}
 if value.get('schema_version')!=SCHEMA or value.get('base_manifest_sha256')!=sha(root/'package-manifest.json') or not isinstance(value.get('packs'),dict):raise ValueError('Optional registry/base identity changed')
 return value
def save_registry(root,value):atomic(safe(root,'state/optional-packs/registry.json'),value)
def verify_core_payload(root,manifest):
 for row in manifest['files']:
  if row['path'].startswith(('core/','mcp/','scripts/','extensions/','bridges/','runtime/python/')):check_files(root,[row])

@contextlib.contextmanager
def workflow_lease(root):
 path=safe(root,'state/locks/native-broker.lock');path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('a+b') as stream:
  if stream.seek(0,2)==0:stream.write(b'0');stream.flush()
  stream.seek(0)
  if os.name=='nt':
   import msvcrt
   try:msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
   except OSError as error:raise ValueError('An ArchJIA workflow is active; do not change its optional runtime') from error
  else:
   import fcntl
   fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
  try:yield
  finally:
   stream.seek(0)
   if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
   else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
def check_files(root,rows):
 for row in rows:
  path=safe(root,row['path'])
  if not path.is_file() or path.stat().st_size!=row['bytes'] or sha(path)!=row['sha256']:raise ValueError('Owned optional file changed: '+row['path'])
def status(root):
 root,manifest,release=base(root);value=registry(root);rows={}
 for name in layout.GROUPS:
  if manifest['flavor']=='full':rows[name]={'state':'bundled','available':True,'scope':'Bundled files; use preflight to check imports/external conditions.'}
  elif name not in value['packs']:rows[name]={'state':'not_installed','available':False}
  else:
   try:check_files(root,value['packs'][name]['files']);rows[name]={'state':'installed','available':not bool(value.get('pending')),'version':value['packs'][name]['version']}
   except (OSError,ValueError) as error:rows[name]={'state':'changed_requires_review','available':False,'error':str(error)}
 return {'ok':not bool(value.get('pending')) and all(r['state']!='changed_requires_review' for r in rows.values()),'flavor':manifest['flavor'],'version':release['version'],'packs':rows,'pending':value.get('pending'),'global_environment_changed':False,'host_processes_started':False}
def _fault(hook,point):
 if hook:hook(point)

def clean_empty_parents(root,rows):
 """Remove only empty parents within fixed optional namespaces; keep foreign files."""
 candidates=set()
 for row in rows:
  parent=safe(root,row['path']).parent
  while parent!=root and parent.is_relative_to(root):
   if not any(layout.is_payload(group,parent.relative_to(root).as_posix()+'/') for group in layout.GROUPS):break
   candidates.add(parent);parent=parent.parent
 for parent in sorted(candidates,key=lambda p:len(p.parts),reverse=True):
  try:parent.rmdir()
  except OSError:pass
def _restore_created(root,created):
 errors=[]
 for row in reversed(created):
  try:
   path=safe(root,row['path'])
   if path.exists():check_files(root,[row]);path.unlink()
  except Exception as error:errors.append({'path':row['path'],'error':str(error)})
 if not errors:clean_empty_parents(root,created)
 return errors
def install(root,package,expected_sha256,confirmed=False,fault=None):
 if confirmed is not True:raise ValueError('Explicit optional installation intent is required')
 package=Path(package).absolute()
 if not isinstance(expected_sha256,str) or len(expected_sha256)!=64 or sha(package)!=expected_sha256:raise ValueError('Reviewed optional ZIP hash differs')
 root,manifest,release=base(root)
 if manifest['flavor']!='core':raise ValueError('Full bundles already contain optional components; use a fresh core for overlays')
 verify_core_payload(root,manifest)
 with lifecycle._lock(root),workflow_lease(root):
  previous=registry(root)
  if previous.get('pending'):raise ValueError('An earlier optional operation requires review')
  identifier=uuid.uuid4().hex;folder=safe(root,'state/optional-packs/transactions/'+identifier);folder.mkdir(parents=True)
  stage=folder/'package';dist.extract_verified(package,stage)
  from release_contract import verify_artifact
  verify_artifact(stage)
  info=load(stage/'optional-pack.json');group=info.get('id');pack_manifest=load(stage/'package-manifest.json')
  if group not in layout.GROUPS or pack_manifest.get('flavor')!='optional-'+group or info.get('version')!=release['version'] or info.get('requires_core_version')!=release['version'] or info.get('python_abi')!=release['python_abi']:raise ValueError('Optional pack version/ABI/base does not match')
  expected=layout.optional_metadata(group,release['version'])
  for key in ('payload_prefixes','exact_payload_paths','requires_packs'):
   if info.get(key)!=expected[key]:raise ValueError('Optional package cannot expand its namespace/dependency contract')
  if group in previous['packs']:raise ValueError('Optional pack already installed; remove its reviewed version first')
  if any(name not in previous['packs'] for name in expected['requires_packs']):raise ValueError('REQUIRED_PACK_MISSING: '+', '.join(expected['requires_packs']))
  for name in expected['requires_packs']:check_files(root,previous['packs'][name]['files'])
  rows=[r for r in pack_manifest['files'] if layout.is_payload(group,r['path'])]
  if not rows:raise ValueError('Optional payload is empty')
  base_names={r['path'].casefold() for r in manifest['files']}
  for row in rows:
   target=safe(root,row['path'])
   if row['path'].casefold() in base_names or target.exists():raise ValueError('Optional target collides with base or existing files: '+row['path'])
  value=copy.deepcopy(previous);value['pending']={'id':identifier,'action':'install','group':group};save_registry(root,value)
  receipt={'schema_version':'archjia-optional-transaction/1','id':identifier,'state':'installing','ok':False,'group':group,'created':[],'global_environment_changed':False};atomic(folder/'receipt.json',receipt)
  try:
   for row in rows:
    source=dist.under(stage,row['path']);target=safe(root,row['path']);target.parent.mkdir(parents=True,exist_ok=True)
    receipt['created'].append(row);atomic(folder/'receipt.json',receipt)
    with source.open('rb') as inp,target.open('xb') as out:shutil.copyfileobj(inp,out,1024*1024)
    check_files(root,[row]);_fault(fault,'after_copy')
   _fault(fault,'before_commit')
   value['packs'][group]={'id':group,'version':info['version'],'requires_packs':info['requires_packs'],'package_sha256':expected_sha256,'manifest_sha256':sha(stage/'package-manifest.json'),'files':rows,'package_metadata':str(stage),'sbom_sha256':sha(stage/'sbom.spdx.json'),'receipt':str(folder/'receipt.json')};value['pending']=None;save_registry(root,value)
   receipt.update(ok=True,state='installed');atomic(folder/'receipt.json',receipt)
  except Exception as error:
   errors=_restore_created(root,receipt['created'])
   if not errors:
    try:save_registry(root,previous)
    except Exception as failure:errors.append({'path':'registry','error':str(failure)})
   receipt.update(state='rolled_back' if not errors else 'recovery_required',error=str(error),recovery_errors=errors);atomic(folder/'receipt.json',receipt);raise
  return {'ok':True,'group':group,'files':len(rows),'receipt':str(folder/'receipt.json'),'global_environment_changed':False,'host_processes_started':False}
def plan_remove(root,group):
 root,manifest,release=base(root)
 if group not in layout.GROUPS:raise ValueError('Unknown optional group')
 with lifecycle._lock(root):
  value=registry(root)
  if value.get('pending'):raise ValueError('Pending optional operation requires review')
  if manifest['flavor']=='full':raise ValueError('Bundled full components are not overlay-owned; use core packaging instead')
  if group not in value['packs']:raise ValueError('Optional group is not installed')
  dependents=[name for name,p in value['packs'].items() if group in p['requires_packs']]
  if dependents:raise ValueError('Remove dependent packs first: '+', '.join(dependents))
  rows=value['packs'][group]['files'];check_files(root,rows)
  plan={'schema_version':'archjia-optional-removal-plan/1','id':uuid.uuid4().hex,'root':str(root),'group':group,'registry_sha256':sha(root/'state/optional-packs/registry.json'),'files':rows}
  path=safe(root,'_audit/optional-removal-plans/'+plan['id']+'.json');path.parent.mkdir(parents=True,exist_ok=True)
  with path.open('xb') as f:f.write(encoded(plan))
 return {'ok':True,'dry_run':True,'plan_path':str(path),'sha256':sha(path),'files':len(rows)}
def remove(plan_path,expected_sha256,confirmed=False,fault=None):
 if confirmed is not True:raise ValueError('Explicit reviewed optional removal intent required')
 path=Path(plan_path).absolute()
 if sha(path)!=expected_sha256:raise ValueError('Reviewed removal hash differs')
 plan=load(path);root,manifest,release=base(plan['root'])
 if plan.get('schema_version')!='archjia-optional-removal-plan/1' or path!=safe(root,'_audit/optional-removal-plans/'+plan['id']+'.json'):raise ValueError('Use a saved owned removal plan')
 verify_core_payload(root,manifest)
 with lifecycle._lock(root),workflow_lease(root):
  value=registry(root);group=plan['group'];previous=copy.deepcopy(value)
  if value.get('pending') or sha(root/'state/optional-packs/registry.json')!=plan['registry_sha256'] or value['packs'].get(group,{}).get('files')!=plan['files']:raise ValueError('Optional state changed; no removals')
  if any(group in p['requires_packs'] for p in value['packs'].values()):raise ValueError('Installed dependent pack blocks removal')
  check_files(root,plan['files']);folder=safe(root,'state/optional-packs/removals/'+plan['id'])
  if folder.exists():raise ValueError('Removal was already submitted; inspect receipt')
  folder.mkdir(parents=True)
  for row in plan['files']:
   target=dist.under(folder/'backup',row['path']);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(safe(root,row['path']),target)
   if sha(target)!=row['sha256']:raise ValueError('Optional recovery backup differs')
  value['pending']={'id':plan['id'],'group':group,'action':'remove'};save_registry(root,value)
  receipt={'ok':False,'state':'removing','removed':[],'group':group};atomic(folder/'receipt.json',receipt)
  try:
   for row in plan['files']:
    check_files(root,[row]);safe(root,row['path']).unlink();receipt['removed'].append(row);atomic(folder/'receipt.json',receipt);_fault(fault,'after_delete')
   _fault(fault,'before_commit');value['packs'].pop(group);value['pending']=None;save_registry(root,value);receipt.update(ok=True,state='removed');atomic(folder/'receipt.json',receipt)
  except Exception as error:
   errors=[]
   for row in receipt['removed']:
    try:
     target=safe(root,row['path']);target.parent.mkdir(parents=True,exist_ok=True)
     if target.exists():raise ValueError('Recovery target occupied; preserve later file')
     shutil.copy2(dist.under(folder/'backup',row['path']),target);check_files(root,[row])
    except Exception as failure:errors.append({'path':row['path'],'error':str(failure)})
   if not errors:
    try:save_registry(root,previous)
    except Exception as failure:errors.append({'path':'registry','error':str(failure)})
   receipt.update(state='rolled_back' if not errors else 'recovery_required',error=str(error),recovery_errors=errors);atomic(folder/'receipt.json',receipt);raise
 clean_empty_parents(root,receipt['removed'])
 return {'ok':True,'group':group,'receipt':str(folder/'receipt.json'),'files':len(receipt['removed']),'global_environment_changed':False}
def preflight(root,group):
 state=status(root)
 if group not in layout.GROUPS or not state['packs'][group]['available']:return {'ok':False,'code':'OPTIONAL_PACK_NOT_AVAILABLE','group':group,'state':state}
 root=Path(root)
 if group in ('interop','engineering'):
  modules=('ezdxf','ifcopenshell','shapely','pypdf') if group=='interop' else ('honeybee','honeybee_energy','honeybee_radiance','specklepy')
  code="import sys,json,importlib;from pathlib import Path;r=Path(sys.argv[1]);sys.path[:0]=[str(r/'runtime/interop-site'),str(r/'runtime/backends-site')];names=json.loads(sys.argv[2]);print(json.dumps({n:getattr(importlib.import_module(n),'__file__',None) for n in names}))"
  result=subprocess.run([str(root/'runtime/python/python.exe'),'-B','-c',code,str(root),json.dumps(modules)],capture_output=True,timeout=60,env={**os.environ,'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','PYTHONIOENCODING':'utf-8'},creationflags=0x08000000 if os.name=='nt' else 0)
  return {'ok':result.returncode==0,'group':group,'imports':json.loads(result.stdout.decode('utf-8-sig')) if result.returncode==0 else None,'error':result.stderr.decode('utf-8',errors='replace')[-1200:] if result.returncode else None,'external_engines_verified':False}
 if group=='scene':
  result=subprocess.run([str(root/'runtime/node/node.exe'),'--version'],capture_output=True,timeout=15,creationflags=0x08000000 if os.name=='nt' else 0)
  return {'ok':result.returncode==0,'node':result.stdout.decode().strip(),'pascal_connector_started':False,'scene_reset':False}
 return {'ok':True,'group':'render','source_artifacts_available':True,'service_ready':False,'model_weights_bundled':False,'scope':'No provider activation, host plugin enablement or render performed.'}
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('status','install','plan-remove','remove','preflight'));p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--package',type=Path);p.add_argument('--sha256');p.add_argument('--group',choices=layout.GROUPS);p.add_argument('--plan',type=Path);p.add_argument('--confirmed',action='store_true');a=p.parse_args()
 if a.action=='status':return status(a.root)
 if a.action=='install':return install(a.root,a.package,a.sha256,a.confirmed)
 if a.action=='plan-remove':return plan_remove(a.root,a.group)
 if a.action=='remove':return remove(a.plan,a.sha256,a.confirmed)
 return preflight(a.root,a.group)
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:value=main()
 except Exception as error:value={'ok':False,'error':str(error),'automatic_replay':False}
 print(json.dumps(value,ensure_ascii=False,indent=2));raise SystemExit(0 if value['ok'] else 1)
