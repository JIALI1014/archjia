"""Review, apply and roll back active references after moving one ArchJIA project.

This does not copy/delete the project, launch hosts, modify models, rewrite old
jobs or migrate a different user's installation. Run it from the moved copy.
"""
from __future__ import annotations
import argparse,ast,base64,copy,hashlib,io,json,os,re,stat,subprocess,sys,tokenize,tomllib,uuid
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SCHEMA='archjia-relocation-plan/1'

def sha(raw):return hashlib.sha256(raw).hexdigest()
def now():return datetime.now(timezone.utc).isoformat()
def encoded(value):return (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
def load(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def linked(path):return path.is_symlink() or (hasattr(path,'is_junction') and path.is_junction())
def safe(path,allow_link=False):
    path=Path(path).absolute()
    for parent in reversed(path.parents):
        if linked(parent):raise ValueError('Linked parent refused: '+str(parent))
    if linked(path) and not allow_link:raise ValueError('Linked file refused: '+str(path))
    return path
def state(path):
    path=safe(path,True)
    if linked(path):return {'kind':'link','target':str(path.resolve(strict=False))}
    if not path.exists():return {'kind':'missing'}
    if not path.is_file():raise ValueError('Regular file or owned skill link required: '+str(path))
    raw=path.read_bytes()
    if len(raw)>64*1024*1024:raise ValueError('Active file exceeds 64 MiB: '+str(path))
    return {'kind':'file','sha256':sha(raw),'size':len(raw),'mode':stat.S_IMODE(path.stat().st_mode)}
def same(a,b):
    if a['kind']!=b['kind']:return False
    if a['kind']=='file':return a['sha256']==b['sha256']
    if a['kind']=='link':return Path(a['target'])==Path(b['target'])
    return True
def relocated(value,old,new):
    if not isinstance(value,str) or not Path(value).is_absolute():return value
    try:return str(new/Path(value).relative_to(old))
    except ValueError:return value
def paths(value,old,new):
    if isinstance(value,dict):return {k:paths(v,old,new) for k,v in value.items()}
    if isinstance(value,list):return [paths(v,old,new) for v in value]
    return relocated(value,old,new)

def loader_bytes(raw,old,new):
    """Only owned loaders and individual absolute string literals may change."""
    text=raw.decode('utf-8-sig')
    if '# ArchJIA owned ' not in text or 'entry point.' not in text and 'session launcher.' not in text:return raw
    lines=text.splitlines(keepends=True);changes=[]
    try:
        for item in tokenize.generate_tokens(io.StringIO(text).readline):
            if item.type!=tokenize.STRING:continue
            try:value=ast.literal_eval(item.string)
            except (SyntaxError,ValueError):continue
            mapped=relocated(value,old,new)
            if mapped!=value:changes.append((item.start,item.end,repr(mapped)))
    except (tokenize.TokenError,IndentationError):
        # Legacy Ruby loaders use a plain quoted project root.
        for match in re.finditer(r"(['\"])(?:[^\\\n]|\\.)*?\1",text):
            try:value=ast.literal_eval(match.group())
            except (SyntaxError,ValueError):continue
            mapped=relocated(value,old,new)
            if mapped!=value:text=text[:match.start()]+json.dumps(mapped.replace('\\','/'),ensure_ascii=False)+text[match.end():];return text.encode('utf-8')
        return raw
    for start,end,replacement in reversed(changes):
        if start[0]!=end[0]:raise ValueError('Multiline loader path requires review')
        i=start[0]-1;lines[i]=lines[i][:start[1]]+replacement+lines[i][end[1]:]
    return ''.join(lines).encode('utf-8') if changes else raw

class Planner:
    def __init__(self,root,old,folder):
        self.root=safe(root).resolve();self.old=Path(old).absolute();self.folder=Path(folder).absolute();self.ops=[];self.notes=[];self.payload={};self.slot_map={};self.aliases=[];self.pair_file=None
        if self.root==Path(self.root.anchor) or self.old==Path(self.old.anchor) or self.root==self.old:raise ValueError('Declare distinct exact project roots')
        from core.relocation import recovery_path,present,SCHEMA as GATE_SCHEMA
        if present(recovery_path(self.root)):
            existing=load(safe(recovery_path(self.root)))
            if existing.get('schema_version')!=GATE_SCHEMA or existing.get('recovery_required') is True:raise ValueError('RELOCATION_RECOVERY_REQUIRED: inspect the incomplete migration receipt before preparing another migration')
        if not self.folder.is_relative_to(self.root/'state/relocations') or self.folder.exists():raise ValueError('Use a new project-private state/relocations directory')
        safe(self.folder)
        if load(safe(self.root/'config/archjia.json')).get('product')!='ArchJIA':raise ValueError('Project identity is not ArchJIA')
        cfg=load(safe(self.root/'state/native/bridge.json'));self.token=safe(self.root/'state/native/bridge-token');credential=self.token.read_bytes()
        if cfg.get('protocol')!='archjia.bridge/1' or Path(cfg.get('token_file',''))!=self.old/'state/native/bridge-token':raise ValueError('Native reference must match the declared previous root exactly')
        if not re.fullmatch(rb'[0-9a-fA-F]{64}\s*',credential):raise ValueError('Invalid copied native credential')
        previous=self.old/'state/native/bridge-token'
        if previous.is_file() and previous.read_bytes()!=credential:raise ValueError('Old and copied credentials differ; do not merge projects')
        self.token_sha=sha(credential)
    def write(self,path,raw,reason):
        path=safe(path);before=state(path)
        if before['kind']=='link':raise ValueError('File redirects through a link')
        if before['kind']=='file' and before['sha256']==sha(raw):return
        key=str(path).casefold()
        if key in self.payload:
            if self.payload[key]!=raw:raise ValueError('Conflicting active references: '+str(path))
            return
        self.payload[key]=raw;self.ops.append({'kind':'file','path':str(path),'before':before,'after':{'kind':'file','sha256':sha(raw),'size':len(raw)},'reason':reason})
    def json(self,path,value,reason):self.write(path,encoded(value),reason)
    def config(self):
        native=self.root/'state/native/bridge.json';cfg=load(native);updated=copy.deepcopy(cfg)
        updated['token_file']=str(self.token);updated['script_roots']=[relocated(x,self.old,self.root) for x in cfg['script_roots']]
        if any(not Path(p).is_absolute() or not Path(p).is_dir() for p in updated['script_roots']):raise ValueError('All migrated script roots must exist')
        self.json(native,updated,'Native token pointer and script roots; credential unchanged')
        for name in ('config/archjia.json','config/host-paths.json','config/backends.json'):
            path=self.root/name
            if path.is_file():self.json(path,paths(load(path),self.old,self.root),'Active project configuration path values')
        mcp=self.root/'.mcp.json'
        if mcp.is_file():
            value=load(mcp);server=value.get('mcpServers',{}).get('archjia')
            if not isinstance(server,dict):raise ValueError('Owned project MCP entry missing')
            for key in ('command','args','cwd'): 
                if key in server:server[key]=paths(server[key],self.old,self.root)
            for key in ('ARCHJIA_PROJECT_ROOT','ARCHJIA_BRIDGE_CONFIG'):
                if key in server.get('env',{}):server['env'][key]=relocated(server['env'][key],self.old,self.root)
            self.json(mcp,value,'Only ArchJIA MCP command/arguments/cwd and explicit path environment')
        toml=self.root/'.codex/config.toml'
        if toml.is_file():
            text=toml.read_text(encoding='utf-8-sig');parsed=tomllib.loads(text);owned=parsed.get('mcp_servers',{}).get('archjia',{})
            header=re.search(r'(?m)^\[mcp_servers\.archjia\][ \t]*\r?\n',text)
            if not header and owned:raise ValueError('Nonstandard owned TOML table; preserved for review')
            if header:
                end=re.search(r'(?m)^\[',text[header.end():]);stop=header.end()+end.start() if end else len(text);block=text[header.end():stop]
                for key in ('command','args','cwd'):
                    if key in owned:
                        value=paths(owned[key],self.old,self.root)
                        block=re.sub(r'(?m)^'+key+r'\s*=.*$',lambda _:key+' = '+json.dumps(value,ensure_ascii=False),block)
                text=text[:header.end()]+block+text[stop:]
            environment=owned.get('env',{})
            if not isinstance(environment,dict):raise ValueError('Owned MCP environment must be a TOML table')
            known={name:relocated(environment[name],self.old,self.root) for name in ('ARCHJIA_PROJECT_ROOT','ARCHJIA_BRIDGE_CONFIG') if name in environment}
            if any(known[name]!=environment[name] for name in known):
                env_header=re.search(r'(?m)^\[mcp_servers\.archjia\.env\][ \t]*\r?\n',text)
                if not env_header:raise ValueError('Nonstandard owned MCP env layout; use the standard [mcp_servers.archjia.env] table before relocation')
                end=re.search(r'(?m)^\[',text[env_header.end():]);stop=env_header.end()+end.start() if end else len(text);block=text[env_header.end():stop]
                for name,value in known.items():
                    if value==environment[name]:continue
                    pattern=r'(?m)^(?:'+name+r'|"'+name+r'"|\''+name+r'\')\s*=.*$'
                    block,count=re.subn(pattern,lambda _:name+' = '+json.dumps(value,ensure_ascii=False),block)
                    if count!=1:raise ValueError('Nonstandard owned MCP environment key; preserved for review: '+name)
                text=text[:env_header.end()]+block+text[stop:]
            tomllib.loads(text);self.write(toml,text.encode('utf-8'),'Only standard ArchJIA MCP TOML table')
    def skills(self):
        directory=self.root/'.agents/skills'
        if not directory.exists():return
        safe(directory)
        for path in directory.iterdir():
            if not linked(path):self.notes.append('Preserved non-link skill entry: '+str(path));continue
            target=path.resolve(strict=False);wanted=self.root/'skills'/path.name
            if target==wanted:continue
            if target!=self.old/'skills'/path.name:self.notes.append('Preserved external skill link: '+str(path));continue
            if not (wanted/'SKILL.md').is_file():raise ValueError('Moved skill source missing: '+str(wanted))
            self.ops.append({'kind':'link','path':str(path),'before':state(path),'after':{'kind':'link','target':str(wanted)},'reason':'Owned project skill link, exact previous target'})
    def revit(self,raw):
        import xml.etree.ElementTree as ET
        tree=ET.fromstring(raw);addin=tree.find('AddIn')
        if len(tree.findall('AddIn'))!=1 or addin is None or addin.findtext('VendorId')!='AJIA' or addin.findtext('FullClassName')!='ArchJIA.Revit.BridgeApplication':raise ValueError('Invalid owned Revit manifest')
        assembly=Path(addin.findtext('Assembly',''))
        try:relative=assembly.relative_to(self.old/'state/native/revit-slots')
        except ValueError:return raw
        if len(relative.parts)!=3 or relative.name!='ArchJIA.Revit.dll':raise ValueError('Unexpected immutable Revit slot layout')
        old_slot=self.root/'state/native/revit-slots'/relative.parent
        config=load(old_slot/'bridge.json');config['token_file']=str(self.token);config['script_roots']=[relocated(x,self.old,self.root) for x in config['script_roots']]
        config_raw=encoded(config);dll=old_slot/'ArchJIA.Revit.dll';new_slot=old_slot.parent/(sha(dll.read_bytes())[:16]+'-'+sha(config_raw)[:16])
        if new_slot==old_slot:raise ValueError('Revit slot did not change during relocation')
        for name in ('ArchJIA.Revit.dll','ArchJIA.Revit.deps.json','bridge.json'):
            source=old_slot/name
            if not source.is_file():continue
            target=new_slot/name;data=config_raw if name=='bridge.json' else source.read_bytes()
            if target.exists() and target.read_bytes()!=data:raise ValueError('New immutable slot already differs')
            self.write(target,data,'New immutable Revit slot; previous slot and bytes preserved')
        self.slot_map[str(self.root/assembly.relative_to(self.old))]=str(new_slot/'ArchJIA.Revit.dll')
        addin.find('Assembly').text=str(new_slot/'ArchJIA.Revit.dll')
        return ET.tostring(tree,encoding='utf-8',xml_declaration=True)
    def external(self,pair_file=None):
        registry_path=self.root/'state/owned-components/registry.json';registry=load(registry_path) if registry_path.is_file() else None
        component_changes={}
        if registry:
            if registry.get('schema_version')!='archjia-owned-components/1':raise ValueError('Invalid component registry')
            for name,component in registry['components'].items():
                if component.get('pending'):raise ValueError('Pending component transaction requires inspection')
                from owned_components import _anchors,_external
                active=load(self.root/'state/owned-components/checkpoints'/component['active']['checkpoint_id']/'checkpoint.json')
                kinds={row['path']:row['kind'] for row in active['entries']};anchors=_anchors(active['allowed_roots'])
                changed=False
                for item in component.get('expected',[]):
                    path=_external(item['path'],anchors,kinds[item['path']]);safe(path);observed=state(path);expected=item['state']
                    self.aliases.append({'alias':item['path'],'canonical':str(path)})
                    if observed['kind']=='missing' and not expected['exists']:continue
                    if observed['kind']!='file' or observed['sha256']!=expected['sha256']:raise ValueError('Registered component changed; preserve and review: '+str(path))
                    raw=path.read_bytes();updated=raw
                    if path.suffix.lower() in ('.py','.rb'):updated=loader_bytes(raw,self.old,self.root)
                    elif path.name=='ArchJIA.Revit.addin':updated=self.revit(raw)
                    elif path.name=='sketchup-pairing.json':updated=self.pairing(raw,path)
                    if updated!=raw:self.write(path,updated,'Hash-bound active owned component '+name);changed=True
                if changed:component_changes[name]=component
        if pair_file:
            path=safe(Path(pair_file).resolve())
            if path.is_file():
                raw=path.read_bytes();updated=self.pairing(raw,path)
                if updated!=raw:self.pair_file=str(path);self.write(path,updated,'Explicit owned SketchUp pairing')
            else:self.notes.append('Pairing file absent; pair the moved project after migration: '+str(path))
        if registry and component_changes:
            for name,component in component_changes.items():
                old_checkpoint=load(self.root/'state/owned-components/checkpoints'/component['active']['checkpoint_id']/'checkpoint.json')
                identifier=uuid.uuid4().hex;prefix=self.root/'state/owned-components/checkpoints'/identifier;entries=[]
                kinds={row['path']:row['kind'] for row in old_checkpoint['entries']}
                for index,item in enumerate(component['expected']):
                    path=Path(item['path']).resolve();raw=path.read_bytes() if item['state']['exists'] else None;after=self.payload.get(str(path).casefold(),raw)
                    row={'path':item['path'],'kind':kinds[item['path']]}
                    for phase,data in (('before',raw),('after',after)):
                        st={'exists':data is not None,'sha256':sha(data) if data is not None else None,'size':len(data) if data is not None else 0,'mode':item['state'].get('mode',0o600)}
                        if data is not None:
                            backup=prefix/(phase+'-'+str(index)+'.bin');self.write(backup,data,'New migration checkpoint; previous checkpoints immutable');st['backup']=backup.relative_to(self.root).as_posix()
                        row[phase]=st
                    entries.append(row)
                checkpoint={'schema_version':'archjia-component-checkpoint/1','id':identifier,'component':name,'created_at':now(),'recorded_at':now(),'reason':'Reviewed directory relocation','allowed_roots':old_checkpoint['allowed_roots'],'entries':entries,'state':'recorded'}
                self.json(prefix/'checkpoint.json',checkpoint,'New recorded migration component checkpoint')
                component['history'].append(identifier);component['active']={'checkpoint_id':identifier,'phase':'after'};component['expected']=[{'path':row['path'],'state':row['after']} for row in entries]
            self.json(registry_path,registry,'Current ownership pointers only; earlier checkpoint bytes unchanged')
    def pairing(self,raw,path):
        value=json.loads(raw.decode('utf-8-sig'))
        if value.get('schema_version')!='archjia-sketchup-pairing/1' or value.get('protocol')!='archjia.bridge/1':raise ValueError('Not an owned SketchUp pairing: '+str(path))
        if Path(value.get('project_root',''))!=self.old or Path(value.get('config_file',''))!=self.old/'state/native/bridge.json':
            self.notes.append('Preserved pairing for another project: '+str(path));return raw
        value['project_root']=str(self.root);value['config_file']=str(self.root/'state/native/bridge.json');return encoded(value)
    def launchers_and_active_receipts(self):
        folder=self.root/'state/native/launchers'
        if folder.is_dir():
            for path in folder.glob('*.py'):
                raw=path.read_bytes();self.write(path,loader_bytes(raw,self.old,self.root),'Current owned launcher path literal')
        folder=self.root/'state/native/deployments';receipts=list(folder.glob('*.json')) if folder.is_dir() else []
        receipts += [self.root/name for name in ('state/native/deployment.json','state/native/revit-deployment.json') if (self.root/name).is_file()]
        for path in receipts:
            value=load(path)
            if value.get('host') not in ('sketchup','rhino','revit','blender'):continue
            value=paths(value,self.old,self.root)
            for field in ('entry','manifest','loader'):
                if field in value:
                    key=str(Path(value[field]).resolve()).casefold()
                    if key in self.payload:
                        digest_key={'entry':'entry_sha256','manifest':'manifest_sha256','loader':'loader_sha256'}[field];value[digest_key]=sha(self.payload[key])
            for field in ('assembly',):
                if value.get(field) in self.slot_map:value[field]=self.slot_map[value[field]];value['config_sha256']=sha(Path(value[field]).with_name('bridge.json').read_bytes()) if Path(value[field]).exists() else next(op['after']['sha256'] for op in self.ops if op['path']==str(Path(value[field]).with_name('bridge.json')))
            value['relocation_requires_fresh_handshake']=True;value['loaded_in_running_host']=False;value['live_connection_requires_check']=True
            self.json(path,value,'Current deployment pointer; exact previous receipt retained in migration backup')
    def save(self):
        # Install the write barrier before changing any active references. It
        # remains pending until the actual new-root runtime is attested.
        from core.relocation import initial,gate_path
        native=self.root/'state/native/bridge.json'
        native_raw=self.payload.get(str(native).casefold(),native.read_bytes())
        gate=gate_path(self.root)
        self.json(gate,initial(self.root,self.old,self.folder.name,native_raw),'Per-host native write barrier until runtime configuration proof')
        gate_op=next(op for op in self.ops if op['path']==str(gate))
        self.ops.remove(gate_op);self.ops.insert(0,gate_op)
        self.folder.mkdir(parents=True)
        for i,op in enumerate(self.ops):
            if op['kind']=='file':
                payload=self.folder/'payloads'/str(i);payload.parent.mkdir(exist_ok=True);payload.write_bytes(self.payload[str(Path(op['path'])).casefold()]);op['payload']=payload.relative_to(self.folder).as_posix()
        value={'schema_version':SCHEMA,'root':str(self.root),'from_root':str(self.old),'created_at':now(),'credential_sha256':self.token_sha,'operations':self.ops,'notes':self.notes,'external_aliases':self.aliases,'explicit_pair_file':self.pair_file,
            'models_or_jobs_rewritten':False,'running_hosts_changed':False,'fresh_document_handshake_required':True,
            'old_jobs_policy':'Historical receipts, prepared scripts, hashes and model bindings are unchanged. Re-review/re-prepare jobs and explicitly rebind the intended document; never replay uncertain writes.'}
        path=self.folder/'plan.json';path.write_bytes(encoded(value));return {'ok':True,'plan_path':str(path),'sha256':sha(path.read_bytes()),'operation_count':len(self.ops),'notes':self.notes,'host_documents_changed':False,'live_connection_verified':False}

def _checkpoint_archive_guard(root):
    path=safe(Path(root)/'state/owned-components/checkpoint-archives.json')
    if path.exists():
        value=load(path)
        if not isinstance(value,dict) or value.get('schema_version')!='archjia-checkpoint-archives/1' or not isinstance(value.get('checkpoints'),dict) or value['checkpoints']:raise ValueError('CHECKPOINT_ARCHIVE_MATERIALIZE_REQUIRED: use scripts/checkpoint_archive.py plan-materialize/apply before portable relocation')

def plan(root,previous,pair_file=None):
    _checkpoint_archive_guard(root)
    if pair_file is None:
        from build_sketchup_rbz import pairing_path
        pair_file=pairing_path()
    root=Path(root).absolute();p=Planner(root,previous,root/'state/relocations'/uuid.uuid4().hex);p.config();p.skills();p.external(pair_file);p.launchers_and_active_receipts();return p.save()

def _link(path,target):
    if os.name!='nt':path.symlink_to(target,target_is_directory=True);return
    if not Path(target).exists():
        # PowerShell's New-Item rejects a missing target. Exact rollback of a
        # moved directory must restore its originally dangling junction without
        # recreating or writing into the old project. Use a mount-point reparse
        # buffer on this newly created empty link directory only.
        import ctypes,struct
        from ctypes import wintypes
        value=str(Path(target).absolute())
        if value.startswith('\\\\'):raise ValueError('UNC skill junctions require separate review')
        substitute=('\\??\\'+value).encode('utf-16-le');display=value.encode('utf-16-le');buffer=substitute+b'\0\0'+display+b'\0\0'
        raw=struct.pack('<IHHHHHH',0xA0000003,len(buffer)+8,0,0,len(substitute),len(substitute)+2,len(display))+buffer
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE];kernel.CreateFileW.restype=wintypes.HANDLE
        kernel.DeviceIoControl.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),wintypes.LPVOID];kernel.DeviceIoControl.restype=wintypes.BOOL
        kernel.CloseHandle.argtypes=[wintypes.HANDLE];kernel.CloseHandle.restype=wintypes.BOOL
        path.mkdir();handle=kernel.CreateFileW(str(path),0x40000000,7,None,3,0x02200000,None)
        if handle==ctypes.c_void_p(-1).value:path.rmdir();raise ctypes.WinError(ctypes.get_last_error())
        succeeded=False
        try:
            output=wintypes.DWORD();data=ctypes.create_string_buffer(raw)
            if not kernel.DeviceIoControl(handle,0x900A4,data,len(raw),None,0,ctypes.byref(output),None):raise ctypes.WinError(ctypes.get_last_error())
            succeeded=True
        finally:
            kernel.CloseHandle(handle)
            if not succeeded:path.rmdir()
        return
    q=lambda v:"'"+str(v).replace("'","''")+"'"
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command','New-Item -ItemType Junction -Path '+q(path)+' -Target '+q(target)+' | Out-Null'],capture_output=True,check=True)
def _unlink_link(path):
    # rmdir removes the directory junction itself; never recurse or follow it.
    if not linked(path):raise ValueError('Owned link changed')
    if path.is_symlink():path.unlink()
    else:os.rmdir(path)
def replace(op,raw=None,restore=False):
    path=safe(op['path'],True);wanted=op['before'] if restore else op['after'];expected=op['after'] if restore else op['before']
    if not same(state(path),expected):raise ValueError('Destination changed; preserved: '+str(path))
    if wanted['kind']=='link':
        if linked(path):_unlink_link(path)
        _link(path,wanted['target']);return
    if wanted['kind']=='missing':path.unlink();return
    if raw is None or sha(raw)!=wanted['sha256']:raise ValueError('Payload hash mismatch')
    path.parent.mkdir(parents=True,exist_ok=True);temporary=path.with_name('.'+path.name+'.relocate-'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        if not same(state(path),expected):raise ValueError('Destination changed during write')
        os.replace(temporary,path)
        if restore and 'mode' in wanted:path.chmod(wanted['mode'])
    finally:
        if temporary.exists():temporary.unlink()
def checked(path,digest,schema):
    path=safe(path);raw=path.read_bytes()
    if sha(raw)!=digest:raise ValueError('Reviewed artifact hash mismatch')
    data=json.loads(raw.decode('utf-8-sig'));root=safe(data['root']).resolve()
    _checkpoint_archive_guard(root)
    if data.get('schema_version')!=schema or not path.is_relative_to(root/'state/relocations'):raise ValueError('Use a project-private reviewed relocation artifact')
    return path,data,root

def _old_root_absent(data):
    if Path(data['from_root']).exists() or linked(Path(data['from_root'])):
        raise ValueError('OLD_ROOT_STILL_PRESENT: a second active old directory can share this credential; keep the old path unavailable before applying or rolling back migration')

def _guard_write(root,data,receipt,repair,expected=None):
    """Keep a recovery barrier even when the original gate was initially absent.

    A normal reverse barrier is bound to the old root and can be attested only
    after the project has physically returned there. A repair barrier cannot
    be cleared by a proof while active references are incompletely restored.
    """
    from core.relocation import recovery_path,initial
    target=safe(recovery_path(root));observed=state(target)
    if expected is not None and not same(observed,expected):raise ValueError('Recovery barrier changed; preserve it for review')
    if observed['kind']=='file':
        existing=load(target)
        if existing.get('schema_version')!='archjia-relocation-gate/1':raise ValueError('Recovery gate is occupied by another format; preserved')
    native=root/'state/native/bridge.json';raw=native.read_bytes() if native.is_file() else b''
    identifier=data.setdefault('recovery_migration_id',uuid.uuid4().hex)
    bound=root if repair else Path(data['from_root'])
    value=initial(bound,root,identifier,raw)
    value.update(recovery_required=repair,direction='reference-repair' if repair else 'reverse-relocation',source_receipt=str(receipt),
                 physical_restore_required=not repair,previous_migration_id=Path(data.get('plan',receipt)).parent.name)
    payload=encoded(value)
    op={'kind':'file','path':str(target),'before':observed,'after':{'kind':'file','sha256':sha(payload),'size':len(payload)}}
    replace(op,payload)
    return {'path':str(target),'state':state(target),'recovery_required':repair,'expected_root':str(bound),'migration_id':identifier}

def _reference_mismatches(operations,gate_index):
    mismatches=[]
    for index,operation in enumerate(operations):
        if index==gate_index:continue
        try:
            if not same(state(operation['path']),operation['before']):mismatches.append(operation['path'])
        except Exception as error:mismatches.append(operation['path']+': '+str(error))
    return mismatches

def _restore_original_gate(operation,folder,guard):
    from core.relocation import recovery_path
    # Never install an old verified recovery gate over the live repair guard.
    # Its exact old bytes remain in the backup; the active file is superseded
    # atomically by a NEW pending reverse gate instead.
    if Path(operation['path'])==Path(guard['path']):return False
    if same(state(operation['path']),operation['before']):return True
    replace(operation,(folder/operation['backup']).read_bytes() if operation.get('backup') else None,True)
    if not same(state(operation['path']),operation['before']):raise ValueError('Original gate restoration did not verify')
    return True

def validate_operations(data,root):
    """A reviewed digest never expands relocation into arbitrary file editing."""
    from core.relocation import gate_path
    operations=data.get('operations')
    if not isinstance(operations,list) or not operations or operations[0].get('kind')!='file' or Path(operations[0].get('path',''))!=gate_path(root):raise ValueError('The active native write barrier must be the first relocation operation')
    old=Path(data['from_root']);allowed_external=set()
    registry=root/'state/owned-components/registry.json'
    if registry.is_file():
        for component in load(registry).get('components',{}).values():
            for item in component.get('expected',[]):allowed_external.add(str(Path(item['path']).resolve()).casefold())
    if data.get('explicit_pair_file'):
        pair=Path(data['explicit_pair_file']);value=load(pair)
        if value.get('schema_version')!='archjia-sketchup-pairing/1' or Path(value.get('project_root',''))!=old:raise ValueError('Explicit pairing identity changed')
        allowed_external.add(str(pair).casefold())
    fixed={'state/native/bridge.json','state/native/relocation-gate.json','state/native/relocation-recovery.json','config/archjia.json','config/host-paths.json','config/backends.json','.mcp.json','.codex/config.toml','state/native/deployment.json','state/native/revit-deployment.json','state/owned-components/registry.json'}
    seen=set()
    for alias in data.get('external_aliases',[]):
        if str(Path(alias['alias']).resolve())!=alias['canonical']:raise ValueError('Profile alias changed; no writes')
    for op in data['operations']:
        path=safe(op['path'],True);key=str(path).casefold()
        if key in seen:raise ValueError('Duplicate relocation target')
        seen.add(key)
        if op['kind']=='link':
            if path.parent!=root/'.agents/skills' or op['before']!={'kind':'link','target':str(old/'skills'/path.name)} or op['after']!={'kind':'link','target':str(root/'skills'/path.name)}:raise ValueError('Only exact owned project skill links may change')
            if not (root/'skills'/path.name/'SKILL.md').is_file():raise ValueError('Moved skill source missing')
            continue
        if op['kind']!='file' or op['after'].get('kind')!='file' or op['before'].get('kind') not in ('missing','file'):raise ValueError('Invalid relocation operation')
        if key in allowed_external:continue
        try:relative=path.relative_to(root).as_posix()
        except ValueError:raise ValueError('Unregistered external relocation target')
        if relative in fixed:continue
        if re.fullmatch(r'state/native/(?:launchers/[a-zA-Z0-9_.-]+\.py|deployments/[a-zA-Z0-9_.-]+\.json)',relative):continue
        if re.fullmatch(r'state/owned-components/checkpoints/[0-9a-f]{32}/(?:checkpoint\.json|(?:before|after)-\d+\.bin)',relative) and op['before']['kind']=='missing':continue
        if re.fullmatch(r'state/native/revit-slots/[0-9]{4}-[a-zA-Z0-9.]+/[0-9a-f]{16}-[0-9a-f]{16}/(?:ArchJIA\.Revit\.dll|ArchJIA\.Revit\.deps\.json|bridge\.json)',relative) and op['before']['kind']=='missing':continue
        raise ValueError('Not a supported active-reference target: '+relative)
def apply(path,digest,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit reviewed migration intent is required')
    path,data,root=checked(path,digest,SCHEMA);receipt=path.parent/'receipt.json'
    _old_root_absent(data)
    if receipt.exists():raise ValueError('Relocation was already attempted; inspect receipt, do not replay')
    validate_operations(data,root)
    if sha((root/'state/native/bridge-token').read_bytes())!=data['credential_sha256']:raise ValueError('Copied credential changed; no writes')
    payloads={}
    for i,op in enumerate(data['operations']):
        if not same(state(op['path']),op['before']):raise ValueError('Preflight destination changed; no writes: '+op['path'])
        if op['kind']=='file':
            payload=safe(path.parent/op['payload'])
            if not payload.is_relative_to(path.parent/'payloads'):raise ValueError('Payload escapes private plan')
            raw=payload.read_bytes()
            if sha(raw)!=op['after']['sha256']:raise ValueError('Reviewed payload changed; no writes')
            payloads[i]=raw
    from core.relocation import SCHEMA as GATE_SCHEMA,HOSTS
    reviewed_gate=json.loads(payloads[0])
    native_operation=next((op for op in data['operations'] if Path(op['path'])==root/'state/native/bridge.json'),None)
    expected_native_sha=native_operation['after']['sha256'] if native_operation else sha((root/'state/native/bridge.json').read_bytes())
    if reviewed_gate.get('schema_version')!=GATE_SCHEMA or Path(reviewed_gate.get('root',''))!=root or reviewed_gate.get('migration_id')!=path.parent.name or reviewed_gate.get('config_sha256')!=expected_native_sha or reviewed_gate.get('hosts')!={host:{'state':'pending'} for host in HOSTS} or reviewed_gate.get('recovery_required') is True:raise ValueError('Reviewed migration barrier is not the exact pending gate; no writes')
    result={'schema_version':'archjia-relocation-receipt/1','root':str(root),'from_root':data['from_root'],'plan':str(path),'plan_sha256':digest,'ok':False,'state':'applying','operations':copy.deepcopy(data['operations']),'completed':[],'created_at':now(),'host_documents_changed':False,'fresh_document_handshake_required':True,'old_jobs_policy':data['old_jobs_policy']}
    receipt.write_bytes(encoded(result))
    try:
        for i,op in enumerate(result['operations']):
            if op['before']['kind']=='file':
                backup=path.parent/'before'/str(i);backup.parent.mkdir(exist_ok=True);backup.write_bytes(Path(op['path']).read_bytes());op['backup']=backup.relative_to(path.parent).as_posix()
                if sha(backup.read_bytes())!=op['before']['sha256']:raise ValueError('Source changed during backup')
            receipt.write_bytes(encoded(result));replace(op,payloads.get(i));result['completed'].append(i);receipt.write_bytes(encoded(result))
        result.update(ok=True,state='applied',completed_at=now());receipt.write_bytes(encoded(result))
    except Exception as error:
        failures=[]
        gate_index=0;gate=result['operations'][gate_index];guard=None
        try:guard=_guard_write(root,result,receipt,True)
        except Exception as failure:failures.append('Could not establish recovery barrier: '+str(failure))
        # An atomic file replace may complete before a later exception; a link
        # creation may fail after removing the old junction. Recover only those
        # specifically known states, never overwrite a third-party edit.
        if i not in result['completed']:
            observed=state(op['path'])
            if same(observed,op['after']):result['completed'].append(i)
            elif op['kind']=='link' and observed['kind']=='missing':
                try:_link(Path(op['path']),op['before']['target'])
                except Exception as failure:failures.append(str(failure))
            elif not same(observed,op['before']):failures.append('Current failed target has an unknown state: '+op['path'])
        for i in reversed(result['completed']):
            if i==gate_index:continue
            op=result['operations'][i]
            try:replace(op,(path.parent/op['backup']).read_bytes() if op.get('backup') else None,True)
            except Exception as failure:failures.append(str(failure))
        mismatches=_reference_mismatches(result['operations'],gate_index)
        if mismatches:failures.append('Active references remain unrestored: '+repr(mismatches))
        if not failures and guard is not None:
            try:
                _restore_original_gate(gate,path.parent,guard)
                guard=_guard_write(root,result,receipt,False,expected=guard['state'])
            except Exception as failure:
                failures.append(str(failure))
                try:guard=_guard_write(root,result,receipt,True)
                except Exception as held:failures.append('Recovery barrier requires review: '+str(held))
        result['recovery_barrier']=guard
        result.update(state='rolled_back_after_error' if not failures else 'recovery_required',error=str(error),recovery_errors=failures);receipt.write_bytes(encoded(result));raise
    return {'ok':True,'receipt_path':str(receipt),'sha256':sha(receipt.read_bytes()),'operations_applied':len(result['completed']),'fresh_document_handshake_required':True,'host_documents_changed':False,'live_connection_verified':False}
def rollback(path,digest,confirmed=False):
    if confirmed is not True:raise ValueError('Explicit rollback intent is required')
    path,data,root=checked(path,digest,'archjia-relocation-receipt/1');output=path.parent/'rollback.json'
    _old_root_absent(data)
    from core.relocation import gate_path
    if not data.get('operations') or gate_path(root)!=Path(data['operations'][0]['path']):raise ValueError('Active migration barrier changed; no rollback writes')
    if output.exists() or data.get('state')!='applied':raise ValueError('Only an unmodified applied migration can roll back once')
    for op in data['operations']:
        if Path(op['path']) in (root/'state/native/relocation-gate.json',root/'state/native/relocation-recovery.json') and not same(state(op['path']),op['after']):
            from core.relocation import verified_successor
            initial_gate=(path.parent/op['payload']).read_bytes()
            if verified_successor(root,Path(op['path']).read_bytes(),initial_gate):op['after']=state(op['path'])
        if not same(state(op['path']),op['after']):raise ValueError('Destination changed after migration; no rollback writes')
        if op.get('backup'):
            backup=safe(path.parent/op['backup'])
            if not backup.is_relative_to(path.parent/'before'):raise ValueError('Recovery backup escapes private migration')
            if sha(backup.read_bytes())!=op['before']['sha256']:raise ValueError('Recovery backup changed; no rollback writes')
    result={'ok':False,'state':'rolling_back','restored':[],'host_documents_changed':False};output.write_bytes(encoded(result));guard=None
    try:
        guard=_guard_write(root,data,output,True);result['recovery_barrier']=guard;output.write_bytes(encoded(result))
        for i in reversed(data['completed']):
            if i==0:continue
            op=data['operations'][i];replace(op,(path.parent/op['backup']).read_bytes() if op.get('backup') else None,True);result['restored'].append(i);output.write_bytes(encoded(result))
        mismatches=_reference_mismatches(data['operations'],0)
        if mismatches:raise ValueError('Active references remain unrestored; gate retained: '+repr(mismatches))
        if _restore_original_gate(data['operations'][0],path.parent,guard):result['restored'].append(0)
        guard=_guard_write(root,data,output,False,expected=guard['state']);result['recovery_barrier']=guard
        result.update(ok=True,state='rolled_back',restart_or_reopen_required=True,reverse_attestation_required=True);output.write_bytes(encoded(result))
    except Exception as error:
        result.update(state='recovery_required',error=str(error))
        try:result['recovery_barrier']=_guard_write(root,data,output,True)
        except Exception as failure:result['barrier_error']=str(failure)
        output.write_bytes(encoded(result));raise
    return {'ok':True,'report_path':str(output),'restored':len(result['restored']),'fresh_document_handshake_required':True,'reverse_attestation_required':True,'recovery_barrier':guard,'host_documents_changed':False}

def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    p=sub.add_parser('plan');p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--from-root',type=Path,required=True);p.add_argument('--pair-file',type=Path)
    p=sub.add_parser('verify');p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--host',choices=('sketchup','rhino','blender','cad','revit'),required=True);p.add_argument('--confirmed',action='store_true')
    for name in ('apply','rollback'):
        p=sub.add_parser(name);p.add_argument('--artifact',type=Path,required=True);p.add_argument('--sha256',required=True);p.add_argument('--confirmed',action='store_true')
    a=parser.parse_args()
    if a.action=='plan':return plan(a.root,a.from_root,a.pair_file)
    if a.action=='verify':
        from core.relocation import verify
        return verify(a.root,a.host,a.confirmed)
    return (apply if a.action=='apply' else rollback)(a.artifact,a.sha256,a.confirmed)
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'error':str(error),'host_documents_changed':False,'automatic_replay':False}
    print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result['ok'] else 1)
