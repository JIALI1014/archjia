"""Isolated information checks and local handoff under owned project jobs."""
from __future__ import annotations
import contextlib,hashlib,io,json,os,re,subprocess,sys,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
MAX_REQUEST=1024*1024

def tools():
 path={'type':'string','minLength':1}
 def tool(name,description,properties,required=(),write=False):
  return {'name':name,'description':description,'inputSchema':{'type':'object','additionalProperties':False,'properties':properties,'required':list(required)},'annotations':{'readOnlyHint':not write,'destructiveHint':False,'openWorldHint':False}}
 return [tool('archjia_ifc_profile_preflight','Check local IFC/IDS profile dependencies without importing them in the broker or claiming a model check.',{}),
  tool('archjia_ifc_profile_check','Read an IFC and explicit project property/units JSON profile; run real IDS and unit mapping. Reports go to a NEW project job. Information checks do not certify clashes or building codes.',{'ifc_path':path,'profile_path':path},('ifc_path','profile_path')),
  tool('archjia_handoff_preflight','Check local Speckle dependencies and required cloud configuration, without network requests. Configured is not authenticated or cloud roundtrip verified.',{'server':path,'project_id':path,'model_id':path,'token_env':path}),
  tool('archjia_handoff_package','Create a new local reviewed handoff using actual Speckle serialization/readback/diff. No remote send. Payload must declare mm or m and contain no credential fields.',{'input_path':path,'confirmed':{'const':True}},('input_path','confirmed'),True)]

def input_path(value,suffix,limit):
 if not isinstance(value,str) or not value or '\x00' in value:raise ValueError('INVALID_PATH')
 path=Path(value)
 if not path.is_absolute() or path.suffix.lower()!=suffix or not path.is_file():raise ValueError('EXPECTED_EXISTING_ABSOLUTE_'+suffix[1:].upper())
 if path.stat().st_size>limit:raise ValueError('INPUT_TOO_LARGE')
 return path

def validate(name,params):
 schemas={row['name']:row['inputSchema'] for row in tools()}
 if name not in schemas:raise ValueError('UNKNOWN_TOOL')
 schema=schemas[name]
 if not isinstance(params,dict) or set(params)-set(schema['properties']) or any(k not in params for k in schema['required']):raise ValueError('INVALID_ARGUMENTS')
 for key,value in params.items():
  if key=='confirmed':
   if value is not True:raise ValueError('CONFIRMED_INTENT_REQUIRED')
  elif not isinstance(value,str) or not value or '\x00' in value:raise ValueError('INVALID_ARGUMENT_TYPE')
 return params

def job(root,kind):
 from core.task_jobs import new_job
 return new_job(root,kind)

def execute(name,params,root):
 validate(name,params)
 if name.startswith('archjia_ifc_profile_'):
  from extensions import ifc_property_profile as profile
  if name=='archjia_ifc_profile_preflight':return profile.preflight()
  source=input_path(params['ifc_path'],'.ifc',256*1024*1024);mapping=input_path(params['profile_path'],'.json',1024*1024)
  raw=mapping.read_bytes();before=hashlib.sha256(raw).hexdigest();config=json.loads(raw.decode('utf-8-sig'));profile.profile_spec(config)
  folder=job(root,'ifc-profile');snapshot=folder/'profile.json';snapshot.write_bytes(raw);result=profile.inspect(source,config,folder/'result')
  if profile.sha(mapping)!=before:raise ValueError('PROFILE_INPUT_CHANGED')
  return {k:result[k] for k in ('ok','profile_valid','overall_valid','source_sha256','source_unchanged','ids_path','ids_sha256','ids_passed','ifc_schema','geometry_clashes_checked','building_code_certification')}|{'report_path':str(folder/'result/report.json'),'entity_count':len(result['entities']),'profile_sha256':before,'profile_snapshot_path':str(snapshot)}
 from extensions import task_handoff as handoff
 if name=='archjia_handoff_preflight':return handoff.preflight(params)
 source=input_path(params['input_path'],'.json',32*1024*1024);folder=job(root,'local-handoff');result=handoff.package(source,folder/'package',True)
 return {**result,'manifest_path':str(folder/'package/handoff-manifest.json')}

def call(name,params,context):
 try:
  validate(name,params)
  from core.task_jobs import project_info
  root=project_info(context['root'])['root'];request={'name':name,'params':params,'root':str(root)};raw=json.dumps(request,allow_nan=False).encode('utf-8')
  if len(raw)>MAX_REQUEST:raise ValueError('REQUEST_TOO_LARGE')
  process=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B',str(Path(__file__).resolve()),'--worker'],input=raw,capture_output=True,timeout=180,
   env={**os.environ,'PYTHONIOENCODING':'utf-8','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1'},creationflags=0x08000000 if os.name=='nt' else 0)
  if process.returncode:return {'ok':False,'status':'INFORMATION_WORKER_FAILED','worker_stderr_not_returned':True}
  result=json.loads(process.stdout.decode('utf-8-sig'))
  if not isinstance(result,dict) or type(result.get('ok')) is not bool:raise ValueError('INVALID_WORKER_RESPONSE')
  return result
 except subprocess.TimeoutExpired:return {'ok':False,'status':'INFORMATION_TIMEOUT','remote_write_submitted':False,'automatic_retry':False}
 except Exception:return {'ok':False,'status':'INVALID_ARGUMENT_OR_WORKER_RESPONSE','remote_write_submitted':False}

if __name__=='__main__' and '--worker' in sys.argv:
 sys.dont_write_bytecode=True;sys.path[:0]=[str(Path(__file__).resolve().parent),str(ROOT),str(ROOT/'runtime/interop-site'),str(ROOT/'runtime/backends-site')]
 try:
  raw=sys.stdin.buffer.read(MAX_REQUEST+1)
  if len(raw)>MAX_REQUEST:raise ValueError('REQUEST_TOO_LARGE')
  request=json.loads(raw);capture=io.StringIO()
  with contextlib.redirect_stdout(capture):result=execute(request['name'],request['params'],request['root'])
 except Exception as error:result={'ok':False,'status':str(error) if re.fullmatch(r'[A-Z][A-Z0-9_]{3,80}',str(error)) else 'INFORMATION_CHECK_FAILED','error_type':type(error).__name__,'remote_write_submitted':False}
 sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(result,ensure_ascii=False,allow_nan=False))
