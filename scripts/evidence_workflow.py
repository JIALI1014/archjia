"""Create, attach/fetch and verify project reference evidence."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import evidence
parser=argparse.ArgumentParser();parser.add_argument('action',choices=['init','attach','fetch','verify']);parser.add_argument('--bundle',type=Path,required=True)
parser.add_argument('--jurisdiction');parser.add_argument('--effective-date');parser.add_argument('--file',type=Path);parser.add_argument('--url');parser.add_argument('--authority');parser.add_argument('--locator');parser.add_argument('--allowed-host',action='append',default=[]);parser.add_argument('--id')
parser.add_argument('--title')
parser.add_argument('--version',default='current at retrieval');parser.add_argument('--timeout',type=int,default=30);parser.add_argument('--max-bytes',type=int,default=evidence.MAX_BYTES)
if __name__=='__main__':
    args=parser.parse_args()
    try:
        if args.action=='init':result=evidence.init(args.bundle,args.jurisdiction,args.effective_date)
        elif args.action=='attach':result=evidence.attach(args.bundle,args.file,args.url,args.authority,args.locator,args.id,args.title,args.effective_date,args.version)
        elif args.action=='fetch':result=evidence.fetch(args.bundle,args.url,args.authority,args.locator,args.allowed_host,args.id,args.title,args.effective_date,args.version,args.timeout,args.max_bytes)
        else:result=evidence.verify(args.bundle)
    except Exception as exc:result={'ok':False,'error':str(exc)}
    sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(int(result.get('ok') is False))
