"""Actual local SDK handoff; remote configuration is separate."""
from __future__ import annotations
import argparse,hashlib,importlib,json,os,re,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit
ROOT=Path(__file__).resolve().parents[1]

def sha(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def write(path,data):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('x',encoding='utf-8') as stream:json.dump(data,stream,ensure_ascii=False,indent=2,allow_nan=False)
def credentials(value):
 if isinstance(value,dict):
  for key,child in value.items():
   normalized=re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1_\2',key);normalized=re.sub(r'([a-z0-9])([A-Z])',r'\1_\2',normalized).lower().replace('-','_')
   if normalized in ('api_key','access_token','refresh_token','id_token','token','password','speckle_token','bridge_token','private_key','private_key_pem','authorization','client_secret','secret_access_key','credentials') and child not in (None,'',False):raise ValueError('Credential-like payload field must be removed before handoff')
   credentials(child)
 elif isinstance(value,list):
  for child in value:credentials(child)
def preflight(config=None):
 config=config or {};missing=[]
 if not isinstance(config,dict):raise ValueError('Configuration must be an object')
 token_env=config.get('token_env','SPECKLE_TOKEN')
 if not isinstance(token_env,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',token_env):raise ValueError('token_env names a variable, not a token')
 for name in ('server','project_id','model_id'):
  if not isinstance(config.get(name),str) or not config[name].strip():missing.append(name)
 if 'server' not in missing:
  endpoint=urlsplit(config['server'])
  if endpoint.scheme!='https' or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment or endpoint.path not in ('','/') or any(c.isspace() for c in config['server']) or endpoint.port is not None and not 1<=endpoint.port<=65535:raise ValueError('Remote handoff requires an HTTPS origin without credentials/path/query/fragment')
 if not os.environ.get(token_env):missing.append('environment:'+token_env)
 code="import sys,json;from pathlib import Path;r=Path(sys.argv[1]);sys.path.insert(0,str(r/'runtime/backends-site'));import specklepy;print(json.dumps({'module':specklepy.__file__}))"
 process=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B','-c',code,str(ROOT)],capture_output=True,timeout=30,creationflags=0x08000000 if os.name=='nt' else 0)
 available=process.returncode==0
 return {'ok':available,'status':'DEPENDENCIES_AVAILABLE' if available else 'DEPENDENCY_MISSING','missing_capability':None if available else 'Local SDK handoff needs the matching engineering optional pack (Speckle SDK).','local_sdk_available':available,'local_sdk_probe':json.loads(process.stdout.decode('utf-8-sig')) if available else None,
  'remote_status':'MISSING_CONFIG' if missing else 'CONFIGURED_NOT_PROBED','missing_config':missing,'remote_connected':False,'remote_roundtrip_status':'NOT_EXECUTED','network_requests':0,'credentials_printed':False,'next_action':'Use explicit archjia_speckle_connect, send and receive against an authorized test project only after server/token/project/model are configured.'}
def worker(name,params,root):
 request={'name':name,'params':params,'root':str(root)}
 result=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B',str(ROOT/'extensions/backends.py'),'--worker'],input=json.dumps(request).encode('utf-8'),capture_output=True,timeout=60,env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'},creationflags=0x08000000 if os.name=='nt' else 0)
 if result.returncode:raise ValueError('Local SDK worker failed; inspect separately without remote replay')
 value=json.loads(result.stdout.decode('utf-8-sig'))
 if not value.get('ok'):raise ValueError('Local SDK operation failed: '+str(value.get('status')))
 return value
def package(input_path,output,confirmed=False):
 if confirmed is not True:raise ValueError('Explicit local handoff intent required')
 source=Path(input_path);output=Path(output)
 if not source.is_absolute() or not source.is_file() or source.suffix.lower()!='.json' or source.stat().st_size>32*1024*1024:raise ValueError('Expected absolute model JSON <=32MiB')
 if not output.is_absolute() or output.exists():raise ValueError('Use a NEW absolute output directory')
 raw=source.read_bytes();before=hashlib.sha256(raw).hexdigest();data=json.loads(raw.decode('utf-8-sig'));credentials(data)
 if not isinstance(data,dict) or data.get('units') not in ('mm','m'):raise ValueError('Model payload needs explicit mm or m units')
 # A numeric normalization claim is never inferred from the units label.
 output.mkdir(parents=True);payload=output/'payload.json';payload.write_bytes(raw)
 serialized=worker('archjia_speckle_serialize',{'input_path':str(payload),'confirmed':True},output)
 object_path=output/'object.speckle.json';object_path.write_bytes(Path(serialized['output_path']).read_bytes())
 compared=worker('archjia_speckle_diff',{'left_path':str(payload),'right_path':str(object_path)},output)
 if compared['change_count']!=0:raise ValueError('Serialized SDK payload disagrees with local input')
 if sha(source)!=before:raise ValueError('Source changed during local handoff; preserve the incomplete job for review')
 manifest={'schema_version':'archjia-local-handoff/1','ok':True,'units':data['units'],'unit_conversion_performed':False,'sdk_object_id':serialized['object_id'],'payload_sha256':sha(payload),'sdk_object_sha256':sha(object_path),'local_sdk_roundtrip':True,'local_diff_count':compared['change_count'],'source_unchanged':True,'source_sha256':before,'remote_connected':False,'remote_roundtrip_status':'NOT_EXECUTED','network_requests':0,'payload_path':'payload.json','sdk_object_path':'object.speckle.json','scope':'Local content-addressed JSON transport. No BIM topology merge, cloud delivery, remote version or server compatibility is certified.'}
 write(output/'handoff-manifest.json',manifest)
 return {**manifest,'manifest_path':str(output/'handoff-manifest.json'),'payload_path':str(payload),'sdk_object_path':str(object_path)}
def standard_case(output):
 output=Path(output);output.mkdir(parents=True,exist_ok=False);source=output/'model.json';data={'units':'mm','elements':[{'source_id':'room-1','width':3200,'height':2700,'properties':{'room':'Room A'}}]};write(source,data)
 a=package(source,output/'handoff',True);data['elements'][0]['width']=3400;changed=output/'changed.json';write(changed,data)
 b=package(changed,output/'handoff-changed',True);diff=worker('archjia_speckle_diff',{'left_path':a['sdk_object_path'],'right_path':b['sdk_object_path']},output)
 env_name='ARCHJIA_C21_ACCEPTANCE_UNCONFIGURED';old=os.environ.pop(env_name,None)
 try:status=preflight({'token_env':env_name})
 finally:
  if old is not None:os.environ[env_name]=old
 report={'ok':a['ok'] and b['ok'] and a['sdk_object_id']!=b['sdk_object_id'] and diff['change_count']==1 and status['remote_status']=='MISSING_CONFIG' and status['remote_roundtrip_status']=='NOT_EXECUTED','local_handoff':a,'changed_handoff':b,'actual_sdk_diff':diff,'preflight':status,'backend_source_sha256':sha(ROOT/'extensions/backends.py'),'backend_lock_sha256':sha(ROOT/'runtime/backends-lock.json'),'remote_case_not_executed_reason':'No user server/test project/model/token supplied; no synthetic remote success or network request.'}
 write(output/'acceptance.json',report);return report
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8');p=argparse.ArgumentParser();p.add_argument('--standard-case',type=Path,required=True);a=p.parse_args();result=standard_case(a.standard_case.absolute());print(json.dumps({'ok':result['ok'],'report':str(a.standard_case/'acceptance.json')}));raise SystemExit(0 if result['ok'] else 1)
