"""Behavior checks for recipient drawing, level and presentation quality helpers."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]


def helper(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/'skills'/name/'scripts'/file)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DrawingChecks(unittest.TestCase):
    def setUp(self):
        self.api=helper('archjia-cad-sheet-qa','dxf_sheet.py')
        self.engine=self.api.load_engine()
        self.temp=tempfile.TemporaryDirectory()
        self.file=Path(self.temp.name)/'case.dxf'
        self.api.sample(self.engine,self.file)

    def tearDown(self):
        self.temp.cleanup()

    def audit(self,targets=(8000,4200,900)):
        return self.api.audit(self.engine,self.file,4,targets,['A-DIMS'],5)

    def test_editable_geometry_and_dimension_measurements(self):
        result=self.audit()
        self.assertEqual(result['status'],'passed',result)
        self.assertEqual(len(result['dimensions']),5)
        before=self.file.read_bytes()
        with self.assertRaises(FileExistsError):
            self.api.sample(self.engine,self.file)
        self.assertEqual(self.file.read_bytes(),before)

    def test_unit_mismatch_and_missing_anchor_block_delivery(self):
        document=self.engine.readfile(self.file)
        document.units=6
        document.saveas(self.file)
        self.assertEqual(self.audit()['status'],'failed')
        self.assertTrue(any('INSUNITS' in x for x in self.audit()['errors']))

    def test_dimension_text_override_and_frozen_layer_need_review(self):
        document=self.engine.readfile(self.file)
        dimension=next(iter(document.modelspace().query('DIMENSION')))
        dimension.dxf.text='99999'
        document.layers.get('A-DIMS').freeze()
        document.saveas(self.file)
        result=self.audit()
        self.assertEqual(result['status'],'review')
        self.assertTrue(any('manually' in x for x in result['review']))
        self.assertTrue(any('disabled' in x for x in result['review']))

    def test_scaled_display_measurement_is_flagged(self):
        document=self.engine.readfile(self.file)
        document.dimstyles.get('AJ-1-100').dxf.dimlfac=2
        document.saveas(self.file)
        result=self.audit()
        self.assertEqual(result['status'],'review')
        self.assertTrue(any('DIMLFAC' in x for x in result['review']))


class LevelChecks(unittest.TestCase):
    def setUp(self):
        self.api=helper('archjia-revit-level-review','check_levels.py')
        self.data=json.loads((ROOT/'skills/archjia-revit-level-review/examples/three-levels.json').read_text())

    def test_same_levels_pass_and_shifted_or_missing_levels_fail(self):
        self.assertTrue(self.api.compare(self.data,2)['ok'])
        for edit in ('missing','offset','duplicate'):
            data=copy.deepcopy(self.data)
            if edit=='missing':data['observed'].pop()
            if edit=='offset':data['observed'][-1]['elevation_mm']+=4500
            if edit=='duplicate':data['observed'].append(data['observed'][0].copy())
            self.assertFalse(self.api.compare(data,2)['ok'])

    def test_bool_ids_nonfinite_and_negative_tolerance_are_invalid(self):
        for value in (True,0,-1,'wrong'):
            data=copy.deepcopy(self.data)
            data['observed'][0]['element_id']=value
            with self.assertRaises(ValueError):
                self.api.compare(data,2)
        with self.assertRaises(ValueError):
            self.api.compare(self.data,-1)


class FigureChecks(unittest.TestCase):
    def test_actual_picture_width_crop_and_embedded_dependency(self):
        sys.path.insert(0,str(ROOT/'runtime/interop-site'))
        from PIL import Image
        from scripts import presentation_workflow as workflow
        api=helper('archjia-ppt-delivery','figure_check.py')
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            template=workflow.template(base/'input',True,ROOT)
            spec=Path(template['spec_path'])
            # Build the maintained public deck through its normal file entry.
            built=workflow.build(spec,base/'output',True,ROOT)
            self.assertTrue(built['ok'],built)
            deck=next((base/'output').rglob('*.pptx'))
            result=api.analyze(deck,set())
            self.assertNotEqual(result['status'],'error',result)
            self.assertTrue(result['pictures'])
            # Preserve the OOXML geometry while degrading the source raster.
            with zipfile.ZipFile(deck) as source:
                data={i.filename:source.read(i) for i in source.infolist()}
            target=next(p['part'] for p in result['pictures'] if p['native_pixels'])
            from io import BytesIO
            small=BytesIO()
            Image.new('RGB',(12,12),'white').save(small,format='PNG')
            data[target]=small.getvalue()
            changed=base/'degraded.pptx'
            with zipfile.ZipFile(changed,'w') as output:
                for name,content in data.items():output.writestr(name,content)
            report=api.analyze(changed,set(range(1,result['slide_count']+1)))
            self.assertTrue(any(x['code']=='drawing_upscaled_at_target_width' for x in report['findings']))


class CirculationChecks(unittest.TestCase):
    def test_native_editable_objects_and_existing_output_preserved(self):
        skill=ROOT/'skills/archjia-circulation-diagrams'
        with tempfile.TemporaryDirectory() as temp:
            output=Path(temp)/'flow'
            command=[str(ROOT/'runtime/node/node.exe'),str(skill/'build.cjs'),str(skill/'example.json'),str(output)]
            first=subprocess.run(command,capture_output=True)
            self.assertEqual(first.returncode,0,first.stderr)
            before=(output/'diagram.pptx').read_bytes()
            with zipfile.ZipFile(output/'diagram.pptx') as archive:
                doc=ET.fromstring(archive.read('ppt/slides/slide1.xml'))
                self.assertGreaterEqual(len(doc.findall('.//{*}sp')),10)
                self.assertEqual(len(doc.findall('.//{*}pic')),0)
            again=subprocess.run(command,capture_output=True)
            self.assertNotEqual(again.returncode,0)
            self.assertEqual((output/'diagram.pptx').read_bytes(),before)


if __name__=='__main__':
    unittest.main()
