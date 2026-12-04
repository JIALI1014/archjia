"""ArchJIA CLI. All host operations use owned native bridge adapters."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'mcp'))


def verify_backup():
    record=json.loads((ROOT/'_audit/native-migration-backup.json').read_text(encoding='utf-8'))
    backup=Path(record['backup'])
    manifest=json.loads((backup/'BACKUP-MANIFEST.json').read_text(encoding='utf-8'))
    records=manifest.get('files',{})
    if isinstance(records,list):records={x['path']:x['sha256'] for x in records}
    failures=[]
    for relative,entry in records.items():
        path=backup/relative
        digest=entry['sha256'] if isinstance(entry,dict) else entry
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:failures.append(relative)
    return {'ok':not failures,'backup':str(backup),'checked_files':len(records),'failures':failures}


def main():
    class Parser(argparse.ArgumentParser):
        def error(self,message):raise ValueError(message)
    parser=Parser(description='ArchJIA native architectural AI workflow')
    modes=parser.add_mutually_exclusive_group(required=True)
    for flag in ('serve','list-tools','check','verify-original'):modes.add_argument('--'+flag,action='store_true')
    modes.add_argument('--tool');modes.add_argument('--discover');modes.add_argument('--describe-tool',action='append')
    modes.add_argument('--check-host',choices=['sketchup','rhino','blender','revit','cad'])
    parser.add_argument('--params',type=Path)
    parser.add_argument('--hosts','--targets',nargs='+',choices=['sketchup','rhino','blender','revit','cad'])
    parser.add_argument('--exclude',nargs='+',choices=['sketchup','rhino','blender','revit','cad'],default=[])
    parser.add_argument('--cad-backend',choices=['file','interactive']);parser.add_argument('--cad-executable',type=Path)
    args=parser.parse_args()
    if args.verify_original:data=verify_backup()
    else:
        from archjia_server import CATALOG,call,serve
        if args.serve:serve();return 0
        if args.discover is not None:data=call('archjia_discover_tools',{'query':args.discover})
        elif args.describe_tool:data=call('archjia_describe_tools',{'names':args.describe_tool})
        elif args.check or args.check_host:
            sys.path.insert(0,str(ROOT/'scripts'))
            from connect_hosts import check_hosts
            data=check_hosts([args.check_host] if args.check_host else args.hosts,ROOT,args.exclude,cad_backend=args.cad_backend,cad_executable=args.cad_executable)
            data['applications']=data['hosts']
        else:data={'tools':CATALOG} if args.list_tools else call(args.tool,json.loads(args.params.read_text(encoding='utf-8-sig')) if args.params else {})
    print(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False))
    return data.get('exit_code',int(data.get('ok') is False)) if isinstance(data,dict) else 0


if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='backslashreplace')
    try:raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({'ok':False,'error':{'code':getattr(exc,'code','REQUEST_FAILED'),'message':str(exc)}},ensure_ascii=False));raise SystemExit(1)
