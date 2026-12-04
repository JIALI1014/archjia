"""Authenticated, single-attempt ArchJIA bridge client. No legacy adapter imports."""
from pathlib import Path
import json
import math
import re
import socket
import uuid

PROTOCOL = 'archjia.bridge/1'
MAX_REQUEST = 1024 * 1024
MAX_REPLY = 16 * 1024 * 1024
READS = frozenset(('workbench_status','bridge_status','get_document_info','get_scene_info','get_selection','get_context',
                  'audit_model','list_element_types','extract_model','export_context','verify_plan'))


class NativeError(RuntimeError):
    def __init__(self, code, message):
        self.code=code
        super().__init__(code+': '+message)


def _json_pairs(pairs):
    data={}
    for key,value in pairs:
        if key in data:raise ValueError('Duplicate JSON field')
        data[key]=value
    return data


def _reject_constant(value):
    raise ValueError('Nonfinite JSON number')


def _json_load(text):
    return json.loads(text,object_pairs_hook=_json_pairs,parse_constant=_reject_constant)


def _valid_json(value):
    if value is None or type(value) is bool:return
    if type(value) is str:
        try:value.encode('utf-8')
        except UnicodeEncodeError as exc:raise ValueError('String is not valid UTF-8') from exc
        return
    if type(value) in (int,float):
        try:finite=math.isfinite(value)
        except OverflowError:finite=False
        if finite:return
        raise ValueError('Numbers must be finite and representable')
    if isinstance(value,list):
        for item in value:_valid_json(item)
        return
    if isinstance(value,dict) and all(isinstance(key,str) for key in value):
        for item in value.values():_valid_json(item)
        return
    raise ValueError('Value is outside the JSON data model')


def request_timeout(params, maximum=3600):
    value=params.get('timeout_seconds',60)
    if type(value) not in (int,float):raise NativeError('INVALID_TIMEOUT','Timeout must be a finite number')
    try:valid=math.isfinite(value) and 1<=value<=maximum
    except OverflowError:valid=False
    if not valid:raise NativeError('TIMEOUT_UNSUPPORTED','Timeout must be between 1 and '+str(maximum)+' seconds')
    return float(value)


class NativeClient:
    def __init__(self, root, app):
        self.root, self.app = Path(root), app

    def configuration(self):
        path=self.root/'state/native/bridge.json'
        if not path.is_file(): raise NativeError('SETUP_REQUIRED','Run ArchJIA setup to initialize native configuration')
        try:data=_json_load(path.read_text(encoding='utf-8-sig'))
        except (OSError,UnicodeError,ValueError,RecursionError) as exc:
            raise NativeError('CONFIG_INVALID','Native bridge configuration is unreadable or invalid') from exc
        if not isinstance(data,dict):raise NativeError('CONFIG_INVALID','Native configuration must be an object')
        if data.get('protocol')!=PROTOCOL: raise NativeError('PROTOCOL_MISMATCH','Unsupported bridge configuration')
        return data

    def _send(self, method, params, expected=None):
        config=self.configuration()
        from core import relocation
        from core import managed_runtime
        managed_runtime.guard(self.root,self.app,method,params,expected,READS)
        relocation.guard(self.root,self.app,method,params,expected,READS)
        if self.app=='cad':
            from core.cad import call
            return managed_runtime.mask(self.root,self.app,relocation.mask(self.root,self.app,method,call(self.root,method,params,expected)))
        endpoints=config.get('endpoints',{})
        endpoint=endpoints.get(self.app) if isinstance(endpoints,dict) else None
        if not isinstance(endpoint,dict) or endpoint.get('host') not in ('127.0.0.1','::1'):
            raise NativeError('CONFIG_INVALID','A loopback endpoint is required')
        if type(endpoint.get('port')) is not int or not 1<=endpoint['port']<=65535:
            raise NativeError('CONFIG_INVALID','Invalid loopback port')
        token_path=config.get('token_file')
        if not isinstance(token_path,str) or not Path(token_path).is_absolute():
            raise NativeError('CONFIG_INVALID','An absolute native credential path is required')
        try:local_credential=Path(token_path).resolve().parent==(self.root/'state/native').resolve()
        except (OSError,ValueError) as exc:raise NativeError('CONFIG_INVALID','Native credential path is invalid') from exc
        if not local_credential:
            raise NativeError('CONFIG_RELOCATION_REQUIRED','This copy references another project credential; use the reviewed relocation workflow or initialize a clean distribution')
        try:token=Path(token_path).read_text(encoding='utf-8-sig').strip()
        except (OSError,UnicodeError,ValueError) as exc:raise NativeError('CONFIG_INVALID','Native credential is unreadable') from exc
        if len(token)!=64 or any(c not in '0123456789abcdefABCDEF' for c in token):
            raise NativeError('CONFIG_INVALID','Invalid native credential')
        ident=uuid.uuid4().hex
        timeout=request_timeout(params,300 if self.app=='sketchup' else 3600)
        request={'protocol':PROTOCOL,'request_id':ident,'token':token,'method':method,'params':params,'timeout_seconds':timeout}
        if expected is not None:request['expected']=expected
        raw=(json.dumps(request,ensure_ascii=False,allow_nan=False)+'\n').encode('utf-8')
        if len(raw)>MAX_REQUEST:raise NativeError('REQUEST_TOO_LARGE','Request exceeds the one MiB bridge limit')
        sent=False
        try:
            with socket.create_connection((endpoint['host'],endpoint['port']),timeout=3) as connection:
                connection.settimeout(timeout)
                # sendall may send a prefix and then raise. The write outcome is
                # uncertain from the first attempt to transmit, not only on return.
                sent=True;connection.sendall(raw)
                reply=bytearray()
                while b'\n' not in reply:
                    chunk=connection.recv(65536)
                    if not chunk:raise NativeError('TRUNCATED_REPLY','Bridge disconnected before a complete response')
                    reply.extend(chunk)
                    if len(reply)>MAX_REPLY:raise NativeError('REPLY_TOO_LARGE','Bridge response exceeds limit')
        except (OSError,TimeoutError) as exc:
            code='EXECUTION_UNCERTAIN' if sent and method not in READS else 'HOST_UNAVAILABLE'
            raise NativeError(code,'No automatic replay; inspect the host and job evidence. '+str(exc)) from exc
        frame,tail=bytes(reply).split(b'\n',1)
        if tail.strip():raise NativeError('INVALID_REPLY','Exactly one response is allowed per connection')
        try:
            data=_json_load(frame)
            _valid_json(data)
        except (ValueError,UnicodeError,RecursionError) as exc:raise NativeError('INVALID_REPLY','Bridge did not return valid finite JSON') from exc
        if not isinstance(data,dict) or data.get('protocol')!=PROTOCOL or data.get('request_id')!=ident or type(data.get('ok')) is not bool:
            raise NativeError('REPLY_MISMATCH','Response identity or protocol does not match')
        if data['ok'] is False:
            error=data.get('error',{})
            if not isinstance(error,dict) or not isinstance(error.get('code'),str) or not isinstance(error.get('message'),str):
                raise NativeError('INVALID_REPLY','Bridge error is malformed')
            code=error['code'] if re.fullmatch(r'[A-Za-z0-9_-]{1,100}',error['code']) else 'HOST_ERROR'
            raise NativeError(code,error['message'].replace(token,'[redacted]')[:2000])
        if 'result' not in data:raise NativeError('INVALID_REPLY','Successful response has no result')
        return managed_runtime.mask(self.root,self.app,relocation.mask(self.root,self.app,method,{'ok':True,'result':data['result']}))

    def call(self, method, params=None):
        if not isinstance(method,str) or not method:raise NativeError('INVALID_METHOD','A method name is required')
        if params is None:params={}
        if not isinstance(params,dict):raise NativeError('INVALID_ARGUMENTS','params must be a JSON object')
        try:_valid_json(params)
        except (ValueError,RecursionError) as exc:raise NativeError('INVALID_ARGUMENTS','Arguments must contain finite JSON values') from exc
        params=dict(params)
        request_timeout(params,300 if self.app=='sketchup' else 3600)
        expected=None
        if method not in READS:
            if params.get('confirmed') is not True:raise NativeError('CONFIRMATION_REQUIRED','The requested write needs confirmed:true')
            identity=self._send('get_document_info',{})['result']
            if not isinstance(identity,dict) or type(identity.get('process_id')) is not int or identity['process_id']<=0 or not isinstance(identity.get('document_key'),str) or not re.fullmatch('[0-9a-fA-F]{64}',identity['document_key']):
                raise NativeError('DOCUMENT_IDENTITY_MISSING','Host cannot bind this operation to a document')
            expected={'process_id':identity['process_id'],'document_key':identity['document_key']}
            for field,key in [('expected_process_id','process_id'),('expected_document_key','document_key'),
                              ('expected_document_path','path'),('expected_document_runtime_serial_number','document_runtime_serial_number'),
                              ('expected_document_runtime_serial','document_runtime_serial'),('expected_document_runtime_id','document_runtime_id')]:
                if field in params and params[field]!=identity.get(key):raise NativeError('DOCUMENT_CHANGED','Requested document binding does not match '+field)
        return self._send(method,params,expected)
