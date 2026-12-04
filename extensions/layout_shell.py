"""Concept wall shells with real voids, exported as editable semantic boxes."""
from __future__ import annotations
import json,math,uuid
from pathlib import Path
from extensions import layout,model_sync
NAME='archjia_layout_build_shell'
EPS=1e-4
def number(value,label,low,high):
    if type(value) not in (int,float) or not math.isfinite(value) or not low<=value<=high:raise ValueError(label+' outside supported range')
    return float(value)
def build(request,candidate,params):
    request=layout.validate_request(request)
    if not isinstance(candidate,dict) or not isinstance(candidate.get('rooms'),list) or not isinstance(candidate.get('corridor'),dict):raise ValueError('Invalid selected candidate structure')
    for rect in candidate['rooms']+[candidate['corridor']]:
        if not isinstance(rect,dict) or any(type(rect.get(k)) not in (int,float) or not math.isfinite(rect[k]) for k in ('x_mm','y_mm','width_mm','depth_mm')):raise ValueError('Candidate coordinates must be finite numbers')
    if not math.isfinite(request['width_mm']*request['depth_mm']):raise ValueError('Plate area exceeds finite supported geometry')
    if not layout.validate_candidate(request,candidate):raise ValueError('Selected candidate violates its layout constraints')
    if candidate.get('orientation') not in ('vertical','horizontal'):raise ValueError('Unsupported corridor orientation')
    corridor=candidate['corridor'];vertical=candidate['orientation']=='vertical'
    if corridor.get('id')!='archjia-corridor':raise ValueError('Selected corridor has an invalid identity')
    if vertical:
        if abs(corridor['y_mm'])>EPS or abs(corridor['depth_mm']-request['depth_mm'])>EPS or abs(corridor['width_mm']-request['corridor_width_mm'])>EPS:raise ValueError('Vertical corridor must span the full plate depth')
        for room in candidate['rooms']:
            left=abs(room['x_mm'])<EPS and abs(room['width_mm']-corridor['x_mm'])<EPS
            right=abs(room['x_mm']-corridor['x_mm']-corridor['width_mm'])<EPS and abs(room['x_mm']+room['width_mm']-request['width_mm'])<EPS
            if not (left or right):raise ValueError('Room must span its side strip and touch the corridor')
    else:
        if abs(corridor['x_mm'])>EPS or abs(corridor['width_mm']-request['width_mm'])>EPS or abs(corridor['depth_mm']-request['corridor_width_mm'])>EPS:raise ValueError('Horizontal corridor must span the full plate width')
        for room in candidate['rooms']:
            below=abs(room['y_mm'])<EPS and abs(room['depth_mm']-corridor['y_mm'])<EPS
            above=abs(room['y_mm']-corridor['y_mm']-corridor['depth_mm'])<EPS and abs(room['y_mm']+room['depth_mm']-request['depth_mm'])<EPS
            if not (below or above):raise ValueError('Room must span its side strip and touch the corridor')
    thickness=number(params.get('wall_thickness_mm',200),'wall_thickness_mm',80,500)
    height=number(params.get('wall_height_mm',request['room_height_mm']),'wall_height_mm',2300,6000)
    dw=number(params.get('door_width_mm',900),'door_width_mm',600,1600)
    ww=number(params.get('window_width_mm',1200),'window_width_mm',400,3000)
    if any(r['width_mm']<=thickness or r['depth_mm']<=thickness for r in candidate['rooms']):raise ValueError('Wall thickness leaves a nonpositive clear room dimension')
    if request['corridor_width_mm']-thickness<dw+100:raise ValueError('Corridor clear width must fit the entrance plus 100mm margin')
    rectangles=candidate['rooms']+[candidate['corridor']];lines={}
    for rect in rectangles:
        x,y,w,d=(rect[k] for k in ('x_mm','y_mm','width_mm','depth_mm'))
        for axis,fixed,a,z in [('H',y,x,x+w),('H',y+d,x,x+w),('V',x,y,y+d),('V',x+w,y,y+d)]:
            key=(axis,round(fixed,5));lines.setdefault(key,[]).append((a,z,rect['id']))
    walls=[];openings=[];elements=[];x0,y0,z0=request['origin_mm']
    mid=candidate['model_id']+'-shell'
    # Stable IDs derive from segment geometry, independent of display ordering.
    import hashlib
    def add(identifier,label,axis,fixed,a,b,base,top):
        if b-a<EPS or top-base<EPS:return
        if axis=='H':origin=[x0+a,y0+fixed-thickness/2,z0+base];size=[b-a,thickness,top-base]
        else:origin=[x0+fixed-thickness/2,y0+a,z0+base];size=[thickness,b-a,top-base]
        elements.append(dict(source_id=identifier,kind='box',name=label,origin_mm=origin,size_mm=size))
    for (axis,fixed),spans in sorted(lines.items()):
        cuts=sorted(set(round(v,5) for a,b,_ in spans for v in (a,b)))
        for a,b in zip(cuts,cuts[1:]):
            if b-a<EPS:continue
            owners=sorted({owner for lo,hi,owner in spans if lo-EPS<(a+b)/2<hi+EPS})
            if not owners:continue
            identifier='wall-'+hashlib.sha256(json.dumps([axis,fixed,a,b]).encode()).hexdigest()[:16]
            opening=None;corr='archjia-corridor'
            if corr in owners and len(owners)==2:
                opening=dict(kind='door',room_id=next(o for o in owners if o!=corr),width_mm=dw,sill_mm=0,height_mm=2100)
            elif len(owners)==1:
                owner=owners[0]
                if owner==corr and ((candidate['orientation']=='vertical' and axis=='H' and abs(fixed)<EPS) or (candidate['orientation']=='horizontal' and axis=='V' and abs(fixed)<EPS)):
                    opening=dict(kind='entrance',room_id=corr,width_mm=dw,sill_mm=0,height_mm=2100)
                elif owner!=corr and ((candidate['orientation']=='vertical' and axis=='V' and (abs(fixed)<EPS or abs(fixed-request['width_mm'])<EPS)) or (candidate['orientation']=='horizontal' and axis=='H' and (abs(fixed)<EPS or abs(fixed-request['depth_mm'])<EPS))):
                    opening=dict(kind='window',room_id=owner,width_mm=ww,sill_mm=900,height_mm=min(1200,height-1100))
            parts=[]
            if opening:
                if opening['width_mm']+thickness+100>b-a+EPS:raise ValueError('Wall segment too short for '+opening['kind']+' at '+identifier)
                start=(a+b-opening['width_mm'])/2;end=start+opening['width_mm'];bottom=opening['sill_mm'];top=bottom+opening['height_mm']
                if top>=height:raise ValueError('Opening requires a lintel below wall top')
                opening.update(id='opening-'+identifier[5:],wall_id=identifier,axis=axis,fixed_mm=fixed,start_mm=start,end_mm=end)
                openings.append(opening)
                parts=[('left',a,start,0,height),('right',end,b,0,height),('sill',start,end,0,bottom),('head',start,end,top,height)]
            else:parts=[('solid',a,b,0,height)]
            for suffix,start,end,base,top in parts:add(identifier+'-'+suffix,'概念墙段 '+identifier,axis,fixed,start,end,base,top)
            walls.append(dict(id=identifier,axis=axis,fixed_mm=fixed,start_mm=a,end_mm=b,height_mm=height,thickness_mm=thickness,owners=owners,opening_id=opening['id'] if opening else None))
    room_doors={o['room_id'] for o in openings if o['kind']=='door'}
    if room_doors!={r['id'] for r in candidate['rooms']}:raise ValueError('Each room requires a corridor door')
    if sum(o['kind']=='entrance' for o in openings)!=1:raise ValueError('The straight corridor requires exactly one exterior entrance')
    elements.append(dict(source_id='shell-slab',kind='box',name='概念楼板',origin_mm=[x0-thickness/2,y0-thickness/2,z0-150],size_mm=[request['width_mm']+thickness,request['depth_mm']+thickness,150]))
    source=model_sync.validate_source(dict(schema_version='archjia-boxes/1',model_id=mid,units='mm',elements=elements,provenance={'generator':'ArchJIA layout shell v1','classification':'concept'}))
    metrics=[];warnings=[]
    for room in candidate['rooms']:
        width=room['width_mm']-thickness;depth=room['depth_mm']-thickness
        constraint=next(r for r in request['rooms'] if r['id']==room['id'])
        area=width*depth/1e6;violations=[]
        if width<constraint['min_width_mm']-EPS:violations.append('min_width_mm')
        if depth<constraint['min_depth_mm']-EPS:violations.append('min_depth_mm')
        if area<constraint['min_area_m2']-EPS:violations.append('min_area_m2')
        metrics.append(dict(room_id=room['id'],name=room['name'],clear_width_mm=width,clear_depth_mm=depth,clear_area_m2=area,violated_clear_constraints=violations))
        if violations:warnings.append(dict(room_id=room['id'],code='CLEAR_SIZE_REQUIRES_REVISION',constraints=violations))
    return dict(ok=True,status='CONCEPT_SHELL_EXPORTED',source=source,walls=walls,openings=openings,room_clear_metrics=metrics,clear_constraints_satisfied=not warnings,warnings=warnings,
        coordinate_frame={'opening_coordinates':'local to request origin; source box coordinates are world mm','origin_mm':list(request['origin_mm'])},
        dimensions={'reference':'layout rectangle is the perimeter wall centreline, not the outside finished face',
                    'layout_width_mm':request['width_mm'],'layout_depth_mm':request['depth_mm'],
                    'shell_outer_width_mm':request['width_mm']+thickness,'shell_outer_depth_mm':request['depth_mm']+thickness,
                    'corridor_clear_width_mm':request['corridor_width_mm']-thickness},
        limitations=['Room solver constraints describe partition cells; wall thickness reduces clear dimensions as reported.',
        'Perimeter walls are centred on the layout boundary, so actual shell outer dimensions increase by one wall thickness.',
        'Wall IDs are stable for identical segment geometry and height/thickness edits; changing partition coordinates can create new IDs and delete old ones.',
        'Wall segments remain separate editable solids; intersections at junctions are not Boolean-unioned and volumes must not be summed for quantities.',
        'Openings are real gaps with sill/lintel segments; no door leaves, glazing, structural lintel design, MEP or code approval is inferred.'])
def tools():
    return [dict(name=NAME,description='Export a selected rectangular layout as concept native wall segments, slab and real door/window voids. Reports clear room dimensions after wall thickness. Does not modify a host.',inputSchema={'type':'object','additionalProperties':False,'required':['layout_result_path','candidate_id'],'properties':{'layout_result_path':{'type':'string'},'candidate_id':{'type':'integer','minimum':1,'maximum':20},**{k:{'type':'number'} for k in ('wall_thickness_mm','wall_height_mm','door_width_mm','window_width_mm')}}},annotations={'readOnlyHint':True,'openWorldHint':False})]
def call(name,params,context):
    try:
        if name!=NAME:raise ValueError('Unknown shell tool')
        if type(params.get('candidate_id')) is not int or not 1<=params['candidate_id']<=20:raise ValueError('candidate_id must be an integer from 1 to 20')
        path=Path(params['layout_result_path'])
        if not path.is_absolute() or path.suffix.lower()!='.json':raise ValueError('Expected an absolute layout result JSON path')
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        candidate=next(c for c in data['candidates'] if c['candidate_id']==params['candidate_id'])
        result=build(data['constraints'],candidate,params)
        folder=Path(context['root'])/'jobs/layout-shell'/uuid.uuid4().hex;folder.mkdir(parents=True,exist_ok=False)
        source=result.pop('source');source_path=folder/'shell-boxes.json';source_path.write_text(json.dumps(source,ensure_ascii=False,indent=2),encoding='utf-8')
        result.update(source_path=str(source_path),model_id=source['model_id'],element_count=len(source['elements']),result_path=str(folder/'shell-result.json'))
        (folder/'shell-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');return result
    except (ValueError,KeyError,TypeError,OSError,StopIteration,model_sync.SyncError) as error:return dict(ok=False,status='INVALID_SHELL_REQUEST',error=str(error))
