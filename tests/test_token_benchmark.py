import os,unittest,sys,json,tempfile,copy
from pathlib import Path
from types import SimpleNamespace
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'scripts')]
from unittest import mock
import token_benchmark as b
class TokenBenchmarkTests(unittest.TestCase):
 def fixture(self,directory):
  root=Path(directory);(root/'examples').mkdir()
  request={'model_id':'token-base','width_mm':10000,'depth_mm':12000,'corridor_width_mm':1200,'rooms':[{'id':'room-'+str(i),'min_area_m2':12,'min_width_mm':2000,'min_depth_mm':2200} for i in range(4)]}
  (root/'examples/layout-request.json').write_text(json.dumps(request),encoding='utf-8')
  names=['archjia_layout_generate','archjia_discover_tools','archjia_describe_tools','archjia_inspect_host','archjia_execute_tool','archjia_delete_objects']
  catalog=[{'name':name,'description':'synthetic schema','inputSchema':{'type':'object','properties':{}}} for name in names]
  def call(name,args):
   if name=='archjia_execute_tool':name,args=args['tool_name'],args['arguments']
   if name!='archjia_layout_generate':raise AssertionError('Unexpected broker call: '+name)
   from extensions import layout
   return layout.generate(json.loads(Path(args['request_path']).read_text(encoding='utf-8')))
  broker=SimpleNamespace(CATALOG=catalog,GATEWAY_NAMES=set(names[1:5]),call=mock.Mock(side_effect=call))
  return root,broker
 def api_response(self,payload,invalid_task=False,model='benchmark-resolved-1'):
  history=payload['input'];last=history[-1]
  if last.get('type')=='function_call_output':return {'id':'simulated-final','model':model,'status':'completed','usage':{'input_tokens':20,'output_tokens':5,'total_tokens':25},'output':[]}
  fixture=history[0]['content'].split('owned JSON request: ',1)[1].split('. Use only ',1)[0]
  names={t['name'] for t in payload['tools']};name='archjia_layout_generate' if 'archjia_layout_generate' in names else 'archjia_execute_tool'
  args={'request_path':fixture} if name=='archjia_layout_generate' else {'tool_name':'archjia_layout_generate','arguments':{'request_path':fixture}}
  if invalid_task:name='archjia_delete_objects';args={'confirmed':True}
  return {'id':'simulated-tools','model':model,'status':'completed','usage':{'input_tokens':100 if len(names)>4 else 25,'output_tokens':10,'total_tokens':110 if len(names)>4 else 35},'output':[{'type':'function_call','call_id':'mock-call','name':name,'arguments':json.dumps(args)}]}
 def test_mocked_complete_usage_business_validation_and_profile_comparison(self):
  with tempfile.TemporaryDirectory() as folder:
   root,broker=self.fixture(folder)
   with mock.patch.object(b,'ROOT',root),mock.patch.object(b,'broker_module',return_value=broker),mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-test-key'},clear=True),mock.patch.object(b,'request',side_effect=self.api_response) as send:
    result=b.run('benchmark-model',True)
   self.assertTrue(result['ok'],result);self.assertEqual(send.call_count,12);self.assertEqual(broker.call.call_count,6);self.assertEqual(len(result['runs']),6);self.assertTrue(all(r['success'] for r in result['runs']));self.assertEqual(result['model_observed'],'benchmark-resolved-1')
   self.assertEqual(result['totals']['all']['total_tokens'],405);self.assertEqual(result['totals']['discovery']['total_tokens'],180)
   # Simulated responses prove control flow only, never provider billing usage.
   self.assertTrue(all(row['calls'][0]['response_id']=='simulated-tools' for row in result['runs']))
 def test_mock_timeout_is_unknown_and_never_replayed_or_leaks_key(self):
  with tempfile.TemporaryDirectory() as folder:
   root,broker=self.fixture(folder);secret='mock-secret-that-must-not-leak'
   with mock.patch.object(b,'ROOT',root),mock.patch.object(b,'broker_module',return_value=broker),mock.patch.dict(os.environ,{'OPENAI_API_KEY':secret},clear=True),mock.patch.object(b,'request',side_effect=TimeoutError('invalid Bearer '+secret)) as send:
    result=b.run('benchmark-model',True)
   self.assertEqual(send.call_count,1);broker.call.assert_not_called();self.assertEqual(result['state'],'FAILED_OR_OUTCOME_UNKNOWN');self.assertFalse(result['real_usage_benchmark_passed']);self.assertNotIn(secret,json.dumps(result));self.assertIn('[REDACTED]',result['error']);self.assertEqual(result['runs'][0]['calls'][0]['state'],'SUBMITTED_OUTCOME_PENDING')
 def test_forbidden_native_function_never_reaches_broker(self):
  with tempfile.TemporaryDirectory() as folder:
   root,broker=self.fixture(folder)
   with mock.patch.object(b,'ROOT',root),mock.patch.object(b,'broker_module',return_value=broker),mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-key'},clear=True),mock.patch.object(b,'request',side_effect=lambda p:self.api_response(p,True)):
    result=b.run('benchmark-model',True)
   broker.call.assert_not_called();self.assertFalse(result['ok']);self.assertEqual(result['state'],'TASK_FAILURE');self.assertFalse(result['real_usage_benchmark_passed'])
 def test_nonempty_fake_candidate_cannot_claim_task_success(self):
  with tempfile.TemporaryDirectory() as folder:
   root,broker=self.fixture(folder);broker.call.side_effect=None;broker.call.return_value={'ok':True,'candidates':[{'fake':'geometry'}]}
   with mock.patch.object(b,'ROOT',root),mock.patch.object(b,'broker_module',return_value=broker),mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-key'},clear=True),mock.patch.object(b,'request',side_effect=self.api_response):result=b.run('benchmark-model',True)
   self.assertFalse(result['ok']);self.assertFalse(result['real_usage_benchmark_passed']);self.assertTrue(all(not r['success'] for r in result['runs']))
 def test_changed_resolved_model_rejects_comparison(self):
  with tempfile.TemporaryDirectory() as folder:
   root,broker=self.fixture(folder);count=[0]
   def response(payload):
    count[0]+=1;return self.api_response(payload,model='model-A' if count[0]<4 else 'model-B')
   with mock.patch.object(b,'ROOT',root),mock.patch.object(b,'broker_module',return_value=broker),mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-key'},clear=True),mock.patch.object(b,'request',side_effect=response):result=b.run('benchmark-model',True)
   self.assertFalse(result['ok']);self.assertIn('Resolved model changed',result['error']);self.assertFalse(result['real_usage_benchmark_passed'])
 def test_run_requires_intent_before_any_request(self):
  with mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-key'},clear=True),mock.patch.object(b,'request') as send:
   with self.assertRaises(ValueError):b.run('benchmark-model')
  send.assert_not_called()
 def test_inconsistent_usage_stops_before_tools_and_is_not_replayed(self):
  with tempfile.TemporaryDirectory() as folder:
   root,broker=self.fixture(folder)
   def response(payload):
    value=self.api_response(payload);value['usage']['total_tokens']+=1;return value
   with mock.patch.object(b,'ROOT',root),mock.patch.object(b,'broker_module',return_value=broker),mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-key'},clear=True),mock.patch.object(b,'request',side_effect=response) as send:result=b.run('benchmark-model',True)
   self.assertFalse(result['ok']);self.assertFalse(result['real_usage_benchmark_passed']);self.assertEqual(send.call_count,1);broker.call.assert_not_called()
 def test_http_timeout_closes_one_connection_without_retry(self):
  connection=mock.Mock();connection.getresponse.side_effect=TimeoutError('simulated lost response')
  with mock.patch.dict(os.environ,{'OPENAI_API_KEY':'synthetic-key'},clear=True),mock.patch.object(b.http.client,'HTTPSConnection',return_value=connection) as factory:
   with self.assertRaises(TimeoutError):b.request({'model':'synthetic-model'})
  self.assertEqual(factory.call_count,1);self.assertEqual(connection.request.call_count,1);connection.close.assert_called_once()
 def test_no_credentials_means_no_network_or_usage_claim(self):
  with mock.patch.dict(os.environ,{},clear=True),mock.patch.object(b,'request') as send:
   r=b.run();self.assertFalse(r['ok']);self.assertEqual(r['state'],'MISSING_CONFIG');self.assertFalse(r['real_usage_benchmark_passed']);self.assertEqual(r['network_requests'],0);send.assert_not_called()
 def test_usage_requires_actual_integer_totals(self):
  self.assertEqual(b.usage({'usage':{'input_tokens':10,'output_tokens':2,'total_tokens':12}})['total_tokens'],12)
  for value in ({},{'input_tokens':True,'output_tokens':1,'total_tokens':2},{'input_tokens':10,'output_tokens':2,'total_tokens':10}):
   with self.assertRaises(ValueError):b.usage({'usage':value})
if __name__=='__main__':unittest.main()
