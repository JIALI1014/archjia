"""Targeted task readiness; installed libraries never certify engine results."""
import platform,sys,importlib.util
from pathlib import Path

def check(backend,root,params=None):
 params=params or {};root=Path(root).resolve()
 if backend=='presentation':
  from extensions import presentation
  return presentation.backend(root).preflight(root=root)
 if backend=='layout':
  from extensions import task_layout
  return task_layout.preflight()
 if backend=='furniture':
  from extensions import task_furniture
  return task_furniture.preflight()
 if backend=='render':
  from extensions import local_render
  return local_render.preflight(root,{k:v for k,v in params.items() if k in ('blender_executable','timeout_seconds')})
 if backend=='ifc':
  from extensions import task_information
  return task_information.call('archjia_ifc_profile_preflight',{}, {'root':str(root)})
 if backend=='handoff':
  from extensions import task_handoff
  return task_handoff.preflight()
 if backend in ('honeybee','annual-energy','radiance'):
  from extensions import backends
  result=backends.call('archjia_backend_status',{}, {'root':str(root)})
  if not result.get('ok'):return result
  packages=result.get('libraries',{});engines=result.get('simulators',{})
  imports=all(packages.get(n,{}).get('status')=='IMPORT_VERIFIED' for n in ('honeybee-core','honeybee-energy','honeybee-radiance'))
  required=['energyplus'] if backend=='annual-energy' else ['radiance_rtrace','radiance_oconv'] if backend=='radiance' else []
  missing=[n for n in required if engines.get(n,{}).get('status')!='EXECUTABLE_DISCOVERED']
  return {'ok':imports if backend=='honeybee' else False,'ready':imports if backend=='honeybee' else False,'backend':backend,'libraries':packages,'simulators':engines,'missing_engines':missing,
   'state':'PREPROCESSING_READY' if backend=='honeybee' and imports else 'DEPENDENCY_MISSING' if not imports else 'SIMULATOR_MISSING' if missing else 'SIMULATOR_FOUND_INPUTS_AND_STANDARD_REFERENCE_REQUIRED',
   'annual_energy_simulated':False,'radiance_illuminance_simulated':False,'weather_and_reference_case_verified':False,'scope':'Honeybee HBJSON/geometry/input exports only; annual/illuminance engine results require separate execution and reference acceptance.'}
 if backend=='tokens':
  path=root/'scripts/token_benchmark.py';spec=importlib.util.spec_from_file_location('archjia_token_usage_preflight',path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module.preflight()
 if backend=='platform':
  system=platform.system();machine=platform.machine();supported=system=='Windows' and machine.lower() in ('amd64','x86_64') and sys.maxsize>2**32
  return {'ok':supported,'state':'WINDOWS_X64_PREVIEW' if supported else 'EXPERIMENTAL_SOURCE_ONLY','system':system,'machine':machine,'bundled_runtime_platform':'windows-x64','non_windows_runtime_bundled':False,'cross_platform_live_verified':False,'independent_clean_windows_verified':False,'matrix':{'windows-x64':'preview-local-evidence','macos':'NOT_BUILT_NOT_VERIFIED','linux':'NOT_BUILT_NOT_VERIFIED'}}
 raise ValueError('Unknown architecture task backend')

def tools():
 return [{'name':'archjia_task_backend_preflight','description':'Check exactly one architecture task backend: polygon layout, furniture, actual CPU render probe, IFC/IDS, Honeybee preprocessing vs absent annual engines, local/cloud handoff, offline presentation PPTX, real token API configuration or platform. Reports unexecuted capabilities explicitly.','inputSchema':{'type':'object','additionalProperties':False,'required':['backend'],'properties':{'backend':{'enum':['layout','furniture','render','ifc','honeybee','annual-energy','radiance','handoff','presentation','tokens','platform']},'blender_executable':{'type':'string'},'timeout_seconds':{'type':'integer','minimum':10,'maximum':300}}},'annotations':{'readOnlyHint':True,'openWorldHint':False}}]
def call(name,params,context):
 try:
  if name!='archjia_task_backend_preflight':raise ValueError('Unknown task preflight tool')
  return check(params['backend'],context['root'],params)
 except (OSError,ValueError,TypeError,KeyError,ImportError) as error:return {'ok':False,'ready':False,'state':'BACKEND_PREFLIGHT_FAILED','error':str(error)}
