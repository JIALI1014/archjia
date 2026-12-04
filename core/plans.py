"""ArchJIA plan contracts, orthographic extraction and evidence-based CAD jobs.

This module performs local geometry work without opening a host. Native writes are
delegated once to the supplied authenticated native_call adapter.
"""
from __future__ import annotations
import copy
import hashlib
import html
import json
import math
from pathlib import Path
import re
import uuid

PLAN_SCHEMA = 'archjia-plan/1'
SNAPSHOT_SCHEMA = 'archjia-snapshot/1'
PLAN_TOOLS = tuple('archjia_' + name for name in (
    'cad_prepare_professional_plan', 'cad_audit_wall_topology', 'cad_get_image_plan_contract',
    'cad_diagnose', 'cad_status', 'cad_export_context', 'cad_create_image_plan_template',
    'cad_validate_image_plan', 'cad_audit_construction_standards', 'cad_preview_image_plan',
    'cad_draw_image_plan', 'cad_verify_image_plan_render', 'cad_sync_image_plan_dimensions',
    'cad_export_pdf_proof', 'link_get_contract', 'link_diagnose', 'link_extract_model',
    'link_prepare_drawing', 'link_draw_prepared', 'link_run_workflow', 'link_verify_job', 'cad_convert_legacy_plan'))
SAFE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$')
LAYER = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$')
MAX_ITEMS = 100000
MAX_FILE = 64 * 1024 * 1024
SCALES = (20, 25, 50, 75, 100, 125, 150, 200)


class PlanError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def handles(name):
    return ('archjia_' + name if not name.startswith('archjia_') else name) in PLAN_TOOLS


def tools():
    """Only the additional converter; existing plan tool schemas live in catalog.json."""
    return [{'name':'archjia_cad_convert_legacy_plan',
             'description':'Explicitly convert a reviewed ImagePlan 1.0 into independent ArchJIA millimetre primitives; preserve the input and write a conversion receipt.',
             'inputSchema':{'type':'object','properties':{
                 'plan_path':{'type':'string'},'output_path':{'type':'string'},
                 'apply_source_dimensions':{'type':'boolean','default':False}},
                 'required':['plan_path','output_path'],'additionalProperties':False}}]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def snapshot_digest(value):
    """Bind document and exported geometry; ignore title, modified flags and UI state."""
    data={key:value.get(key) for key in ('schema_version','units','process_id','document_key','path','faces','edges')}
    data['include_hidden']=value.get('include_hidden',False)
    return digest(data)


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _number(value, label, positive=False):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e9 or (positive and value <= 0):
        raise PlanError('INVALID_GEOMETRY', label + ' must be a finite ' + ('positive ' if positive else '') + 'number within 1e9 mm')
    return float(value)


def _point(value, label, dimension=2):
    if not isinstance(value, list) or len(value) != dimension:
        raise PlanError('INVALID_GEOMETRY', label + ' must be a ' + str(dimension) + '-vector')
    return [_number(item, label) for item in value]


def _keys(value, allowed, required=(), label='object'):
    if not isinstance(value, dict) or set(value) - set(allowed) or set(required) - set(value):
        raise PlanError('INVALID_PLAN', label + ' has missing or unsupported fields')


def _id(value):
    if not isinstance(value, str) or not SAFE.fullmatch(value):
        raise PlanError('INVALID_PLAN', 'IDs must be safe 1..160 character identifiers')


def _path(value, context):
    if not isinstance(value, str) or not value or '\x00' in value:
        raise PlanError('INVALID_PATH', 'A local path is required')
    p = Path(value)
    return p.resolve() if p.is_absolute() else (Path(context['root']) / p).resolve()


def _read(path):
    p = Path(path)
    if p.stat().st_size > MAX_FILE:
        raise PlanError('INPUT_TOO_LARGE', 'JSON input exceeds 64 MiB')
    return json.loads(p.read_text(encoding='utf-8-sig'))


def _write(path, data, replace=False):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
    if replace:
        temporary = p.with_name(p.name + '.' + uuid.uuid4().hex + '.tmp')
        temporary.write_text(text, encoding='utf-8')
        temporary.replace(p)
    else:
        with p.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(text)
    return str(p)


def _native(context, app, method, params):
    callback = context.get('native_call')
    if not callable(callback):
        raise PlanError('HOST_UNAVAILABLE', 'No native host adapter is configured')
    response = callback(app, method, params)
    if not isinstance(response, dict) or response.get('ok') is not True:
        error = response.get('error', {}) if isinstance(response, dict) else {}
        raise PlanError(error.get('code', 'HOST_ERROR') if isinstance(error, dict) else 'HOST_ERROR',
                        error.get('message', str(response)) if isinstance(error, dict) else str(error))
    result = response.get('result')
    if not isinstance(result, dict):
        raise PlanError('INVALID_NATIVE_RECEIPT', 'Native adapter returned no structured result')
    return result


def template(title='ArchJIA plan', source_image=None):
    source = {'kind': 'manual', 'dimensions_confirmed': True}
    if source_image:
        source = {'kind': 'image', 'image_path': str(source_image), 'dimensions_confirmed': False,
                  'mm_per_pixel': None}
    return {'schema_version': PLAN_SCHEMA, 'units': 'mm', 'title': title,
            'output_scale': 50, 'source': source, 'entities': [], 'walls': [], 'rooms': [], 'notes': []}


def _polygon(points, label):
    if not isinstance(points, list) or not 3 <= len(points) <= MAX_ITEMS:
        raise PlanError('INVALID_GEOMETRY', label + ' needs at least three vertices')
    points = [_point(p, label) for p in points]
    if len({tuple(p) for p in points}) < 3:
        raise PlanError('INVALID_GEOMETRY', label + ' is degenerate')
    area = abs(sum(a[0]*b[1] - b[0]*a[1] for a, b in zip(points, points[1:] + points[:1]))) / 2
    if area < 1e-6:
        raise PlanError('INVALID_GEOMETRY', label + ' has zero area')
    try:
        from shapely.geometry import Polygon
        if not Polygon(points).is_valid:
            raise PlanError('INVALID_GEOMETRY', label + ' self intersects or is invalid')
    except ImportError:
        # Explicit segment intersection test for a simple ring; no dependency needed.
        def orient(a, b, c):
            return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
        segments = list(zip(points, points[1:] + points[:1]))
        for i, (a, b) in enumerate(segments):
            for j, (c, d) in enumerate(segments):
                if j <= i + 1 or (i == 0 and j == len(segments)-1): continue
                if orient(a,b,c)*orient(a,b,d) <= 0 and orient(c,d,a)*orient(c,d,b) <= 0 and max(min(a[0],b[0]),min(c[0],d[0])) <= min(max(a[0],b[0]),max(c[0],d[0])) and max(min(a[1],b[1]),min(c[1],d[1])) <= min(max(a[1],b[1]),max(c[1],d[1])):
                    raise PlanError('INVALID_GEOMETRY', label + ' self intersects')
    return area


def validate(plan):
    _keys(plan, ('schema_version','units','title','output_scale','source','entities','walls','rooms','notes','source_dimensions','quality','semantics','layer_styles'),
          ('schema_version','units','source','entities'), 'plan')
    if plan['schema_version'] != PLAN_SCHEMA:
        raise PlanError('PLAN_SCHEMA_MIGRATION_REQUIRED', 'Use archjia-plan/1; legacy plans need an explicit reviewed conversion')
    if plan['units'] != 'mm': raise PlanError('UNITS_MISMATCH', 'Only world-space millimetres are supported')
    styles=plan.get('layer_styles',{})
    if not isinstance(styles,dict):raise PlanError('INVALID_LAYER_STYLE','layer_styles must be an object')
    for name,style in styles.items():
        if not isinstance(name,str) or not LAYER.fullmatch(name) or not isinstance(style,dict) or set(style)-{'color'} or type(style.get('color')) is not int or not 1<=style['color']<=255:raise PlanError('INVALID_LAYER_STYLE','Layer styles need safe names and ACI color 1..255')
    if not isinstance(plan.get('title', ''), str) or len(plan.get('title', '')) > 160:
        raise PlanError('INVALID_PLAN', 'title must contain at most 160 characters')
    if plan.get('output_scale', 50) not in SCALES or type(plan.get('output_scale', 50)) not in (int,float):
        raise PlanError('INVALID_PLAN', 'Unsupported output_scale')
    source = plan['source']
    _keys(source, ('kind','dimensions_confirmed','mm_per_pixel','image_path','snapshot_path','snapshot_sha256','process_id','document_key','path','view','projection'), ('kind',), 'source')
    if source['kind'] not in ('manual','image','sketchup'):
        raise PlanError('INVALID_PLAN', 'Unsupported source.kind')
    if 'dimensions_confirmed' in source and type(source['dimensions_confirmed']) is not bool:
        raise PlanError('INVALID_PLAN', 'dimensions_confirmed must be boolean')
    if source['kind'] == 'image' and source.get('mm_per_pixel') is not None:
        _number(source['mm_per_pixel'], 'mm_per_pixel', True)
    seen = set()
    for group in ('entities','walls','rooms'):
        items = plan.get(group, [])
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise PlanError('INPUT_TOO_LARGE', group + ' exceeds the item limit')
        for entity in items:
            if not isinstance(entity, dict): raise PlanError('INVALID_PLAN', group + ' item must be an object')
            _id(entity.get('id'))
            if entity['id'] in seen: raise PlanError('DUPLICATE_ID', entity['id'])
            seen.add(entity['id'])
            if group == 'walls':
                _keys(entity, ('id','start_mm','end_mm','thickness_mm','layer'), ('id','start_mm','end_mm','thickness_mm'), 'wall')
                a,b = _point(entity['start_mm'],'wall start'),_point(entity['end_mm'],'wall end')
                if math.dist(a,b) < 1e-6: raise PlanError('INVALID_GEOMETRY','Wall has zero length')
                _number(entity['thickness_mm'],'wall thickness',True)
            elif group == 'rooms':
                _keys(entity, ('id','name','points_mm'), ('id','points_mm'), 'room')
                _polygon(entity['points_mm'], 'room')
                if not isinstance(entity.get('name',''),str): raise PlanError('INVALID_PLAN','Room name must be text')
            else:
                kind = entity.get('type')
                common = ('id','type','layer','source_id','role')
                if kind == 'line':
                    _keys(entity, common+('start_mm','end_mm'), ('id','type','start_mm','end_mm'), 'line')
                    if math.dist(_point(entity['start_mm'],'line start'),_point(entity['end_mm'],'line end')) < 1e-6:
                        raise PlanError('INVALID_GEOMETRY','Line has zero length')
                elif kind == 'polyline':
                    _keys(entity, common+('points_mm','closed'), ('id','type','points_mm','closed'), 'polyline')
                    if type(entity['closed']) is not bool: raise PlanError('INVALID_PLAN','closed must be boolean')
                    points=entity['points_mm']
                    if not isinstance(points,list) or not 2 <= len(points) <= MAX_ITEMS: raise PlanError('INVALID_GEOMETRY','Invalid polyline')
                    for p in points: _point(p,'polyline vertex')
                    if any(math.dist(a,b)<1e-6 for a,b in zip(points,points[1:])):
                        raise PlanError('INVALID_GEOMETRY','Repeated consecutive polyline vertices')
                    if entity['closed']: _polygon(points,'polyline')
                elif kind == 'text':
                    _keys(entity, common+('position_mm','text','height_mm','rotation_deg','width_mm'), ('id','type','position_mm','text','height_mm'), 'text')
                    _point(entity['position_mm'],'text position');_number(entity['height_mm'],'text height',True)
                    if 'rotation_deg' in entity:_number(entity['rotation_deg'],'text rotation')
                    if 'width_mm' in entity:_number(entity['width_mm'],'multiline text width',True)
                    if not isinstance(entity['text'],str) or not 1<=len(entity['text'])<=1000: raise PlanError('INVALID_PLAN','Text must contain 1..1000 characters')
                elif kind in ('circle','arc'):
                    extra=('center_mm','radius_mm')+(('start_angle_deg','end_angle_deg') if kind=='arc' else ())
                    _keys(entity, common+extra, ('id','type')+extra, kind)
                    _point(entity['center_mm'],'circle center');_number(entity['radius_mm'],'circle radius',True)
                    if kind=='arc':
                        a=_number(entity['start_angle_deg'],'arc start angle');b=_number(entity['end_angle_deg'],'arc end angle')
                        if abs((b-a)%360)<1e-8:raise PlanError('INVALID_GEOMETRY','An arc must have a nonzero sweep below 360 degrees; use circle for full rings')
                elif kind=='hatch':
                    _keys(entity, common+('loops_mm','pattern','scale','angle_deg'), ('id','type','loops_mm','pattern'), 'hatch')
                    loops=entity['loops_mm']
                    if not isinstance(loops,list) or not 1<=len(loops)<=1000:raise PlanError('INVALID_GEOMETRY','Hatch needs bounded outer/inner rings')
                    for ring in loops:_polygon(ring,'hatch ring')
                    from shapely.geometry import Polygon
                    if not Polygon(loops[0],loops[1:]).is_valid:raise PlanError('INVALID_GEOMETRY','Hatch holes must lie inside its outer ring without overlap')
                    if not isinstance(entity['pattern'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',entity['pattern']):raise PlanError('INVALID_PLAN','Hatch pattern must be a safe pattern identifier')
                    if 'scale' in entity:_number(entity['scale'],'hatch scale',True)
                    if 'angle_deg' in entity:_number(entity['angle_deg'],'hatch angle')
                elif kind == 'dimension':
                    _keys(entity, common+('start_mm','end_mm','offset_mm','precision'), ('id','type','start_mm','end_mm','offset_mm'), 'dimension')
                    if math.dist(_point(entity['start_mm'],'dimension start'),_point(entity['end_mm'],'dimension end'))<1e-6:
                        raise PlanError('INVALID_GEOMETRY','Dimension has zero length')
                    _number(entity['offset_mm'],'dimension offset')
                    if 'precision' in entity and (type(entity['precision']) is not int or not 0<=entity['precision']<=8):raise PlanError('INVALID_PLAN','Dimension precision must be 0..8')
                else: raise PlanError('UNSUPPORTED_ENTITY','Unsupported entity type '+str(kind))
            if 'layer' in entity and (not isinstance(entity['layer'],str) or not LAYER.fullmatch(entity['layer'])):
                raise PlanError('INVALID_PLAN','Layer names must use ASCII letters, digits, underscore or dash')
    notes=plan.get('notes',[])
    if not isinstance(notes,list) or len(notes)>1000 or any(not isinstance(x,str) or len(x)>2000 for x in notes):
        raise PlanError('INVALID_PLAN','notes must be bounded text strings')
    constraints=plan.get('source_dimensions',[])
    if not isinstance(constraints,list) or len(constraints)>10000:raise PlanError('INVALID_DIMENSIONS','source_dimensions must be a bounded array')
    for d in constraints:
        _keys(d,('id','kind','value_mm','start','end','evidence','tolerance_mm'),('id','kind','value_mm','start','end','evidence'),'source dimension')
        _id(d['id']);_number(d['value_mm'],'source dimension value',True)
        if d['kind'] not in ('horizontal','vertical','distance'):raise PlanError('INVALID_DIMENSIONS','Native source dimensions support endpoint distances')
        _source_dim_value({'value':d['value_mm'],'evidence':d['evidence']})
        for endpoint in ('start','end'):
            ref=d[endpoint];_keys(ref,('entity_id','point','vertex_index'),('entity_id','point'),'dimension reference')
            if ref['entity_id'] not in seen:raise PlanError('DIMENSION_REFERENCE_INVALID','Unknown native reference entity')
    issues=[]
    if constraints:issues.append('SOURCE_DIMENSIONS_REQUIRE_PREPARATION')
    if not plan.get('entities') and not plan.get('walls'):issues.append('NO_DRAWABLE_GEOMETRY')
    if source['kind']=='image' and (source.get('dimensions_confirmed') is not True or not source.get('mm_per_pixel')):
        issues.append('IMAGE_SCALE_UNCONFIRMED')
    if source['kind']=='sketchup' and (not source.get('snapshot_sha256') or not source.get('document_key')):
        issues.append('SOURCE_IDENTITY_MISSING')
    semantics=plan.get('semantics',[])
    if not isinstance(semantics,list) or len(semantics)>MAX_ITEMS:raise PlanError('INVALID_PLAN','semantics must be a bounded list')
    for record in semantics:
        _keys(record,('id','type','role','tag','area_m2','fields','dimension_class','wall_role','thickness_mm','annotation_class'),('id','type','role'),'semantic record')
        _id(record['id'])
        if not isinstance(record['type'],str) or not isinstance(record['role'],str):raise PlanError('INVALID_PLAN','Semantic types/roles must be text')
        if 'thickness_mm' in record:_number(record['thickness_mm'],'semantic thickness',True)
        if 'area_m2' in record:_number(record['area_m2'],'declared room area',True)
        if 'tag' in record and (not isinstance(record['tag'],str) or len(record['tag'])>160):raise PlanError('INVALID_PLAN','Semantic tag must be bounded text')
        if 'fields' in record and (not isinstance(record['fields'],list) or len(record['fields'])>1000):raise PlanError('INVALID_PLAN','Title fields must be a bounded list')
    quality=plan.get('quality',{})
    _keys(quality,('minimum_score','minimum_entity_confidence','required_roles','entity_confidences'),label='quality')
    minimum=quality.get('minimum_entity_confidence',0);_number(minimum,'minimum entity confidence')
    if not 0<=minimum<=1:raise PlanError('INVALID_SCORE','minimum_entity_confidence must be 0..1')
    confidences=quality.get('entity_confidences',{})
    if not isinstance(confidences,dict) or len(confidences)>MAX_ITEMS:raise PlanError('INVALID_SCORE','entity_confidences must be a bounded object')
    for ident,value in confidences.items():
        _number(value,'entity confidence')
        if not 0<=value<=1:raise PlanError('INVALID_SCORE','Entity confidence must be 0..1')
        if value<minimum:issues.append('LOW_SOURCE_CONFIDENCE:'+str(ident))
    required=quality.get('required_roles',[])
    if not isinstance(required,list) or len(required)>100 or any(not isinstance(v,str) for v in required):raise PlanError('INVALID_SCORE','required_roles must be a bounded string list')
    actual={e.get('role',e['type']) for e in plan['entities']}
    if plan.get('walls'):actual.add('wall')
    for role in required:
        if role not in actual:issues.append('MISSING_REQUIRED_ROLE:'+role)
    score=max(0,(sum(confidences.values())/len(confidences)*100 if confidences else 100)-40*len(issues))
    minimum_score=quality.get('minimum_score',0);_number(minimum_score,'minimum score')
    if not 0<=minimum_score<=100:raise PlanError('INVALID_SCORE','minimum_score must be 0..100')
    if score<minimum_score:issues.append('BELOW_SOURCE_MINIMUM_SCORE')
    return {'ok':True,'valid':True,'ready_to_draw':not issues,'issues':issues,'score':score,
            'entity_count':len(plan.get('entities',[])), 'wall_count':len(plan.get('walls',[])), 'plan_sha256':digest(plan),
            'limitations':['Concept drafting only; project-specific design and code review are required.']}


def _wall_shapes(plan):
    shapes=[]
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
    except ImportError as exc:
        raise PlanError('TOPOLOGY_BACKEND_REQUIRED','Install the isolated Shapely dependency to compile wall unions') from exc
    for wall in plan.get('walls',[]):
        a,b=wall['start_mm'],wall['end_mm']; length=math.dist(a,b)
        nx,ny=-(b[1]-a[1])/length*wall['thickness_mm']/2,(b[0]-a[0])/length*wall['thickness_mm']/2
        shapes.append(Polygon([[a[0]+nx,a[1]+ny],[b[0]+nx,b[1]+ny],[b[0]-nx,b[1]-ny],[a[0]-nx,a[1]-ny]]))
    return unary_union(shapes), shapes


def topology(plan):
    validate(plan)
    if not plan.get('walls'):return {'ok':True,'wall_count':0,'boundary_count':0,'components':0,'holes':0,'area_mm2':0,'warnings':[]}
    union,shapes=_wall_shapes(plan)
    pieces=list(union.geoms) if union.geom_type=='MultiPolygon' else [union]
    return {'ok':True,'wall_count':len(shapes),'boundary_count':sum(1+len(p.interiors) for p in pieces),
            'components':len(pieces),'holes':sum(len(p.interiors) for p in pieces),'area_mm2':union.area,
            'overlap_area_mm2':sum(p.area for p in shapes)-union.area,
            'warnings':['Multiple disconnected wall components'] if len(pieces)>1 else [],
            'join_method':'union of finite square-ended wall strips; no inferred extensions or miter joins'}


def compile_walls(plan):
    result=copy.deepcopy(plan)
    if not result.get('walls'):return result
    ids={e['id'] for e in result['entities']}
    layers=sorted({w.get('layer','AJ-WALL') for w in result['walls']})
    for layer_no,layer in enumerate(layers):
        union,_=_wall_shapes({'walls':[w for w in result['walls'] if w.get('layer','AJ-WALL')==layer]})
        pieces=list(union.geoms) if union.geom_type=='MultiPolygon' else [union]
        for number,poly in enumerate(pieces,1):
            for ring_no,ring in enumerate([poly.exterior]+list(poly.interiors)):
                ident='compiled-wall-'+str(layer_no)+'-'+str(number)+'-'+str(ring_no)
                if ident in ids:raise PlanError('DUPLICATE_ID','Compiled wall ID already exists')
                ids.add(ident)
                result['entities'].append({'id':ident,'type':'polyline','closed':True,
                    'points_mm':[list(p) for p in list(ring.coords)[:-1]],'layer':layer,'role':'wall'})
    result['walls']=[]
    return result


def normalize_profile(profile,output_scale):
    """Reviewed drafting rules normalized into explicit, owned native styles."""
    if not isinstance(profile,dict):raise PlanError('INVALID_STANDARD_PROFILE','Profile must be an object')
    drawing=profile.get('drawing',{});text=profile.get('textStyle',{});dim=profile.get('dimensionStyle',{})
    for value in (drawing,text,dim):
        if not isinstance(value,dict):raise PlanError('INVALID_STANDARD_PROFILE','Drawing and style fields must be objects')
    allowed_drawing={'units','modelSpaceScale','allowedOutputScales','defaultOutputScale','angleUnit','coordinatePrecision','requireScaleCalibration','requireClosedWallBoundaries','minimumExteriorWallThickness','minimumInteriorWallThickness'}
    allowed_text={'name','fontCandidates','paperHeights','defaultPaperHeight','widthFactor'}
    allowed_dim={'name','paperTextHeight','paperArrowSize','paperExtensionOffset','paperExtensionBeyond','paperGap','precision','suppressTrailingZeros'}
    if set(drawing)-allowed_drawing or set(text)-allowed_text or set(dim)-allowed_dim:raise PlanError('UNSUPPORTED_STANDARD_RULE','Unknown drawing/text/dimension rule requires an explicit adapter')
    if drawing.get('units','mm')!='mm' or drawing.get('modelSpaceScale',1)!=1 or drawing.get('angleUnit','decimal-degrees')!='decimal-degrees':raise PlanError('INVALID_STANDARD_PROFILE','Native drafting requires mm, 1:1 and decimal-degrees')
    layers=profile.get('requiredLayers',[])
    if not isinstance(layers,list) or len(layers)>1000:raise PlanError('INVALID_STANDARD_PROFILE','requiredLayers must be a bounded array')
    result={'schema_version':'archjia-drafting/1','layers':[]}
    for layer in layers:
        if not isinstance(layer,dict) or set(layer)-{'name','purpose','color','lineweight','linetype'}:raise PlanError('UNSUPPORTED_STANDARD_RULE','Unsupported layer rule')
        name=layer.get('name')
        if not isinstance(name,str) or not LAYER.fullmatch(name):raise PlanError('INVALID_STANDARD_PROFILE','Unsafe layer name')
        normalized={'name':name}
        for key in ('color','lineweight'):
            if key in layer:
                v=layer[key]
                if type(v) is not int or (key=='color' and not 1<=v<=255) or (key=='lineweight' and v not in (-3,-2,-1,0,5,9,13,15,18,20,25,30,35,40,50,53,60,70,80,90,100,106,120,140,158,200,211)):raise PlanError('INVALID_STANDARD_PROFILE','Invalid native '+key)
                normalized[key]=v
        if 'linetype' in layer:
            if not isinstance(layer['linetype'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',layer['linetype']):raise PlanError('INVALID_STANDARD_PROFILE','Unsafe linetype identifier')
            normalized['linetype']=layer['linetype']
        result['layers'].append(normalized)
    if text or dim:
        fonts=text.get('fontCandidates',['txt.shx'])
        if not isinstance(fonts,list) or not 1<=len(fonts)<=32 or any(not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_. -]{1,120}',v) or '..' in v for v in fonts):raise PlanError('INVALID_STANDARD_PROFILE','Font candidates must be bounded local font basenames')
        height=_number(text.get('defaultPaperHeight',3.5),'default paper text height',True)*output_scale
        width=_number(text.get('widthFactor',1),'text width factor',True)
        if not .01<=width<=100:raise PlanError('INVALID_STANDARD_PROFILE','Text width factor outside supported range')
        result['text_style']={'name':'AJ-'+digest(profile)[:12],'font_candidates':fonts,'height_mm':height,'width_factor':width}
        precision=dim.get('precision',4)
        if type(precision) is not int or not 0<=precision<=8:raise PlanError('INVALID_STANDARD_PROFILE','Dimension precision must be 0..8')
        suppress=dim.get('suppressTrailingZeros',True)
        if type(suppress) is not bool:raise PlanError('INVALID_STANDARD_PROFILE','suppressTrailingZeros must be boolean')
        result['dimension_style']={'text_height_mm':_number(dim.get('paperTextHeight',3.5),'dimension paper height',True)*output_scale,
            'arrow_size_mm':_number(dim.get('paperArrowSize',2.5),'dimension arrow size',True)*output_scale,
            'gap_mm':_number(dim.get('paperGap',.875),'dimension text gap')*output_scale,
            'scale_factor':1,'precision':precision,'suppress_trailing_zeros':suppress,
            'extension_offset_mm':_number(dim.get('paperExtensionOffset',1),'extension offset')*output_scale,
            'extension_beyond_mm':_number(dim.get('paperExtensionBeyond',2),'extension beyond')*output_scale}
        if any(result['dimension_style'][k]<0 for k in ('gap_mm','extension_offset_mm','extension_beyond_mm')):raise PlanError('INVALID_STANDARD_PROFILE','Dimension offsets must be nonnegative')
    return result


def standards(plan, profile=None):
    check=validate(plan);warnings=list(check['issues']);profile=profile or {};not_evaluated=[]
    if not plan.get('title'):warnings.append('MISSING_DRAWING_TITLE')
    if not plan.get('notes'):warnings.append('MISSING_DESIGN_NOTES')
    if not any(e['type']=='dimension' for e in plan['entities']):warnings.append('NO_NATIVE_DIMENSIONS')
    if profile:
        normalize_profile(profile,plan.get('output_scale',50))
        drawing=profile.get('drawing',{});allowed=drawing.get('allowedOutputScales',list(SCALES))
        if not isinstance(allowed,list) or any(type(v) not in (int,float) or v<=0 for v in allowed):raise PlanError('INVALID_STANDARD_PROFILE','Invalid allowedOutputScales')
        if plan.get('output_scale',50) not in allowed:warnings.append('OUTPUT_SCALE_NOT_IN_PROFILE')
        layers={e.get('layer','AJ-GEOMETRY') for e in compile_walls(plan)['entities']}
        for layer in profile.get('requiredLayers',[]):
            if layer['name'] not in layers:warnings.append('MISSING_LAYER:'+layer['name'])
        role_plural={'walls':'wall','doors':'door','windows':'window','columns':'column','furniture':'furniture','equipment':'equipment','annotations':'annotation','grids':'grid','dimensions':'dimension','tables':'table','titleBlocks':'sheet'}
        content=profile.get('requiredPlanContent',{})
        if not isinstance(content,dict):raise PlanError('INVALID_STANDARD_PROFILE','requiredPlanContent must be an object')
        allowed_content={'entityCategories','dimensionClasses','wallRoles','titleBlockFields','requireDoorTags','requireWindowTags','requireRoomArea','requireGeneralNotes','requireNorthArrowForSitePlans'}
        if set(content)-allowed_content:raise PlanError('UNSUPPORTED_STANDARD_RULE','Unknown requiredPlanContent rule')
        roles={e.get('role',e['type']) for e in plan['entities']}
        if plan.get('walls'):roles.add('wall')
        for category in content.get('entityCategories',[]):
            if role_plural.get(category,category) not in roles:warnings.append('MISSING_CONTENT:'+str(category))
        if content.get('requireGeneralNotes') and not plan.get('notes'):warnings.append('GENERAL_NOTES_REQUIRED')
        records=plan.get('semantics',[])
        for cls in content.get('dimensionClasses',[]):
            if cls not in {r.get('dimension_class') for r in records if r['type']=='dimension'}:warnings.append('MISSING_DIMENSION_CLASS:'+str(cls))
        for role in content.get('wallRoles',[]):
            if role not in {r.get('wall_role') for r in records if r['type']=='wall'}:warnings.append('MISSING_WALL_ROLE:'+str(role))
        titles=[r for r in records if r['type']=='titleBlock']
        present={f.get('label') for r in titles for f in r.get('fields',[]) if isinstance(f,dict)}
        for field in content.get('titleBlockFields',[]):
            if field not in present:warnings.append('MISSING_TITLE_FIELD:'+str(field))
        for kind,rule in (('door','requireDoorTags'),('window','requireWindowTags')):
            if content.get(rule):
                for record in records:
                    if record['type']==kind and not record.get('tag'):warnings.append('MISSING_'+kind.upper()+'_TAG:'+record['id'])
                if kind in roles and not any(r['type']==kind for r in records):warnings.append('SEMANTIC_TAG_EVIDENCE_MISSING:'+kind)
        if content.get('requireRoomArea'):
            rooms=[r for r in records if r['type']=='roomLabel']
            if not rooms:warnings.append('ROOM_AREA_EVIDENCE_MISSING')
            for room in rooms:
                if not room.get('area_m2'):warnings.append('MISSING_DECLARED_ROOM_AREA:'+room['id'])
        for record in records:
            if record['type']!='wall':continue
            key='minimumExteriorWallThickness' if record.get('wall_role')=='exterior' else 'minimumInteriorWallThickness' if record.get('wall_role') in ('interior','partition') else None
            if key and key in drawing and record.get('thickness_mm',0)<_number(drawing[key],key,True):warnings.append('WALL_BELOW_PROFILE_THICKNESS:'+record['id'])
        if drawing.get('requireClosedWallBoundaries'):
            if any(e['type']=='polyline' and e.get('role')=='wall' and not e['closed'] for e in plan['entities']):warnings.append('OPEN_WALL_BOUNDARY')
        if content.get('requireNorthArrowForSitePlans') and not any(r.get('annotation_class')=='north-arrow' for r in records):warnings.append('NORTH_ARROW_EVIDENCE_REQUIRED')
        # Reference identifiers, lineweight lists and supplied rule dates are not
        # verified normative documents. No local-code compliance is inferred.
    return {'ok':True,'drawing_ready':check['ready_to_draw'],'issues':warnings,'unevaluated_profile_rules':not_evaluated,'profile_id':profile.get('id'),
            'profile_check':'explicit drafting completeness and owned native styles','output_scale':plan.get('output_scale',50),
            'model_units':'mm','model_scale':'1:1','classification':'concept/preliminary','certified':False,
            'scope':'Drawing metadata and configured numeric checks only; no jurisdictional building-code certification.'}


def _segments(plan):
    for item in compile_walls(plan)['entities']:
        if item['type'] in ('line','dimension'):
            yield item['start_mm'],item['end_mm'],item
        elif item['type'] in ('circle','arc'):
            start=item.get('start_angle_deg',0);sweep=(item.get('end_angle_deg',360)-start)%360 if item['type']=='arc' else 360
            count=max(8,min(720,math.ceil(sweep/5)));c=item['center_mm'];r=item['radius_mm']
            points=[[c[0]+r*math.cos(math.radians(start+sweep*i/count)),c[1]+r*math.sin(math.radians(start+sweep*i/count))] for i in range(count+1)]
            for a,b in zip(points,points[1:]):yield a,b,item
        elif item['type']=='hatch':
            for points in item['loops_mm']:
                for a,b in zip(points,points[1:]+points[:1]):yield a,b,item
        elif item['type']=='polyline':
            points=item['points_mm']; pairs=list(zip(points,points[1:]))
            if item['closed']:pairs.append((points[-1],points[0]))
            for a,b in pairs:yield a,b,item


def preview(plan):
    validate(plan)
    segments=list(_segments(plan)); points=[p for a,b,_ in segments for p in (a,b)]
    points.extend(e['position_mm'] for e in plan['entities'] if e['type']=='text')
    if not points:points=[[0,0],[1000,1000]]
    xmin,ymin=min(p[0] for p in points),min(p[1] for p in points)
    xmax,ymax=max(p[0] for p in points),max(p[1] for p in points)
    margin=max(xmax-xmin,ymax-ymin,1000)*.08
    def number(x):return format(float(x),'.10g')
    output=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="'+' '.join(map(number,[xmin-margin,-ymax-margin,xmax-xmin+2*margin,ymax-ymin+3*margin]))+'">',
            '<rect x="'+number(xmin-margin)+'" y="'+number(-ymax-margin)+'" width="100%" height="100%" fill="white"/>',
            '<g fill="none" stroke="#172b45" stroke-width="'+number(margin/40)+'">']
    for a,b,_ in segments:
        output.append('<line x1="'+number(a[0])+'" y1="'+number(-a[1])+'" x2="'+number(b[0])+'" y2="'+number(-b[1])+'"/>')
    for item in plan['entities']:
        if item['type']=='hatch':
            paths=['M '+' L '.join(number(p[0])+','+number(-p[1]) for p in ring)+' Z' for ring in item['loops_mm']]
            output.append('<path d="'+' '.join(paths)+'" fill="#cccccc" fill-rule="evenodd" opacity="0.5"/>')
    output.append('</g><g fill="#172b45" font-family="sans-serif">')
    for item in plan['entities']:
        if item['type']=='text':
            lines=item['text'].splitlines() or [''];content=html.escape(lines[0])
            for line in lines[1:]:content+='<tspan x="'+number(item['position_mm'][0])+'" dy="'+number(item['height_mm']*1.3)+'">'+html.escape(line)+'</tspan>'
            output.append('<text x="'+number(item['position_mm'][0])+'" y="'+number(-item['position_mm'][1])+'" transform="rotate('+number(-item.get('rotation_deg',0))+' '+number(item['position_mm'][0])+' '+number(-item['position_mm'][1])+')" font-size="'+number(item['height_mm'])+'">'+content+'</text>')
    output.append('<text x="'+number(xmin)+'" y="'+number(-ymin+margin)+'" font-size="'+number(margin/3)+'">ArchJIA · '+html.escape(plan.get('title',''))+' · concept</text></g></svg>\n')
    return '\n'.join(output)


def dxf(plan):
    """Portable ASCII R12 line/text export. Native dimensions need host execution."""
    rows=['0','SECTION','2','HEADER','9','$ACADVER','1','AC1009','9','$INSUNITS','70','4','0','ENDSEC','0','SECTION','2','TABLES','0','TABLE','2','LAYER','70',str(len(plan.get('layer_styles',{})))]
    def emit(*values):rows.extend(str(x) for x in values)
    for name,style in sorted(plan.get('layer_styles',{}).items()):emit(0,'LAYER',2,name,70,0,62,style['color'],6,'CONTINUOUS')
    emit(0,'ENDTAB',0,'ENDSEC',0,'SECTION',2,'ENTITIES')
    for a,b,item in _segments(plan):
        if item['type'] in ('dimension','circle','arc','hatch'):continue
        emit(0,'LINE',8,item.get('layer','AJ-GEOMETRY'),10,a[0],20,a[1],30,0,11,b[0],21,b[1],31,0)
    for item in plan['entities']:
        if item['type'] in ('circle','arc'):
            emit(0,item['type'].upper(),8,item.get('layer','AJ-GEOMETRY'),10,item['center_mm'][0],20,item['center_mm'][1],30,0,40,item['radius_mm'])
            if item['type']=='arc':emit(50,item['start_angle_deg'],51,item['end_angle_deg'])
        elif item['type']=='hatch':
            # R12 has no HATCH entity: retain all actual boundary rings, including holes.
            for ring in item['loops_mm']:
                for a,b in zip(ring,ring[1:]+ring[:1]):emit(0,'LINE',8,item.get('layer','AJ-HATCH'),10,a[0],20,a[1],30,0,11,b[0],21,b[1],31,0)
        elif item['type']=='text':
            angle=math.radians(item.get('rotation_deg',0))
            for index,line in enumerate(item['text'].splitlines() or ['']):
                text=''.join(c if 32<=ord(c)<=126 else '\\U+'+format(ord(c),'04X') for c in line)
                drop=index*item['height_mm']*1.3
                emit(0,'TEXT',8,item.get('layer','AJ-ANNOTATION'),10,item['position_mm'][0]+drop*math.sin(angle),20,item['position_mm'][1]-drop*math.cos(angle),30,0,40,item['height_mm'],50,item.get('rotation_deg',0),1,text)
    emit(0,'ENDSEC',0,'EOF')
    return '\n'.join(rows)+'\n'


def _validate_snapshot(snapshot):
    if not isinstance(snapshot,dict) or snapshot.get('schema_version')!=SNAPSHOT_SCHEMA or snapshot.get('units')!='mm':
        raise PlanError('SNAPSHOT_SCHEMA_MISMATCH','A native archjia-snapshot/1 in mm is required')
    if type(snapshot.get('process_id')) is not int or not isinstance(snapshot.get('document_key'),str) or not snapshot['document_key']:
        raise PlanError('SOURCE_IDENTITY_MISSING','Snapshot must bind a live host process and document')
    faces,edges=snapshot.get('faces',[]),snapshot.get('edges',[])
    if not isinstance(faces,list) or not isinstance(edges,list) or len(faces)+len(edges)>MAX_ITEMS:
        raise PlanError('INPUT_TOO_LARGE','Snapshot geometry limit exceeded')
    vertex_count=2*len(edges)
    for face in faces:
        if not isinstance(face,dict) or not isinstance(face.get('outer_mm'),list) or len(face['outer_mm'])<3:
            raise PlanError('INVALID_GEOMETRY','Face needs an outer loop')
        holes=face.get('holes_mm',[])
        if not isinstance(holes,list):raise PlanError('INVALID_GEOMETRY','Face holes must be a list of loops')
        loops=[face['outer_mm']]+holes
        if any(not isinstance(loop,list) for loop in loops):raise PlanError('INVALID_GEOMETRY','Invalid face loop')
        vertex_count+=sum(map(len,loops))
        if vertex_count>MAX_ITEMS:raise PlanError('INPUT_TOO_LARGE','Snapshot total vertex limit exceeded')
        for loop in loops:
            if not isinstance(loop,list) or len(loop)<3:raise PlanError('INVALID_GEOMETRY','Invalid face loop')
            for p in loop:_point(p,'face vertex',3)
        origin=face['outer_mm'][0];normal=None
        for a,b in zip(face['outer_mm'][1:],face['outer_mm'][2:]):
            u=[a[j]-origin[j] for j in range(3)];v=[b[j]-origin[j] for j in range(3)]
            cross=[u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]
            length=math.sqrt(sum(c*c for c in cross))
            if length>1e-8:normal=[c/length for c in cross];break
        if normal is None:raise PlanError('INVALID_GEOMETRY','Face outer loop is degenerate')
        if any(abs(sum((p[j]-origin[j])*normal[j] for j in range(3)))>1e-4 for loop in loops for p in loop):
            raise PlanError('INVALID_GEOMETRY','Snapshot face is not planar within 0.0001 mm')
        drop=max(range(3),key=lambda i:abs(normal[i]))
        projected=[[[p[j] for j in range(3) if j!=drop] for p in loop] for loop in loops]
        for loop in projected:_polygon(loop,'snapshot face loop')
        if holes:
            try:
                from shapely.geometry import Polygon
            except ImportError as exc:
                raise PlanError('TOPOLOGY_BACKEND_REQUIRED','Validating faces with holes requires Shapely') from exc
            if not Polygon(projected[0],projected[1:]).is_valid:
                raise PlanError('INVALID_GEOMETRY','Snapshot face holes are invalid or outside the outer loop')
    for edge in edges:
        _point(edge['start_mm'],'edge start',3);_point(edge['end_mm'],'edge end',3)
        if math.dist(edge['start_mm'],edge['end_mm'])<1e-6:raise PlanError('INVALID_GEOMETRY','Snapshot edge has zero length')
    if not faces and not edges:raise PlanError('NO_GEOMETRY','Snapshot contains no visible geometry')
    return snapshot


def annotated_projection(snapshot,params,snapshot_path):
    """Explicit full drawing mode; dimensions bind real projected endpoints.

    Geometry/dimension derivation uses the independent core/orthographic.py. Native
    source snapshots stay in their independent public schema; only this reviewed
    local adapter constructs the compiler's private input representation.
    """
    from core import orthographic
    _validate_snapshot(snapshot)
    compiler_keys={'view','base_elevation_mm','cut_height_mm','section_axis','section_position_mm','direction','project_title','output_scale','role_overrides'}
    transport_keys={'drawing_mode','output_root','snapshot_path','confirmed','save_dwg','include_hidden','max_entities',
                    'use_active_document','expected_process_id','expected_document_key','timeout_seconds'}
    if set(params)-compiler_keys-transport_keys:raise PlanError('INVALID_VIEW','Unknown annotated drawing parameters')
    options={key:copy.deepcopy(value) for key,value in params.items() if key in compiler_keys}
    title=options.get('project_title',snapshot.get('title') or 'ArchJIA drawing')
    if not isinstance(title,str) or len(title)>160:raise PlanError('TITLE_MIGRATION_REQUIRED','Annotated project_title must contain at most 160 characters; review an explicit replacement')
    options['project_title']=title
    raw={'schema':'archjia-orthographic-source/1','units':'mm','source':{'document_key':snapshot['document_key'],'model_title':title},'objects':[],'faces':[],'edges':[]}
    objects={};primitive_sources={};used=set();overrides=options.get('role_overrides',{})
    known={str(item.get('source_id','')) for item in snapshot.get('faces',[])+snapshot.get('edges',[]) if item.get('source_id')}
    roles={'wall','door','window','column','furniture','equipment','grid','annotation','geometry'}
    if not isinstance(overrides,dict) or any(key not in known or value not in roles for key,value in overrides.items()):raise PlanError('INVALID_ROLE_OVERRIDE','Role overrides require an exported source_id and supported role')
    for collection in ('faces','edges'):
        for index,item in enumerate(snapshot.get(collection,[])):
            original=str(item.get('source_id',''));identifier=original or collection+'-'+str(index)
            if identifier in used:identifier=collection+'-'+str(index)+'-'+hashlib.sha256(original.encode('utf-8')).hexdigest()[:16]
            if identifier in used:raise PlanError('SOURCE_IDENTITY_AMBIGUOUS','Snapshot primitive identifiers collide')
            used.add(identifier);primitive_sources[identifier]={'source_id':original or None,'snapshot_collection':collection,'snapshot_index':index}
            object_id=original or identifier
            if object_id not in objects:
                obj={'id':object_id}
                # This snapshot exporter does not provide original group names
                # or tags. Do not invent semantic classification from an ID.
                if original in overrides:obj['semantic_role']=overrides[original]
                objects[object_id]=obj
            entry={'id':identifier,'object_id':object_id}
            if collection=='faces':entry.update(outer=copy.deepcopy(item['outer_mm']),holes=copy.deepcopy(item.get('holes_mm',[])))
            else:entry.update(start_mm=copy.deepcopy(item['start_mm']),end_mm=copy.deepcopy(item['end_mm']))
            raw[collection].append(entry)
    raw['objects']=list(objects.values());compiled=orthographic.compile_snapshot(raw,options)
    plan,conversion=convert_legacy(compiled['plan'],apply_source_dimensions=True)
    plan['layer_styles']={layer['name']:{'color':layer['color']} for layer in compiled['plan']['layers']}
    plan['source']={'kind':'sketchup','dimensions_confirmed':True,'snapshot_path':str(snapshot_path),'snapshot_sha256':snapshot_digest(snapshot),
        'process_id':snapshot['process_id'],'document_key':snapshot['document_key'],'path':snapshot.get('path',''),
        'view':options.get('view','plan'),'projection':dict(compiled['analysis']['plane'],drawing_mode='annotated',vertical_coordinates='absolute-world-z',base_elevation_mm=options.get('base_elevation_mm',0))}
    plan['notes']=['ArchJIA annotated orthographic drawing; millimetres 1:1. Section/elevation retain absolute world Z.',
        'Plan includes exact face cuts and non-wall/column edges inside the base-to-cut band; elevation projects faces and edges without hidden-line removal.',
        'Dimensions bind real source endpoints; source dimensions are model evidence, not a field survey. Source tables and title blocks are editable drawing primitives.',
        'Original object names/tags are absent from this snapshot format; use explicit source_id role overrides rather than inferred semantics.']
    provenance=compiled['provenance'];provenance['snapshot_primitive_sources']=primitive_sources
    profile={'drawing':{'units':'mm','modelSpaceScale':1,'allowedOutputScales':list(SCALES)},'requiredLayers':compiled['plan']['layers'],
        'textStyle':{'name':'ArchJIA-ORTHO-CN','fontCandidates':['Microsoft YaHei','SimSun','Arial Unicode MS'],'defaultPaperHeight':2.5,'widthFactor':1},
        'dimensionStyle':{'name':'ArchJIA-ORTHO','paperTextHeight':2.5,'paperArrowSize':2.5,'paperGap':.625,'paperExtensionOffset':.625,'paperExtensionBeyond':1.25,'precision':0}}
    validate(plan);normalize_profile(profile,plan['output_scale'])
    return {'plan':plan,'analysis':compiled['analysis'],'provenance':provenance,'compiler_plan':compiled['plan'],'conversion':conversion,'drafting_profile':profile}


def project(snapshot, params, snapshot_path):
    """Orthographic wireframe/face-plane cut; no hidden-line or semantic inference."""
    mode=params.get('drawing_mode','basic')
    if mode=='annotated':return annotated_projection(snapshot,params,snapshot_path)['plan']
    if mode!='basic':raise PlanError('INVALID_VIEW','drawing_mode must be basic or annotated')
    _validate_snapshot(snapshot)
    view=params.get('view','plan')
    if view not in ('plan','section','elevation'):raise PlanError('INVALID_VIEW','Unsupported view')
    overrides=params.get('role_overrides',{})
    known={str(v.get('source_id','')) for v in snapshot.get('faces',[])+snapshot.get('edges',[]) if v.get('source_id')}
    roles={'wall','door','window','column','furniture','equipment','grid','annotation','geometry'}
    if not isinstance(overrides,dict) or any(k not in known or v not in roles for k,v in overrides.items()):raise PlanError('INVALID_ROLE_OVERRIDE','Role overrides must bind an exported source_id and a supported role')
    axis='z' if view=='plan' else params.get('section_axis','x')
    position=params.get('cut_height_mm',1200) if view=='plan' else params.get('section_position_mm',0)
    if view=='section' and (axis not in ('x','y') or 'section_position_mm' not in params):
        raise PlanError('INVALID_VIEW','Section requires axis x/y and section_position_mm')
    _number(position,'cut position')
    direction=params.get('direction','front')
    if direction not in ('front','right','back','left'):raise PlanError('INVALID_VIEW','Unsupported elevation direction')
    index={'x':0,'y':1,'z':2}[axis]
    base=_number(params.get('base_elevation_mm',0),'base_elevation_mm')
    def plane(p):
        if view=='plan':return p[:2]
        if view=='section':return [p[1] if axis=='x' else p[0],p[2]-base]
        if direction=='front':return [p[0],p[2]-base]
        if direction=='back':return [-p[0],p[2]-base]
        if direction=='right':return [p[1],p[2]-base]
        return [-p[1],p[2]-base]
    segments=[]
    if view=='elevation':
        for e in snapshot.get('edges',[]):segments.append((plane(e['start_mm']),plane(e['end_mm']),e.get('source_id','')))
        if not segments:
            for face in snapshot.get('faces',[]):
                for loop in [face['outer_mm']]+face.get('holes_mm',[]):
                    for a,b in zip(loop,loop[1:]+loop[:1]):segments.append((plane(a),plane(b),face.get('source_id','')))
    else:
        for face in snapshot.get('faces',[]):
            loops=[face['outer_mm']]+face.get('holes_mm',[])
            if all(abs(p[index]-position)<1e-6 for loop in loops for p in loop):
                for loop in loops:
                    for a,b in zip(loop,loop[1:]+loop[:1]):segments.append((plane(a),plane(b),face.get('source_id','')))
                continue
            # Intersections with all loops are sorted along the face/plane line and
            # paired by even/odd fill, preserving genuine face openings.
            hits=[]
            for loop in loops:
                for a,b in zip(loop,loop[1:]+loop[:1]):
                    da,db=a[index]-position,b[index]-position
                    if abs(da)<1e-6 and abs(db)<1e-6:
                        segments.append((plane(a),plane(b),face.get('source_id','')))
                    elif (da<=0<db) or (db<=0<da):
                        t=-da/(db-da);hits.append(plane([a[j]+t*(b[j]-a[j]) for j in range(3)]))
            unique={tuple(round(v,6) for v in p):p for p in hits}
            hits=list(unique.values())
            if len(hits)%2:raise PlanError('AMBIGUOUS_CUT','Odd face-plane intersections; inspect coplanar/degenerate source geometry')
            if hits:
                span=[max(p[j] for p in hits)-min(p[j] for p in hits) for j in (0,1)]
                hits.sort(key=lambda p:p[0] if span[0]>=span[1] else p[1])
                for i in range(0,len(hits),2):segments.append((hits[i],hits[i+1],face.get('source_id','')))
        # Edges alone have no face boundaries; include only edges in the cut plane.
        if not snapshot.get('faces'):
            for e in snapshot.get('edges',[]):
                if abs(e['start_mm'][index]-position)<1e-6 and abs(e['end_mm'][index]-position)<1e-6:
                    segments.append((plane(e['start_mm']),plane(e['end_mm']),e.get('source_id','')))
    plan=template(params.get('project_title','SketchUp '+view))
    plan['output_scale']=params.get('output_scale',50)
    plan['source']={'kind':'sketchup','dimensions_confirmed':True,'snapshot_path':str(snapshot_path),'snapshot_sha256':snapshot_digest(snapshot),
        'process_id':snapshot['process_id'],'document_key':snapshot['document_key'],'path':snapshot.get('path',''),
        'view':view,'projection':{'axis':axis,'position_mm':position,'direction':direction,'base_elevation_mm':params.get('base_elevation_mm',0)}}
    seen=set()
    for a,b,source_id in segments:
        if math.dist(a,b)<1e-6:continue
        key=tuple(sorted(tuple(round(v,6) for v in p) for p in (a,b)))
        if key in seen:continue
        seen.add(key)
        entity={'id':'projection-'+str(len(plan['entities'])+1),'type':'line','start_mm':a,'end_mm':b,'layer':'AJ-PROJECTION'}
        if source_id:
            entity['source_id']=str(source_id)
            if str(source_id) in overrides:
                entity['role']=overrides[str(source_id)]
                entity['layer']='AJ-'+overrides[str(source_id)].upper()
        plan['entities'].append(entity)
    plan['notes']=['Orthographic wireframe/face-plane cut only; no hidden-line removal or automatic BIM classification.',
                   'World-space millimetres; source visibility is fixed at snapshot extraction.']
    if not plan['entities']:raise PlanError('EMPTY_PROJECTION','No geometry intersects this cut/view')
    validate(plan)
    return plan


def _job_folder(params, context):
    base=_path(params['output_root'],context) if params.get('output_root') else Path(context['root'])/'jobs/native-plans'
    folder=base/uuid.uuid4().hex
    folder.mkdir(parents=True,exist_ok=False)
    return folder


def _require_confirmed(params):
    if params.get('confirmed') is not True:raise PlanError('CONFIRMATION_REQUIRED','This requested native write requires confirmed:true')


def _cad_target_options(params,context):
    """Bind an explicit existing CAD target; never initialize or replace it.

    NativeClient also rereads and checks these expected fields immediately before
    submitting the mutation. Keeping them in the native call closes the gap
    between this preflight and a user switching the active drawing.
    """
    active=params.get('use_active_document',False)
    if type(active) is not bool:raise PlanError('INVALID_TARGET','use_active_document must be a boolean')
    options={'use_active_document':active}
    if 'timeout_seconds' in params:
        from core.native import request_timeout
        options['timeout_seconds']=request_timeout(params)
    for field in ('expected_process_id','expected_document_key'):
        if field in params:options[field]=params[field]
    if 'expected_process_id' in params and (type(params['expected_process_id']) is not int or params['expected_process_id']<=0):
        raise PlanError('INVALID_TARGET','expected_process_id must be a positive integer')
    if 'expected_document_key' in params and (not isinstance(params['expected_document_key'],str) or not re.fullmatch('[0-9a-fA-F]{64}',params['expected_document_key'])):
        raise PlanError('INVALID_TARGET','expected_document_key must be a SHA-256 document identity')
    if not active:return options,None
    target=_native(context,'cad','get_document_info',{})
    if not isinstance(target,dict) or type(target.get('process_id')) is not int or target['process_id']<=0 or not isinstance(target.get('document_key'),str) or not target['document_key']:
        raise PlanError('DOCUMENT_IDENTITY_MISSING','Existing CAD document identity must be read before drawing')
    for field,key in (('expected_process_id','process_id'),('expected_document_key','document_key')):
        if field in options and options[field]!=target.get(key):raise PlanError('DOCUMENT_CHANGED','Selected CAD target differs from '+field)
        options[field]=target[key]
    if type(target.get('units')) is not int or target['units']!=4:
        raise PlanError('UNITS_MISMATCH','Existing CAD document must use millimeters (INSUNITS=4); no units or documents changed')
    if target.get('read_only') is not False or target.get('mutation_ready') is False:
        raise PlanError('CAD_DOCUMENT_NOT_WRITABLE','Existing CAD target must be verified writable before drawing')
    return options,{key:target.get(key) for key in ('process_id','document_key','path')}


def _draw(plan, params, context, report_path):
    _require_confirmed(params)
    if Path(report_path).exists():raise PlanError('OUTPUT_EXISTS','A new native report path is required')
    check=validate(plan)
    if not check['ready_to_draw']:
        raise PlanError('PLAN_NOT_READY',', '.join(check['issues']))
    compiled=compile_walls(plan)
    target_options,target=_cad_target_options(params,context)
    native_params={'plan':compiled,'plan_sha256':digest(plan),'confirmed':True,**target_options}
    if params.get('drafting_profile'):native_params['drafting_profile']=params['drafting_profile']
    if plan.get('layer_styles'):
        profile=copy.deepcopy(native_params.get('drafting_profile',{'schema_version':'archjia-drafting/1','layers':[]}))
        for name,style in plan['layer_styles'].items():
            existing=next((x for x in profile['layers'] if x['name']==name),None)
            if existing and 'color' in existing and existing['color']!=style['color']:raise PlanError('LAYER_STYLE_CONFLICT','Layer map conflicts with reviewed profile: '+name)
            if existing:existing.update(style)
            else:profile['layers'].append(dict(style,name=name))
        native_params['drafting_profile']=profile
    if params.get('save_as'):
        save_target=_path(params['save_as'],context)
        if save_target.exists():raise PlanError('OUTPUT_EXISTS','Use a new DWG path')
        native_params['save_as']=str(save_target)
    intent={'schema_version':'archjia-render/1','status':'executing','plan_sha256':digest(plan),
            'compiled_plan_sha256':digest(compiled),'request_id':uuid.uuid4().hex}
    if target:intent['selected_cad_target']=target
    _write(report_path,intent)
    try:
        result=_native(context,'cad','draw_plan',native_params)
    except Exception as exc:
        intent.update(status='native_outcome_requires_review',error=str(exc))
        _write(report_path,intent,replace=True)
        raise
    handles=result.get('created_ids')
    complete_handles=(isinstance(handles,list) and len(handles)==len(compiled['entities']) and bool(handles)
                      and all(isinstance(h,str) and h for h in handles) and len(set(handles))==len(handles))
    target_matches=(target is None or (result.get('process_id')==target['process_id'] and
                    (str(result.get('path','')).replace('\\','/').casefold()==str(native_params['save_as']).replace('\\','/').casefold()
                     if native_params.get('save_as') else result.get('document_key')==target['document_key'])))
    if result.get('completed') is not True or result.get('plan_sha256')!=digest(plan) or type(result.get('process_id')) is not int or not result.get('document_key') or not complete_handles or not target_matches:
        intent.update(status='native_outcome_requires_review',native=result)
        _write(report_path,intent,replace=True)
        raise PlanError('INVALID_NATIVE_RECEIPT','Host did not confirm completed drawing, matching source hash, document identity and native handles')
    receipt={'schema_version':'archjia-render/1','status':'drawn','plan_sha256':digest(plan),
             'compiled_plan_sha256':digest(compiled),'native':result,'receipt_sha256':digest(result)}
    if target:receipt['selected_cad_target']=target
    _write(report_path,receipt,replace=True)
    return dict(receipt,ok=True,report_path=str(report_path))


def _verify(plan, report, context, live=False,timeout_seconds=None):
    if not isinstance(report,dict) or report.get('schema_version')!='archjia-render/1' or report.get('status')!='drawn':
        raise PlanError('INVALID_NATIVE_RECEIPT','A completed ArchJIA native render receipt is required')
    if report.get('plan_sha256')!=digest(plan):raise PlanError('PLAN_CHANGED','Plan differs from the native drawing receipt')
    if not isinstance(report.get('native'),dict) or digest(report['native'])!=report.get('receipt_sha256'):
        raise PlanError('RECEIPT_CHANGED','Native drawing receipt hash does not match')
    native=report['native']
    if not native.get('created_ids') or native.get('completed') is not True:raise PlanError('INVALID_NATIVE_RECEIPT','No native drawing handles were recorded')
    result={'ok':True,'verified':True,'verification':'saved_evidence_only','live':False,'native':native}
    if live:
        options={'report':native,'plan':compile_walls(plan),'plan_sha256':digest(plan)}
        if timeout_seconds is not None:options['timeout_seconds']=timeout_seconds
        readback=_native(context,'cad','verify_plan',options)
        if readback.get('geometry_verified') is not True or readback.get('verified') is not True or readback.get('missing_ids')!=[] or readback.get('plan_sha256')!=digest(plan) or readback.get('document_key')!=native.get('document_key') or readback.get('process_id')!=native.get('process_id'):
            raise PlanError('LIVE_VERIFICATION_FAILED','Live document/handles differ from native receipt')
        result.update(live=True,verification='native_handle_readback',readback=readback)
    return result


def _contract():
    return {'ok':True,'schema_version':PLAN_SCHEMA,'snapshot_schema_version':SNAPSHOT_SCHEMA,'units':'mm',
            'template':template(),'supported_entities':['line','polyline','text','dimension','circle','arc','hatch'],
            'workflow':['create or extract','validate','preview','confirmed native drawing','live handle verification','native PDF'],
            'legacy_plans':'Explicit reviewed conversion required; no automatic legacy interpretation.',
            'drawing_modes':{'basic':'Default cut/wireframe with section/elevation relative to base elevation.',
                             'annotated':'Source-derived drawing with plan-band edges, full face/edge elevation, reference-bound dimensions and editable source table/title block; section/elevation use absolute world Z.'},
            'limitations':['No image recognition is performed; AI must enter measured geometry and confirm image calibration.',
                           'Square-ended wall-strip unions; no inferred joints or parametric doors/windows.',
                           'Projection has no hidden-line removal or BIM inference.',
                           'Drafting audits are not building-code certification.']}


def _call(name, params, context):
    name=name.removeprefix('archjia_')
    if name in ('cad_get_image_plan_contract','link_get_contract'):return _contract()
    if name in ('cad_diagnose','cad_status','link_diagnose'):
        if params.get('launch'):raise PlanError('EXPLICIT_LAUNCH_UNSUPPORTED','Open the licensed host normally, then connect')
        apps=('cad','sketchup') if name=='link_diagnose' else ('cad',)
        states={}
        for app in apps:
            try:states[app]={'available':True,'document':_native(context,app,'get_document_info',{})}
            except Exception as exc:states[app]={'available':False,'code':getattr(exc,'code','HOST_UNAVAILABLE'),'error':str(exc)}
        return {'ok':True,'hosts':states,'ready':all(s['available'] for s in states.values())}
    if name=='cad_create_image_plan_template':
        plan=template(params.get('title','ArchJIA plan'),params.get('source_image'))
        path=_path(params['output_path'],context);_write(path,plan)
        return {'ok':True,'plan_path':str(path),'ready_to_draw':False,'schema_version':PLAN_SCHEMA}
    if name=='cad_export_context':
        if params.get('drawing_path') or params.get('launch'):raise PlanError('ACTIVE_DOCUMENT_ONLY','Context export reads only the existing active drawing')
        result=_native(context,'cad','export_context',{})
        path=_path(params['output_path'],context);_write(path,result)
        return {'ok':True,'output_path':str(path),'sha256':file_digest(path),'context':result}
    if name=='link_extract_model':
        result=_native(context,'sketchup','extract_model',{'include_hidden':params.get('include_hidden',False)})
        _validate_snapshot(result)
        folder=_job_folder(params,context);path=folder/'snapshot.json';_write(path,result)
        return {'ok':True,'snapshot_path':str(path),'snapshot_sha256':snapshot_digest(result),'face_count':len(result.get('faces',[])),'edge_count':len(result.get('edges',[])),'process_id':result['process_id'],'document_key':result['document_key']}
    if name=='link_prepare_drawing':
        path=_path(params['snapshot_path'],context);snapshot=_read(path)
        annotated=annotated_projection(snapshot,params,path) if params.get('drawing_mode','basic')=='annotated' else None
        plan=annotated['plan'] if annotated else project(snapshot,params,path);folder=_job_folder(params,context)
        plan_path=folder/'plan.json';svg_path=folder/'preview.svg';dxf_path=folder/'drawing.dxf'
        _write(plan_path,plan);_write(svg_path,preview(plan));_write(dxf_path,dxf(plan))
        job={'schema_version':'archjia-plan-job/1','status':'prepared','snapshot_path':str(path),
             'snapshot_sha256':snapshot_digest(snapshot),'source_identity':{k:snapshot[k] for k in ('process_id','document_key')},
             'files':{str(p):file_digest(p) for p in (path,plan_path,svg_path,dxf_path)},'plan_path':str(plan_path),
             'preview_path':str(svg_path),'dxf_path':str(dxf_path),'view':params.get('view','plan'),
             'include_hidden':snapshot.get('include_hidden',params.get('include_hidden',False))}
        if annotated:
            for key in ('analysis','provenance','compiler_plan','conversion','drafting_profile'):
                artifact=folder/(key.replace('_','-')+'.json');_write(artifact,annotated[key]);job['files'][str(artifact)]=file_digest(artifact)
                job[key+'_path']=str(artifact)
            job['drawing_mode']='annotated';job['vertical_coordinates']='absolute-world-z'
        job_path=folder/'job.json';_write(job_path,job)
        return {'ok':True,'status':'prepared','job_path':str(job_path),'plan_path':str(plan_path),'preview_path':str(svg_path),'dxf_path':str(dxf_path),'standards':standards(plan)}
    if name=='link_run_workflow':
        _require_confirmed(params)
        extracted=_call('link_extract_model',params,context)
        prepared=_call('link_prepare_drawing',dict(params,snapshot_path=extracted['snapshot_path']),context)
        return _call('link_draw_prepared',dict(params,job_path=prepared['job_path']),context)
    if name in ('link_draw_prepared','link_verify_job'):
        job_path=_path(params['job_path'],context);job=_read(job_path)
        if job.get('schema_version')!='archjia-plan-job/1' or not isinstance(job.get('files'),dict):
            raise PlanError('INVALID_JOB','Unsupported job manifest')
        for path,expected in job['files'].items():
            if not Path(path).is_file() or file_digest(path)!=expected:raise PlanError('JOB_ARTIFACT_CHANGED',path)
        plan=_read(job['plan_path']);validate(plan)
        if name=='link_verify_job':
            if job.get('status')!='drawn':return {'ok':True,'verified':False,'status':job.get('status'),'reason':'No completed native drawing receipt'}
            return dict(_verify(plan,_read(job['report_path']),context,live=True),job_path=str(job_path),status='drawn')
        _require_confirmed(params)
        if job.get('status')!='prepared':raise PlanError('JOB_NOT_REPLAYABLE','Only an unexecuted prepared job may be drawn; inspect existing native evidence')
        snapshot=_native(context,'sketchup','extract_model',{'include_hidden':job.get('include_hidden',False)})
        _validate_snapshot(snapshot)
        if snapshot_digest(snapshot)!=job.get('snapshot_sha256'):raise PlanError('SOURCE_CHANGED','Live SketchUp snapshot differs from the prepared source')
        report_path=job_path.parent/'native-render.json'
        job['status']='executing';_write(job_path,job,replace=True)
        try:
            active=params.get('use_active_document',False)
            save=params.get('save_dwg',not active)
            if type(active) is not bool or type(save) is not bool:raise PlanError('INVALID_TARGET','Target and save choices must be booleans')
            args={'confirmed':True,'use_active_document':active}
            for field in ('expected_process_id','expected_document_key','timeout_seconds'):
                if field in params:args[field]=params[field]
            if job.get('drawing_mode')=='annotated':
                profile=job.get('drafting_profile_path')
                if not isinstance(profile,str) or profile not in job['files']:raise PlanError('INVALID_JOB','Annotated drawing profile must be hash-bound in the prepared job')
                args['drafting_profile']=normalize_profile(_read(profile),plan.get('output_scale',50))
            if save:args['save_as']=str(job_path.parent/'drawing.dwg')
            result=_draw(plan,args,context,report_path)
            verification=_verify(plan,_read(report_path),context,live=True,timeout_seconds=args.get('timeout_seconds'))
            job.update(status='drawn',report_path=str(report_path));job['files'][str(report_path)]=file_digest(report_path)
            pdf=job_path.parent/'proof.pdf'
            plot_args={'report':result['native'],'output_path':str(pdf),'confirmed':True}
            if 'timeout_seconds' in args:plot_args['timeout_seconds']=args['timeout_seconds']
            plotted=_native(context,'cad','export_pdf',plot_args)
            if plotted.get('completed') is not True or not pdf.is_file() or pdf.read_bytes()[:5]!=b'%PDF-':
                raise PlanError('PDF_NOT_VERIFIED','Native drawing completed, but no valid native PDF was confirmed')
            job['files'][str(pdf)]=file_digest(pdf);job['pdf_path']=str(pdf)
            dwg=job_path.parent/'drawing.dwg'
            if save:
                if not dwg.is_file() or dwg.stat().st_size==0:raise PlanError('DWG_NOT_VERIFIED','Native drawing receipt did not produce the requested DWG')
                job['files'][str(dwg)]=file_digest(dwg)
            _write(job_path,job,replace=True)
            return {'ok':True,'status':'drawn','job_path':str(job_path),'report_path':str(report_path),'pdf_path':str(pdf),'verification':verification}
        except Exception as exc:
            job['status']='native_outcome_requires_review';job['error']=str(exc)
            if report_path.is_file():job['report_path']=str(report_path);job['files'][str(report_path)]=file_digest(report_path)
            _write(job_path,job,replace=True)
            raise
    if name=='cad_convert_legacy_plan':
        source_path=_path(params['plan_path'],context);original=_read(source_path)
        plan,conversion=convert_legacy(original,params.get('apply_source_dimensions',False))
        output=_path(params['output_path'],context)
        if output==source_path:raise PlanError('PATH_COLLISION','Conversion must preserve the source file')
        receipt=output.with_name(output.stem+'.conversion.json')
        if output.exists() or receipt.exists():raise PlanError('OUTPUT_EXISTS','Conversion output and receipt must both be new files')
        _write(output,plan)
        conversion.update(source_path=str(source_path),source_sha256=file_digest(source_path),output_path=str(output),output_sha256=digest(plan))
        _write(receipt,conversion)
        return {'ok':True,'plan_path':str(output),'receipt_path':str(receipt),'validation':validate(plan),'conversion':conversion}
    # Remaining local/CAD plan tools share the validated plan input.
    plan_path=_path(params['plan_path'],context);plan=_read(plan_path);check=validate(plan)
    if name=='cad_validate_image_plan':
        minimum=params.get('minimum_score',0);_number(minimum,'minimum_score')
        if not 0<=minimum<=100:raise PlanError('INVALID_SCORE','minimum_score must be 0..100')
        return dict(check,meets_minimum_score=check['score']>=minimum)
    if name=='cad_audit_wall_topology':return topology(plan)
    if name=='cad_audit_construction_standards':
        return standards(plan,_read(_path(params['standard_profile_path'],context)) if params.get('standard_profile_path') else None)
    if name=='cad_preview_image_plan':
        path=_path(params['preview_path'],context);_write(path,preview(plan))
        return {'ok':True,'preview_path':str(path),'sha256':file_digest(path),'validation':check}
    if name=='cad_prepare_professional_plan':
        dimension_reconciliation=None
        if params.get('apply_source_dimensions'):plan,dimension_reconciliation=apply_dimensions(plan)
        out=_path(params['output_path'],context);receipt_path=_path(params['receipt_path'],context)
        if out==plan_path or receipt_path in (plan_path,out):raise PlanError('PATH_COLLISION','Source, output and receipt must be separate files')
        topo=topology(plan);compiled=compile_walls(plan)
        presets={'wall':'A-WALL','door':'A-DOOR','window':'A-WIND','column':'A-COLS','furniture':'A-FURN','equipment':'A-EQPM','annotation':'A-ANNO','grid':'A-GRID','dimension':'A-DIMS','hatch':'A-HATCH','table':'A-SHEET','sheet':'A-SHEET','geometry':'A-GEOM'}
        layer_changes=[]
        for entity in compiled['entities']:
            role=entity.get('role',{'text':'annotation','dimension':'dimension','hatch':'hatch'}.get(entity['type'],'geometry'))
            target=presets.get(role)
            if target and entity.get('layer','AJ-GEOMETRY')!=target:
                layer_changes.append({'id':entity['id'],'from':entity.get('layer','AJ-GEOMETRY'),'to':target,'role':role});entity['layer']=target
        _write(out,compiled)
        receipt={'schema_version':'archjia-plan-prepare/1','source_path':str(plan_path),'source_sha256':check['plan_sha256'],
                 'output_path':str(out),'output_sha256':digest(compiled),'topology':topo,'audit':standards(compiled),'source_dimension_reconciliation':dimension_reconciliation,'semantic_layer_changes':layer_changes}
        _write(receipt_path,receipt)
        return {'ok':True,'output_path':str(out),'receipt_path':str(receipt_path),'ready_to_draw':validate(compiled)['ready_to_draw'],'receipt':receipt}
    if name=='cad_draw_image_plan':
        if params.get('force'):raise PlanError('DRAFT_FORCE_UNSUPPORTED','Native drawing requires confirmed scale and valid geometry')
        if params.get('launch'):raise PlanError('EXPLICIT_LAUNCH_UNSUPPORTED','Open the licensed host normally before drawing')
        audit=None
        if params.get('standard_profile_path'):
            audit=standards(plan,_read(_path(params['standard_profile_path'],context)))
            blocking=[v for v in audit['issues'] if not v.startswith('MISSING_LAYER:')]
            if blocking:raise PlanError('DRAFT_PROFILE_ISSUES',', '.join(blocking))
            params=dict(params,drafting_profile=normalize_profile(_read(_path(params['standard_profile_path'],context)),plan.get('output_scale',50)))
        report_path=_path(params['report_path'],context) if params.get('report_path') else _job_folder(params,context)/'native-render.json'
        if report_path.exists():raise PlanError('OUTPUT_EXISTS','Use a new report path; native writes are never replayed automatically')
        result=_draw(plan,params,context,report_path)
        if audit is not None:result['standards']=audit
        return result
    if name in ('cad_verify_image_plan_render','cad_sync_image_plan_dimensions','cad_export_pdf_proof'):
        report_path=_path(params['report_path'],context);report=_read(report_path)
        if name=='cad_verify_image_plan_render':return _verify(plan,report,context,params.get('live',False))
        _require_confirmed(params);_verify(plan,report,context,name!='cad_sync_image_plan_dimensions')
        if name=='cad_sync_image_plan_dimensions':
            result=_native(context,'cad','sync_dimensions',{'plan':compile_walls(plan),'report':report['native'],'confirmed':True})
            if result.get('completed') is not True or result.get('geometry_verified') is not True:raise PlanError('DIMENSIONS_UNVERIFIED','Native host did not confirm real endpoint and Measurement readback')
            return {'ok':True,'completed':True,'native':result,'saved_dwg':False}
        path=_path(params['output_path'],context)
        if path.exists():raise PlanError('OUTPUT_EXISTS','Use a new PDF output path')
        result=_native(context,'cad','export_pdf',{'report':report['native'],'output_path':str(path),'confirmed':True})
        if result.get('completed') is not True or not path.is_file() or path.read_bytes()[:5]!=b'%PDF-':
            raise PlanError('PDF_NOT_VERIFIED','Native PDF export was not confirmed by a valid PDF file')
        return {'ok':True,'output_path':str(path),'sha256':file_digest(path),'native':result,'visual_inspection_required':True}
    raise PlanError('UNKNOWN_TOOL','Unknown plan tool '+name)


def call(name, params, context):
    try:
        if not handles(name):raise PlanError('UNKNOWN_TOOL','Unsupported plan tool')
        return _call(name,dict(params),context)
    except Exception as exc:
        return {'ok':False,'code':getattr(exc,'code','INVALID_PLAN_REQUEST'),'error':str(exc)}

# Explicit legacy data conversion. This code interprets numeric geometry only;
# no external scripts, source markers or executable vendor runtime are loaded.
_UNIT_MM={'mm':1.,'cm':10.,'m':1000.,'in':25.4,'ft':304.8}
_LEGACY_TYPES={'line','polyline','rectangle','wall','door','window','column','circle','arc','text','roomLabel','equipment','furniture','grid','dimension','hatch','table','titleBlock'}


def _box_points(item):
    if 'points' in item:return copy.deepcopy(item['points'])
    w=_number(item.get('width'),'rectangle width',True);h=_number(item.get('height'),'rectangle height',True)
    if 'center' in item:
        o=_point(item['center'],'box center');points=[[-w/2,-h/2],[w/2,-h/2],[w/2,h/2],[-w/2,h/2]]
    else:
        o=_point(item.get('origin',item.get('point')),'box origin');points=[[0,0],[w,0],[w,h],[0,h]]
    angle=math.radians(_number(item.get('rotation',0),'rotation'));c,s=math.cos(angle),math.sin(angle)
    return [[o[0]+x*c-y*s,o[1]+x*s+y*c] for x,y in points]


def _legacy_ref(by_id,ref):
    if not isinstance(ref,dict) or ref.get('entityId') not in by_id:raise PlanError('DIMENSION_REFERENCE_INVALID','Reference must identify an actual source entity')
    e=by_id[ref['entityId']];kind=ref.get('point');path=e.get('path',e.get('points',[]))
    if kind=='boundary' and 'coordinates' in ref:return _point(ref['coordinates'],'boundary reference'),[0.,0.]
    if kind in ('start','end','center') and kind in e:return _point(e[kind],'reference'),[0.,0.]
    if kind in ('start','end') and path:return _point(path[0 if kind=='start' else -1],'path endpoint'),[0.,0.]
    if kind=='center' and 'point' in e:return _point(e['point'],'point reference'),[0.,0.]
    if kind in ('pathVertex','vertex'):
        points=_box_points(e) if e['type'] in ('furniture','equipment','column','rectangle','titleBlock') else path
        index=ref.get('vertexIndex',0)
        if type(index) is not int or not 0<=index<len(points):raise PlanError('DIMENSION_REFERENCE_INVALID','Vertex index outside source geometry')
        return points[index],[0.,0.]
    if kind in ('wallFace','openingStart','openingEnd'):
        i=ref.get('segmentIndex',0)
        if type(i) is not int or i<0 or i+1>=len(path):raise PlanError('DIMENSION_REFERENCE_INVALID','Wall segment is missing')
        a,b=path[i:i+2];length=math.dist(a,b)
        if length<=1e-6:raise PlanError('INVALID_GEOMETRY','Degenerate referenced wall')
        if kind=='wallFace':
            sign=1 if ref.get('side','left')=='left' else -1
            offset=[-(b[1]-a[1])/length*e['thickness']/2*sign,(b[0]-a[0])/length*e['thickness']/2*sign]
            return list(a if ref.get('endpoint','start')=='start' else b),offset
        opening=next((o for o in e.get('openings',[]) if o.get('tag')==ref.get('openingTag')),None)
        if opening is None:raise PlanError('DIMENSION_REFERENCE_INVALID','Opening reference needs its openingTag')
        distance=opening['offset']+(opening['width'] if kind=='openingEnd' else 0)
        return [a[j]+(b[j]-a[j])*distance/length for j in range(2)],[0.,0.]
    raise PlanError('DIMENSION_REFERENCE_INVALID','Unsupported point reference '+str(kind))


def _source_dim_value(d):
    value=_number(d.get('value'),'source dimension',True);unit=d.get('units','mm')
    if unit not in _UNIT_MM:raise PlanError('UNITS_MISMATCH','Unknown source dimension units')
    evidence=d.get('evidence')
    if not isinstance(evidence,dict) or evidence.get('status')!='confirmed' or not isinstance(evidence.get('source'),str) or not evidence['source'].strip():raise PlanError('DIMENSION_EVIDENCE_REQUIRED','Only dimensions with confirmed, identified evidence may change geometry')
    return value*_UNIT_MM[unit]


def _reconcile_legacy(data):
    """Closest identity piecewise axis warp, followed by independent numeric checks.

    Wall-face offsets stay physical thicknesses, not scaled offsets. Inconsistent
    constraints and nonmonotonic warps fail rather than changing annotation text.
    """
    import numpy as np
    dimensions=data.get('sourceDimensions',[])
    if not isinstance(dimensions,list) or len(dimensions)>10000:raise PlanError('INVALID_DIMENSIONS','sourceDimensions must be a bounded list')
    by_id={e['id']:e for e in data['entities']}
    for d in dimensions:
        value=_source_dim_value(d);kind=d.get('kind')
        if kind in ('wall-thickness','opening-width'):
            target=d.get('target',{});entity=by_id.get(target.get('entityId'))
            if entity is None or entity.get('type')!='wall':raise PlanError('DIMENSION_REFERENCE_INVALID','Thickness/opening target must be a wall')
            if kind=='wall-thickness':entity['thickness']=value
            else:
                matches=[o for o in entity.get('openings',[]) if o.get('tag')==target.get('openingTag')]
                if len(matches)!=1:raise PlanError('DIMENSION_REFERENCE_INVALID','Opening tag must identify one opening')
                matches[0]['width']=value
    # Record rectangle corners before applying the common warp.
    for e in data['entities']:
        if e['type'] in ('furniture','equipment','column','rectangle','titleBlock'):e['points']=_box_points(e)
    constraints=[[],[]]
    for d in dimensions:
        if d.get('kind') in ('wall-thickness','opening-width'):continue
        a,ao=_legacy_ref(by_id,d.get('start'));b,bo=_legacy_ref(by_id,d.get('end'));value=_source_dim_value(d)
        kind=d.get('kind')
        if kind=='horizontal':axis=0
        elif kind=='vertical':axis=1
        elif kind=='distance' and (abs(a[0]+ao[0]-b[0]-bo[0])<1e-6 or abs(a[1]+ao[1]-b[1]-bo[1])<1e-6):axis=0 if abs(a[1]+ao[1]-b[1]-bo[1])<1e-6 else 1
        elif kind=='distance':
            if abs(math.dist([a[j]+ao[j] for j in range(2)],[b[j]+bo[j] for j in range(2)])-value)>min(d.get('toleranceMm',.001),.001):raise PlanError('NONAXIAL_DIMENSION_REPAIR_REQUIRED','A diagonal distance is not an axis-warp constraint; supply reviewed endpoint geometry')
            continue
        else:raise PlanError('INVALID_DIMENSIONS','Unknown source dimension kind')
        direction=d.get('direction',1 if b[axis]+bo[axis]>=a[axis]+ao[axis] else -1)
        if direction not in (-1,1) or type(direction) is not int:raise PlanError('INVALID_DIMENSIONS','Dimension direction must be -1 or 1')
        constraints[axis].append((a[axis],b[axis],direction*value-bo[axis]+ao[axis]))
    maps=[]
    for equations in constraints:
        knots=sorted({x for a,b,_ in equations for x in (a,b)})
        if not knots:maps.append(lambda x:x);continue
        if len(knots)>2048:raise PlanError('DIMENSION_COMPLEXITY_LIMIT','Split dimension reconciliation into at most 2048 axis knots')
        rows=[];wanted=[]
        for a,b,target in equations:
            row=[0.]*len(knots);row[knots.index(b)]+=1;row[knots.index(a)]-=1
            rows.append(row);wanted.append(target-(b-a))
        matrix=np.array(rows,dtype=float);delta=np.linalg.lstsq(matrix,np.array(wanted),rcond=None)[0]
        if np.max(np.abs(matrix@delta-wanted))>0.0001:raise PlanError('INCONSISTENT_DIMENSIONS','Confirmed source dimensions contradict each other')
        moved=[float(x+d) for x,d in zip(knots,delta)]
        if any(b-a<=1e-6 for a,b in zip(moved,moved[1:])):raise PlanError('NONMONOTONIC_DIMENSION_WARP','Constraints would collapse or reverse coordinate order')
        def warp(x,knots=knots,moved=moved):
            if x<=knots[0]:return x+moved[0]-knots[0]
            if x>=knots[-1]:return x+moved[-1]-knots[-1]
            for i,(a,b) in enumerate(zip(knots,knots[1:])):
                if a<=x<=b:return moved[i]+(x-a)/(b-a)*(moved[i+1]-moved[i])
            return x
        maps.append(warp)
    def transform(p):return [maps[j](p[j]) for j in range(2)]
    for e in data['entities']:
        oldpath=copy.deepcopy(e.get('path',[]))
        for key in ('point','center','origin','hinge','start','end','linePoint','tagPoint'):
            if key in e:e[key]=transform(e[key])
        for key in ('points','path','boundary'):
            if key in e:e[key]=[transform(p) for p in e[key]]
        if 'holes' in e:e['holes']=[[transform(p) for p in ring] for ring in e['holes']]
        for key in ('startReference','endReference'):
            if key in e and 'coordinates' in e[key]:e[key]['coordinates']=transform(e[key]['coordinates'])
        if oldpath:
            for opening in e.get('openings',[]):
                i=opening.get('segmentIndex',0);a,b=oldpath[i:i+2];length=math.dist(a,b)
                p=[a[j]+(b[j]-a[j])*opening['offset']/length for j in range(2)]
                opening['offset']=math.dist(transform(a),transform(p))
    # Tagged door/window drawings remain bound to actual wall opening endpoints.
    inserts={e.get('tag'):e for e in data['entities'] if e['type'] in ('door','window') and e.get('tag')}
    for wall in data['entities']:
        if wall['type']!='wall':continue
        path=wall['path']
        for opening in wall.get('openings',[]):
            insert=inserts.get(opening.get('tag'))
            if insert is None:continue
            i=opening.get('segmentIndex',0);a,b=path[i:i+2];length=math.dist(a,b)
            u=[(b[j]-a[j])/length for j in range(2)]
            start=[a[j]+u[j]*opening['offset'] for j in range(2)];end=[start[j]+u[j]*opening['width'] for j in range(2)]
            if insert['type']=='window':
                # Keep the source start/end direction, while matching the opening.
                if sum((insert['end'][j]-insert['start'][j])*u[j] for j in range(2))<0:start,end=end,start
                insert['start']=start;insert['end']=end
            else:
                insert['width']=opening['width'];insert['hinge']=min((start,end),key=lambda p:math.dist(p,insert['hinge']))
    checks=[]
    for d in dimensions:
        expected=_source_dim_value(d);kind=d['kind']
        if kind=='wall-thickness':actual=by_id[d['target']['entityId']]['thickness']
        elif kind=='opening-width':actual=next(o['width'] for o in by_id[d['target']['entityId']]['openings'] if o.get('tag')==d['target'].get('openingTag'))
        else:
            a,ao=_legacy_ref(by_id,d['start']);b,bo=_legacy_ref(by_id,d['end']);a=[a[j]+ao[j] for j in range(2)];b=[b[j]+bo[j] for j in range(2)]
            actual=abs(b[0]-a[0]) if kind=='horizontal' else abs(b[1]-a[1]) if kind=='vertical' else math.dist(a,b)
        tolerance=min(_number(d.get('toleranceMm',.001),'dimension tolerance',True),.001)
        if abs(actual-expected)>tolerance:raise PlanError('DIMENSION_RECONCILIATION_FAILED',str(d.get('id'))+' real geometry differs from confirmed dimension')
        checks.append({'id':d.get('id'),'expected_mm':expected,'actual_mm':actual,'error_mm':actual-expected})
    # Dimension endpoint coordinates are derived after the geometry has changed.
    for e in data['entities']:
        if e['type']=='dimension':
            for key in ('start','end'):
                if key+'Reference' in e:
                    p,o=_legacy_ref(by_id,e[key+'Reference']);e[key]=[p[j]+o[j] for j in range(2)]
    return {'applied':True,'method':'confirmed piecewise axis warp; physical thickness offsets preserved','checks':checks,'verified_count':len(checks)}


def convert_legacy(original,apply_source_dimensions=False):
    if not isinstance(original,dict) or original.get('schemaVersion')!='1.0':raise PlanError('LEGACY_SCHEMA_UNSUPPORTED','Expected ImagePlan schemaVersion 1.0')
    data=copy.deepcopy(original);metadata=data.get('metadata',{});units=metadata.get('units')
    if units not in _UNIT_MM:raise PlanError('UNITS_MISMATCH','Legacy metadata.units must specify supported physical units')
    factor=_UNIT_MM[units];entities=data.get('entities')
    if not isinstance(entities,list) or not 1<=len(entities)<=MAX_ITEMS:raise PlanError('INVALID_PLAN','Legacy entities must be a bounded nonempty array')
    seen=set()
    for e in entities:
        if not isinstance(e,dict) or e.get('type') not in _LEGACY_TYPES:raise PlanError('UNSUPPORTED_ENTITY','Unknown legacy entity type')
        _id(e.get('id'))
        if e['id'] in seen:raise PlanError('DUPLICATE_ID',e['id'])
        seen.add(e['id'])
        for unsupported in ('bulge','bulges','control_points','vertices3d','normal','elevation','extrusion','matrix','transform','points3d'):
            if unsupported in e:raise PlanError('UNSUPPORTED_LEGACY_GEOMETRY','entities['+e['id']+'].'+unsupported+' requires an explicit geometry adapter')
        for key in ('point','center','origin','hinge','start','end','linePoint','tagPoint'):
            if key in e:e[key]=[v*factor for v in _point(e[key],key)]
        for key in ('points','path','boundary'):
            if key in e:e[key]=[[v*factor for v in _point(p,key)] for p in e[key]]
        if 'holes' in e:e['holes']=[[[v*factor for v in _point(p,'hatch hole')] for p in ring] for ring in e['holes']]
        for key in ('width','height','radius','thickness','textHeight','rowHeight','bubbleRadius','spacing','tagTextHeight','textWidth'):
            if key in e:e[key]=_number(e[key],key)*factor
        if 'columnWidths' in e:e['columnWidths']=[_number(v,'column width',True)*factor for v in e['columnWidths']]
        for o in e.get('openings',[]):
            o['offset']=_number(o.get('offset'),'opening offset')*factor;o['width']=_number(o.get('width'),'opening width',True)*factor
        for key in ('startReference','endReference'):
            if key in e and 'coordinates' in e[key]:e[key]['coordinates']=[v*factor for v in _point(e[key]['coordinates'],'reference coordinates')]
    dimensions=data.get('sourceDimensions',[])
    if dimensions and not apply_source_dimensions:
        # Validate evidence and refuse a silently unreconciled output.
        for d in dimensions:_source_dim_value(d)
        raise PlanError('SOURCE_DIMENSIONS_NOT_APPLIED','This source contains confirmed dimensions; convert with apply_source_dimensions:true to reconcile real geometry first')
    reconciliation=_reconcile_legacy(data) if apply_source_dimensions else {'applied':False,'verified_count':0,'checks':[]}
    title=metadata.get('title','Converted plan')
    if not isinstance(title,str) or len(title)>160:raise PlanError('TEXT_CONVERSION_LIMIT','metadata.title must contain at most 160 characters')
    plan=template(title);plan['output_scale']=data.get('drawingSettings',{}).get('outputScale',50)
    if plan['output_scale'] not in SCALES:raise PlanError('INVALID_PLAN','Review unsupported legacy output scale before conversion')
    calibration=data.get('calibration',{});mode=calibration.get('mode')
    if mode not in ('measured-source','known-dimension'):
        plan['source']={'kind':'image','image_path':str(metadata.get('sourceImage','')),'dimensions_confirmed':False,'mm_per_pixel':calibration.get('drawingUnitsPerPixel')}
    plan['notes']=['Explicit ImagePlan conversion; layers and source IDs retained. Semantic objects become editable drawing primitives.']
    for a in data.get('assumptions',[]):
        if isinstance(a,dict) and isinstance(a.get('statement'),str):
            if len(a['statement'])>2000:raise PlanError('TEXT_CONVERSION_LIMIT','assumptions.statement exceeds native 2000-character note limit')
            plan['notes'].append(a['statement'])
    gates=data.get('qualityGates',{})
    if not isinstance(gates,dict):raise PlanError('INVALID_SCORE','qualityGates must be an object')
    categories={'walls':'wall','doors':'door','windows':'window','columns':'column','furniture':'furniture','equipment':'equipment','annotations':'annotation','grids':'grid','dimensions':'dimension','tables':'table','titleBlocks':'sheet'}
    plan['semantics']=[]
    plan['quality']={'minimum_score':gates.get('minimumScore',0),'minimum_entity_confidence':gates.get('minimumEntityConfidence',0),
                     'required_roles':[categories.get(v,v) for v in gates.get('requiredCategories',[])],
                     'entity_confidences':{e['id']:e.get('confidence',1) for e in entities}}
    counts={};mapping={};by_id={e['id']:e for e in entities}
    for e in entities:
        sid=e['id'];kind=e['type'];counts[kind]=counts.get(kind,0)+1;mapping[sid]=[]
        role=e.get('semanticRole',{'roomLabel':'annotation','text':'annotation','titleBlock':'sheet','table':'table','rectangle':'geometry'}.get(kind,kind))
        record={'id':sid,'type':kind,'role':role}
        for old,new in (('tag','tag'),('area','area_m2'),('fields','fields'),('dimensionClass','dimension_class'),('wallRole','wall_role'),('thickness','thickness_mm'),('annotationClass','annotation_class')):
            if old in e:record[new]=copy.deepcopy(e[old])
        plan['semantics'].append(record)
        layer=e.get('layer','AJ-GEOMETRY')
        if not isinstance(layer,str) or not LAYER.fullmatch(layer):raise PlanError('INVALID_PLAN','Legacy layer needs a reviewed ASCII mapping: '+str(layer))
        def add(typ,**kw):
            ident=sid+'-p'+str(len(mapping[sid])+1)
            if len(ident)>160:raise PlanError('INVALID_PLAN','Legacy ID too long for generated primitive IDs')
            entity=dict(id=ident,type=typ,source_id=sid,role=role,layer=layer,**kw);plan['entities'].append(entity);mapping[sid].append(ident)
        def text(p,t,h=None,rotation=None):
            if not t:return
            if not isinstance(t,str) or len(t)>1000:raise PlanError('TEXT_CONVERSION_LIMIT','entities['+sid+'].text must contain 1..1000 characters')
            height=h or e.get('textHeight',e.get('height',175));value={'position_mm':p,'text':t.replace('\r\n','\n').replace('\r','\n'),'height_mm':height,'rotation_deg':rotation if rotation is not None else e.get('rotation',0) if kind in ('text','roomLabel','equipment','furniture') else 0}
            if '\n' in value['text']:value['width_mm']=e.get('textWidth',height*12)
            add('text',**value)
        if kind in ('line','grid'):
            a=_point(e.get('start'),'line start');b=_point(e.get('end'),'line end');add('line',start_mm=a,end_mm=b)
            if kind=='grid':
                r=e.get('bubbleRadius',0)
                if r>0:
                    add('circle',center_mm=b,radius_mm=r)
                    if e.get('label'):text([b[0]-r/3,b[1]-r/3],e['label'],r*.65)
        elif kind=='polyline':add('polyline',points_mm=e.get('points',e.get('path')),closed=e.get('closed',False))
        elif kind in ('rectangle','furniture','equipment','column'):
            if kind=='column' and 'radius' in e:add('circle',center_mm=e.get('center',e.get('point')),radius_mm=e['radius'])
            else:
                points=_box_points(e);add('polyline',points_mm=points,closed=True)
                if kind=='equipment':
                    add('line',start_mm=points[0],end_mm=points[2]);add('line',start_mm=points[1],end_mm=points[3])
                if kind in ('equipment','furniture') and e.get('label'):
                    h=e.get('textHeight',min(e['width'],e['height'])*.15);center=e['center'];text([center[0]-e['width']/2,center[1]-e['height']/2-h*1.3],e['label'],h)
        elif kind=='wall':
            path=e.get('path',[]);thickness=_number(e.get('thickness'),'wall thickness',True)
            if not isinstance(path,list) or len(path)<2:raise PlanError('INVALID_GEOMETRY','Wall requires a path')
            for i,(a,b) in enumerate(zip(path,path[1:])):
                length=math.dist(a,b)
                if length<=1e-6:raise PlanError('INVALID_GEOMETRY','Wall segment has zero length')
                openings=sorted((o for o in e.get('openings',[]) if o.get('segmentIndex',0)==i),key=lambda o:o['offset'])
                intervals=[];end=0.
                for o in openings:
                    start=o['offset'];stop=start+o['width']
                    if start<end-1e-6 or stop>length+1e-6 or start<0:raise PlanError('INVALID_GEOMETRY','Wall openings overlap or exceed wall length')
                    if start>end:intervals.append((end,start))
                    end=stop
                if end<length:intervals.append((end,length))
                for lo,hi in intervals:
                    if hi-lo<=1e-6:continue
                    ident=sid+'-wall-'+str(i)+'-'+str(len(plan['walls']))
                    plan['walls'].append({'id':ident,'start_mm':[a[j]+(b[j]-a[j])*lo/length for j in range(2)],'end_mm':[a[j]+(b[j]-a[j])*hi/length for j in range(2)],'thickness_mm':thickness,'layer':layer});mapping[sid].append(ident)
        elif kind=='door':
            hinge=_point(e.get('hinge'),'door hinge');w=_number(e.get('width'),'door width',True);angle=_number(e.get('rotation',0),'door rotation')
            a=math.radians(angle);tip=[hinge[0]+w*math.cos(a),hinge[1]+w*math.sin(a)];add('line',start_mm=hinge,end_mm=tip)
            start,end=(angle,angle+90) if e.get('swing','ccw')=='ccw' else (angle-90,angle)
            add('arc',center_mm=hinge,radius_mm=w,start_angle_deg=start,end_angle_deg=end)
        elif kind=='window':
            a=_point(e.get('start'),'window start');b=_point(e.get('end'),'window end');length=math.dist(a,b)
            if length<=1e-6:raise PlanError('INVALID_GEOMETRY','Window has zero length')
            thickness=e.get('thickness',100);nx,ny=-(b[1]-a[1])/length*thickness/2,(b[0]-a[0])/length*thickness/2
            for sign in (-1,0,1):add('line',start_mm=[a[0]+sign*nx,a[1]+sign*ny],end_mm=[b[0]+sign*nx,b[1]+sign*ny])
        elif kind in ('circle','arc'):
            kw={'center_mm':e.get('center',e.get('point')),'radius_mm':e.get('radius')}
            if kind=='arc':kw.update(start_angle_deg=e.get('startAngle',0),end_angle_deg=e.get('endAngle',90))
            add(kind,**kw)
        elif kind in ('text','roomLabel'):
            contents=e.get('text',e.get('label',''))
            if kind=='roomLabel' and e.get('area',0)>0 and 'm2' not in contents and 'm²' not in contents:contents+='\n'+format(round(e['area'],2),'g')+' m²'
            text(e.get('point',e.get('center')),contents)
            if kind=='roomLabel' and 'boundary' in e:
                plan['rooms'].append({'id':sid+'-room','name':str(e.get('text','')),'points_mm':e['boundary']})
        elif kind=='dimension':
            if e.get('textOverride','') not in ('','<>'):raise PlanError('FIXED_DIMENSION_TEXT_FORBIDDEN','Fixed dimension values must not masquerade as native measurements')
            resolved={}
            for endpoint in ('start','end'):
                if endpoint+'Reference' in e:
                    point,offset=_legacy_ref(by_id,e[endpoint+'Reference']);resolved[endpoint]=[point[j]+offset[j] for j in range(2)]
            a=_point(resolved.get('start',e.get('start')),'dimension start');b=_point(resolved.get('end',e.get('end')),'dimension end');p=_point(e.get('linePoint'),'dimension line point');length=math.dist(a,b)
            if length<=1e-6:raise PlanError('INVALID_GEOMETRY','Dimension has zero length')
            offset=((p[0]-a[0])*(-(b[1]-a[1]))+(p[1]-a[1])*(b[0]-a[0]))/length
            kw={'start_mm':a,'end_mm':b,'offset_mm':offset}
            if 'displayPrecision' in e:kw['precision']=e['displayPrecision']
            add('dimension',**kw)
        elif kind=='hatch':
            if 'boundary' in e or 'points' in e:add('hatch',loops_mm=[e.get('boundary',e.get('points'))]+e.get('holes',[]),pattern=e.get('pattern','SOLID'),scale=e.get('scale',1),angle_deg=e.get('rotation',0))
            else:
                o=_point(e.get('origin'),'legacy hatch origin');w=_number(e.get('width'),'legacy hatch width',True);h=_number(e.get('height'),'legacy hatch height',True);spacing=_number(e.get('spacing'),'legacy hatch spacing',True)
                count=math.floor((w+h)/spacing)+1
                if not 0<count<=10000:raise PlanError('INVALID_GEOMETRY','entities['+sid+'].spacing produces unsafe hatch density')
                for index in range(count):
                    offset=-h+index*spacing;x1=max(0,offset);y1=max(0,-offset);x2=min(w,h+offset);y2=min(h,w-offset)
                    if x2>=x1 and y2>=y1 and math.hypot(x2-x1,y2-y1)>1e-6:add('line',start_mm=[o[0]+x1,o[1]+y1],end_mm=[o[0]+x2,o[1]+y2])
        elif kind=='table':
            o=_point(e.get('origin'),'table origin');widths=e.get('columnWidths',[]);rows=e.get('rows');rh=_number(e.get('rowHeight'),'row height',True)
            if type(rows) is not int or not 1<=rows<=1000 or not 1<=len(widths)<=1000:raise PlanError('INVALID_PLAN','Table dimensions exceed limits')
            xs=[o[0]]
            for w in widths:xs.append(xs[-1]+_number(w,'column width',True))
            for x in xs:add('line',start_mm=[x,o[1]],end_mm=[x,o[1]+rows*rh])
            for r in range(rows+1):add('line',start_mm=[o[0],o[1]+r*rh],end_mm=[xs[-1],o[1]+r*rh])
            for cell in e.get('cells',[]):
                r,c=cell.get('row'),cell.get('column')
                if type(r) is not int or type(c) is not int or not 0<=r<rows or not 0<=c<len(widths):raise PlanError('INVALID_PLAN','Table cell lies outside its grid')
                height=e.get('textHeight',rh*.32);text([xs[c]+height*.5,o[1]+rows*rh-(r+1)*rh+rh*.3],cell.get('text',''),height,e.get('rotation',0))
        elif kind=='titleBlock':
            add('polyline',points_mm=_box_points(e),closed=True);o=_point(e.get('origin'),'title block origin');fields=e.get('fields',[]);step=e['height']/max(1,len(fields))
            for i,field in enumerate(fields):
                if i>0:add('line',start_mm=[o[0],o[1]+i*step],end_mm=[o[0]+e['width'],o[1]+i*step])
                height=e.get('textHeight',step*.32);text([o[0]+height*.5,o[1]+e['height']-(i+.7)*step],str(field.get('label',''))+': '+str(field.get('value','')),height,e.get('rotation',0))
        if kind in ('door','window') and e.get('tag'):
            if kind=='door':
                default=[e['hinge'][0]+e['width']*.25,e['hinge'][1]+e['width']*.25];height=e.get('tagTextHeight',max(150,e['width']*.18))
            else:
                default=[(e['start'][0]+e['end'][0])/2,(e['start'][1]+e['end'][1])/2+e.get('thickness',100)*1.5];height=e.get('tagTextHeight',max(150,e.get('thickness',100)))
            text(e.get('tagPoint',default),e['tag'],height,e.get('tagRotation',0))
    validate(plan)
    return plan,{'schema_version':'archjia-plan-conversion/1','source_schema':'ImagePlan 1.0','source_units':units,'target_schema':PLAN_SCHEMA,'entity_types':counts,'source_to_primitives':mapping,'source_dimensions':reconciliation,'limitations':['Semantic objects are converted to drawing geometry; no native parametric BIM object claim.','Layer color/linetype/style definitions are not transferred; review drafting appearance.','Diagonal mismatching constraints require explicit reviewed endpoint geometry.']}


def apply_dimensions(plan):
    """Apply own explicit confirmed endpoint constraints through the same numeric solver."""
    result=copy.deepcopy(plan);constraints=result.pop('source_dimensions',[])
    if not isinstance(constraints,list) or len(constraints)>10000:raise PlanError('INVALID_DIMENSIONS','source_dimensions must be a bounded array')
    if not constraints:return result,{'applied':True,'verified_count':0,'checks':[]}
    items=[]
    for e in result['entities']:
        item={'id':e['id'],'type':e['type']}
        for a,b in (('start_mm','start'),('end_mm','end'),('position_mm','point'),('center_mm','center'),('points_mm','points')):
            if a in e:item[b]=copy.deepcopy(e[a])
        items.append(item)
    old=[]
    for d in constraints:
        if not isinstance(d,dict):raise PlanError('INVALID_DIMENSIONS','Constraint must be an object')
        def ref(value):
            if not isinstance(value,dict):raise PlanError('DIMENSION_REFERENCE_INVALID','Endpoint needs entity_id and point')
            return {'entityId':value.get('entity_id'),'point':value.get('point'),'vertexIndex':value.get('vertex_index',0)}
        old.append({'id':d.get('id'),'kind':d.get('kind'),'value':d.get('value_mm'),'units':'mm','start':ref(d.get('start')),'end':ref(d.get('end')),'evidence':d.get('evidence'),'toleranceMm':d.get('tolerance_mm',.001)})
    temp={'entities':items,'sourceDimensions':old};receipt=_reconcile_legacy(temp)
    warped={e['id']:e for e in items}
    for e in result['entities']:
        item=warped[e['id']]
        for a,b in (('start_mm','start'),('end_mm','end'),('position_mm','point'),('center_mm','center'),('points_mm','points')):
            if a in e:e[a]=item[b]
    # Unmapped walls/hatches would violate the common warp; require converted plans.
    if result.get('walls') or any(e['type']=='hatch' for e in result['entities']):raise PlanError('DIMENSION_REPAIR_INPUT_REQUIRED','Reconcile semantic walls/hatches in the explicit converter before compiling them')
    validate(result);return result,receipt
