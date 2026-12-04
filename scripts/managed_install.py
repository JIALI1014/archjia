"""Opt-in full-slot installation with stable private data and joint rollback.

Portable setup is unchanged. This controller never launches a modeling host.
All apply/rollback/remove actions need a reviewed artifact and explicit intent.
"""
from __future__ import annotations
import argparse,contextlib,copy,hashlib,json,os,re,secrets,shutil,subprocess,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
ARCHIVED_CHECKPOINT_SWITCH_GUARD_VERSION=1
from core import managed_runtime as native
import build_distribution as distribution

MUTABLE=('config/','jobs/','state/','_audit/','.agents/')
CONTROLLER_FILES=('Launch ArchJIA.ps1','Launch ArchJIA.cmd')
def encoded(value):return native.encoded(value)
def read(path):return native.read(path)
def sha(path):
 with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def local(path):return native.local(path)
def atomic(path,value):
 path=local(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=local(path.with_name('.'+path.name+'-'+uuid.uuid4().hex));tmp.write_bytes(encoded(value));os.replace(tmp,path)
def default_root():return Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local'))).resolve()/'ArchJIA/Managed'
@contextlib.contextmanager
def lease(base):
 base=local(base);base.mkdir(parents=True,exist_ok=True);path=local(base/'operation.lock')
 with path.open('a+b') as stream:
  if stream.seek(0,2)==0:stream.write(b'0');stream.flush()
  stream.seek(0)
  try:
   if os.name=='nt':
    import msvcrt
    msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
   else:
    import fcntl
    fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
  except OSError as error:raise ValueError('MANAGED_IN_USE: close the managed broker before switching its code/runtime') from error
  try:yield
  finally:
   stream.seek(0)
   if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
   else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
def link(path,target):
 path=local(path);target=local(target);target.mkdir(parents=True,exist_ok=True);path.parent.mkdir(parents=True,exist_ok=True)
 if path.exists():raise ValueError('Managed data link destination already exists')
 if os.name=='nt':
  quote=lambda v:"'"+str(v).replace("'","''")+"'"
  subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+quote(path)+' -Target '+quote(target)+' | Out-Null'],check=True,capture_output=True)
 else:path.symlink_to(target,target_is_directory=True)
def unlink(path):
 if not native.linked(path):raise ValueError('Only a checked data-link body can be unlinked')
 if os.name=='nt' and path.is_junction():path.rmdir()
 else:path.unlink()
def installation(base):
 base=local(Path(base).absolute());value=read(local(base/'managed.json'))
 if value.get('schema_version')!=native.SCHEMA or value.get('root')!=str(base):raise ValueError('Managed installation identity mismatch')
 return base,value
def verify_slot(base,slot):
 base,record=installation(base);root=local(base/'versions'/slot);metadata=record['slots'][slot];manifest=local(root/'package-manifest.json')
 if sha(manifest)!=metadata['manifest_sha256']:raise ValueError('Managed slot manifest changed')
 info=native.identity(root)
 if info is None:raise ValueError('Managed slot marker missing')
 value=read(manifest);expected={r['path']:r for r in value['files']}
 for name,row in expected.items():
  if name.startswith('config/'):continue
  path=local(root/name)
  if not path.is_file() or sha(path)!=row['sha256']:raise ValueError('Managed immutable payload changed: '+name)
 actual=set()
 for parent,dirs,files in os.walk(root,followlinks=False):
  parent=Path(parent)
  for directory in list(dirs):
   rel=(parent/directory).relative_to(root).as_posix()
   if native.linked(parent/directory):
    if rel not in ('config','jobs','state/native'):raise ValueError('Unexpected managed payload redirect')
    dirs.remove(directory)
   elif rel in ('state','_audit','.agents'):dirs.remove(directory)
  actual.update((parent/name).relative_to(root).as_posix() for name in files)
 allowed=set(expected)|{'package-manifest.json','checksums.sha256','managed-slot.json'}
 if actual-allowed:raise ValueError('Unlisted immutable slot member: '+str(sorted(actual-allowed)[:3]))
 return {'ok':True,'slot':slot,'version':metadata['version'],'payload_files':len(expected),'immutable_by_hash_not_acl':True}
def health(root):
 root=Path(root);python=root/'runtime/python/python.exe'
 code="import json,sys,os,ctypes;from pathlib import Path;r=Path(sys.argv[1]);sys.path[:0]=[str(r),str(r/'mcp')];import archjia_server as b;import core.managed_runtime;v={'ok':len(b.CATALOG)>0,'python':sys.executable,'broker':b.__file__,'version':b.VERSION,'tools':len(b.CATALOG)};buffer=ctypes.create_unicode_buffer(32768);ctypes.windll.kernel32.GetModuleFileNameW(ctypes.c_void_p(ctypes.pythonapi._handle),buffer,len(buffer)) if os.name=='nt' else None;v['python_dll']=buffer.value;print(json.dumps(v))"
 result=subprocess.run([str(python),'-B','-c',code,str(root)],cwd=str(root),capture_output=True,timeout=60,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONIOENCODING':'utf-8','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'},creationflags=0x08000000 if os.name=='nt' else 0)
 if result.returncode:raise ValueError('MANAGED_HEALTH_FAILED: candidate Python/code import failed: '+result.stderr.decode('utf-8',errors='replace')[-1200:])
 value=json.loads(result.stdout.decode('utf-8-sig'))
 if value.get('ok') is not True or Path(value['python']).resolve()!=python.resolve() or Path(value['broker']).resolve()!=root/'mcp/archjia_server.py':raise ValueError('Candidate health imported a different runtime/code root')
 if os.name=='nt' and Path(value['python_dll']).resolve()!=root/'runtime/python/python313.dll':raise ValueError('Candidate imported a different Python DLL cohort')
 node=root/'runtime/node/node.exe'
 if node.is_file():
  node_result=subprocess.run([str(node),'--version'],capture_output=True,timeout=15,creationflags=0x08000000 if os.name=='nt' else 0)
  if node_result.returncode:raise ValueError('Candidate bundled Node failed')
  value['node']=node_result.stdout.decode().strip()
 if read(root/'package-manifest.json').get('flavor')=='full':
  probe="import sys,json,importlib;from pathlib import Path;r=Path(sys.argv[1]);sys.path[:0]=[str(r/'runtime/interop-site'),str(r/'runtime/backends-site')];names=('ezdxf','ifcopenshell','shapely','pypdf','honeybee','specklepy');print(json.dumps({n:importlib.import_module(n).__file__ for n in names}))"
  imported=subprocess.run([str(python),'-B','-c',probe,str(root)],capture_output=True,timeout=60,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'},creationflags=0x08000000 if os.name=='nt' else 0)
  if imported.returncode:raise ValueError('MANAGED_HEALTH_FAILED: bundled native/engineering dependency import failed')
  value['native_dependency_imports']=json.loads(imported.stdout.decode('utf-8-sig'))
 value.update(native_hosts_tested=False,global_settings_changed=False);return value
def _promote_staging(staging,target,manifest_sha256):
 """Retry only the same Windows rename after a checked child runtime exits.

 A short-lived file handle can outlast health()'s process wait. Never restart
 extraction, health, installation or activation, and never replace a target
 which appeared in the meantime. Persistent access failures remain failures.
 """
 staging=local(staging);target=local(target)
 identity=staging.stat();identity=(identity.st_dev,identity.st_ino)
 delays=(.1,.2,.4,.8);errors=[]
 for attempt in range(len(delays)+1):
  local(staging);local(target)
  if os.path.lexists(target):raise ValueError('Managed slot destination appeared during promotion; preserve it and review recovery')
  current=staging.stat()
  if not staging.is_dir() or (current.st_dev,current.st_ino)!=identity or sha(staging/'package-manifest.json')!=manifest_sha256:
   raise ValueError('Managed staging identity changed during promotion; preserve it and review recovery')
  try:
   staging.rename(target)
   return {'rename_attempts':attempt+1,'transient_windows_errors':errors,'automatic_apply_replay':False}
  except OSError as error:
   code=getattr(error,'winerror',None)
   if os.name!='nt' or code not in (5,32,33) or attempt==len(delays):raise
   errors.append(code);time.sleep(delays[attempt])

def plan(package,base=None):
 package=local(Path(package).absolute());base=local(Path(base or default_root()).absolute())
 if not package.is_file() or package.suffix.lower()!='.zip' or base==Path(base.anchor) or base.is_relative_to(ROOT/'state'):raise ValueError('Select a release ZIP and an independent exact managed installation directory')
 previous=None
 if (base/'managed.json').exists():
  _,record=installation(base);previous=read(base/'active.json')
 elif base.exists() and any(base.iterdir()):_bootstrap_state(base)
 review={'schema_version':'archjia-managed-plan/1','id':uuid.uuid4().hex,'installation':str(base),'package':str(package),'package_sha256':sha(package),'previous_active':previous,'bootstrap_sha256':sha(base/'bootstrap.json') if (base/'bootstrap.json').is_file() else None,'scope':'Complete code and bundled runtimes switch together; stable data and private credential are retained. Native writes remain pending after every activation.','host_processes_started':False,'global_ai_registration':'Separate explicit register operation only'}
 folder=ROOT/'_audit/managed-plans'/review['id'];folder.mkdir(parents=True);path=folder/'plan.json';path.write_bytes(encoded(review))
 return {'ok':True,'dry_run':True,'plan_path':str(path),'sha256':sha(path),'installation':str(base)}

def _bootstrap_state(base):
 marker=local(base/'bootstrap.json')
 if not marker.is_file():raise ValueError('Managed destination must be empty or already owned')
 value=read(marker)
 if value.get('schema_version')!='archjia-managed-bootstrap/1' or value.get('installation')!=str(base):raise ValueError('Initial installation ownership marker differs')
 allowed={'bootstrap.json','operation.lock','transactions','staging'}
 if any(path.name not in allowed or native.linked(path) for path in base.iterdir()):raise ValueError('Initial installation contains data or unknown files; review recovery without deleting them')
 for name in ('transactions','staging'):
  path=base/name
  if path.exists() and not path.is_dir():raise ValueError('Initial installation recovery directory has an unexpected type')
 expected=value.get('recovery_inventory')
 if expected is None or expected!=_bootstrap_inventory(base):raise ValueError('Initial installation recovery files changed or contain unknown files; preserve and review them')
 return value

def _bootstrap_inventory(base):
 """Bind retained failed-attempt evidence; never adopt later unknown content."""
 files={};directories=[]
 for name in ('transactions','staging'):
  folder=local(base/name)
  if not folder.exists():continue
  if not folder.is_dir():raise ValueError('Initial installation recovery directory has an unexpected type')
  for parent,dirs,names in os.walk(folder,followlinks=False):
   parent=local(parent);directories.append(parent.relative_to(base).as_posix())
   for child in dirs:local(parent/child)
   for child in names:
    path=local(parent/child)
    if not path.is_file():raise ValueError('Initial recovery contains a non-regular file')
    files[path.relative_to(base).as_posix()]=sha(path)
 return {'files':files,'directories':sorted(directories)}
def _initialize_data(base,stage):
 data=local(base/'data');data.mkdir(parents=True,exist_ok=True)
 if not (data/'managed-data.json').exists():atomic(data/'managed-data.json',{'schema_version':'archjia-managed-data/1','installation':str(base),'not_an_executable_project':True})
 if not (data/'config').exists():shutil.copytree(stage/'config',data/'config')
 for name in ('state/native','state/managed-proofs','jobs'):local(data/name).mkdir(parents=True,exist_ok=True)
 token=local(data/'state/native/bridge-token')
 if not token.exists():
  with token.open('x',encoding='ascii') as f:f.write(secrets.token_hex(32))
 if not re.fullmatch('[0-9a-fA-F]{64}',token.read_text(encoding='ascii').strip()):raise ValueError('Existing managed credential invalid; preserved')
def _native_config(base,root):
 data=base/'data';path=data/'state/native/bridge.json'
 config=read(path) if path.exists() else {'protocol':'archjia.bridge/1','endpoints':{host:{'host':'127.0.0.1','port':port} for host,port in zip(('sketchup','rhino','blender','revit'),(19877,19878,19879,19880))}}
 if config.get('protocol')!='archjia.bridge/1':raise ValueError('Existing managed protocol mismatch')
 config.update(token_file=str(data/'state/native/bridge-token'),script_roots=[str(root),str(data/'jobs'),str(data/'state/managed-proofs')]);return encoded(config)
def _activate(base,slot,previous=None):
 root=base/'versions'/slot;generation=uuid.uuid4().hex;raw=_native_config(base,root);data=base/'data';(data/'state/native/bridge.json').write_bytes(raw)
 atomic(data/'state/native/managed-gate.json',native.pending(root,generation,raw))
 active={'schema_version':'archjia-managed-active/1','slot':slot,'generation':generation,'disabled':False,'previous_slot':previous};atomic(base/'active.json',active);return active
def _launcher(base):
 # Reads only the owned pointer; the selected Python controller revalidates the
 # slot inventory and holds the installation lease for the whole child run.
 script="""param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Remaining)
$ErrorActionPreference='Stop'
$base=$PSScriptRoot
$active=Get-Content -LiteralPath (Join-Path $base 'active.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($active.disabled -or $active.slot -notmatch '^[0-9a-f]{24}$') { throw 'Managed installation is disabled or invalid' }
$slot=Join-Path (Join-Path $base 'versions') $active.slot
& (Join-Path $slot 'runtime/python/python.exe') -B (Join-Path $slot 'scripts/managed_install.py') run --installation $base -- @Remaining
exit $LASTEXITCODE
"""
 members={'Launch ArchJIA.ps1':script.encode('utf-8'),'Launch ArchJIA.cmd':b'@echo off\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Launch ArchJIA.ps1" %*\r\nexit /b %ERRORLEVEL%\r\n'}
 record=read(base/'managed.json');previous=record.get('controller_files',{})
 for name,raw in members.items():
  target=local(base/name)
  if target.exists() and (name not in previous or sha(target)!=previous[name]):raise ValueError('Managed launcher changed outside its ownership record; preserve it')
 for name,raw in members.items():(base/name).write_bytes(raw)
 record['controller_files']={name:native.sha(raw) for name,raw in members.items()};atomic(base/'managed.json',record)
def _apply(plan_path,expected_sha256,confirmed=False,health_checker=health):
 if confirmed is not True:raise ValueError('Explicit reviewed managed installation intent required')
 path=local(Path(plan_path).absolute());review=read(path)
 if sha(path)!=expected_sha256 or review.get('schema_version')!='archjia-managed-plan/1':raise ValueError('Reviewed managed plan changed')
 package=local(review['package']);base=local(review['installation'])
 if base==Path(base.anchor) or base.is_relative_to(ROOT/'state'):raise ValueError('Select an independent exact managed installation directory')
 if sha(package)!=review['package_sha256']:raise ValueError('Package changed after review')
 with lease(base):
  if not (base/'managed.json').is_file():
   marker=base/'bootstrap.json'
   if marker.exists():
    _bootstrap_state(base)
    if sha(marker)!=review.get('bootstrap_sha256'):raise ValueError('Initial installation changed since review')
   else:
    if review.get('bootstrap_sha256') is not None or any(p.name!='operation.lock' for p in base.iterdir()):raise ValueError('Managed destination changed since its empty-root plan')
    atomic(marker,{'schema_version':'archjia-managed-bootstrap/1','installation':str(base),'initial_plan':review['id'],'scope':'Known pre-activation staging/journals only. No automatic removal or data recovery.','recovery_inventory':{'files':{},'directories':[]}})
  previous=read(base/'active.json') if (base/'active.json').exists() else None
  if previous!=review['previous_active']:raise ValueError('Active installation changed; review a new plan')
  receipt=base/'transactions'/review['id']/'receipt.json';local(receipt)
  if receipt.exists():raise ValueError('Managed plan was already submitted; inspect its receipt')
  receipt.parent.mkdir(parents=True);result={'schema_version':'archjia-managed-transaction/1','ok':False,'state':'staging','root':str(base),'previous_active':previous,'host_documents_changed':False};atomic(receipt,result)
  staging=local(base/'staging'/review['id']);distribution.extract_verified(package,staging)
  manifest=staging/'package-manifest.json';value=read(manifest)
  if value.get('flavor','full') not in ('core','full') or value.get('managed_contract')!='archjia-managed-runtime/1':raise ValueError('Release is not an explicitly supported managed core/full package')
  hook=staging/'core/native.py'
  if not (staging/'core/managed_runtime.py').is_file() or b'managed_runtime.guard(' not in hook.read_bytes():raise ValueError('Candidate is missing its managed native write guard')
  from release_contract import verify_artifact
  verify_artifact(staging)
  if (base/'data').is_dir():
   import owned_components
   owned_components.require_code_archive_compatibility(base/'data',staging,managed=True)
  manifest_sha256=sha(manifest)
  before_health=health_checker(staging);result['candidate_health']=before_health;slot=manifest_sha256[:24];target=local(base/'versions'/slot)
  if target.exists():raise ValueError('This immutable slot already exists; use explicit rollback rather than replay')
  _initialize_data(base,staging);native_path=base/'data/state/native/bridge.json';before_config=native_path.read_bytes() if native_path.exists() else None
  if before_config is not None:(receipt.parent/'native-config.before.json').write_bytes(before_config)
  record=read(base/'managed.json') if (base/'managed.json').exists() else {'schema_version':native.SCHEMA,'root':str(base),'slots':{}}
  # Only the clean extracted config template is removed; it has no user data.
  config_files=list((staging/'config').rglob('*'))
  for item in reversed(config_files):
   local(item)
   if item.is_file():item.unlink()
   elif item.is_dir():item.rmdir()
  (staging/'config').rmdir();target.parent.mkdir(parents=True,exist_ok=True)
  result['promotion']=_promote_staging(staging,target,manifest_sha256);atomic(receipt,result)
  for name,destination in (('config',base/'data/config'),('jobs',base/'data/jobs'),('state/native',base/'data/state/native')):link(target/name,destination)
  atomic(target/'managed-slot.json',{'schema_version':'archjia-managed-slot/1','installation':str(base),'slot':slot,'manifest_sha256':sha(target/'package-manifest.json')})
  record['slots'][slot]={'version':value['version'],'manifest_sha256':sha(target/'package-manifest.json'),'flavor':value.get('flavor','full')};atomic(base/'managed.json',record)
  if previous is None:atomic(base/'active.json',{'schema_version':'archjia-managed-active/1','slot':None,'generation':uuid.uuid4().hex,'disabled':True})
  _launcher(base);result.update(slot=slot,state='activating');atomic(receipt,result)
  try:
   active=_activate(base,slot,previous.get('slot') if previous else None);result['active']=active;atomic(receipt,result)
   verify_slot(base,slot);result['activated_health']=health_checker(target)
   result.update(ok=True,state='active',native_modeling_ready=False,requires_native_runtime_proof=True);atomic(receipt,result)
  except Exception as error:
   result.update(state='recovering',error=str(error));atomic(receipt,result)
   try:
    if before_config is not None:native_path.write_bytes(before_config)
    if previous and previous.get('slot'):
     restored=dict(previous,generation=uuid.uuid4().hex);atomic(base/'data/state/native/managed-gate.json',native.pending(base/'versions'/restored['slot'],restored['generation'],native_path.read_bytes()));atomic(base/'active.json',restored);health_checker(base/'versions'/restored['slot'])
    else:atomic(base/'active.json',{'schema_version':'archjia-managed-active/1','slot':None,'generation':uuid.uuid4().hex,'disabled':True})
    result.update(state='rolled_back_after_failure',old_code_and_runtime_restored=True,native_modeling_ready=False)
   except Exception as recovery:
    result.update(state='recovery_required',recovery_error=str(recovery));atomic(base/'active.json',{'schema_version':'archjia-managed-active/1','slot':None,'generation':uuid.uuid4().hex,'disabled':True})
   atomic(receipt,result);raise
  return {'ok':True,'receipt_path':str(receipt),'receipt_sha256':sha(receipt),'installation':str(base),'slot':slot,'version':value['version'],'native_modeling_ready':False,'ai_client_loaded_verified':False}

def apply(plan_path,expected_sha256,confirmed=False,health_checker=health):
 try:return _apply(plan_path,expected_sha256,confirmed,health_checker)
 except Exception as error:
  # A pre-activation import/parse failure also gets a durable outcome, without
  # trusting an unvalidated caller path to overwrite another file.
  try:
   path=local(Path(plan_path).absolute());review=read(path)
   if confirmed is True and sha(path)==expected_sha256 and review.get('schema_version')=='archjia-managed-plan/1' and re.fullmatch('[0-9a-f]{32}',review.get('id','')):
    base=local(review['installation']);receipt=local(base/'transactions'/review['id']/'receipt.json')
    if receipt.is_file():
     value=read(receipt)
     if value.get('schema_version')=='archjia-managed-transaction/1' and value.get('root')==str(base) and value.get('state') not in ('rolled_back_after_failure','recovery_required','failed_before_activation'):
      value.update(state='failed_before_activation',error=str(error),automatic_replay=False);atomic(receipt,value)
      if value.get('previous_active') is None and not (base/'managed.json').exists():
       marker=local(base/'bootstrap.json');ownership=read(marker)
       if ownership.get('schema_version')=='archjia-managed-bootstrap/1' and ownership.get('installation')==str(base):
        ownership['recovery_inventory']=_bootstrap_inventory(base);atomic(marker,ownership)
  except Exception:pass
  raise
def rollback(base,confirmed=False,health_checker=health):
 if confirmed is not True:raise ValueError('Explicit managed rollback intent required')
 base,record=installation(base)
 active=read(base/'active.json');previous=active.get('previous_slot')
 if not previous or previous==active['slot']:raise ValueError('No distinct previous managed slot')
 return activate(base,previous,True,health_checker,active)

def activate(base,slot,confirmed=False,health_checker=health,expected_active=None):
 if confirmed is not True:raise ValueError('Explicit existing-slot activation intent required')
 base,record=installation(base)
 if slot not in record['slots']:raise ValueError('Select a registered slot')
 with lease(base):
  active=read(base/'active.json')
  if expected_active is not None and expected_active!=active:raise ValueError('Managed pointer changed since rollback selection')
  verify_slot(base,slot)
  import owned_components
  owned_components.require_code_archive_compatibility(base/'data',base/'versions'/slot,managed=True)
  health_checker(base/'versions'/slot)
  current_raw=(base/'data/state/native/bridge.json').read_bytes();old=copy.deepcopy(active)
  path=base/'transactions'/uuid.uuid4().hex/'activation.json';result={'ok':False,'state':'activating','target':slot,'previous':old,'host_documents_changed':False};atomic(path,result)
  try:
   restored=_activate(base,slot,active.get('slot'));result['active']=restored;atomic(path,result);health_result=health_checker(base/'versions'/slot)
   result.update(ok=True,state='active',health=health_result,stable_data_preserved=True,native_modeling_ready=False,owned_host_entries_automatically_restored=False,requires_redeploy_or_runtime_proof=True);atomic(path,result)
  except Exception as error:
   (base/'data/state/native/bridge.json').write_bytes(current_raw);old['generation']=uuid.uuid4().hex
   if old.get('slot'):atomic(base/'data/state/native/managed-gate.json',native.pending(base/'versions'/old['slot'],old['generation'],current_raw))
   atomic(base/'active.json',old);result.update(state='rolled_back_after_failure',error=str(error),old_code_and_runtime_restored=True,native_modeling_ready=False);atomic(path,result);raise
  return {'ok':True,'receipt_path':str(path),'slot':slot,'native_modeling_ready':False,'requires_native_runtime_proof':True}
def run(base,arguments):
 base,record=installation(base)
 with lease(base):
  active=read(base/'active.json')
  if active.get('disabled') or not active.get('slot'):raise ValueError('Managed installation is disabled')
  root=base/'versions'/active['slot'];verify_slot(base,active['slot'])
  arguments=list(arguments);arguments=arguments[1:] if arguments[:1]==['--'] else arguments
  if not arguments:arguments=['--serve']
  return subprocess.call([str(root/'runtime/python/python.exe'),'-B',str(root/'scripts/archjia.py'),*arguments],cwd=str(root),env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONIOENCODING':'utf-8','ARCHJIA_TOOL_PROFILE':'discovery'})

@contextlib.contextmanager
def component_context(root):
 """Only this locked controller maps public component calls to stable data."""
 import owned_components
 with native.deployment_context(root) as info:
  originals={name:getattr(owned_components,name) for name in ('capture','record_after','restore','plan_restore','status','snapshot_references','restore_all_baselines','plan_all_baselines')}
  def wrap(function):
   def operation(candidate,*args,**kwargs):
    native.require_deployment_context(root)
    target=info['data'] if Path(candidate).resolve()==Path(root).resolve() else candidate
    return function(target,*args,**kwargs)
   return operation
  for name,function in originals.items():setattr(owned_components,name,wrap(function))
  try:yield info
  finally:
   for name,function in originals.items():setattr(owned_components,name,function)

def deploy(base,hosts,dry_run=True,enable_blender=False):
 base,record=installation(base)
 from scripts import connect_hosts,install_bridge
 original=install_bridge.ROOT
 with lease(base):
  active=read(base/'active.json')
  if active.get('disabled') or not active.get('slot'):raise ValueError('Select an active managed slot')
  root=base/'versions'/active['slot'];verify_slot(base,active['slot'])
  try:
   with component_context(root) as info:
    result=connect_hosts.deploy(hosts,root,dry_run=dry_run,enable_blender=enable_blender,confirmed=not dry_run)
    if not dry_run:
     # External loaders are explicit operations, independent of activation.
     record=read(base/'managed.json');record['slots'][active['slot']]['owned_components_registered']=True;atomic(base/'managed.json',record)
    result.update(component_ledger_root=str(info['data']),native_modeling_ready=False,requires_native_runtime_proof=True)
    return result
  finally:install_bridge.ROOT=original

def deactivate(base,confirmed=False,restore_components=True):
 if confirmed is not True:raise ValueError('Explicit managed deactivation intent required')
 base,record=installation(base)
 with lease(base):
  active=read(base/'active.json');root=base/'versions'/active['slot'] if active.get('slot') else None
  registration_preview(base)
  if restore_components:
   import owned_components
   owned_components.plan_all_baselines(base/'data')
  path=base/'transactions'/uuid.uuid4().hex/'deactivate.json';result={'ok':False,'state':'disabling','stable_data_preserved':True,'running_hosts_stopped':False,'running_listener_credentials_revoked':False};atomic(path,result)
  # Disable before touching host files: a partial restore never leaves writes ready.
  disabled=dict(active,disabled=True,generation=uuid.uuid4().hex);atomic(base/'active.json',disabled)
  result['active']=disabled;atomic(path,result)
  try:
   if restore_components:
    import owned_components
    result['owned_components']=owned_components.restore_all_baselines(base/'data',True)
   result['registrations']=restore_registrations(base)
   result.update(ok=True,state='disabled');atomic(path,result)
  except Exception as error:
   result.update(state='incomplete_requires_review',error=str(error));atomic(path,result);raise
  result['receipt_path']=str(path)
  return result

def registration_preview(base):
 """Simulate reverse registration history before changing any external file."""
 base,record=installation(base);folder=local(base/'registrations');plans=[];simulated={}
 records=[]
 if folder.exists():
  for path in folder.glob('*/receipt.json'):
   value=read(local(path))
   if value.get('schema_version')!='archjia-managed-registration/1' or value.get('installation')!=str(base):raise ValueError('Registration ownership record invalid')
   if value.get('state')=='restored':continue
   if value.get('state')!='applied':raise ValueError('Registration transaction requires review before deactivation')
   records.append((value.get('created_ns',0),path,value))
 for _,receipt,value in sorted(records,reverse=True):
  project=local(value['project']);allowed={str(project/name) for name in ('.mcp.json','.codex/config.toml','ArchJIA-托管入口.txt')}
  for row in value['files']:
   path=local(row['path'])
   if str(path) not in allowed:raise ValueError('Registration record leaves its fixed project configuration paths')
   observed=simulated.get(str(path),sha(path) if path.is_file() else None)
   if observed!=row['after_sha256']:raise ValueError('Registered project file changed; preserve it and review before removing the controller')
   wanted=row['before_sha256'];backup=local(receipt.parent/row['backup']) if wanted is not None else None
   if backup is not None and (backup.parent!=receipt.parent or sha(backup)!=wanted):raise ValueError('Registration backup changed')
   plans.append({'path':str(path),'expected_sha256':observed,'before_sha256':wanted,'backup':str(backup) if backup else None,'receipt':str(receipt)})
   simulated[str(path)]=wanted
 return {'ok':True,'files':plans,'whole_group_atomic':False,'global_trust_changed':False}

def restore_registrations(base):
 plan=registration_preview(base);completed=[];receipts=set()
 for row in plan['files']:
  path=local(row['path'])
  if (sha(path) if path.is_file() else None)!=row['expected_sha256']:raise ValueError('Registration changed during restoration')
  if row['backup']:
   raw=local(row['backup']).read_bytes();tmp=path.with_name('.'+path.name+'-'+uuid.uuid4().hex+'.tmp');tmp.write_bytes(raw);os.replace(tmp,path)
  else:path.unlink()
  completed.append(row['path']);receipts.add(row['receipt'])
 for name in receipts:
  path=local(name);value=read(path);value['state']='restored';atomic(path,value)
 return {'ok':True,'restored_files':completed,'whole_group_atomic':False,'global_trust_changed':False}

def _register(base,project=None,user_artifact=None,confirmed=False):
 if confirmed is not True:raise ValueError('Explicit project registration or user artifact intent required')
 if (project is None)==(user_artifact is None):raise ValueError('Select exactly one project directory or user configuration artifact')
 base,record=installation(base)
 shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
 entry={'command':str(shell),'args':['-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(base/'Launch ArchJIA.ps1'),'--serve']}
 if user_artifact is not None:
  target=local(user_artifact)
  if target.exists():raise ValueError('User registration artifact must be NEW')
  target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(encoded({'mcpServers':{'archjia-managed':entry},'scope':'Configuration artifact only; import through your AI client. Global trust and user configuration were not changed.'}))
  return {'ok':True,'artifact':str(target),'user_configuration_applied':False,'ai_client_loaded_verified':False,'global_trust_changed':False}
 project=local(project)
 if project.is_relative_to(base/'versions'):raise ValueError('Register a stable design directory, not an immutable version slot')
 if not project.is_dir():raise ValueError('Select an existing independent project directory')
 path=local(project/'.mcp.json');original_mcp=path.read_bytes() if path.exists() else None;value=json.loads(original_mcp.decode('utf-8-sig')) if original_mcp is not None else {};servers=value.setdefault('mcpServers',{})
 if not isinstance(servers,dict) or 'archjia-managed' in servers and servers['archjia-managed']!=entry:raise ValueError('Existing managed MCP entry differs; preserve and review')
 import setup as project_setup,tomllib
 toml_path=local(project/'.codex/config.toml');original_toml=toml_path.read_bytes() if toml_path.exists() else None;toml=original_toml.decode('utf-8-sig') if original_toml is not None else '';parsed=tomllib.loads(toml);owned=parsed.get('mcp_servers',{}).get('archjia-managed')
 desired={**entry,'cwd':str(base),'startup_timeout_sec':300,'enabled':True}
 if owned is not None and owned!=desired:raise ValueError('Existing Codex managed entry differs; preserve and review')
 if owned is None:toml=project_setup.append_toml_table(toml,'mcp_servers.archjia-managed',''.join(k+' = '+json.dumps(v)+'\n' for k,v in desired.items()))
 tomllib.loads(toml)
 if path.exists():
  backup=base/'registration-backups'/uuid.uuid4().hex;backup.mkdir(parents=True);(backup/'mcp.json.before').write_bytes(path.read_bytes())
 instructions=project/'ArchJIA-托管入口.txt'
 servers['archjia-managed']=entry
 changes={path:encoded(value),toml_path:toml.encode('utf-8')}
 if not instructions.exists():changes[instructions]=('ArchJIA托管入口：先读取 '+str(base/'active.json')+'，再读取所选 versions/SLOT/skills/archjia/SKILL.md。调用已登记的archjia-managed MCP。配置完成不等于客户端已加载或宿主文档可建模。\n').encode('utf-8')
 folder=local(base/'registrations'/uuid.uuid4().hex);folder.mkdir(parents=True)
 receipt={'schema_version':'archjia-managed-registration/1','installation':str(base),'project':str(project),'created_ns':time.time_ns(),'state':'preparing','files':[]}
 original_files={path:original_mcp,toml_path:original_toml}
 if instructions in changes:original_files[instructions]=None
 for index,(target,raw) in enumerate(changes.items()):
  before=original_files[target];backup='before-'+str(index)+'.bin'
  if (target.read_bytes() if target.exists() else None)!=before:raise ValueError('Project configuration changed during registration review; no overwrite')
  if before is not None:(folder/backup).write_bytes(before)
  receipt['files'].append({'path':str(target),'before_sha256':native.sha(before) if before is not None else None,'backup':backup if before is not None else None,'after_sha256':native.sha(raw)})
 atomic(folder/'receipt.json',receipt)
 try:
  for target,raw in changes.items():
   if (target.read_bytes() if target.exists() else None)!=original_files[target]:raise ValueError('Project configuration changed before registration write; preserve it')
   target.parent.mkdir(parents=True,exist_ok=True);tmp=local(target.with_name('.'+target.name+'-'+uuid.uuid4().hex+'.tmp'));tmp.write_bytes(raw);os.replace(tmp,target)
  receipt['state']='applied';atomic(folder/'receipt.json',receipt)
 except Exception as error:
  receipt.update(state='incomplete_requires_review',error=str(error));atomic(folder/'receipt.json',receipt);raise
 return {'ok':True,'project':str(project),'mcp':str(path),'global_trust_changed':False,'ai_client_loaded_verified':False,'native_modeling_ready':False}

def register(base,project=None,user_artifact=None,confirmed=False):
 if confirmed is not True:raise ValueError('Explicit project registration or user artifact intent required')
 base,record=installation(base)
 with lease(base):
  active=read(base/'active.json')
  if active.get('disabled') or not active.get('slot'):raise ValueError('Select an active managed slot before registration')
  verify_slot(base,active['slot'])
  return _register(base,project,user_artifact,True)
def main():
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
 plan_parser=sub.add_parser('plan');plan_parser.add_argument('--package',type=Path,required=True);plan_parser.add_argument('--installation',type=Path,default=default_root())
 action=sub.add_parser('apply');action.add_argument('--plan',type=Path,required=True);action.add_argument('--sha256',required=True);action.add_argument('--confirmed',action='store_true')
 for name in ('status','rollback','activate','verify-native','run','deploy','deactivate','register'):
  a=sub.add_parser(name);a.add_argument('--installation',type=Path,default=default_root())
  if name in ('rollback','activate','verify-native','deploy','deactivate','register'):a.add_argument('--confirmed',action='store_true')
  if name=='verify-native':a.add_argument('--host',choices=native.HOSTS,required=True)
  if name=='run':a.add_argument('arguments',nargs=argparse.REMAINDER)
  if name=='deploy':a.add_argument('--hosts',nargs='+',choices=native.HOSTS,required=True);a.add_argument('--enable-blender',action='store_true')
  if name=='register':a.add_argument('--project',type=Path);a.add_argument('--user-artifact',type=Path)
  if name=='activate':a.add_argument('--slot',required=True)
 a=p.parse_args()
 if a.action=='plan':return plan(a.package,a.installation)
 if a.action=='apply':return apply(a.plan,a.sha256,a.confirmed)
 if a.action=='rollback':return rollback(a.installation,a.confirmed)
 if a.action=='activate':return activate(a.installation,a.slot,a.confirmed)
 if a.action=='run':return run(a.installation,a.arguments)
 if a.action=='deploy':return deploy(a.installation,a.hosts,not a.confirmed,a.enable_blender)
 if a.action=='deactivate':return deactivate(a.installation,a.confirmed)
 if a.action=='register':return register(a.installation,a.project,a.user_artifact,a.confirmed)
 base,record=installation(a.installation);active=read(base/'active.json')
 if a.action=='verify-native':return native.verify(base/'versions'/active['slot'],a.host,a.confirmed)
 return {'ok':True,'installation':str(base),'active':active,'slots':record['slots'],'native_states':{host:native.status(base/'versions'/active['slot'],host) for host in native.HOSTS} if active.get('slot') else {},'immutable_by_hash_not_acl':True,'host_memory_or_model_rollback':False}
if __name__=='__main__':
 for stream in (sys.stdout,sys.stderr):
  if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8')
 try:
  value=main()
  if isinstance(value,int):raise SystemExit(value)
  print(json.dumps(value,ensure_ascii=False,indent=2));raise SystemExit(0 if value.get('ok') else 2)
 except Exception as error:print(json.dumps({'ok':False,'error':str(error),'automatic_replay':False},ensure_ascii=False));raise SystemExit(1)
