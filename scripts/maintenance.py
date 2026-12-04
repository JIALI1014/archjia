"""Reviewable project updates and reversible, owned-loader uninstallation."""
from __future__ import annotations
import argparse,ast,base64,hashlib,hmac,json,os,shutil,stat,subprocess,sys,tomllib,urllib.parse,urllib.request,uuid,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import lifecycle,owned_components

PURGE_SCOPES={'cache':('state/cache','state/discovery-cache','state/provider-cache'), 'snapshots':('state/snapshots',)}

def _profile_file(path,base):
    """Bind a known application-profile alias to one checked physical path."""
    path=Path(path).absolute();base=Path(base).absolute()
    physical_base=base.resolve()
    # Install receipts deliberately retain canonical paths after validating a
    # migrated profile alias. Accept that exact representation too; do not make
    # the preview depend on which spelling reached this boundary.
    if path.is_relative_to(base):relative=path.relative_to(base)
    elif path.is_relative_to(physical_base):relative=path.relative_to(physical_base)
    else:raise ValueError('Deployment path leaves the named application profile')
    physical=path.resolve()
    if not physical.is_relative_to(physical_base) or physical.relative_to(physical_base).as_posix().casefold()!=relative.as_posix().casefold():raise ValueError('A nested profile alias changed its destination; review it before removal')
    return owned_components._external(str(physical),owned_components._anchors([str(physical_base)]))

def _purge_file(path):
    if lifecycle._linked(path):raise ValueError('A purge file became linked')
    before=path.stat()
    if not stat.S_ISREG(before.st_mode):raise ValueError('Purge targets must be regular files')
    with path.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest()
    after=path.stat()
    if (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):raise ValueError('Purge file changed while hashing')
    return {'sha256':sha,'bytes':before.st_size}

def _purge_inventory(root,scopes):
    if not isinstance(scopes,list) or not scopes or len(set(scopes))!=len(scopes) or set(scopes)-set(PURGE_SCOPES):raise ValueError('Select explicit unique purge scopes: cache and/or snapshots')
    files=[];directories=[]
    for scope in scopes:
        for relative in PURGE_SCOPES[scope]:
            base=lifecycle._safe_path(root,relative)
            if not base.exists():continue
            if not base.is_dir():raise ValueError('Purge scope collides with a file')
            for folder,dirs,names in os.walk(base,followlinks=False):
                here=Path(folder);lifecycle._safe_path(root,here.relative_to(root).as_posix())
                directories.append(here.relative_to(root).as_posix())
                for name in dirs:
                    lifecycle._safe_path(root,(here/name).relative_to(root).as_posix())
                for name in names:
                    path=lifecycle._safe_path(root,(here/name).relative_to(root).as_posix())
                    if path.suffix.lower() in lifecycle.EXCLUDED_MODEL_SUFFIXES:raise ValueError('A model file was found inside a purge scope; preserve and review it')
                    if scope=='cache' and path.suffix.lower() in ('.py','.rb','.cs','.ps1','.dll','.exe'):raise ValueError('Executable/source found in a cache scope; preserve and review it')
                    files.append({'path':path.relative_to(root).as_posix(),**_purge_file(path),'scope':scope})
                    if len(files)>100000:raise ValueError('Purge review exceeds 100000 files')
    return sorted(files,key=lambda x:x['path']),sorted(set(directories),key=lambda x:(-x.count('/'),x))

def plan_purge(root,scopes):
    root=lifecycle._root(root)
    with lifecycle._lock(root):
        files,directories=_purge_inventory(root,scopes);identifier=uuid.uuid4().hex
        plan={'schema_version':'archjia-purge-plan/1','id':identifier,'product':'ArchJIA','root':str(root),'scopes':scopes,'files':files,'directories':directories,
            'bytes':sum(x['bytes'] for x in files),'models_source_runtime_and_third_party_installations_preserved':True,'requires_confirmed_and_plan_sha256':True}
        path=lifecycle._safe_path(root,'_audit/purge-plans/'+identifier+'.json');lifecycle._exclusive(path,lifecycle._json_bytes(plan))
    return {'ok':True,'dry_run':True,'plan_path':str(path),'plan_sha256':digest(path.read_bytes()),'files':len(files),'bytes':plan['bytes'],'scopes':scopes}

def purge(root,plan_path,expected_sha256,confirmed=False):
    if confirmed is not True or not isinstance(expected_sha256,str) or not lifecycle.HASH_PATTERN.fullmatch(expected_sha256):raise ValueError('Purge requires explicit confirmation and the reviewed plan SHA-256')
    root=lifecycle._root(root);path=Path(plan_path).absolute()
    if not path.is_relative_to(root/'_audit/purge-plans') or path.parent!=root/'_audit/purge-plans':raise ValueError('Use the project-owned saved purge plan')
    path=lifecycle._safe_path(root,path.relative_to(root).as_posix());raw=lifecycle._read(path)[0]
    if digest(raw)!=expected_sha256:raise ValueError('Purge plan changed after review')
    plan=json.loads(raw)
    if plan.get('schema_version')!='archjia-purge-plan/1' or plan.get('product')!='ArchJIA' or plan.get('root')!=str(root) or path.stem!=plan.get('id'):raise ValueError('Purge plan identity mismatch')
    receipt_path=lifecycle._safe_path(root,'_audit/purge-receipts/'+plan['id']+'.json')
    with lifecycle._lock(root):
        if receipt_path.exists():raise ValueError('Purge was already submitted; inspect the receipt instead of replaying it')
        current,directories=_purge_inventory(root,plan['scopes'])
        if current!=plan.get('files') or directories!=plan.get('directories'):raise ValueError('Purge targets changed; generate and review a new plan')
        receipt={'schema_version':'archjia-purge-receipt/1','id':plan['id'],'plan_sha256':expected_sha256,'state':'executing','removed_files':[],'removed_directories':[]}
        lifecycle._exclusive(receipt_path,lifecycle._json_bytes(receipt))
        try:
            for entry in current:
                target=lifecycle._safe_path(root,entry['path']);current_file=_purge_file(target)
                if current_file['sha256']!=entry['sha256'] or current_file['bytes']!=entry['bytes']:raise ValueError('Purge target changed during execution')
                target.unlink();receipt['removed_files'].append(entry['path'])
            for relative in directories:
                target=lifecycle._safe_path(root,relative)
                if target.exists():target.rmdir();receipt['removed_directories'].append(relative)
            receipt['state']='completed'
        except BaseException as error:
            receipt.update(state='incomplete_requires_review',error=str(error));receipt_path.write_bytes(lifecycle._json_bytes(receipt));raise
        receipt_path.write_bytes(lifecycle._json_bytes(receipt))
    return {'ok':True,'receipt_path':str(receipt_path),'removed_files':len(receipt['removed_files']),'removed_directories':len(receipt['removed_directories']),'review_manifest_preserved':True,'models_and_active_source_changed':False}

def digest(data):return hashlib.sha256(data).hexdigest()

def _canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')

def _https(url,hosts=None):
    parsed=urllib.parse.urlsplit(url)
    if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:raise ValueError('An explicit HTTPS URL without credentials or fragment is required')
    if hosts is not None and parsed.hostname.lower() not in hosts:raise ValueError('Update URL leaves configured hosts')
    return parsed.hostname.lower()

def fetch_https(url,limit,allowed_hosts):
    hosts={h.lower() for h in allowed_hosts};_https(url,hosts)
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,newurl):
            _https(newurl,hosts)
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    opener=urllib.request.build_opener(Redirect())
    with opener.open(urllib.request.Request(url,headers={'User-Agent':'ArchJIA-Updater/1'}),timeout=25) as reply:
        data=reply.read(limit+1)
    if len(data)>limit:raise ValueError('Remote artifact exceeds bounded download size')
    return data

def verify_feed_signature(feed,key):
    """Verify RFC 8017 RSASSA-PKCS1-v1_5 SHA-256 with an explicitly pinned public key."""
    if not isinstance(feed,dict) or feed.get('schema_version')!='archjia-release-feed/1' or feed.get('product')!='ArchJIA':raise ValueError('Invalid release feed')
    signature=feed.get('signature',{})
    if signature.get('algorithm')!='RSA-SHA256':raise ValueError('A signed RSA-SHA256 release feed is required')
    try:
        modulus=base64.b64decode(key['modulus_base64'],validate=True);exponent=base64.b64decode(key['exponent_base64'],validate=True)
        sig=base64.b64decode(signature['value_base64'],validate=True);n=int.from_bytes(modulus,'big');e=int.from_bytes(exponent,'big')
    except Exception as error:raise ValueError('Invalid pinned public key or signature encoding') from error
    bits=n.bit_length();size=(bits+7)//8
    if not 2048<=bits<=8192 or n%2!=1 or not 65537<=e<2**32 or e%2!=1 or len(sig)!=size or int.from_bytes(sig,'big')>=n:raise ValueError('Unsupported RSA public key/signature')
    message=_canonical({k:v for k,v in feed.items() if k!='signature'})
    encoded=pow(int.from_bytes(sig,'big'),e,n).to_bytes(size,'big')
    digest_info=bytes.fromhex('3031300d060960864801650304020105000420')+hashlib.sha256(message).digest()
    expected=b'\x00\x01'+b'\xff'*(size-len(digest_info)-3)+b'\x00'+digest_info
    if not hmac.compare_digest(encoded,expected):raise ValueError('Release signature does not match configured public key')
    return {'signature_verified':True,'algorithm':'RSA-SHA256','key_sha256':digest(_canonical(key)),'publisher_identity_independently_verified':False}

def configure_feed(root,url,key,artifact_hosts=None,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit configuration intent is required')
    host=_https(url);hosts=sorted({host,*[str(x).lower() for x in (artifact_hosts or [])]})
    if any(not re_host or '/' in re_host or ':' in re_host for re_host in hosts):raise ValueError('Use bare HTTPS hostnames')
    # Validate the public key shape without requiring a particular release to exist.
    n=int.from_bytes(base64.b64decode(key['modulus_base64'],validate=True),'big');e=int.from_bytes(base64.b64decode(key['exponent_base64'],validate=True),'big')
    if not 2048<=n.bit_length()<=8192 or n%2!=1 or e<65537 or e%2!=1:raise ValueError('Unsupported pinned public key')
    root=Path(root).resolve();value={'schema_version':'archjia-update-source/1','feed_url':url,'artifact_hosts':hosts,'public_key':key,'automatic_unattended_install':False}
    path=root/'config/update-source.json';path.parent.mkdir(parents=True,exist_ok=True)
    with lifecycle._lock(root):
        snapshot=lifecycle._make_snapshot(root,'before update source configuration')
        previous=digest(path.read_bytes()) if path.exists() else None
        lifecycle._atomic_replace(root,'config/update-source.json',_canonical(value),previous)
    return {'ok':True,'configured':True,'source':url,'key_sha256':digest(_canonical(key)),'snapshot':snapshot,'automatic_unattended_install':False}

def check_remote(root,fetcher=fetch_https):
    root=Path(root).resolve();path=root/'config/update-source.json'
    if not path.is_file():return {'ok':False,'code':'UPDATE_SOURCE_NOT_CONFIGURED','next_action':'Configure your own HTTPS feed URL and pinned RSA public key.'}
    config=json.loads(path.read_text(encoding='utf-8-sig'))
    if config.get('schema_version')!='archjia-update-source/1':raise ValueError('Invalid update source configuration')
    host=_https(config['feed_url']);raw=fetcher(config['feed_url'],1024*1024,[host]);feed=json.loads(raw.decode('utf-8-sig'))
    verified=verify_feed_signature(feed,config['public_key']);artifact=feed.get('artifact',{})
    _https(artifact.get('url',''),set(config['artifact_hosts']))
    size=artifact.get('size_bytes');sha=artifact.get('sha256','')
    if type(size) is not int or not 1<=size<=64*1024*1024 or not isinstance(sha,str) or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):raise ValueError('Invalid artifact size or SHA-256')
    if not isinstance(feed.get('version'),str) or not feed['version']:raise ValueError('Missing release version')
    return {'ok':True,'version':feed['version'],'channel':feed.get('channel'),'artifact':artifact,'source':config['feed_url'],**verified,'automatic_unattended_install':False}

def download_remote(root,confirmed=False,fetcher=fetch_https):
    if confirmed is not True:raise ValueError('Explicit download intent is required')
    root=Path(root).resolve();review=check_remote(root,fetcher)
    if not review['ok']:return review
    config=json.loads((root/'config/update-source.json').read_text(encoding='utf-8'));artifact=review['artifact']
    data=fetcher(artifact['url'],artifact['size_bytes'],config['artifact_hosts'])
    if len(data)!=artifact['size_bytes'] or digest(data)!=artifact['sha256']:raise ValueError('Downloaded artifact SHA-256/size mismatch')
    folder=root/'_audit/update-downloads'/uuid.uuid4().hex;folder.mkdir(parents=True);package=folder/'ArchJIA-update.zip';package.write_bytes(data)
    package_review,_=inspect_update(root,package,artifact['sha256'])
    if package_review['version']!=review['version']:raise ValueError('Signed feed and archive versions differ')
    (folder/'verified-feed.json').write_text(json.dumps(review,ensure_ascii=False,indent=2),encoding='utf-8')
    return {**review,'downloaded':True,'package':str(package),'archive_review':package_review,'applied':False}

def health_check(stage,python=None):
    stage=Path(stage);checks=[]
    for relative in lifecycle._inventory(stage)[0]:
        path=stage/relative
        if path.suffix.lower()=='.py':ast.parse(path.read_text(encoding='utf-8-sig'),filename=str(path));checks.append({'path':str(path.relative_to(stage)),'kind':'python-syntax'})
        elif path.suffix.lower()=='.json':json.loads(path.read_text(encoding='utf-8-sig'));checks.append({'path':str(path.relative_to(stage)),'kind':'json'})
        elif path.suffix.lower()=='.toml':tomllib.loads(path.read_text(encoding='utf-8-sig'));checks.append({'path':str(path.relative_to(stage)),'kind':'toml'})
    if (stage/'mcp/archjia_server.py').is_file():
        executable=Path(python) if python else ROOT/'runtime/python/python.exe'
        if not executable.is_file():executable=Path(sys.executable)
        code='import sys,json;sys.dont_write_bytecode=True;sys.path.insert(0,sys.argv[1]);import archjia_server as b;assert len(b.CATALOG)==len(b.SCHEMAS);print(json.dumps({"ok":True,"tools":len(b.CATALOG)}))'
        result=subprocess.run([str(executable),'-X','utf8','-B','-c',code,str(stage/'mcp')],capture_output=True,text=True,encoding='utf-8',timeout=30,cwd=stage)
        if result.returncode:raise ValueError('Staged broker health failed: '+result.stderr[-2000:])
        checks.append({'kind':'broker-import-and-catalog','result':json.loads(result.stdout)})
    return {'ok':True,'checks':checks,'models_or_hosts_opened':False,'scope':'syntax, configuration formats and broker catalog import; not live application readiness'}

def stage_update(root,package,expected_sha256):
    root=Path(root).resolve();review,files=inspect_update(root,package,expected_sha256)
    directory=root/'_audit/update-staging'/uuid.uuid4().hex;directory.mkdir(parents=True)
    for relative in lifecycle._inventory(root)[0]:
        source=lifecycle._safe_path(root,relative,managed=True);target=directory/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
    for relative,data in files.items():
        target=directory/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    health=health_check(directory,root/'runtime/python/python.exe')
    return {**review,'stage_path':str(directory),'health':health,'active_installation_changed':False},files

def rollback_update(root,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit rollback intent is required')
    root=Path(root).resolve();state=json.loads((root/'state/update-state.json').read_text(encoding='utf-8'))
    result=lifecycle.rollback(state['previous_healthy_snapshot'],root)
    # Delete only exact, unchanged files newly installed by this update. Later
    # user changes remain present and are reported for review.
    removed=[];preserved=[]
    with lifecycle._lock(root):
        for relative,expected in state.get('added_files',{}).items():
            path=lifecycle._safe_path(root,relative,managed=True)
            if not path.exists():continue
            if path.is_file() and digest(path.read_bytes())==expected:path.unlink();removed.append(relative)
            else:preserved.append(relative)
    return {**result,'removed_update_additions':removed,'later_changes_preserved':preserved,'host_applications_restarted':False}

def migrate_config(root,migration,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit reviewed configuration migration is required')
    if not isinstance(migration,dict) or set(migration)-{'schema_version','path','from_schema','to_schema','defaults'} or migration.get('schema_version')!='archjia-config-migration/1':raise ValueError('Invalid configuration migration')
    relative=migration.get('path','')
    if not relative.startswith('config/') or not relative.endswith('.json'):raise ValueError('Migrate only an owned config JSON')
    defaults=migration.get('defaults')
    if not isinstance(defaults,dict) or 'schema_version' in defaults or not isinstance(migration.get('to_schema'),str):raise ValueError('Migration requires additive defaults and an explicit destination schema')
    root=Path(root).resolve();path=lifecycle._safe_path(root,relative,managed=True)
    raw=path.read_bytes();current=json.loads(raw.decode('utf-8-sig'))
    if current.get('schema_version')!=migration.get('from_schema'):raise ValueError('Configuration schema changed; review migration again')
    def merge(target,source):
        for key,value in source.items():
            if key not in target:target[key]=value
            elif isinstance(target[key],dict) and isinstance(value,dict):merge(target[key],value)
    merge(current,defaults);current['schema_version']=migration['to_schema']
    with lifecycle._lock(root):
        snapshot=lifecycle._make_snapshot(root,'before declared configuration migration')
        lifecycle._atomic_replace(root,relative,_canonical(current),digest(raw))
    return {'ok':True,'path':str(path),'snapshot':snapshot,'user_overrides_preserved':True,'schema_version':migration['to_schema']}

def inspect_update(root,package,expected_sha256=None):
    root=Path(root).resolve();package=Path(package).resolve();raw=package.read_bytes()
    if len(raw)>64*1024*1024:raise ValueError('Update package exceeds 64 MiB code-only limit')
    archive_hash=digest(raw)
    if expected_sha256 and archive_hash!=expected_sha256.lower():raise ValueError('Update archive SHA-256 mismatch')
    with zipfile.ZipFile(package) as archive:
        names=archive.namelist()
        if len(names)!=len(set(names)):raise ValueError('Duplicate ZIP members')
        if 'archjia-update.json' not in names:raise ValueError('Missing archjia-update.json')
        manifest=json.loads(archive.read('archjia-update.json'))
        if manifest.get('schema_version')!='archjia-update/1' or not isinstance(manifest.get('files'),dict):raise ValueError('Invalid update manifest')
        records=manifest['files']
        if not records or len(records)>2000:raise ValueError('Invalid update file count')
        if len({key.casefold() for key in records})!=len(records):raise ValueError('Case-colliding update files')
        if set(names)!={'archjia-update.json',*records}:raise ValueError('Archive contains undeclared files')
        files={};total=0
        for relative,expected in records.items():
            path=lifecycle._safe_path(root,relative,managed=True)
            if relative.startswith('config/') or relative in ('.mcp.json','.codex/config.toml'):raise ValueError('Persistent configuration must be preserved; use a separately reviewed configuration migration')
            member=archive.getinfo(relative)
            if member.file_size>5*1024*1024 or member.external_attr>>16 & 0o170000==0o120000:raise ValueError('Linked or excessive update member')
            data=archive.read(relative);total+=len(data)
            if total>64*1024*1024 or digest(data)!=expected:raise ValueError('Update member digest mismatch')
            files[relative]=data
    return {'ok':True,'version':manifest.get('version'),'archive_sha256':archive_hash,
        'files':[{'path':p,'sha256':digest(b),'bytes':len(b)} for p,b in files.items()],
        'source_identity_verified':False,'requires_reviewed_source':True},files

def apply_update(root,package,expected_sha256,confirmed=False):
    if confirmed is not True or not expected_sha256:raise ValueError('An explicitly confirmed update and expected archive SHA-256 are required')
    root=Path(root).resolve();review,files=stage_update(root,package,expected_sha256)
    with lifecycle._lock(root):
        snapshot=lifecycle._make_snapshot(root,'before code update')
        previous={relative:lifecycle._safe_path(root,relative,managed=True).read_bytes() if lifecycle._safe_path(root,relative,managed=True).is_file() else None for relative in files}
        changed=[]
        try:
            for relative,data in files.items():
                lifecycle._atomic_replace(root,relative,data,digest(previous[relative]) if previous[relative] is not None else None);changed.append(relative)
            post=health_check(root,root/'runtime/python/python.exe')
        except Exception:
            for relative in reversed(changed):
                path=lifecycle._safe_path(root,relative,managed=True)
                if previous[relative] is None:
                    if path.is_file() and digest(path.read_bytes())==digest(files[relative]):path.unlink()
                    else:raise RuntimeError('Update recovery requires review; a new file changed after installation')
                else:lifecycle._atomic_replace(root,relative,previous[relative],digest(files[relative]))
            raise
        receipt={**review,'applied':True,'snapshot':snapshot,'post_switch_health':post,'host_applications_restarted':False,'models_changed':False,'restart_required':True,'persistent_config_preserved':True}
        state=root/'state/update-state.json';state.write_text(json.dumps({'schema_version':'archjia-update-state/1','active_version':review['version'],'active_code_slot':review['stage_path'],'previous_healthy_snapshot':snapshot['snapshot_id'],'last_transaction':'committed','restart_required':True,'added_files':{p:digest(files[p]) for p in changed if previous[p] is None}},indent=2),encoding='utf-8')
    return receipt

def uninstall_loader(root,confirmed=False):
    root=lifecycle._root(root)
    component_plans=owned_components.plan_all_baselines(root)
    tracked={Path(entry['path']).resolve() for plan in component_plans for entry in plan['files']}
    path=root/'state/native/deployment.json'
    receipt=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    loader=Path(receipt['loader']) if receipt.get('loader') else None
    owned=False
    if loader and loader.is_file():
        expected_base=Path(os.environ.get('APPDATA',''))/'SketchUp'
        loader=_profile_file(loader,expected_base)
        if loader.name!='archjia_bridge.rb':raise ValueError('Deployment points outside the owned loader location')
        owned=loader.resolve() in tracked or (loader.read_text(encoding='utf-8-sig').startswith('# ArchJIA owned SketchUp entry point.') and digest(loader.read_bytes())==receipt.get('loader_sha256'))
        if not owned:raise ValueError('Loader was modified; preserve it for manual review')
    revit_receipt=root/'state/native/revit-deployment.json';revit=None
    if revit_receipt.is_file():
        deployed=json.loads(revit_receipt.read_text(encoding='utf-8'));candidate=Path(deployed['manifest'])
        base=Path(os.environ.get('APPDATA',''))/'Autodesk/Revit/Addins'
        if not candidate.resolve().is_relative_to(base.resolve()) or candidate.name!='ArchJIA.Revit.addin':raise ValueError('Revit manifest leaves the owned profile location')
        if candidate.is_file():
            candidate=_profile_file(candidate,base)
            if candidate.resolve() not in tracked and digest(candidate.read_bytes())!=deployed.get('manifest_sha256'):raise ValueError('Revit manifest changed; preserved for review')
            revit=candidate
    extras=[];known={p.resolve() for p in (loader,revit) if p}
    for record in (root/'state/native/deployments').glob('*.json'):
        item=json.loads(record.read_text(encoding='utf-8'));host=item.get('host')
        if host not in ('sketchup','revit','rhino','blender'):raise ValueError('Unknown owned deployment host')
        candidate=Path(item['loader' if host=='sketchup' else 'manifest' if host=='revit' else 'entry'])
        if candidate.resolve() in known or not candidate.is_file():continue
        base=Path(os.environ.get('APPDATA',''))/({'sketchup':'SketchUp','revit':'Autodesk/Revit/Addins','rhino':'McNeel/Rhinoceros','blender':'Blender Foundation/Blender'}[host])
        candidate=_profile_file(candidate,base)
        name={'sketchup':'archjia_bridge.rb','revit':'ArchJIA.Revit.addin','rhino':'ArchJIA-start.py','blender':'__init__.py'}[host]
        key='loader_sha256' if host=='sketchup' else 'manifest_sha256' if host=='revit' else 'entry_sha256'
        if host=='blender' and candidate.parent.name!='archjia_native_bridge':raise ValueError('Unexpected Blender add-on path')
        if not candidate.resolve().is_relative_to(base.resolve()) or candidate.name!=name or (candidate.resolve() not in tracked and digest(candidate.read_bytes())!=item.get(key)):raise ValueError('Additional owned deployment changed; preserved for review')
        known.add(candidate.resolve());extras.append(candidate)
    result={'ok':True,'dry_run':not confirmed,'owned_loader_found':owned,'loader':str(loader) if loader else None,'owned_revit_manifest':str(revit) if revit else None,'additional_owned_entries':[str(p) for p in extras],'component_baselines':component_plans,'project_data_preserved':True,'running_host_stopped':False}
    if confirmed:
        result['restored_components']=owned_components.restore_all_baselines(root,confirmed=True)
        result['disable']=lifecycle.disable(root)
        if owned and loader.resolve() not in tracked:
            target=root/'_audit/uninstalled-loaders'/uuid.uuid4().hex/'archjia_bridge.rb';target.parent.mkdir(parents=True)
            loader.replace(target);result['loader_backup']=str(target)
        if revit and revit.resolve() not in tracked:
            target=root/'_audit/uninstalled-loaders'/uuid.uuid4().hex/revit.name;target.parent.mkdir(parents=True)
            revit.replace(target);result['revit_manifest_backup']=str(target)
        for entry in extras:
            if entry.resolve() in tracked:continue
            target=root/'_audit/uninstalled-loaders'/uuid.uuid4().hex/entry.name;target.parent.mkdir(parents=True)
            entry.replace(target);result.setdefault('additional_backups',[]).append(str(target))
    return result

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--action',choices=['status','repair','inspect-update','stage-update','update','configure-source','check-remote','download-remote','update-remote','rollback-update','migrate-config','uninstall','component-restore','component-status','purge-plan','purge'],default='status')
    parser.add_argument('--package',type=Path);parser.add_argument('--sha256');parser.add_argument('--confirmed',action='store_true');parser.add_argument('--feed-url');parser.add_argument('--public-key',type=Path);parser.add_argument('--artifact-host',action='append',default=[]);parser.add_argument('--migration',type=Path)
    parser.add_argument('--component');parser.add_argument('--checkpoint');parser.add_argument('--phase',choices=['before','after'],default='before');parser.add_argument('--purge-scope',action='append',choices=sorted(PURGE_SCOPES));parser.add_argument('--purge-plan',type=Path);args=parser.parse_args()
    if args.action=='status':return {'ok':True,'update_source':'reviewed local ZIP or explicitly configured signed HTTPS feed','remote_source_configured':(ROOT/'config/update-source.json').is_file(),'automatic_remote_updates':False,'project':str(ROOT),'loader':uninstall_loader(ROOT)}
    if args.action=='inspect-update':return inspect_update(ROOT,args.package,args.sha256)[0]
    if args.action=='stage-update':return stage_update(ROOT,args.package,args.sha256)[0]
    if args.action=='update':return apply_update(ROOT,args.package,args.sha256,args.confirmed)
    if args.action=='configure-source':return configure_feed(ROOT,args.feed_url,json.loads(args.public_key.read_text(encoding='utf-8-sig')),args.artifact_host,args.confirmed)
    if args.action=='check-remote':return check_remote(ROOT)
    if args.action in ('download-remote','update-remote'):
        result=download_remote(ROOT,args.confirmed)
        if args.action=='update-remote' and result.get('ok'):
            result['update']=apply_update(ROOT,result['package'],result['artifact']['sha256'],args.confirmed)
        return result
    if args.action=='rollback-update':return rollback_update(ROOT,args.confirmed)
    if args.action=='migrate-config':return migrate_config(ROOT,json.loads(args.migration.read_text(encoding='utf-8-sig')),args.confirmed)
    if args.action=='uninstall':return uninstall_loader(ROOT,args.confirmed)
    if args.action=='component-status':return owned_components.status(ROOT)
    if args.action=='component-restore':return owned_components.restore(ROOT,args.component,args.checkpoint,args.confirmed,args.phase)
    if args.action=='purge-plan':return plan_purge(ROOT,args.purge_scope)
    if args.action=='purge':return purge(ROOT,args.purge_plan,args.sha256,args.confirmed)
    subprocess.run([str(ROOT/'runtime/python/python.exe'),'-B',str(ROOT/'scripts/setup.py'),'--skills'],check=True)
    from scripts import connect_hosts
    deployment=connect_hosts.deploy(connect_hosts.DEFAULT_HOSTS,ROOT)
    return {'ok':deployment['ok'],'exit_code':deployment.get('exit_code',0 if deployment['ok'] else 1),'repaired':'Project configuration, skills and owned host loaders','deployment':deployment,'host_documents_changed':False}

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as exc:result={'ok':False,'error':str(exc)}
    print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(result.get('exit_code',int(result.get('ok') is False)))
