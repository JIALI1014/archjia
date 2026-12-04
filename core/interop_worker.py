"""Child-only library imports avoid changing the bridge/engineering Python environment."""
from pathlib import Path
import collections,contextlib,hashlib,io,json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'runtime/interop-site'))

def input_file(value,suffix):
    path=Path(value)
    if not path.is_absolute() or path.suffix.lower()!=suffix or not path.is_file():raise ValueError('Expected an existing absolute '+suffix+' file')
    if path.stat().st_size>256*1024*1024:raise ValueError('Input exceeds 256 MiB limit')
    return path

def file_hash(path):
    with Path(path).open('rb') as handle:return hashlib.file_digest(handle,'sha256').hexdigest()

def dxf_inspect(path):
    import ezdxf
    doc=ezdxf.readfile(path);audit=doc.audit();entities=list(doc.modelspace())
    return {'ok':True,'valid':not audit.has_errors,'engine':'ezdxf','engine_version':ezdxf.__version__,
        'file_sha256':file_hash(path),'units':int(doc.units),'millimeters':int(doc.units)==4,
        'dxf_version':doc.dxfversion,'entity_count':len(entities),
        'entity_types':dict(collections.Counter(x.dxftype() for x in entities)),
        'layers':dict(collections.Counter(x.dxf.layer for x in entities)),
        'audit_errors':[{'code':int(x.code),'message':x.message} for x in audit.errors],
        'audit_fixes':[{'code':int(x.code),'message':x.message} for x in audit.fixes],
        'warnings':['In-memory audit fixes are reported; the source file is never saved.'] if audit.fixes else []}

def plan_dxf(params):
    import ezdxf
    from core.plans import validate,compile_walls
    if params.get('confirmed') is not True:raise ValueError('confirmed:true is required')
    source=input_file(params['plan_path'],'.json');plan=json.loads(source.read_text(encoding='utf-8-sig'));validate(plan)
    if not validate(plan)['ready_to_draw']:raise ValueError('Plan is not ready to draw; review unresolved scale/geometry')
    path=Path(params['output_path'])
    if not path.is_absolute() or path.suffix.lower()!='.dxf' or path.exists():raise ValueError('Use an absolute NEW .dxf path')
    doc=ezdxf.new('R2010');doc.units=4;space=doc.modelspace();ids=[]
    for item in compile_walls(plan)['entities']:
        layer=item.get('layer','AJ-GEOMETRY')
        if layer not in doc.layers:doc.layers.add(layer,color=plan.get('layer_styles',{}).get(layer,{}).get('color',7))
        attrs={'layer':layer};kind=item['type']
        if kind=='line':entity=space.add_line(item['start_mm'],item['end_mm'],dxfattribs=attrs)
        elif kind=='polyline':entity=space.add_lwpolyline(item['points_mm'],close=item['closed'],dxfattribs=attrs)
        elif kind=='text':
            if 'width_mm' in item or '\n' in item['text']:
                content=item['text'].replace('\\','\\\\').replace('{','\\{').replace('}','\\}').replace('\n',r'\P')
                entity=space.add_mtext(content,dxfattribs={**attrs,'char_height':item['height_mm'],'width':item.get('width_mm',item['height_mm']*12),'rotation':item.get('rotation_deg',0),'insert':(*item['position_mm'],0),'attachment_point':1})
            else:
                entity=space.add_text(item['text'],dxfattribs={**attrs,'height':item['height_mm'],'rotation':item.get('rotation_deg',0)});entity.dxf.insert=(*item['position_mm'],0)
        elif kind=='dimension':
            dimension=space.add_aligned_dim(item['start_mm'],item['end_mm'],distance=item['offset_mm'],override={'dimdec':item['precision']} if 'precision' in item else None,dxfattribs=attrs)
            dimension.render();entity=dimension.dimension
        elif kind=='circle':entity=space.add_circle(item['center_mm'],item['radius_mm'],dxfattribs=attrs)
        elif kind=='arc':entity=space.add_arc(item['center_mm'],item['radius_mm'],item['start_angle_deg'],item['end_angle_deg'],dxfattribs=attrs)
        elif kind=='hatch':
            entity=space.add_hatch(dxfattribs=attrs)
            if item.get('pattern','SOLID').upper()!='SOLID':entity.set_pattern_fill(item['pattern'],scale=item.get('scale',1),angle=item.get('angle_deg',0))
            for index,ring in enumerate(item['loops_mm']):entity.paths.add_polyline_path(ring,is_closed=True,flags=1 if index==0 else 0)
        else:raise ValueError('Unsupported plan entity')
        ids.append({'source_id':item['id'],'handle':entity.dxf.handle,'type':entity.dxftype()})
    path.parent.mkdir(parents=True,exist_ok=True);doc.saveas(path)
    check=dxf_inspect(path)
    if not check['valid']:raise ValueError('Generated DXF failed its readback audit')
    return {**check,'output_path':str(path),'source_sha256':file_hash(source),'entities':ids,'drawn_in_cad':False}

def clean(value):
    if isinstance(value,dict):return {k:clean(v) for k,v in value.items() if k!='id'}
    if isinstance(value,(list,tuple)):return [clean(v) for v in value]
    if value is None or type(value) in (str,bool,int,float):return value
    return str(value)

def ifc_validate(params):
    import ifcopenshell,ifcopenshell.validate
    path=input_file(params['ifc_path'],'.ifc');model=ifcopenshell.open(str(path))
    logger=ifcopenshell.validate.json_logger();ifcopenshell.validate.validate(model,logger,express_rules=True)
    issues=[]
    for item in logger.statements:
        entity=item.get('instance')
        issues.append({'level':item.get('level'),'message':str(item.get('message','')),
            'entity_id':entity.id() if hasattr(entity,'id') else None,'attribute':item.get('attribute')})
    specs=[];ids_hash=None
    if params.get('ids_path'):
        from ifctester import ids
        ids_path=input_file(params['ids_path'],'.ids');raw=ids_path.read_bytes()
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():raise ValueError('IDS external entity declarations are refused')
        requirements=ids.open(str(ids_path),validate=True);requirements.validate(model)
        for spec in requirements.specifications:
            specs.append({'name':spec.name,'status':spec.status,'applicable_count':len(spec.applicable_entities),
                'passed_count':len(spec.passed_entities),'failed_count':len(spec.failed_entities),
                'failed_guids':sorted(getattr(e,'GlobalId',str(e.id())) for e in spec.failed_entities),
                'requirements':[{'description':str(r),'status':r.status,'failure_count':len(r.failures)} for r in spec.requirements]})
        ids_hash=file_hash(ids_path)
    schema_valid=not any(x['level'] in ('error','critical') for x in issues)
    return {'ok':True,'valid':schema_valid and all(x['status'] is True for x in specs),'schema_valid':schema_valid,
        'schema':model.schema,'ifc_sha256':file_hash(path),'ids_sha256':ids_hash,'schema_issues':issues,'specifications':specs,
        'engines':['IfcOpenShell EXPRESS validation']+(['IfcTester IDS'] if ids_hash else []),
        'warnings':['Data validation is not building-code, structural, fire-safety or construction certification.']}

def ifc_index(path):
    import ifcopenshell,ifcopenshell.util.element
    model=ifcopenshell.open(str(path));result={}
    for entity in model.by_type('IfcRoot'):
        guid=entity.GlobalId
        if not guid or guid in result:raise ValueError('Missing or duplicate IFC GlobalId')
        result[guid]={'class':entity.is_a(),'name':getattr(entity,'Name',None),'description':getattr(entity,'Description',None),
            'predefined_type':getattr(entity,'PredefinedType',None),'properties':clean(ifcopenshell.util.element.get_psets(entity))}
    return result

def execute(name,params):
    if name=='archjia_coordinate_check':
        from core import spatial_exchange
        return spatial_exchange.check(params['exchange_path'])
    if name=='archjia_coordinate_example':
        from core import spatial_exchange
        return spatial_exchange.example(**params)
    if name in ('archjia_cad_paper_layout_create','archjia_cad_paper_layout_check'):
        from core import drawing_layout
        return (drawing_layout.create if name.endswith('_create') else drawing_layout.check)(**params)
    if name=='archjia_ifc_issue_review':
        from core import ifc_coordination
        return ifc_coordination.review(**params)
    if name=='archjia_dxf_inspect':return dxf_inspect(input_file(params['dxf_path'],'.dxf'))
    if name=='archjia_plan_export_dxf':return plan_dxf(params)
    if name=='archjia_ifc_validate':return ifc_validate(params)
    if name=='archjia_ifc_compare':
        before=input_file(params['before_path'],'.ifc');after=input_file(params['after_path'],'.ifc')
        a,b=ifc_index(before),ifc_index(after)
        return {'ok':True,'before_sha256':file_hash(before),'after_sha256':file_hash(after),
            'added':sorted(set(b)-set(a)),'removed':sorted(set(a)-set(b)),
            'changed':[{'guid':k,'before':a[k],'after':b[k]} for k in sorted(set(a)&set(b)) if a[k]!=b[k]],
            'warnings':['Information diff only; geometric equality and clashes are not evaluated.']}
    raise ValueError('Unknown offline interop tool')

if __name__=='__main__':
    try:
        params=json.load(sys.stdin);capture=io.StringIO()
        with contextlib.redirect_stdout(capture):result=execute(sys.argv[1],params)
        if capture.getvalue():result['engine_diagnostics']=capture.getvalue()
    except Exception as exc:result={'ok':False,'code':'INTEROP_ERROR','error':type(exc).__name__+': '+str(exc)}
    sys.stdout.reconfigure(encoding='utf-8');print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    raise SystemExit(int(result.get('ok') is False))
