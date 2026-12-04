"""Prepare, collect and review ChatGPT/image-API architectural presentation images."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import render_delivery as workflow

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('preflight','prepare','record','review'));p.add_argument('--params',type=Path)
    args=p.parse_args();params=workflow.read(args.params) if args.params else {}
    if args.action=='preflight':return workflow.preflight(**params)
    return getattr(workflow,args.action)(ROOT,**params)

if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as error:result={'ok':False,'state':'FAILED','error':str(error),'automatic_replay':False}
    print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result.get('ok') else 1)
