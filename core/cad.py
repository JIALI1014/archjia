"""Existing multi-vendor CAD COM session adapter; never launches an application."""
import json
from pathlib import Path
import subprocess


def _decode_diagnostic(raw):
    if isinstance(raw,str):return raw
    try:return raw.decode('utf-8-sig')
    except UnicodeDecodeError:return raw.decode('gb18030',errors='replace')


def call(root, method, params, expected=None):
    from core.native import NativeError,request_timeout,_json_load,_valid_json,READS
    executable=Path('C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe')
    if not executable.is_file():raise NativeError('HOST_UNAVAILABLE','Windows COM worker is unavailable')
    from scripts.cad_vendors import selection
    try:
        settings=Path(root)/'config/archjia.json'
        selected=selection(json.loads(settings.read_text(encoding='utf-8-sig')) if settings.is_file() else {},root=root)
    except (ValueError,OSError) as exc:raise NativeError('CAD_SELECTION_INVALID',str(exc)) from exc
    payload=json.dumps({'method':method,'params':params,'expected':expected,'selection':selected},ensure_ascii=False,allow_nan=False)
    try:
        # This setting belongs only to this one trusted helper process. No
        # machine/user execution policy or host security preference is changed.
        result=subprocess.run([str(executable),'-NoLogo','-NoProfile','-NonInteractive','-STA','-ExecutionPolicy','Bypass','-File',str(Path(root)/'bridges/cad/worker.ps1')],
            input=payload.encode('utf-8'),capture_output=True,timeout=request_timeout(params),
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as exc:
        if method in READS:
            raise NativeError('HOST_UNAVAILABLE','Read-only COM inspection timed out; preserve the CAD session and inspect its state') from exc
        raise NativeError('EXECUTION_UNCERTAIN','COM worker timed out; inspect CAD before any further write') from exc
    except OSError as exc:raise NativeError('HOST_UNAVAILABLE','Windows COM worker could not be started') from exc
    try:
        raw=result.stdout.decode('utf-8-sig') if isinstance(result.stdout,bytes) else result.stdout.lstrip('\ufeff')
        reply=_json_load(raw)
        _valid_json(reply)
    except (ValueError,UnicodeError,RecursionError) as exc:
        detail=_decode_diagnostic(result.stderr).strip()[:1500]
        raise NativeError('WORKER_FAILURE','COM worker produced no valid result'+(': '+detail if detail else '')) from exc
    if not isinstance(reply,dict) or type(reply.get('ok')) is not bool:raise NativeError('WORKER_FAILURE','COM worker returned an invalid result envelope')
    if reply.get('ok') is not True:
        error=reply.get('error',{})
        if not isinstance(error,dict) or not isinstance(error.get('code'),str) or not isinstance(error.get('message'),str):
            raise NativeError('WORKER_FAILURE','COM worker error is malformed')
        raise NativeError(error['code'],error['message'])
    if result.returncode or 'result' not in reply:raise NativeError('WORKER_FAILURE','COM worker did not confirm successful completion')
    return reply
