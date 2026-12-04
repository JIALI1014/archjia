"""Run selected coordinate, CAD paper-layout and IFC issue tools locally."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core.spatial_exchange import read
from core.schema import validate_arguments
from extensions import interop


def main():
    tools = {row['name']:row for row in interop.tools()}
    names = ('archjia_coordinate_example','archjia_coordinate_check','archjia_cad_paper_layout_create',
             'archjia_cad_paper_layout_check','archjia_ifc_issue_review')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tool',choices=names,required=True)
    parser.add_argument('--params',type=Path,required=True,help='Reviewed UTF-8 JSON argument object')
    args = parser.parse_args()
    params,_ = read(args.params)
    validate_arguments(params,tools[args.tool]['inputSchema'])
    return interop.call(args.tool,params,{'root':ROOT})


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        result = main()
    except (ValueError,OSError,TypeError,KeyError) as error:
        result = {'ok':False,'error':str(error),'automatic_replay':False}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    raise SystemExit(0 if result.get('ok') else 1)
