"""Contract and failure tests for native plan jobs; no host software needed."""
import copy
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import plans


def sample_plan():
    plan=plans.template('Office <A>')
    plan['entities']=[{'id':'outline','type':'polyline','points_mm':[[0,0],[4000,0],[4000,3000],[0,3000]],'closed':True,'layer':'AJ-WALL'},
                      {'id':'label','type':'text','position_mm':[500,500],'text':'Room <A> & B','height_mm':180}]
    plan['notes']=['Concept']
    return plan


def cube_snapshot():
    a,b,c,d=[0,0,0],[4000,0,0],[4000,3000,0],[0,3000,0]
    e,f,g,h=[0,0,3000],[4000,0,3000],[4000,3000,3000],[0,3000,3000]
    return {'schema_version':plans.SNAPSHOT_SCHEMA,'units':'mm','process_id':8123,
            'document_key':'doc-key','path':'example.skp',
            'faces':[{'outer_mm':loop,'holes_mm':[],'source_id':str(i)} for i,loop in enumerate([[a,b,c,d],[e,f,g,h],[a,b,f,e],[b,c,g,f],[c,d,h,g],[d,a,e,h]])],
            'edges':[{'start_mm':a,'end_mm':b,'source_id':'edge-1'}, {'start_mm':a,'end_mm':e,'source_id':'edge-2'}]}


class FakeNative:
    def __init__(self):
        self.snapshot=cube_snapshot();self.calls=[];self.draw_fail=False;self.bad_receipt=False
        self.missing=False;self.changed_doc=False;self.bad_pdf=False;self.unavailable=False

    def __call__(self,app,method,params):
        self.calls.append((app,method,copy.deepcopy(params)))
        if self.unavailable:raise plans.PlanError('HOST_UNAVAILABLE','Test host unavailable')
        if app=='sketchup' and method=='extract_model':return {'ok':True,'result':copy.deepcopy(self.snapshot)}
        if method=='get_document_info':return {'ok':True,'result':{'process_id':8123,'document_key':'doc-key','path':'test.dwg'}}
        if method=='draw_plan':
            if self.draw_fail:raise plans.PlanError('EXECUTION_UNCERTAIN','No replay')
            if params.get('save_as'):Path(params['save_as']).write_bytes(b'AC1032 drawing')
            return {'ok':True,'result':{'completed':not self.bad_receipt,'process_id':8123,'document_key':'dwg-key',
                    'path':params.get('save_as',''),'plan_sha256':params['plan_sha256'],
                    'created_ids':[format(i+100,'X') for i in range(len(params['plan']['entities']))]}}
        if method=='verify_plan':return {'ok':True,'result':{'verified':True,'geometry_verified':True,'process_id':8123,
                'document_key':'other' if self.changed_doc else 'dwg-key','missing_ids':['1A'] if self.missing else [],
                'plan_sha256':params['plan_sha256']}}
        if method=='export_pdf':
            Path(params['output_path']).write_bytes(b'bad' if self.bad_pdf else b'%PDF-1.7\n%%EOF')
            return {'ok':True,'result':{'completed':True}}
        if method=='sync_dimensions':raise plans.PlanError('DIMENSION_SYNC_REVIEW_REQUIRED','Review native dimension semantics')
        if method=='export_context':return {'ok':True,'result':{'layers':['0'],'entity_count':2}}
        raise AssertionError((app,method,params))


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.native=FakeNative();self.context={'root':self.root,'native_call':self.native}
        self.plan=sample_plan();self.plan_path=self.root/'plan.json';plans._write(self.plan_path,self.plan)

    def tearDown(self):self.temp.cleanup()

    def call(self,name,**params):return plans.call(name,params,self.context)

    def test_catalog(self):
        self.assertEqual(22,len(plans.PLAN_TOOLS))
        self.assertEqual(22,len(set(plans.PLAN_TOOLS)))
        self.assertTrue(plans.handles('link_get_contract'))
        self.assertFalse(plans.handles('cad_run_command'))

    def test_manual_plan_ready(self):
        result=plans.validate(self.plan)
        self.assertTrue(result['ready_to_draw']);self.assertEqual(64,len(result['plan_sha256']))

    def test_image_template_unready(self):
        result=plans.validate(plans.template(source_image='image.png'))
        self.assertIn('IMAGE_SCALE_UNCONFIRMED',result['issues']);self.assertIn('NO_DRAWABLE_GEOMETRY',result['issues'])

    def test_image_scale_explicit(self):
        self.plan['source']={'kind':'image','dimensions_confirmed':True,'mm_per_pixel':5}
        self.assertTrue(plans.validate(self.plan)['ready_to_draw'])
        self.plan['source']['dimensions_confirmed']=False
        self.assertFalse(plans.validate(self.plan)['ready_to_draw'])

    def test_legacy_schema_rejected(self):
        self.plan['schema_version']='legacy-plan/1'
        with self.assertRaisesRegex(plans.PlanError,'archjia-plan/1'):plans.validate(self.plan)

    def test_nonfinite_and_booleans_rejected(self):
        for value in (math.nan,math.inf,True):
            plan=sample_plan();plan['entities'][0]['points_mm'][0][0]=value
            with self.assertRaises(plans.PlanError):plans.validate(plan)

    def test_duplicate_id_rejected(self):
        self.plan['entities'].append(copy.deepcopy(self.plan['entities'][0]))
        with self.assertRaisesRegex(plans.PlanError,'outline'):plans.validate(self.plan)

    def test_self_intersecting_polygon_rejected(self):
        self.plan['entities'][0]['points_mm']=[[0,0],[500,500],[0,500],[500,0]]
        with self.assertRaises(plans.PlanError):plans.validate(self.plan)

    def test_unknown_entity_and_fields_rejected(self):
        for mutate in (lambda p:p['entities'][0].update(command='erase all'),lambda p:p['entities'][0].update(type='script')):
            plan=sample_plan();mutate(plan)
            with self.assertRaises(plans.PlanError):plans.validate(plan)

    def test_svg_escapes_text_and_title(self):
        svg=plans.preview(self.plan)
        self.assertIn('Room &lt;A&gt; &amp; B',svg);self.assertIn('Office &lt;A&gt;',svg)
        self.assertNotIn('Room <A>',svg)

    def test_dxf_has_real_lines_and_safe_text(self):
        self.plan['entities'][1]['text']='中文\n0\nENDSEC'
        text=plans.dxf(self.plan)
        self.assertEqual(4,text.count('\nLINE\n'));self.assertIn('\\U+4E2D',text)
        # HEADER, TABLES and ENTITIES are the three legitimate sections;
        # hostile text must not add a fourth section terminator.
        self.assertEqual(3,text.count('\n0\nENDSEC\n'))
        self.assertEqual(3,('\n'+text).count('\n0\nSECTION\n'))

    def test_wall_union_overlap_audited(self):
        self.plan['walls']=[{'id':'w1','start_mm':[0,0],'end_mm':[1000,0],'thickness_mm':200},
                            {'id':'w2','start_mm':[500,-500],'end_mm':[500,500],'thickness_mm':200}]
        result=plans.topology(self.plan)
        self.assertEqual(1,result['components']);self.assertAlmostEqual(40000,result['overlap_area_mm2'])
        compiled=plans.compile_walls(self.plan)
        self.assertEqual([],compiled['walls']);self.assertTrue(plans.validate(compiled)['ready_to_draw'])

    def test_wall_ring_retains_hole(self):
        points=[[0,0],[4000,0],[4000,3000],[0,3000]]
        self.plan['walls']=[{'id':'wall'+str(i),'start_mm':a,'end_mm':b,'thickness_mm':200} for i,(a,b) in enumerate(zip(points,points[1:]+points[:1]))]
        self.assertEqual(1,plans.topology(self.plan)['holes'])

    def test_template_does_not_overwrite(self):
        result=self.call('cad_create_image_plan_template',output_path=str(self.plan_path))
        self.assertFalse(result['ok']);self.assertEqual(self.plan,plans._read(self.plan_path))

    def test_prepare_preserves_original(self):
        result=self.call('cad_prepare_professional_plan',plan_path=str(self.plan_path),output_path='prepared.json',receipt_path='prepare-receipt.json')
        self.assertTrue(result['ok']);self.assertEqual(self.plan,plans._read(self.plan_path))

    def test_no_adapter_reports_unavailable(self):
        result=plans.call('cad_status',{}, {'root':self.root})
        self.assertFalse(result['ready']);self.assertFalse(result['hosts']['cad']['available'])

    def test_native_confirmation_required(self):
        result=self.call('cad_draw_image_plan',plan_path=str(self.plan_path))
        self.assertEqual('CONFIRMATION_REQUIRED',result['code']);self.assertEqual([],self.native.calls)

    def test_native_draw_receipt_and_readback(self):
        report=self.root/'report.json'
        result=self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        self.assertTrue(result['ok']);self.assertEqual('drawn',result['status'])
        saved=self.call('cad_verify_image_plan_render',plan_path=str(self.plan_path),report_path=str(report))
        self.assertEqual('saved_evidence_only',saved['verification']);self.assertFalse(saved['live'])
        live=self.call('cad_verify_image_plan_render',plan_path=str(self.plan_path),report_path=str(report),live=True)
        self.assertTrue(live['live']);self.assertEqual('native_handle_readback',live['verification'])

    def test_uncertain_write_leaves_review_receipt_and_blocks_replay(self):
        self.native.draw_fail=True;report=self.root/'uncertain.json'
        params={'plan_path':str(self.plan_path),'report_path':str(report),'confirmed':True}
        first=self.call('cad_draw_image_plan',**params)
        self.assertEqual('EXECUTION_UNCERTAIN',first['code'])
        self.assertEqual('native_outcome_requires_review',plans._read(report)['status'])
        second=self.call('cad_draw_image_plan',**params)
        self.assertEqual('OUTPUT_EXISTS',second['code'])
        self.assertEqual(1,sum(c[1]=='draw_plan' for c in self.native.calls))

    def test_fake_success_rejected(self):
        self.native.bad_receipt=True
        result=self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path='bad-native.json',confirmed=True)
        self.assertEqual('INVALID_NATIVE_RECEIPT',result['code'])
        self.assertEqual('native_outcome_requires_review',plans._read(self.root/'bad-native.json')['status'])

    def test_changed_plan_blocks_verification(self):
        report=self.root/'report.json'
        self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        self.plan['title']='changed';plans._write(self.plan_path,self.plan,replace=True)
        result=self.call('cad_verify_image_plan_render',plan_path=str(self.plan_path),report_path=str(report),live=True)
        self.assertEqual('PLAN_CHANGED',result['code'])

    def test_changed_receipt_blocks_verification(self):
        report=self.root/'report.json'
        self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        saved=plans._read(report);saved['native']['created_ids'].append('bad');plans._write(report,saved,replace=True)
        result=self.call('cad_verify_image_plan_render',plan_path=str(self.plan_path),report_path=str(report),live=True)
        self.assertEqual('RECEIPT_CHANGED',result['code'])

    def test_missing_native_handle_or_wrong_document_blocks(self):
        report=self.root/'report.json'
        self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        for attr in ('missing','changed_doc'):
            setattr(self.native,attr,True)
            result=self.call('cad_verify_image_plan_render',plan_path=str(self.plan_path),report_path=str(report),live=True)
            self.assertEqual('LIVE_VERIFICATION_FAILED',result['code']);setattr(self.native,attr,False)

    def test_pdf_requires_native_valid_file(self):
        report=self.root/'report.json'
        self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        self.native.bad_pdf=True
        result=self.call('cad_export_pdf_proof',plan_path=str(self.plan_path),report_path=str(report),output_path='bad.pdf',confirmed=True)
        self.assertEqual('PDF_NOT_VERIFIED',result['code'])

    def test_plan_cube_cut(self):
        plan=plans.project(cube_snapshot(),{'view':'plan','cut_height_mm':1200},'snapshot.json')
        self.assertEqual(4,len(plan['entities']));self.assertTrue(plans.validate(plan)['ready_to_draw'])
        lengths=sorted(round(math.dist(e['start_mm'],e['end_mm'])) for e in plan['entities'])
        self.assertEqual([3000,3000,4000,4000],lengths)

    def test_elevation_orientation_and_base(self):
        front=plans.project(cube_snapshot(),{'view':'elevation','base_elevation_mm':1000},'s.json')
        points=[p for e in front['entities'] for p in (e['start_mm'],e['end_mm'])]
        self.assertEqual(-1000,min(p[1] for p in points));self.assertEqual(2000,max(p[1] for p in points))
        back=plans.project(cube_snapshot(),{'view':'elevation','direction':'back'},'s.json')
        self.assertTrue(any(e['end_mm'][0]<0 for e in back['entities']))

    def test_section_requires_explicit_axis_and_position(self):
        with self.assertRaises(plans.PlanError):plans.project(cube_snapshot(),{'view':'section'},'s.json')
        plan=plans.project(cube_snapshot(),{'view':'section','section_axis':'x','section_position_mm':2000},'s.json')
        self.assertEqual(4,len(plan['entities']))

    def test_face_holes_leave_real_cut_gaps(self):
        snapshot=cube_snapshot();snapshot['edges']=[]
        snapshot['faces']=[{'outer_mm':[[0,0,0],[4000,0,0],[4000,0,3000],[0,0,3000]],
            'holes_mm':[[[1000,0,500],[2000,0,500],[2000,0,2000],[1000,0,2000]]],'source_id':'wall'}]
        plan=plans.project(snapshot,{'view':'plan','cut_height_mm':1200},'s.json')
        pairs=sorted(sorted([e['start_mm'][0],e['end_mm'][0]]) for e in plan['entities'])
        self.assertEqual([[0,1000],[2000,4000]],pairs)

    def test_nonplanar_or_degenerate_snapshot_face_rejected(self):
        for outer in ([[0,0,0],[1000,0,0],[1000,1000,0],[0,1000,100]],
                      [[0,0,0],[1000,0,0],[2000,0,0]]):
            snapshot=cube_snapshot();snapshot['faces'][0]['outer_mm']=outer
            with self.assertRaises(plans.PlanError):plans._validate_snapshot(snapshot)

    def test_snapshot_hash_ignores_ui_status_but_tracks_geometry(self):
        snapshot=cube_snapshot();before=plans.snapshot_digest(snapshot)
        snapshot.update(title='renamed',modified=True,camera={'eye':[1,2,3]})
        self.assertEqual(before,plans.snapshot_digest(snapshot))
        snapshot['faces'][0]['outer_mm'][0][0]+=1
        self.assertNotEqual(before,plans.snapshot_digest(snapshot))

    def test_snapshot_hole_outside_face_rejected(self):
        snapshot=cube_snapshot();snapshot['faces'][0]['holes_mm']=[[[10000,0,0],[11000,0,0],[11000,1000,0],[10000,1000,0]]]
        with self.assertRaises(plans.PlanError):plans._validate_snapshot(snapshot)

    def prepare(self):
        extracted=self.call('link_extract_model');self.assertTrue(extracted['ok'],extracted)
        prepared=self.call('link_prepare_drawing',snapshot_path=extracted['snapshot_path'])
        self.assertTrue(prepared['ok'],prepared)
        return prepared

    def test_link_prepare_creates_real_local_artifacts(self):
        prepared=self.prepare();job=plans._read(prepared['job_path'])
        self.assertEqual('prepared',job['status']);self.assertEqual(4,len(job['files']))
        self.assertIn('<svg',Path(prepared['preview_path']).read_text(encoding='utf-8'))
        result=self.call('link_verify_job',job_path=prepared['job_path'])
        self.assertFalse(result['verified'])

    def test_link_changed_artifact_blocks_native_write(self):
        prepared=self.prepare();Path(prepared['preview_path']).write_text('changed',encoding='utf-8')
        result=self.call('link_draw_prepared',job_path=prepared['job_path'],confirmed=True)
        self.assertEqual('JOB_ARTIFACT_CHANGED',result['code']);self.assertFalse(any(c[1]=='draw_plan' for c in self.native.calls))

    def test_link_changed_live_model_blocks_native_write(self):
        prepared=self.prepare();self.native.snapshot['document_key']='new-doc'
        result=self.call('link_draw_prepared',job_path=prepared['job_path'],confirmed=True)
        self.assertEqual('SOURCE_CHANGED',result['code']);self.assertFalse(any(c[1]=='draw_plan' for c in self.native.calls))

    def test_link_completed_workflow_then_replay_blocked(self):
        prepared=self.prepare();result=self.call('link_draw_prepared',job_path=prepared['job_path'],confirmed=True)
        self.assertTrue(result['ok'],result)
        verified=self.call('link_verify_job',job_path=prepared['job_path']);self.assertTrue(verified['live'])
        again=self.call('link_draw_prepared',job_path=prepared['job_path'],confirmed=True)
        self.assertEqual('JOB_NOT_REPLAYABLE',again['code'])

    def test_link_uncertain_write_is_not_replayed(self):
        prepared=self.prepare();self.native.draw_fail=True
        first=self.call('link_draw_prepared',job_path=prepared['job_path'],confirmed=True)
        self.assertEqual('EXECUTION_UNCERTAIN',first['code'])
        again=self.call('link_draw_prepared',job_path=prepared['job_path'],confirmed=True)
        self.assertEqual('JOB_NOT_REPLAYABLE',again['code']);self.assertEqual(1,sum(c[1]=='draw_plan' for c in self.native.calls))

    def test_optional_sync_reports_host_limit(self):
        report=self.root/'report.json'
        self.call('cad_draw_image_plan',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        result=self.call('cad_sync_image_plan_dimensions',plan_path=str(self.plan_path),report_path=str(report),confirmed=True)
        self.assertEqual('DIMENSION_SYNC_REVIEW_REQUIRED',result['code'])


if __name__=='__main__':unittest.main()
