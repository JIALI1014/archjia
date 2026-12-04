"""C14 argument-boundary and no-dispatch compatibility acceptance, no real host."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts'),str(ROOT/'tests')]
import compat_import as compat
from core import plans
from mcp import archjia_server as broker
from test_native_plans import FakeNative,sample_plan

TITLE='archjia_cad_create_image_plan_template'
DRAW='archjia_cad_draw_image_plan'
PDF='archjia_cad_export_pdf_proof'


class CompatibilityCallContractTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-compat-c14-')
        self.folder=Path(self.temp.name)/'中文 空格';self.folder.mkdir()
        self.fake=SimpleNamespace(CATALOG=broker.CATALOG,call=mock.Mock(return_value={'ok':True,'scope':'contract double; no native execution'}))

    def tearDown(self):self.temp.cleanup()

    def call(self,name,args,**options):return compat.tool_call(name,args,broker=self.fake,**options)

    def test_title_159_160_161_ascii_and_chinese_dry_runs_validate_and_never_write(self):
        for character in ('x','图','🙂'):
            for length in (159,160,161):
                with self.subTest(character=character,length=length):
                    path=self.folder/(str(ord(character))+'-'+str(length)+'.json')
                    params={'output_path':str(path),'title':character*length};source=copy.deepcopy(params)
                    result=self.call('cad_create_image_plan_template',params,dry_run=True)
                    self.assertEqual(result['ok'],length<=160)
                    self.assertEqual(result['arguments_validated'],length<=160)
                    self.assertFalse(result['execution_submitted']);self.assertFalse(path.exists())
                    self.assertEqual(params,source);self.assertEqual(result['source_arguments_sha256'],compat._json_digest(params))
                    if length==161:
                        self.assertEqual(result['code'],'TITLE_MIGRATION_REQUIRED')
                        self.assertFalse(result['migration_review']['automatic_truncation'])
                        self.assertEqual(result['migration_review']['source_characters'],161)
        self.fake.call.assert_not_called()

    def test_title_over_limit_real_invocation_is_blocked_before_broker(self):
        result=self.call(TITLE,{'output_path':str(self.folder/'never.json'),'title':'图'*161})
        self.assertFalse(result['ok']);self.assertEqual(result['code'],'TITLE_MIGRATION_REQUIRED')
        self.fake.call.assert_not_called();self.assertEqual(list(self.folder.iterdir()),[])

    def test_explicit_title_override_is_reviewed_and_source_never_mutated(self):
        params={'output_path':str(self.folder/'reviewed.json'),'title':'图'*161};before=copy.deepcopy(params)
        result=self.call(TITLE,params,title_override='自审后的完整标题')
        self.assertTrue(result['ok']);self.fake.call.assert_called_once()
        self.assertEqual(self.fake.call.call_args.args[1]['title'],'自审后的完整标题')
        review=result['compatibility_review'];self.assertTrue(review['arguments_validated'])
        self.assertNotEqual(review['source_arguments_sha256'],review['effective_arguments_sha256'])
        self.assertEqual(review['argument_changes'][0]['source_characters'],161)
        self.assertEqual(params,before)
        invalid=self.call(TITLE,params,dry_run=True,title_override='图'*161)
        self.assertFalse(invalid['ok']);self.assertEqual(self.fake.call.call_count,1)

    def test_confirmed_missing_false_true_matrix_in_both_tools(self):
        for name in (DRAW,PDF):
            for grant in ('missing',False,True):
                for dry_run in (False,True):
                    with self.subTest(tool=name,grant=grant,dry_run=dry_run):
                        self.fake.call.reset_mock()
                        params={'plan_path':str(self.folder/'unopened plan.json')}
                        if name==PDF:params.update(report_path='unopened receipt.json',output_path=str(self.folder/'never.pdf'))
                        if grant!='missing':params['confirmed']=grant
                        before=copy.deepcopy(params)
                        result=self.call(name,params,dry_run=dry_run)
                        self.assertEqual(result['ok'],grant is True)
                        self.assertEqual(params,before)
                        self.assertEqual(self.fake.call.call_count,int(grant is True and not dry_run))
                        if grant is not True:
                            self.assertEqual(result['code'],'CONFIRMATION_REQUIRED')
                            self.assertFalse(result['execution_submitted'])
                        elif dry_run:
                            self.assertTrue(result['arguments_validated']);self.assertFalse(result['execution_submitted'])
                        else:self.assertIs(self.fake.call.call_args.args[1]['confirmed'],True)
        self.assertEqual(list(self.folder.iterdir()),[])

    def test_numeric_truthy_values_do_not_grant_confirmation(self):
        for value in (1,0,'true',None,[],{}):
            with self.subTest(value=value):
                result=self.call(DRAW,{'plan_path':'not-opened.json','confirmed':value})
                self.assertFalse(result['ok']);self.assertEqual(result['code'],'CONFIRMATION_REQUIRED')
        self.fake.call.assert_not_called()

    def test_explicit_flag_adds_grant_only_for_this_call_and_refuses_conflict(self):
        params={'plan_path':'not-opened.json'}
        reviewed=self.call(DRAW,params,confirmed=True,dry_run=True)
        self.assertTrue(reviewed['ok']);self.assertNotIn('confirmed',params)
        self.assertEqual(reviewed['argument_changes'][0]['field'],'confirmed')
        self.assertEqual(reviewed['argument_changes'][0]['value'],True)
        self.fake.call.assert_not_called()
        subsequent=self.call(DRAW,params)
        self.assertEqual(subsequent['code'],'CONFIRMATION_REQUIRED');self.fake.call.assert_not_called()
        for value in (False,1,None):
            conflict=self.call(DRAW,dict(params,confirmed=value),confirmed=True)
            self.assertEqual(conflict['code'],'CONFLICTING_CONFIRMATION')
        self.fake.call.assert_not_called()

    def test_dry_run_rejects_missing_unknown_and_wrongly_typed_fields(self):
        for params in ({},{'output_path':5},{'output_path':'new.json','unknown':True},{'output_path':'new.json','title':[]},{'output_path':'new.json','confirmed':True}):
            with self.subTest(params=params):
                result=self.call(TITLE,params,dry_run=True)
                self.assertFalse(result['ok']);self.assertEqual(result['code'],'ARGUMENT_VALIDATION_FAILED')
        self.fake.call.assert_not_called();self.assertEqual(list(self.folder.iterdir()),[])

    def test_gateway_dry_run_also_validates_real_target_schema(self):
        for target,args in ((DRAW,{'plan_path':'no.json'}),(TITLE,{'output_path':[]}),('unknown',{}),('archjia_execute_tool',{})):
            result=self.call('archjia_execute_tool',{'tool_name':target,'arguments':args},dry_run=True)
            self.assertFalse(result['ok']);self.assertEqual(result['code'],'ARGUMENT_VALIDATION_FAILED')
        result=self.call('archjia_execute_tool',{'tool_name':TITLE,'arguments':{'output_path':'not-created.json'}},dry_run=True)
        self.assertTrue(result['ok']);self.assertEqual(result['gateway_target_validated'],TITLE)
        self.fake.call.assert_not_called()

    def test_unknown_tool_and_title_override_on_other_tool_never_dispatch(self):
        with self.assertRaises(ValueError):self.call('missing_tool',{})
        result=self.call(DRAW,{'plan_path':'no.json','confirmed':True},title_override='ignored')
        self.assertEqual(result['code'],'TITLE_OVERRIDE_UNSUPPORTED');self.fake.call.assert_not_called()

    def test_duplicate_json_confirmation_and_nonfinite_json_are_refused(self):
        path=self.folder/'params.json'
        for source in ('{"confirmed":false,"confirmed":true}','{"nested":{"x":1,"x":2}}','{"value":NaN}'):
            path.write_text(source,encoding='utf-8')
            with self.assertRaises(ValueError):compat.read(path)
        self.fake.call.assert_not_called()

    def test_unknown_execution_outcome_is_not_retried(self):
        self.fake.call.side_effect=RuntimeError('EXECUTION_UNCERTAIN')
        with self.assertRaisesRegex(RuntimeError,'EXECUTION_UNCERTAIN'):
            self.call(DRAW,{'plan_path':'plan.json','confirmed':True})
        self.fake.call.assert_called_once()

    def test_actual_offline_template_alias_and_canonical_outputs_are_equal(self):
        paths=[self.folder/'正常调用.json',self.folder/'兼容 调用.json'];params={'title':'甲工作室 · 一层 平面图','source_image':'F:/中文 空格/原图.png'}
        with mock.patch.object(broker,'ROOT',self.folder),mock.patch.object(broker,'native_call',side_effect=AssertionError('No native call allowed')):
            direct=broker.call(TITLE,dict(params,output_path=str(paths[0])))
            legacy='arch'+'flow'+'_cad_create_image_plan_template'
            result=compat.tool_call(legacy,dict(params,output_path=str(paths[1])),broker=broker)
        self.assertTrue(direct['ok']);self.assertTrue(result['ok'])
        self.assertEqual(paths[0].read_bytes(),paths[1].read_bytes())
        self.assertEqual(json.loads(paths[1].read_text(encoding='utf-8'))['title'],params['title'])

    def test_actual_broker_rejects_unconfirmed_alias_before_lock_or_native(self):
        with mock.patch.object(broker,'process_lock',side_effect=AssertionError('No lock/write permitted')) as lock,mock.patch.object(broker,'native_call',side_effect=AssertionError('No native call permitted')) as native:
            for name in (DRAW,PDF):
                params={'plan_path':'missing.json'}
                if name==PDF:params.update(report_path='missing-receipt.json',output_path='never.pdf')
                for grant in ('missing',False):
                    if grant!='missing':params['confirmed']=grant
                    result=compat.tool_call(name,params,broker=broker)
                    self.assertEqual(result['code'],'CONFIRMATION_REQUIRED')
            lock.assert_not_called();native.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()),[])

    def test_alias_draw_and_pdf_use_same_native_arguments_with_contract_double(self):
        plan=sample_plan();source=self.folder/'plan.json';source.write_text(json.dumps(plan),encoding='utf-8')
        native=FakeNative();reports=[self.folder/'canonical.json',self.folder/'alias.json'];pdfs=[self.folder/'canonical.pdf',self.folder/'alias.pdf']
        with mock.patch.object(broker,'ROOT',self.folder),mock.patch.object(broker,'native_call',side_effect=native):
            direct=broker.call(DRAW,{'plan_path':str(source),'report_path':str(reports[0]),'confirmed':True})
            draw_args=copy.deepcopy(native.calls[-1])
            alias=compat.tool_call('cad_draw_image_plan',{'plan_path':str(source),'report_path':str(reports[1]),'confirmed':True},broker=broker)
            self.assertTrue(direct['ok']);self.assertTrue(alias['ok']);self.assertEqual(draw_args,native.calls[-1])
            direct=broker.call(PDF,{'plan_path':str(source),'report_path':str(reports[0]),'output_path':str(pdfs[0]),'confirmed':True})
            canonical=copy.deepcopy(native.calls[-2:])
            alias=compat.tool_call('cad_export_pdf_proof',{'plan_path':str(source),'report_path':str(reports[1]),'output_path':str(pdfs[1]),'confirmed':True},broker=broker)
            self.assertTrue(direct['ok']);self.assertTrue(alias['ok'])
        self.assertEqual(canonical[0],native.calls[-2])
        for value in (canonical[1],native.calls[-1]):value[2].pop('output_path')
        self.assertEqual(canonical[1],native.calls[-1]);self.assertEqual(pdfs[0].read_bytes(),pdfs[1].read_bytes())

    def test_real_cli_unicode_space_files_reject_then_explicitly_migrate_title(self):
        params=self.folder/'旧 参数.json';output=self.folder/'已审 标题.json'
        params.write_text(json.dumps({'output_path':str(output),'title':'图'*161},ensure_ascii=False),encoding='utf-8')
        original=params.read_bytes();command=[sys.executable,'-X','utf8','-B',str(ROOT/'scripts/compat_import.py'),'tool','cad_create_image_plan_template','--params',str(params)]
        refused=subprocess.run(command+['--dry-run'],capture_output=True,text=True,encoding='utf-8',timeout=20)
        self.assertEqual(refused.returncode,1,refused.stderr);self.assertEqual(json.loads(refused.stdout)['code'],'TITLE_MIGRATION_REQUIRED');self.assertFalse(output.exists())
        reviewed=subprocess.run(command+['--dry-run','--title','经明确审阅的 中文标题'],capture_output=True,text=True,encoding='utf-8',timeout=20)
        self.assertEqual(reviewed.returncode,0,reviewed.stderr);self.assertTrue(json.loads(reviewed.stdout)['arguments_validated']);self.assertFalse(output.exists())
        actual=subprocess.run(command+['--title','经明确审阅的 中文标题'],capture_output=True,text=True,encoding='utf-8',timeout=20)
        self.assertEqual(actual.returncode,0,actual.stderr);self.assertEqual(params.read_bytes(),original)
        self.assertEqual(json.loads(output.read_text(encoding='utf-8'))['title'],'经明确审阅的 中文标题')


if __name__=='__main__':unittest.main()
