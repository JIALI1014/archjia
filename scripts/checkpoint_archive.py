"""Reviewed external archival/materialization of complete owned checkpoints.

Fresh distributions have no historical index and need no extra step. Archive
mapping is bound to its original root; materialize before old-code rollback or
portable root relocation. This tool never writes a host profile or model.
"""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import owned_components as owned
def main():
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
 for name in ('plan-archive','plan-materialize'):
  child=sub.add_parser(name);child.add_argument('--root',type=Path,default=ROOT);child.add_argument('--checkpoints',nargs='+',required=True);child.add_argument('--output',type=Path,required=True)
  if name=='plan-archive':child.add_argument('--destination',type=Path,required=True)
 child=sub.add_parser('apply');child.add_argument('--plan',type=Path,required=True);child.add_argument('--sha256',required=True);child.add_argument('--confirmed',action='store_true')
 a=p.parse_args()
 if a.action=='apply':return owned.checkpoint_archive_apply(a.plan,a.sha256,a.confirmed)
 return owned.checkpoint_archive_plan(a.root,a.checkpoints,a.output,getattr(a,'destination',None),a.action=='plan-materialize')
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8')
 try:result=main()
 except Exception as error:result={'ok':False,'error':type(error).__name__+': '+str(error),'automatic_replay':False}
 print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result.get('ok') else 2)
