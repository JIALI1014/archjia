"""Targeted readiness and reproducible local architecture standard cases.

Standard cases create new jobs only. No cloud/API requests or user-host edits.
"""
import argparse,hashlib,json,sys,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'mcp'),str(ROOT/'runtime/interop-site'),str(ROOT/'runtime/backends-site')]
def save(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def standard(backend,confirmed=False,blender=None):
 if not confirmed:raise ValueError('Standard cases create private local jobs; use --confirmed')
 import archjia_server as broker
 from extensions import task_preflight
 from core.task_jobs import new_job
 folder=new_job(ROOT,'task-acceptance')
 before={str(p):sha(p) for p in (ROOT/'config/archjia.json',ROOT/'state/native/bridge-token') if p.is_file()}
 result={'ok':False,'backend':backend,'job':str(folder),'checks':[],'network_requests':0,'cloud_roundtrip_passed':False,'real_model_usage_benchmark_passed':False,'host_model_modified':False}
 def check(name,condition,**facts):
  result['checks'].append({'name':name,'passed':bool(condition),**facts})
  if not condition:raise ValueError('Standard case failed: '+name)
 def call(name,params):
  r=broker.call(name,params)
  if r.get('ok') is not True:raise ValueError(name+': '+str(r))
  return r
 try:
  result['preflight']=task_preflight.check(backend,ROOT,{'blender_executable':blender} if blender else {})
  if not result['preflight'].get('ok'):
   result['state']='NOT_EXECUTED_PREFLIGHT_BLOCKED';return result
  if backend in ('layout','render'):
   source=ROOT/'examples/task-layout-request.json';layout=call('archjia_task_layout_generate',{'request_path':str(source)})
   from extensions import task_layout,model_sync
   check('every returned candidate independently satisfies hard geometry',bool(layout['candidates']) and all(task_layout.validate_candidate(layout['request'],c)['ok'] for c in layout['candidates']))
   shell=call('archjia_task_layout_build_shell',{'layout_result_path':layout['result_path'],'candidate_id':1});payload=json.loads(Path(shell['source_path']).read_text(encoding='utf-8'))
   model_sync.validate_source(payload);check('concept shell contains validated editable boxes',bool(payload['elements']),element_count=len(payload['elements']))
   result.update(layout=layout,shell=shell)
   if backend=='render':
    params={'layout_result_path':layout['result_path'],'candidate_id':1,'geometry':'shell','width':640,'height':480,'samples':8,'confirmed':True}
    if blender:params['blender_executable']=blender
    image=call('archjia_local_render',params);result['render']=image
    check('actual CPU render verified as IMAGE_READY',image.get('state')=='IMAGE_READY')
  elif backend=='furniture':
   from extensions import task_furniture as f
   def rect(x,y,w,d,a=0):return {'x_mm':x,'y_mm':y,'width_mm':w,'depth_mm':d,'rotation_deg':a}
   request={'room':rect(0,0,5000,5000),'furniture':[rect(1000,100,1200,800)],'obstacles':[rect(0,2400,1900,200),rect(2800,2400,2200,200)],'passage':{'start_mm':[2000,200],'end_mm':[2000,3600],'step_mm':100,'max_nodes':20000}}
   too_wide=f.check(request);request['furniture'][0]['rotation_deg']=90;fits=f.check(request);request['passage']['clearance_mm']=60;too_tight=f.check(request)
   check('1200-wide cannot cross a 900 opening',not too_wide['passage']['found']);check('800-wide fixed orientation crosses opening',fits['ok'] and fits['passage']['found']);check('required bilateral clearance rejects too-tight route',not too_tight['passage']['found']);result['cases']={'wide':too_wide,'fits':fits,'clearance':too_tight}
  elif backend=='ifc':
   from extensions import ifc_property_profile
   result['case']=ifc_property_profile.standard_case(folder/'ifc');check('actual IFC and IDS unit/property cases',result['case']['ok'] and result['case']['same_global_id'])
  elif backend=='handoff':
   from extensions import task_handoff
   result['case']=task_handoff.standard_case(folder/'handoff');check('actual local SDK content identity and one-change diff',result['case']['ok']);result['cloud_roundtrip_passed']=False
  elif backend=='honeybee':
   created=call('archjia_honeybee_create_model',{'rooms':[{'identifier':'Office','width':5,'depth':4,'height':3}],'window_ratio':0.3,'confirmed':True});path=Path(created['model_path']);original=sha(path)
   analyzed=call('archjia_honeybee_analyze',{'model_path':str(path),'solar':{'latitude':39.1,'longitude':117.2,'time_zone':8,'month':6,'day':21,'hours':[9,12,15]}})
   check('actual model geometry agrees with 20m2 and 60m3 reference',abs(analyzed['metrics']['floor_area_m2']-20)<1e-6 and abs(analyzed['metrics']['volume_m3']-60)<1e-6)
   check('engine input exports match recorded hashes',all(sha(Path(r['path']))==r['sha256'] for r in created['exports'].values()));check('analysis preserves model bytes and reports no annual simulation',sha(path)==original and analyzed['annual_energy_simulated'] is False and analyzed['radiance_illuminance_simulated'] is False)
   result.update(model=created,analysis=analyzed,annual_energy_simulated=False,radiance_illuminance_simulated=False)
  elif backend=='presentation':
   from extensions import presentation
   result['case']=presentation.backend(ROOT).standard_case(confirmed=True,root=ROOT)
   check('real local editable PPTX standard cases',result['case'].get('ok') is True)
   result['native_capture_performed']=False
   result['powerpoint_reader_visual_acceptance_verified']=False
  elif backend=='platform':check('current runtime is explicitly scoped to Windows x64 preview',result['preflight']['state']=='WINDOWS_X64_PREVIEW')
  else:
   result['state']='NOT_EXECUTED_EXTERNAL_ACCEPTANCE_REQUIRED';return result
  check('private credential and project configuration bytes are preserved',all(Path(p).is_file() and sha(Path(p))==digest for p,digest in before.items()))
  result.update(ok=True,state='LOCAL_STANDARD_PASSED')
 except Exception as error:result.update(state='FAILED',error=type(error).__name__+': '+str(error),automatic_replay=False)
 finally:
  result['receipt_path']=str(folder/'acceptance.json');save(folder/'acceptance.json',result)
 return result
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('preflight','standard-case'));p.add_argument('--backend',required=True,choices=('layout','furniture','render','ifc','handoff','presentation','honeybee','annual-energy','radiance','tokens','platform'));p.add_argument('--confirmed',action='store_true');p.add_argument('--blender-executable');a=p.parse_args()
 if a.action=='preflight':
  from extensions import task_preflight
  return task_preflight.check(a.backend,ROOT,{'blender_executable':a.blender_executable} if a.blender_executable else {})
 return standard(a.backend,a.confirmed,a.blender_executable)
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:value=main()
 except Exception as error:value={'ok':False,'state':'ARGUMENT_OR_BACKEND_ERROR','error':str(error)}
 print(json.dumps(value,ensure_ascii=False,indent=2));raise SystemExit(0 if value.get('ok') else 2)
