import json,tempfile,unittest
from pathlib import Path
from extensions import workbench
from core.schema import validate_arguments
from core import discovery

class WorkbenchDispatchTests(unittest.TestCase):
    def test_exact_typed_parameters_exclude_arbitrary_code(self):
        tool=next(t for t in workbench.tools() if t['name']=='archjia_workbench_preview')
        base={'application':'sketchup','scope_id':'scope','confirmed':True,'changes':{'translation_mm':[1,2,3]}}
        validate_arguments(base,tool['inputSchema'])
        for value in [{'script':'erase everything'},{'scale':[1,-1,1]},{'color':'red'},{'translation_mm':[float('nan'),0,0]}]:
            with self.subTest(value=value),self.assertRaises(ValueError):validate_arguments({**base,'changes':value},tool['inputSchema'])
    def test_gateway_receipt_preserves_actual_reply_and_no_provider_call(self):
        calls=[]
        with tempfile.TemporaryDirectory() as temp:
            def native(app,method,args):
                calls.append((app,method,args));return {'ok':True,'result':{'scope_id':'frozen','selected_ids':['actual-id']}}
            result=workbench.call('archjia_workbench_freeze',{'application':'rhino','confirmed':True},{'root':Path(temp),'native_call':native})
            self.assertTrue(result['ok']);self.assertFalse(result['model_api_called_by_plugin'])
            self.assertEqual(calls,[('rhino','workbench_freeze',{'confirmed':True})])
            self.assertEqual(json.loads(Path(result['receipt_path']).read_text())['result']['selected_ids'],['actual-id'])
    def test_uncertain_call_is_never_replayed(self):
        calls=[]
        with tempfile.TemporaryDirectory() as temp:
            def native(*args):calls.append(args);raise TimeoutError('outcome unknown')
            result=workbench.call('archjia_workbench_apply',{'application':'sketchup','confirmed':True,'plan_id':'p'},{'root':Path(temp),'native_call':native})
            self.assertFalse(result['ok']);self.assertFalse(result['automatic_replay']);self.assertEqual(len(calls),1)
    def test_chinese_discovery_finds_local_edit_tools(self):
        data=discovery.discover(workbench.tools(),'SU 局部编辑')
        self.assertIn('archjia_workbench_preview',[r['name'] for r in data['results']])

if __name__=='__main__':unittest.main()
