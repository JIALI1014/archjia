import unittest,sys,copy
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'extensions')]
import task_furniture as f
def r(x,y,w,d,a=0):return dict(x_mm=x,y_mm=y,width_mm=w,depth_mm=d,rotation_deg=a)
class FurnitureTests(unittest.TestCase):
 def test_path_anchor_matches_actual_rotated_local_origin(self):
  request={'room':r(0,0,3000,3000),'furniture':[r(1000,1000,500,1000,180)],'passage':{'start_mm':[0,0],'end_mm':[1000,1000],'step_mm':100}}
  blocked=f.check(request);self.assertEqual(blocked['passage']['state'],'ENDPOINT_BLOCKED')
  self.assertAlmostEqual(blocked['passage']['start_footprint_with_clearance_mm'][0][0],-500.)
  self.assertAlmostEqual(blocked['passage']['start_footprint_with_clearance_mm'][0][1],-1000.)
  request['passage'].update(start_mm=[1000,1000],end_mm=[2000,2000])
  result=f.check(request);self.assertTrue(result['passage']['found']);self.assertEqual(result['passage']['path_anchor'],'furniture_rectangle_local_origin')
  for a,b in zip(result['passage']['path_mm'],result['passage']['path_mm'][1:]):self.assertEqual(abs(a[0]-b[0])+abs(a[1]-b[1]),100)
 def test_negative_cardinal_rotation_uses_same_actual_footprint(self):
  request={'room':r(0,0,3000,3000),'furniture':[r(1000,1000,500,1000,-90)],'passage':{'start_mm':[1000,1000],'end_mm':[2000,1500],'step_mm':100}}
  negative=f.check(request);request['furniture'][0]['rotation_deg']=270;positive=f.check(request)
  self.assertEqual(negative['passage'],positive['passage'])
 def test_narrow_obstacle_between_grid_nodes_blocks_continuous_sweep(self):
  request={'room':r(0,0,1200,500),'furniture':[r(0,0,100,100)],'obstacles':[r(250,0,10,500)],'passage':{'start_mm':[0,0],'end_mm':[1000,0],'step_mm':500}}
  result=f.check(request);self.assertFalse(result['passage']['found']);self.assertEqual(result['passage']['state'],'NO_PATH_ON_THIS_GRID')
 def test_no_metadata_can_turn_unsupported_height_into_pass(self):
  result=f.check({'room':r(0,0,2000,2000),'furniture':[r(100,100,500,500)]})
  self.assertEqual(result['unsupported_checks']['vertical_clearance'],'NOT_CHECKED');self.assertNotIn('passage',result)
  for bad in (True,float('nan'),float('inf'),-1):
   request={'room':r(0,0,2000,2000),'furniture':[r(100,100,bad,500)]}
   with self.assertRaises(ValueError):f.check(request)
 def test_real_oriented_sat_checks(self):
  self.assertTrue(f.check({'room':r(0,0,5000,5000),'furniture':[r(1000,1000,1000,500,45),r(3500,3500,400,400)]})['ok'])
  self.assertFalse(f.check({'room':r(0,0,5000,5000),'furniture':[r(1000,1000,1000,500,45),r(1100,1100,1000,500)]})['ok'])
 def test_door_passage_and_swept_collision(self):
  request={'room':r(0,0,5000,5000),'furniture':[r(100,100,1200,800)],'obstacles':[r(0,2400,1900,200),r(2800,2400,2200,200)],'passage':{'start_mm':[2000,200],'end_mm':[2000,3600],'step_mm':100,'max_nodes':20000}}
  self.assertFalse(f.check(request)['passage']['found'])
  request['furniture'][0]['rotation_deg']=90
  self.assertTrue(f.check(request)['passage']['found'])
  request['passage']['clearance_mm']=60
  self.assertFalse(f.check(request)['passage']['found'])
 def test_off_grid_and_budget_are_explicit(self):
  request={'room':r(0,0,5000,5000),'furniture':[r(100,100,500,500)],'passage':{'start_mm':[0,0],'end_mm':[1000,1000],'step_mm':100,'max_nodes':1}}
  result=f.check(request);self.assertEqual(result['passage']['state'],'SEARCH_BUDGET_EXHAUSTED')
  request['passage']['end_mm']=[1001,1000]
  with self.assertRaises(ValueError):f.check(request)
if __name__=='__main__':unittest.main()
