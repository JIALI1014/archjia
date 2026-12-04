import copy,json,math,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions import layout,layout_shell as shell
class ShellTests(unittest.TestCase):
    def setUp(self):
        self.request={'model_id':'shell-test','width_mm':10000,'depth_mm':12000,'corridor_width_mm':1200,'max_candidates':20,'rooms':[
            {'id':key,'name':key,'min_area_m2':10,'target_area_m2':20,'min_width_mm':2000,'min_depth_mm':2000} for key in ('living','bed-a','bed-b','service')]}
        self.result=layout.generate(self.request);self.candidate=copy.deepcopy(self.result['candidates'][0]);self.candidate.update(model_id='shell-test-c1',candidate_id=1)
    def test_real_voids_and_per_segment_volume_conservation(self):
        result=shell.build(self.request,self.candidate,{})
        self.assertEqual(sum(o['kind']=='door' for o in result['openings']),4)
        self.assertEqual(sum(o['kind']=='entrance' for o in result['openings']),1)
        self.assertEqual(sum(o['kind']=='window' for o in result['openings']),4)
        for wall in result['walls']:
            length=wall['end_mm']-wall['start_mm'];area=length*wall['height_mm']
            opening=next((o for o in result['openings'] if o['wall_id']==wall['id']),None)
            if opening:area-=opening['width_mm']*opening['height_mm']
            parts=[e for e in result['source']['elements'] if e['source_id'].startswith(wall['id']+'-')]
            volume=sum(math.prod(e['size_mm']) for e in parts)
            self.assertAlmostEqual(volume,area*wall['thickness_mm'],delta=.1)
            if opening:
                along=(opening['start_mm']+opening['end_mm'])/2;base=opening['sill_mm']+opening['height_mm']/2
                point=[along,opening['fixed_mm'],base] if wall['axis']=='H' else [opening['fixed_mm'],along,base]
                self.assertFalse(any(all(e['origin_mm'][i]<point[i]<e['origin_mm'][i]+e['size_mm'][i] for i in range(3)) for e in parts),'Opening must contain empty space')
    def test_ids_stay_stable_when_only_height_changes(self):
        a=shell.build(self.request,self.candidate,{})['source'];b=shell.build(self.request,self.candidate,{'wall_height_mm':3000})['source']
        self.assertEqual({e['source_id'] for e in a['elements']},{e['source_id'] for e in b['elements']})
    def test_openings_are_empty_against_all_wall_solids(self):
        result=shell.build(self.request,self.candidate,{})
        solids=[e for e in result['source']['elements'] if e['source_id']!='shell-slab']
        for opening in result['openings']:
            along=(opening['start_mm']+opening['end_mm'])/2
            z=opening['sill_mm']+opening['height_mm']/2
            point=[along,opening['fixed_mm'],z] if opening['axis']=='H' else [opening['fixed_mm'],along,z]
            self.assertFalse(any(all(e['origin_mm'][i]+1e-5<point[i]<e['origin_mm'][i]+e['size_mm'][i]-1e-5 for i in range(3)) for e in solids))
    def test_actual_outer_dimensions_and_clear_corridor_are_explicit(self):
        result=shell.build(self.request,self.candidate,{'wall_thickness_mm':300,'door_width_mm':800})
        self.assertEqual(result['dimensions']['shell_outer_width_mm'],10300)
        self.assertEqual(result['dimensions']['shell_outer_depth_mm'],12300)
        self.assertEqual(result['dimensions']['corridor_clear_width_mm'],900)
    def test_ids_do_not_depend_on_room_display_order(self):
        before=shell.build(self.request,self.candidate,{})['source']
        candidate=copy.deepcopy(self.candidate);candidate['rooms'].reverse()
        after=shell.build(self.request,candidate,{})['source']
        self.assertEqual(before,after)
    def test_origin_is_applied_once(self):
        a=shell.build(self.request,self.candidate,{})['source'];request=copy.deepcopy(self.request);request['origin_mm']=[100,-200,300]
        b=shell.build(request,self.candidate,{})['source']
        for x,y in zip(a['elements'],b['elements']):self.assertEqual([y['origin_mm'][i]-x['origin_mm'][i] for i in range(3)],[100,-200,300])
    def test_all_candidate_orientations_create_connected_doors(self):
        for i,candidate in enumerate(self.result['candidates']):
            candidate=copy.deepcopy(candidate);candidate['model_id']='alternative-'+str(i)
            result=shell.build(self.request,candidate,{})
            self.assertEqual({o['room_id'] for o in result['openings'] if o['kind']=='door'},{r['id'] for r in candidate['rooms']})
    def test_rejects_bad_candidate_and_impossible_opening(self):
        bad=copy.deepcopy(self.candidate);bad['rooms'][0]['width_mm']=99999
        with self.assertRaises(ValueError):shell.build(self.request,bad,{})
        with self.assertRaises(ValueError):shell.build(self.request,self.candidate,{'door_width_mm':1600})
        for value in (True,float('nan'),float('inf'),-10):
            with self.assertRaises(ValueError):shell.build(self.request,self.candidate,{'wall_thickness_mm':value})
    def test_clear_constraints_are_reported_after_wall_thickness(self):
        request=copy.deepcopy(self.request);candidate=copy.deepcopy(self.candidate);room=candidate['rooms'][0]
        next(r for r in request['rooms'] if r['id']==room['id'])['min_width_mm']=room['width_mm']
        result=shell.build(request,candidate,{})
        self.assertFalse(result['clear_constraints_satisfied']);self.assertTrue(result['warnings'])
    def test_real_artifacts_only_in_local_job_and_invalid_no_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'layout.json';data=copy.deepcopy(self.result);data['candidates']=[self.candidate];source.write_text(json.dumps(data),encoding='utf-8')
            result=shell.call(shell.NAME,{'layout_result_path':str(source),'candidate_id':1},{'root':root})
            self.assertTrue(result['ok'],result);self.assertTrue(Path(result['source_path']).is_relative_to(root/'jobs/layout-shell'))
            self.assertTrue(Path(result['result_path']).is_file());self.assertTrue(source.is_file())
            denied=shell.call(shell.NAME,{'layout_result_path':str(source),'candidate_id':2},{'root':root})
            self.assertFalse(denied['ok'])
            denied=shell.call(shell.NAME,{'layout_result_path':str(source),'candidate_id':True},{'root':root})
            self.assertFalse(denied['ok'])
    def test_orientation_must_match_actual_corridor(self):
        candidate=copy.deepcopy(self.candidate)
        candidate['orientation']='horizontal' if candidate['orientation']=='vertical' else 'vertical'
        with self.assertRaises(ValueError):shell.build(self.request,candidate,{})
    def test_wall_thickness_cannot_create_negative_clear_room_dimensions(self):
        request={'model_id':'narrow','width_mm':1400,'depth_mm':10000,'corridor_width_mm':1200,'rooms':[{'id':'r','min_area_m2':1,'min_width_mm':100,'min_depth_mm':2000}]}
        candidate=copy.deepcopy(layout.generate(request)['candidates'][0]);candidate['model_id']='narrow-c1'
        with self.assertRaisesRegex(ValueError,'nonpositive clear'):shell.build(request,candidate,{'wall_thickness_mm':500,'door_width_mm':600})
if __name__=='__main__':unittest.main()
