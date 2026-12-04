"""Independent, deterministic architectural preparation. No host execution here.

The public semantic interchange accepts building_model 1.0 in millimeters.
Geometry checks use Shapely; metrics are design screening, never legal approval.
"""
from __future__ import annotations
import base64
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import uuid
import zipfile
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'archjia-architecture-run/1'
DOMAINS = ('site-massing','space-planning','circulation','envelope-openings','coordination','editability')
COLLECTIONS = ('spaces','slabs','walls','openings','columns','beams')
STYLES = {
    'photorealistic-daylight':'natural daylight, measured material texture and restrained contrast',
    'golden-hour':'low warm sunlight and long physically coherent shadows',
    'blue-hour':'cool twilight balanced with warm interior light',
    'night-architectural':'night photography with plausible architectural lighting',
    'overcast-minimal':'soft overcast illumination and quiet neutral materials',
    'japanese-natural-minimal':'natural wood, stone and restrained neutral tones',
    'cinematic-editorial':'editorial architectural photography with controlled contrast',
    'watercolor-presentation':'architectural watercolor with legible edges',
    'pencil-concept':'pencil drawing with restrained tonal shading',
    'white-clay-model':'white physical study model and soft studio light',
    'isometric-analysis':'diagrammatic isometric materials and clear spatial hierarchy',
    'material-study':'neutral lighting suitable for comparing surface finishes',
    'interior-soft-daylight':'soft interior daylight and physically plausible indirect light',
}
STYLE_ALIASES={
    'photorealistic-daylight':('写实','真实','日景','photorealistic','daylight','realistic'),
    'golden-hour':('黄昏','夕阳','日落','golden hour','sunset'),
    'blue-hour':('蓝调','暮色','傍晚','blue hour','dusk'),
    'night-architectural':('夜景','夜晚','灯光','night','night render'),
    'overcast-minimal':('阴天','极简','灰调','overcast','minimal'),
    'japanese-natural-minimal':('日式','和风','木质极简','japanese','japanese minimal'),
    'cinematic-editorial':('电影感','大片','建筑摄影','cinematic','editorial'),
    'watercolor-presentation':('水彩','手绘','watercolor','architectural watercolor'),
    'pencil-concept':('铅笔','草图','线稿','pencil','sketch','line art'),
    'white-clay-model':('白模','体块','粘土','clay','white model','massing'),
    'isometric-analysis':('轴测','等距','分析图','isometric','diagram'),
    'material-study':('材质','材料','material','material study'),
    'interior-soft-daylight':('室内','室内日光','interior','interior daylight'),
}


class ArchitectureError(ValueError):
    def __init__(self, code, message):
        self.code=code
        super().__init__(message)


def canonical(value): return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(value): return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()
def file_hash(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path):
    path=Path(path)
    if path.stat().st_size>32*1024*1024:raise ArchitectureError('INPUT_TOO_LARGE','JSON input exceeds 32 MiB')
    return json.loads(path.read_text(encoding='utf-8-sig'))
def now(): return datetime.now(timezone.utc).isoformat()


def write_new(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='\n') as stream:
        stream.write(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    return path


def _finite(value, path='model'):
    if type(value) in (int,float):
        try:valid=math.isfinite(value) and abs(value)<=1e12
        except OverflowError:valid=False
        if not valid:raise ArchitectureError('NONFINITE_OR_UNBOUNDED',path+' contains a nonfinite or excessive number')
    elif isinstance(value,dict):
        for key,item in value.items():_finite(item,path+'.'+str(key))
    elif isinstance(value,list):
        for index,item in enumerate(value):_finite(item,path+'['+str(index)+']')


def number(value,path,positive=False):
    if type(value) not in (int,float):raise ArchitectureError('INVALID_NUMBER',path+' must be numeric')
    _finite(value,path)
    if positive and value<=0:raise ArchitectureError('INVALID_DIMENSION',path+' must be positive')
    return float(value)


def point(value,path,dim=2):
    if not isinstance(value,list) or len(value)!=dim:raise ArchitectureError('INVALID_POINT',path+' must have '+str(dim)+' coordinates')
    return [number(x,path) for x in value]


def geometry_api():
    try:
        from shapely.geometry import Polygon,LineString
        from shapely.ops import unary_union
    except ImportError as exc:raise ArchitectureError('GEOMETRY_DEPENDENCY_MISSING','Install the project geometry dependency before building') from exc
    return Polygon,LineString,unary_union


def polygon(value,path,holes=None):
    Polygon,_,_=geometry_api()
    if not isinstance(value,list) or len(value)<3:raise ArchitectureError('INVALID_POLYGON',path+' requires at least three 2D points')
    pts=[point(p,path) for p in value]
    if len(set(map(tuple,pts)))!=len(pts):raise ArchitectureError('DUPLICATE_VERTEX',path+' repeats a vertex; omit the closing duplicate')
    rings=[]
    for ring in holes or []:
        if not isinstance(ring,list) or len(ring)<3:raise ArchitectureError('INVALID_POLYGON_HOLE',path)
        rings.append([point(p,path+'.holes') for p in ring])
    result=Polygon(pts,rings)
    if not result.is_valid or result.area<=1e-6:raise ArchitectureError('INVALID_POLYGON',path+' is degenerate, self-intersecting, or has invalid holes')
    return result


def axis(item,path,width_field='thickness_mm'):
    _,LineString,_=geometry_api()
    points=item.get('axis')
    if not isinstance(points,list) or len(points)!=2:raise ArchitectureError('INVALID_AXIS',path)
    a,b=[point(p,path+'.axis') for p in points]
    line=LineString([a,b])
    if line.length<0.1:raise ArchitectureError('DEGENERATE_AXIS',path)
    width=number(item.get(width_field),path+'.'+width_field,True)
    return a,b,line,width


def _advanced(item,path):
    kind=item.get('kind')
    if kind not in ('profile_extrusion','loft','pipe','revolve'):raise ArchitectureError('ADVANCED_KIND',path)
    if not isinstance(item.get('material'),str) or not item['material']:raise ArchitectureError('ADVANCED_MATERIAL',path)
    for flag in ('require_closed','closed_profile','interpolate','closed_loft','cap_planar_holes','cap_start','cap_end'):
        if flag in item and type(item[flag]) is not bool:raise ArchitectureError('ADVANCED_FLAG',path+'.'+flag)
    def sequence(values,minimum):
        if not isinstance(values,list) or len(values)<minimum:raise ArchitectureError('ADVANCED_POINTS',path)
        return [point(p,path,3) for p in values]
    if kind=='profile_extrusion':
        sequence(item.get('profile'),3);v=point(item.get('vector_mm'),path,3)
        if math.hypot(*v)<0.1:raise ArchitectureError('ADVANCED_VECTOR',path)
    elif kind=='loft':
        sections=item.get('sections')
        if not isinstance(sections,list) or len(sections)<2:raise ArchitectureError('ADVANCED_SECTIONS',path)
        for section in sections:sequence(section,3)
    elif kind=='pipe':
        pts=sequence(item.get('rail'),2);number(item.get('radius_mm'),path,True)
        if sum(math.dist(a,b) for a,b in zip(pts,pts[1:]))<0.1:raise ArchitectureError('ADVANCED_RAIL',path)
        if item.get('cap','flat') not in ('none','flat','round'):raise ArchitectureError('ADVANCED_CAP',path)
    else:
        sequence(item.get('profile'),2);a=point(item.get('axis_start'),path,3);b=point(item.get('axis_end'),path,3)
        if math.dist(a,b)<0.1:raise ArchitectureError('ADVANCED_AXIS',path)
        start=number(item.get('start_angle_degrees',0),path);end=number(item.get('end_angle_degrees',360),path)
        if not 0<end-start<=360:raise ArchitectureError('ADVANCED_ANGLE',path)


def validate_model(model, criteria=None):
    """Return all independent component errors, rather than stopping at the first."""
    issues=[];checks=[];seen={};geometries={};storey_data=[]
    def issue(level,code,path,message):issues.append(dict(level=level,code=code,path=path,message=message))
    def attempt(callback,path):
        try:return callback()
        except (ArchitectureError,TypeError,KeyError,ValueError,AttributeError) as exc:
            issue('ERROR',getattr(exc,'code','INVALID_COMPONENT'),path,str(exc));return None
    def register(item,path):
        sid=item.get('id')
        if not isinstance(sid,str) or not sid.strip() or len(sid)>200:raise ArchitectureError('ID_REQUIRED',path)
        if sid in seen:raise ArchitectureError('DUPLICATE_ID',path+' duplicates '+seen[sid])
        seen[sid]=path
    if not isinstance(model,dict):return dict(ok=False,status='invalid',issues=[dict(level='ERROR',code='MODEL_OBJECT',path='model',message='Object required')])
    attempt(lambda:_finite(model),'model')
    if model.get('schema_version')!='1.0':issue('ERROR','SCHEMA_VERSION','schema_version','Expected building_model 1.0')
    if model.get('units')!='mm':issue('ERROR','UNITS','units','Expected millimeters')
    project=model.get('project',{})
    if not isinstance(project,dict):project={}
    for field in ('id','title','mode','use'):
        if not isinstance(project.get(field),str) or not project[field].strip():issue('ERROR','PROJECT_FIELD','project.'+field,'Nonempty text required')
    if project.get('mode') not in ('concept','preliminary','construction_assistance'):issue('ERROR','MODE','project.mode','Unsupported mode')
    site=model.get('site',{});site=site if isinstance(site,dict) else {}
    boundary=attempt(lambda:polygon(site.get('boundary'),'site.boundary'),'site.boundary')
    storeys=model.get('storeys')
    if not isinstance(storeys,list) or not storeys:issue('ERROR','STOREYS_REQUIRED','storeys','At least one storey required');storeys=[]
    if len(storeys)>100:raise ArchitectureError('INPUT_TOO_LARGE','At most 100 storeys per reviewed run')
    for si,storey in enumerate(storeys):
        path='storeys['+str(si)+']'
        if not isinstance(storey,dict):issue('ERROR','STOREY_OBJECT',path,'Storey must be an object');continue
        attempt(lambda:register(storey,path),path)
        z=attempt(lambda:number(storey.get('z_mm'),path+'.z_mm'),path)
        height=attempt(lambda:number(storey.get('height_mm'),path+'.height_mm',True),path)
        if z is not None and height is not None:storey_data.append((z,z+height,storey.get('id')))
        valid_spaces=[];slabs=[];walls={};openings=[]
        for collection in COLLECTIONS+('advanced_geometry',):
            items=storey.get(collection,[])
            if not isinstance(items,list):issue('ERROR','COMPONENT_ARRAY',path+'.'+collection,'Array required');continue
            if len(items)>10000:raise ArchitectureError('INPUT_TOO_LARGE','At most 10000 components per collection')
            for index,item in enumerate(items):
                p=path+'.'+collection+'['+str(index)+']'
                if not isinstance(item,dict):issue('ERROR','COMPONENT_OBJECT',p,'Object required');continue
                attempt(lambda:register(item,p),p)
                def inspect():
                    if collection in ('spaces','slabs'):
                        poly=polygon(item.get('polygon'),p,item.get('holes'))
                        if boundary is not None and not boundary.covers(poly):raise ArchitectureError('OUTSIDE_SITE',p+' crosses the site boundary')
                        if collection=='spaces':
                            if not item.get('name') or not item.get('usage'):raise ArchitectureError('SPACE_FIELDS',p)
                            valid_spaces.append((item,poly))
                        else:number(item.get('thickness_mm'),p+'.thickness_mm',True);slabs.append(poly)
                        geometries[item.get('id')]=poly
                    elif collection in ('walls','beams'):
                        a,b,line,width=axis(item,p,'thickness_mm' if collection=='walls' else 'width_mm')
                        number(item.get('height_mm') if collection=='walls' else item.get('depth_mm'),p,True)
                        if collection=='walls':walls[item.get('id')]=(item,line.length)
                        geometries[item.get('id')]=line.buffer(width/2,cap_style='flat')
                    elif collection=='columns':
                        point(item.get('center'),p)
                        for field in ('width_mm','depth_mm','height_mm'):number(item.get(field),p+'.'+field,True)
                    elif collection=='openings':openings.append((item,p))
                    else:_advanced(item,p)
                    number(item.get('base_offset_mm',0),p+'.base_offset_mm')
                attempt(inspect,p)
        for i,(left,lp) in enumerate(valid_spaces):
            for right,rp in valid_spaces[i+1:]:
                overlap=lp.intersection(rp).area
                if overlap>1e-4:issue('ERROR','SPACE_OVERLAP',path+'.spaces',str(left.get('id'))+' / '+str(right.get('id'))+' overlap '+str(round(overlap,3))+' mm2')
        grouped={}
        for item,p in openings:
            def inspect_opening():
                wall,length=walls.get(item.get('host_wall_id'),(None,0))
                if wall is None:raise ArchitectureError('OPENING_HOST',p)
                x=number(item.get('offset_mm'),p);w=number(item.get('width_mm'),p,True)
                sill=number(item.get('sill_mm',0),p);h=number(item.get('height_mm'),p,True)
                if x<0 or x+w>length+1e-6:raise ArchitectureError('OPENING_HORIZONTAL_FIT',p)
                if sill<0 or sill+h>wall['height_mm']+1e-6:raise ArchitectureError('OPENING_VERTICAL_FIT',p)
                if item.get('type') not in ('door','window','opening'):raise ArchitectureError('OPENING_TYPE',p)
                Polygon,_,_=geometry_api();rect=Polygon([(x,sill),(x+w,sill),(x+w,sill+h),(x,sill+h)])
                for other_id,other in grouped.get(item['host_wall_id'],[]):
                    if rect.intersection(other).area>1e-6:raise ArchitectureError('OPENING_OVERLAP',p+' overlaps '+other_id)
                grouped.setdefault(item['host_wall_id'],[]).append((item['id'],rect))
            attempt(inspect_opening,p)
        if not slabs:issue('WARNING','SLAB_MISSING',path,'No slab footprint available for this storey')
        if not valid_spaces:issue('WARNING','SPACES_MISSING',path,'No room program geometry supplied')
    if not isinstance(model.get('advanced_geometry',[]),list):issue('ERROR','COMPONENT_ARRAY','advanced_geometry','Array required')
    for index,item in enumerate(model.get('advanced_geometry',[]) if isinstance(model.get('advanced_geometry',[]),list) else []):
        p='advanced_geometry['+str(index)+']'
        attempt(lambda:register(item,p),p);attempt(lambda:_advanced(item,p),p)
    for first,second in zip(sorted(storey_data),sorted(storey_data)[1:]):
        if second[0]<first[1]-1e-6:issue('WARNING','STOREY_VERTICAL_OVERLAP','storeys',str(first[2])+' / '+str(second[2]))
    metrics={}
    if not any(x['level']=='ERROR' for x in issues):
        _,_,union=geometry_api();by_storey={};footprints=[];setback=None
        for storey in storeys:
            room_polys=[geometries[x['id']] for x in storey.get('spaces',[])]
            by_storey[storey['id']]=sum(p.area for p in room_polys)/1e6
            floor_polys=[geometries[x['id']] for x in storey.get('slabs',[])]
            if floor_polys:
                footprint=union(floor_polys);footprints.append(footprint)
                d=footprint.distance(boundary.boundary)
                setback=d if setback is None else min(setback,d)
        # Projected union includes cantilevered upper floors rather than a single largest slab.
        area=union(footprints).area if footprints else 0
        site_area=boundary.area
        metrics={'site_area_m2':site_area/1e6,'footprint_area_m2':area/1e6,'gross_floor_area_m2':sum(by_storey.values()),
            'floor_area_by_storey_m2':by_storey,'building_coverage_percent':area/site_area*100,
            'floor_area_ratio_percent':sum(by_storey.values())/(site_area/1e6)*100,
            'modeled_height_mm':max(x[1] for x in storey_data)-min(0,min(x[0] for x in storey_data)),
            'minimum_setback_mm':setback,'component_count':len(seen),'area_basis':'semantic_space_polygon_area; screening only'}
        legal=model.get('legal_constraints',{});legal=legal if isinstance(legal,dict) else {}
        sources=legal.get('sources',[]);sources=sources if isinstance(sources,list) else []
        complete={s.get('id') for s in sources if isinstance(s,dict) and all(s.get(k) for k in ('id','authority','title','version','locator','url_or_file'))}
        claimed=legal.get('constraint_source_ids',[])
        if not isinstance(claimed,list) or any(not isinstance(x,str) for x in claimed):issue('ERROR','SOURCE_IDS','legal_constraints.constraint_source_ids','Source IDs must be a string array');claimed=[]
        linked=bool(claimed) and set(claimed)<=complete
        for field,metric,direction in [('building_coverage_max_percent','building_coverage_percent','max'),('floor_area_ratio_max_percent','floor_area_ratio_percent','max'),('max_height_mm','modeled_height_mm','max'),('uniform_setback_mm','minimum_setback_mm','min')]:
            limit=legal.get(field);actual=metrics[metric]
            if limit is None:state='NOT_PROVIDED'
            else:
                number_value=attempt(lambda:number(limit,'legal_constraints.'+field,field=='max_height_mm'),'legal_constraints.'+field)
                if number_value is not None and number_value<0:issue('ERROR','NEGATIVE_LIMIT','legal_constraints.'+field,'Constraint cannot be negative')
                failed=number_value is not None and actual is not None and ((actual>number_value+1e-6) if direction=='max' else (actual<number_value-1e-6))
                state='FAIL' if failed else ('UNVERIFIED' if actual is not None else 'INSUFFICIENT_GEOMETRY')
            checks.append({'name':field,'metric':metric,'actual':actual,'limit':limit,'status':state,
                'source_metadata_complete':linked,'legal_authority_verified':False})
        if any(x['status']=='FAIL' for x in checks):issue('ERROR','SCREENING_LIMIT_EXCEEDED','legal_constraints','Geometry exceeds a supplied screening constraint')
    for field in ('jurisdiction','address_or_parcel'):
        if not project.get(field):issue('WARNING','PROJECT_EVIDENCE_MISSING','project.'+field,'Missing project evidence; no jurisdictional approval inferred')
    return {'ok':not any(x['level']=='ERROR' for x in issues),'schema_version':'archjia-building-validation/1','issues':issues,'metrics':metrics,'checks':checks,
        'legal_compliance_certified':False,'source_sha256':digest(model) if not any(x['code']=='NONFINITE_OR_UNBOUNDED' for x in issues) else None}


def architect_review(model, criteria=None, registry=None):
    validation=validate_model(model);criteria=criteria or {};findings=[]
    def add(domain,severity,code,message,source_ids=None,path='model',evidence=None):findings.append(dict(domain=domain,severity=severity,code=code,message=message,source_ids=source_ids or [],path=path,editable_targets=[path],evidence=evidence or {}))
    for item in validation['issues']:
        domain='site-massing' if item['code'] in ('OUTSIDE_SITE','SCREENING_LIMIT_EXCEEDED') else 'editability'
        add(domain,'BLOCKER' if item['level']=='ERROR' else 'REVIEW',item['code'],item['message'])
    if not isinstance(model,dict):return {'ok':False,'domains':list(DOMAINS),'findings':findings,'blocker_count':1,'validation':validation,'parameter_candidates':[],'screening_only':True}
    project=model.get('project',{}) if isinstance(model.get('project'),dict) else {}
    severity='MEDIUM' if project.get('mode')=='concept' else 'HIGH'
    site=model.get('site',{}) if isinstance(model.get('site'),dict) else {}
    for field in ('source_file','source_revision','coordinate_system'):
        if not site.get(field):add('site-massing',severity,'SITE_PROVENANCE_MISSING','Bind site geometry to its source survey, revision and coordinate system',path='site.'+field)
    roads=site.get('roads',[]) if isinstance(site.get('roads',[]),list) else []
    if any(isinstance(x,dict) and str(x.get('status','unverified')).lower()!='verified' for x in roads):add('site-massing',severity,'ROAD_CONTEXT_UNVERIFIED','Road boundaries and access widths need authoritative evidence',path='site.roads')
    legal=model.get('legal_constraints',{}) if isinstance(model.get('legal_constraints'),dict) else {}
    if any(x.get('status')=='UNVERIFIED' for x in validation.get('checks',[])):add('site-massing',severity,'PLANNING_EVIDENCE_UNVERIFIED','Source metadata is not an independent verification of applicable official planning clauses',path='legal_constraints')
    storeys=model.get('storeys',[]) if isinstance(model,dict) and isinstance(model.get('storeys'),list) else []
    parameter_values={}
    for si,storey in enumerate(storeys):
        if not isinstance(storey,dict):continue
        spaces=storey.get('spaces',[]);spaces=spaces if isinstance(spaces,list) else []
        slab_shapes=[]
        for slab in storey.get('slabs',[]) if isinstance(storey.get('slabs',[]),list) else []:
            try:slab_shapes.append(polygon(slab.get('polygon'),'slab',slab.get('holes')))
            except (ArchitectureError,AttributeError):pass
        _,_,union=geometry_api();slab_context=union(slab_shapes) if slab_shapes else None
        circulation=[x for x in spaces if isinstance(x,dict) and x.get('usage') in ('circulation','hall','corridor','stair')]
        if spaces and not circulation:add('circulation','REVIEW','CIRCULATION_UNSPECIFIED','No circulation space is explicitly identified',[storey.get('id')])
        if not storey.get('openings'):add('envelope-openings','REVIEW','OPENINGS_UNSPECIFIED','Room access and daylight openings require explicit design',[storey.get('id')])
        openings=storey.get('openings',[]) if isinstance(storey.get('openings',[]),list) else []
        doors=[x for x in openings if isinstance(x,dict) and x.get('type')=='door']
        if not doors:add('circulation','HIGH','STOREY_DOOR_ROUTE_NOT_MODELLED','Identify entry and internal door routes; a room polygon is not route verification',[storey.get('id')],path='storeys['+str(si)+'].openings')
        walls={x.get('id'):x for x in storey.get('walls',[]) if isinstance(x,dict)} if isinstance(storey.get('walls',[]),list) else {}
        for oi,opening in enumerate(openings):
            if not isinstance(opening,dict):continue
            path='storeys['+str(si)+'].openings['+str(oi)+']'
            if opening.get('type')=='door' and type(opening.get('sill_mm',0)) in (int,float) and opening.get('sill_mm',0)>0:add('circulation','HIGH','DOOR_HAS_RAISED_SILL','Review the explicit raised threshold against accessible-route and egress criteria',[opening.get('id')],path=path+'.sill_mm')
            wall=walls.get(opening.get('host_wall_id'))
            if wall:
                try:
                    length=axis(wall,'wall')[2].length;x=number(opening.get('offset_mm'),'offset');width=number(opening.get('width_mm'),'width')
                    if x<=1e-6 or x+width>=length-1e-6:add('envelope-openings','MEDIUM','OPENING_TOUCHES_WALL_END','Confirm intentional corner/jamb detailing before subsequent wall changes',[opening.get('id')],path=path)
                except ArchitectureError:pass
        for space in spaces:
            if not isinstance(space,dict):continue
            try:
                p=polygon(space.get('polygon'),'space');area=p.area/1e6
                if not slab_shapes:add('space-planning','HIGH','SPACE_HAS_NO_SLAB_CONTEXT','Identify the floor supporting this space',[space.get('id')],path='storeys['+str(si)+'].slabs')
                elif not slab_context.covers(polygon(space.get('polygon'),'space',space.get('holes'))):add('space-planning','BLOCKER','SPACE_OUTSIDE_SLAB','Space crosses the union of its same-storey slab boundaries or a slab void',[space.get('id')],path='storeys['+str(si)+'].spaces',evidence={'space_id':space.get('id')})
                threshold=criteria.get('min_room_area_m2')
                if threshold is not None and area<number(threshold,'criteria.min_room_area_m2',True):add('space-planning','REVIEW','ROOM_AREA_CRITERION','Area is below the user-supplied criterion',[space.get('id')])
            except ArchitectureError:continue
        for ci,column in enumerate(storey.get('columns',[]) if isinstance(storey.get('columns',[]),list) else []):
            try:
                from shapely.geometry import Point
                if slab_context is not None and not slab_context.covers(Point(point(column.get('center'),'column'))):add('coordination','HIGH','COLUMN_OUTSIDE_SLAB_CONTEXT','Review this support against the slab and foundation context; no object was auto-moved',[column.get('id')],path='storeys['+str(si)+'].columns['+str(ci)+']')
            except (ArchitectureError,AttributeError):pass
        wet=[s.get('id') for s in spaces if isinstance(s,dict) and any(word in str(s.get('usage','')).lower() for word in ('wet','service','kitchen','bath','toilet','洗','厨','卫'))]
        if wet:add('coordination','HIGH','MEP_ROUTE_AND_SHAFTS_NOT_MODELLED','Reserve reviewed service shafts, drainage and penetration paths for wet/service spaces',wet,path='storeys['+str(si)+'].spaces')
        for collection,fields in [('walls',('thickness_mm','height_mm')),('openings',('width_mm','height_mm')),('columns',('width_mm','depth_mm'))]:
            for index,item in enumerate(storey.get(collection,[]) if isinstance(storey.get(collection,[]),list) else []):
                if not isinstance(item,dict):continue
                for field in fields:
                    value=item.get(field)
                    if type(value) in (int,float) and math.isfinite(value):parameter_values.setdefault((field,float(value)),[]).append('storeys['+str(si)+'].'+collection+'['+str(index)+'].'+field)
        add('coordination','REVIEW','STRUCTURE_MEP_REVIEW','Member sizes, supports, services and fire strategy need discipline review',[storey.get('id')])
    if len(storeys)>1:add('circulation','HIGH','VERTICAL_CIRCULATION_NOT_IN_SCHEMA','Stairs, lifts, ramps, landings and guards need a separate reviewed intent; this schema does not verify them',path='storeys')
    add('circulation',severity,'LIFE_SAFETY_CRITERIA_NOT_VERIFIED','Travel distance, exit capacity, occupancy, fire separation and accessibility need project-specific criteria',path='legal_constraints')
    if not project.get('structure_intent') or str(project.get('structure_intent')).lower()=='unverified':add('coordination','HIGH','STRUCTURE_INTENT_UNVERIFIED','Record a reviewed structural system; model dimensions do not establish structural adequacy',path='project.structure_intent')
    candidates=[{'name':field+'_'+str(value).replace('.','_'),'dimension':field,'value_mm':value,'source_paths':paths} for (field,value),paths in parameter_values.items() if len(paths)>1]
    if candidates:add('editability','MEDIUM','PARAMETER_MAP_RECOMMENDED','Repeated dimensions can use named parameters while semantic source IDs remain stable',path='storeys',evidence={'candidates':candidates})
    if model.get('unresolved'):add('editability','MEDIUM','UNRESOLVED_INPUT_REGISTER_ACTIVE','Carry unresolved evidence into every downstream design handoff',path='unresolved',evidence={'unresolved':model['unresolved']})
    add('site-massing','REVIEW','SURVEY_AND_JURISDICTION','Check survey, access, legal source currency and area definitions against authoritative project evidence')
    add('editability','INFO','SEMANTIC_IDS','Native generation uses new owned containers, stable semantic IDs and an operation receipt')
    routing=route_review_registry(model,registry)
    return {'ok':validation['ok'] and not any(x['severity']=='BLOCKER' for x in findings),'schema_version':'archjia-architect-review/1','domains':list(DOMAINS),'findings':findings,'parameter_candidates':candidates,'routing':routing,
        'blocker_count':sum(x['severity']=='BLOCKER' for x in findings),'screening_only':True,'validation':validation}


def _ring(poly):return [[float(x),float(y)] for x,y in list(poly.exterior.coords)[:-1]]


def _mapping(value,label):
    value=read(value) if isinstance(value,(str,Path)) else value
    if not isinstance(value,dict):raise ArchitectureError('INVALID_MAPPING',label+' must be an object')
    _finite(value,label)
    return value


def materialize(model,material_map=None):
    """Resolve optional palette entries without modifying the semantic input."""
    if material_map is None:return model
    palette=_mapping(material_map,'material map');result=copy.deepcopy(model)
    normalized=copy.deepcopy(result.get('materials',{}))
    if not isinstance(normalized,dict):raise ArchitectureError('MATERIAL_MAP','Model materials must be an object')
    for key,value in palette.items():
        if not isinstance(key,str) or not isinstance(value,dict):raise ArchitectureError('MATERIAL_MAP','Material entries must be keyed objects')
        color=value.get('hex',value.get('color'))
        if not isinstance(color,str) or not re.fullmatch('#[0-9a-fA-F]{6}',color):raise ArchitectureError('MATERIAL_COLOR','Expected #RRGGBB for '+key)
        normalized[key]={**value,'color':color}
    result['materials']=normalized
    for item in [x for s in result.get('storeys',[]) for x in s.get('advanced_geometry',[])]+result.get('advanced_geometry',[]):
        color=normalized.get(item.get('material'),normalized.get('default',{})).get('color')
        if color:item['color']=color
    return result


def route_review_registry(model,registry=None):
    storeys=[x for x in model.get('storeys',[]) if isinstance(x,dict)]
    counts={key:sum(len(s.get(key,[])) for s in storeys if isinstance(s.get(key,[]),list)) for key in COLLECTIONS}
    usages=[str(x.get('usage','')).lower() for s in storeys for x in s.get('spaces',[]) if isinstance(x,dict)]
    facts={'always':True,'site_context':bool(model.get('site')),'legal_context':bool(model.get('legal_constraints')),
        'multi_storey':len(storeys)>1,'spatial_program':counts['spaces']>0,'envelope_geometry':counts['walls']+counts['openings']>0,
        'circulation_context':len(storeys)>1 or any(x in ('circulation','corridor','stair','hall') for x in usages),
        'coordination_context':counts['columns']+counts['beams']>0 or any(any(y in x for y in ('wet','kitchen','bath','toilet','service')) for x in usages),
        'storey_count':len(storeys),'counts':counts,'space_usages':sorted(set(usages))}
    if registry is None:return {'facts':facts,'selected':list(DOMAINS),'custom_registry':False,'deterministic_guards_disabled':False}
    registry=_mapping(registry,'review registry');selected=[]
    if not isinstance(registry.get('skills'),list):raise ArchitectureError('REVIEW_REGISTRY','Registry requires a skills array')
    identifiers=set()
    for entry in registry['skills']:
        if not isinstance(entry,dict) or not isinstance(entry.get('id'),str) or not entry['id'] or entry['id'] in identifiers:raise ArchitectureError('REVIEW_REGISTRY','Each registry entry needs a unique ID')
        identifiers.add(entry['id']);activation=entry.get('activation',{})
        if not isinstance(activation,dict) or set(activation)-{'all','any','always'}:raise ArchitectureError('REVIEW_REGISTRY','Unsupported activation fields')
        required=activation.get('all',[]);alternatives=activation.get('any',[])
        if not all(isinstance(values,list) and all(isinstance(x,str) and x in facts for x in values) for values in (required,alternatives)):raise ArchitectureError('REVIEW_REGISTRY','Activation references unknown model facts')
        priority=entry.get('priority',100)
        if type(priority) is not int:raise ArchitectureError('REVIEW_REGISTRY','Priority must be an integer')
        active=bool(activation.get('always'))
        if required:active=all(bool(facts[x]) for x in required)
        active=active or any(bool(facts[x]) for x in alternatives)
        if active:selected.append({key:entry.get(key) for key in ('id','label','reference','guard_level')}|{'priority':priority,'activation_reasons':[x for x in required+alternatives if facts[x]] or ['always']})
    return {'facts':facts,'selected':sorted(selected,key=lambda x:(x['priority'],x['id'])),'custom_registry':True,'deterministic_guards_disabled':False,
        'scope':'Knowledge routing metadata; geometry validation and deterministic blocker guards always run.'}


def prisms(model):
    """Compile genuine wall voids as disjoint axis-aligned local cells."""
    report=validate_model(model)
    if not report['ok']:raise ArchitectureError('MODEL_INVALID',canonical(report['issues']))
    review=architect_review(model)
    if review['blocker_count']:raise ArchitectureError('ARCHITECT_REVIEW_BLOCKED',canonical([x for x in review['findings'] if x['severity']=='BLOCKER']))
    output=[]
    def add(sid,role,poly,z,h,material='default',parent_id=None):
        palette={'default':'#C9C9C9','rc':'#B6B6AD','gypsum':'#E4E0D5','wood':'#AE7953','glass':'#9CC8DF','living':'#E6CA83','bedroom':'#AACBAF','service':'#9FC2D9','circulation':'#C8BDDA'}
        materials=model.get('materials',{})
        entry=materials.get(material) if isinstance(materials,dict) else None
        color=entry.get('color',entry.get('hex')) if isinstance(entry,dict) else entry if isinstance(entry,str) else palette.get(material,palette['default'])
        if not isinstance(color,str) or not re.fullmatch('#[0-9a-fA-F]{6}',color):raise ArchitectureError('MATERIAL_COLOR','Expected #RRGGBB for '+str(material))
        output.append(dict(id=sid,source_id=parent_id or sid,role=role,storey_id=storey['id'],color=color,polygon=_ring(poly),
            holes=[[[float(x),float(y)] for x,y in list(r.coords)[:-1]] for r in poly.interiors],z_mm=z,height_mm=h,material=material))
    Polygon,_,_=geometry_api()
    for storey in model['storeys']:
        z=storey['z_mm']
        for key in ('spaces','slabs'):
            for item in storey.get(key,[]):
                height=item.get('height_mm',storey['height_mm']) if key=='spaces' else item['thickness_mm']
                # Spaces are shallow semantic room markers, not opaque competing building masses.
                height=5 if key=='spaces' else height
                offset=item.get('base_offset_mm',5 if key=='spaces' else 0)
                add(item['id'],key,polygon(item['polygon'],item['id'],item.get('holes')),z+offset,height,item.get('material',item.get('usage','default')))
                if key=='spaces' and item.get('color'):
                    if not isinstance(item['color'],str) or not re.fullmatch('#[0-9a-fA-F]{6}',item['color']):raise ArchitectureError('MATERIAL_COLOR','Invalid space color: '+item['id'])
                    output[-1]['color']=item['color']
        for item in storey.get('columns',[]):
            x,y=item['center'];w=item['width_mm']/2;d=item['depth_mm']/2
            add(item['id'],'columns',Polygon([(x-w,y-d),(x+w,y-d),(x+w,y+d),(x-w,y+d)]),z+item.get('base_offset_mm',0),item['height_mm'],item.get('material','default'))
        for item in storey.get('beams',[]):
            a,b,line,w=axis(item,item['id'],'width_mm')
            add(item['id'],'beams',line.buffer(w/2,cap_style='flat'),z+item.get('base_offset_mm',0),item['depth_mm'],item.get('material','default'))
        for item in storey.get('walls',[]):
            a,b,line,w=axis(item,item['id']);length=line.length;dx=(b[0]-a[0])/length;dy=(b[1]-a[1])/length
            holes=[o for o in storey.get('openings',[]) if o['host_wall_id']==item['id']]
            xs=sorted({0,length,*[v for o in holes for v in (o['offset_mm'],o['offset_mm']+o['width_mm'])]})
            ys=sorted({0,item['height_mm'],*[v for o in holes for v in (o.get('sill_mm',0),o.get('sill_mm',0)+o['height_mm'])]})
            counter=0
            for x1,x2 in zip(xs,xs[1:]):
                for y1,y2 in zip(ys,ys[1:]):
                    x=(x1+x2)/2;y=(y1+y2)/2
                    if any(o['offset_mm']<x<o['offset_mm']+o['width_mm'] and o.get('sill_mm',0)<y<o.get('sill_mm',0)+o['height_mm'] for o in holes):continue
                    pts=[[a[0]+dx*u-dy*v,a[1]+dy*u+dx*v] for u,v in ((x1,-w/2),(x2,-w/2),(x2,w/2),(x1,w/2))]
                    add(item['id']+'-part-'+str(counter),'walls',Polygon(pts),z+item.get('base_offset_mm',0)+y1,y2-y1,item.get('material','default'),item['id']);counter+=1
            for opening in holes:
                if opening['type']=='opening':continue
                half=5 if opening['type']=='window' else min(15,w/2)
                x1=opening['offset_mm'];x2=x1+opening['width_mm']
                pts=[[a[0]+dx*u-dy*v,a[1]+dy*u+dx*v] for u,v in ((x1,-half),(x2,-half),(x2,half),(x1,half))]
                add(opening['id'],opening['type'],Polygon(pts),z+item.get('base_offset_mm',0)+opening.get('sill_mm',0),opening['height_mm'],opening.get('material','glass' if opening['type']=='window' else 'wood'))
    return output


def _payload(model, geometry, receipt_path=None):
    return {'project_id':model['project']['id'],'source_sha256':digest(model),'prisms':geometry,'receipt_path':str(receipt_path) if receipt_path else None}


def blender_meshes(geometry):
    """Compile closed millimetre prisms to metre meshes, preserving inner rings."""
    from shapely.ops import triangulate
    from shapely.geometry.polygon import orient
    meshes=[]
    for item in geometry:
        poly=polygon(item['polygon'],item['id'],item['holes']);vertices=[];faces=[];lookup={}
        def index(x,y,z):
            key=(x/1000,y/1000,z/1000)
            if key not in lookup:lookup[key]=len(vertices);vertices.append(key)
            return lookup[key]
        z=item['z_mm'];top=z+item['height_mm']
        for triangle in triangulate(poly):
            if not poly.covers(triangle):continue
            xy=list(triangle.exterior.coords)[:-1]
            faces.append([index(x,y,z) for x,y in reversed(xy)]);faces.append([index(x,y,top) for x,y in xy])
        oriented=orient(poly,sign=1)
        for ring in [oriented.exterior,*oriented.interiors]:
            xy=list(ring.coords)
            for (x,y),(u,v) in zip(xy,xy[1:]):faces.append([index(x,y,z),index(u,v,z),index(u,v,top),index(x,y,top)])
        meshes.append(dict(id=item['id'],source_id=item['source_id'],role=item['role'],storey_id=item['storey_id'],material=item['material'],color=item['color'],vertices=vertices,faces=faces))
    return meshes


def generate_script(model,target,receipt_path=None,material_map=None):
    model=materialize(model,material_map)
    geometry=prisms(model)
    advanced=[x for s in model['storeys'] for x in s.get('advanced_geometry',[])]+model.get('advanced_geometry',[])
    if advanced and target!='rhino':raise ArchitectureError('ADVANCED_TARGET_UNSUPPORTED','Freeform profile/loft/pipe/revolve generation is supported by the Rhino target; no geometry was silently omitted')
    payload=base64.b64encode(canonical(_payload(model,geometry,receipt_path)).encode('utf-8')).decode('ascii')
    if target=='sketchup':
        return '''# Generated by ArchJIA
require 'json'
require 'base64'
data = JSON.parse(Base64.strict_decode64('''+repr(payload)+'''))
model = Sketchup.active_model
raise 'Close active edit context first' if model.active_path && !model.active_path.empty?
if data['receipt_path']
  raise 'This prepared job already completed; inspect its receipt' if File.exist?(data['receipt_path'])
  File.open(data['receipt_path'] + '.started', File::WRONLY | File::CREAT | File::EXCL, encoding: 'UTF-8') { |file| file.write(data.fetch('source_sha256')) }
end
model.start_operation('ArchJIA semantic architecture', true)
committed = false
begin
  root = model.entities.add_group
  root.name = 'ArchJIA ' + data.fetch('project_id')
  root.set_attribute('ArchJIA', 'source_sha256', data.fetch('source_sha256'))
  created = []
  storeys = {}
  materials = {}
  data.fetch('prisms').each do |part|
    storey = storeys[part.fetch('storey_id')]
    unless storey
      storey = root.entities.add_group
      storey.name = part.fetch('storey_id')
      storeys[part.fetch('storey_id')] = storey
    end
    group = storey.entities.add_group
    group.name = part.fetch('id')
    group.set_attribute('ArchJIA', 'source_id', part.fetch('source_id'))
    group.set_attribute('ArchJIA', 'role', part.fetch('role'))
    key = part.fetch('material') + part.fetch('color')
    unless materials[key]
      material = model.materials.add('ArchJIA-' + root.persistent_id.to_s + '-' + materials.length.to_s)
      material.color = part.fetch('color')
      material.alpha = 0.35 if part.fetch('role') == 'window'
      materials[key] = material
    end
    group.material = materials[key]
    make_points = lambda { |ring| ring.map { |x,y| Geom::Point3d.new(x / 25.4, y / 25.4, part.fetch('z_mm') / 25.4) } }
    face = group.entities.add_face(make_points.call(part.fetch('polygon')))
    raise 'Invalid polygon face' unless face && face.valid?
    face.reverse! if face.normal.z < 0
    part.fetch('holes').each do |ring|
      hole = group.entities.add_face(make_points.call(ring))
      raise 'Invalid slab hole' unless hole && hole.valid?
      hole.erase!
    end
    face = group.entities.grep(Sketchup::Face).find { |f| f.valid? && f.normal.z > 0 }
    raise 'Missing face after hole construction' unless face
    face.pushpull(part.fetch('height_mm') / 25.4)
    raise 'Generated prism is not manifold' unless group.manifold?
    created << {id:part.fetch('id'),source_id:part.fetch('source_id'),persistent_id:group.persistent_id,volume_mm3:group.volume * 25.4**3}
  end
  receipt = {ok:true,schema_version:'archjia-architecture-native/1',source_sha256:data.fetch('source_sha256'),process_id:Process.pid,path:model.path,parent_id:root.persistent_id,created:created}
  raise 'Native undo operation did not commit' unless model.commit_operation
  committed = true
  receipt[:committed] = true
  if data['receipt_path']
    File.open(data['receipt_path'], File::WRONLY | File::CREAT | File::EXCL, encoding: 'UTF-8') { |file| file.write(JSON.generate(receipt)) }
  end
  receipt
rescue Exception
  model.abort_operation unless committed
  raise
end
'''
    if target=='rhino':
        advanced_data=[{'geometry':x,'z_offset_mm':s['z_mm']} for s in model['storeys'] for x in s.get('advanced_geometry',[])]+[{'geometry':x,'z_offset_mm':0} for x in model.get('advanced_geometry',[])]
        payload=base64.b64encode(canonical(dict(_payload(model,geometry,receipt_path),advanced=advanced_data)).encode('utf-8')).decode('ascii')
        return '''# Generated by ArchJIA
import base64,json,os
import Rhino,System,System.Drawing
import scriptcontext as sc
data=json.loads(base64.b64decode('''+repr(payload)+''').decode('utf-8'))
doc=Rhino.RhinoDoc.ActiveDoc
if doc is None: raise RuntimeError('Active document required')
if data.get('receipt_path'):
    if os.path.exists(data['receipt_path']):raise RuntimeError('Prepared job already completed; inspect receipt')
    descriptor=os.open(data['receipt_path']+'.started',os.O_WRONLY|os.O_CREAT|os.O_EXCL)
    with os.fdopen(descriptor,'w') as output:output.write(data['source_sha256'])
factor=Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters,doc.ModelUnitSystem)
created=[]
materials={}
group=doc.Groups.Add('ArchJIA-'+data['project_id']+'-'+System.Guid.NewGuid().ToString('N'))
def add_brep(brep,item):
    if brep is None or not brep.IsValid:raise RuntimeError('Invalid generated Brep')
    if item.get('require_closed',True) and not brep.IsSolid:raise RuntimeError('Generated Brep is not closed')
    attrs=Rhino.DocObjects.ObjectAttributes();attrs.Name=item['id']
    attrs.SetUserString('ArchJIA.SourceID',item.get('source_id',item['id']));attrs.SetUserString('ArchJIA.SourceSHA256',data['source_sha256'])
    for key,value in [('ProjectId',data['project_id']),('SourceId',item.get('source_id',item['id'])),('Role',item.get('role','advanced_geometry')),('StoreyId',item.get('storey_id','')),('GeometryKind','brep')]:attrs.SetUserString('ArchJIA.'+key,str(value))
    material_key=item.get('material','default')+item.get('color','#C9C9C9')
    if material_key not in materials:
        color=item.get('color','#C9C9C9').lstrip('#')
        material=Rhino.DocObjects.Material();material.Name='ArchJIA-'+str(group)+'-'+str(len(materials))
        material.DiffuseColor=System.Drawing.Color.FromArgb(int(color[0:2],16),int(color[2:4],16),int(color[4:6],16))
        if item.get('role')=='window':material.Transparency=0.65
        materials[material_key]=doc.Materials.Add(material)
    attrs.MaterialIndex=materials[material_key];attrs.MaterialSource=Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject
    attrs.AddToGroup(group)
    identifier=doc.Objects.AddBrep(brep,attrs)
    if identifier==System.Guid.Empty:raise RuntimeError('Object insertion failed')
    created.append(str(identifier))
def curve(points,z,closed=False,interpolate=False):
    values=[Rhino.Geometry.Point3d(p[0]*factor,p[1]*factor,(p[2]+z)*factor) for p in points]
    if closed and values[0].DistanceTo(values[-1])>doc.ModelAbsoluteTolerance:values.append(values[0])
    if interpolate:return Rhino.Geometry.Curve.CreateInterpolatedCurve(values,3 if len(values)>=4 else 1)
    return Rhino.Geometry.PolylineCurve(values)
record=doc.BeginUndoRecord('ArchJIA semantic architecture')
try:
    for item in data['prisms']:
        loops=[]
        for ring in [item['polygon']]+item['holes']:
            points=[Rhino.Geometry.Point3d(p[0]*factor,p[1]*factor,item['z_mm']*factor) for p in ring]
            points.append(points[0]);loops.append(Rhino.Geometry.PolylineCurve(points))
        breps=Rhino.Geometry.Brep.CreatePlanarBreps(loops,doc.ModelAbsoluteTolerance)
        if not breps: raise RuntimeError('Planar Brep creation failed')
        face=breps[0].Faces[0]
        line=Rhino.Geometry.LineCurve(Rhino.Geometry.Point3d(0,0,0),Rhino.Geometry.Point3d(0,0,item['height_mm']*factor))
        brep=face.CreateExtrusion(line,True)
        add_brep(brep,item)
    for entry in data.get('advanced',[]):
        item=entry['geometry'];z=entry['z_offset_mm'];kind=item['kind'];generated=[]
        if kind=='profile_extrusion':
            profile=curve(item['profile'],z,item.get('closed_profile',True),item.get('interpolate',False))
            vector=Rhino.Geometry.Vector3d(*[x*factor for x in item['vector_mm']])
            surface=Rhino.Geometry.Surface.CreateExtrusion(profile,vector)
            if surface is None:raise RuntimeError('Profile extrusion failed')
            brep=surface.ToBrep()
            if item.get('cap',True):brep=brep.CapPlanarHoles(doc.ModelAbsoluteTolerance)
            generated=[brep]
        elif kind=='loft':
            sections=[curve(p,z,item.get('closed_profile',True),item.get('interpolate',False)) for p in item['sections']]
            generated=Rhino.Geometry.Brep.CreateFromLoft(sections,Rhino.Geometry.Point3d.Unset,Rhino.Geometry.Point3d.Unset,Rhino.Geometry.LoftType.Normal,item.get('closed_loft',False))
            if item.get('cap_planar_holes',True):generated=[b.CapPlanarHoles(doc.ModelAbsoluteTolerance) for b in generated]
        elif kind=='pipe':
            rail=curve(item['rail'],z,False,item.get('interpolate',True))
            caps={'flat':Rhino.Geometry.PipeCapMode.Flat,'round':Rhino.Geometry.PipeCapMode.Round,'none':getattr(Rhino.Geometry.PipeCapMode,'None')}
            generated=Rhino.Geometry.Brep.CreatePipe(rail,item['radius_mm']*factor,False,caps[item.get('cap','flat')],True,doc.ModelAbsoluteTolerance,doc.ModelAngleToleranceRadians)
        elif kind=='revolve':
            profile=curve(item['profile'],z,item.get('closed_profile',False),item.get('interpolate',False))
            points=[Rhino.Geometry.Point3d(p[0]*factor,p[1]*factor,(p[2]+z)*factor) for p in [item['axis_start'],item['axis_end']]]
            surface=Rhino.Geometry.RevSurface.Create(profile,Rhino.Geometry.Line(*points),item.get('start_angle_degrees',0)*System.Math.PI/180,item.get('end_angle_degrees',360)*System.Math.PI/180)
            if surface is None:raise RuntimeError('Revolve failed')
            generated=[Rhino.Geometry.Brep.CreateFromRevSurface(surface,item.get('cap_start',True),item.get('cap_end',True))]
        if not generated:raise RuntimeError('Advanced operation produced no geometry')
        for brep in generated:add_brep(brep,item)
    result={'ok':True,'schema_version':'archjia-architecture-native/1','source_sha256':data['source_sha256'],'created_ids':created,'path':doc.Path}
    if data.get('receipt_path'):
        descriptor=os.open(data['receipt_path'],os.O_WRONLY|os.O_CREAT|os.O_EXCL)
        with os.fdopen(descriptor,'w') as output:json.dump(result,output)
except BaseException:
    for identifier in created:doc.Objects.Delete(System.Guid(identifier),True)
    doc.Groups.Delete(group)
    raise
finally:
    if record:doc.EndUndoRecord(record)
doc.Views.Redraw()
ARCHJIA_RESULT=result
'''
    if target=='blender':
        meshes=blender_meshes(geometry)
        payload=base64.b64encode(canonical(dict(_payload(model,[],receipt_path),meshes=meshes)).encode()).decode()
        return '''# Generated by ArchJIA
import base64,json,bpy,os,math
data=json.loads(base64.b64decode('''+repr(payload)+''').decode('utf-8'))
scale=float(bpy.context.scene.unit_settings.scale_length)
if not math.isfinite(scale) or scale<=0:raise RuntimeError('Invalid active scene unit scale')
if data.get('receipt_path'):
    if os.path.exists(data['receipt_path']):raise RuntimeError('Prepared job already completed; inspect receipt')
    with open(data['receipt_path']+'.started','x',encoding='utf-8') as output:output.write(data['source_sha256'])
collection=bpy.data.collections.new('ArchJIA '+data['project_id'])
bpy.context.scene.collection.children.link(collection)
created=[]
materials={}
try:
    for part in data['meshes']:
        mesh=bpy.data.meshes.new(part['id'])
        obj=bpy.data.objects.new(part['id'],mesh);collection.objects.link(obj);created.append(obj.name)
        mesh.from_pydata([[v/scale for v in point] for point in part['vertices']],[],part['faces']);mesh.update()
        obj['ArchJIA.SourceID']=part['source_id'];obj['ArchJIA.SourceSHA256']=data['source_sha256']
        for key,value in [('ProjectId',data['project_id']),('SourceId',part['source_id']),('Role',part['role']),('StoreyId',part['storey_id']),('GeometryKind','closed_mesh')]:obj['ArchJIA.'+key]=str(value)
        key=(part['color'],part['role']=='window')
        if key not in materials:
            color=part['color'];alpha=0.35 if part['role']=='window' else 1.0
            mat=bpy.data.materials.new('ArchJIA '+part['material']);materials[key]=mat
            mat.diffuse_color=tuple(int(color[i:i+2],16)/255 for i in (1,3,5))+(alpha,)
            mat.use_nodes=True
            bsdf=mat.node_tree.nodes.get('Principled BSDF')
            if bsdf:
                bsdf.inputs['Base Color'].default_value=mat.diffuse_color
                bsdf.inputs['Alpha'].default_value=alpha
        mesh.materials.append(materials[key])
    result={'ok':True,'schema_version':'archjia-architecture-native/1','source_sha256':data['source_sha256'],'created_names':created,'collection':collection.name,'path':bpy.data.filepath,'scene_scale_length':scale,'source_units':'mm'}
    if data.get('receipt_path'):
        with open(data['receipt_path'],'x',encoding='utf-8') as output:json.dump(result,output)
except BaseException:
    for obj in list(collection.objects):
        mesh=obj.data;bpy.data.objects.remove(obj,do_unlink=True)
        if mesh.users==0:bpy.data.meshes.remove(mesh)
    bpy.data.collections.remove(collection)
    for mat in materials.values():
        if mat.users==0:bpy.data.materials.remove(mat)
    raise
ARCHJIA_RESULT=result
'''
    raise ArchitectureError('TARGET_UNSUPPORTED','Choose sketchup, rhino or blender')


def drawing_plan(model,layer_map=None):
    report=validate_model(model)
    if not report['ok']:raise ArchitectureError('MODEL_INVALID','Fix validation errors first')
    entities=[];styles={}
    mappings=_mapping(layer_map,'layer map') if layer_map is not None else {}
    supported={'site_boundary','site_road','legal_setback','external_wall','internal_wall','slab','door','window','opening','zone','column','beam','annotation'}
    if set(mappings)-supported:raise ArchitectureError('LAYER_MAP','Unsupported layer-map roles: '+', '.join(sorted(set(mappings)-supported)))
    def layer_name(role,storey='',usage=''):
        entry=mappings.get(role,{'pattern':'AJ-'+(storey+'-' if storey else '')+role.upper(),'aci':7})
        if not isinstance(entry,dict) or set(entry)-{'pattern','aci'} or not isinstance(entry.get('pattern'),str):raise ArchitectureError('LAYER_MAP','Layer entries require pattern and optional aci')
        color=entry.get('aci',7)
        if type(color) is not int or not 1<=color<=255:raise ArchitectureError('LAYER_MAP','ACI must be 1..255')
        try:name=entry['pattern'].format(storey=re.sub('[^A-Za-z0-9_-]','_',storey),usage=re.sub('[^A-Za-z0-9_-]','_',usage))
        except (KeyError,ValueError,IndexError):raise ArchitectureError('LAYER_MAP','Only {storey} and {usage} placeholders are supported')
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,79}',name):raise ArchitectureError('LAYER_MAP','Unsafe or excessive layer name')
        if name in styles and styles[name]['color']!=color:raise ArchitectureError('LAYER_MAP','Conflicting colors for '+name)
        styles[name]={'color':color};return name
    def poly_entity(identifier,points,layer,source_id=None,closed=True,role='geometry'):
        entities.append(dict(id='g-'+hashlib.sha256(identifier.encode()).hexdigest()[:32],type='polyline',points_mm=points,closed=closed,layer=layer,source_id=source_id or identifier,role=role))
    poly_entity('site-boundary',model['site']['boundary'],layer_name('site_boundary'))
    for index,road in enumerate(model['site'].get('roads',[])):
        if isinstance(road,dict) and isinstance(road.get('edge'),list) and len(road['edge'])>=2:poly_entity('site-road-'+str(index),[point(p,'site.roads.edge') for p in road['edge']],layer_name('site_road'),closed=False)
    setback=model.get('legal_constraints',{}).get('uniform_setback_mm')
    if setback is not None:
        inset=polygon(model['site']['boundary'],'site').buffer(-number(setback,'setback'),join_style='mitre')
        for index,part in enumerate([] if inset.is_empty else list(inset.geoms) if inset.geom_type=='MultiPolygon' else [inset]):poly_entity('site-setback-'+str(index),_ring(part),layer_name('legal_setback'))
    parts=prisms(model)
    for storey in model['storeys']:
        for collection in ('spaces','slabs'):
            for item in storey.get(collection,[]):
                layer=layer_name('zone' if collection=='spaces' else 'slab',storey['id'],item.get('usage',''))
                poly_entity(item['id'],item['polygon'],layer)
                for index,hole in enumerate(item.get('holes',[])):poly_entity(item['id']+'-hole-'+str(index),hole,layer,item['id'])
                if collection=='spaces':
                    shape=polygon(item['polygon'],item['id'],item.get('holes'));at=shape.representative_point()
                    entities.append(dict(id='label-'+hashlib.sha256(item['id'].encode()).hexdigest()[:32],type='text',position_mm=[at.x,at.y],text=item['name']+' '+str(round(shape.area/1e6,2))+' m2',height_mm=250,layer=layer_name('annotation',storey['id']),source_id=item['id']))
        cut=storey['z_mm']+min(1200,storey['height_mm']/2)
        for part in parts:
            if part['storey_id']!=storey['id'] or part['role'] in ('spaces','slabs'):continue
            if part['role']=='walls' and not part['z_mm']<=cut<part['z_mm']+part['height_mm']:continue
            role={'walls':'internal_wall','columns':'column','beams':'beam'}.get(part['role'],part['role'])
            if role=='internal_wall' and any(w['id']==part['source_id'] and w.get('type')=='external' for w in storey.get('walls',[])):role='external_wall'
            layer=layer_name(role,storey['id'])
            poly_entity(part['id'],part['polygon'],layer,part['source_id'],role=part['role'])
    return dict(schema_version='archjia-plan/1',units='mm',title=model['project']['title'],source={'kind':'manual','dimensions_confirmed':True},entities=entities,walls=[],rooms=[],layer_styles=styles,notes=['Model SHA256: '+digest(model),'Plan overlays storeys at world XY; select and separate storeys for a drawing sheet.','CAD linework is not a BIM or construction approval.'])


def _pdf_module():
    """Load only the pinned pypdf package, without adding an overlay to sys.path."""
    import importlib,importlib.util,sys
    try:return importlib.import_module('pypdf')
    except ModuleNotFoundError as error:
        if error.name!='pypdf':raise
    package=ROOT/'runtime/interop-site/pypdf/__init__.py'
    if not package.is_file():raise ArchitectureError('PDF_TEXT_DEPENDENCY_MISSING','Install the project interop dependency pypdf or provide extracted text')
    spec=importlib.util.spec_from_file_location('pypdf',package,submodule_search_locations=[str(package.parent)])
    module=importlib.util.module_from_spec(spec);sys.modules['pypdf']=module
    try:spec.loader.exec_module(module)
    except BaseException:
        for name in list(sys.modules):
            if name=='pypdf' or name.startswith('pypdf.'):sys.modules.pop(name,None)
        raise
    return module


def parse_requirements(path):
    path=Path(path)
    if path.stat().st_size>16*1024*1024:raise ArchitectureError('INPUT_TOO_LARGE','Requirements file exceeds 16 MiB')
    if path.suffix.lower()=='.docx':
        with zipfile.ZipFile(path) as archive:
            if archive.getinfo('word/document.xml').file_size>32*1024*1024:raise ArchitectureError('INPUT_TOO_LARGE','Expanded document exceeds limit')
            tree=ElementTree.fromstring(archive.read('word/document.xml'))
        text='\n'.join(x.text or '' for x in tree.iter() if x.tag.endswith('}t'))
    elif path.suffix.lower()=='.pdf':
        try:PdfReader=_pdf_module().PdfReader
        except ImportError as exc:raise ArchitectureError('PDF_TEXT_DEPENDENCY_MISSING','Provide extracted text or install the project PDF text dependency') from exc
        text='\n'.join(p.extract_text() or '' for p in PdfReader(path).pages)
    elif path.suffix.lower() in ('.txt','.md','.json','.yaml','.yml'):text=path.read_text(encoding='utf-8-sig')
    else:raise ArchitectureError('REQUIREMENTS_FORMAT_UNSUPPORTED','Use text, DOCX or text-based PDF')
    numeric=r'(\d+(?:\.\d+)?)'
    patterns={'site_area_m2':rf'(?:site\s*area|plot\s*area|用地面积|基地面积|敷地面[积積])\s*[:：]?\s*{numeric}',
        'target_floor_area_m2':rf'(?:(?:target\s*)?floor\s*area(?!\s*ratio)|(?:目标|计划)?(?:总建筑|建筑|延床)面[积積])\s*[:：]?\s*{numeric}',
        'storey_count':r'(?:floors?|storeys?|stories|层数|階数)\s*[:：]?\s*(\d+)',
        'height_mm':rf'(?:height_mm|建筑高度毫米)\s*[:：]?\s*{numeric}',
        'building_coverage_max_percent':rf'(?:building\s*coverage|\bBCR\b|建[蔽ぺ]率)\s*[:：]?\s*{numeric}',
        'floor_area_ratio_max_percent':rf'(?:floor\s*area\s*ratio|\bFAR\b|容积率|容積率)\s*[:：]?\s*{numeric}',
        'max_height_m':rf'(?:(?:max(?:imum)?\s*)?height|(?:最高|最大)?高度)\s*[:：]?\s*{numeric}\s*m\b',
        'road_width_m':rf'(?:road\s*width|道路幅(?:员|員)?)\s*[:：]?\s*{numeric}\s*m\b',
        'bedrooms':r'(?:卧室|寝室)\s*[:：]?\s*(\d+)',
        'parking_spaces':r'停车(?:位|台数)?\s*[:：]?\s*(\d+)'}
    extracted={key:float(match.group(1)) for key,pattern in patterns.items() if (match:=re.search(pattern,text,re.I))}
    for key,pattern in [('storey_count',r'(\d+)\s*层'),('bedrooms',r'(\d+)\s*bedrooms?'),('parking_spaces',r'(\d+)\s*parking')]:
        if key not in extracted and (match:=re.search(pattern,text,re.I)):extracted[key]=int(match.group(1))
    for field in ('storey_count','bedrooms','parking_spaces'):
        if field in extracted:extracted[field]=int(extracted[field])
    for source,target in [('max_height_m','max_height_mm'),('road_width_m','road_width_mm')]:
        if source in extracted:extracted[target]=extracted.pop(source)*1000
    structure=next((value for pattern,value in [(r'\bRC\b|reinforced\s+concrete','rc'),(r'木造|\bwood\b','wood'),(r'钢结构|\bsteel\b','steel')] if re.search(pattern,text,re.I)),None)
    use='detached_house' if re.search(r'住宅|\bhouse\b|\bresidential\b',text,re.I) else None
    return {'ok':True,'schema_version':'archjia-requirements-review/1','source_path':str(path.resolve()),'source_sha256':file_hash(path),
        'extracted_candidates':extracted,'requires_human_review':True,'raw_text':text,'automatic_model_inference':False,
        'project':{'source_file':str(path.resolve()),'mode':'preliminary','use':use,'structure_intent':structure,'floors':extracted.get('storey_count'),'site_area_m2_text_claim':extracted.get('site_area_m2'),'target_floor_area_m2':extracted.get('target_floor_area_m2')},
        'design_constraints':{key:extracted.get(key) for key in ('bedrooms','parking_spaces')},
        'legal_constraints':{**{key:extracted.get(key) for key in ('building_coverage_max_percent','floor_area_ratio_max_percent','max_height_mm','road_width_mm')},'sources':[],'constraint_source_ids':[]},
        'extraction':{'status':'UNVERIFIED_HEURISTIC','instruction':'Confirm every extracted candidate against source context; legal limits remain unverified.'},
        'warnings':['No site geometry, jurisdiction, legal limits or model dimensions are inferred from unlabeled numbers.']}


def prepare(model_path,output_root=None,targets=None,criteria=None,layer_map=None,material_map=None,style_catalog=None,registry=None):
    model_path=Path(model_path).resolve();model=materialize(read(model_path),material_map);validation=validate_model(model);review=architect_review(model,criteria,registry)
    styles=load_styles(style_catalog)
    folder=Path(output_root or ROOT/'jobs/architecture')/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:12])
    folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/'building_model.json',model);write_new(folder/'validation.json',validation);write_new(folder/'architect-review.json',review)
    targets=['sketchup'] if targets is None else targets
    if not isinstance(targets,list) or not targets or set(targets)-{'sketchup','rhino','blender'}:raise ArchitectureError('TARGET_UNSUPPORTED','Targets must list sketchup/rhino/blender')
    eligible=validation['ok'] and review['blocker_count']==0
    record={'ok':eligible,'schema_version':SCHEMA,'run_id':folder.name,'created_at':now(),'source_path':str(model_path),
        'source_sha256':file_hash(model_path),'semantic_sha256':digest(model),'output_dir':str(folder),'validation':validation,'review':review,
        'targets':targets,'host_executed':False,'status':'prepared' if eligible else 'validation_failed' if not validation['ok'] else 'architect_review_blocked','files':{},'target_results':{}}
    if eligible:
        from core import plans
        plan=drawing_plan(model,layer_map);write_new(folder/'plan.json',plan)
        write_new(folder/'preview.svg',plans.preview(plan));write_new(folder/'plan.dxf',plans.dxf(plan))
        for target in targets:
            try:
                extension='rb' if target=='sketchup' else 'py';script=folder/('model-'+target+'.'+extension)
                write_new(script,generate_script(model,target,folder/('native-'+target+'.json')))
                record['target_results'][target]={'state':'script_prepared','script_path':str(script),'sha256':file_hash(script),'host_executed':False}
            except ArchitectureError as exc:record['target_results'][target]={'state':'unsupported','code':exc.code,'error':str(exc),'host_executed':False};record['ok']=False;record['status']='partially_prepared'
        prompts={view:'Use the '+view+' source image as the fixed camera, framing, floor count, facade and opening reference. '+styles['styles'][styles['default_style']]['prompt']+'. Concept visualization only.' for view in ('current','front','right','top','axon')}
        write_new(folder/'view-prompts.json',{'schema_version':'archjia-view-prompts/1','source_sha256':digest(model),'views':prompts})
        if any(x is not None for x in (layer_map,material_map,style_catalog,registry)):
            write_new(folder/'overrides.json',{key:_mapping(value,key) for key,value in [('layer_map',layer_map),('material_map',material_map),('style_catalog',style_catalog),('registry',registry)] if value is not None})
    record['files']={p.name:file_hash(p) for p in folder.iterdir() if p.is_file()}
    write_new(folder/'run.json',record)
    return dict(record,run_path=str(folder/'run.json'))


def verify_run(run_path):
    path=Path(run_path);record=read(path)
    if record.get('schema_version')!=SCHEMA:raise ArchitectureError('RUN_SCHEMA','Expected an ArchJIA architecture run')
    failures=[]
    for name,h in record.get('files',{}).items():
        if Path(name).name!=name:raise ArchitectureError('RUN_PATH_ESCAPE','Artifact name must be a basename')
        p=path.parent/name
        if not p.is_file() or file_hash(p)!=h:failures.append(name)
    return {'ok':not failures,'run_path':str(path),'status':record.get('status'),'artifact_hash_failures':failures,'host_execution_proven':False,'record':record}


def _project_paths(manifest_path):
    path=Path(manifest_path).resolve();manifest=read(path)
    if not isinstance(manifest,dict) or manifest.get('schema_version')!='archjia-project/1':raise ArchitectureError('PROJECT_SCHEMA','Expected archjia-project/1')
    required={'schema_version','title','mode','model_path','requirements_path','output_path','targets'}
    if set(manifest)!=required:raise ArchitectureError('PROJECT_FIELDS','Project manifest has missing or unsupported fields')
    if not isinstance(manifest['title'],str) or not manifest['title'].strip() or manifest['mode'] not in ('concept','preliminary','construction_assistance'):raise ArchitectureError('PROJECT_METADATA','Set a title and supported review mode')
    if not isinstance(manifest['targets'],list) or not manifest['targets'] or any(x not in ('sketchup','rhino','blender') for x in manifest['targets']) or len(set(manifest['targets']))!=len(manifest['targets']):raise ArchitectureError('PROJECT_TARGETS','Targets must be unique supported hosts')
    root=path.parent;paths={}
    for key in ('model_path','requirements_path','output_path'):
        value=manifest[key]
        if not isinstance(value,str) or not value or Path(value).is_absolute():raise ArchitectureError('PROJECT_PATH','Project paths must be relative to their manifest')
        target=(root/value).resolve()
        if not target.is_relative_to(root) or target==root:raise ArchitectureError('PROJECT_PATH_ESCAPE','Project references must remain inside the project')
        paths[key]=target
    return path,manifest,paths


def project_init(directory,title,mode='preliminary',model_path=None,targets=None):
    """Create a new portable project. An empty template never fabricates dimensions."""
    if not isinstance(title,str) or not title.strip() or mode not in ('concept','preliminary','construction_assistance'):raise ArchitectureError('PROJECT_METADATA','Set a title and supported review mode')
    targets=targets or ['sketchup']
    if not isinstance(targets,list) or any(x not in ('sketchup','rhino','blender') for x in targets) or not targets or len(set(targets))!=len(targets):raise ArchitectureError('PROJECT_TARGETS','Set unique supported hosts')
    root=Path(directory).resolve()
    if root.exists():raise ArchitectureError('PROJECT_EXISTS','Use a new directory; existing project data was preserved')
    model=read(model_path) if model_path else {'schema_version':'1.0','units':'mm',
        'project':{'id':'project-'+uuid.uuid4().hex[:12],'title':title,'mode':mode,'use':'unreviewed'},
        'site':{'boundary':[]},'storeys':[],'unresolved':['Enter reviewed site geometry, dimensions, building program and jurisdiction before generation.']}
    if not isinstance(model,dict) or model.get('project',{}).get('mode')!=mode:raise ArchitectureError('PROJECT_MODE','Supplied building model mode must match the project mode')
    root.mkdir(parents=True,exist_ok=False)
    write_new(root/'model/building_model.json',model)
    write_new(root/'requirements.txt','# Add the reviewed architectural program and its sources here.\n')
    manifest={'schema_version':'archjia-project/1','title':title.strip(),'mode':mode,'model_path':'model/building_model.json',
        'requirements_path':'requirements.txt','output_path':'outputs/runs','targets':targets}
    write_new(root/'archjia.project.json',manifest)
    return {'ok':True,'manifest_path':str(root/'archjia.project.json'),'model_ready':validate_model(model)['ok'],'host_executed':False,
        'note':'The blank template deliberately has no site or model dimensions.' if not model_path else 'The supplied model was copied; its source was preserved.'}


def project_check(manifest_path):
    path,manifest,paths=_project_paths(manifest_path)
    missing=[key for key in ('model_path','requirements_path') if not paths[key].is_file()]
    model=read(paths['model_path']) if paths['model_path'].is_file() else None
    validation=validate_model(model) if model is not None else None
    mode_matches=isinstance(model,dict) and model.get('project',{}).get('mode')==manifest['mode']
    return {'ok':not missing and bool(validation and validation['ok']) and mode_matches,'manifest_path':str(path),
        'schema_version':manifest['schema_version'],'missing_inputs':missing,'model_mode_matches_project':mode_matches,'model_validation':validation,
        'host_executed':False,'source_hashes':{key:file_hash(paths[key]) for key in ('model_path','requirements_path') if paths[key].is_file()}}


def project_run(manifest_path,stage='build',plan=False):
    path,manifest,paths=_project_paths(manifest_path)
    if stage not in ('parse','validate','build'):raise ArchitectureError('PROJECT_STAGE','Expected parse/validate/build')
    if plan:return {'ok':True,'plan_only':True,'stage':stage,'project':str(path),'output_root':str(paths['output_path']),
        'targets':manifest['targets'],'host_execution_planned':False,'note':'Build prepares reviewed scripts; native execution remains a separate document-bound action.'}
    required=('requirements_path',) if stage=='parse' else ('model_path','requirements_path')
    if any(not paths[key].is_file() for key in required):raise ArchitectureError('PROJECT_INPUT_MISSING','Project inputs must exist before running')
    folder=paths['output_path']/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:12]);folder.mkdir(parents=True,exist_ok=False)
    write_new(folder/'project.json',manifest)
    requirements=parse_requirements(paths['requirements_path']);write_new(folder/'parsed-requirements.json',requirements)
    record={'schema_version':'archjia-project-run/1','stage':stage,'created_at':now(),'project_manifest_sha256':file_hash(path),
        'host_executed':False,'ok':True,'status':'requirements_parsed','input_hashes':{'requirements':file_hash(paths['requirements_path'])},'files':{}}
    if stage!='parse':
        model=read(paths['model_path']);record['input_hashes']['model']=file_hash(paths['model_path'])
        if model.get('project',{}).get('mode')!=manifest['mode']:raise ArchitectureError('PROJECT_MODE','Building model mode differs from project mode')
        if stage=='validate':
            validation=validate_model(model);review=architect_review(model)
            write_new(folder/'validation.json',validation);write_new(folder/'architect-review.json',review)
            record.update(ok=validation['ok'] and review['blocker_count']==0,status='validated' if validation['ok'] and review['blocker_count']==0 else 'blocked')
        else:
            prepared=prepare(paths['model_path'],folder/'architecture',manifest['targets'])
            record.update(ok=prepared['ok'],status=prepared['status'],architecture_run=str(Path(prepared['run_path']).relative_to(folder)))
    write_new(folder/'events.log','Stage '+stage+' completed: '+record['status']+'. No host execution was submitted.\n')
    record['files']={p.relative_to(folder).as_posix():file_hash(p) for p in folder.rglob('*') if p.is_file()}
    write_new(folder/'project-run.json',record)
    pointer=path.parent/'archjia.status.json';temporary=pointer.with_name('.archjia-status-'+uuid.uuid4().hex+'.json')
    write_new(temporary,{'schema_version':'archjia-project-status/1','run_path':str((folder/'project-run.json').relative_to(path.parent)),
        'run_sha256':file_hash(folder/'project-run.json')});temporary.replace(pointer)
    return dict(record,run_path=str(folder/'project-run.json'))


def project_status(manifest_path):
    path,manifest,paths=_project_paths(manifest_path);pointer=path.parent/'archjia.status.json'
    if not pointer.is_file():return {'ok':True,'status':'not_run','host_execution_proven':False}
    latest=read(pointer)
    if latest.get('schema_version')!='archjia-project-status/1' or not isinstance(latest.get('run_path'),str):raise ArchitectureError('PROJECT_STATUS','Invalid status pointer')
    run=(path.parent/latest['run_path']).resolve()
    if not run.is_relative_to(paths['output_path']):raise ArchitectureError('PROJECT_PATH_ESCAPE','Status pointer leaves project outputs')
    if not run.is_file() or file_hash(run)!=latest.get('run_sha256'):return {'ok':False,'status':'run_hash_mismatch','host_execution_proven':False}
    record=read(run)
    if record.get('schema_version')!='archjia-project-run/1':raise ArchitectureError('PROJECT_RUN','Unexpected run schema')
    failures=[]
    for name,expected in record.get('files',{}).items():
        artifact=(run.parent/name).resolve()
        if Path(name).is_absolute() or not artifact.is_relative_to(run.parent):raise ArchitectureError('PROJECT_PATH_ESCAPE','Run artifact leaves its directory')
        if not artifact.is_file() or file_hash(artifact)!=expected:failures.append(name)
    return {'ok':not failures,'status':record['status'],'stage':record['stage'],'run_path':str(run),'artifact_hash_failures':failures,
        'run_success':record['ok'],'host_execution_proven':False}


def compare(baseline_run,candidate_run,objectives):
    a=verify_run(baseline_run);b=verify_run(candidate_run)
    if not a['ok'] or not b['ok']:raise ArchitectureError('RUN_TAMPERED','Verify run artifacts before comparing')
    objectives=read(objectives) if isinstance(objectives,(str,Path)) else objectives
    if not isinstance(objectives,dict) or not isinstance(objectives.get('objectives'),list):raise ArchitectureError('OBJECTIVES_REQUIRED','Supply an objectives array')
    for flag in ('require_no_validation_errors','require_no_failed_checks','require_verified_legal_checks'):
        if flag in objectives and type(objectives[flag]) is not bool:raise ArchitectureError('OBJECTIVE_GATE','Gate options must be booleans')
    def gate(record):
        validation=record['validation'];reasons=[]
        if objectives.get('require_no_validation_errors',True) and not validation.get('ok'):reasons.append('Validation errors remain')
        if objectives.get('require_no_failed_checks',True):
            reasons.extend('Failed check: '+str(x.get('name')) for x in validation.get('checks',[]) if x.get('status')=='FAIL')
        if objectives.get('require_verified_legal_checks',False):
            reasons.extend('Unverified check: '+str(x.get('name')) for x in validation.get('checks',[]) if x.get('status') in ('UNVERIFIED','INSUFFICIENT_GEOMETRY'))
        if record.get('review',{}).get('blocker_count',0):reasons.append('Deterministic architectural blockers remain')
        return {'passed':not reasons,'reasons':reasons}
    baseline_gate=gate(a['record']);candidate_gate=gate(b['record']);rows=[];score=0.0
    for objective in objectives.get('objectives',[]):
        if not isinstance(objective,dict):raise ArchitectureError('OBJECTIVE_SCHEMA','Each objective must be an object')
        metric=objective.get('metric');left=a['record']['validation']['metrics'].get(metric);right=b['record']['validation']['metrics'].get(metric)
        if type(left) not in (int,float) or type(right) not in (int,float):
            rows.append({'id':objective.get('id'),'metric':metric,'baseline':left,'candidate':right,'status':'UNAVAILABLE','weighted_improvement':0.0});continue
        weight=number(objective.get('weight',1),'weight');direction=objective.get('direction');scale=max(abs(left),abs(right),1.0)
        if direction=='minimize':delta=left-right
        elif direction=='maximize':delta=right-left
        elif direction=='target':
            target=number(objective.get('target'),'target');delta=abs(left-target)-abs(right-target);scale=max(scale,abs(target))
        else:raise ArchitectureError('OBJECTIVE_DIRECTION','Expected minimize/maximize/target')
        normalized=delta/scale;score+=normalized*weight
        rows.append({'id':objective.get('id'),'metric':metric,'direction':direction,'target':objective.get('target'),'baseline':left,'candidate':right,
            'improvement':delta,'raw_improvement':round(delta,6),'normalized_improvement':round(normalized,6),'weight':weight,'weighted_improvement':round(normalized*weight,6),
            'normalized_weighted_improvement':normalized*weight,'status':'IMPROVED' if delta>0 else 'WORSE' if delta<0 else 'UNCHANGED'})
    if not rows:raise ArchitectureError('OBJECTIVES_REQUIRED','At least one objective required')
    selected='candidate' if candidate_gate['passed'] and (not baseline_gate['passed'] or score>0) else 'baseline'
    return {'ok':True,'candidate_eligible':candidate_gate['passed'],'weighted_improvement':score,'candidate_better_on_supplied_metrics':candidate_gate['passed'] and score>0,
        'baseline_gate':baseline_gate,'candidate_gate':candidate_gate,'selected_quantitative_candidate':selected,'candidate_score':round(score,6),
        'human_review_objectives':objectives.get('human_review_objectives',[]),'objectives':rows,'automatic_design_generated':False,'human_design_review_required':True}


def load_styles(catalog=None):
    if catalog is None:return {'default_style':'photorealistic-daylight','styles':{k:{'id':k,'prompt':v,'aliases':list(STYLE_ALIASES[k])} for k,v in STYLES.items()}}
    data=_mapping(catalog,'style catalog');items=data.get('styles')
    if not isinstance(items,list) or not items:raise ArchitectureError('STYLE_CATALOG','Style catalog requires a nonempty styles array')
    styles={};aliases=set()
    for item in items:
        if not isinstance(item,dict) or not isinstance(item.get('id'),str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]{0,79}',item['id']) or item['id'] in styles:raise ArchitectureError('STYLE_CATALOG','Style IDs must be unique bounded identifiers')
        if not isinstance(item.get('prompt'),str) or not item['prompt'].strip():raise ArchitectureError('STYLE_CATALOG','Each style requires a prompt')
        values=item.get('aliases',[])
        if not isinstance(values,list) or any(not isinstance(x,str) or not x.strip() for x in values):raise ArchitectureError('STYLE_CATALOG','Aliases must be nonempty strings')
        for alias in [item['id'],*values]:
            value=alias.casefold().strip()
            if value in aliases:raise ArchitectureError('STYLE_CATALOG','Duplicate style ID or alias')
            aliases.add(value)
        styles[item['id']]=copy.deepcopy(item)
    default=data.get('default_style',next(iter(styles)))
    if default not in styles:raise ArchitectureError('STYLE_CATALOG','Default style is missing')
    return dict(data,styles=styles,default_style=default)


def render_prepare(source_image,view='current',style=None,model_path=None,custom_style=None,provider='auto',style_catalog=None):
    source=Path(source_image).resolve()
    if view not in ('current','front','right','top','axon'):raise ArchitectureError('RENDER_VIEW','Unsupported view')
    if source.suffix.lower() not in ('.png','.jpg','.jpeg','.webp') or not source.is_file():raise ArchitectureError('RENDER_IMAGE','Provide an existing PNG/JPEG/WebP')
    requested_style=style
    catalog=load_styles(style_catalog)
    if style is None:style=catalog['default_style']
    if not isinstance(style,str):raise ArchitectureError('RENDER_STYLE','Style must be text')
    style=style.strip().casefold()
    style=next((key for key,item in catalog['styles'].items() if style==key.casefold() or style in [x.casefold().strip() for x in item.get('aliases',[])]),style)
    if style=='custom':
        if not isinstance(custom_style,str) or not custom_style.strip():raise ArchitectureError('RENDER_STYLE','Custom style text required')
        description=custom_style.strip()
    elif style in catalog['styles']:description=catalog['styles'][style]['prompt']
    else:raise ArchitectureError('RENDER_STYLE','Unknown style')
    prompt='Maintain the exact camera, crop, building envelope, floor count, structural silhouette and openings from the reference. Visual direction: '+description+'. Change only visual treatment unless the user asks for geometry changes. Concept visualization; no compliance or constructability claim.'
    return {'ok':True,'schema_version':'archjia-render-prepare/1','status':'prepared_only','created_at':now(),'source_image':{'path':str(source),'sha256':file_hash(source)},
        'view':view,'style':style,'requested_style':requested_style,'prompt':prompt,'provider':provider,'submitted':False,'rendered':False,
        'negative_prompt':catalog.get('base_negative_prompt',''),'provider_hint':catalog['styles'].get(style,{}).get('provider_hint'),
        'building_model':{'path':str(Path(model_path).resolve()),'sha256':file_hash(model_path)} if model_path else None,
        'geometry_lock':['camera','crop','envelope','floor_count','openings'],'human_image_comparison_required':True}


def tools():
    text={'type':'string','minLength':1}
    def tool(name,description,properties,required):return {'name':name,'description':description,'inputSchema':{'type':'object','additionalProperties':False,'properties':properties,'required':required},'annotations':{'readOnlyHint':True,'destructiveHint':False,'openWorldHint':False}}
    return [
        tool('archjia_building_validate','Validate building_model 1.0 geometry, IDs, spaces, wall openings and screening metrics; no host mutation or legal certification.',{'model_path':text},['model_path']),
        tool('archjia_architect_review','Run six architectural screening domains against semantic building data; authoritative design review remains necessary.',{'model_path':text,'criteria_path':text,'registry_path':text},['model_path']),
        tool('archjia_architecture_prepare','Create a new tracked validation, six-domain review, DXF/SVG, inspected native scripts and view prompts. Host execution is separate.',{'model_path':text,'output_root':text,'targets':{'type':'array','minItems':1,'uniqueItems':True,'items':{'enum':['sketchup','rhino','blender']}},'criteria_path':text,'layer_map':text,'material_map':text,'style_catalog':text,'registry':text},['model_path']),
        tool('archjia_design_compare','Compare hash-verified architecture runs against explicit weighted numerical objectives; does not generate alternatives.',{'baseline_run':text,'candidate_run':text,'objectives_path':text},['baseline_run','candidate_run','objectives_path']),
        tool('archjia_render_prepare','Prepare a traceable image-edit job and geometry-lock prompt without submitting to an image provider.',{'source_image':text,'view':{'enum':['current','front','right','top','axon']},'style':text,'model_path':text,'custom_style':text,'provider':text,'style_catalog':text},['source_image']),
        tool('archjia_requirements_parse','Extract reviewable requirements candidates from text/DOCX/text-PDF; never treats extraction as approved geometry.',{'input_path':text},['input_path']),
        tool('archjia_architecture_run_status','Verify saved run artifact hashes; does not infer host execution from prepared scripts.',{'run_path':text},['run_path'])]


def call(name,params,context):
    try:
        if name=='archjia_building_validate':return validate_model(read(params['model_path']))
        if name=='archjia_architect_review':return architect_review(read(params['model_path']),read(params['criteria_path']) if params.get('criteria_path') else None,params.get('registry_path'))
        if name=='archjia_architecture_prepare':return prepare(params['model_path'],params.get('output_root',Path(context['root'])/'jobs/architecture'),params.get('targets'),read(params['criteria_path']) if params.get('criteria_path') else None,**{k:params[k] for k in ('layer_map','material_map','style_catalog','registry') if k in params})
        if name=='archjia_design_compare':return compare(params['baseline_run'],params['candidate_run'],params['objectives_path'])
        if name=='archjia_render_prepare':return render_prepare(**params)
        if name=='archjia_requirements_parse':return parse_requirements(params['input_path'])
        if name=='archjia_architecture_run_status':return verify_run(params['run_path'])
        raise ArchitectureError('UNKNOWN_TOOL',str(name))
    except Exception as exc:return {'ok':False,'code':getattr(exc,'code','ARCHITECTURE_ERROR'),'error':str(exc)}
