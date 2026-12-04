"""Source geometry, annotation references and unchanged basic-mode contract."""
import copy,json,math,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from core import plans
from test_native_plans import cube_snapshot,FakeNative

class AnnotatedProjectionTests(unittest.TestCase):
 def annotated(self,snapshot=None,**params):
  return plans.annotated_projection(snapshot or cube_snapshot(),params,'snapshot.json')
 def test_basic_default_counts_and_relative_vertical_origin_stay_unchanged(self):
  self.assertEqual(len(plans.project(cube_snapshot(),{'view':'plan'},'s.json')['entities']),4)
  basic=plans.project(cube_snapshot(),{'view':'elevation','base_elevation_mm':1000},'s.json')
  self.assertEqual(min(p[1] for e in basic['entities'] for p in (e['start_mm'],e['end_mm'])),-1000)
 def test_annotated_has_reference_bound_dimensions_table_and_title(self):
  result=self.annotated(view='plan');raw=result['compiler_plan'];plan=result['plan']
  kinds={e['type'] for e in raw['entities']};self.assertTrue({'line','dimension','text','table','titleBlock'}.issubset(kinds))
  self.assertTrue(plans.validate(plan)['ready_to_draw']);self.assertFalse(result['analysis']['verifiedForConstructionUse'])
  by_id={e['id']:e for e in raw['entities']}
  for dim in [e for e in raw['entities'] if e['type']=='dimension']:
   for endpoint in ('start','end'):
    ref=dim[endpoint+'Reference'];self.assertEqual(dim[endpoint],by_id[ref['entityId']][ref['point']])
   native=[e for e in plan['entities'] if e.get('source_id')==dim['id'] and e['type']=='dimension']
   self.assertEqual(len(native),1);self.assertAlmostEqual(math.dist(native[0]['start_mm'],native[0]['end_mm']),math.dist(dim['start'],dim['end']))
  profile=plans.normalize_profile(result['drafting_profile'],50)
  self.assertTrue(any(layer.get('lineweight')==35 for layer in profile['layers']))
 def test_elevation_projects_face_edges_even_when_explicit_edges_exist(self):
  result=self.annotated(view='elevation',base_elevation_mm=1000)
  lines=[e for e in result['compiler_plan']['entities'] if e['type']=='line']
  points=[p for e in lines for p in (e['start'],e['end'])]
  self.assertEqual(min(p[1] for p in points),0);self.assertEqual(max(p[1] for p in points),3000)
  self.assertGreaterEqual(len(lines),4)
  self.assertEqual(result['plan']['source']['projection']['vertical_coordinates'],'absolute-world-z')
 def test_plan_band_includes_furniture_edges_but_not_wall_edges(self):
  snapshot=cube_snapshot();snapshot['edges']=[{'source_id':'furniture-edge','start_mm':[500,500,500],'end_mm':[1700,500,500]},
   {'source_id':'wall-edge','start_mm':[500,900,500],'end_mm':[1700,900,500]}]
  result=self.annotated(snapshot,view='plan',role_overrides={'furniture-edge':'furniture','wall-edge':'wall'})
  derivations=result['provenance']['entities'].values()
  sources={sid for row in derivations for sid in row.get('source_ids',[])}
  self.assertIn('furniture-edge',sources);self.assertNotIn('wall-edge',sources)
 def test_hole_cut_keeps_real_opening_gap(self):
  snapshot=cube_snapshot();snapshot['edges']=[];snapshot['faces']=[{'source_id':'wall-hole',
   'outer_mm':[[0,0,0],[4000,0,0],[4000,0,3000],[0,0,3000]],'holes_mm':[[[1000,0,500],[2000,0,500],[2000,0,2000],[1000,0,2000]]]}]
  raw=self.annotated(snapshot,view='plan')['compiler_plan']
  self.assertEqual(sorted(sorted([e['start'][0],e['end'][0]]) for e in raw['entities'] if e['type']=='line'),[[0,1000],[2000,4000]])
 def test_slanted_only_source_dimension_is_actual_1500_mm_edge(self):
  snapshot=cube_snapshot();snapshot['faces']=[];snapshot['edges']=[{'source_id':'slanted','start_mm':[0,0,1200],'end_mm':[1200,900,1200]}]
  result=self.annotated(snapshot,view='plan');dims=[e for e in result['plan']['entities'] if e['type']=='dimension']
  self.assertEqual(len(dims),1);self.assertAlmostEqual(math.dist(dims[0]['start_mm'],dims[0]['end_mm']),1500)
  self.assertEqual(result['analysis']['dimension_scope'][0]['kind'],'aligned-source-edge-length')
  self.assertFalse(result['analysis']['dimension_scope'][0]['covers_projected_bounds'])
 def test_height_band_clips_real_slanted_source_at_both_z_limits(self):
  snapshot=cube_snapshot();snapshot['edges']=[{'source_id':'clipped','start_mm':[500,500,-100],'end_mm':[2500,500,1500]}]
  result=self.annotated(snapshot,view='plan',base_elevation_mm=0,cut_height_mm=1200)
  ids={key for key,row in result['provenance']['entities'].items() if 'clipped' in row.get('source_ids',[])}
  lines=[e for e in result['compiler_plan']['entities'] if e['id'] in ids]
  self.assertEqual(len(lines),1);self.assertEqual(sorted([lines[0]['start'],lines[0]['end']]),[[625,500],[2125,500]])
 def test_duplicate_native_source_ids_are_mapped_without_inventing_roles(self):
  snapshot=cube_snapshot()
  for face in snapshot['faces']:face['source_id']='same-group'
  result=self.annotated(snapshot,view='plan')
  self.assertEqual(len(result['provenance']['snapshot_primitive_sources']),len(snapshot['faces'])+len(snapshot['edges']))
  self.assertTrue(all(row['role']=='geometry' for row in result['analysis']['role_assignments']))
 def test_bad_params_fail_before_preparation_creates_job(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'snapshot.json';plans._write(source,cube_snapshot())
   for extra in ({'output_scale':True},{'view':'section'},{'project_title':'长'*161},{'role_overrides':{'absent':'wall'}},{'drawing_mode':'other'}):
    params={'snapshot_path':str(source),'drawing_mode':'annotated','confirmed':True,**extra}
    result=plans.call('archjia_link_prepare_drawing',params,{'root':root,'native_call':lambda *a: (_ for _ in ()).throw(AssertionError('No host call allowed'))})
    self.assertFalse(result['ok'],extra)
    self.assertFalse((root/'jobs').exists())
 def test_prepared_job_hash_binds_analysis_source_and_drafting_profile(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);native=FakeNative();source=root/'snapshot.json';plans._write(source,native.snapshot)
   context={'root':root,'native_call':native};args={'snapshot_path':str(source),'drawing_mode':'annotated','confirmed':True}
   prepared=plans.call('archjia_link_prepare_drawing',args,context);job=plans._read(prepared['job_path'])
   self.assertEqual(job['drawing_mode'],'annotated');self.assertEqual(len(job['files']),9)
   self.assertEqual(native.calls,[])
   profile=Path(job['drafting_profile_path']);profile.write_text('{}',encoding='utf-8')
   result=plans.call('archjia_link_draw_prepared',{'job_path':prepared['job_path'],'confirmed':True},context)
   self.assertFalse(result['ok'])
   self.assertEqual(native.calls,[])
 def test_schemas_offer_mode_without_relaxing_confirmation(self):
  catalog=json.loads((ROOT/'core/catalog.json').read_text(encoding='utf-8'))
  for tool in catalog['tools']:
   if tool['name'] not in ('archjia_link_prepare_drawing','archjia_link_run_workflow'):continue
   schema=tool['inputSchema'];self.assertEqual(schema['properties']['drawing_mode']['enum'],['basic','annotated'])
   if tool['name']=='archjia_link_run_workflow':
    self.assertIn('confirmed',schema['required']);self.assertIs(schema['properties']['confirmed']['const'],True)
 def test_annotated_native_contract_supplies_hash_bound_full_styles(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);native=FakeNative();source=root/'snapshot.json';plans._write(source,native.snapshot);context={'root':root,'native_call':native}
   prepared=plans.call('archjia_link_prepare_drawing',{'snapshot_path':str(source),'drawing_mode':'annotated'},context)
   result=plans.call('archjia_link_draw_prepared',{'job_path':prepared['job_path'],'confirmed':True},context)
   self.assertTrue(result['ok'],result)
   call=next(args for app,method,args in native.calls if method=='draw_plan');profile=call['drafting_profile']
   self.assertTrue(any(layer.get('lineweight')==35 for layer in profile['layers']))
   self.assertEqual(profile['dimension_style']['text_height_mm'],125)
   self.assertGreater(len(call['plan']['entities']),20)
 def test_annotated_uncertain_native_write_is_not_replayed(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);native=FakeNative();native.draw_fail=True;source=root/'snapshot.json';plans._write(source,native.snapshot);context={'root':root,'native_call':native}
   prepared=plans.call('archjia_link_prepare_drawing',{'snapshot_path':str(source),'drawing_mode':'annotated'},context)
   for _ in range(2):
    result=plans.call('archjia_link_draw_prepared',{'job_path':prepared['job_path'],'confirmed':True},context);self.assertFalse(result['ok'])
   self.assertEqual(sum(method=='draw_plan' for app,method,args in native.calls),1)
if __name__=='__main__':unittest.main()
