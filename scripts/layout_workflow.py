"""Generate local reviewable layout artifacts; never writes to a host."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'mcp'))
def main():
    from archjia_server import call
    p=argparse.ArgumentParser(description='ArchJIA offline layout and concept wall shell')
    p.add_argument('--request',type=Path,default=ROOT/'examples/layout-request.json');p.add_argument('--candidate',type=int,default=1);p.add_argument('--shell',action='store_true');a=p.parse_args()
    result=call('archjia_layout_generate',{'request_path':str(a.request.resolve())})
    if result.get('ok') and a.shell:result['shell']=call('archjia_layout_build_shell',{'layout_result_path':result['result_path'],'candidate_id':a.candidate})
    print(json.dumps(result,ensure_ascii=False,indent=2));return int(not result.get('ok') or result.get('shell',{}).get('ok') is False)
if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8',errors='backslashreplace');raise SystemExit(main())
