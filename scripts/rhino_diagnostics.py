"""Read-only Rhino process, engine evidence and authenticated document checks.

Does not launch Rhino, execute macros, install packages, reset engines, alter
licenses, or change application/user configuration. Logs are text, not SQLite.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core.native import NativeClient, NativeError

def process_inventory():
    if os.name!='nt':
        return {'ok':False,'code':'PLATFORM_UNSUPPORTED','processes':[]}
    ps=Path(os.environ.get('WINDIR','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    source="""[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding
$ErrorActionPreference='Stop'
$items=@(Get-CimInstance Win32_Process -Filter "Name='Rhino.exe'" | ForEach-Object {
 $version=$null
 if($_.ExecutablePath){$version=(Get-Item -LiteralPath $_.ExecutablePath).VersionInfo.FileVersion}
 [PSCustomObject]@{process_id=[int]$_.ProcessId;executable=$_.ExecutablePath;file_version=$version}
})
ConvertTo-Json -InputObject $items -Depth 4 -Compress
"""
    try:
        result=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-EncodedCommand',base64.b64encode(source.encode('utf-16-le')).decode('ascii')],
                              capture_output=True,timeout=20)
        if result.returncode:
            return {'ok':False,'code':'PROCESS_QUERY_FAILED','processes':[]}
        rows=json.loads(result.stdout.decode('utf-8-sig'))
        if not isinstance(rows,list): raise ValueError('Process query returned a non-list')
        return {'ok':True,'processes':rows}
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return {'ok':False,'code':'PROCESS_QUERY_FAILED','processes':[]}

def log_evidence(folder, max_files=8):
    """Bounded text inspection. Registration messages are never an execution pass."""
    folder=Path(folder)
    if not folder.is_dir(): return []
    paths=sorted((p for p in folder.glob('rhinocode_*') if p.is_file()),key=lambda p:p.stat().st_mtime,reverse=True)[:max_files]
    rows=[]
    for path in paths:
        size=path.stat().st_size
        with path.open('rb') as stream:
            header=stream.read(32)
            stream.seek(max(0,size-32768)); raw=stream.read(32768)
        text=raw.decode('utf-8-sig',errors='replace').rstrip('\x00')
        sqlite=header.startswith(b'SQLite format 3\x00')
        lines=text.splitlines()
        errors=[line for line in lines if re.search(r'(^Error\b|Exception|Traceback|TypeInitialization|could not|failed)',line,re.I)]
        runtime=[line for line in lines if any(mark in line for mark in ('Creating python','Engine Type:','Language Registered: Python','PYTHONHOME:'))]
        def safe(line): return re.sub(r'\b[0-9a-fA-F]{64}\b','[redacted-hex]',line)[:1500]
        rows.append({'path':str(path),'bytes':size,'format':'sqlite' if sqlite else 'text' if size else 'empty',
                     'tail_bytes_inspected':len(raw),'tail_sha256':hashlib.sha256(raw).hexdigest(),
                     'error_lines':[safe(v) for v in errors[-8:]],'runtime_lines':[safe(v) for v in runtime[-5:]],
                     'proves_script_execution':False})
    return rows

def startup_evidence(root, running_pids):
    rows=[]
    folder=Path(root)/'state/native/diagnostics'
    if not folder.is_dir(): return rows
    for path in sorted(folder.glob('rhino-*.json')):
        if not re.fullmatch(r'rhino-(start|engine)-[0-9]+\.json',path.name):continue
        if path.stat().st_size>65536:continue
        try:
            receipt=json.loads(path.read_text(encoding='utf-8'))
            pid=receipt.get('process_id')
            # Do not copy arbitrary receipts/fields into reports: no config or token.
            rows.append({'path':str(path),'process_id':pid,'belongs_to_running_pid':pid in running_pids,
                         'phase':receipt.get('phase'),'host_version':receipt.get('host_version'),
                         'python_implementation':receipt.get('python_implementation'),
                         'python_version':receipt.get('python_version'),'errors':receipt.get('errors',[])})
        except (OSError,ValueError,AttributeError):
            rows.append({'path':str(path),'phase':'INVALID_RECEIPT','belongs_to_running_pid':False})
    return rows

def collect(root=ROOT, logs=None, processes=None, client=None):
    root=Path(root).resolve()
    inventory=process_inventory() if processes is None else processes
    running={r['process_id'] for r in inventory.get('processes',[]) if type(r.get('process_id')) is int}
    starts=startup_evidence(root,running)
    status={'checked':True,'ok':False}; document={'checked':False,'ok':False}
    client=client or NativeClient(root,'rhino')
    try:
        status=client.call('bridge_status',{'timeout_seconds':3})
        document=client.call('get_document_info',{'timeout_seconds':3})
    except NativeError as error:
        failure={'checked':True,'ok':False,'code':error.code,'message':str(error)}
        if not status.get('ok'): status=failure
        else: document=failure
    identity=document.get('result',{}) if document.get('ok') else {}
    bridge=status.get('result',{}) if status.get('ok') else {}
    ready=bool(status.get('ok') and document.get('ok') and bridge.get('connected') is True
               and type(identity.get('process_id')) is int and identity['process_id']>0
               and re.fullmatch(r'[0-9a-fA-F]{64}',identity.get('document_key',''))
               and bridge.get('process_id')==identity['process_id']
               and bridge.get('document_key')==identity['document_key'])
    phase='DOCUMENT_READY' if ready else 'ENGINE_STARTUP_FAILED' if any(r.get('belongs_to_running_pid') and r.get('phase')=='START_FAILED' for r in starts) else 'BRIDGE_UNAVAILABLE'
    return {'schema_version':'archjia-rhino-diagnostics/1','checked_at':datetime.now(timezone.utc).isoformat(),
            'read_only':True,'host_started':False,'model_changed':False,'automatic_retry':False,
            'process_inventory':inventory,'engine_logs':log_evidence(logs or Path.home()/'.rhinocode/logs'),
            'startup_receipts':starts,'bridge_status':status,'document_read':document,'phase':phase,
            'modeling_ready':ready,'stable_geometry_acceptance':False,'license_state':'not_verified_by_this_read_only_tool',
            'guidance':[
                'A text log must not be queried as SQLite; language registration alone is not script execution.',
                'No startup receipt may mean the script never began. Do not infer its cause from the missing file alone.',
                'If RhinoCode throws before probe.py begins, inspect the visible error/inner exception and the installed host engine.',
                'Use an explicitly selected compatible engine or repair/update a supported licensed Rhino installation; do not reset global runtimes automatically.',
                'After a fresh handshake/document read, run geometry/save/reopen tests only in a separate test document.',
            ]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--logs',type=Path)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.output and (not args.output.is_absolute() or not args.output.parent.is_dir() or args.output.exists()):
        parser.error('--output must be a new absolute path with an existing parent')
    result=collect(args.root,args.logs)
    if args.output:
        with args.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result['modeling_ready'] else 2

if __name__=='__main__':raise SystemExit(main())
