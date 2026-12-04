"""Discover, deploy and explicitly start ArchJIA host connections without closing sessions."""
from __future__ import annotations
import argparse,csv,io,json,os,re,subprocess,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
HOSTS=('sketchup','rhino','blender','revit','cad')
import cad_vendors
DEFAULT_HOSTS=('sketchup','rhino','blender','cad')
EXES={'sketchup':'SketchUp.exe','rhino':'Rhino.exe','blender':'blender.exe','revit':'Revit.exe','cad':'acad.exe'}

def targets(hosts=None,exclude=()):
    selected=list(DEFAULT_HOSTS if hosts is None else hosts)
    if not selected or len(selected)!=len(set(selected)) or any(h not in HOSTS for h in selected) or any(h not in HOSTS for h in exclude):raise ValueError('Select distinct known host targets')
    result=[h for h in selected if h not in exclude]
    if not result:raise ValueError('All requested hosts were excluded')
    return result

def readiness(outcomes):
    ready=bool(outcomes) and all(x.get('requested_backend_ready',x.get('modeling_ready')) is True for x in outcomes.values())
    live=bool(outcomes) and all(x.get('modeling_ready') is True for x in outcomes.values())
    return {'ok':ready,'requested_workflows_ready':ready,'modeling_ready':live,'exit_code':0 if ready else 2,'hosts':outcomes,'requested_hosts':list(outcomes)}

def cad_file_status(root=ROOT,executable=None):
    """File-job preflight is distinct from an interactive COM document read."""
    from cad_file_job import verify_executable
    root=Path(root).resolve();settings=root/'config/archjia.json'
    config=json.loads(settings.read_text(encoding='utf-8-sig')) if settings.is_file() else {}
    value=executable or config.get('cad_file_engine')
    candidates=[value] if value else [x['path'] for x in discover(root,hosts=['cad'])['hosts']['cad'].get('file_engines',[])]
    common={'host':'cad','backend':'file','connected':False,'document_read_verified':False,'modeling_ready':False,
        'interactive_com':{'requested':False,'verified':False},'ready_scope':'Independent file-job submission preflight; execution, license and native output are verified per submitted job.',
        'automatic_launch':False,'current_user_document_used':False}
    if not candidates:return {**common,'ok':False,'requested_backend_ready':False,'file_backend_ready':False,'code':'CAD_FILE_ENGINE_MISSING'}
    failures=[]
    for candidate in candidates:
        try:engine=verify_executable(candidate)
        except Exception as error:failures.append({'path':str(candidate),'message':str(error)});continue
        return {**common,'ok':True,'requested_backend_ready':True,'file_backend_ready':True,'engine':engine}
    return {**common,'ok':False,'requested_backend_ready':False,'file_backend_ready':False,'code':'CAD_FILE_ENGINE_NOT_VERIFIED','failures':failures,'message':failures[0]['message']}

def configured_cad_backend(root=ROOT,override=None):
    if override is not None:backend=override
    else:
        path=Path(root)/'config/archjia.json';config=json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}
        backend=config.get('cad_backend','interactive')
    if backend=='auto':return cad_route(root)['backend']
    if backend not in ('file','interactive'):raise ValueError('cad_backend must be auto, file or interactive')
    return backend


def cad_route(root=ROOT,backend=None,executable=None,observed=None):
    """Choose a verified file engine before an already-running COM candidate."""
    if backend is None:
        path=Path(root)/'config/archjia.json';settings=json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}
        backend=settings.get('cad_backend','auto')
    if backend not in (None,'auto','file','interactive'):raise ValueError('Unknown CAD backend')
    if backend=='interactive':return {'backend':'interactive','engine':None,'active_com_document_verified':False,'selection_reason':'Explicit existing-session COM route; readiness still requires a document read.'}
    status=cad_file_status(root,executable)
    if status['ok']:return {'backend':'file','engine':status['engine']['path'],'file_preflight':status,'active_com_document_verified':False,'selection_reason':'Signed installed Core Console file engine.'}
    observed=observed or discover(root,hosts=['cad'])['hosts']['cad']
    if backend!='file' and not executable and observed.get('running_processes'):
        return {'backend':'interactive','engine':None,'file_preflight':status,'active_com_document_verified':False,'selection_reason':'An existing CAD process is a COM attachment candidate; no new COM instance is created.'}
    return {'backend':'file','engine':str(executable) if executable else None,'file_preflight':status,'active_com_document_verified':False,'selection_reason':'No verified file engine or existing interactive session; installation remains pending.'}


def processes(hosts=None):
    hosts=targets(hosts)
    if os.name!='nt':return []
    result=subprocess.run(['tasklist.exe','/FO','CSV','/NH'],capture_output=True,text=True,errors='replace',timeout=15,creationflags=0x08000000)
    if result.returncode:raise RuntimeError('PROCESS_INVENTORY_FAILED: preserve current application sessions')
    rows=[]
    for row in csv.reader(io.StringIO(result.stdout)):
        if len(row)<2 or not row[1].isdigit():continue
        for host in hosts:
            vendor=cad_vendors.vendor_for_executable(row[0]) if host=='cad' else None
            if vendor or host!='cad' and row[0].casefold()==EXES[host].casefold():
                item={'host':host,'process_id':int(row[1])}
                if vendor:item['vendor']=vendor
                rows.append(item)
    import ctypes
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    for row in rows:
        handle=kernel.OpenProcess(0x1000,False,row['process_id'])
        if not handle:continue
        try:
            size=wintypes.DWORD(32768);buffer=ctypes.create_unicode_buffer(size.value)
            if kernel.QueryFullProcessImageNameW(handle,0,buffer,ctypes.byref(size)):row['path']=buffer.value
        finally:kernel.CloseHandle(handle)
    return rows

def registry_path(value):
    """Unwrap DisplayIcon without breaking quoted paths or commas in folders."""
    value=str(value).strip()
    quoted=re.fullmatch(r'"([^"]+)"(?:,\s*-?\d+)?',value)
    if quoted:return quoted.group(1)
    return re.sub(r',\s*-?\d+$','',value)


def registry_locations(hosts=None):
    hosts=targets(hosts)
    if os.name!='nt':return []
    import winreg
    records=[]
    for hive in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        for flag in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive,r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall',0,winreg.KEY_READ|flag) as keys:
                    for i in range(winreg.QueryInfoKey(keys)[0]):
                        try:
                            with winreg.OpenKey(keys,winreg.EnumKey(keys,i)) as key:
                                name=winreg.QueryValueEx(key,'DisplayName')[0]
                                vendor=cad_vendors.vendor_for_display_name(name)
                                host=next((h for h in hosts if (h=='cad' and vendor) or (h!='cad' and h in str(name).casefold())),None)
                                if not host:continue
                                for field in ('InstallLocation','DisplayIcon'):
                                    try:value=registry_path(winreg.QueryValueEx(key,field)[0])
                                    except OSError:continue
                                    item={'host':host,'name':name,'path':value}
                                    if host=='cad':item['vendor']=vendor
                                    records.append(item)
                        except OSError:continue
            except OSError:continue
    return records


def discover(root=ROOT,overrides=None,process_inventory=None,hosts=None,exclude=()):
    selected=targets(hosts,exclude)
    root=Path(root).resolve();settings=root/'config/host-paths.json'
    configured=json.loads(settings.read_text(encoding='utf-8-sig')).get('executables',{}) if settings.is_file() else {}
    configured.update(overrides or {})
    if set(configured)-set(HOSTS):raise ValueError('Unknown host executable override')
    registry=registry_locations(selected);running=process_inventory if process_inventory is not None else processes(selected)
    result={}
    for host in selected:
        exe=EXES[host]
        vendors=cad_vendors.catalog()
        exes=[name for v in vendors for name in v['executables']] if host=='cad' else [exe]
        candidates=[]
        if configured.get(host):candidates.append((Path(configured[host]),'configured'))
        candidates.extend((Path(row['path']),'running-process') for row in running if row['host']==host and row.get('path'))
        for record in registry:
            if record['host']!=host:continue
            p=Path(record['path']);base=p.parent if p.suffix.lower()=='.exe' else p
            for q in [p,*[base/name for name in exes],base/'System'/exe,base/'SketchUp'/exe]:candidates.append((q,'registry'))
        for base in (root/'runtime/hosts',Path(os.environ.get('ProgramFiles','C:/Program Files')),Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))):
            if not base.is_dir():continue
            for pattern in {'sketchup':['SketchUp/SketchUp */SketchUp.exe'],'rhino':['Rhino */System/Rhino.exe'],'blender':['Blender Foundation/Blender */blender.exe','blender*/blender.exe','blender*/Blender Foundation/Blender */blender.exe'],'revit':['Autodesk/Revit */Revit.exe'],'cad':[p for v in vendors for p in v['layouts']]}[host]:
                candidates.extend((p,'known-layout') for p in base.glob(pattern))
        found=[];seen=set()
        for path,source in candidates:
            if path.name.casefold() not in [x.casefold() for x in exes] or not path.is_file() or any(part.casefold()=='installshield installation information' for part in path.parts):continue
            key=str(path.resolve()).casefold()
            if key not in seen:
                seen.add(key);item={'path':str(path.resolve()),'source':source}
                if host=='cad':item['vendor']=cad_vendors.vendor_for_executable(path)
                found.append(item)
        engines=[]
        if host=='cad':
            engine_candidates=[(Path(x['path']).with_name('accoreconsole.exe'),x['source']) for x in found if x['vendor']=='autocad']
            config_path=root/'config/archjia.json'
            local=json.loads(config_path.read_text(encoding='utf-8-sig')) if config_path.is_file() else {}
            if local.get('cad_file_engine'):engine_candidates.insert(0,(Path(local['cad_file_engine']),'configured-file-engine'))
            for record in registry:
                if record['host']!='cad' or (record.get('vendor') or cad_vendors.vendor_for_display_name(record.get('name','')))!='autocad':continue
                p=Path(record['path']);base=p.parent if p.suffix.lower()=='.exe' else p
                engine_candidates.append((base/'accoreconsole.exe','registry-file-engine'))
            for base in (Path(os.environ.get('ProgramFiles','C:/Program Files')),Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))):
                if base.is_dir():engine_candidates.extend((p,'known-file-engine') for p in base.glob('Autodesk/AutoCAD */accoreconsole.exe'))
            engine_seen=set()
            for path,source in engine_candidates:
                if not path.is_file():continue
                key=str(path.resolve()).casefold()
                if key not in engine_seen:engine_seen.add(key);engines.append({'path':str(path.resolve()),'source':source})
        # Preserve explicit user ordering, then registry discovery ordering.
        result[host]={'installed':bool(found),'executables':found,'running_processes':[x['process_id'] for x in running if x['host']==host],
            'requires_existing_session':host=='cad','live_connection_verified':False}
        if host=='cad':result[host].update(installed=bool(found or engines),interactive_installed=bool(found),file_engines=engines,
            vendor_adapters=[{'vendor':v['id'],'registered_adapter':True,'live_behavior_verified':False} for v in vendors],
            running_sessions=[x for x in running if x['host']==host],
            compatibility_scope='COM discovery and API probes; native vendor/version acceptance still required')
    return {'ok':True,'schema_version':'archjia-host-discovery/1','hosts':result,'requested_hosts':selected,'excluded_hosts':list(exclude),'no_application_started':True}


def setup_plan(root=ROOT,hosts=None,exclude=(),auto_targets=True,cad_backend=None,cad_executable=None,inventory=None):
    """Read-only recipient plan; all five hosts may be selected explicitly."""
    candidates=list(HOSTS if hosts is None else targets(hosts))
    if any(x not in HOSTS for x in exclude):raise ValueError('Unknown excluded host')
    candidates=[h for h in candidates if h not in exclude]
    observed=inventory if inventory is not None else (discover(root,hosts=candidates) if candidates else {'hosts':{}})
    chosen=[h for h in candidates if not auto_targets or observed['hosts'][h]['installed']]
    # An explicit external file engine does not require acad.exe discovery.
    if auto_targets and 'cad' in candidates and cad_executable and 'cad' not in chosen:chosen.append('cad')
    route=None
    if 'cad' in chosen:route=cad_route(root,cad_backend,cad_executable,observed['hosts']['cad'])
    return {'ok':True,'schema_version':'archjia-setup-plan/1','plan_only':True,'project_root':str(Path(root).resolve()),
        'selected_hosts':chosen,'candidate_hosts':candidates,'excluded_hosts':list(exclude),'auto_detected_targets':auto_targets,
        'discovery':observed,'cad_backend':route['backend'] if route else None,'cad_executable':route['engine'] if route else None,'cad_selection':route,
        'deployment_complete':False,'requested_workflows_ready':False,'modeling_ready':False,'no_application_started':True,
        'code':'SETUP_NOT_APPLIED' if chosen else 'NO_INSTALLED_HOSTS','exit_code':2,
        'next_action':'Apply the selected deployment, then perform fresh authenticated document checks.' if chosen else 'Install a supported modeling application, or select an existing installed executable explicitly. No CAD application or commercial license is bundled.'}


def launcher(root,host):
    root=Path(root).resolve();directory=root/'state/native/launchers';directory.mkdir(parents=True,exist_ok=True)
    if host not in ('rhino','blender'):raise ValueError('Only Rhino and Blender use session launch scripts')
    target=directory/(host+'-start.py');source=root/'bridges'/host/'start.py'
    if not source.is_file():raise ValueError('HOST_ADAPTER_MISSING: '+host)
    content='# Generated by ArchJIA\n# ArchJIA owned session launcher.\nimport os\n_path='+repr(str(source))+'\n_scope={"__file__":_path,"__name__":"__main__"}\nwith open(_path,"rb") as _stream:\n    _code=compile(_stream.read().decode("utf-8-sig"),_path,"exec")\neval(_code,_scope,_scope)\n'
    if target.exists() and target.read_text(encoding='utf-8')!=content:raise ValueError('OWNED_LAUNCHER_CHANGED: existing launcher preserved')
    if not target.exists():target.write_text(content,encoding='utf-8',newline='\n')
    return {'ok':True,'host':host,'launcher':str(target),'loaded_in_running_host':False,'profile_changed':False}


def deploy(hosts,root=ROOT,dry_run=False,inventory=None,enable_blender=False,confirmed=False,cad_backend=None,cad_executable=None):
    import install_bridge
    root=Path(root).resolve();hosts=targets(hosts);inventory=inventory or discover(root,hosts=hosts);results={}
    for host in hosts:
        if host=='cad' and configured_cad_backend(root,cad_backend)=='file':
            results[host]={**cad_file_status(root,cad_executable),'deployment':'independent signed file engine','dry_run':dry_run,'profile_changed':False}
            continue
        if not inventory['hosts'][host]['installed']:
            results[host]={'ok':True,'state':'NOT_INSTALLED','skipped':True,'profile_changed':False}
            continue
        if host=='cad':results[host]={'ok':True,'deployment':'existing-session COM adapter','profile_changed':False};continue
        if host in ('rhino','blender'):
            results[host]={'ok':True,'dry_run':True,'launcher':str(root/'state/native/launchers'/(host+'-start.py')),'profile_changed':False} if dry_run else launcher(root,host)
            if host=='rhino':
                base=Path(os.environ.get('APPDATA',''))/'McNeel/Rhinoceros'
                versions=[p.name for p in base.iterdir() if p.is_dir() and p.name in ('6.0','7.0','8.0')] if base.is_dir() else []
            else:
                # Portable installs can have arbitrary directory names. Bind
                # every profile to the actual binary version, never the first
                # path in a multi-version inventory or a guessed folder name.
                version_executables={}
                for item in inventory['hosts'][host]['executables']:
                    value=executable_version(item['path'])
                    if value and 3<=value[0]<=9:version_executables.setdefault(str(value[0])+'.'+str(value[1]),item['path'])
                versions=sorted(version_executables)
            if not versions:
                results[host].update(ok=False,state='HOST_PROFILE_MISSING' if host=='rhino' else 'BLENDER_VERSION_NOT_VERIFIED')
            results[host]['profiles']=[(install_bridge.install_rhino if host=='rhino' else install_bridge.install_blender)(v,dry_run) for v in versions]
            if host=='blender' and enable_blender and versions and not dry_run:
                results[host]['enable']=[install_bridge.enable_blender(v,version_executables[v],confirmed=confirmed) for v in versions]
        elif host=='sketchup':
            profiles=Path(os.environ.get('APPDATA',''))/'SketchUp';versions=[]
            if profiles.is_dir():
                versions=[p.name[-4:] for p in profiles.iterdir() if p.is_dir() and re.fullmatch(r'SketchUp 20[2-9][0-9]',p.name) and (p/'SketchUp/Plugins').is_dir()]
            results[host]={'ok':bool(versions),'state':'PROFILE_FOUND' if versions else 'HOST_PROFILE_MISSING','profiles':[install_bridge.install_sketchup(v,dry_run) for v in sorted(versions)]}
        elif host=='revit':
            # Deploy only into an actually installed host version, not every
            # reference SDK compiled by the acceptance matrix.
            from revit_runtime import inspect_installation
            inspected=[inspect_installation(item['path']) for item in inventory['hosts'][host]['executables']]
            groups={}
            for record in inspected:
                if record.get('ok'):groups.setdefault(str(record['year']),[]).append(record)
            conflicts=[year for year,records in groups.items() if len({x['runtime'] for x in records})!=1]
            valid=bool(inspected) and all(x.get('ok') is True for x in inspected) and not conflicts
            results[host]={'ok':valid,'state':'INSTALLED_PROFILES_FOUND' if valid else 'AMBIGUOUS_RUNTIME' if conflicts else 'MATCHING_SDK_BUILD_REQUIRED','inspection':inspected,'conflicting_years':conflicts,'profiles':[]}
            if valid:results[host]['profiles']=[install_bridge.install_revit(year,dry_run,records[0]['runtime'],executable=records[0]['executable']) for year,records in sorted(groups.items())]
        else:raise ValueError('Unknown host')
    for outcome in results.values():
        if 'profiles' in outcome:outcome['ok']=outcome['ok'] and all(p.get('ok') is True for p in outcome['profiles'])
        if 'enable' in outcome:outcome['ok']=outcome['ok'] and all(p.get('ok') is True for p in outcome['enable'])
    complete=all(x['ok'] and not x.get('skipped') for x in results.values())
    return {'ok':all(x['ok'] for x in results.values()),'exit_code':0 if complete else 2,'requested_hosts':hosts,'deployments':results,'live_connection_verified':False,'host_documents_changed':False}


def executable_version(executable):
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        version=ctypes.WinDLL('version',use_last_error=True)
        version.GetFileVersionInfoSizeW.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(wintypes.DWORD)];version.GetFileVersionInfoSizeW.restype=wintypes.DWORD
        version.GetFileVersionInfoW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID]
        version.VerQueryValueW.argtypes=[wintypes.LPCVOID,wintypes.LPCWSTR,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(wintypes.UINT)]
        size=version.GetFileVersionInfoSizeW(str(executable),None)
        if size:
            buffer=ctypes.create_string_buffer(size);pointer=ctypes.c_void_p();length=wintypes.UINT()
            if version.GetFileVersionInfoW(str(executable),0,size,buffer) and version.VerQueryValueW(buffer,'\\',ctypes.byref(pointer),ctypes.byref(length)) and length.value>=52:
                info=ctypes.cast(pointer,ctypes.POINTER(wintypes.DWORD))
                if info[0]==0xFEEF04BD:return (info[4]>>16,info[4]&0xffff,info[5]>>16,info[5]&0xffff)
    return None

def executable_major(executable):
    value=executable_version(executable)
    return value[0] if value else None

def launch_command(host,executable,root=ROOT):
    root=Path(root).resolve();executable=Path(executable).resolve()
    if host=='cad':raise ValueError('CAD_EXISTING_SESSION_REQUIRED: no automatic launch')
    if executable.name.casefold()!=EXES[host].casefold() or not executable.is_file():raise ValueError('HOST_EXECUTABLE_MISSING')
    if host=='sketchup':
        script=root/'bridges/sketchup/start.rb'
        if not script.is_file():raise ValueError('HOST_ADAPTER_MISSING: SketchUp owned startup entry is unavailable')
        return [str(executable),'-RubyStartup',str(script)]
    if host=='rhino':
        script=launcher(root,host)['launcher']
        major=executable_major(executable)
        if major not in (6,7,8):raise ValueError('RHINO_VERSION_UNKNOWN: inspect the installed executable version before startup')
        settings=root/'config/archjia.json'
        config=json.loads(settings.read_text(encoding='utf-8-sig')) if settings.is_file() else {}
        engine=config.get('rhino_python_engine','auto')
        if engine not in ('auto','cpython','ironpython'):raise ValueError('RHINO_ENGINE_INVALID: choose auto, cpython or ironpython explicitly')
        runtime=config.get('rhino_dotnet_runtime','auto')
        if runtime not in ('auto','netfx','netcore'):raise ValueError('RHINO_RUNTIME_INVALID: choose auto, netfx or netcore explicitly')
        if major<8 and runtime!='auto':raise ValueError('RHINO_RUNTIME_UNSUPPORTED: runtime overrides are only supported for Rhino 8')
        arguments=[str(executable),'/nosplash','/notemplate']+([] if runtime=='auto' else ['/'+runtime])
        if engine=='cpython' and major<8:raise ValueError('RHINO_ENGINE_UNSUPPORTED: CPython ScriptEditor requires Rhino 8')
        if engine=='cpython' or engine=='auto' and major==8:
            script=str(root/'bridges/rhino/start.py')
            return arguments+['/runscript=_-ScriptEditor _Run "'+script+'"']
        if major==8:
            script=str(root/'bridges/rhino/start_ironpython.py')
            if not Path(script).is_file():raise ValueError('HOST_ADAPTER_MISSING: explicit IronPython entry is unavailable')
        return arguments+['/runscript=_-RunPythonScript "'+script+'"']
    if host=='blender':return [str(executable),'--factory-startup','--disable-autoexec','--python',launcher(root,host)['launcher']]
    return [str(executable)]


def rhino_windows_command(command):
    """Rhino parses /runscript itself, not Python's standard argv escaping.

    Quote the macro after '=' and use the vendor-documented parentheses for a
    file path with spaces. No command shell is involved. Delimiter-bearing
    paths are rejected rather than becoming extra Rhino macro instructions.
    """
    if len(command) not in (4,5) or command[1:3]!=['/nosplash','/notemplate'] or len(command)==5 and command[3] not in ('/netfx','/netcore'):
        raise ValueError('RHINO_STARTUP_COMMAND_INVALID')
    match=re.fullmatch(r'/runscript=(_-ScriptEditor _Run|_-RunPythonScript) "([^"\r\n\x00]+)"',command[-1])
    if not match or any(c in str(command[0]) for c in '"\r\n\x00'):
        raise ValueError('RHINO_STARTUP_COMMAND_INVALID')
    path=match.group(2).replace('\\','/')
    if any(c in path for c in '()'):
        raise ValueError('RHINO_STARTUP_PATH_UNSUPPORTED: parentheses in the project path need an explicitly reviewed in-session launch')
    argument='('+path+')' if any(c.isspace() for c in path) else path
    flags=' '.join(command[1:-1])
    return '"'+str(command[0])+'" '+flags+' /runscript="'+match.group(1)+' '+argument+'"'


def connect(host,root=ROOT,start=False,confirmed=False,executable=None,wait_seconds=0,process_provider=processes,popen=subprocess.Popen,native_factory=None):
    if host not in HOSTS:raise ValueError('Unknown host')
    if type(wait_seconds) not in (int,float) or not 0<=wait_seconds<=60:raise ValueError('wait_seconds must be 0..60')
    root=Path(root).resolve()
    if native_factory is None:
        from core.native import NativeClient
        native_factory=NativeClient
    def inspect():
        client=native_factory(root,host)
        bridge=client.call('bridge_status',{});document=client.call('get_document_info',{})
        b=bridge.get('result',{});d=document.get('result',{})
        if bridge.get('ok') is not True or document.get('ok') is not True or type(d.get('process_id')) is not int or d['process_id']<=0 or not d.get('document_key'):raise ValueError('HOST_REPLY_INVALID: authenticated document identity is missing')
        if b.get('process_id')!=d['process_id'] or b.get('document_key')!=d['document_key']:raise ValueError('DOCUMENT_CHANGED_DURING_CHECK: inspect the intended document again')
        ready=d.get('mutation_ready',True) is True and d.get('active_edit_path_count',0)==0
        from core.relocation import status as relocation_status
        migration=relocation_status(root,host,d)
        ready=ready and not migration['required']
        return {'ok':ready,'host':host,'connected':True,'document_read_verified':True,'modeling_ready':ready,'bridge':bridge,'document':document,'relocation':migration}
    try:return inspect()
    except Exception as error:initial={'code':getattr(error,'code','CONNECTION_FAILED'),'message':str(error)}
    inventory=process_provider([host]) if process_provider is processes else process_provider()
    observed=discover(root,{host:str(executable)} if executable else None,inventory,hosts=[host])['hosts'][host]
    result={'ok':False,'host':host,'connected':False,'document_read_verified':False,'modeling_ready':False,'installed':observed['installed'],'running_processes':observed['running_processes'],'error':initial,'automatic_replay':False}
    if not start:
        result['next_action']='Use the host session script via Computer Use; or explicitly start a fresh host when no existing process is running.';return result
    if confirmed is not True:raise ValueError('CONFIRMATION_REQUIRED: start records the user request to launch an installed host')
    if observed['running_processes']:
        result.update(code='EXISTING_HOST_REQUIRES_UI',next_action='Attach the owned bridge through the existing host UI. Do not close or replace the current document.');return result
    if host=='cad':result.update(code='CAD_EXISTING_SESSION_REQUIRED');return result
    if not observed['installed']:result.update(code='HOST_EXECUTABLE_MISSING');return result
    command=launch_command(host,observed['executables'][0]['path'],root)
    startup=None
    if os.name=='nt':
        # These are interactive host sessions, including their license/startup
        # dialogs. Background jobs use their separate --background launcher.
        startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=1
    process_command=rhino_windows_command(command) if os.name=='nt' and host=='rhino' else command
    child=popen(process_command,cwd=str(root),startupinfo=startup,creationflags=0x00000200 if os.name=='nt' else 0)
    result.update(started_process_id=child.pid,command=command,process_command=process_command,started_new_process=True,next_action='Inspect license/login or startup dialogs if the handshake does not become ready.')
    deadline=time.monotonic()+wait_seconds
    while wait_seconds and time.monotonic()<deadline:
        try:return {**inspect(),'host':host,'started_new_process':True,'started_process_id':child.pid}
        except Exception as error:result['last_error']={'code':getattr(error,'code','CONNECTION_FAILED'),'message':str(error)}
        time.sleep(min(0.25,max(0,deadline-time.monotonic())))
    return result

def check_hosts(hosts=None,root=ROOT,exclude=(),native_factory=None,cad_backend=None,cad_executable=None):
    selected=targets(hosts,exclude)
    outcomes={}
    for host in selected:
        if host=='cad' and configured_cad_backend(root,cad_backend)=='file':outcomes[host]=cad_file_status(root,cad_executable)
        else:outcomes[host]=connect(host,root,native_factory=native_factory)
    return readiness(outcomes)


def main():
    class Parser(argparse.ArgumentParser):
        def error(self,message):raise ValueError(message)
    p=Parser(description=__doc__);p.add_argument('action',choices=['discover','plan','deploy','connect','check']);p.add_argument('--hosts','--targets',nargs='+',choices=HOSTS);p.add_argument('--exclude',nargs='+',choices=HOSTS,default=[]);p.add_argument('--auto-targets',action='store_true');p.add_argument('--dry-run',action='store_true');p.add_argument('--start',action='store_true');p.add_argument('--confirmed',action='store_true');p.add_argument('--enable-blender',action='store_true');p.add_argument('--executable',type=Path);p.add_argument('--cad-backend',choices=['auto','file','interactive']);p.add_argument('--cad-executable',type=Path);p.add_argument('--wait-seconds',type=float,default=0);a=p.parse_args()
    if a.action=='plan':return setup_plan(ROOT,a.hosts,a.exclude,a.auto_targets or a.hosts is None,a.cad_backend,a.cad_executable)
    a.hosts=targets(a.hosts,a.exclude)
    if a.executable and len(a.hosts)!=1:raise ValueError('An explicit executable requires exactly one host')
    if a.action=='discover':return discover(ROOT,{a.hosts[0]:str(a.executable)} if a.executable else None,hosts=a.hosts)
    if a.action=='deploy':return deploy(a.hosts,ROOT,a.dry_run,enable_blender=a.enable_blender,confirmed=a.confirmed,cad_backend=a.cad_backend,cad_executable=a.cad_executable)
    if a.action=='check':return check_hosts(a.hosts,cad_backend=a.cad_backend,cad_executable=a.cad_executable)
    outcomes={host:cad_file_status(ROOT,a.cad_executable or a.executable) if host=='cad' and configured_cad_backend(ROOT,a.cad_backend)=='file' else connect(host,ROOT,a.start,a.confirmed,a.executable,a.wait_seconds) for host in a.hosts}
    return readiness(outcomes)


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'error':str(error),'exit_code':1}
    print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(result.get('exit_code',0 if result['ok'] else 1))
