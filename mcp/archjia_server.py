"""ArchJIA's independent stdio MCP broker and native workflow dispatcher."""
from __future__ import annotations
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT))
from core.native import NativeClient, NativeError
from core.schema import validate_arguments
from core import plans,discovery,architecture
from extensions import capture,providers,native_edit,model_sync,layout,layout_shell,pascal,backends,interop,cad_file,task_layout,local_render,task_furniture,task_information,task_preflight,presentation,adobe,workbench,design_canvas,delivery_review

_release_file=ROOT/'release-config.json'
VERSION=json.loads(_release_file.read_text(encoding='utf-8-sig')).get('version','0.4.0') if _release_file.is_file() else '0.4.0'
if not isinstance(VERSION,str) or not VERSION or len(VERSION)>100:raise RuntimeError('Invalid ArchJIA release version')
PERSISTENT_SESSION=False
EXTENSIONS=(capture,providers,native_edit,model_sync,layout,layout_shell,pascal,backends,interop,architecture,cad_file,task_layout,local_render,task_furniture,task_information,task_preflight,presentation,adobe,workbench,design_canvas,delivery_review)
CATALOG=json.loads((ROOT/'core/catalog.json').read_text(encoding='utf-8'))['tools']
CATALOG.extend(plans.tools())
EXTMAP={}
for extension in EXTENSIONS:
    for tool in extension.tools():
        CATALOG.append(tool);EXTMAP[tool['name']]=extension
CATALOG.extend(discovery.tools())
EXECUTE_TOOL='archjia_execute_tool'
CATALOG.append({'name':EXECUTE_TOOL,'description':'Execute a tool discovered and described from the full ArchJIA catalog. Exact target arguments are validated; confirmation, document binding and no-replay rules still apply.',
    'inputSchema':{'type':'object','additionalProperties':False,'properties':{'tool_name':{'type':'string','minLength':1},'arguments':{'type':'object'}},'required':['tool_name','arguments']},
    'annotations':{'readOnlyHint':False,'destructiveHint':True,'idempotentHint':False,'openWorldHint':False}})
GATEWAY_NAMES=frozenset((*discovery.NAMES,EXECUTE_TOOL))
SCHEMAS={item['name']:item['inputSchema'] for item in CATALOG}
if len(SCHEMAS)!=len(CATALOG):raise RuntimeError('Duplicate ArchJIA tool names')
LOCK=threading.RLock()
validate_schema=validate_arguments


@contextmanager
def process_lock():
    path=ROOT/'state/locks/native-broker.lock';path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as handle:
        if handle.seek(0,2)==0:handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:raise NativeError('OPERATION_ACTIVE','Another ArchJIA request owns the workflow lock') from exc
        try:yield
        finally:
            handle.seek(0)
            if os.name=='nt':msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)


def native_call(application,method,params=None):
    return NativeClient(ROOT,application).call(method,params)


def application_client(application):
    return NativeClient(ROOT,application)


def dispatch_native(name,args):
    name=name.removeprefix('archjia_')
    app,separator,action=name.partition('_')
    if not separator or app not in ('sketchup','rhino','blender','revit','cad'):
        raise ValueError('Unknown native operation: '+name)
    action={'run_archjia_script':'run_script','run_modeling_script':'run_script',
            'audit_archjia_model':'audit_model'}.get(action,action)
    return native_call(app,action,args)


class LocalFacade:
    """Adapter for ArchJIA extension context; every call uses the new protocol."""
    validate_arguments=staticmethod(validate_arguments)
    application_client=staticmethod(application_client)


upstream=LocalFacade()
call_upstream=dispatch_native


def context():
    return {'root':ROOT,'native_call':native_call,'upstream':upstream,
            'call_upstream':dispatch_native,'persistent_session':PERSISTENT_SESSION,'catalog':CATALOG}


def advertised_tools():
    profile=os.environ.get('ARCHJIA_TOOL_PROFILE','all')
    if profile not in ('all','discovery'):raise ValueError('ARCHJIA_TOOL_PROFILE must be all or discovery')
    return [item for item in CATALOG if item['name'] in GATEWAY_NAMES] if profile=='discovery' else CATALOG


def host_states():
    states={}
    for app in ('sketchup','rhino','blender','revit','cad'):
        try:
            bridge=native_call(app,'bridge_status',{})
            document=native_call(app,'get_document_info',{})
            data=document.get('result',{})
            ready=bool(data.get('document_key')) and data.get('mutation_ready',True) is True
            states[app]={'connected':True,'modeling_ready':ready,'bridge':bridge,'document':document}
        except Exception as exc:
            states[app]={'connected':False,'modeling_ready':False,'error':str(exc)}
    return states


def call(name,args=None):
    args={} if args is None else args
    if name not in SCHEMAS:raise ValueError('Unknown ArchJIA tool: '+str(name))
    validate_arguments(args,SCHEMAS[name])
    if name==EXECUTE_TOOL:
        target=args['tool_name']
        if target==EXECUTE_TOOL:raise ValueError('Recursive gateway execution is refused')
        # The target obtains the process lock exactly once. It must pass its own
        # schema and all normal native/extension authorization checks.
        return call(target,args['arguments'])
    if name in discovery.NAMES:return discovery.call(name,args,context())
    with LOCK,process_lock():
        if name=='archjia_bridge_status':return {'ok':True,'protocol':'archjia.bridge/1','applications':host_states()}
        if name in EXTMAP:return EXTMAP[name].call(name,args,context())
        if plans.handles(name):return plans.call(name,args,context())
        return dispatch_native(name,args)


def check():
    return {'product':'ArchJIA','version':VERSION,'mode':'native','protocol':'archjia.bridge/1',
        'applications':host_states(),'tool_count':len(CATALOG),
        'providers':providers.call('archjia_provider_status',{},context()),
        'backends':backends.call('archjia_backend_status',{},context()),
        'pascal':pascal.call('archjia_pascal_status',{},context())}


def handle(message):
    def error(ident,code,text):return {'jsonrpc':'2.0','id':ident,'error':{'code':code,'message':text}}
    if not isinstance(message,dict):return error(None,-32600,'JSON-RPC message must be an object')
    ident=message.get('id');method=message.get('method')
    if message.get('jsonrpc')!='2.0' or not isinstance(method,str):return error(ident,-32600,'Invalid JSON-RPC envelope')
    if 'params' in message and not isinstance(message['params'],dict):return error(ident,-32602,'params must be an object')
    if 'id' not in message:return None
    params=message.get('params',{})
    def reply(data):return {'jsonrpc':'2.0','id':ident,'result':data}
    if method=='initialize':
        version=params.get('protocolVersion')
        if version is not None and not isinstance(version,str):return error(ident,-32602,'protocolVersion must be a string')
        supported=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
        return reply({'protocolVersion':version if version in supported else supported[0],
            'capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'archjia','title':'ArchJIA','version':VERSION},
            'instructions':'ArchJIA native bridges. Discover tools, describe exact schemas, then use archjia_execute_tool when a tool is not directly advertised. Read the intended current document before changes. Native writes require confirmation and document identity. Inspect uncertain writes instead of replaying.'})
    if method=='ping':return reply({})
    if method=='tools/list':return reply({'tools':advertised_tools()})
    if method!='tools/call':return error(ident,-32601,'Unknown method')
    try:
        data=call(params.get('name'),params.get('arguments',{}))
        failed=isinstance(data,dict) and data.get('ok') is False
    except Exception as exc:
        data={'ok':False,'error':{'code':getattr(exc,'code','REQUEST_FAILED'),'message':str(exc)}};failed=True
    return reply({'content':[{'type':'text','text':json.dumps(data,ensure_ascii=False,allow_nan=False)}],
        'structuredContent':data,'isError':failed})


def serve():
    global PERSISTENT_SESSION
    PERSISTENT_SESSION=True
    while True:
        line=sys.stdin.buffer.readline(32*1024*1024+1)
        if not line:break
        try:
            if len(line)>32*1024*1024:raise ValueError('Message exceeds size limit')
            response=handle(json.loads(line))
        except (ValueError,UnicodeError) as exc:
            response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':str(exc)}}
        if response is not None:
            sys.stdout.write(json.dumps(response,ensure_ascii=False,allow_nan=False)+'\n');sys.stdout.flush()
    pascal.close_sessions(ROOT)
