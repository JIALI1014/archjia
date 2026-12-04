"""Managed-slot identity and fixed read-only native attestation.

This is local deployment integrity, not an operating-system sandbox. Portable
projects have no managed marker. Data redirects are checked here only; the
portable relocation validator deliberately keeps refusing junctions.
"""
from __future__ import annotations
import contextlib,contextvars,hashlib,json,os,re,uuid
from pathlib import Path

SCHEMA='archjia-managed-installation/1'
HOSTS=('sketchup','rhino','blender','cad','revit')
_DEPLOYMENT=contextvars.ContextVar('archjia_managed_deployment',default=None)
def encoded(value):return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode('utf-8')
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def sha(raw):return hashlib.sha256(raw).hexdigest()
def linked(path):return path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction())
def local(path):
 path=Path(path).absolute()
 for item in (*reversed(path.parents),path):
  if linked(item):raise ValueError('Unexpected managed redirect: '+str(item))
 return path
def location(root):
 root=Path(root).absolute()
 if (root/'managed-data.json').exists():raise ValueError('Stable managed data is not an executable project; use the active slot controller')
 if root.parent.name=='versions' and (re.fullmatch('[0-9a-f]{24}',root.name) or (root.parent.parent/'managed.json').exists() or (root/'managed-slot.json').exists()):return root.parent.parent
 if (root/'managed-slot.json').exists():raise ValueError('Managed slot was moved outside its installation')
 return None
def identity(root):
 root=Path(root).absolute();base=location(root)
 if base is None:return None
 local(base);local(root);record=read(base/'managed.json');marker=read(local(root/'managed-slot.json'));active=read(local(base/'active.json'))
 if record.get('schema_version')!=SCHEMA or record.get('root')!=str(base) or marker.get('schema_version')!='archjia-managed-slot/1' or marker.get('installation')!=str(base):raise ValueError('Managed installation identity invalid')
 slot=root.name
 if not re.fullmatch('[0-9a-f]{24}',slot) or slot not in record['slots'] or marker.get('slot')!=slot or marker.get('manifest_sha256')!=record['slots'][slot]['manifest_sha256']:raise ValueError('Unknown managed slot')
 if sha(local(root/'package-manifest.json').read_bytes())!=marker['manifest_sha256']:raise ValueError('Managed manifest changed')
 data=local(base/'data')
 for name,target in (('config',data/'config'),('jobs',data/'jobs'),('state/native',data/'state/native')):
  path=root/name
  if not linked(path) or path.resolve()!=target:raise ValueError('Managed data redirect changed: '+name)
 if active.get('schema_version')!='archjia-managed-active/1' or not re.fullmatch('[0-9a-f]{32}',active.get('generation','')):raise ValueError('Invalid active generation')
 return {'base':base,'root':root,'data':data,'slot':slot,'active':active,'is_active':active.get('slot')==slot and active.get('disabled') is False}

@contextlib.contextmanager
def deployment_context(root):
 info=identity(root)
 if info is None or not info['is_active']:raise ValueError('Select the active managed slot for deployment')
 token=_DEPLOYMENT.set((str(info['base']),info['slot'],info['active']['generation']))
 try:yield info
 finally:_DEPLOYMENT.reset(token)

def require_deployment_context(root):
 info=identity(root)
 if info is None:return None
 if not info['is_active'] or _DEPLOYMENT.get()!=(str(info['base']),info['slot'],info['active']['generation']):raise ValueError('MANAGED_CONTROLLER_REQUIRED: use managed_install.py deploy so the stable component ledger is preserved')
 return info

def deployment_store(root,relative):
 info=require_deployment_context(root)
 from scripts import lifecycle
 if info is None:return lifecycle._safe_path(root,relative)
 if not relative.startswith('state/native/'):raise ValueError('Only managed native deployment data can be redirected')
 return lifecycle._safe_path(info['data'],relative)
def gate_path(info):return info['data']/'state/native/managed-gate.json'
def status(root,host,expected=None):
 try:
  info=identity(root)
  if info is None:return {'required':False,'state':'not_managed'}
  if not info['is_active']:return {'required':True,'state':'inactive_managed_slot'}
  gate=read(local(gate_path(info)));generation=info['active']['generation']
  if gate.get('schema_version')!='archjia-managed-native-gate/1' or gate.get('generation')!=generation or gate.get('slot')!=info['slot'] or gate.get('config_sha256')!=sha((info['data']/'state/native/bridge.json').read_bytes()):raise ValueError('Managed native gate changed')
  row=gate['hosts'][host]
  if row.get('state')=='verified':
   path=local(row['proof_path']);folder=info['data']/'state/managed-proofs'/generation
   if not path.is_relative_to(folder) or sha(path.read_bytes())!=row['proof_sha256']:raise ValueError('Managed proof changed')
   proof=read(path);attempt=read(local(path.parent/'attempt.json'));raw=source(attempt).encode('utf-8')
   if proof.get('ok') is not True or proof.get('host')!=host or proof.get('generation')!=generation or proof.get('process_id')!=row['process_id'] or proof.get('config_sha256')!=gate['config_sha256'] or proof.get('attempt_sha256')!=sha((path.parent/'attempt.json').read_bytes()) or attempt.get('phase')!='submitted' or attempt.get('generation')!=generation or attempt.get('host')!=host or (path.parent/('read-only-proof.rb' if host=='sketchup' else 'read-only-proof.py')).read_bytes()!=raw or proof.get('script_sha256')!=sha(raw):raise ValueError('Managed proof receipt invalid')
   body=proof['proof']
   if body.get('nonce')!=attempt['nonce'] or body.get('host')!=host or body.get('process_id')!=row['process_id'] or body.get('document_key')!=attempt['expected']['document_key'] or body.get('runtime_root_verified') is not True or body.get('credential_matches') is not True:raise ValueError('Managed runtime proof invalid')
   if expected is not None and expected.get('process_id')!=row['process_id']:return {'required':True,'state':'new_process_requires_proof'}
   return {'required':False,'state':'verified','generation':generation,'process_id':row['process_id']}
  if row!={'state':'pending'}:raise ValueError('Unknown managed host state')
  return {'required':True,'state':'pending','generation':generation}
 except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:return {'required':True,'state':'invalid_managed_state','error':str(error)}
def source(attempt):
 from core.relocation import proof_source
 return proof_source(attempt)
def allowed_proof(root,host,method,params,expected):
 if method!='run_script' or host not in ('sketchup','rhino','blender'):return False
 try:
  info=identity(root)
  if info is None or not info['is_active']:return False
  script=local(params['script_path']);folder=info['data']/'state/managed-proofs'/info['active']['generation']
  if not script.is_relative_to(folder) or script.name!=('read-only-proof.rb' if host=='sketchup' else 'read-only-proof.py') or (script.parent/'proof.json').exists():return False
  attempt=read(local(script.parent/'attempt.json'));raw=source(attempt).encode('utf-8');gate=read(local(gate_path(info)))
  return (attempt.get('schema_version')=='archjia-managed-proof-attempt/1' and attempt.get('generation')==info['active']['generation']==gate['generation'] and attempt.get('root')==str(info['root']) and attempt.get('host')==host and attempt.get('phase')=='submitted' and attempt.get('config_sha256')==gate['config_sha256']==sha((info['data']/'state/native/bridge.json').read_bytes()) and attempt.get('credential_sha256')==sha((info['data']/'state/native/bridge-token').read_bytes().strip()) and params.get('confirmed') is True and params.get('task_id')==attempt['task_id'] and expected=={k:attempt['expected'][k] for k in ('process_id','document_key')} and params.get('expected_process_id')==expected['process_id'] and params.get('expected_document_key')==expected['document_key'] and script.read_bytes()==raw and params.get('sha256')==sha(raw)==attempt.get('script_sha256'))
 except (OSError,ValueError,KeyError,TypeError,AttributeError):return False
def guard(root,host,method,params,expected,read_methods):
 if method in read_methods:return
 state=status(root,host,expected)
 if state['required'] and not allowed_proof(root,host,method,params,expected):
  from core.native import NativeError
  raise NativeError('MANAGED_RUNTIME_VERIFICATION_REQUIRED','Managed native writes are pending: '+state['state'])
def mask(root,host,reply):
 if not isinstance(reply,dict) or not isinstance(reply.get('result'),dict):return reply
 result=reply['result'];identity_value=result if 'process_id' in result else result.get('document')
 state=status(root,host,identity_value)
 if state.get('state')=='not_managed':return reply
 result=dict(result,managed_runtime=state)
 if state['required']:
  result.update(mutation_ready=False,script_execution_ready=False,modeling_ready=False,managed_runtime_verification_required=True)
  if isinstance(result.get('document'),dict):result['document']=dict(result['document'],mutation_ready=False,script_execution_ready=False,modeling_ready=False,managed_runtime_verification_required=True)
 return dict(reply,result=result)
def pending(root,generation,config):
 return {'schema_version':'archjia-managed-native-gate/1','slot':Path(root).name,'generation':generation,'config_sha256':sha(config),'hosts':{host:{'state':'pending'} for host in HOSTS}}
def verify(root,host,confirmed=False):
 if confirmed is not True:raise ValueError('Explicit intent is required for this fixed read-only runtime proof')
 info=identity(root)
 if info is None or not info['is_active']:raise ValueError('Select the active managed slot')
 if host not in ('sketchup','rhino','blender'):raise ValueError('MANAGED_PROOF_UNSUPPORTED: CAD interactive and Revit remain pending')
 state=status(root,host)
 if state['state']=='invalid_managed_state':raise ValueError(state['error'])
 from core.native import NativeClient
 client=NativeClient(root,host);doc=client.call('get_document_info',{'timeout_seconds':15})['result']
 if type(doc.get('process_id')) is not int or doc['process_id']<=0 or not re.fullmatch('[0-9a-fA-F]{64}',str(doc.get('document_key',''))):raise ValueError('Fresh native document identity is incomplete')
 if status(root,host,doc)['state']=='verified':return {'ok':True,'already_verified':True,'host':host}
 folder=info['data']/'state/managed-proofs'/info['active']['generation']/uuid.uuid4().hex;local(folder);folder.mkdir(parents=True)
 config=(info['data']/'state/native/bridge.json').read_bytes();before_gate=gate_path(info).read_bytes()
 attempt={'schema_version':'archjia-managed-proof-attempt/1','root':str(info['root']),'generation':info['active']['generation'],'host':host,'phase':'submitted','nonce':uuid.uuid4().hex,'task_id':'managed-proof-'+uuid.uuid4().hex,'expected':doc,'credential_sha256':sha((info['data']/'state/native/bridge-token').read_bytes().strip()),'config_sha256':sha(config)}
 script=folder/('read-only-proof.rb' if host=='sketchup' else 'read-only-proof.py');raw=source(attempt).encode('utf-8');attempt['script_sha256']=sha(raw);script.write_bytes(raw);(folder/'attempt.json').write_bytes(encoded(attempt))
 params={'script_path':str(script),'sha256':sha(raw),'confirmed':True,'task_id':attempt['task_id'],'expected_process_id':doc['process_id'],'expected_document_key':doc['document_key'],'timeout_seconds':30}
 if host=='rhino':params.update(expected_document_path=doc['path'],expected_document_runtime_serial_number=doc['document_runtime_serial_number'])
 try:
  result=client.call('run_script',params)['result'];body=result.get('value') if host=='sketchup' else result.get('result')
  after=client.call('get_document_info',{'timeout_seconds':15})['result']
  if not isinstance(body,dict) or body.get('nonce')!=attempt['nonce'] or body.get('host')!=host or body.get('process_id')!=doc['process_id'] or body.get('document_key')!=doc['document_key'] or body.get('runtime_root_verified') is not True or body.get('credential_matches') is not True or after['process_id']!=doc['process_id'] or after['document_key']!=doc['document_key']:raise ValueError('Managed runtime proof did not attest the active source and document')
  proof={'ok':True,'host':host,'generation':attempt['generation'],'process_id':doc['process_id'],'config_sha256':attempt['config_sha256'],'script_sha256':sha(raw),'attempt_sha256':sha((folder/'attempt.json').read_bytes()),'proof':body,'model_modified_by_proof':False};path=folder/'proof.json';path.write_bytes(encoded(proof))
  if gate_path(info).read_bytes()!=before_gate or not identity(root)['is_active']:raise ValueError('Managed activation changed during proof; receipt retained without clearance')
  gate=read(gate_path(info));gate['hosts'][host]={'state':'verified','process_id':doc['process_id'],'proof_path':str(path),'proof_sha256':sha(path.read_bytes())}
  temporary=gate_path(info).with_suffix('.'+uuid.uuid4().hex+'.tmp');temporary.write_bytes(encoded(gate));os.replace(temporary,gate_path(info))
  return {'ok':True,'host':host,'proof_path':str(path),'model_modified_by_proof':False}
 except Exception as error:
  attempt.update(phase='failed_or_unproven',error=str(error),automatic_replay=False);(folder/'attempt.json').write_bytes(encoded(attempt));raise
