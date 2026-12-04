"""Coordinate, paper-space and IFC issue regressions on real saved artifacts."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from core import spatial_exchange as coordinates
from core import drawing_layout
from core import ifc_coordination
from core import discovery
from extensions import interop
from scripts import live_workflow
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'runtime/interop-site'))


class CoordinateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        coordinates.example(self.base/'case',True)
        self.manifest=self.base/'case/exchange.json'
        self.data=json.loads(self.manifest.read_text())

    def tearDown(self):
        self.temp.cleanup()

    def alter(self,host,callback):
        frame=next(row for row in self.data['hosts'] if row['host']==host)
        path=self.manifest.parent/frame['observation']['path']
        data=json.loads(path.read_text())
        callback(data)
        path.write_text(json.dumps(data))
        frame['observation']['sha256']=coordinates.sha(path)
        self.manifest.write_text(json.dumps(self.data))

    def test_real_numeric_unit_and_rotated_frame_case(self):
        result=coordinates.check(self.manifest)
        self.assertTrue(result['ok'])
        self.assertEqual(len(result['hosts']),5)
        self.assertLess(max(row['max_error_mm'] for row in result['hosts']),.00001)
        self.assertFalse(result['native_execution_independently_verified'])

    def test_stale_revision_and_duplicate_native_id_are_visible(self):
        self.alter('sketchup',lambda d:d.update(revision='old'))
        result=coordinates.check(self.manifest)
        self.assertFalse(result['ok'])
        self.assertIn('STALE_OR_FOREIGN_REVISION',[r['code'] for r in result['issues']])
        self.alter('rhino',lambda d:d['elements'][0].update(native_ids=['same','same']))
        self.assertIn('NATIVE_ID_REUSED',[r['code'] for r in coordinates.check(self.manifest)['issues']])

    def test_unit_relabel_and_coordinate_drift_fail(self):
        self.data['hosts'][1]['units']='mm'
        self.manifest.write_text(json.dumps(self.data))
        result=coordinates.check(self.manifest)
        self.assertFalse(result['ok'])
        self.assertIn('ANCHOR_OFFSET',[r['code'] for r in result['issues']])

    def test_referenced_geometry_change_and_scaled_transform_block(self):
        self.data['hosts'][0]['to_project_mm'][0][0]=1000
        self.manifest.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(ValueError,'rigid transform'):
            coordinates.check(self.manifest)
        self.data['hosts'][0]['to_project_mm'][0][0]=1
        self.manifest.write_text(json.dumps(self.data))
        (self.manifest.parent/'shared-model.json').write_text('changed source')
        with self.assertRaisesRegex(ValueError,'bytes changed'):
            coordinates.check(self.manifest)

    def test_mirror_and_missing_height_control_require_review(self):
        self.data['hosts'][2]['to_project_mm'][2][2]=-1
        self.manifest.write_text(json.dumps(self.data))
        self.alter('blender',lambda d:d.update(anchors=d['anchors'][:3]))
        result=coordinates.check(self.manifest)
        codes={row['code'] for row in result['issues']}
        self.assertIn('MIRRORED_FRAME',codes)
        self.assertIn('INSUFFICIENT_CONTROL_GEOMETRY',codes)

    def test_live_gate_rejects_demo_and_wrong_source_before_native_calls(self):
        data={'revision':'other','source':self.data['source'],'hosts':{}}
        with self.assertRaises(live_workflow.WorkflowError) as caught:
            live_workflow.coordinate_review(data,self.manifest)
        self.assertEqual(caught.exception.code,'COORDINATE_SOURCE_MISMATCH')
        data['revision']='R01'
        data['hosts']={'cad':{}}
        with self.assertRaises(live_workflow.WorkflowError) as caught:
            live_workflow.coordinate_review(data,self.manifest)
        self.assertEqual(caught.exception.code,'REAL_OBSERVATIONS_REQUIRED')


class PaperSpaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.source=self.base/'source.dxf'
        spec=importlib.util.spec_from_file_location('drafting_sample',ROOT/'skills/archjia-cad-sheet-qa/scripts/dxf_sheet.py')
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.sample(module.load_engine(),self.source)

    def tearDown(self):
        self.temp.cleanup()

    def test_actual_paper_units_viewport_and_source_preservation(self):
        target=self.base/'paper.dxf'
        original=self.source.read_bytes()
        result=drawing_layout.create(self.source,target,'A3',100,[4000,2100],confirmed=True)
        self.assertTrue(result['ok'],result)
        self.assertEqual(result['viewports'][0]['scale_denominator'],100)
        self.assertTrue(result['viewports'][0]['locked'])
        self.assertEqual(result['paper_size_mm'],[420,297])
        self.assertEqual(original,self.source.read_bytes())
        with self.assertRaisesRegex(ValueError,'new DXF'):
            drawing_layout.create(self.source,target,'A3',100,[4000,2100],confirmed=True)
        import ezdxf
        doc=ezdxf.readfile(target)
        viewport=[v for v in doc.layouts.get('A3').query('VIEWPORT') if v.dxf.id!=1][0]
        viewport.dxf.flags &= ~16384
        viewport.dxf.view_height*=2
        doc.saveas(target)
        check=drawing_layout.check(target,'A3',100)
        self.assertIn('VIEWPORT_UNLOCKED',check['issues'])
        self.assertIn('VIEWPORT_SCALE_MISMATCH',check['issues'])

    def test_oversized_drawing_cannot_silently_crop(self):
        target=self.base/'blocked.dxf'
        with self.assertRaisesRegex(ValueError,'exceeds'):
            drawing_layout.create(self.source,target,'A3',1,[4000,2100],confirmed=True)
        self.assertFalse(target.exists())

    def test_selected_paper_size_is_saved_with_the_requested_scale(self):
        for name,size in drawing_layout.PAPERS.items():
            with self.subTest(paper=name):
                result=drawing_layout.create(self.source,self.base/(name+'.dxf'),name,100,
                                             [4000,2100],confirmed=True,paper_format=name)
                self.assertTrue(result['ok'],result)
                self.assertEqual(result['paper_size_mm'],list(size))
                self.assertEqual(result['viewports'][0]['scale_denominator'],100)


class LiveGateTests(unittest.TestCase):
    def setUp(self):
        import test_live_workflow as fixtures
        self.fixture=fixtures.LiveWorkflowTests()
        self.fixture.setUp()
        self.base=self.fixture.base/'coordinates'
        coordinates.example(self.base,True)
        self.path=self.base/'exchange.json'
        self.data=json.loads(self.path.read_text())
        self.data.update(source=self.fixture.data['source'],revision='H01')
        for frame in self.data['hosts']:
            path=self.base/frame['observation']['path']
            row=json.loads(path.read_text())
            row.update(revision='H01',source_sha256=self.data['source']['sha256'])
            if frame['host'] in self.fixture.data['hosts']:
                binding=self.fixture.data['hosts'][frame['host']]
                row['reader']='native-api'
                row['document']={key:binding[key] for key in ('path','process_id','document_key')}
            path.write_text(json.dumps(row))
            frame['observation']['sha256']=coordinates.sha(path)
        self.path.write_text(json.dumps(self.data))

    def tearDown(self):
        self.fixture.tearDown()

    def test_coordinate_record_is_bound_to_stage_receipts(self):
        result=live_workflow.run_step(self.fixture.path,'cad',True,self.fixture.world.client,
                                      exchange_path=self.path)
        saved=Path(result['result']['coordinate_review_path'])
        self.assertTrue(saved.is_file())
        self.assertTrue(json.loads(saved.read_text())['ok'])

    def test_foreign_native_document_blocks_before_dispatch(self):
        frame=self.data['hosts'][0]
        path=self.base/frame['observation']['path']
        observed=json.loads(path.read_text())
        observed['document']['process_id']+=1
        path.write_text(json.dumps(observed))
        frame['observation']['sha256']=coordinates.sha(path)
        self.path.write_text(json.dumps(self.data))
        with self.assertRaises(live_workflow.WorkflowError) as caught:
            live_workflow.run_step(self.fixture.path,'cad',True,self.fixture.world.client,
                                   exchange_path=self.path)
        self.assertEqual(caught.exception.code,'COORDINATE_DOCUMENT_MISMATCH')
        self.assertFalse(self.fixture.world.calls)

    def test_observation_edit_during_write_latches_uncertain_outcome(self):
        original=live_workflow.run_cad
        def edit(*args):
            result=original(*args)
            observed=self.base/self.data['hosts'][0]['observation']['path']
            observed.write_text('{}')
            return result
        with mock.patch.object(live_workflow,'run_cad',side_effect=edit):
            with self.assertRaisesRegex(ValueError,'input changed'):
                live_workflow.run_step(self.fixture.path,'cad',True,self.fixture.world.client,
                                       exchange_path=self.path)
        report=live_workflow.status(self.fixture.path)
        self.assertEqual(report['steps'][0]['status'],'outcome_requires_review')


class IfcIssueTests(unittest.TestCase):
    def setUp(self):
        import ifcopenshell
        import ifcopenshell.api
        import numpy as np
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.model=ifcopenshell.file(schema='IFC4')
        def api(operation,**kw):
            return ifcopenshell.api.run(operation,self.model,**kw)
        self.project=api('root.create_entity',ifc_class='IfcProject')
        api('unit.assign_unit',length={'is_metric':True,'raw':'MILLIMETERS'})
        self.storey=api('root.create_entity',ifc_class='IfcBuildingStorey',name='L01')
        api('aggregate.assign_object',products=[self.storey],relating_object=self.project)
        self.wall=api('root.create_entity',ifc_class='IfcWall',name='Tracked wall')
        api('spatial.assign_container',products=[self.wall],relating_structure=self.storey)
        matrix=np.eye(4);matrix[0,3]=8
        api('geometry.edit_object_placement',product=self.wall,matrix=matrix,is_si=True)
        pset=api('pset.add_pset',product=self.wall,name='Pset_ArchJIA')
        api('pset.edit_pset',pset=pset,properties={'SourceId':'wall-south','Revision':'R01'})
        self.path=self.base/'model.ifc'
        self.model.write(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_real_units_placement_and_mapped_revision(self):
        result=ifc_coordination.review(self.path,'R01',require_mapping=True)
        self.assertTrue(result['valid'],result)
        self.assertEqual(result['native_unit_to_mm'],1)
        self.assertEqual(result['elements'][0]['origin_project_mm'],[8000,0,0])

    def test_missing_guid_and_stale_mapping_are_traceable(self):
        import ifcopenshell
        missing=ifcopenshell.guid.new()
        result=ifc_coordination.review(self.path,'R02',required_guids=[missing],require_mapping=True)
        self.assertFalse(result['valid'])
        self.assertIn('REQUIRED_GUID_MISSING',result['counts_by_rule'])
        self.assertIn('REVISION_MISMATCH',result['counts_by_rule'])
        old=self.base/'old.json';old.write_text(json.dumps(result))
        newer=ifc_coordination.review(self.path,'R01',required_guids=[missing],require_mapping=True,
                                     previous_report_path=old)
        self.assertTrue(newer['comparison']['persisting_issue_ids'])
        self.assertTrue(newer['comparison']['no_longer_observed_ids'])
        self.assertTrue(newer['comparison']['resolution_review_required'])


class DiscoveryTests(unittest.TestCase):
    def test_paper_and_coordinate_tasks_find_real_entrypoints(self):
        for query,name in [('CAD 纸空间 出图比例','archjia_cad_paper_layout_check'),
                           ('坐标 数据链','archjia_coordinate_check'),
                           ('IFC 问题单','archjia_ifc_issue_review')]:
            result=discovery.discover(interop.tools(),query)
            self.assertIn(name,[r['name'] for r in result['results']])


if __name__=='__main__':
    unittest.main()
