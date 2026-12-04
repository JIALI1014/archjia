"""Read-only local discovery and a reproducible context-size measurement."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'mcp'))
from core import discovery


def main():
    parser=argparse.ArgumentParser(description='Find exact ArchJIA tools and references without dumping the full catalogue')
    sub=parser.add_subparsers(dest='command',required=True)
    for command in ('search','context','measure'):
        child=sub.add_parser(command);child.add_argument('query');child.add_argument('--host',choices=discovery.HOSTS)
        if command=='search':child.add_argument('--limit',type=int,default=6);child.add_argument('--offset',type=int,default=0)
        if command in ('search','context'):child.add_argument('--context-chars',type=int,default=0 if command=='search' else 6000)
    child=sub.add_parser('describe');child.add_argument('names',nargs='+');child.add_argument('--max-chars',type=int,default=65536)
    child=sub.add_parser('status');child.add_argument('host',choices=discovery.HOSTS)
    args=parser.parse_args()
    if args.command=='context':return discovery.context_pack(ROOT,args.query,args.host,args.context_chars)
    from archjia_server import CATALOG,native_call
    if args.command=='search':return discovery.discover(CATALOG,args.query,args.host,args.limit,args.offset,args.context_chars,ROOT)
    if args.command=='describe':return discovery.describe(CATALOG,args.names,args.max_chars)
    if args.command=='status':return discovery.inspect_host(args.host,native_call)
    return discovery.measure(CATALOG,args.query,args.host)


if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='backslashreplace')
    try:result=main()
    except Exception as error:result={'ok':False,'error':{'code':getattr(error,'code','DISCOVERY_FAILED'),'message':str(error)}}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));raise SystemExit(int(result.get('ok') is False))
