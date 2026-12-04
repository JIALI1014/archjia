"""Existing-document link targeting and failure boundaries, without a CAD host."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from core import plans
from test_native_plans import FakeNative,sample_plan


class CurrentCadNative(FakeNative):
    def __init__(self):
        super().__init__()
        self.identity={'process_id':8123,'document_key':'a'*64,'path':'existing.dwg',
                       'units':4,'read_only':False,'mutation_ready':True}
        self.return_wrong_target=False
    def __call__(self,app,method,params):
        if app=='cad' and method=='get_document_info':
            self.calls.append((app,method,copy.deepcopy(params)))
            return {'ok':True,'result':copy.deepcopy(self.identity)}
        result=super().__call__(app,method,params)
        if app=='cad' and method=='draw_plan' and params.get('use_active_document'):
            result['result']['process_id']=self.identity['process_id']
            if self.return_wrong_target:
                result['result']['document_key']='c'*64
            elif params.get('save_as'):
                self.identity.update(document_key='b'*64,path=params['save_as'])
                result['result'].update(document_key=self.identity['document_key'],path=self.identity['path'])
            else:
                result['result'].update(document_key=self.identity['document_key'],path=self.identity['path'])
        elif app=='cad' and method=='verify_plan':
            result['result']['document_key']=self.identity['document_key']
        return result


class CurrentCadLinkTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.native=CurrentCadNative()
        self.context={'root':self.root,'native_call':self.native}
    def tearDown(self):self.temp.cleanup()
    def call(self,name,**params):return plans.call(name,params,self.context)
    def prepare(self,annotated=False):
        extracted=self.call('link_extract_model')
        prepared=self.call('link_prepare_drawing',snapshot_path=extracted['snapshot_path'],drawing_mode='annotated' if annotated else 'basic')
        self.assertTrue(prepared['ok'],prepared)
        return prepared
    def draws(self):return [params for app,method,params in self.native.calls if method=='draw_plan']
    def test_existing_target_is_bound_and_not_implicitly_saved(self):
        job=self.prepare()
        before=copy.deepcopy(self.native.identity)
        result=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True)
        self.assertTrue(result['ok'],result)
        args=self.draws()[0]
        self.assertTrue(args['use_active_document'])
        self.assertNotIn('save_as',args)
        self.assertEqual(args['expected_document_key'],before['document_key'])
        self.assertEqual(args['expected_process_id'],before['process_id'])
        self.assertEqual(before,self.native.identity)
        self.assertFalse((Path(job['job_path']).parent/'drawing.dwg').exists())
        self.assertTrue(Path(result['pdf_path']).is_file())
    def test_explicit_save_can_change_path_without_new_document(self):
        job=self.prepare()
        result=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,save_dwg=True,confirmed=True)
        self.assertTrue(result['ok'],result)
        args=self.draws()[0]
        self.assertTrue(args['use_active_document'])
        self.assertEqual(args['expected_document_key'],'a'*64)
        self.assertEqual(Path(args['save_as']).name,'drawing.dwg')
        self.assertEqual(self.native.identity['document_key'],'b'*64)
        self.assertEqual(self.native.identity['path'],args['save_as'])
    def test_default_new_document_route_remains_compatible(self):
        self.native=FakeNative();self.context['native_call']=self.native
        job=self.prepare()
        result=self.call('link_draw_prepared',job_path=job['job_path'],confirmed=True)
        self.assertTrue(result['ok'],result)
        self.assertFalse(self.draws()[0]['use_active_document'])
        self.assertTrue(Path(self.draws()[0]['save_as']).is_file())
    def test_current_target_has_no_unit_or_readonly_fallback(self):
        for change,code in (({'units':1},'UNITS_MISMATCH'),({'read_only':True},'CAD_DOCUMENT_NOT_WRITABLE')):
            with self.subTest(change=change):
                self.native.identity.update(units=4,read_only=False)
                self.native.identity.update(change)
                job=self.prepare()
                result=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True)
                self.assertEqual(code,result['code'],result)
                self.assertEqual(self.draws(),[])
                self.assertNotIn('set_variable',[m for a,m,p in self.native.calls])
    def test_explicit_identity_mismatch_stops_before_drawing(self):
        for fields in ({'expected_process_id':9000},{'expected_document_key':'f'*64}):
            job=self.prepare()
            result=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True,**fields)
            self.assertEqual(result['code'],'DOCUMENT_CHANGED',result)
            self.assertEqual(self.draws(),[])
    def test_changed_native_receipt_never_counts_as_current_target_success(self):
        self.native.return_wrong_target=True
        job=self.prepare()
        result=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True)
        self.assertEqual(result['code'],'INVALID_NATIVE_RECEIPT',result)
        again=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True)
        self.assertEqual(again['code'],'JOB_NOT_REPLAYABLE')
        self.assertEqual(len(self.draws()),1)
    def test_annotated_full_chain_forwards_selected_target_and_timeout(self):
        result=self.call('link_run_workflow',drawing_mode='annotated',use_active_document=True,
                         expected_process_id=8123,expected_document_key='a'*64,timeout_seconds=180,confirmed=True)
        self.assertTrue(result['ok'],result)
        self.assertTrue(self.draws()[0]['use_active_document'])
        self.assertNotIn('save_as',self.draws()[0])
        calls=[p for a,m,p in self.native.calls if a=='cad' and m in ('draw_plan','verify_plan','export_pdf')]
        self.assertEqual([p.get('timeout_seconds') for p in calls],[180.0,180,180])
    def test_uncertain_current_document_write_is_not_replayed(self):
        self.native.draw_fail=True
        job=self.prepare()
        first=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True)
        self.assertEqual(first['code'],'EXECUTION_UNCERTAIN')
        again=self.call('link_draw_prepared',job_path=job['job_path'],use_active_document=True,confirmed=True)
        self.assertEqual(again['code'],'JOB_NOT_REPLAYABLE')
        self.assertEqual(len(self.draws()),1)
    def test_selected_schemas_expose_bounded_target_options(self):
        catalog=json.loads((ROOT/'core/catalog.json').read_text(encoding='utf-8'))
        names={'archjia_link_draw_prepared','archjia_link_run_workflow','archjia_cad_draw_image_plan'}
        for tool in catalog['tools']:
            if tool['name'] not in names:continue
            props=tool['inputSchema']['properties']
            self.assertIs(props['use_active_document']['default'],False)
            self.assertEqual(props['timeout_seconds']['maximum'],3600)
            self.assertEqual(props['expected_process_id']['minimum'],1)
            self.assertIn('expected_document_key',props)


if __name__=='__main__':unittest.main()
