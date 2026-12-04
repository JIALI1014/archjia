"""Offline architectural workflow CLI. Preparation never dispatches a host."""
from pathlib import Path
import argparse,json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.dont_write_bytecode=True
from core import architecture as a


def main():
    parser=argparse.ArgumentParser(description='ArchJIA architectural preparation and design evidence')
    commands=parser.add_subparsers(dest='action',required=True)
    for name in ('validate','architect-review'):
        sub=commands.add_parser(name);sub.add_argument('model',type=Path);sub.add_argument('--output',type=Path)
        if name=='architect-review':sub.add_argument('--registry',type=Path)
    sub=commands.add_parser('prepare',aliases=['all']);sub.add_argument('model',type=Path);sub.add_argument('--output-root',type=Path);sub.add_argument('--targets',nargs='+',choices=['sketchup','rhino','blender'],default=['sketchup']);sub.add_argument('--criteria',type=Path)
    for flag in ('layer-map','material-map','style-catalog','registry'):sub.add_argument('--'+flag,type=Path)
    sub=commands.add_parser('parse-requirements');sub.add_argument('input',type=Path);sub.add_argument('--output',type=Path)
    sub=commands.add_parser('compare');sub.add_argument('--baseline-run',type=Path,required=True);sub.add_argument('--candidate-run',type=Path,required=True);sub.add_argument('--objectives',type=Path,required=True);sub.add_argument('--output',type=Path)
    sub=commands.add_parser('status');sub.add_argument('run',type=Path)
    sub=commands.add_parser('list-styles');sub.add_argument('--style-catalog',type=Path)
    sub=commands.add_parser('render-prepare');sub.add_argument('--source-image',type=Path,required=True);sub.add_argument('--view',default='current');sub.add_argument('--style');sub.add_argument('--custom-style');sub.add_argument('--model',type=Path);sub.add_argument('--provider',default='auto');sub.add_argument('--output',type=Path,required=True)
    sub.add_argument('--style-catalog',type=Path)
    for target in ('sketchup','rhino','blender','dxf','prompts'):
        sub=commands.add_parser('generate-'+target);sub.add_argument('model',type=Path);sub.add_argument('--output',type=Path,required=True)
        sub.add_argument('--layer-map',type=Path);sub.add_argument('--material-map',type=Path);sub.add_argument('--style-catalog',type=Path)
    sub=commands.add_parser('project');project=sub.add_subparsers(dest='project_action',required=True)
    project.add_parser('doctor',help='Read actual host/backend availability without starting an application')
    init=project.add_parser('init');init.add_argument('directory',type=Path);init.add_argument('--title',required=True);init.add_argument('--mode',choices=['concept','preliminary','construction_assistance'],default='preliminary');init.add_argument('--model',type=Path);init.add_argument('--targets',nargs='+',choices=['sketchup','rhino','blender'],default=['sketchup'])
    for name in ('check','status'):
        command=project.add_parser(name);command.add_argument('manifest',type=Path)
    command=project.add_parser('run');command.add_argument('manifest',type=Path);command.add_argument('--stage',choices=['parse','validate','build'],default='build');command.add_argument('--plan',action='store_true')
    args=parser.parse_args();action=args.action
    if action=='validate':result=a.validate_model(a.read(args.model))
    elif action=='architect-review':result=a.architect_review(a.read(args.model),registry=args.registry)
    elif action in ('prepare','all'):result=a.prepare(args.model,args.output_root,args.targets,a.read(args.criteria) if args.criteria else None,**{key:getattr(args,key) for key in ('layer_map','material_map','style_catalog','registry')})
    elif action=='parse-requirements':result=a.parse_requirements(args.input)
    elif action=='compare':result=a.compare(args.baseline_run,args.candidate_run,args.objectives)
    elif action=='status':result=a.verify_run(args.run)
    elif action=='list-styles':result={'ok':True,**a.load_styles(args.style_catalog)}
    elif action=='render-prepare':result=a.render_prepare(args.source_image,args.view,args.style,args.model,args.custom_style,args.provider,args.style_catalog)
    elif action=='project':
        if args.project_action=='doctor':
            from mcp import archjia_server
            result=archjia_server.check()
        elif args.project_action=='init':result=a.project_init(args.directory,args.title,args.mode,args.model,args.targets)
        elif args.project_action=='check':result=a.project_check(args.manifest)
        elif args.project_action=='run':result=a.project_run(args.manifest,args.stage,args.plan)
        else:result=a.project_status(args.manifest)
    elif action.startswith('generate-'):
        target=action.removeprefix('generate-');model=a.materialize(a.read(args.model),args.material_map)
        if target=='dxf':
            from core.plans import dxf
            content=dxf(a.drawing_plan(model,args.layer_map))
        elif target=='prompts':
            styles=a.load_styles(args.style_catalog);content={v:styles['styles'][styles['default_style']]['prompt']+'. Preserve the exact '+v+' reference geometry and camera.' for v in ('current','front','right','top','axon')}
        else:content=a.generate_script(model,target)
        a.write_new(args.output,content);result={'ok':True,'output_path':str(args.output.resolve()),'sha256':a.file_hash(args.output),'host_executed':False}
    else:raise ValueError(action)
    if getattr(args,'output',None) and not action.startswith('generate-'):a.write_new(args.output,result)
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));return int(result.get('ok') is False)


if __name__=='__main__':
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):stream.reconfigure(encoding='utf-8',errors='backslashreplace')
    try:raise SystemExit(main())
    except Exception as exc:
        print(json.dumps({'ok':False,'code':getattr(exc,'code','ARCHITECTURE_ERROR'),'error':str(exc)},ensure_ascii=False));raise SystemExit(1)
