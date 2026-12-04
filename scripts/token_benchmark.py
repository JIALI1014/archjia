"""Actual Responses API usage benchmark for synthetic offline layout tasks.

No API request occurs during preflight. Explicit model, key and run intent are
required. This measures layout task completion, never all architectural tasks.
Docs: https://developers.openai.com/api/reference/resources/responses/methods/create
"""
import argparse,hashlib,http.client,json,os,sys,time,uuid,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ENDPOINT='api.openai.com'
def encoded(v):return json.dumps(v,ensure_ascii=False,allow_nan=False).encode('utf-8')
def save(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(encoded(v)+b'\n')
def preflight(model=None):
 model=model or os.environ.get('ARCHJIA_BENCHMARK_MODEL');missing=[]
 if not os.environ.get('OPENAI_API_KEY'):missing.append('OPENAI_API_KEY')
 if not isinstance(model,str) or not model.strip():missing.append('ARCHJIA_BENCHMARK_MODEL or --model')
 return {'ok':not missing,'state':'CONFIGURED_NOT_EXECUTED' if not missing else 'MISSING_CONFIG','missing':missing,'model':model,'network_requests':0,'real_usage_benchmark_passed':False,'estimated_tokens_used':False,'cost_currency_amount':None}
def usage(response):
 if not isinstance(response,dict):raise ValueError('Provider response must be an object')
 u=response.get('usage')
 if not isinstance(u,dict) or any(type(u.get(k)) is not int or u[k]<0 for k in ('input_tokens','output_tokens','total_tokens')) or u['input_tokens']+u['output_tokens']!=u['total_tokens']:raise ValueError('Missing or inconsistent provider usage; no token saving claim')
 return u

def redact_error(error):
 value=type(error).__name__+': '+str(error)
 for key in ('OPENAI_API_KEY','SPECKLE_TOKEN','ANTHROPIC_API_KEY'):
  secret=os.environ.get(key)
  if secret:value=value.replace(secret,'[REDACTED]')
 return value

def successful_layout(answer,fixture):
 """Business success requires measured constraints, not a nonempty list label."""
 if not isinstance(answer,dict) or answer.get('ok') is not True or not isinstance(answer.get('candidates'),list) or not answer['candidates']:return False
 from extensions import layout as engine
 requested=engine.validate_request(json.loads(Path(fixture).read_text(encoding='utf-8-sig')))
 if answer.get('constraints')!=requested:return False
 try:return all(engine.validate_candidate(requested,candidate) for candidate in answer['candidates'])
 except (KeyError,TypeError,ValueError,OverflowError):return False

def geometry_digest(answer):
 rows=[{k:candidate[k] for k in ('orientation','rooms','corridor')} for candidate in answer['candidates']]
 return hashlib.sha256(encoded(rows)).hexdigest()
def request(payload):
 conn=http.client.HTTPSConnection(ENDPOINT,timeout=120)
 try:
  conn.request('POST','/v1/responses',body=encoded(payload),headers={'Authorization':'Bearer '+os.environ['OPENAI_API_KEY'],'Content-Type':'application/json'})
  response=conn.getresponse();raw=response.read(8*1024*1024+1)
  if response.status!=200:raise RuntimeError('API_HTTP_'+str(response.status))
  if len(raw)>8*1024*1024:raise ValueError('API response exceeds benchmark limit')
  value=json.loads(raw);usage(value);return value
 finally:conn.close()
def function(tool):return {'type':'function','name':tool['name'],'description':tool.get('description',''),'parameters':tool['inputSchema'],'strict':False}
def broker_module():
 sys.path.insert(0,str(ROOT/'mcp'));import archjia_server
 return archjia_server
def run(model=None,confirmed=False):
 ready=preflight(model)
 if not ready['ok']:return ready
 if confirmed is not True:raise ValueError('Explicit benchmark intent required: sends synthetic tasks to API and incurs usage')
 broker=broker_module()
 from core.task_jobs import new_job
 model=ready['model'];job=new_job(ROOT,'token-benchmark')
 report={'ok':False,'state':'RUNNING','model_requested':model,'api_host':ENDPOINT,'real_usage_benchmark_passed':False,'scope':'Synthetic offline rectangular layout generation only; no native host, cloud model or full architecture generalization.','runs':[],'estimated_tokens_used':False,'cost_currency_amount':None,'automatic_replay':False}
 save(job/'receipt.json',report)
 try:
  # Actual complete catalog vs the normal four-entry discovery profile.
  targets={'archjia_layout_generate'};gateways={'archjia_discover_tools','archjia_describe_tools','archjia_execute_tool'}
  catalog=broker.CATALOG;gateway_catalog=[t for t in catalog if t['name'] in broker.GATEWAY_NAMES]
  base=json.loads((ROOT/'examples/layout-request.json').read_text(encoding='utf-8-sig'))
  for case,seed in enumerate((0,7,23),1):
   layout=dict(base,seed=seed,model_id='token-standard-'+str(case));fixture=job/('case-'+str(case)+'.json');save(fixture,layout)
   prompt='Generate offline layout candidates from exactly this owned JSON request: '+str(fixture)+'. Use only layout generation and static discovery tools. Finish after a successful nonempty candidate result. Do not call a native host or any other backend.'
   for profile in (('all','discovery') if case%2 else ('discovery','all')):
    row={'case':case,'profile':profile,'success':False,'calls':[],'input_tokens':0,'output_tokens':0,'total_tokens':0,'started_ns':time.time_ns()};report['runs'].append(row);save(job/'receipt.json',report);start=time.monotonic()
    tools=[function(t) for t in (catalog if profile=='all' else gateway_catalog)];history=[{'role':'user','content':prompt}];completed=False;observed_models=set()
    for round_id in range(8):
     payload={'model':model,'input':history,'tools':tools,'parallel_tool_calls':False,'max_output_tokens':1200,'store':False}
     record={'round':round_id,'request_sha256':hashlib.sha256(encoded(payload)).hexdigest(),'state':'SUBMITTED_OUTCOME_PENDING'};row['calls'].append(record);save(job/'receipt.json',report)
     before=time.monotonic();response=request(payload);observed_models.add(response.get('model'));u=usage(response)
     record.update(state='RESPONSE_RECEIVED',response_sha256=hashlib.sha256(encoded(response)).hexdigest(),response_id=response.get('id'),model=response.get('model'),usage=u,seconds=time.monotonic()-before,status=response.get('status'))
     for k in ('input_tokens','output_tokens','total_tokens'):row[k]+=u[k]
     save(job/(str(case)+'-'+profile+'-'+str(round_id)+'-response.json'),response);save(job/'receipt.json',report)
     output=response.get('output',[])
     if not isinstance(output,list):raise ValueError('Invalid API output array')
     history.extend(output);calls=[x for x in output if x.get('type')=='function_call']
     if not calls:
      row['success']=completed and response.get('status')=='completed';break
     for call in calls:
      name=call.get('name');args=json.loads(call.get('arguments','{}'));target=args.get('tool_name') if name=='archjia_execute_tool' else name;params=args.get('arguments') if name=='archjia_execute_tool' else args
      if name not in {t['name'] for t in tools} or name not in targets|gateways or target not in targets|gateways:answer={'ok':False,'code':'BENCHMARK_TOOL_BLOCKED'}
      elif target=='archjia_layout_generate' and params!={'request_path':str(fixture)}:answer={'ok':False,'code':'BENCHMARK_FIXTURE_MISMATCH'}
      elif name=='archjia_execute_tool' and target in gateways:answer={'ok':False,'code':'BENCHMARK_NESTED_GATEWAY_BLOCKED'}
      else:
       answer=broker.call(name,args)
       if target=='archjia_layout_generate':
        completed=successful_layout(answer,fixture)
        if completed:row['layout_geometry_sha256']=geometry_digest(answer)
      history.append({'type':'function_call_output','call_id':call['call_id'],'output':json.dumps(answer,ensure_ascii=False)})
    row.update(seconds=time.monotonic()-start,rounds=len(row['calls']),model_observed=sorted(x for x in observed_models if isinstance(x,str)));save(job/'receipt.json',report)
  models={m for r in report['runs'] for m in r['model_observed']}
  if len(models)!=1:raise ValueError('Resolved model changed during comparison; comparison rejected')
  sums={p:{k:sum(r[k] for r in report['runs'] if r['profile']==p) for k in ('input_tokens','output_tokens','total_tokens')} for p in ('all','discovery')}
  completed=all(r['success'] for r in report['runs'])
  paired=all(len({r.get('layout_geometry_sha256') for r in report['runs'] if r['case']==case})==1 and all(r.get('layout_geometry_sha256') for r in report['runs'] if r['case']==case) for case in (1,2,3))
  success=completed and paired
  report.update(ok=success,state='COMPLETED' if success else 'TASK_FAILURE',real_usage_benchmark_passed=success,
   model_observed=next(iter(models)),totals=sums,all_tasks_completed=completed,paired_geometry_identical=paired,
   total_token_reduction_fraction=(1-sums['discovery']['total_tokens']/sums['all']['total_tokens']) if success and sums['all']['total_tokens'] else None,
   latency_seconds={p:{'median':statistics.median(r['seconds'] for r in report['runs'] if r['profile']==p),'values':[r['seconds'] for r in report['runs'] if r['profile']==p]} for p in ('all','discovery')},
   comparison_scope='Same requested/resolved model, same three synthetic requests, alternated profile order. Savings valid only when every task completes; no generalization to all workflows or account billing.')
 except Exception as error:
  report.update(ok=False,state='FAILED_OR_OUTCOME_UNKNOWN',error=redact_error(error),automatic_replay=False)
 report['receipt_path']=str(job/'receipt.json');save(job/'receipt.json',report);return report
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('preflight','run'));p.add_argument('--model');p.add_argument('--confirmed',action='store_true');a=p.parse_args()
 return preflight(a.model) if a.action=='preflight' else run(a.model,a.confirmed)
if __name__=='__main__':
 sys.path.insert(0,str(ROOT));sys.stdout.reconfigure(encoding='utf-8')
 try:value=main()
 except Exception as e:value={'ok':False,'error':str(e)}
 print(json.dumps(value,ensure_ascii=False,indent=2));raise SystemExit(0 if value.get('ok') else 2)
