"""Read-only recipient checks; never certifies clean Windows or an AI client's UI.

Run before installation to verify a new package, then after installation to
check local paths, portable runtimes, real MCP stdio and current documents.
No host is launched, no model is changed and no global setting is written.
"""
from __future__ import annotations
import argparse,hashlib,json,os,platform,re,subprocess,sys,uuid
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]

def load(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def checked(state,operation):
    """Keep a damaged package/configuration reviewable without changing it."""
    try:
        result=operation()
        if not isinstance(result,dict) or type(result.get('ok')) is not bool:raise ValueError('Check returned an invalid result')
        return result
    except Exception as error:
        return {'ok':False,'state':state,'error':re.sub(r'\b[0-9a-fA-F]{64}\b','[redacted]',type(error).__name__+': '+str(error))[:1200]}

def configured_paths(root):
    """Validate only owned references; credentials are never returned."""
    root=Path(root).resolve();config=root/'state/native/bridge.json';token=root/'state/native/bridge-token'
    if not config.is_file() or not token.is_file():return {'ok':False,'state':'INITIALIZATION_REQUIRED'}
    try:
        native=load(config);value=token.read_text(encoding='utf-8-sig').strip()
        if not isinstance(native,dict) or native.get('protocol')!='archjia.bridge/1':raise ValueError('Native protocol must be archjia.bridge/1')
        endpoints=native.get('endpoints');ports=[]
        if not isinstance(endpoints,dict):raise ValueError('Native endpoints must be an object')
        for host in ('sketchup','rhino','blender','revit'):
            endpoint=endpoints.get(host)
            if not isinstance(endpoint,dict) or endpoint.get('host')!='127.0.0.1' or type(endpoint.get('port')) is not int or not 1024<=endpoint['port']<=65535:raise ValueError('Expected distinct IPv4 loopback endpoints on ports 1024..65535')
            ports.append(endpoint['port'])
        if len(set(ports))!=len(ports):raise ValueError('Host endpoints must use distinct ports')
        roots=native.get('script_roots')
        if not isinstance(roots,list) or not roots or any(not isinstance(p,str) or not Path(p).is_absolute() or not Path(p).is_dir() for p in roots):raise ValueError('Script roots must be available absolute local directories')
        paths_ok=isinstance(native.get('token_file'),str) and Path(native['token_file']).is_absolute() and Path(native['token_file']).resolve()==token and root in [Path(p).resolve() for p in roots]
    except (OSError,UnicodeError,ValueError,TypeError) as error:return {'ok':False,'state':'NATIVE_CONFIG_INVALID','error':str(error),'credential_value_reported':False}
    credential_ok=re.fullmatch('[0-9a-fA-F]{64}',value) is not None
    try:
        entries=load(root/'.mcp.json')
        if not isinstance(entries,dict) or not isinstance(entries.get('mcpServers'),dict) or not isinstance(entries['mcpServers'].get('archjia'),dict):raise ValueError('Owned MCP entry missing or malformed')
        mcp=entries['mcpServers']['archjia']
        if any(not isinstance(mcp.get(k),str) or not mcp[k] for k in ('command','cwd')) or not isinstance(mcp.get('args'),list) or any(not isinstance(v,str) for v in mcp['args']):raise ValueError('MCP command/cwd must be nonempty strings and args a string list')
        if type(mcp.get('disabled',False)) is not bool or not isinstance(mcp.get('env',{}),dict):raise ValueError('MCP disabled/env fields have invalid types')
        environment=mcp.get('env',{})
        if any(not isinstance(k,str) or not k or '=' in k or '\x00' in k or not isinstance(v,str) or '\x00' in v for k,v in environment.items()):raise ValueError('MCP environment must use valid string names and string values')
        normalized_environment={k.upper():v for k,v in environment.items()}
        if len(normalized_environment)!=len(environment):raise ValueError('MCP environment contains duplicate Windows variable names')
        if normalized_environment.get('ARCHJIA_TOOL_PROFILE','all') not in ('all','discovery'):raise ValueError('MCP tool profile must be all or discovery')
        args=mcp['args'];expected=root/'runtime/python/python.exe'
        command_ok=Path(mcp['command']).is_absolute() and Path(mcp['command']).resolve()==expected and len(args)==3 and args[0]=='-B' and args[2]=='--serve' and Path(args[1]).is_absolute() and Path(args[1]).resolve()==root/'scripts/archjia.py' and Path(mcp['cwd']).is_absolute() and Path(mcp['cwd']).resolve()==root and mcp.get('disabled',False) is False
    except (OSError,UnicodeError,ValueError,TypeError) as error:return {'ok':False,'state':'MCP_CONFIG_INVALID','error':str(error),'credential_value_reported':False}
    return {'ok':paths_ok and credential_ok and command_ok,'native_paths_local':paths_ok,'credential_format_valid':credential_ok,
            'owned_mcp_paths_local':command_ok,'credential_value_reported':False,'global_settings_changed':False}

def mcp_stdio(root):
    root=Path(root).resolve();messages=[
        {'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'archjia-recipient-acceptance','version':'1'}}},
        {'jsonrpc':'2.0','method':'notifications/initialized','params':{}},
        {'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}},
        {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'archjia_discover_tools','arguments':{'query':'cad','limit':3}}}]
    process=subprocess.run([str(root/'runtime/python/python.exe'),'-B',str(root/'scripts/archjia.py'),'--serve'],
        input=''.join(json.dumps(row)+'\n' for row in messages).encode(),capture_output=True,cwd=str(root),timeout=45,
        env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONDONTWRITEBYTECODE':'1','ARCHJIA_TOOL_PROFILE':'discovery'},creationflags=0x08000000 if os.name=='nt' else 0)
    replies=[json.loads(line) for line in process.stdout.decode('utf-8-sig').splitlines() if line.strip()];by_id={row.get('id'):row for row in replies}
    init=by_id.get(1,{}).get('result',{});tools=by_id.get(2,{}).get('result',{}).get('tools',[]);search=by_id.get(3,{}).get('result',{})
    names=[row.get('name') for row in tools];data=search.get('structuredContent',{})
    ok=process.returncode==0 and init.get('serverInfo',{}).get('name')=='archjia' and 'archjia_execute_tool' in names and data.get('ok') is True and search.get('isError') is False
    return {'ok':ok,'returncode':process.returncode,'protocol_version':init.get('protocolVersion'),'gateway_names':names,
            'stderr_summary':re.sub(r'\b[0-9a-fA-F]{64}\b','[redacted]',process.stderr.decode('utf-8-sig',errors='replace'))[:1200] if process.returncode else None,
            'discovery_matches':data.get('total_matches'),'ai_client_loaded_verified':False,'scope':'Real bundled CLI stdio handshake, tools/list and read-only discovery; not the AI client panel.'}

def runtime_imports(root,modules=None):
    root=Path(root);modules=tuple(modules or ('ezdxf','ifcopenshell','shapely','pypdf'));source="import sys,json,importlib\nfrom pathlib import Path\nr=Path(sys.argv[1])\nsys.path[:0]=[str(r),str(r/'runtime/interop-site'),str(r/'runtime/backends-site'),str(r/'runtime/site-packages')]\nrows={}\nfor name in "+repr(modules)+":\n try:\n  m=importlib.import_module(name);rows[name]={'ok':True,'version':str(getattr(m,'__version__','unknown'))}\n except Exception as e:rows[name]={'ok':False,'error':type(e).__name__}\nprint(json.dumps(rows))\n"
    process=subprocess.run([str(root/'runtime/python/python.exe'),'-B','-c',source,str(root)],capture_output=True,timeout=60,
        env={**os.environ,'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','PYTHONIOENCODING':'utf-8'},creationflags=0x08000000 if os.name=='nt' else 0)
    if process.returncode:return {'ok':False,'returncode':process.returncode}
    rows=json.loads(process.stdout.decode('utf-8-sig'))
    valid=isinstance(rows,dict) and set(rows)==set(modules) and all(isinstance(v,dict) and v.get('ok') is True for v in rows.values())
    return {'ok':valid,'imports':rows,'external_engines_verified':False}

def collect(root,phase='after-install',environment='unknown',inspect_hosts=False):
    root=Path(root).resolve();result={'schema_version':'archjia-recipient-acceptance/1','observed_at':datetime.now(timezone.utc).isoformat(),
        'root':str(root),'phase':phase,'environment_declared':environment,'platform':platform.system(),'windows_version':platform.version(),
        'architecture_bits':64 if sys.maxsize>2**32 else 32,'clean_windows_verified':False,'independent_machine_verified':False,
        'no_model_operations':True,'host_processes_started':False,'global_settings_changed':False,'ai_client_loaded_verified':False,'checks':{}}
    if phase=='before-install':
        import build_distribution
        result['checks']['package_integrity']=checked('PACKAGE_INTEGRITY_CHECK_FAILED',lambda:build_distribution.verify(root))
        result['checks']['fresh_native_state']={'ok':not (root/'state/native/bridge-token').exists(),'credential_not_bundled':not (root/'state/native/bridge-token').exists()}
    else:
        result['checks']['project_paths']=checked('PROJECT_PATH_CHECK_FAILED',lambda:configured_paths(root))
        def release_configuration():
            path=root/'release-config.json';value=load(path) if path.is_file() else {'flavor':'full'}
            if not isinstance(value,dict) or value.get('flavor','full') not in ('core','full'):raise ValueError('Expected core/full release configuration')
            return {'ok':True,'flavor':value.get('flavor','full')}
        result['checks']['release_configuration']=checked('RELEASE_CONFIGURATION_INVALID',release_configuration)
        if result['checks']['project_paths']['ok'] and result['checks']['release_configuration']['ok']:
            flavor=result['checks']['release_configuration']['flavor'];result['flavor']=flavor
            result['checks']['mcp_stdio']=checked('MCP_STDIO_CHECK_FAILED',lambda:mcp_stdio(root));result['checks']['portable_python_imports']=checked('PYTHON_IMPORT_CHECK_FAILED',lambda:runtime_imports(root,('core.plans','extensions.layout','extensions.layout_shell')) if flavor=='core' else runtime_imports(root))
            def node_version():
                node=subprocess.run([str(root/'runtime/node/node.exe'),'--version'],capture_output=True,timeout=15,creationflags=0x08000000 if os.name=='nt' else 0)
                return {'ok':node.returncode==0 and re.fullmatch(r'v\d+\.\d+\.\d+',node.stdout.decode('utf-8-sig').strip()) is not None,'version':node.stdout.decode('utf-8-sig').strip()}
            scene_installed=False
            if flavor=='core' and (root/'state/optional-packs/registry.json').is_file():
                import optional_packs
                optional=checked('OPTIONAL_REGISTRY_INVALID',lambda:optional_packs.status(root));result['checks']['optional_registry']=optional
                scene_installed=optional.get('packs',{}).get('scene',{}).get('available') is True
            result['checks']['portable_node']={'ok':True,'state':'OPTIONAL_NOT_BUNDLED','available':False} if flavor=='core' and not scene_installed else checked('NODE_CHECK_FAILED',node_version)
            if flavor=='core':result['optional_capabilities']={'bundled':False,'check_command':'scripts/optional_packs.py status or preflight --group GROUP','missing_optional_components_are_core_failure':False}
        if inspect_hosts and result['checks']['project_paths']['ok'] and result['checks']['release_configuration']['ok']:
            from core.native import NativeClient
            states={}
            for host in ('sketchup','rhino','blender'):
                try:
                    client=NativeClient(root,host);status=client.call('bridge_status',{'timeout_seconds':3})['result'];doc=client.call('get_document_info',{'timeout_seconds':3})['result']
                    bound=status.get('process_id')==doc.get('process_id') and bool(doc.get('document_key'))
                    states[host]={'connected':bound,'document_read_verified':bound,'modeling_ready':bound and doc.get('mutation_ready') is True,'document':doc}
                except Exception as error:states[host]={'connected':False,'modeling_ready':False,'error':str(error)}
            result['hosts']=states
    result['automated_checks_passed']=bool(result['checks']) and all(row.get('ok') is True for row in result['checks'].values())
    result['full_delivery_acceptance_passed']=False
    result['manual_checks_remaining']=['Independent clean Windows evidence','AI client actually loads project MCP/skills','Selected host/version native model and file roundtrip','Repair/update/rollback/uninstall preserve other plugins and documents']
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--phase',choices=['before-install','after-install'],default='after-install');p.add_argument('--environment',choices=['unknown','same-machine-isolation','independent-windows'],default='unknown');p.add_argument('--inspect-hosts',action='store_true');p.add_argument('--report',type=Path);a=p.parse_args()
    result=collect(ROOT,a.phase,a.environment,a.inspect_hosts)
    path=a.report or ROOT/'jobs/recipient-acceptance'/uuid.uuid4().hex/'report.json'
    if not path.is_absolute() or path.exists():raise ValueError('Use a NEW absolute acceptance report path')
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'ok':result['automated_checks_passed'],'report_path':str(path),'full_delivery_acceptance_passed':False,'clean_windows_verified':False},ensure_ascii=False));return 0 if result['automated_checks_passed'] else 2
if __name__=='__main__':raise SystemExit(main())
