"""Independent architectural prism planning, in millimetres, without bpy imports."""
import math


def number(value, label, positive=False, nonnegative=False):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(label + ' requires a finite number')
    value=float(value)
    if positive and value<=0 or nonnegative and value<0:raise ValueError(label+' is outside its range')
    return value


def point(value,label):
    if not isinstance(value,(list,tuple)) or len(value)!=2:raise ValueError(label+' requires XY coordinates')
    return [number(v,label) for v in value]


def polygon(value):
    if not isinstance(value,list) or not 3<=len(value)<=10000:raise ValueError('Polygon requires 3..10000 vertices')
    result=[point(p,'polygon') for p in value]
    if result[0]==result[-1]:result.pop()
    if len(result)<3 or any(result[i]==result[(i+1)%len(result)] for i in range(len(result))):raise ValueError('Degenerate polygon edge')
    def orient(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
    def on(a,b,c):return abs(orient(a,b,c))<1e-7 and all(min(a[k],b[k])-1e-7<=c[k]<=max(a[k],b[k])+1e-7 for k in (0,1))
    for i,a in enumerate(result):
        b=result[(i+1)%len(result)]
        for j in range(i+2,len(result)):
            if i==0 and j==len(result)-1:continue
            c,d=result[j],result[(j+1)%len(result)]
            if orient(a,b,c)*orient(a,b,d)<0 and orient(c,d,a)*orient(c,d,b)<0 or on(a,b,c) or on(a,b,d) or on(c,d,a) or on(c,d,b):
                raise ValueError('Polygon self-intersection')
    signed=sum(a[0]*result[(i+1)%len(result)][1]-result[(i+1)%len(result)][0]*a[1] for i,a in enumerate(result))/2
    if abs(signed)<1e-6:raise ValueError('Polygon area is zero')
    return result if signed>0 else list(reversed(result))


def strip(axis,width,start=0,end=None):
    if not isinstance(axis,list) or len(axis)!=2:raise ValueError('Axis requires two XY points')
    a,b=[point(p,'axis') for p in axis]
    length=math.hypot(b[0]-a[0],b[1]-a[1]);width=number(width,'width',positive=True)
    if length<1e-6:raise ValueError('Axis length is zero')
    end=length if end is None else end
    ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
    x,y=a[0]+ux*start,a[1]+uy*start
    u,v=a[0]+ux*end,a[1]+uy*end
    nx,ny=-uy*width/2,ux*width/2
    return [[x-nx,y-ny],[u-nx,v-ny],[u+nx,v+ny],[x+nx,y+ny]]


def wall_fragments(wall,openings):
    axis=wall['axis'];strip(axis,wall['thickness_mm'])
    a,b=[point(p,'axis') for p in axis];length=math.hypot(b[0]-a[0],b[1]-a[1])
    height=number(wall['height_mm'],'wall.height_mm',positive=True)
    if len(openings)>256:raise ValueError('Too many openings in one wall')
    holes=[]
    for entry in openings:
        x=number(entry['offset_mm'],'opening.offset_mm',nonnegative=True)
        z=number(entry.get('sill_mm',0),'opening.sill_mm',nonnegative=True)
        w=number(entry['width_mm'],'opening.width_mm',positive=True)
        h=number(entry['height_mm'],'opening.height_mm',positive=True)
        if x+w>length+1e-6 or z+h>height+1e-6:raise ValueError('Opening exceeds wall bounds')
        box=(x,x+w,z,z+h)
        if any(min(box[1],old[1])>max(box[0],old[0])+1e-6 and min(box[3],old[3])>max(box[2],old[2])+1e-6 for old in holes):raise ValueError('Overlapping openings')
        holes.append(box)
    xs=sorted(set([0,length]+[x for hole in holes for x in hole[:2]]))
    zs=sorted(set([0,height]+[z for hole in holes for z in hole[2:]]))
    if (len(xs)-1)*(len(zs)-1)>20000:raise ValueError('Opening subdivision exceeds object limit')
    pieces=[]
    for a,b in zip(xs,xs[1:]):
        for c,d in zip(zs,zs[1:]):
            if not any(hole[0]<(a+b)/2<hole[1] and hole[2]<(c+d)/2<hole[3] for hole in holes):
                pieces.append((strip(axis,wall['thickness_mm'],a,b),c,d-c))
    return pieces


def mesh(prism,unit):
    points=prism['polygon_mm'];n=len(points);z=prism['z_mm']*unit;top=z+prism['height_mm']*unit
    vertices=[(p[0]*unit,p[1]*unit,z) for p in points]+[(p[0]*unit,p[1]*unit,top) for p in points]
    return vertices,[tuple(reversed(range(n))),tuple(range(n,n*2))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]


def compile_model(model):
    if not isinstance(model,dict) or model.get('schema_version')!='1.0' or model.get('units')!='mm':raise ValueError('Expected building_model 1.0 in millimetres')
    if not isinstance(model.get('project'),dict) or not isinstance(model['project'].get('id'),str) or not model['project']['id'].strip():raise ValueError('project.id is required')
    if model.get('advanced_geometry'):raise ValueError('Advanced geometry requires a reviewed native script')
    floors=model.get('storeys')
    if not isinstance(floors,list) or not 1<=len(floors)<=1000:raise ValueError('Expected 1..1000 storeys')
    seen=set();result=[]
    def identifier(item):
        value=item.get('id') if isinstance(item,dict) else None
        if not isinstance(value,str) or not value.strip() or value in seen:raise ValueError('Entity IDs must be nonempty and unique')
        seen.add(value);return value
    def add(key,role,points,z,height,item=None,storey=''):
        item=item or {}
        if len(result)>=20000:raise ValueError('Generated object limit exceeded')
        result.append({'id':key,'role':role,'polygon_mm':polygon(points),'z_mm':number(z,'base'),'height_mm':number(height,'height',positive=True),
            'material':item.get('material',item.get('usage','default')),'color':item.get('color'),'storey':storey})
    add('SiteBoundary','site',model.get('site',{}).get('boundary'),-100,100)
    for floor in floors:
        sid=identifier(floor);z=number(floor['z_mm'],'storey.z_mm');number(floor['height_mm'],'storey.height_mm',positive=True)
        if floor.get('advanced_geometry'):raise ValueError('Advanced storey geometry requires a reviewed native script')
        walls={identifier(w):w for w in floor.get('walls',[])}
        openings=floor.get('openings',[])
        if not isinstance(openings,list):raise ValueError('openings must be an array')
        for hole in openings:
            identifier(hole)
            if hole.get('type') not in ('door','window','opening') or hole.get('host_wall_id') not in walls:raise ValueError('Opening requires a valid wall and door/window/opening type')
        for key,role in [('slabs','slab'),('spaces','space')]:
            for item in floor.get(key,[]):
                if item.get('holes'):raise ValueError('Courtyard polygon holes require the offline architecture Blender target; they cannot be silently filled')
                iid=identifier(item);add(iid,role,item['polygon'],z+number(item.get('base_offset_mm',0),'base_offset_mm')+(5 if role=='space' else 0),item['thickness_mm'] if role=='slab' else 5,item,sid)
        for wid,wall in walls.items():
            base=z+number(wall.get('base_offset_mm',0),'wall.base_offset_mm')
            holes=[hole for hole in openings if hole['host_wall_id']==wid]
            for i,(points,offset,height) in enumerate(wall_fragments(wall,holes)):
                add(wid+'/part-'+str(i),'wall',points,base+offset,height,wall,sid)
            for hole in holes:
                if hole['type']=='opening':continue
                thickness=min(number(wall['thickness_mm'],'wall.thickness_mm',positive=True),20 if hole['type']=='window' else 40)
                add(hole['id'],hole['type'],strip(wall['axis'],thickness,hole['offset_mm'],hole['offset_mm']+hole['width_mm']),base+hole.get('sill_mm',0),hole['height_mm'],dict(hole,material=hole.get('material','glass' if hole['type']=='window' else 'wood')),sid)
        for column in floor.get('columns',[]):
            iid=identifier(column);x,y=point(column['center'],'column.center')
            w=number(column['width_mm'],'column.width_mm',positive=True)/2;d=number(column['depth_mm'],'column.depth_mm',positive=True)/2
            add(iid,'column',[[x-w,y-d],[x+w,y-d],[x+w,y+d],[x-w,y+d]],z+number(column.get('base_offset_mm',0),'column.base_offset_mm'),column['height_mm'],column,sid)
        for beam in floor.get('beams',[]):
            iid=identifier(beam);add(iid,'beam',strip(beam['axis'],beam['width_mm']),z+number(beam['base_offset_mm'],'beam.base_offset_mm'),beam['depth_mm'],beam,sid)
    if len({x['id'] for x in result})!=len(result):raise ValueError('Generated fragment IDs collide with source IDs')
    return result
