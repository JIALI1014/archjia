"""Hash-bound checkpoints for owned loaders and explicitly selected preferences.

Capturing a baseline does not install or enable anything. Restoring refuses files
changed outside the recorded transaction and never stops a software session.
"""
from __future__ import annotations
from datetime import datetime,timezone
import ast,hashlib,json,os,re,uuid
from pathlib import Path
import lifecycle

SCHEMA='archjia-owned-components/1'
LIMIT=64*1024*1024
ID=re.compile(r'^[a-z0-9][a-z0-9_.-]{0,79}$')
ARCHIVE_READER_VERSION=1
ARCHIVE_INDEX='state/owned-components/checkpoint-archives.json'

def _now():return datetime.now(timezone.utc).isoformat()
def _hash(raw):return hashlib.sha256(raw).hexdigest()
def _json(value):return (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
def _path(root,relative):return lifecycle._safe_path(root,relative)

def _save(root,relative,value):
    path=_path(root,relative);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=_path(root,relative+'.'+uuid.uuid4().hex+'.tmp')
    lifecycle._exclusive(temporary,_json(value));os.replace(temporary,path)

def _registry(root):
    path=_path(root,'state/owned-components/registry.json')
    result=json.loads(lifecycle._read(path)[0]) if path.exists() else {'schema_version':SCHEMA,'components':{}}
    if result.get('schema_version')!=SCHEMA or not isinstance(result.get('components'),dict):raise ValueError('Invalid component registry')
    return result

def _external(value,anchors,kind='loader'):
    path=Path(value)
    if not path.is_absolute():raise ValueError('Component paths must be absolute')
    if kind not in ('loader','preferences','config'):raise ValueError('Unsupported component file kind')
    # Reject links at every ancestor, including ancestors above the anchor.
    for candidate in [*reversed(path.parents),path]:
        if lifecycle._linked(candidate):raise ValueError('Component path traverses a link/reparse point')
    path=path.resolve()
    if not any(path!=a and path.is_relative_to(a) for a in anchors):raise ValueError('Component file leaves its explicit profile roots')
    if path.exists() and not path.is_file():raise ValueError('Component path must be a regular file')
    if path.suffix.lower() in lifecycle.EXCLUDED_MODEL_SUFFIXES and not (kind=='preferences' and path.name.lower()=='userpref.blend'):raise ValueError('Models cannot be registered as component files')
    return path

def _anchors(values):
    if not isinstance(values,(list,tuple)) or not values:raise ValueError('Explicit profile roots are required')
    anchors=[]
    for value in values:
        path=Path(value)
        if not path.is_absolute() or path==Path(path.anchor):raise ValueError('A filesystem drive root is not a profile root')
        for candidate in [*reversed(path.parents),path]:
            if lifecycle._linked(candidate):raise ValueError('Profile root traverses a link/reparse point')
        anchors.append(path.resolve())
    return anchors

def _state(path):
    if not path.exists():return {'exists':False,'sha256':None,'size':0}
    if path.stat().st_size>LIMIT:raise ValueError('Component file exceeds 64 MiB')
    raw,mode=lifecycle._read(path)
    if len(raw)>LIMIT:raise ValueError('Component file exceeds 64 MiB')
    return {'exists':True,'sha256':_hash(raw),'size':len(raw),'mode':mode}

def _backup(root,relative,path):
    state=_state(path)
    if state['exists']:
        raw,_=lifecycle._read(path)
        if _hash(raw)!=state['sha256']:raise ValueError('Component file changed during capture')
        lifecycle._exclusive(_path(root,relative),raw);state['backup']=relative
    return state

def _checkpoint(root,identifier):
    if not isinstance(identifier,str) or not lifecycle.ID_PATTERN.fullmatch(identifier):raise ValueError('Invalid component checkpoint ID')
    path=_checkpoint_directory(root,identifier)/'checkpoint.json'
    record=json.loads(lifecycle._read(path)[0])
    if record.get('schema_version')!='archjia-component-checkpoint/1' or record.get('id')!=identifier:raise ValueError('Invalid component checkpoint')
    return record


def _archive_index(root):
    path=_path(root,ARCHIVE_INDEX)
    if not path.exists():return {'schema_version':'archjia-checkpoint-archives/1','root':str(root),'checkpoints':{}}
    value=json.loads(lifecycle._read(path)[0])
    if set(value)!={'schema_version','root','checkpoints'} or value.get('schema_version')!='archjia-checkpoint-archives/1' or value.get('root')!=str(root) or not isinstance(value.get('checkpoints'),dict):raise ValueError('Invalid or moved checkpoint archive index; materialize before relocating')
    registry=_registry(root)
    for identifier,row in value['checkpoints'].items():
        if not lifecycle.ID_PATTERN.fullmatch(identifier) or not isinstance(row,dict) or set(row)!={'component','archive_root','archive_id','manifest_sha256'}:raise ValueError('Invalid checkpoint archive mapping')
        component=registry['components'].get(row['component'])
        if not component or identifier not in component.get('history',[]):raise ValueError('Archive mapping cannot expand registered checkpoint ownership')
        if not lifecycle.ID_PATTERN.fullmatch(str(row['archive_id'])) or not lifecycle.HASH_PATTERN.fullmatch(str(row['manifest_sha256'])):raise ValueError('Invalid archive identity/hash')
    return value


def _archive_root(root,value):
    path=Path(value)
    if not path.is_absolute() or '..' in path.parts:raise ValueError('Archive root must be an absolute ordinary directory')
    path=_anchors([path])[0]
    if path==root or path.is_relative_to(root) or root.is_relative_to(path):raise ValueError('Checkpoint archive must be outside the project and its ancestors')
    return path


def _unit(root,identifier,folder):
    """Read one complete recorded checkpoint, retaining its original bytes."""
    if not lifecycle.ID_PATTERN.fullmatch(identifier):raise ValueError('Invalid checkpoint ID')
    for parent in (*reversed(folder.parents),folder):
        if lifecycle._linked(parent):raise ValueError('Checkpoint unit traverses a redirect')
    if lifecycle._linked(folder/'checkpoint.json'):raise ValueError('Checkpoint record traverses a redirect')
    raw=lifecycle._read(folder/'checkpoint.json')[0];record=json.loads(raw)
    if record.get('schema_version')!='archjia-component-checkpoint/1' or record.get('id')!=identifier or record.get('state')!='recorded':raise ValueError('Only complete recorded checkpoints can be archived')
    registry=_registry(root);registered=registry['components'].get(record.get('component'))
    if not registered or identifier not in registered.get('history',[]):raise ValueError('Checkpoint is not registered to this component/root')
    entries=record.get('entries')
    if not isinstance(entries,list) or not 1<=len(entries)<=100 or len({e['path'] for e in entries})!=len(entries) or {e['path'] for e in entries}!={e['path'] for e in registered.get('expected',[])}:raise ValueError('Checkpoint cannot expand registered profile paths')
    names={'checkpoint.json'}
    for index,entry in enumerate(entries):
        for phase in ('before','after'):
            state=entry.get(phase)
            if not isinstance(state,dict) or type(state.get('exists')) is not bool:raise ValueError('Invalid checkpoint phase')
            if state['exists']:
                name=phase+'-'+str(index)+'.bin';expected='state/owned-components/checkpoints/'+identifier+'/'+name
                if state.get('backup')!=expected or type(state.get('size')) is not int or not 0<=state['size']<=LIMIT or not lifecycle.HASH_PATTERN.fullmatch(str(state.get('sha256',''))):raise ValueError('Checkpoint backup is outside its fixed unit')
                names.add(name)
    actual=set()
    for path in folder.iterdir():
        if lifecycle._linked(path) or not path.is_file():raise ValueError('Checkpoint unit contains a redirect or directory')
        actual.add(path.name)
    if actual!=names:raise ValueError('Checkpoint unit inventory differs; preserve unknown files')
    files={}
    for name in sorted(names):
        if (folder/name).stat().st_size>LIMIT:raise ValueError('Checkpoint member exceeds size limit')
        data=lifecycle._read(folder/name)[0]
        if len(data)>LIMIT:raise ValueError('Checkpoint member exceeds size limit')
        files[name]={'sha256':_hash(data),'bytes':len(data)}
    for entry in entries:
        for phase in ('before','after'):
            state=entry[phase]
            if state['exists'] and files[Path(state['backup']).name]!={'sha256':state['sha256'],'bytes':state['size']}:raise ValueError('Checkpoint backup failed SHA-256 verification')
    return record,files


def _archived_directory(root,identifier,index):
    row=index['checkpoints'][identifier];base=_archive_root(root,row['archive_root']);path=base/'checkpoint-archive.json'
    for candidate in (*reversed(path.parents),path):
        if lifecycle._linked(candidate):raise ValueError('Archive manifest traverses a redirect')
    raw=lifecycle._read(path)[0]
    if _hash(raw)!=row['manifest_sha256']:raise ValueError('Checkpoint archive manifest SHA-256 differs')
    manifest=json.loads(raw)
    if manifest.get('schema_version')!='archjia-checkpoint-archive/1' or manifest.get('original_root')!=str(root) or manifest.get('archive_id')!=row['archive_id']:raise ValueError('Checkpoint archive original root/identity differs')
    expected=manifest.get('checkpoints',{}).get(identifier)
    if not isinstance(expected,dict) or set(expected)!={'component','files'} or expected['component']!=row['component']:raise ValueError('Archive cannot change registered checkpoint ownership')
    folder=base/'checkpoints'/identifier;record,files=_unit(root,identifier,folder)
    if record['component']!=row['component'] or files!=expected['files']:raise ValueError('Checkpoint archive payload differs from its exact manifest')
    return folder


def _checkpoint_directory(root,identifier):
    if not isinstance(identifier,str) or not lifecycle.ID_PATTERN.fullmatch(identifier):raise ValueError('Invalid component checkpoint ID')
    index=_archive_index(root)
    if identifier in index['checkpoints']:return _archived_directory(root,identifier,index)
    return _path(root,'state/owned-components/checkpoints/'+identifier)


def _code_version(path,name):
    if any(lifecycle._linked(item) for item in (*reversed(path.parents),path)):raise ValueError('Maintenance code compatibility check traverses a redirect')
    tree=ast.parse(lifecycle._read(path)[0].decode('utf-8-sig'))
    for node in tree.body:
        if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id==name for target in node.targets) and isinstance(node.value,ast.Constant) and type(node.value.value) is int:return node.value.value
    return 0


def require_code_archive_compatibility(root,candidate,*,snapshot=False,managed=False,force=False):
    """Old readers require explicitly materializing exact original units first."""
    root=lifecycle._root(root);index=_archive_index(root)
    if not index['checkpoints'] and not force:return
    candidate=Path(candidate);prefix=candidate/'files' if snapshot else candidate
    required=[('scripts/owned_components.py','ARCHIVE_READER_VERSION'),('scripts/lifecycle.py','ARCHIVED_CHECKPOINT_ROLLBACK_GUARD_VERSION')]
    if managed:required.append(('scripts/managed_install.py','ARCHIVED_CHECKPOINT_SWITCH_GUARD_VERSION'))
    for relative,marker in required:
        path=prefix/relative
        if path.is_file() and _code_version(path,marker)<1:raise ValueError('ARCHIVED_CHECKPOINT_READER_REQUIRED: reviewed plan-materialize/apply via scripts/checkpoint_archive.py is required before selecting old maintenance code')
        if managed and not path.is_file():raise ValueError('Managed candidate lacks checkpoint archive compatibility')


def _archive_payload(root,identifiers,destination):
    root=lifecycle._root(root);index=_archive_index(root);registry=_registry(root);destination=_archive_root(root,destination)
    require_code_archive_compatibility(root,root,force=True)
    if (root/'managed-data.json').is_file() and (root.parent/'managed.json').is_file():
        from core import managed_runtime
        active=json.loads(lifecycle._read(root.parent/'active.json')[0]);slot=active.get('slot')
        if not isinstance(slot,str) or not re.fullmatch('[0-9a-f]{24}',slot):raise ValueError('Select an active archive-aware managed slot first')
        info=managed_runtime.identity(root.parent/'versions'/slot)
        if info is None or not info['is_active'] or info['data']!=root:raise ValueError('Managed data identity differs')
        require_code_archive_compatibility(root,info['root'],managed=True,force=True)
    if destination.exists():raise ValueError('Choose a NEW external checkpoint archive directory')
    if not isinstance(identifiers,list) or not identifiers or len(set(identifiers))!=len(identifiers):raise ValueError('Select exact unique checkpoint IDs')
    units={};total=0
    for identifier in sorted(identifiers):
        if identifier in index['checkpoints']:raise ValueError('Checkpoint is already archived')
        folder=_path(root,'state/owned-components/checkpoints/'+identifier);record,files=_unit(root,identifier,folder);component=registry['components'][record['component']]
        if component.get('pending') or component.get('pending_restore'):raise ValueError('Pending component operations block archival')
        units[identifier]={'component':record['component'],'files':files};total+=sum(row['bytes'] for row in files.values())
    if total>512*1024*1024:raise ValueError('Selected checkpoint archive exceeds 512MiB')
    index_path=_path(root,ARCHIVE_INDEX)
    return {'schema_version':'archjia-checkpoint-archive-plan/1','action':'archive','root':str(root),'destination':str(destination),'registry_sha256':_hash(lifecycle._read(_path(root,'state/owned-components/registry.json'))[0]),'index_sha256':_hash(lifecycle._read(index_path)[0]) if index_path.exists() else None,'checkpoints':units}


def _materialize_payload(root,identifiers):
    root=lifecycle._root(root);index=_archive_index(root);registry=_registry(root)
    if not isinstance(identifiers,list) or not identifiers or len(set(identifiers))!=len(identifiers):raise ValueError('Select exact unique archived checkpoint IDs')
    units={}
    for identifier in sorted(identifiers):
        if identifier not in index['checkpoints']:raise ValueError('Checkpoint is not archived')
        source=_archived_directory(root,identifier,index);record,files=_unit(root,identifier,source);component=registry['components'][record['component']]
        if component.get('pending') or component.get('pending_restore'):raise ValueError('Pending component operation blocks materialization')
        target=_path(root,'state/owned-components/checkpoints/'+identifier)
        if target.exists():
            for path in target.iterdir():
                if lifecycle._linked(path) or not path.is_file() or path.name not in files or _hash(lifecycle._read(path)[0])!=files[path.name]['sha256']:raise ValueError('Materialization collides with changed/unknown local content')
        units[identifier]={'component':record['component'],'files':files,'source':str(source)}
    return {'schema_version':'archjia-checkpoint-archive-plan/1','action':'materialize','root':str(root),'registry_sha256':_hash(lifecycle._read(_path(root,'state/owned-components/registry.json'))[0]),'index_sha256':_hash(lifecycle._read(_path(root,ARCHIVE_INDEX))[0]),'checkpoints':units}


def checkpoint_archive_plan(root,identifiers,output,destination=None,materialize=False):
    root=lifecycle._root(root);output=Path(output)
    if not output.is_absolute() or '..' in output.parts or output.exists() or output.is_relative_to(root):raise ValueError('Use a NEW external reviewed plan file')
    _anchors([output.parent])
    with lifecycle._lock(root):value=_materialize_payload(root,identifiers) if materialize else _archive_payload(root,identifiers,destination)
    output.parent.mkdir(parents=True,exist_ok=True);lifecycle._exclusive(output,_json(value))
    return {'ok':True,'dry_run':True,'action':value['action'],'plan_path':str(output),'sha256':_hash(lifecycle._read(output)[0]),'checkpoint_ids':list(value['checkpoints']),'host_files_changed':False}


def checkpoint_archive_apply(plan_path,expected_sha256,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit reviewed checkpoint archive/materialize intent required')
    plan_path=Path(plan_path)
    if not plan_path.is_absolute() or '..' in plan_path.parts:raise ValueError('Use the absolute reviewed plan path without traversal')
    _anchors([plan_path.parent]);raw=lifecycle._read(plan_path)[0]
    if _hash(raw)!=expected_sha256:raise ValueError('Reviewed checkpoint archive plan hash differs')
    plan=json.loads(raw);root=lifecycle._root(plan['root']);receipt=plan_path.with_name(plan_path.stem+'-receipt-'+uuid.uuid4().hex+'.json')
    if plan_path.is_relative_to(root):raise ValueError('Plan must remain outside the project')
    with lifecycle._lock(root):
        fresh=_materialize_payload(root,list(plan['checkpoints'])) if plan.get('action')=='materialize' else _archive_payload(root,list(plan['checkpoints']),plan.get('destination'))
        if fresh!=plan:raise ValueError('Checkpoint/registry/archive state changed since review')
        index=_archive_index(root);result={'ok':False,'action':plan['action'],'state':'copying','root':str(root),'checkpoint_ids':list(plan['checkpoints']),'original_checkpoint_bytes_changed':False,'host_files_changed':False,'automatic_replay':False,'receipt_path':str(receipt)}
        def journal():
            temporary=receipt.with_name(receipt.name+'.tmp');lifecycle._exclusive(temporary,_json(result));os.replace(temporary,receipt)
        journal()
        def unchanged_index_and_registry():
            current=_path(root,ARCHIVE_INDEX);digest=_hash(lifecycle._read(current)[0]) if current.exists() else None
            if digest!=plan['index_sha256'] or _hash(lifecycle._read(_path(root,'state/owned-components/registry.json'))[0])!=plan['registry_sha256']:raise ValueError('Checkpoint registry/archive index changed during copy; preserve originals')
        try:
            if plan['action']=='archive':
                base=_archive_root(root,plan['destination']);base.mkdir(parents=True,exist_ok=False);archive_id=uuid.uuid4().hex
                for identifier,unit in plan['checkpoints'].items():
                    target=base/'checkpoints'/identifier;target.mkdir(parents=True)
                    for name,row in unit['files'].items():
                        data=lifecycle._read(_path(root,'state/owned-components/checkpoints/'+identifier+'/'+name))[0]
                        if _hash(data)!=row['sha256'] or len(data)!=row['bytes']:raise ValueError('Checkpoint changed during archival')
                        lifecycle._exclusive(target/name,data)
                    if _unit(root,identifier,target)[1]!=unit['files']:raise ValueError('External archive copy differs')
                manifest={'schema_version':'archjia-checkpoint-archive/1','archive_id':archive_id,'original_root':str(root),'checkpoints':plan['checkpoints']};manifest_raw=_json(manifest);lifecycle._exclusive(base/'checkpoint-archive.json',manifest_raw)
                for identifier,unit in plan['checkpoints'].items():index['checkpoints'][identifier]={'component':unit['component'],'archive_root':str(base),'archive_id':archive_id,'manifest_sha256':_hash(manifest_raw)}
                unchanged_index_and_registry();_save(root,ARCHIVE_INDEX,index)
                for identifier in plan['checkpoints']:_archived_directory(root,identifier,index)
                result['state']='registered_external_copy_verified';journal()
                for identifier,unit in plan['checkpoints'].items():
                    folder=_path(root,'state/owned-components/checkpoints/'+identifier)
                    if _unit(root,identifier,folder)[1]!=unit['files']:raise ValueError('Local checkpoint changed before retirement')
                    for name,row in unit['files'].items():
                        path=_path(root,'state/owned-components/checkpoints/'+identifier+'/'+name)
                        if _hash(lifecycle._read(path)[0])!=row['sha256']:raise ValueError('Local checkpoint changed during retirement')
                        path.unlink()
                    folder.rmdir()
                result.update(state='archived',archive_root=str(base))
            else:
                for identifier,unit in plan['checkpoints'].items():
                    folder=_path(root,'state/owned-components/checkpoints/'+identifier);folder.mkdir(parents=True,exist_ok=True)
                    for name,row in unit['files'].items():
                        path=_path(root,'state/owned-components/checkpoints/'+identifier+'/'+name);data=lifecycle._read(Path(unit['source'])/name)[0]
                        if _hash(data)!=row['sha256']:raise ValueError('Archive changed during materialization')
                        if not path.exists():lifecycle._exclusive(path,data)
                        elif _hash(lifecycle._read(path)[0])!=row['sha256']:raise ValueError('Materialization target changed')
                    if _unit(root,identifier,folder)[1]!=unit['files']:raise ValueError('Materialized checkpoint differs')
                for identifier in plan['checkpoints']:index['checkpoints'].pop(identifier)
                unchanged_index_and_registry()
                if index['checkpoints']:_save(root,ARCHIVE_INDEX,index)
                else:_path(root,ARCHIVE_INDEX).unlink()
                result['state']='materialized'
            result['ok']=True;journal();return result
        except BaseException as error:
            result.update(state='incomplete_requires_review',error_type=type(error).__name__,error=str(error));journal();raise

def capture(root,component,paths,allowed_roots,reason='before owned component change'):
    root=lifecycle._root(root)
    if not isinstance(component,str) or not ID.fullmatch(component):raise ValueError('Invalid component identifier')
    anchors=_anchors(allowed_roots)
    if not isinstance(paths,list) or not 1<=len(paths)<=100:raise ValueError('Capture 1..100 explicit files')
    entries=[];seen=set()
    for value in paths:
        item=value if isinstance(value,dict) else {'path':str(value),'kind':'loader'}
        if set(item)-{'path','kind'}:raise ValueError('Unsupported component path fields')
        kind=item.get('kind','loader');path=_external(item['path'],anchors,kind);key=str(path).casefold()
        if key in seen:raise ValueError('Duplicate component path')
        seen.add(key);entries.append({'path':str(path),'kind':kind})
    with lifecycle._lock(root):
        registry=_registry(root);previous=registry['components'].get(component)
        for other_name,other in registry['components'].items():
            if other_name==component:continue
            checkpoint=_checkpoint(root,other.get('pending') or other['history'][-1])
            if seen.intersection(str(Path(x['path']).resolve()).casefold() for x in checkpoint['entries']):raise ValueError('A file is already tracked by another component; preserve one unambiguous owner')
        if previous:
            if previous.get('pending') or previous.get('pending_restore'):raise ValueError('A prior component change or restore requires inspection before another capture')
            expected={x['path']:x['state'] for x in previous.get('expected',[])}
            if set(expected)!={x['path'] for x in entries}:raise ValueError('Component path set changed; register a separate component')
            for entry in entries:
                current=_state(Path(entry['path']))
                if current['sha256']!=expected[entry['path']]['sha256'] or current['exists']!=expected[entry['path']]['exists']:raise ValueError('Component changed outside the recorded transaction; preserve and review')
        identifier=uuid.uuid4().hex;prefix='state/owned-components/checkpoints/'+identifier
        for index,entry in enumerate(entries):entry['before']=_backup(root,prefix+'/before-'+str(index)+'.bin',Path(entry['path']))
        record={'schema_version':'archjia-component-checkpoint/1','id':identifier,'component':component,'created_at':_now(),'reason':reason,
            'allowed_roots':[str(a) for a in anchors],'entries':entries,'state':'captured_before_change'}
        _save(root,prefix+'/checkpoint.json',record)
        component_record=previous or {'baseline':identifier,'history':[]}
        component_record['history'].append(identifier);component_record['pending']=identifier
        registry['components'][component]=component_record;_save(root,'state/owned-components/registry.json',registry)
    return {'ok':True,'component':component,'checkpoint_id':identifier,'baseline_id':component_record['baseline'],'captured_files':len(entries),'host_documents_changed':False}

def record_after(root,checkpoint_id,expected_sha256=None):
    root=lifecycle._root(root)
    with lifecycle._lock(root):
        record=_checkpoint(root,checkpoint_id);registry=_registry(root);component=registry['components'][record['component']]
        if component.get('pending_restore') or component.get('pending')!=checkpoint_id or record['state']!='captured_before_change':raise ValueError('This checkpoint is not the pending component transaction')
        anchors=_anchors(record['allowed_roots'])
        preflight=[]
        for entry in record['entries']:
            path=_external(entry['path'],anchors,entry['kind']);state=_state(path)
            if expected_sha256 is not None and state['sha256']!=expected_sha256.get(entry['path']):raise ValueError('Installed component differs from its reviewed expected digest')
            preflight.append(state)
        for index,entry in enumerate(record['entries']):
            path=_external(entry['path'],anchors,entry['kind'])
            entry['after']=_backup(root,'state/owned-components/checkpoints/'+checkpoint_id+'/after-'+str(index)+'.bin',path)
            if entry['after']['sha256']!=preflight[index]['sha256'] or entry['after']['exists']!=preflight[index]['exists']:raise ValueError('Installed component changed during verification')
        record.update(state='recorded',recorded_at=_now());component['pending']=None;component['active']={'checkpoint_id':checkpoint_id,'phase':'after'}
        component['expected']=[{'path':x['path'],'state':x['after']} for x in record['entries']]
        _save(root,'state/owned-components/checkpoints/'+checkpoint_id+'/checkpoint.json',record);_save(root,'state/owned-components/registry.json',registry)
    return {'ok':True,'component':record['component'],'checkpoint_id':checkpoint_id,'files_recorded':len(record['entries'])}

def snapshot_references(root):
    root=lifecycle._root(root);registry=_registry(root)
    if any(value.get('pending') or value.get('pending_restore') for value in registry['components'].values()):raise ValueError('A component transaction is pending; inspect it before taking a healthy snapshot')
    for record in registry['components'].values():
        if record.get('active'):_checkpoint(root,record['active']['checkpoint_id'])
    return [{'component':name,**record['active']} for name,record in sorted(registry['components'].items()) if record.get('active') and not record.get('pending')]

def status(root):
    root=lifecycle._root(root);registry=_registry(root);rows=[]
    for name,record in sorted(registry['components'].items()):
        expected=record.get('expected',[])
        if record.get('pending') and not expected:
            checkpoint=_checkpoint(root,record['pending']);expected=[{'path':x['path'],'state':x['before']} for x in checkpoint['entries']]
        source=_checkpoint(root,record.get('pending') or record['active']['checkpoint_id'])
        kinds={x['path']:x['kind'] for x in source['entries']};anchors=_anchors(source['allowed_roots'])
        rows.append({'component':name,'baseline':record['baseline'],'active':record.get('active'),'pending':record.get('pending'),'pending_restore':record.get('pending_restore'),'checkpoint_count':len(record['history']),
            'files':[{'path':x['path'],'expected_sha256':x['state']['sha256'],'current':_state(_external(x['path'],anchors,kinds[x['path']]))} for x in expected]})
    return {'ok':True,'components':rows,'pending_count':sum(bool(x.get('pending') or x.get('pending_restore')) for x in rows),'host_applications_inspected':False}

def _restore_plan(root,component,checkpoint_id=None,phase='before'):
    registry=_registry(root);registered=registry['components'].get(component)
    if not registered:raise ValueError('No component baseline is registered')
    if registered.get('pending') or registered.get('pending_restore'):raise ValueError('Component transaction is pending; inspect it before restore')
    identifier=checkpoint_id or registered['baseline']
    if identifier not in registered['history'] or phase not in ('before','after'):raise ValueError('Invalid component checkpoint/phase')
    record=_checkpoint(root,identifier)
    if record['component']!=component or record['state']!='recorded':raise ValueError('Component checkpoint is incomplete')
    anchors=_anchors(record['allowed_roots']);expected={x['path']:x['state'] for x in registered['expected']};changes=[]
    for entry in record['entries']:
        path=_external(entry['path'],anchors,entry['kind']);current=_state(path);wanted=entry[phase]
        if current['sha256']!=expected[entry['path']]['sha256'] or current['exists']!=expected[entry['path']]['exists']:raise ValueError('Component changed after deployment; no restore was performed')
        data=None
        if wanted['exists']:
            expected_prefix='state/owned-components/checkpoints/'+identifier+'/'
            if not isinstance(wanted.get('backup'),str) or not wanted['backup'].startswith(expected_prefix):raise ValueError('Component backup leaves its checkpoint')
            data=lifecycle._read(_checkpoint_directory(root,identifier)/Path(wanted['backup']).name)[0]
            if len(data)!=wanted['size'] or _hash(data)!=wanted['sha256']:raise ValueError('Component backup failed SHA-256 verification')
        changes.append({'path':str(path),'kind':entry['kind'],'current':current,'wanted':wanted,'data':data})
    return {'component':component,'checkpoint_id':identifier,'phase':phase,'changes':changes,'allowed_roots':record['allowed_roots']}

def plan_restore(root,component,checkpoint_id=None,phase='before'):
    root=lifecycle._root(root);plan=_restore_plan(root,component,checkpoint_id,phase)
    return {'ok':True,'dry_run':True,**{k:v for k,v in plan.items() if k!='changes'},'files':[{k:v for k,v in x.items() if k!='data'} for x in plan['changes']],'running_host_stopped':False,'restart_required':True}

def _replace(path,wanted,data,expected,identifier):
    current=_state(path)
    if current['sha256']!=expected['sha256'] or current['exists']!=expected['exists']:raise ValueError('Component destination changed during restore')
    if wanted['exists']:
        path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name('.'+path.name+'.ArchJIA-'+identifier+'.tmp')
        try:
            lifecycle._exclusive(temp,data)
            if 'mode' in wanted:temp.chmod(wanted['mode'])
            os.replace(temp,path)
        finally:
            if temp.exists():temp.unlink()
    elif current['exists']:path.unlink()

def _restore(root,component,checkpoint_id=None,phase='before'):
    plan=_restore_plan(root,component,checkpoint_id,phase);identifier=uuid.uuid4().hex;recovery=[]
    for index,entry in enumerate(plan['changes']):recovery.append({'path':entry['path'],'kind':entry['kind'],'before_restore':_backup(root,'state/owned-components/recovery/'+identifier+'/'+str(index)+'.bin',Path(entry['path']))})
    receipt={'schema_version':'archjia-component-restore/1','id':identifier,'component':component,'checkpoint_id':plan['checkpoint_id'],'phase':phase,'state':'executing','files':recovery,'restored':[],'created_at':_now()}
    _save(root,'state/owned-components/recovery/'+identifier+'/receipt.json',receipt)
    registry=_registry(root);registry['components'][component]['pending_restore']=identifier
    try:_save(root,'state/owned-components/registry.json',registry)
    except BaseException as error:
        receipt.update(state='incomplete_requires_review',error=str(error),external_writes_started=False)
        _save(root,'state/owned-components/recovery/'+identifier+'/receipt.json',receipt);raise
    try:
        for entry in plan['changes']:
            path=_external(entry['path'],_anchors(plan['allowed_roots']),entry['kind'])
            _replace(path,entry['wanted'],entry['data'],entry['current'],identifier)
            receipt['restored'].append(entry['path'])
            _save(root,'state/owned-components/recovery/'+identifier+'/receipt.json',receipt)
    except BaseException as error:
        recovered=[];conflicts=[];by_path={x['path']:x for x in plan['changes']};backups={x['path']:x['before_restore'] for x in recovery}
        for name in reversed(receipt['restored']):
            try:
                entry=by_path[name];before=backups[name];raw=lifecycle._read(_path(root,before['backup']))[0] if before['exists'] else None
                if raw is not None and _hash(raw)!=before['sha256']:raise ValueError('Recovery backup failed SHA-256')
                path=_external(name,_anchors(plan['allowed_roots']),entry['kind']);_replace(path,before,raw,entry['wanted'],identifier+'-recovery');recovered.append(name)
            except BaseException as recovery_error:conflicts.append({'path':name,'error':str(recovery_error)})
        if not conflicts:
            try:
                registry=_registry(root)
                if registry['components'][component].get('pending_restore')!=identifier:raise ValueError('Restore transaction marker changed; preserve for review')
                registry['components'][component].pop('pending_restore');_save(root,'state/owned-components/registry.json',registry)
            except BaseException as marker_error:conflicts.append({'path':'state/owned-components/registry.json','error':str(marker_error)})
        receipt.update(state='rolled_back' if not conflicts else 'incomplete_requires_review',error=str(error),recovered_files=recovered,recovery_conflicts=conflicts)
        _save(root,'state/owned-components/recovery/'+identifier+'/receipt.json',receipt);raise
    registry=_registry(root);registered=registry['components'][component]
    if registered.get('pending_restore')!=identifier:raise ValueError('Restore transaction marker changed; preserve recovery receipt')
    registered['active']={'checkpoint_id':plan['checkpoint_id'],'phase':phase};registered['expected']=[{'path':x['path'],'state':x['wanted']} for x in plan['changes']]
    registered.pop('pending_restore')
    try:_save(root,'state/owned-components/registry.json',registry)
    except BaseException as error:
        receipt.update(state='incomplete_requires_review',error=str(error),registry_commit_failed=True,automatic_replay=False)
        _save(root,'state/owned-components/recovery/'+identifier+'/receipt.json',receipt);raise
    receipt['state']='completed';_save(root,'state/owned-components/recovery/'+identifier+'/receipt.json',receipt)
    return {'ok':True,'component':component,'checkpoint_id':plan['checkpoint_id'],'phase':phase,'restored_files':receipt['restored'],'recovery_receipt':str(_path(root,'state/owned-components/recovery/'+identifier+'/receipt.json')),'running_host_stopped':False,'restart_required':True}

def restore(root,component,checkpoint_id=None,confirmed=False,phase='before'):
    if confirmed is not True:return plan_restore(root,component,checkpoint_id,phase)
    root=lifecycle._root(root)
    with lifecycle._lock(root):return _restore(root,component,checkpoint_id,phase)

def plan_all_baselines(root):
    root=lifecycle._root(root);registry=_registry(root)
    return [plan_restore(root,name) for name in sorted(registry['components'])]

def restore_all_baselines(root,confirmed=False):
    root=lifecycle._root(root)
    if confirmed is not True:return {'ok':True,'dry_run':True,'components':plan_all_baselines(root)}
    with lifecycle._lock(root):
        plans=plan_all_baselines(root)  # Preflight every component before writing any.
        identifier=uuid.uuid4().hex;relative='state/owned-components/recovery/'+identifier+'/group-receipt.json'
        receipt={'schema_version':'archjia-component-restore-group/1','id':identifier,'state':'executing','components_planned':[p['component'] for p in plans],
                 'completed':[],'created_at':_now(),'whole_group_atomic':False,'running_hosts_stopped':False,'models_changed':False}
        _save(root,relative,receipt)
        try:
            for plan in plans:
                receipt['current_component']=plan['component'];_save(root,relative,receipt)
                result=_restore(root,plan['component']);receipt['completed'].append(result);_save(root,relative,receipt)
        except BaseException as error:
            receipt.update(state='incomplete_requires_review',error_type=type(error).__name__,error=str(error),automatic_replay=False)
            _save(root,relative,receipt);raise
        receipt.update(state='completed');receipt.pop('current_component',None);_save(root,relative,receipt)
        return {'ok':True,'components':receipt['completed'],'group_receipt':str(_path(root,relative)),'whole_group_atomic':False,'running_hosts_stopped':False}
