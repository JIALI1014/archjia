"""CAD-first, existing-document workflow with native readback and external UI gates.

This is an explicit revision runner, not an arbitrary multi-application BIM sync.
No application is started, document created, unit changed, or D5 API invented.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import uuid
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core.native import NativeClient, NativeError
from core import plans

SCHEMA='archjia-live-workflow/1'
SAFE=re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$')
HEX=re.compile(r'^[0-9a-f]{64}$')


class WorkflowError(ValueError):
    def __init__(self,code,message):
        self.code=code
        super().__init__(message)


def fail(code,message): raise WorkflowError(code,message)
def now(): return datetime.now(timezone.utc).isoformat()
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):
    def pairs(rows):
        value={}
        for key,item in rows:
            if key in value: fail('DUPLICATE_FIELD',key)
            value[key]=item
        return value
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),object_pairs_hook=pairs,
                      parse_constant=lambda value:fail('NONFINITE_JSON',value))
def write(path,value):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    with temporary.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')
        stream.flush();os.fsync(stream.fileno())
    os.replace(temporary,path)
def path_key(path): return str(path).replace('\\','/').rstrip('/').casefold()


def local_path(value):
    if not isinstance(value,str) or not Path(value).is_absolute() or value.startswith(('\\\\','//')):
        fail('ABSOLUTE_LOCAL_PATH_REQUIRED','Use an absolute local filesystem path')
    path=Path(value)
    for part in [path,*path.parents]:
        if part.is_symlink() or getattr(part,'is_junction',lambda:False)():
            fail('LINKED_INPUT','Linked workflow paths are not accepted')
    return path


def artifact(ref,suffix=None,limit=64*1024*1024):
    if not isinstance(ref,dict) or set(ref)!={'path','sha256'} or not isinstance(ref['sha256'],str) or not HEX.fullmatch(ref['sha256']):
        fail('INVALID_ARTIFACT','Each source/plan/script must have path and lowercase SHA-256')
    path=local_path(ref['path'])
    if not path.is_file() or path.stat().st_size>limit or sha(path)!=ref['sha256']:
        fail('ARTIFACT_CHANGED','Missing, oversized, or hash-mismatched artifact: '+str(path))
    if suffix and path.suffix.lower()!=suffix: fail('INVALID_SCRIPT_TYPE','Unexpected file extension')
    return path


def references_unchanged(data):
    """Bind the bytes actually used throughout a possibly long native step."""
    artifact(data['source'])
    for step in data['steps']:
        if step['kind']=='cad':artifact(step['plan'])
        elif step['kind'] in ('sketchup','rhino'):artifact(step['script'])


def result_artifacts(folder):
    return [{'path':str(path),'sha256':sha(path)} for path in sorted(Path(folder).iterdir()) if path.is_file()]


def verify_result_artifacts(row):
    refs=row.get('artifacts')
    if not isinstance(refs,list) or not refs:fail('RESULT_ARTIFACTS_MISSING','Completed stage has no bound receipt/output files; inspect its original evidence')
    for ref in refs:
        try:artifact(ref,limit=256*1024*1024)
        except (OSError,ValueError) as error:raise WorkflowError('RESULT_ARTIFACT_CHANGED','A completed stage receipt or output file changed') from error


def manifest(path):
    path=local_path(str(path));data=load(path)
    if not isinstance(data,dict) or set(data)!={'schema_version','revision','source','hosts','steps'} or data.get('schema_version')!=SCHEMA:
        fail('INVALID_MANIFEST','Use the complete archjia-live-workflow/1 contract')
    if not isinstance(data['revision'],str) or not SAFE.fullmatch(data['revision']): fail('INVALID_REVISION','Use a bounded ASCII revision ID')
    artifact(data['source'])
    hosts=data['hosts']
    if not isinstance(hosts,dict) or set(hosts)!={'cad','sketchup','rhino'}: fail('HOST_BINDINGS_REQUIRED','Bind CAD, SketchUp and Rhino explicitly')
    for host,binding in hosts.items():
        if not isinstance(binding,dict) or set(binding)-{'process_id','document_key','path','document_runtime_serial_number'}:
            fail('INVALID_BINDING','Unknown host binding fields')
        if type(binding.get('process_id')) is not int or binding['process_id']<=0 or not HEX.fullmatch(str(binding.get('document_key',''))):
            fail('INVALID_BINDING','Actual process ID and document key are required')
        if not isinstance(binding.get('path'),str): fail('INVALID_BINDING','An explicit document path (possibly empty for CAD/SU) is required')
        if host=='rhino' and (not binding['path'] or type(binding.get('document_runtime_serial_number')) is not int or binding['document_runtime_serial_number']<=0):
            fail('SAVED_RHINO_DOCUMENT_REQUIRED','Reviewed Rhino scripts require the saved current document and runtime serial')
    steps=data['steps']
    if not isinstance(steps,list) or not 5<=len(steps)<=100: fail('INVALID_STEPS','Use CAD, both model hosts, D5 and presentation steps')
    ids=[];kinds=[]
    for step in steps:
        if not isinstance(step,dict) or not SAFE.fullmatch(str(step.get('id',''))): fail('INVALID_STEP','A bounded unique step ID is required')
        kind=step.get('kind');allowed={'id','kind'}
        if kind in ('cad','sketchup','rhino'):
            allowed.add('timeout_seconds')
            timeout=step.get('timeout_seconds',180)
            if type(timeout) is not int or not 60<=timeout<=(300 if kind=='sketchup' else 3600): fail('INVALID_TIMEOUT','Native step timeout must be 60..300 seconds for SU, 60..3600 for CAD/Rhino')
        if kind=='cad':
            allowed.add('plan');plans.validate(load(artifact(step.get('plan'))))
        elif kind in ('sketchup','rhino'):
            allowed.update(('script','expected_bounds_mm','tolerance_mm'))
            source=artifact(step.get('script'),'.rb' if kind=='sketchup' else '.py',4*1024*1024).read_text(encoding='utf-8-sig')
            if not source.splitlines() or source.splitlines()[0]!='# Generated by ArchJIA': fail('SCRIPT_HEADER','Reviewed scripts require the ArchJIA marker')
            bounds=step.get('expected_bounds_mm')
            if not isinstance(bounds,dict) or set(bounds)!={'min','max'}: fail('EXPECTED_BOUNDS_REQUIRED','Model steps require independently expected millimetre bounds')
            for key in ('min','max'):
                if not isinstance(bounds[key],list) or len(bounds[key])!=3 or any(type(v) not in (int,float) or not -1e9<=v<=1e9 for v in bounds[key]): fail('INVALID_BOUNDS','Use finite XYZ millimetres')
            if any(a>=b for a,b in zip(bounds['min'],bounds['max'])): fail('INVALID_BOUNDS','Each model bound must have positive extent')
            tolerance=step.get('tolerance_mm',1.0)
            if type(tolerance) not in (int,float) or not 0<tolerance<=10: fail('INVALID_TOLERANCE','Tolerance must be >0 and <=10 mm')
        elif kind not in ('d5','presentation'): fail('INVALID_STEP_KIND','Unsupported host stage')
        if set(step)-allowed: fail('INVALID_STEP','Unknown stage fields')
        ids.append(step['id']);kinds.append(kind)
    if len(set(ids))!=len(ids): fail('DUPLICATE_STEP','Step IDs must be unique')
    if kinds[0]!='cad' or kinds[-2:]!=['d5','presentation'] or not {'sketchup','rhino'}<=set(kinds):
        fail('CAD_FIRST_REQUIRED','Order must start with CAD and end with D5, presentation, with both model hosts in between')
    if any(k not in ('cad','sketchup','rhino') for k in kinds[:-2]): fail('INVALID_STEP_ORDER','External gates may appear only at the end')
    # A later CAD stage starts another explicitly ordered change batch.
    data['_path']=path;data['_manifest_sha256']=sha(path)
    return data


def paths(data):
    base=data['_path'];return {'state':base.with_name(base.stem+'.live-state.json'),
                              'lock':base.with_name(base.stem+'.live.lock'),
                              'artifacts':base.with_name(base.stem+'.live-artifacts')}


@contextmanager
def lock(path):
    with Path(path).open('a+b') as stream:
        if stream.seek(0,2)==0:stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as error: raise WorkflowError('WORKFLOW_BUSY','Another process is using this workflow') from error
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)


def state(data):
    path=paths(data)['state']
    if not path.exists():
        return {'schema_version':'archjia-live-workflow-state/1','revision':data['revision'],
                'manifest_sha256':data['_manifest_sha256'],'source_sha256':data['source']['sha256'],
                'paused':False,'steps':{},'created_at':now()}
    value=load(path)
    if value.get('manifest_sha256')!=data['_manifest_sha256'] or value.get('source_sha256')!=data['source']['sha256'] or value.get('revision')!=data['revision']:
        fail('WORKFLOW_CHANGED','Use a new manifest/revision; a previous native outcome cannot be rebound silently')
    for step_id,row in value.get('steps',{}).items():
        if row.get('status')=='completed':
            result=paths(data)['artifacts']/step_id/'verified-result.json'
            if not result.is_file() or sha(result)!=row.get('result_sha256'):fail('RESULT_CHANGED','Saved stage result changed: '+step_id)
            verify_result_artifacts(row)
    return value


def check_identity(host,binding,actual):
    for key in ('process_id','document_key','document_runtime_serial_number'):
        if key in binding and actual.get(key)!=binding[key]: fail('DOCUMENT_CHANGED',host+' '+key+' differs from the reviewed target')
    if path_key(actual.get('path',''))!=path_key(binding['path']): fail('DOCUMENT_CHANGED',host+' path changed')
    if actual.get('mutation_ready',True) is not True or actual.get('active_edit_path_count',0)!=0: fail('HOST_NOT_READY',host+' is not currently editable')


def inspect_all(data,client_factory):
    result={}
    for host,binding in data['hosts'].items():
        client=client_factory(host);bridge=client.call('bridge_status',{})
        document=client.call('get_document_info',{})
        if bridge.get('ok') is not True or document.get('ok') is not True: fail('HOST_REPLY_INVALID',host)
        actual=document.get('result',{});check_identity(host,binding,actual)
        if bridge.get('result',{}).get('process_id')!=actual.get('process_id') or bridge.get('result',{}).get('document_key')!=actual.get('document_key'): fail('DOCUMENT_CHANGED',host+' changed during preflight')
        if host=='cad' and actual.get('units')!=4: fail('CAD_UNITS_REQUIRED','Current CAD document must already be in millimetres (INSUNITS=4); no unit is silently changed')
        if host=='sketchup' and actual.get('document_key_scheme')!='archjia-sketchup-open-session/2':
            fail('SKETCHUP_IDENTITY_UPGRADE_REQUIRED','Load the updated owned bridge in the intended SketchUp session and inspect its identity again; copied files alone do not update an already running listener')
        if host=='rhino' and actual.get('script_execution_ready') is not True: fail('SAVED_RHINO_DOCUMENT_REQUIRED','Save the intended current Rhino document first')
        result[host]=actual
    return result


def coordinate_review(data,exchange_path):
    if exchange_path is None:
        return None
    from core import spatial_exchange
    report=spatial_exchange.check(exchange_path)
    if not report['ok']:
        fail('COORDINATE_REVIEW_FAILED','Resolve the recorded coordinate/identity mismatches before native dispatch')
    if report['revision']!=data['revision'] or report['source_sha256']!=data['source']['sha256']:
        fail('COORDINATE_SOURCE_MISMATCH','Coordinate observations must name the exact workflow revision and source bytes')
    hosts={row['host']:row for row in report['hosts']}
    if not set(data['hosts']).issubset(hosts):
        fail('COORDINATE_HOST_MISSING','Provide observations for each selected workflow host')
    if any(hosts[host]['reader_declared'] not in ('native-api','file-sdk') for host in data['hosts']):
        fail('REAL_OBSERVATIONS_REQUIRED','Replace teaching/declared values with native or saved-file observations')
    for host,binding in data['hosts'].items():
        current=hosts[host]['document']
        if hosts[host]['reader_declared']=='native-api':
            if current['process_id']!=binding['process_id'] or current['document_key']!=binding['document_key']:
                fail('COORDINATE_DOCUMENT_MISMATCH','Coordinate observations belong to another native document')
        if path_key(current['path'])!=path_key(binding['path']):
            fail('COORDINATE_DOCUMENT_MISMATCH','Coordinate observations name a different document path')
    return report


def preflight(path,client_factory=None,exchange_path=None):
    data=manifest(path);factory=client_factory or (lambda host:NativeClient(ROOT,host))
    coordinates=coordinate_review(data,exchange_path)
    return {'ok':True,'revision':data['revision'],'source_sha256':data['source']['sha256'],
            'hosts':inspect_all(data,factory),'applications_started':False,'models_modified':False,
            'd5_live_sync_verified':False,'presentation_verified':False,'coordinate_review':coordinates}


def auditor(host,ids,revision,source_hash):
    if host=='sketchup':
        return '''# Generated by ArchJIA
require 'json'
ids=JSON.parse(%s)
revision=%s
source_sha=%s
model=Sketchup.active_model
rows=ids.map do |id|
  obj=model.find_entity_by_persistent_id(id.to_i)
  raise 'Managed object is missing' unless obj && obj.valid? && obj.respond_to?(:bounds) && obj.bounds.valid?
  raise 'Object revision changed' unless obj.get_attribute('ArchJIALive','revision')==revision && obj.get_attribute('ArchJIALive','source_sha256')==source_sha
  {'id'=>id,'min'=>obj.bounds.min.to_a.map{|v|v*25.4},'max'=>obj.bounds.max.to_a.map{|v|v*25.4}}
end
{'native_geometry_verified'=>true,'revision'=>revision,'source_sha256'=>source_sha,'objects'=>rows}
'''%(json.dumps(json.dumps(ids)),json.dumps(revision),json.dumps(source_hash))
    return '''# Generated by ArchJIA
import Rhino, System
ids=%r
revision=%r
source_sha=%r
rows=[]
doc=Rhino.RhinoDoc.ActiveDoc
scale=Rhino.RhinoMath.UnitScale(doc.ModelUnitSystem,Rhino.UnitSystem.Millimeters)
for object_id in ids:
    obj=doc.Objects.FindId(System.Guid(object_id))
    if obj is None or obj.IsDeleted or not obj.Geometry.IsValid: raise Exception('Managed geometry missing or invalid')
    if obj.Attributes.GetUserString('ArchJIALive:revision')!=revision or obj.Attributes.GetUserString('ArchJIALive:source_sha256')!=source_sha: raise Exception('Object revision changed')
    box=obj.Geometry.GetBoundingBox(True)
    if not box.IsValid: raise Exception('Invalid geometry bounds')
    rows.append({'id':object_id,'min':[box.Min.X*scale,box.Min.Y*scale,box.Min.Z*scale],'max':[box.Max.X*scale,box.Max.Y*scale,box.Max.Z*scale]})
ARCHJIA_RESULT={'native_geometry_verified':True,'revision':revision,'source_sha256':source_sha,'objects':rows}
'''%(ids,revision,source_hash)


def script_result(host,reply):
    result=reply.get('result',{})
    if reply.get('ok') is not True or result.get('executed') is not True: fail('NATIVE_SCRIPT_NOT_COMPLETED',host)
    return result.get('value') if host=='sketchup' else result.get('result')


def binding_args(binding):
    args={'expected_process_id':binding['process_id'],'expected_document_key':binding['document_key']}
    if binding.get('path'):args['expected_document_path']=binding['path']
    if 'document_runtime_serial_number' in binding:args['expected_document_runtime_serial_number']=binding['document_runtime_serial_number']
    return args


def run_model(data,step,client,folder):
    host=step['kind'];binding=data['hosts'][host]
    # Native Rhino write claims persist across bridge restarts. Bind a task to
    # this exact reviewed workflow, not a short/reused display revision label.
    task_id='live-'+hashlib.sha256((data['_manifest_sha256']+'\n'+step['id']).encode('utf-8')).hexdigest()
    args={**binding_args(binding),'script_path':step['script']['path'],'sha256':step['script']['sha256'],
          'task_id':task_id,'confirmed':True,'timeout_seconds':step.get('timeout_seconds',180)}
    reply=client.call('run_script',args);write(folder/'write-reply.json',reply)
    observed=script_result(host,reply)
    if not isinstance(observed,dict) or observed.get('revision')!=data['revision'] or observed.get('source_sha256')!=data['source']['sha256']:
        fail('SCRIPT_REVISION_MISMATCH','The native script did not report this shared source revision')
    ids=observed.get('object_ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=10000 or len(set(map(str,ids)))!=len(ids) or any(type(i) not in (int,str) for i in ids):
        fail('NATIVE_IDS_REQUIRED','The script must return its actual unique native object_ids')
    if host=='sketchup' and any(type(i) is not int or i<=0 for i in ids): fail('NATIVE_IDS_REQUIRED','SketchUp IDs must be positive persistent IDs')
    if host=='rhino' and any(not isinstance(i,str) or not re.fullmatch('[0-9a-fA-F-]{36}',i) for i in ids):fail('NATIVE_IDS_REQUIRED','Rhino IDs must be GUID strings')
    check_script=folder/('native-readback.rb' if host=='sketchup' else 'native-readback.py')
    with check_script.open('x',encoding='utf-8') as stream:stream.write(auditor(host,ids,data['revision'],data['source']['sha256']))
    check_args={**args,'script_path':str(check_script),'sha256':sha(check_script),'task_id':args['task_id']+'-readback'}
    readback=client.call('run_script',check_args);write(folder/'readback-reply.json',readback)
    checked=script_result(host,readback)
    if not isinstance(checked,dict) or checked.get('native_geometry_verified') is not True or checked.get('revision')!=data['revision'] or checked.get('source_sha256')!=data['source']['sha256']:
        fail('NATIVE_READBACK_FAILED','Independent native object lookup did not verify this revision')
    objects=checked.get('objects',[])
    if not isinstance(objects,list) or len(objects)!=len(ids) or any(not isinstance(o,dict) for o in objects) or {str(o.get('id')) for o in objects}!={str(i) for i in ids}: fail('NATIVE_READBACK_FAILED','Native IDs differ from the submitted result')
    for obj in objects:
        if any(not isinstance(obj.get(key),list) or len(obj[key])!=3 or any(type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e9 for v in obj[key]) for key in ('min','max')):
            fail('NATIVE_READBACK_FAILED','Native bounds must contain finite millimetre XYZ coordinates')
        if any(a>b for a,b in zip(obj['min'],obj['max'])):fail('NATIVE_READBACK_FAILED','Native object minimum coordinates must not exceed maximum coordinates')
    actual={'min':[min(o['min'][axis] for o in objects) for axis in range(3)],'max':[max(o['max'][axis] for o in objects) for axis in range(3)]}
    if any(abs(a-b)>step.get('tolerance_mm',1.0) for key in ('min','max') for a,b in zip(actual[key],step['expected_bounds_mm'][key])):
        fail('GEOMETRY_BOUNDS_MISMATCH','Native model bounds do not match the independently reviewed millimetre bounds')
    check_identity(host,binding,client.call('get_document_info',{})['result'])
    return {'native_geometry_verified':True,'object_ids':ids,'bounds_mm':actual,'write_reply':str(folder/'write-reply.json'),'readback_reply':str(folder/'readback-reply.json')}


def run_cad(data,step,client,folder):
    plan=load(artifact(step['plan']));binding=data['hosts']['cad']
    def native(host,method,args):
        if host!='cad':fail('INVALID_CAD_DISPATCH','Unexpected host')
        reply=client.call(method,{**args,**binding_args(binding),'timeout_seconds':step.get('timeout_seconds',180)})
        return reply
    context={'root':ROOT,'native_call':native}
    result=plans._draw(plan,{'confirmed':True,'use_active_document':True},context,folder/'native-render.json')
    verification=plans._verify(plan,result,context,live=True)
    check_identity('cad',binding,client.call('get_document_info',{})['result'])
    if verification.get('live') is not True or verification.get('verified') is not True:fail('NATIVE_READBACK_FAILED','CAD handle verification did not complete')
    write(folder/'native-verification.json',verification)
    return {'native_geometry_verified':True,'report_path':str(folder/'native-render.json'),
            'native_entity_count':len(result['native']['created_ids']),'verification':verification}


def step_target(data,current,step_id):
    values=data['steps'];target=next((s for s in values if s['id']==step_id),None)
    if target is None:fail('UNKNOWN_STEP',step_id)
    for previous in values[:values.index(target)]:
        if current['steps'].get(previous['id'],{}).get('status')!='completed':fail('PREVIOUS_STEP_REQUIRED','Complete '+previous['id']+' first')
    if step_id in current['steps']:fail('STEP_NOT_REPLAYABLE','This stage was already submitted or recorded; inspect evidence rather than replay')
    if current.get('paused'):fail('WORKFLOW_PAUSED','Explicitly resume this workflow before another stage')
    return target


def run_step(path,step_id,confirmed=False,client_factory=None,exchange_path=None):
    if confirmed is not True: fail('CONFIRMATION_REQUIRED','Native writes require the actual authorized modeling task')
    data=manifest(path);factory=client_factory or (lambda host:NativeClient(ROOT,host));p=paths(data)
    with lock(p['lock']):
        current=state(data);step=step_target(data,current,step_id)
        if step['kind'] in ('d5','presentation'):fail('EXTERNAL_PROOF_REQUIRED','Use the real external application UI, then record-proof; installed files are not live proof')
        coordinates=coordinate_review(data,exchange_path)
        inspect_all(data,factory)
        folder=p['artifacts']/step_id;folder.mkdir(parents=True,exist_ok=False)
        row={'status':'running','kind':step['kind'],'started_at':now(),'revision':data['revision'],'source_sha256':data['source']['sha256']}
        current['steps'][step_id]=row;write(p['state'],current)
        try:
            if coordinates is not None:
                from core.spatial_exchange import verify_files
                verify_files(coordinates['input_files'])
                write(folder/'coordinate-review.json',coordinates)
            if step['kind']=='cad':result=run_cad(data,step,factory('cad'),folder)
            else:result=run_model(data,step,factory(step['kind']),folder)
            if result.get('native_geometry_verified') is not True:fail('NATIVE_READBACK_FAILED','A native stage requires independently verified geometry')
            references_unchanged(data)
            if coordinates is not None:
                from core.spatial_exchange import verify_files
                verify_files(coordinates['input_files'])
                result['coordinate_review_path']=str(folder/'coordinate-review.json')
            row.update(status='completed',completed_at=now(),result=result,artifacts=result_artifacts(folder))
            write(folder/'verified-result.json',row);row['result_sha256']=sha(folder/'verified-result.json')
            write(p['state'],current)
            return {'ok':True,'revision':data['revision'],'step':step_id,'status':'completed','result':result,'workflow_complete':False}
        except BaseException as error:
            row.update(status='outcome_requires_review',error_code=getattr(error,'code',type(error).__name__),
                       error='Native dispatch or verification did not complete. Inspect host and saved replies before recovery.',automatic_replay=False)
            write(p['state'],current)
            raise


def proof(path,step_id,evidence_path,confirmed=False,client_factory=None):
    if confirmed is not True:fail('CONFIRMATION_REQUIRED','Recording an external observation needs explicit confirmation')
    data=manifest(path);p=paths(data)
    with lock(p['lock']):
        current=state(data);step=step_target(data,current,step_id);kind=step['kind']
        if kind not in ('d5','presentation'):fail('NATIVE_EXECUTION_REQUIRED','A native stage cannot be satisfied with manual evidence')
        inspect_all(data,client_factory or (lambda host:NativeClient(ROOT,host)))
        evidence_path=local_path(str(evidence_path));evidence=load(evidence_path)
        required={'schema_version','revision','source_sha256','kind','observed_at','observer','statement','artifacts','predecessor_result_sha256'}
        if not isinstance(evidence,dict) or set(evidence)!=required or evidence.get('schema_version')!='archjia-external-workflow-observation/1' or evidence.get('kind')!=kind or evidence.get('revision')!=data['revision'] or evidence.get('source_sha256')!=data['source']['sha256']:
            fail('INVALID_EXTERNAL_EVIDENCE','Bind the actual external observation to this exact revision')
        previous=data['steps'][data['steps'].index(step)-1]
        previous_row=current['steps'][previous['id']]
        if evidence['predecessor_result_sha256']!=previous_row['result_sha256']:fail('EVIDENCE_PREDECESSOR_MISMATCH','Observation must bind the preceding completed stage result')
        if any(not isinstance(evidence.get(k),str) or not evidence[k].strip() for k in ('observer','statement','observed_at')):fail('EXTERNAL_OBSERVER_REQUIRED','Name the actual observing operator/tool and describe the visible revision')
        try:observed=datetime.fromisoformat(evidence['observed_at'].replace('Z','+00:00'))
        except ValueError:fail('INVALID_OBSERVATION_TIME','Use an ISO-8601 observation time with timezone')
        if observed.utcoffset() is None:fail('INVALID_OBSERVATION_TIME','An observation timezone is required')
        artifacts=evidence['artifacts']
        if not isinstance(artifacts,list) or len(artifacts)<(2 if kind=='d5' else 1):fail('EXTERNAL_FILES_REQUIRED','D5 needs before/after images; presentation needs the actual PPTX')
        files=[artifact(ref,limit=256*1024*1024) for ref in artifacts]
        if kind=='d5':
            if len({ref['sha256'] for ref in artifacts})<2 or any(f.read_bytes()[:8]!=b'\x89PNG\r\n\x1a\n' for f in files):fail('D5_DIFFERENCE_IMAGES_REQUIRED','Use distinct native before/after PNG captures and inspect the visible change')
        else:
            decks=[f for f in files if f.suffix.lower()=='.pptx']
            if len(decks)!=1:fail('PRESENTATION_PPTX_REQUIRED','Bind one actual saved PPTX from the intended presentation')
            with zipfile.ZipFile(decks[0]) as archive:
                if archive.testzip() is not None or not any(re.fullmatch(r'ppt/slides/slide[0-9]+\.xml',n) for n in archive.namelist()):fail('PRESENTATION_INVALID','Actual slide content is required')
        references_unchanged(data)
        folder=p['artifacts']/step_id;folder.mkdir(parents=True,exist_ok=False)
        row={'status':'completed','kind':kind,'completed_at':now(),'revision':data['revision'],
             'source_sha256':data['source']['sha256'],'evidence_sha256':sha(evidence_path),
             'artifacts':[{'path':str(evidence_path),'sha256':sha(evidence_path)},*artifacts],
             'result':{'scope':'External application observation by the named operator/tool; not an authenticated D5 API response or independently certified visual audit.',
                       'observation':evidence,'machine_verified_external_sync':False}}
        write(folder/'verified-result.json',row);row['result_sha256']=sha(folder/'verified-result.json')
        current['steps'][step_id]=row;write(p['state'],current)
        return status(path)


def status(path):
    data=manifest(path);current=state(data);rows=[]
    for step in data['steps']:
        row=current['steps'].get(step['id'],{})
        if row.get('status')=='completed':
            result_path=paths(data)['artifacts']/step['id']/'verified-result.json'
            if not result_path.is_file() or sha(result_path)!=row.get('result_sha256'):fail('RESULT_CHANGED','Saved native/external evidence changed: '+step['id'])
        rows.append({'id':step['id'],'kind':step['kind'],'status':row.get('status','pending')})
    complete=all(row['status']=='completed' for row in rows)
    return {'ok':True,'revision':data['revision'],'source_sha256':data['source']['sha256'],'paused':current['paused'],
            'steps':rows,'workflow_complete':complete,'scope':'Ordered native CAD/SU/Rhino revision plus explicit external application observations; not universal bidirectional live BIM sync.',
            'all_external_steps_machine_authenticated':False}


def set_paused(path,paused):
    data=manifest(path);p=paths(data)
    with lock(p['lock']):
        value=state(data);value['paused']=paused;write(p['state'],value)
    return status(path)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','preflight','status','run-step','pause','resume','record-proof'])
    parser.add_argument('--manifest',type=Path,required=True);parser.add_argument('--step');parser.add_argument('--evidence',type=Path);parser.add_argument('--confirmed',action='store_true')
    parser.add_argument('--exchange',type=Path,help='Optional reviewed coordinate-exchange records for this exact source revision')
    args=parser.parse_args()
    if args.action=='plan':
        data=manifest(args.manifest)
        return {'ok':True,'revision':data['revision'],'source_sha256':data['source']['sha256'],'steps':data['steps'],'models_modified':False,'executes_hosts':False}
    if args.action=='preflight':return preflight(args.manifest,exchange_path=args.exchange)
    if args.action=='status':return status(args.manifest)
    if args.action in ('pause','resume'):return set_paused(args.manifest,args.action=='pause')
    if not args.step:fail('STEP_REQUIRED','Select an exact manifest step')
    if args.action=='run-step':return run_step(args.manifest,args.step,args.confirmed,exchange_path=args.exchange)
    if not args.evidence:fail('EVIDENCE_REQUIRED','Provide the actual external observation record')
    return proof(args.manifest,args.step,args.evidence,args.confirmed)


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'error':{'code':getattr(error,'code','WORKFLOW_FAILED'),'message':str(error)},'automatic_replay':False}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));raise SystemExit(0 if result.get('ok') else 1)
