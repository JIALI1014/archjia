"""Run paired, offline orthographic compiler cases and record native evidence separately.

The selected baseline compiler is inspected, then copied with its notices to a
new private job. Only this pure compiler is imported; no installer, broker,
bridge, application or original package file is modified or executed.
"""
from __future__ import annotations
import argparse,ast,copy,hashlib,importlib.util,json,math,shutil,sys,uuid
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.dont_write_bytecode=True
from core import plans

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('x',encoding='utf-8',newline='\n') as stream:stream.write(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def inspect_pure_compiler(path):
 """Refuse an unexpected baseline module before any import or filesystem copy."""
 raw=Path(path).read_bytes();tree=ast.parse(raw.decode('utf-8-sig'))
 allowed={'__future__','hashlib','json','math','re','unicodedata','collections'}
 for node in tree.body:
  if isinstance(node,(ast.Import,ast.ImportFrom)):
   names=[n.name for n in node.names] if isinstance(node,ast.Import) else [node.module]
   if any(name not in allowed for name in names):raise ValueError('Baseline compiler imports unexpected code')
  elif isinstance(node,ast.Assign):ast.literal_eval(node.value)
  elif isinstance(node,ast.FunctionDef):
   if node.decorator_list:raise ValueError('Baseline function decorators are not permitted')
   for default in node.args.defaults+list(v for v in node.args.kw_defaults if v is not None):ast.literal_eval(default)
  elif not (isinstance(node,ast.Expr) and isinstance(node.value,ast.Constant) and isinstance(node.value.value,str)):
   raise ValueError('Baseline compiler has an unexpected module action')
 if not any(isinstance(node,ast.FunctionDef) and node.name=='compile_snapshot' for node in tree.body):raise ValueError('Baseline compiler entry is missing')
 return {'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'imports':sorted(allowed),'module_actions_verified':True}

def cube():
 a,b,c,d=[0,0,0],[4000,0,0],[4000,3000,0],[0,3000,0]
 e,f,g,h=[0,0,3000],[4000,0,3000],[4000,3000,3000],[0,3000,3000]
 return {'schema_version':plans.SNAPSHOT_SCHEMA,'units':'mm','process_id':8123,'document_key':'offline-fixture-doc','path':'fixture.skp','title':'ArchJIA A/B fixture',
  'faces':[{'outer_mm':loop,'holes_mm':[],'source_id':'face-'+str(i)} for i,loop in enumerate([[a,b,c,d],[e,f,g,h],[a,b,f,e],[b,c,g,f],[c,d,h,g],[d,a,e,h]])],
  'edges':[{'start_mm':a,'end_mm':b,'source_id':'edge-1'},{'start_mm':a,'end_mm':e,'source_id':'edge-2'}]}

def cases():
 rows=[]
 def add(name,snapshot=None,options=None,reject=False):rows.append({'id':name,'snapshot':snapshot or cube(),'options':{'project_title':'ArchJIA A/B fixture',**(options or {})},'expected':'reject' if reject else 'success'})
 add('plan-cube',options={'view':'plan','cut_height_mm':1200})
 add('section-x',options={'view':'section','section_axis':'x','section_position_mm':2000})
 add('section-y-world-z',options={'view':'section','section_axis':'y','section_position_mm':1500,'base_elevation_mm':1000})
 for direction in ('front','right','back','left'):add('elevation-'+direction,options={'view':'elevation','direction':direction,'base_elevation_mm':1000})
 hole=cube();hole['edges']=[];hole['faces']=[{'source_id':'opening-face','outer_mm':[[0,0,0],[4000,0,0],[4000,0,3000],[0,0,3000]],'holes_mm':[[[1000,0,500],[2000,0,500],[2000,0,2000],[1000,0,2000]]]}]
 add('plan-actual-hole',hole,{'view':'plan'})
 diagonal=cube();diagonal['faces']=[];diagonal['edges']=[{'source_id':'slanted-edge','start_mm':[0,0,1200],'end_mm':[1200,900,1200]}]
 add('plan-slanted-dimension',diagonal,{'view':'plan'})
 band=cube();band['edges']=[{'source_id':'furniture-edge','start_mm':[500,500,500],'end_mm':[1700,500,500]},{'source_id':'wall-edge','start_mm':[500,900,500],'end_mm':[1700,900,500]}]
 add('plan-band-role-filter',band,{'view':'plan','role_overrides':{'furniture-edge':'furniture','wall-edge':'wall'}})
 clipped=cube();clipped['edges']=[{'source_id':'clipped-edge','start_mm':[500,500,-100],'end_mm':[2500,500,1500]}]
 add('plan-band-clips-source-edge',clipped,{'view':'plan'})
 coplanar=copy.deepcopy(hole);coplanar['faces']=[{'source_id':'horizontal-hole','outer_mm':[[0,0,1200],[4000,0,1200],[4000,3000,1200],[0,3000,1200]],'holes_mm':[[[1000,1000,1200],[2000,1000,1200],[2000,2000,1200],[1000,2000,1200]]]}]
 add('plan-coplanar-hole',coplanar,{'view':'plan'})
 add('plan-scale-100',options={'view':'plan','output_scale':100})
 for name,options in [('invalid-view',{'view':'perspective'}),('invalid-scale-bool',{'output_scale':True}),('invalid-scale-value',{'output_scale':7}),('missing-section-position',{'view':'section'}),('cut-below-base',{'view':'plan','base_elevation_mm':1300,'cut_height_mm':1200}),('unknown-role-reference',{'role_overrides':{'absent':'wall'}})]:add(name,options=options,reject=True)
 for name,mutate in [('invalid-units',lambda s:s.update(units='m')),('zero-length-edge',lambda s:s['edges'][0].update(end_mm=s['edges'][0]['start_mm'])),('nonplanar-face',lambda s:s['faces'][0]['outer_mm'][2].__setitem__(2,10))]:
  snapshot=cube();mutate(snapshot);add(name,snapshot,{'view':'plan'},True)
 outside=copy.deepcopy(hole);outside['faces'][0]['holes_mm'][0][0]=[5000,0,500];add('outside-hole',outside,{'view':'plan'},True)
 return rows

def baseline_input(snapshot):
 """Explicit public-schema mapping; no bounding-box geometry or invented names."""
 result={'schema':'cad-su-snapshot/1','units':snapshot['units'],'source':{'document_key':snapshot['document_key'],'model_title':snapshot.get('title','')},'objects':[],'faces':[],'edges':[]}
 seen=set()
 for collection in ('faces','edges'):
  for index,item in enumerate(snapshot.get(collection,[])):
   identifier=item.get('source_id') or collection+'-'+str(index)
   if identifier in seen:raise ValueError('The paired fixture requires unique explicit primitive source IDs')
   seen.add(identifier);result['objects'].append({'id':identifier});entry={'id':identifier,'object_id':identifier}
   if collection=='faces':entry.update(outer=copy.deepcopy(item['outer_mm']),holes=copy.deepcopy(item.get('holes_mm',[])))
   else:entry.update(start_mm=copy.deepcopy(item['start_mm']),end_mm=copy.deepcopy(item['end_mm']))
   result[collection].append(entry)
 return result

def point(value):return [round(float(v),6) for v in value]
def line(a,b):return sorted((point(a),point(b)))
def raw_geometry(plan):
 return sorted([{'layer':e['layer'],'endpoints':line(e['start'],e['end'])} for e in plan['entities'] if e['type']=='line'],key=canonical)
def raw_dimensions(plan):
 return sorted([{'endpoints':line(e['start'],e['end']),'line_point':point(e['linePoint']),'measured_mm':round(math.dist(e['start'],e['end']),6),
  'references':{k:copy.deepcopy(e[k]) for k in ('startReference','endReference')}} for e in plan['entities'] if e['type']=='dimension'],key=canonical)
def annotation_geometry(plan):
 # Metadata brand/profile identifiers intentionally differ. Physical annotation
 # layout and all source table/title block cells still compare verbatim.
 return sorted([copy.deepcopy(e) for e in plan['entities'] if e['type'] not in ('line','dimension')],key=canonical)
def converted_geometry(plan):
 return sorted([{k:copy.deepcopy(v) for k,v in e.items() if k not in ('id',)} for e in plan['entities']],key=canonical)

def compare_case(module,case):
 before=canonical(case['snapshot']);a_input=baseline_input(case['snapshot']);a_error=None;b_error=None;a=None;b=None
 try:a=module.compile_snapshot(copy.deepcopy(a_input),copy.deepcopy(case['options']))
 except Exception as error:a_error={'type':type(error).__name__,'message':str(error)}
 try:b=plans.annotated_projection(copy.deepcopy(case['snapshot']),copy.deepcopy(case['options']),'snapshot.json')
 except Exception as error:b_error={'type':type(error).__name__,'message':str(error)}
 row={'id':case['id'],'expected':case['expected'],'input_unchanged':canonical(case['snapshot'])==before,'baseline_error':a_error,'archjia_error':b_error,
  'host':'Offline orthographic compiler','version':'Pinned baseline pure compiler / current ArchJIA source','parameters':copy.deepcopy(case['options']),
  'installation_mode':'New private pure module copy and current source import','evidence_class':'Paired actual offline execution',
  'baseline_input_sha256':hashlib.sha256(canonical(a_input).encode()).hexdigest(),'native_snapshot_sha256':hashlib.sha256(before.encode()).hexdigest()}
 if case['expected']=='reject':row.update(ok=a_error is not None and b_error is not None and row['input_unchanged'],comparison='Both pure compilers rejected the input; no host or file write was called.');return row,a,b
 if a_error or b_error:row.update(ok=False,comparison='Success case did not complete on both sides.');return row,a,b
 # A mismatching dimension can make the baseline's editable conversion invalid.
 # Retain that failure as comparison evidence rather than aborting the matrix.
 a_converted=None
 try:a_converted=plans.convert_legacy(a['plan'],apply_source_dimensions=True)[0]
 except Exception as error:row['baseline_conversion_error']={'type':type(error).__name__,'message':str(error)}
 checks={'projected_lines_equal':raw_geometry(a['plan'])==raw_geometry(b['compiler_plan']),
  'reference_bound_dimensions_equal':raw_dimensions(a['plan'])==raw_dimensions(b['compiler_plan']),
  'annotation_geometry_and_cells_equal':annotation_geometry(a['plan'])==annotation_geometry(b['compiler_plan']),
  'converted_editable_geometry_equal':a_converted is not None and converted_geometry(a_converted)==converted_geometry(b['plan']),
  'millimetres_and_scale_equal':a['plan']['metadata']['units']==b['plan']['units']=='mm' and a['plan']['drawingSettings']['outputScale']==b['plan']['output_scale'],
  'native_plan_ready':plans.validate(b['plan'])['ready_to_draw'],'snapshot_unchanged':row['input_unchanged']}
 row.update(ok=all(checks.values()),checks=checks,projected_line_count=len(raw_geometry(a['plan'])),dimension_count=len(raw_dimensions(a['plan'])),native_primitive_count=len(b['plan']['entities']),
  scope='Paired actual offline compiler execution and current converter output; not paired CAD native execution.',
  intentional_differences=['ArchJIA public schemas/product identifiers/style names; original Apache attribution retained.',
   'Explicit reviewed project title is not automatically extended by the view label; the drawing-title entity still labels the view.',
   'Native snapshot has primitive source IDs but lacks original object names/tags; this fixture maps identical anonymous objects and explicit overrides.'])
 return row,a,b

def evidence_matrix(root):
 """Keep native evidence classes separate from the paired pure compiler run."""
 root=Path(root);rows=[]
 def item(identifier,host,version,parameters,install_mode,kind,path=None,scope='',solution=''):
  record={'id':identifier,'host':host,'version':version,'parameters':parameters,'installation_mode':install_mode,'evidence_class':kind,'scope':scope,'remaining_action':solution}
  if path:
   target=root/path;record['evidence_path']=str(target);record['evidence_available']=target.is_file()
   if target.is_file():record['evidence_sha256']=sha(target)
  rows.append(record)
 item('N01','SketchUp','25.0.571','default machine pairing, normal startup/save/quit/reopen','Installed default Plugins','ArchJIA native only','jobs/phase2-default-startup/d4a472ef1d3941bf9057367ac08b6339/acceptance.json','10 local normal-start checks; no RubyStartup/env override. Not baseline runtime A/B.')
 item('N02','SketchUp','25.0.571','supported semantic boxes/conflict/pull/adopt/rebind','Private RubyStartup QA','ArchJIA native only','jobs/phase1-sync/39e1f39237d54e58937a2cd31078ca57/acceptance.json','33 checks; bounded recorded foreign geometry/styles; no all-property or arbitrary BIM proof.')
 item('N03','Rhino','8.0.23304.9001 / IronPython 2.7 / netfx','native solids/transform/material/delete/captures/new-process reopen','Owned private QA, then project endpoint','ArchJIA native only','jobs/phase1-rhino/75aab20b55e44caeac5ac7d43b26c7a9/native-acceptance-verified.json','30 bounded native checks; not CPython, all versions or long-term soak.')
 item('N04','AutoCAD Core Console','2023 / 24.2','A3,1:50,physical 1000mm ruler','Independent signed file job','ArchJIA native only','jobs/cad-file/c7794525f3e94199b31a0a2ff03949b3/result.json','Paper and vector ruler measured; visual layout separate.')
 item('N05','AutoCAD','2023 GUI','COM active drawing','Current desktop install','User deferred',scope='User selected independent file route.',solution='Restore verified GUI/registration and same-integrity existing COM session before interactive native acceptance.')
 for index,vendor in enumerate(('BricsCAD','ZWCAD','GstarCAD'),6):item('N'+str(index).zfill(2),vendor,'Not installed','read/write/dimensions/PDF/save-reopen','Existing COM only','Not tested: host absent',scope='Adapter contract tests are not native vendor certification.',solution='Run owned test documents on each installed licensed vendor/version.')
 item('N09','Revit','Installed/reference versions','Native BIM transactions and saved documents','Matching add-in','User excluded',scope='Offline compile evidence does not substitute for native testing.')
 item('N10','Windows','Second clean machine','Extract/install/client-load/repair/update/uninstall','Fresh standard-user computer or independent VM','User deferred',scope='User has no second environment; same-machine simulation is a separate evidence class.',solution='Use recipient package and collect fresh machine/host receipts when available.')
 item('N11','Legacy calls','Catalog contract','159/160/161 title and missing/false/true confirmation','Compatibility import CLI','ArchJIA contract only','jobs/phase2-compat/7a2286a62be8478e81e822c584854c89/acceptance.json','27 matrix cases; intentional explicit title/confirmation migrations, no native baseline A/B.')
 return rows

def run(baseline,output=None,root=ROOT):
 baseline=Path(baseline).resolve();root=Path(root).resolve()
 candidates=list((baseline/'payload').glob('*/mcp/*_cad_su/compiler.py'))
 if len(candidates)!=1:raise ValueError('Select one unambiguous baseline payload with its pure CAD/SU compiler')
 source=candidates[0]
 inspected=inspect_pure_compiler(source);pinned=json.loads((ROOT/'core/orthographic-notices/source.json').read_text(encoding='utf-8'))
 if inspected['sha256']!=pinned['upstream_source_sha256']:raise ValueError('Selected baseline differs from the attributed compiler pin; review before A/B')
 job=Path(output).absolute() if output else root/'jobs/phase2-ab'/uuid.uuid4().hex
 if job.exists() or job==Path(job.anchor) or job.is_relative_to(baseline):raise ValueError('Use a NEW separate A/B job directory')
 job.mkdir(parents=True);copied=job/'baseline-pure-compiler';copied.mkdir()
 for name in ('compiler.py','LICENSE','NOTICE','THIRD_PARTY_NOTICES.md'):shutil.copy2(source.parent/name,copied/name)
 if sha(copied/'compiler.py')!=inspected['sha256']:raise ValueError('Baseline copy differs')
 spec=importlib.util.spec_from_file_location('archjia_ab_baseline_'+uuid.uuid4().hex,copied/'compiler.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 records=[]
 for case in cases():
  folder=job/'cases'/case['id'];write(folder/'input.json',case)
  row,a,b=compare_case(module,case);write(folder/'comparison.json',row)
  if a is not None:write(folder/'baseline-output.json',a)
  if b is not None:write(folder/'archjia-output.json',b)
  records.append(row)
 current_sources={p:sha(ROOT/p) for p in ('core/orthographic.py','core/plans.py','core/catalog.json','scripts/acceptance_ab_matrix.py','core/orthographic-notices/source.json')}
 result={'schema_version':'archjia-behavior-ab-matrix/1','ok':all(r['ok'] for r in records),'date':datetime.now(timezone.utc).isoformat(),
  'baseline':{'root':str(baseline),'compiler':inspected,'pure_copy':str(copied),'original_source_unchanged':sha(source)==inspected['sha256']},
  'source_freeze':current_sources,'candidate_binding':{'status':'PENDING_CANDIDATE_BUILD','candidate_manifest_sha256':None},
  'paired_offline':{'case_count':len(records),'passed':sum(r['ok'] for r in records),'cases':records,'host_processes_started':False,'original_package_modules_imported':False,'only_private_pure_copy_imported':True},
  'native_matrix':evidence_matrix(root),'overall_100_percent_equivalence_proven':False,
  'limits':['This matrix is a defined set of compiler parameters and native evidence, not every tool/vendor/version/installation combination.',
   'Raw geometric compiler A/B is paired. Converted primitive comparison shares the current reviewed converter and is not independent native CAD behavior proof.',
   'basic remains the existing ArchJIA default; annotated is explicit and keeps absolute world Z for section/elevation.',
   'Original object names/tags and original semantic hierarchy are not present in the public native snapshot; use reviewed source-ID overrides.'],
  'next_actions':['Bind the candidate manifest hash and confirm all frozen source hashes match the candidate.',
   'Run paired native owned test documents separately when each licensed baseline/current host route is available; never reuse user models.']}
 write(job/'acceptance.json',result);return result,job

def bind_candidate(report_path,manifest_path,manifest_sha256):
 """Append a separate binding receipt without rewriting historical evidence."""
 report_path=Path(report_path).resolve();manifest_path=Path(manifest_path).resolve()
 if not isinstance(manifest_sha256,str) or len(manifest_sha256)!=64 or sha(manifest_path)!=manifest_sha256.lower():raise ValueError('Review the exact candidate manifest hash')
 report=json.loads(report_path.read_text(encoding='utf-8-sig'));manifest=json.loads(manifest_path.read_text(encoding='utf-8-sig'))
 if report.get('schema_version')!='archjia-behavior-ab-matrix/1' or report.get('ok') is not True:raise ValueError('Only a passed recorded paired compiler matrix can bind')
 if manifest.get('schema_version')!='archjia-distribution/1' or manifest.get('product')!='ArchJIA':raise ValueError('Unexpected candidate manifest')
 records=manifest.get('files')
 if not isinstance(records,list) or any(not isinstance(r,dict) or not isinstance(r.get('path'),str) or not isinstance(r.get('sha256'),str) for r in records):raise ValueError('Invalid candidate file list')
 by_path={r['path']:r['sha256'] for r in records}
 if len(by_path)!=len(records):raise ValueError('Duplicate candidate manifest paths')
 frozen=report.get('source_freeze')
 if not isinstance(frozen,dict) or not frozen or any(by_path.get(name)!=digest for name,digest in frozen.items()):raise ValueError('Candidate bytes do not match every source frozen by the compiler matrix')
 # Check actual candidate files as well as manifest claims. Reading only the
 # five frozen source members is distinct from whole-package integrity checks.
 candidate=manifest_path.parent
 for name,digest in frozen.items():
  path=candidate/name
  if not path.resolve().is_relative_to(candidate) or path.is_symlink() or sha(path)!=digest:raise ValueError('Candidate source file differs: '+name)
 value={'schema_version':'archjia-ab-candidate-binding/1','ok':True,'matrix_report':str(report_path),'matrix_report_sha256':sha(report_path),
  'candidate_manifest':str(manifest_path),'candidate_manifest_sha256':manifest_sha256.lower(),'candidate_version':manifest.get('version'),
  'frozen_source_count':len(frozen),'source_freeze':frozen,'scope':'Exact paired compiler source members match candidate bytes; not all-host native acceptance or publisher authenticity.'}
 path=report_path.parent/('candidate-binding-'+uuid.uuid4().hex+'.json');write(path,value);return value,path

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path);p.add_argument('--output',type=Path)
 p.add_argument('--bind-report',type=Path);p.add_argument('--candidate-manifest',type=Path);p.add_argument('--manifest-sha256');args=p.parse_args()
 if args.bind_report:
  if args.baseline or args.output or not args.candidate_manifest or not args.manifest_sha256:p.error('Candidate binding requires only --bind-report, --candidate-manifest and --manifest-sha256')
  value,path=bind_candidate(args.bind_report,args.candidate_manifest,args.manifest_sha256)
  print(json.dumps({'ok':True,'report':str(path),'candidate_manifest_sha256':value['candidate_manifest_sha256']}));return 0
 if not args.baseline or args.candidate_manifest or args.manifest_sha256:p.error('--baseline is required for a new paired run')
 result,job=run(args.baseline,args.output)
 print(json.dumps({'ok':result['ok'],'paired_cases':result['paired_offline']['case_count'],'passed':result['paired_offline']['passed'],'report':str(job/'acceptance.json')},ensure_ascii=True));return 0 if result['ok'] else 1
if __name__=='__main__':raise SystemExit(main())
