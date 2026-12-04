"""Reviewed, file-by-file decommissioning of one portable ArchJIA installation.

Unknown files, mutable configuration, model data and running application memory
are outside the removal contract. A verified external backup precedes writes.
"""
from __future__ import annotations
import argparse,hashlib,json,os,re,shutil,subprocess,sys,tempfile,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import lifecycle,maintenance,owned_components

SCHEMA='archjia-remove-installation-plan/1'
PRESERVED_PREFIXES=('config/','state/','jobs/','_audit/','.codex/')
PRESERVED_FILES={'.mcp.json'}
MODEL_SUFFIXES=lifecycle.EXCLUDED_MODEL_SUFFIXES|{'.pdf'}

def encoded(value):return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode('utf-8')
def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def regular(path):
    for candidate in [*reversed(path.parents),path]:
        if lifecycle._linked(candidate):raise ValueError('Linked removal target or parent is refused: '+str(path))
    if not path.exists():return {'exists':False}
    if not path.is_file():raise ValueError('Removal target is not a regular file: '+str(path))
    before=path.stat()
    with path.open('rb') as stream:value=hashlib.file_digest(stream,'sha256').hexdigest()
    after=path.stat()
    if (before.st_ino,before.st_size,before.st_mtime_ns)!=(after.st_ino,after.st_size,after.st_mtime_ns):raise ValueError('File changed while hashing')
    return {'exists':True,'sha256':value,'bytes':before.st_size}

def outside(path,root,new=False):
    path=Path(path).absolute()
    if path==Path(path.anchor) or path.is_relative_to(root) or root.is_relative_to(path):raise ValueError('Use an explicit external path outside the installation, not an ancestor')
    for item in [*reversed(path.parents),path]:
        if lifecycle._linked(item):raise ValueError('External backup/plan path traverses a link')
    if new and path.exists():raise ValueError('Use a NEW external backup directory or plan file')
    return path

def manifest(root):
    path=lifecycle._safe_path(root,'package-manifest.json');raw=path.read_bytes();data=json.loads(raw)
    if data.get('schema_version')!='archjia-distribution/1' or data.get('product')!='ArchJIA' or not isinstance(data.get('files'),list):raise ValueError('An ArchJIA distribution manifest is required; unrecorded source directories are not removal targets')
    records={}
    for row in data['files']:
        name=row.get('path') if isinstance(row,dict) else None
        lifecycle._relative(name)
        if name.casefold() in records or not re.fullmatch('[0-9a-f]{64}',str(row.get('sha256',''))) or type(row.get('bytes')) is not int or row['bytes']<0:raise ValueError('Invalid or duplicate package ownership record')
        records[name.casefold()]={'path':name,'sha256':row['sha256'],'bytes':row['bytes']}
    return raw,data,list(records.values())

def scan(root):
    files=[];links=[]
    for parent,dirs,names in os.walk(root,followlinks=False):
        here=Path(parent)
        for name in list(dirs):
            p=here/name
            if lifecycle._linked(p):links.append(p);dirs.remove(name)
        for name in names:
            p=here/name
            (links if lifecycle._linked(p) else files).append(p)
    return files,links

def inventory(root,revoke_credential=False):
    if (root/'managed.json').is_file():return managed_inventory(root,revoke_credential)
    raw,data,records=manifest(root);remove=[];preserve=[];seen=set()
    for row in records:
        name=row['path'];path=lifecycle._safe_path(root,name);seen.add(name.casefold())
        if name.startswith(PRESERVED_PREFIXES) or name in PRESERVED_FILES:
            preserve.append({'path':name,'reason':'mutable configuration or project state'});continue
        if path.suffix.casefold() in MODEL_SUFFIXES:
            preserve.append({'path':name,'reason':'protected model/drawing suffix'});continue
        current=regular(path)
        if not current['exists']:preserve.append({'path':name,'reason':'already absent'});continue
        if current['sha256']!=row['sha256'] or current['bytes']!=row['bytes']:
            preserve.append({'path':name,'reason':'modified since distribution; no longer removable by this manifest'});continue
        remove.append({'path':name,**current,'kind':'package-payload'})
    for name in ('package-manifest.json','checksums.sha256'):
        path=lifecycle._safe_path(root,name)
        if path.is_file():remove.append({'path':name,**regular(path),'kind':'package-metadata'});seen.add(name.casefold())
    token=lifecycle._safe_path(root,'state/native/bridge-token')
    if revoke_credential and token.exists():
        cfg=load(lifecycle._safe_path(root,'state/native/bridge.json'))
        if cfg.get('protocol')!='archjia.bridge/1' or Path(cfg.get('token_file','')).resolve()!=token.resolve() or not re.fullmatch(rb'[0-9a-fA-F]{64}\s*',token.read_bytes()):raise ValueError('Credential does not belong to this installation; preserve it')
        remove.append({'path':'state/native/bridge-token',**regular(token),'kind':'credential'});seen.add('state/native/bridge-token')
    optional=safe_optional_files(root,raw)
    for row in optional:
        name=row['path'];seen.add(name.casefold());current=regular(root/name)
        if current.get('exists') and current['sha256']==row['sha256'] and current['bytes']==row['bytes']:remove.append({'path':name,**current,'kind':'optional-payload'})
        else:preserve.append({'path':name,'reason':'changed or absent optional payload'})
    files,links=scan(root);owned_links=[]
    for path in links:
        name=path.relative_to(root).as_posix();target=path.resolve(strict=False)
        if path.parent==root/'.agents/skills' and target==root/'skills'/path.name and (root/'skills'/path.name/'SKILL.md').is_file() and any(r['path']=='skills/'+path.name+'/SKILL.md' for r in records):
            owned_links.append({'path':name,'target':str(target)});continue
        preserve.append({'path':name,'reason':'unowned link; not followed'})
    for path in files:
        name=path.relative_to(root).as_posix()
        if name.casefold() not in seen:preserve.append({'path':name,'reason':'unlisted file or stable data'})
    return {'manifest_sha256':digest(raw),'version':data.get('version'),'files':sorted(remove,key=lambda x:(x['kind']=='package-metadata',x['path'])),'skill_links':sorted(owned_links,key=lambda x:x['path']),'preserved':sorted(preserve,key=lambda x:x['path'])}

def safe_optional_files(root,manifest_raw):
    path=lifecycle._safe_path(root,'state/optional-packs/registry.json')
    if not path.is_file():return []
    from package_layout import is_payload
    registry=load(path)
    if registry.get('schema_version')!='archjia-optional-installations/1' or registry.get('pending') or registry.get('base_manifest_sha256')!=digest(manifest_raw):raise ValueError('Optional ownership is pending or mismatched; preserve for review')
    result=[]
    for group,pack in registry['packs'].items():
        for row in pack['files']:
            if not is_payload(group,row['path']):raise ValueError('Optional ownership leaves its fixed namespace')
            lifecycle._relative(row['path']);result.append(row)
    if len({r['path'].casefold() for r in result})!=len(result):raise ValueError('Overlapping optional ownership')
    return result

def managed_inventory(root,revoke_credential=False):
    import managed_install
    base,record=managed_install.installation(root);active=load(root/'active.json');remove=[];links=[];preserve=[]
    for slot in sorted(record['slots']):
        managed_install.verify_slot(base,slot);folder=root/'versions'/slot;manifest_raw,data,rows=manifest(folder)
        for row in rows:
            name=row['path'];relative='versions/'+slot+'/'+name
            if name.startswith('config/') or Path(name).suffix.casefold() in MODEL_SUFFIXES:preserve.append({'path':relative,'reason':'stable configuration or protected model'});continue
            remove.append({'path':relative,**regular(folder/name),'kind':'managed-payload'})
        for name in ('managed-slot.json','package-manifest.json','checksums.sha256'):
            remove.append({'path':'versions/'+slot+'/'+name,**regular(folder/name),'kind':'package-metadata'})
        for name in ('config','jobs','state/native'):links.append({'path':'versions/'+slot+'/'+name,'target':str((folder/name).resolve()),'kind':'managed-data'})
    for name,expected in record.get('controller_files',{}).items():
        if name not in managed_install.CONTROLLER_FILES or not re.fullmatch('[0-9a-f]{64}',str(expected)):raise ValueError('Unsupported managed controller ownership path; stable data and models cannot be removal targets')
        lifecycle._relative(name);path=lifecycle._safe_path(root,name);current=regular(path)
        if current.get('exists') and current['sha256']==expected:remove.append({'path':name,**current,'kind':'managed-controller'})
        else:preserve.append({'path':name,'reason':'modified or absent controller'})
    if revoke_credential:
        path=root/'data/state/native/bridge-token'
        if path.exists():remove.append({'path':'data/state/native/bridge-token',**regular(path),'kind':'credential'})
    known={r['path'] for r in remove};known_links={r['path'] for r in links};files,all_links=scan(root)
    for path in files:
        name=path.relative_to(root).as_posix()
        if name not in known:preserve.append({'path':name,'reason':'stable data, controller journal, modified or unlisted file'})
    for path in all_links:
        name=path.relative_to(root).as_posix()
        if name not in known_links:preserve.append({'path':name,'reason':'unowned link; not followed'})
    return {'manifest_sha256':digest(encoded({'managed':record,'active':active})),'version':'managed-multi-slot','managed':True,'files':sorted(remove,key=lambda x:(x['kind']=='package-metadata',x['path'])),'skill_links':links,'preserved':preserve}

def uninstall_preview(root):
    if (root/'managed.json').is_file():
        import managed_install
        return {'managed':True,'components':owned_components.plan_all_baselines(root/'data'),'registrations':managed_install.registration_preview(root),'active':load(root/'active.json')}
    return maintenance.uninstall_loader(root)

def plan(root,backup_dir,revoke_credential=False,output=None):
    root=lifecycle._root(root);backup=outside(backup_dir,root,True)
    if (root/'managed-data.json').exists() or (root/'managed-slot.json').exists():raise ValueError('Select the managed installation root, not its data directory or an individual slot')
    current=inventory(root,revoke_credential);uninstall=uninstall_preview(root)
    result={'schema_version':SCHEMA,'id':uuid.uuid4().hex,'product':'ArchJIA','root':str(root),'backup_dir':str(backup),'revoke_credential':bool(revoke_credential),**current,
            'uninstall_preview_sha256':digest(encoded(uninstall)),'uninstall_preview':uninstall,'backup_required':True,'recursive_root_delete':False,'host_processes_stopped':False,
            'running_listener_credentials_revoked':False,'credential_scope':'Optional disk token removal only; running listeners retain memory until explicitly stopped/reloaded.','managed_payload_selected':current.get('managed',False)}
    raw=encoded(result);value={'ok':True,'dry_run':True,'plan_sha256':digest(raw),'remove_files':len(current['files']),'bytes':sum(x['bytes'] for x in current['files']),'preserved_files':len(current['preserved']),'backup_dir':str(backup),'plan':result}
    if output:
        target=outside(output,root,True)
        if target.is_relative_to(backup):raise ValueError('The plan must not pre-create the new backup directory')
        target.parent.mkdir(parents=True,exist_ok=True);lifecycle._exclusive(target,raw);value.update(plan_path=str(target));value.pop('plan')
    return value

def _copy_verified(source,target,wanted):
    if regular(source)!=wanted:raise ValueError('Backup source changed')
    target.parent.mkdir(parents=True,exist_ok=True)
    with source.open('rb') as inp,target.open('xb') as out:shutil.copyfileobj(inp,out,1024*1024)
    if regular(target)!=wanted:raise ValueError('External backup SHA-256 verification failed')

def _delete_file(path):path.unlink()

def _queue_external_worker(root,plan_path,sha256,backup):
    """The installing Python must exit before Windows can remove its DLLs."""
    worker=Path(tempfile.mkdtemp(prefix='ArchJIA removal worker ')).resolve();outside(worker,root)
    source_root=Path(__file__).resolve().parents[1];_,_,rows=manifest(source_root)
    copied=[]
    for row in rows:
        name=row['path']
        if not name.startswith(('scripts/','core/','runtime/python/')) and name not in ('LICENSE','NOTICE','THIRD_PARTY_NOTICES.md'):continue
        original=lifecycle._safe_path(source_root,name);observed=regular(original)
        if not observed.get('exists') or observed['sha256']!=row['sha256']:raise ValueError('External worker source differs from its package manifest')
        target=worker/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(original,target)
        if regular(target)!=observed:raise ValueError('External removal helper copy failed content/size verification')
        copied.append(name)
    python=worker/'runtime/python/python.exe';script=worker/'scripts/remove_installation.py'
    if not python.is_file() or not script.is_file():raise ValueError('External removal helper is incomplete; use another verified installation Python')
    log=worker/'worker.stdout.log';error=worker/'worker.stderr.log'
    with log.open('xb') as out,error.open('xb') as err:
        child=subprocess.Popen([str(python),'-B',str(script),'apply','--plan',str(plan_path),'--sha256',sha256,'--confirmed','--parent-pid',str(os.getpid())],stdout=out,stderr=err,cwd=str(worker),env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONIOENCODING':'utf-8'},creationflags=0x08000200 if os.name=='nt' else 0)
    result={'ok':True,'state':'external_worker_queued','removal_completed':False,'worker_pid':child.pid,'worker_directory':str(worker),'worker_result':str(worker/'worker-result.json'),'worker_log':str(log),'worker_error_log':str(error),'receipt_path':str(backup/'removal-receipt.json'),'scope':'Worker waits for this Python process to exit, then applies the same reviewed plan. Read the external receipt for the final outcome.','host_processes_stopped':False}
    (worker/'queued.json').write_bytes(encoded(result));return result

def apply(plan_path,sha256,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit removal intent is required; preview is the default')
    path=Path(plan_path).absolute();raw=path.read_bytes()
    if not re.fullmatch('[0-9a-f]{64}',str(sha256)) or digest(raw)!=sha256:raise ValueError('Reviewed removal plan SHA-256 differs')
    reviewed=json.loads(raw);root=lifecycle._root(reviewed['root']);outside(path,root)
    if reviewed.get('schema_version')!=SCHEMA or reviewed.get('product')!='ArchJIA' or not re.fullmatch('[0-9a-f]{32}',str(reviewed.get('id',''))):raise ValueError('Invalid removal plan')
    backup=outside(reviewed['backup_dir'],root,True)
    current=inventory(root,reviewed.get('revoke_credential') is True)
    for key in ('manifest_sha256','files','skill_links'):
        if current[key]!=reviewed.get(key):raise ValueError('Removal targets changed after preview; no writes')
    preview=uninstall_preview(root)
    if digest(encoded(preview))!=reviewed.get('uninstall_preview_sha256'):raise ValueError('Owned host component state changed after preview; no writes')
    if os.name=='nt' and Path(sys.executable).resolve().is_relative_to(root):return _queue_external_worker(root,path,sha256,backup)
    # Every deletion is based on the regenerated ownership inventory, never on
    # arbitrary paths added to a caller-edited plan with a newly computed hash.
    backup.mkdir(parents=True);receipt_path=backup/'removal-receipt.json'
    receipt={'schema_version':'archjia-remove-installation-receipt/1','id':reviewed['id'],'root':str(root),'plan_sha256':sha256,'ok':False,'state':'backing_up','backup_dir':str(backup),'backed_up':[],'removed_files':[],'removed_skill_links':[],
             'models_changed':False,'unknown_files_removed':False,'host_processes_stopped':False,'running_listener_credentials_revoked':False,'disk_credential_removed':False,'automatic_replay':False}
    def save():receipt_path.write_bytes(encoded(receipt))
    lifecycle._exclusive(backup/'reviewed-plan.json',raw);save()
    try:
        for row in current['files']:
            target=lifecycle._safe_path(root,row['path']);wanted={k:row[k] for k in ('exists','sha256','bytes')}
            _copy_verified(target,backup/'payload'/row['path'],wanted);receipt['backed_up'].append(row['path']);save()
        # Keep component baselines and recovery materials outside the install
        # even though their originals remain protected stable data in place.
        owned_state=root/('data/state/owned-components' if current.get('managed') else 'state/owned-components')
        if owned_state.exists():
            for source in sorted(owned_state.rglob('*')):
                relative=source.relative_to(root).as_posix();source=lifecycle._safe_path(root,relative)
                if source.is_file():_copy_verified(source,backup/'protected-state'/relative,regular(source))
        receipt['state']='backup_verified';save()
        # A restore/disable error cannot advance to any payload deletion.
        if current.get('managed'):
            import managed_install
            receipt['uninstall']=managed_install.deactivate(root,True)
        else:receipt['uninstall']=maintenance.uninstall_loader(root,True)
        receipt['state']='host_baselines_restored_and_project_disabled';save()
        for row in current['skill_links']:
            link=lifecycle._safe_path(root,row['path'].rsplit('/',1)[0])/Path(row['path']).name
            if not lifecycle._linked(link) or str(link.resolve(strict=False))!=row['target']:raise ValueError('Owned skill link changed during removal')
            if link.is_symlink():link.unlink()
            elif os.name=='nt':link.rmdir()
            else:raise ValueError('Unsupported reparse point; preserve it')
            receipt['removed_skill_links'].append(row['path']);save()
        receipt['state']='removing_payload';save()
        for row in current['files']:
            target=lifecycle._safe_path(root,row['path']);wanted={k:row[k] for k in ('exists','sha256','bytes')}
            if regular(target)!=wanted:raise ValueError('Payload changed after backup; stop for review')
            _delete_file(target);receipt['removed_files'].append(row['path'])
            if row['kind']=='credential':receipt['disk_credential_removed']=True
            save()
        directories={parent for row in current['files'] for parent in (root/row['path']).parents if parent!=root and parent.is_relative_to(root)}
        receipt['empty_directories_removed']=[]
        for directory in sorted(directories,key=lambda p:-len(p.parts)):
            lifecycle._safe_path(root,directory.relative_to(root).as_posix())
            if directory.is_dir():
                try:directory.rmdir();receipt['empty_directories_removed'].append(str(directory))
                except OSError:pass # Nonempty/locked directories are not recursively deleted.
        receipt.update(ok=True,state='owned_payload_removed',installation_root_removed=False,root_preserved=True,preserved_at_plan=current['preserved'],restart_or_listener_reload_required=True);save()
    except BaseException as error:
        receipt.update(state='incomplete_requires_review',error_type=type(error).__name__,error=str(error),replay_requires_new_review=True);save();raise
    return {'ok':True,'receipt_path':str(receipt_path),'removed_files':len(receipt['removed_files']),'removed_skill_links':len(receipt['removed_skill_links']),'verified_backup':str(backup),'root_preserved':True,'models_changed':False,'unknown_files_removed':False,'disk_credential_removed':receipt['disk_credential_removed'],'running_listener_credentials_revoked':False,'restart_or_listener_reload_required':True}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('preview');a.add_argument('--root',type=Path,default=ROOT);a.add_argument('--backup-dir',type=Path,required=True);a.add_argument('--output',type=Path,required=True);a.add_argument('--revoke-credential',action='store_true')
    a=sub.add_parser('apply');a.add_argument('--plan',type=Path,required=True);a.add_argument('--sha256',required=True);a.add_argument('--confirmed',action='store_true');a.add_argument('--parent-pid',type=int,default=0,help=argparse.SUPPRESS)
    a=p.parse_args()
    if a.action=='apply' and a.parent_pid and os.name=='nt':
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.OpenProcess.restype=ctypes.c_void_p;kernel.WaitForSingleObject.argtypes=(ctypes.c_void_p,ctypes.c_uint32);kernel.CloseHandle.argtypes=(ctypes.c_void_p,)
        handle=kernel.OpenProcess(0x100000,False,a.parent_pid)
        if handle:
            try:
                if kernel.WaitForSingleObject(handle,45000)!=0:raise ValueError('Invoking process is still using the runtime; no removal started')
            finally:kernel.CloseHandle(handle)
    return plan(a.root,a.backup_dir,a.revoke_credential,a.output) if a.action=='preview' else apply(a.plan,a.sha256,a.confirmed)
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'error_type':type(error).__name__,'error':str(error),'automatic_replay':False}
    if '--parent-pid' in sys.argv and (ROOT/'queued.json').is_file() and not (ROOT/'worker-result.json').exists():
        lifecycle._exclusive(ROOT/'worker-result.json',encoded(result))
    print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result['ok'] else 1)
