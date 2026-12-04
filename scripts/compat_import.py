"""Explicitly import portable project data or translate reviewed legacy CLI calls.

No old broker, plugin or generated script is imported or executed. Source files
stay read-only. Tool translation changes a tool identifier, never user geometry.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,os,re,shutil,sys,uuid
from pathlib import Path,PureWindowsPath
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
MAX_FILE=64*1024*1024
TITLE_TOOL='archjia_cad_create_image_plan_template'
CONFIRMED_TOOLS=frozenset(('archjia_cad_draw_image_plan','archjia_cad_export_pdf_proof'))


def _unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate JSON field: '+key)
        result[key]=value
    return result


def read(path):
    path=Path(path)
    if not path.is_file() or path.stat().st_size>MAX_FILE:raise ValueError('Input must be a local file at most 64 MiB')
    value=json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=_unique_object,
                     parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Non-finite JSON value: '+value)))
    if not isinstance(value,dict):raise ValueError('Expected a JSON object')
    return value


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def owned_path(root,value,label,must_exist=True):
    if not isinstance(value,str) or not value.strip() or '\x00' in value:raise ValueError(label+' must be a nonempty relative path')
    portable=value.replace('\\','/');win=PureWindowsPath(value)
    if Path(portable).is_absolute() or win.is_absolute() or win.drive or '..' in portable.split('/'):raise ValueError(label+' must remain inside the source project')
    path=Path(root).joinpath(*portable.split('/'))
    current=Path(root)
    for part in Path(portable).parts:
        current=current/part
        if current.is_symlink() or (hasattr(current,'is_junction') and current.is_junction()):raise ValueError(label+' must not traverse a link/junction')
    if not path.resolve().is_relative_to(Path(root).resolve()):raise ValueError(label+' leaves the source project')
    if must_exist and (not path.is_file() or path.stat().st_size>MAX_FILE):raise ValueError(label+' is missing or exceeds 64 MiB')
    return path.resolve()


def review_project(manifest_path):
    path=Path(manifest_path).resolve();value=read(path);root=path.parent
    if value.get('schema_version')!='0.1':raise ValueError('Expected an explicitly selected portable project schema 0.1')
    if set(value)!={'schema_version','project','inputs','model','pipeline'}:raise ValueError('Source manifest has missing or unsupported fields')
    project=value['project'];inputs=value['inputs'];model=value['model'];pipeline=value['pipeline']
    if not all(isinstance(x,dict) for x in (project,inputs,model,pipeline)):raise ValueError('Portable project sections must be objects')
    if not isinstance(project.get('title'),str) or not project['title'].strip() or not isinstance(project.get('id'),str) or not project['id'].strip():raise ValueError('Project id and title are required')
    if project.get('mode') not in ('concept','preliminary','construction_assistance'):raise ValueError('Unsupported project mode')
    if set(project)-{'id','title','mode'} or set(inputs)-{'site_cad','requirements','legal_sources'} or set(model)-{'building_model'} or set(pipeline)-{'output_root','execute_sketchup','render_provider'}:raise ValueError('Unknown source manifest settings require an explicit adapter')
    if pipeline.get('execute_sketchup',False) is not False:raise ValueError('Legacy project schema does not authorize automatic model execution')
    if pipeline.get('render_provider') not in ('auto','codex-image-tool','none'):raise ValueError('Unsupported source render provider')
    output_root=owned_path(root,pipeline.get('output_root'),'pipeline.output_root',False)
    if output_root==root:raise ValueError('pipeline.output_root must be a dedicated relative output directory')
    if output_root.exists() and not output_root.is_dir():raise ValueError('pipeline.output_root must name a directory, not an existing input file')
    files=[{'role':'building_model','path':owned_path(root,model.get('building_model'),'model.building_model')}]
    for role in ('site_cad','requirements'):
        item=inputs.get(role)
        if item is not None:files.append({'role':role,'path':owned_path(root,item,'inputs.'+role)})
    legal=inputs.get('legal_sources',[])
    if not isinstance(legal,list) or len(legal)>1000:raise ValueError('legal_sources must contain at most 1000 relative files')
    for index,item in enumerate(legal):files.append({'role':'legal_source_'+str(index),'path':owned_path(root,item,'inputs.legal_sources['+str(index)+']')})
    for item in files:item['sha256']=sha(item['path'])
    return {'manifest':value,'manifest_path':path,'manifest_sha256':sha(path),'files':files}


def import_project(manifest_path,output,targets=None):
    reviewed=review_project(manifest_path);source=reviewed['manifest'];output=Path(output).absolute()
    if not output.is_absolute() or output.exists() or output.is_symlink():raise ValueError('Choose a NEW destination directory; existing projects are preserved')
    if output.resolve().is_relative_to(reviewed['manifest_path'].parent):raise ValueError('Imported project must be outside the original source directory')
    targets=targets or ['sketchup']
    if not isinstance(targets,list) or not targets or len(set(targets))!=len(targets) or any(x not in ('sketchup','rhino','blender') for x in targets):raise ValueError('Choose unique supported target hosts')
    from core import architecture
    building=next(x for x in reviewed['files'] if x['role']=='building_model');building_value=read(building['path'])
    if building_value.get('project',{}).get('mode')!=source['project']['mode']:raise ValueError('Source model mode differs from source manifest; review before importing')
    validation=architecture.validate_model(building_value)
    temporary=output.parent/('.'+output.name+'.import-'+uuid.uuid4().hex);temporary.mkdir(parents=True,exist_ok=False)
    inventory=[];requirements='inputs/requirements.txt'
    for item in reviewed['files']:
        role=item['role'];suffix=item['path'].suffix.lower()
        if not re.fullmatch(r'\.[a-z0-9]{1,12}',suffix):suffix='.bin'
        relative='model/building_model.json' if role=='building_model' else ('inputs/requirements'+suffix) if role=='requirements' else ('inputs/site'+suffix) if role=='site_cad' else ('inputs/legal/'+role+suffix)
        target=temporary/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(item['path'],target)
        if sha(target)!=item['sha256']:raise ValueError('Source changed while importing: '+role)
        if role=='requirements':requirements=relative
        inventory.append({'role':role,'path':relative,'source_sha256':item['sha256'],'copied_sha256':sha(target)})
    if not any(x['role']=='requirements' for x in reviewed['files']):
        path=temporary/requirements;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('# No source requirements were supplied. Add reviewed project requirements here.\n',encoding='utf-8')
    manifest={'schema_version':'archjia-project/1','title':source['project']['title'],'mode':source['project']['mode'],
        'model_path':'model/building_model.json','requirements_path':requirements,'output_path':source['pipeline']['output_root'].replace('\\','/'),'targets':targets}
    receipt={'schema_version':'archjia-compat-import/1','kind':'portable-project-0.1','source_manifest_sha256':reviewed['manifest_sha256'],
        'source_project_id':source['project']['id'],'files':inventory,'render_provider_preference':source['pipeline']['render_provider'],
        'output_root_preference_preserved':True,
        'old_output_history_imported':False,'source_files_changed':False,'model_geometry_changed':False,'host_execution_submitted':False,
        'legal_sources_status':'Retained as source references; no legal rule or approval inferred.','model_validation':validation,
        'notes':['Existing output logs/native success claims are not imported as fresh ArchJIA execution evidence.','Site CAD and legal sources are retained in inputs and the import receipt; the model is the reviewed geometric input.']}
    (temporary/'archjia.project.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (temporary/'compat-import.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if sha(reviewed['manifest_path'])!=reviewed['manifest_sha256']:raise ValueError('Source manifest changed while importing')
    temporary.rename(output)
    return {'ok':True,'manifest_path':str(output/'archjia.project.json'),'receipt_path':str(output/'compat-import.json'),'model_ready':validation['ok'],
        'source_files_changed':False,'host_execution_submitted':False,'file_count':len(inventory)}


def translate_tool_name(name,catalog):
    if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,159}',name):raise ValueError('Invalid tool identifier')
    legacy='arch'+'flow';normalized=re.sub(legacy,'archjia',name,flags=re.I)
    if not normalized.startswith('archjia_'):normalized='archjia_'+normalized
    known={t['name']:t for t in catalog}
    if normalized not in known:raise ValueError('No compatible ArchJIA tool entry for the selected identifier')
    return normalized


def _json_digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()


def review_tool_call(name,params,catalog,confirmed=False,title_override=None):
    """Validate a translated call without touching files, locks or native hosts.

    Return a public review and a separate private copy of the effective arguments.
    Reviews record field hashes rather than dumping arbitrary argument values.
    """
    from core.schema import validate_arguments
    resolved=translate_tool_name(name,catalog);known={tool['name']:tool for tool in catalog}
    if not isinstance(params,dict):raise ValueError('Tool arguments must be a JSON object')
    source_hash=_json_digest(params);effective=copy.deepcopy(params);schema=known[resolved]['inputSchema']
    review={'ok':True,'schema_version':'archjia-compat-call-review/1','source_tool':name,'resolved_tool':resolved,
            'input_schema':schema,'input_schema_sha256':_json_digest(schema),'source_arguments_sha256':source_hash,
            'execution_submitted':False,'argument_fields':sorted(params),'argument_changes':[],
            'validation_scope':'Published JSON argument contracts only; referenced files, host availability, document identity and geometry are checked during actual execution.',
            'source_arguments_modified':False,'source_files_modified':False,'contract_changes':[]}
    def blocked(code,message,**details):
        review.update(ok=False,code=code,error=message,**details)
        review['effective_arguments_sha256']=_json_digest(effective)
        review['arguments_validated']=False
        return review,effective
    if confirmed:
        if 'confirmed' in effective and effective['confirmed'] is not True:
            return blocked('CONFLICTING_CONFIRMATION','The explicit --confirmed flag conflicts with the source confirmed value. Review and update the source arguments; no call was submitted.')
        if 'confirmed' not in effective:
            effective['confirmed']=True
            review['argument_changes'].append({'field':'confirmed','action':'add','value':True,'basis':'Explicit --confirmed on this invocation; never inferred from a legacy alias or dry-run.'})
    if title_override is not None:
        if resolved!=TITLE_TOOL:
            return blocked('TITLE_OVERRIDE_UNSUPPORTED','--title applies only to the CAD image-plan template call.')
        original=effective.get('title')
        effective['title']=title_override
        review['argument_changes'].append({'field':'title','action':'explicit replacement' if 'title' in params else 'explicit addition',
            'source_characters':len(original) if isinstance(original,str) else None,
            'source_value_sha256':_json_digest(original),'replacement':title_override,'replacement_characters':len(title_override) if isinstance(title_override,str) else None,
            'basis':'Explicit --title; the source JSON is preserved and no automatic truncation is performed.'})
    if resolved==TITLE_TOOL:
        maximum=schema.get('properties',{}).get('title',{}).get('maxLength')
        review['contract_changes'].append({'field':'title','maximum_characters':maximum,'legacy_unbounded_string':True,'automatic_truncation':False})
        title=effective.get('title')
        if isinstance(title,str) and maximum is not None and len(title)>maximum:
            return blocked('TITLE_MIGRATION_REQUIRED','The title exceeds the current contract. Supply an explicitly reviewed --title or edit a new argument file; the original title is retained unchanged.',
                migration_review={'field':'title','source_characters':len(title),'maximum_characters':maximum,'source_value_sha256':_json_digest(title),'source_retained':True,'replacement_required':True,'automatic_truncation':False})
    if resolved in CONFIRMED_TOOLS:
        review['contract_changes'].append({'field':'confirmed','required_value':True,'legacy_call_may_omit':True,'automatically_granted':False})
        if effective.get('confirmed') is not True:
            return blocked('CONFIRMATION_REQUIRED','The current native-write contract requires explicit confirmed:true. Legacy tool translation and dry-run never grant it.')
    try:
        validate_arguments(effective,schema)
        if resolved=='archjia_execute_tool':
            target=effective['tool_name']
            if target==resolved:raise ValueError('Recursive gateway execution is refused')
            if target not in known:raise ValueError('Unknown gateway target tool: '+str(target))
            validate_arguments(effective['arguments'],known[target]['inputSchema'])
            review['gateway_target_validated']=target
    except ValueError as error:
        return blocked('ARGUMENT_VALIDATION_FAILED',str(error))
    review.update(arguments_validated=True,effective_arguments_sha256=_json_digest(effective),argument_fields=sorted(effective))
    return review,effective


def tool_call(name,params=None,*,dry_run=False,confirmed=False,title_override=None,broker=None):
    if broker is None:
        from mcp import archjia_server as broker
    review,effective=review_tool_call(name,{} if params is None else params,broker.CATALOG,confirmed,title_override)
    if not review['ok'] or dry_run:return review
    # Exactly one normal broker call; all host/document/no-replay guards remain.
    result=broker.call(review['resolved_tool'],effective)
    review['execution_submitted']=True
    review['execution_scope']='One broker invocation; native/file execution and readiness depend on the returned outcome.'
    if isinstance(result,dict):return dict(result,compatibility_review=review)
    return {'ok':True,'result':result,'compatibility_review':review}


def project_cli(arguments,import_to=None):
    from core import architecture as a
    parser=argparse.ArgumentParser(prog='ArchJIA compatibility project CLI');commands=parser.add_subparsers(dest='action',required=True)
    doctor=commands.add_parser('doctor');doctor.add_argument('--core-skill');doctor.add_argument('--json',action='store_true')
    init=commands.add_parser('init');init.add_argument('path',type=Path);init.add_argument('--title',required=True);init.add_argument('--mode',choices=['concept','preliminary','construction_assistance'],default='preliminary');init.add_argument('--core-skill');init.add_argument('--model',type=Path)
    for action in ('check','status','run'):
        cmd=commands.add_parser(action);cmd.add_argument('manifest',type=Path)
        if action=='run':cmd.add_argument('--stage',choices=['parse','validate','build'],default='build');cmd.add_argument('--plan',action='store_true');cmd.add_argument('--core-skill')
    args=parser.parse_args(arguments)
    note=None
    if getattr(args,'core_skill',None):
        if not Path(args.core_skill).is_dir():raise ValueError('The explicitly supplied source skill directory is unavailable')
        note='The selected source skill is not executed. ArchJIA uses its own implementation; import reviewed data explicitly.'
    if args.action=='doctor':
        from mcp import archjia_server
        result=archjia_server.check()
        if note:result['compatibility_note']=note
        return result
    if args.action=='init':
        result=a.project_init(args.path,args.title,args.mode,args.model)
        if args.core_skill:result['compatibility_note']='Source skill code is never executed. Use --model to explicitly carry reviewed geometry into the new ArchJIA project; the default template has no invented dimensions.'
        return result
    manifest=args.manifest;value=read(manifest)
    if value.get('schema_version')=='0.1':
        if import_to:manifest=Path(import_project(manifest,import_to)['manifest_path'])
        elif args.action=='check':
            review=review_project(manifest);return {'ok':True,'schema_version':'0.1','source_manifest_sha256':review['manifest_sha256'],'referenced_files':len(review['files']),'native_execution_verified':False,'explicit_import_required_for_run':True}
        else:raise ValueError('EXPLICIT_IMPORT_REQUIRED: use cli --import-to NEW_DIRECTORY -- '+args.action+' SOURCE_MANIFEST')
    if args.action=='check':return a.project_check(manifest)
    if args.action=='status':return a.project_status(manifest)
    result=a.project_run(manifest,args.stage,args.plan)
    if note:result['compatibility_note']=note
    return result


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);commands=parser.add_subparsers(dest='action',required=True)
    project=commands.add_parser('project');project.add_argument('manifest',type=Path);project.add_argument('--output',type=Path,required=True);project.add_argument('--targets',nargs='+',choices=['sketchup','rhino','blender'])
    cli=commands.add_parser('cli');cli.add_argument('--import-to',type=Path);cli.add_argument('arguments',nargs=argparse.REMAINDER)
    tool=commands.add_parser('tool');tool.add_argument('name');tool.add_argument('--params',type=Path);tool.add_argument('--dry-run',action='store_true',help='Validate actual current argument schemas without invoking a broker operation')
    tool.add_argument('--confirmed',action='store_true',help='Explicit confirmation for this invocation; conflicting source values are refused')
    tool.add_argument('--title',dest='title_override',help='Explicit reviewed replacement title for the CAD template; never truncates the source title')
    args=parser.parse_args(argv)
    if args.action=='project':return import_project(args.manifest,args.output,args.targets)
    if args.action=='cli':return project_cli(args.arguments[1:] if args.arguments[:1]==['--'] else args.arguments,args.import_to)
    params=read(args.params) if args.params else {}
    return tool_call(args.name,params,dry_run=args.dry_run,confirmed=args.confirmed,title_override=args.title_override)


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:result=main()
    except Exception as exc:result={'ok':False,'code':getattr(exc,'code','COMPATIBILITY_ERROR'),'error':str(exc)}
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));raise SystemExit(int(result.get('ok') is False))
