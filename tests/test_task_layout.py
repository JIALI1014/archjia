"""Independent geometric invariants; no CAD/DCC process or external service."""
import copy,importlib.util,json,math,sys,tempfile,unittest,xml.etree.ElementTree as ET
from pathlib import Path
import core
STAGING_CORE=Path(__file__).resolve().parents[2]/'core'
if STAGING_CORE.is_dir():core.__path__.append(str(STAGING_CORE))
MODULE=Path(__file__).resolve().parents[1]/'extensions/task_layout.py'
spec=importlib.util.spec_from_file_location('archjia_task_layout_staging',MODULE);layout=importlib.util.module_from_spec(spec);spec.loader.exec_module(layout)

def fixture():
 return {'model_id':'standard','boundary_mm':[[0,0],[10000,0],[10000,8000],[0,8000]],'dimension_mode':'outer','grid_mm':1000,'max_candidates':3,
  'rooms':[{'id':sid,'min_clear_width_mm':1800,'min_clear_depth_mm':1800,'min_clear_area_m2':3.24,'target_clear_area_m2':3.24,'size_options_mm':[[1800,1800]]} for sid in ('bed','living')],
  'circulation':[{'id':'hall','x_mm':100,'y_mm':100,'width_mm':9800,'depth_mm':2000}],
  'entry':{'node_id':'hall','point_mm':[5000,0]},'adjacency':[{'a':'bed','b':'living','minimum_shared_length_mm':2000}]}

class TaskLayoutTests(unittest.TestCase):
 def test_preflight_has_no_optional_or_host_dependency(self):
  self.assertTrue(layout.preflight()['ok']);self.assertFalse(layout.preflight()['host_connection_required'])
 def test_standard_hard_adjacency_clear_sizes_and_entry_reachability(self):
  request=fixture();result=layout.generate(request);self.assertTrue(result['ok'],result);self.assertEqual(len(result['candidates']),3)
  for candidate in result['candidates']:
   report=layout.validate_candidate(request,candidate);self.assertTrue(report['ok'],report)
   self.assertEqual(report['entry_reachable_nodes'],['bed','hall','living'])
   for metric in report['room_clear_metrics']:self.assertAlmostEqual(metric['clear_area_m2'],3.24);self.assertAlmostEqual(metric['clear_width_mm'],1800)
   edge=next(e for e in report['adjacency_graph'] if {e['a'],e['b']}=={'bed','living'});self.assertAlmostEqual(edge['shared_length_mm'],2000)
 def test_simple_concave_boundary_and_unallocated_space(self):
  request=fixture();request['boundary_mm']=[[0,0],[10000,0],[10000,8000],[6000,8000],[6000,5000],[0,5000]]
  result=layout.generate(request);self.assertTrue(result['ok'],result)
  for candidate in result['candidates']:
   for room in candidate['rooms']:
    # Axis-aligned room outer extents cannot cross the L-shaped missing corner.
    outer=layout.offset(room,100);self.assertTrue(outer['y_mm']+outer['depth_mm']<=5000+1e-6 or outer['x_mm']>=6000-1e-6)
   self.assertLess(candidate['validation']['cell_area_m2'],candidate['validation']['boundary_area_m2'])
 def test_contains_rect_detects_notch_even_when_all_corners_inside(self):
  poly=[[0,0],[10000,0],[10000,10000],[6000,10000],[6000,3000],[4000,3000],[4000,10000],[0,10000]]
  rectangle=layout.rectangle(1000,1000,8000,8000)
  self.assertTrue(all(layout.inside(p,poly) for p in layout.corners(rectangle)))
  self.assertFalse(layout.contains_rect(poly,rectangle))
 def test_obstacle_preserves_real_shell_footprint(self):
  request=fixture();request['obstacles']=[{'id':'core','x_mm':0,'y_mm':2200,'width_mm':3000,'depth_mm':3000}]
  result=layout.generate(request);self.assertTrue(result['ok'],result)
  for candidate in result['candidates']:
   self.assertTrue(all(not layout.overlap(layout.offset(room,100),request['obstacles'][0]) for room in candidate['rooms']))
 def test_disconnected_and_impossible_adjacency_do_not_claim_global_unsat(self):
  request=fixture();request['adjacency'][0]['minimum_shared_length_mm']=9000
  result=layout.generate(request);self.assertFalse(result['ok']);self.assertEqual(result['status'],'NO_SOLUTION_IN_SEARCH_FAMILY');self.assertFalse(result['mathematical_infeasibility_proven'])
  valid=layout.generate(fixture())['candidates'][0];bad=copy.deepcopy(valid);bad['rooms'][1]['y_mm']+=3000
  report=layout.validate_candidate(fixture(),bad);self.assertFalse(report['ok']);self.assertIn('ENTRY_UNREACHABLE',{f['code'] for f in report['failures']})
 def test_search_and_placement_budgets_are_enforced(self):
  request=fixture();request.update(max_search_nodes=1,max_placement_checks_per_room=1)
  result=layout.generate(request);self.assertFalse(result['ok']);self.assertLessEqual(result['search']['nodes_explored'],1);self.assertTrue(result['search']['placement_limits_reached']);self.assertTrue(all(v<=1 for v in result['search']['placement_checks_by_room'].values()))
  self.assertTrue(result['failure_reasons'])
 def test_entry_near_junction_cannot_claim_clear_width(self):
  request=fixture();request['entry']['point_mm']=[500,0]
  result=layout.generate(request);self.assertFalse(result['ok']);self.assertTrue(result['failure_reasons']);self.assertFalse(result['mathematical_infeasibility_proven'])
 def test_no_overlaps_and_tampered_net_constraints_refused(self):
  request=fixture();candidate=layout.generate(request)['candidates'][0];bad=copy.deepcopy(candidate);bad['rooms'][1].update({k:bad['rooms'][0][k] for k in ('x_mm','y_mm')})
  self.assertFalse(layout.validate_candidate(request,bad)['ok'])
  request['rooms'][0]['min_clear_width_mm']=1900
  report=layout.validate_candidate(request,candidate);self.assertFalse(report['ok']);self.assertIn('CLEAR_REQUIREMENT',{f['code'] for f in report['failures']})
 def test_reversed_polygon_and_negative_coordinates(self):
  request=fixture();request['boundary_mm']=[[x-3000,y-2000] for x,y in reversed(request['boundary_mm'])]
  for item in request['circulation']:item['x_mm']-=3000;item['y_mm']-=2000
  request['entry']['point_mm']=[2000,-2000]
  result=layout.generate(request);self.assertTrue(result['ok'],result);self.assertTrue(all(layout.validate_candidate(request,c)['ok'] for c in result['candidates']))
 def test_invalid_polygon_finite_types_entries_and_ranges(self):
  cases=[]
  for key,value in [('boundary_mm',[[0,0],[5000,5000],[0,5000],[5000,0]]),('grid_mm',True),('max_search_nodes',True),('dimension_mode','magic')]:
   request=fixture();request[key]=value;cases.append(request)
  request=fixture();request['entry']['point_mm']=[5000,100];cases.append(request)
  request=fixture();request['rooms'][0]['min_clear_width_mm']=float('nan');cases.append(request)
  request=fixture();request['circulation'][0]['depth_mm']=700;cases.append(request)
  for request in cases:
   with self.subTest(request=request),self.assertRaises(ValueError):layout.generate(request)
 def test_same_request_has_deterministic_geometry(self):self.assertEqual(layout.generate(fixture()),layout.generate(fixture()))
 def test_outer_mode_real_shell_inside_requested_boundary(self):
  request=fixture();candidate=layout.generate(request)['candidates'][0];result=layout.build_shell(request,candidate);self.assertTrue(result['ok'])
  bounds=result['actual_shell_bounds'];self.assertEqual(bounds['minimum_mm'][:2],[0,0]);self.assertEqual(bounds['maximum_mm'][0],10000)
  self.assertLessEqual(bounds['maximum_mm'][1],8000)
 def test_centreline_and_clear_boundary_modes_keep_reference_and_measured_dims(self):
  for mode,cell_x,cell_y,expected_outer_min in [('centerline',0,0,-100),('clear',-100,-100,-200)]:
   request=fixture();request['dimension_mode']=mode;request['circulation'][0].update(x_mm=cell_x,y_mm=cell_y,width_mm=10000 if mode=='centerline' else 10200,depth_mm=2000)
   result=layout.generate(request);self.assertTrue(result['ok'],result)
   shell=layout.build_shell(request,result['candidates'][0]);self.assertEqual(shell['actual_shell_bounds']['minimum_mm'][:2],[expected_outer_min,expected_outer_min])
   for metric in shell['room_clear_metrics']:self.assertEqual(metric['clear_width_mm'],1800)
 def test_every_generated_door_is_clear_of_all_wall_boxes(self):
  request=fixture();candidate=layout.generate(request)['candidates'][0];result=layout.build_shell(request,candidate);boxes=result['source']['elements']
  self.assertGreaterEqual(len(result['openings']),3)
  for opening in result['openings']:
   lo,hi=opening['start_mm'],opening['end_mm'];center=(lo+hi)/2
   for along in (lo+1,center,hi-1):
    point=[along,opening['fixed_mm'],1000] if opening['axis']=='H' else [opening['fixed_mm'],along,1000]
    self.assertFalse(any(all(b['origin_mm'][i]<point[i]<b['origin_mm'][i]+b['size_mm'][i] for i in range(3)) for b in boxes))
 def test_union_volume_independent_inclusion_exclusion(self):
  a={'origin_mm':[0,0,0],'size_mm':[2000,200,3000]};b={'origin_mm':[900,-900,0],'size_mm':[200,2000,3000]}
  self.assertEqual(layout.union_volume([a,b]),(2000*200+200*2000-200*200)*3000)
  self.assertEqual(layout.union_volume([a,a]),2000*200*3000)
 def test_shell_union_matches_independent_small_integer_voxel_case(self):
  boxes=[{'origin_mm':a,'size_mm':b} for a,b in [([0,0,0],[3,1,2]),([1,-1,0],[1,3,2]),([1,0,1],[2,2,1])]]
  occupied={(x,y,z) for b in boxes for x in range(b['origin_mm'][0],b['origin_mm'][0]+b['size_mm'][0]) for y in range(b['origin_mm'][1],b['origin_mm'][1]+b['size_mm'][1]) for z in range(b['origin_mm'][2],b['origin_mm'][2]+b['size_mm'][2])}
  self.assertEqual(layout.union_volume(boxes),len(occupied))
 def test_shell_source_and_report_actual_local_artifacts(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);path=root/'request.json';path.write_text(json.dumps(fixture()),encoding='utf-8');before=path.read_bytes()
   result=layout.call('archjia_task_layout_generate',{'request_path':str(path)},{'root':root});self.assertTrue(result['ok'],result);self.assertEqual(before,path.read_bytes())
   ET.parse(Path(result['result_path']).parent/'candidate-1.svg')
   built=layout.call('archjia_task_layout_build_shell',{'layout_result_path':result['result_path'],'candidate_id':1},{'root':root});self.assertTrue(built['ok'],built)
   source=json.loads(Path(built['source_path']).read_text(encoding='utf-8'));self.assertEqual(source['schema_version'],'archjia-boxes/1');self.assertTrue(all(e['kind']=='box' for e in source['elements']));self.assertGreater(built['geometric_wall_volume']['overlap_removed_mm3'],0)
   from extensions.model_sync import validate_source
   self.assertEqual(validate_source(source)['model_id'],source['model_id'])
   self.assertFalse(layout.call('archjia_task_layout_build_shell',{'layout_result_path':result['result_path'],'candidate_id':True},{'root':root})['ok'])

if __name__=='__main__':unittest.main()
