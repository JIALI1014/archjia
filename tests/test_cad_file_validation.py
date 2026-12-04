"""Actual optional-library checks: corrupt, empty and changed CAD outputs fail closed."""
import json,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import cad_file_job as job

FIXTURES=r'''
import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import ezdxf
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject,NameObject
folder=Path(sys.argv[2]);d=ezdxf.new('R2010');d.units=4;m=d.modelspace()
m.add_line((0,0),(1000,0));m.add_lwpolyline([(0,0),(1000,0),(1000,1000)],close=True)
m.add_circle((500,500),100);m.add_arc((1000,0),200,30,120)
m.add_text('房间 ArchJIA',dxfattribs={'height':100,'insert':(0,200)})
dim=m.add_aligned_dim((0,0),(1000,0),distance=100);dim.render()
h=m.add_hatch();h.paths.add_polyline_path([(0,0),(1000,0),(1000,1000),(0,1000)],is_closed=True)
d.saveas(folder/'input.dxf')
for variant in ('good','moved','lost','units','unsupported'):
 d=ezdxf.readfile(folder/'input.dxf');m=d.modelspace()
 if variant=='good':
  dimension=list(m.query('DIMENSION'))[0];dimension.dxf.actual_measurement=-1;dimension.dxf.discard('angle')
  for poly in m.query('LWPOLYLINE'):poly.dxf.const_width=0.0
 if variant=='moved':list(m.query('LINE'))[0].dxf.end=(999,0,0)
 if variant=='lost':m.delete_entity(list(m.query('CIRCLE'))[0])
 if variant=='units':d.units=6
 if variant=='unsupported':m.add_point((123,456))
 d.saveas(folder/(variant+'.dxf'))
for name,draw in (('valid.pdf',True),('blank.pdf',False)):
 w=PdfWriter();p=w.add_blank_page(width=792,height=612)
 if draw:
  stream=DecodedStreamObject();stream.set_data(b'0 0 m 10 10 l S\n');p[NameObject('/Contents')]=w._add_object(stream)
 w.write(folder/name)
(folder/'header-only.pdf').write_bytes(b'%PDF-1.7\n')
(folder/'header-only.dxf').write_bytes(b'0\nSECTION\n')
'''

class CADArtifactValidationTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.temp=tempfile.TemporaryDirectory(prefix='archjia-cad-validation-');cls.folder=Path(cls.temp.name)
  child=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B','-X','utf8','-c',FIXTURES,str(ROOT/'runtime/interop-site'),str(cls.folder)],capture_output=True,timeout=45)
  if child.returncode:raise RuntimeError(child.stderr.decode('utf-8',errors='replace'))
 @classmethod
 def tearDownClass(cls):cls.temp.cleanup()
 def inspect(self,name='good.dxf',pdf='valid.pdf'):
  return job.inspect_artifacts(self.folder/'input.dxf',self.folder/name,self.folder/pdf if pdf else None)
 def test_real_library_readback_and_dimension_ignore_stale_native_cache(self):
  before=set(sys.modules);result=self.inspect();self.assertTrue(result['ok'],result)
  self.assertTrue(result['source_comparison']['all_modelspace_geometry_checked']);self.assertEqual(result['readback']['geometry_checked_count'],7)
  self.assertEqual(result['readback']['dimensions'][0]['geometric_measurement'],1000)
  self.assertEqual(result['readback']['dimensions'][0]['cached_actual_measurement'],-1)
  self.assertEqual(result['pdf']['page_count'],1);self.assertEqual(result['pdf']['pages'][0]['painting_operation_count'],1)
  self.assertFalse(result['pdf']['visual_layout_verified'])
  self.assertFalse({'ezdxf','pypdf'} & (set(sys.modules)-before),'Optional dependency imports leaked into the broker interpreter')
 def test_lost_geometry_units_and_moved_coordinates_are_refused(self):
  for variant,key in (('lost','entity_types_equal'),('units','units_equal'),('moved','checked_geometry_equal')):
   with self.subTest(variant=variant):
    result=self.inspect(variant+'.dxf');self.assertFalse(result['ok'],result);self.assertFalse(result['source_comparison'][key])
 def test_blank_pdf_and_header_only_artifacts_are_refused(self):
  self.assertFalse(self.inspect(pdf='blank.pdf')['ok'])
  self.assertFalse(self.inspect(pdf='header-only.pdf')['ok'])
  self.assertFalse(self.inspect('header-only.dxf')['ok'])
 def test_unsupported_geometry_is_explicit_not_claimed_verified(self):
  source=self.folder/'unsupported.dxf';result=job.inspect_artifacts(source,source)
  self.assertTrue(result['ok'],result);self.assertEqual(result['readback']['geometry_unchecked_types'],{'POINT':1})
  self.assertFalse(result['source_comparison']['all_modelspace_geometry_checked'])
 def test_dwg_source_does_not_claim_geometry_equivalence(self):
  source=self.folder/'source.dwg';source.write_bytes(b'AC1032')
  result=job.inspect_artifacts(source,self.folder/'good.dxf');self.assertTrue(result['ok'],result)
  self.assertFalse(result['source_comparison']['available']);self.assertIsNone(result['source'])
 def test_bad_source_is_refused_before_native_engine_launch(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);source=root/'bad.dxf';source.write_bytes(b'not DXF');prepared=job.prepare(source,root)
   with mock.patch.object(job,'verify_executable') as verify,mock.patch.object(job.subprocess,'Popen') as launch:
    # The real validator uses subprocess.run; do not replace its internal Popen.
    with mock.patch.object(job,'inspect_artifacts',return_value={'ok':False,'error':'malformed DXF'}):
     with self.assertRaisesRegex(ValueError,'before execution'):job.run(prepared['manifest_path'],prepared['sha256'],'unused',True,root=root)
    verify.assert_not_called();launch.assert_not_called()
 def test_exit_zero_and_file_headers_do_not_override_failed_semantic_validation(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);prepared=job.prepare(self.folder/'input.dxf',root);folder=Path(prepared['manifest_path']).parent
   def launch(*args,**kwargs):
    (folder/'model.dwg').write_bytes(b'AC1032test');shutil.copyfile(self.folder/'moved.dxf',folder/'readback.dxf');shutil.copyfile(self.folder/'valid.pdf',folder/'sheet.pdf')
    return mock.Mock(pid=123,wait=mock.Mock(return_value=0))
   # Preserve real validator child execution by wrapping Popen only for the native engine.
   original=job.subprocess.Popen
   def dispatch(args,*more,**kwargs):return launch(args,*more,**kwargs) if args[0]=='private-native-engine' else original(args,*more,**kwargs)
   with mock.patch.object(job,'verify_executable',return_value={'path':'private-native-engine'}),mock.patch.object(job.subprocess,'Popen',side_effect=dispatch):
    result=job.run(prepared['manifest_path'],prepared['sha256'],'unused',True,root=root)
   self.assertFalse(result['ok']);self.assertFalse(result['validation']['source_comparison']['checked_geometry_equal'])
   self.assertTrue((folder/'result.json').is_file());self.assertTrue((folder/'validation.json').is_file());self.assertTrue(result['source_unchanged'])
   with self.assertRaisesRegex(ValueError,'output already exists'):job.run(prepared['manifest_path'],prepared['sha256'],'unused',True,root=root)

if __name__=='__main__':unittest.main()
