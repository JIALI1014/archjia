"""Actual library tests using only temporary IFC/IDS/DXF files."""
import json,os,socket,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def run(method,params):
    process=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B',str(ROOT/'core/interop_worker.py'),method],
        input=json.dumps(params).encode(),capture_output=True,timeout=60)
    return json.loads(process.stdout.decode('utf-8-sig'))

class InteropTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-interop-');self.path=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()

    def fixtures(self):
        script='''import sys
sys.path.insert(0,sys.argv[1]);import ifcopenshell
from ifctester import ids
from pathlib import Path
p=Path(sys.argv[2]);m=ifcopenshell.file(schema='IFC4');w=m.create_entity('IfcWall',GlobalId=ifcopenshell.guid.new(),Name='Wall A');m.write(str(p/'before.ifc'))
w.Name='Wall B';m.write(str(p/'changed.ifc'));w.Name=None;m.write(str(p/'unnamed.ifc'))
spec=ids.Specification(name='Wall names',ifcVersion=['IFC4']);spec.applicability.append(ids.Entity(name='IFCWALL'));spec.requirements.append(ids.Attribute(name='Name'))
document=ids.Ids(title='ArchJIA test');document.specifications.append(spec);document.to_xml(str(p/'requirements.ids'))
'''
        result=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B','-c',script,str(ROOT/'runtime/interop-site'),str(self.path)],capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr.decode(errors='replace'))

    def test_dxf_roundtrip_keeps_millimeters_layers_and_native_dimension(self):
        plan={'schema_version':'archjia-plan/1','units':'mm','source':{'kind':'manual','dimensions_confirmed':True},'title':'test','entities':[
            {'id':'wall-line','type':'line','start_mm':[0,0],'end_mm':[5000,0],'layer':'AJ-WALL'},
            {'id':'boundary','type':'polyline','points_mm':[[0,0],[5000,0],[5000,4000],[0,4000]],'closed':True,'layer':'AJ-BOUNDARY'},
            {'id':'label','type':'text','position_mm':[200,200],'text':'Room','height_mm':100,'layer':'AJ-TEXT'},
            {'id':'dim','type':'dimension','start_mm':[0,0],'end_mm':[5000,0],'offset_mm':-500,'precision':5,'layer':'AJ-DIM'}]}
        source=self.path/'plan.json';source.write_text(json.dumps(plan));output=self.path/'plan.dxf'
        result=run('archjia_plan_export_dxf',{'plan_path':str(source),'output_path':str(output),'confirmed':True})
        self.assertTrue(result['ok'],result);self.assertTrue(result['valid']);self.assertEqual(result['units'],4)
        self.assertEqual(result['entity_types']['DIMENSION'],1);self.assertEqual(len(result['entities']),4)
        inspect=run('archjia_dxf_inspect',{'dxf_path':str(output)})
        self.assertEqual(inspect['file_sha256'],result['file_sha256']);self.assertEqual(inspect['audit_errors'],[])
        code="import sys;sys.path.insert(0,sys.argv[1]);import ezdxf;d=ezdxf.readfile(sys.argv[2]);e=list(d.modelspace().query('DIMENSION'))[0];assert e.get_acad_dstyle(e.get_dim_style())['dimdec']==5"
        readback=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B','-c',code,str(ROOT/'runtime/interop-site'),str(output)],capture_output=True,timeout=30)
        self.assertEqual(readback.returncode,0,readback.stderr.decode(errors='replace'))
        refused=run('archjia_plan_export_dxf',{'plan_path':str(source),'output_path':str(output),'confirmed':True})
        self.assertFalse(refused['ok'])

    def test_ids_distinguishes_present_and_missing_attribute(self):
        self.fixtures();ids=str(self.path/'requirements.ids')
        good=run('archjia_ifc_validate',{'ifc_path':str(self.path/'before.ifc'),'ids_path':ids})
        bad=run('archjia_ifc_validate',{'ifc_path':str(self.path/'unnamed.ifc'),'ids_path':ids})
        self.assertTrue(good['ok'],good);self.assertTrue(good['valid'],good)
        self.assertTrue(bad['ok'],bad);self.assertFalse(bad['valid']);self.assertEqual(bad['specifications'][0]['failed_count'],1)

    def test_curve_and_hatch_roundtrip_keeps_actual_native_geometry(self):
        plan={'schema_version':'archjia-plan/1','units':'mm','source':{'kind':'manual','dimensions_confirmed':True},'entities':[
            {'id':'c','type':'circle','center_mm':[1000,2000],'radius_mm':300},
            {'id':'rotated','type':'text','position_mm':[250,300],'height_mm':100,'text':'Rotated','rotation_deg':35},
            {'id':'multiline','type':'text','position_mm':[500,500],'height_mm':200,'text':'Room\n60 m2','width_mm':2400,'rotation_deg':90},
            {'id':'a','type':'arc','center_mm':[3000,2000],'radius_mm':800,'start_angle_deg':30,'end_angle_deg':120},
            {'id':'h','type':'hatch','loops_mm':[[[0,0],[5000,0],[5000,5000],[0,5000]],[[1000,1000],[1000,2000],[2000,2000],[2000,1000]]],'pattern':'ANSI31','scale':10,'angle_deg':15}]}
        source=self.path/'curves.json';source.write_text(json.dumps(plan));output=self.path/'curves.dxf'
        result=run('archjia_plan_export_dxf',{'plan_path':str(source),'output_path':str(output),'confirmed':True})
        self.assertTrue(result['ok'],result);self.assertEqual(result['entity_types'],{'CIRCLE':1,'ARC':1,'HATCH':1,'TEXT':1,'MTEXT':1})
        code='''import sys
sys.path.insert(0,sys.argv[1]);import ezdxf
doc=ezdxf.readfile(sys.argv[2]);m=doc.modelspace()
c=list(m.query('CIRCLE'))[0];assert tuple(c.dxf.center)==(1000.,2000.,0.) and c.dxf.radius==300
a=list(m.query('ARC'))[0];assert a.dxf.start_angle==30 and a.dxf.end_angle==120 and a.dxf.radius==800
h=list(m.query('HATCH'))[0];assert h.dxf.pattern_name=='ANSI31' and len(h.paths)==2 and len(h.paths[1].vertices)==4
t=list(m.query('TEXT'))[0];assert t.dxf.rotation==35 and t.dxf.height==100
mt=list(m.query('MTEXT'))[0];assert mt.dxf.width==2400 and mt.dxf.char_height==200 and mt.dxf.rotation==90 and mt.plain_text()=='Room\\n60 m2'
'''
        check=subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B','-c',code,str(ROOT/'runtime/interop-site'),str(output)],capture_output=True,timeout=30)
        self.assertEqual(check.returncode,0,check.stderr.decode(errors='replace'))

    def test_ifc_guid_diff_records_exact_information_change(self):
        self.fixtures()
        result=run('archjia_ifc_compare',{'before_path':str(self.path/'before.ifc'),'after_path':str(self.path/'changed.ifc')})
        self.assertTrue(result['ok'],result);self.assertEqual(result['added'],[]);self.assertEqual(result['removed'],[])
        self.assertEqual(len(result['changed']),1);self.assertEqual(result['changed'][0]['after']['name'],'Wall B')
        same=run('archjia_ifc_compare',{'before_path':str(self.path/'before.ifc'),'after_path':str(self.path/'before.ifc')})
        self.assertEqual(same['changed'],[])

    def test_ids_entity_declarations_are_refused(self):
        self.fixtures();path=self.path/'bad.ids';path.write_text('<!DOCTYPE ids [<!ENTITY x SYSTEM "file:///secret">]><ids/>')
        result=run('archjia_ifc_validate',{'ifc_path':str(self.path/'before.ifc'),'ids_path':str(path)})
        self.assertFalse(result['ok']);self.assertIn('external entity',result['error'])

if __name__=='__main__':unittest.main()
