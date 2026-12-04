"""Bounded polygon-constrained rectangular rooms with explicit clear geometry.

Standard library only. The searched family need not fill a polygon. A failure
is never proof that the architectural program is mathematically infeasible.
Boundary dimension_mode refers to outer, centreline, or clear wall faces;
room requirements always specify measured clear dimensions and clear area.
"""
from __future__ import annotations
import hashlib,html,itertools,json,math,uuid
from pathlib import Path
EPS=1e-6
MODES=('outer','centerline','clear')

def number(value,name,minimum=0,maximum=1000000):
 if type(value) not in (int,float) or not math.isfinite(value) or not minimum<=value<=maximum:raise ValueError(name+' must be a finite number in range')
 return float(value)

def integer(value,name,minimum,maximum):
 if type(value) is not int or not minimum<=value<=maximum:raise ValueError(name+' must be an integer in range')
 return value

def identifier(value):
 if not isinstance(value,str) or not value or len(value)>80 or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-' for c in value) or value in ('.','..','entry'):raise ValueError('Use unique safe identifiers')
 return value

def cross(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])
def on_segment(p,a,b):return abs(cross(a,b,p))<=EPS*max(1,math.dist(a,b)) and min(a[0],b[0])-EPS<=p[0]<=max(a[0],b[0])+EPS and min(a[1],b[1])-EPS<=p[1]<=max(a[1],b[1])+EPS
def segments_intersect(a,b,c,d,strict=False):
 values=(cross(a,b,c),cross(a,b,d),cross(c,d,a),cross(c,d,b))
 if values[0]*values[1]<-EPS and values[2]*values[3]<-EPS:return True
 return False if strict else any((on_segment(c,a,b),on_segment(d,a,b),on_segment(a,c,d),on_segment(b,c,d)))
def edges(poly):return zip(poly,poly[1:]+poly[:1])
def polygon_area(poly):return abs(sum(a[0]*b[1]-b[0]*a[1] for a,b in edges(poly)))/2
def polygon(value):
 if not isinstance(value,list) or not 3<=len(value)<=64:raise ValueError('boundary_mm must have 3..64 simple polygon vertices without holes')
 result=[]
 for point in value:
  if not isinstance(point,list) or len(point)!=2:raise ValueError('Polygon vertices must be two-vectors')
  result.append([number(point[0],'x',-100000,100000),number(point[1],'y',-100000,100000)])
 if len({tuple(p) for p in result})!=len(result):raise ValueError('Polygon vertices must be unique; do not repeat the closing vertex')
 spans=list(edges(result))
 for i,(a,b) in enumerate(spans):
  if math.dist(a,b)<EPS:raise ValueError('Degenerate polygon edge')
  for j,(c,d) in enumerate(spans):
   if j<=i or j==i+1 or (i==0 and j==len(spans)-1):continue
   if segments_intersect(a,b,c,d):raise ValueError('Polygon must be simple without crossing or touching nonadjacent edges')
 if polygon_area(result)<1:raise ValueError('Boundary polygon area is too small')
 return result

def inside(point,poly,strict=False):
 if any(on_segment(point,a,b) for a,b in edges(poly)):return not strict
 x,y=point;hit=False
 for a,b in edges(poly):
  if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:hit=not hit
 return hit
def rectangle(x,y,w,d,identity=None):
 value={'x_mm':float(x),'y_mm':float(y),'width_mm':float(w),'depth_mm':float(d)}
 if identity is not None:value['id']=identity
 return value
def corners(rect):
 x,y,w,d=(rect[k] for k in ('x_mm','y_mm','width_mm','depth_mm'))
 return [[x,y],[x+w,y],[x+w,y+d],[x,y+d]]
def offset(rect,amount):return rectangle(rect['x_mm']-amount,rect['y_mm']-amount,rect['width_mm']+2*amount,rect['depth_mm']+2*amount,rect.get('id'))
def contains_rect(poly,rect):
 points=corners(rect)
 if rect['width_mm']<=EPS or rect['depth_mm']<=EPS or not all(inside(p,poly) for p in points):return False
 x,y,w,d=(rect[k] for k in ('x_mm','y_mm','width_mm','depth_mm'))
 if any(x+EPS<p[0]<x+w-EPS and y+EPS<p[1]<y+d-EPS for p in poly):return False
 return not any(segments_intersect(a,b,c,d,True) for a,b in edges(points) for c,d in edges(poly))
def overlap(a,b):
 return min(a['x_mm']+a['width_mm'],b['x_mm']+b['width_mm'])-max(a['x_mm'],b['x_mm'])>EPS and min(a['y_mm']+a['depth_mm'],b['y_mm']+b['depth_mm'])-max(a['y_mm'],b['y_mm'])>EPS
def reference(rect,request):return offset(rect,request['wall_thickness_mm']/2*{'outer':1,'centerline':0,'clear':-1}[request['dimension_mode']])
def rect_input(value):
 if not isinstance(value,dict) or set(value)-{'id','x_mm','y_mm','width_mm','depth_mm'}:raise ValueError('Use a rectangle with id,x_mm,y_mm,width_mm,depth_mm')
 return rectangle(number(value.get('x_mm'),'x',-100000,100000),number(value.get('y_mm'),'y',-100000,100000),number(value.get('width_mm'),'width',1,100000),number(value.get('depth_mm'),'depth',1,100000),identifier(value.get('id')))

def validate_request(value):
 allowed={'model_id','boundary_mm','dimension_mode','wall_thickness_mm','wall_height_mm','grid_mm','rooms','circulation','obstacles','adjacency','entry','minimum_door_clear_width_mm','minimum_circulation_clear_width_mm','max_search_nodes','max_placement_checks_per_room','max_candidates'}
 if not isinstance(value,dict) or set(value)-allowed:raise ValueError('Unsupported task-layout request field')
 model_id=identifier(value.get('model_id'))
 if len(model_id)>50:raise ValueError('model_id must be at most 50 characters to retain safe derived semantic IDs')
 result={'model_id':model_id,'boundary_mm':polygon(value.get('boundary_mm')),'dimension_mode':value.get('dimension_mode','outer')}
 if result['dimension_mode'] not in MODES:raise ValueError('dimension_mode must be outer,centerline,clear')
 for key,default,low,high in (('wall_thickness_mm',200,80,500),('wall_height_mm',2800,2300,6000),('grid_mm',500,100,2000),('minimum_door_clear_width_mm',800,600,1600),('minimum_circulation_clear_width_mm',900,600,4000)):
  result[key]=number(value.get(key,default),key,low,high)
 for key,default,low,high in (('max_search_nodes',20000,1,100000),('max_placement_checks_per_room',10000,1,100000),('max_candidates',3,1,10)):
  result[key]=integer(value.get(key,default),key,low,high)
 rooms=value.get('rooms')
 if not isinstance(rooms,list) or not 1<=len(rooms)<=8:raise ValueError('rooms must contain 1..8 rooms')
 result['rooms']=[];seen=set()
 for room in rooms:
  keys={'id','name','min_clear_width_mm','min_clear_depth_mm','min_clear_area_m2','target_clear_area_m2','max_clear_area_m2','size_options_mm'}
  if not isinstance(room,dict) or set(room)-keys:raise ValueError('Unsupported room requirement')
  sid=identifier(room.get('id'))
  if sid in seen:raise ValueError('Node IDs must be unique')
  seen.add(sid);name=room.get('name',sid)
  if not isinstance(name,str) or not name or len(name)>240:raise ValueError('Room name must be nonempty text')
  row={'id':sid,'name':name}
  for key in ('min_clear_width_mm','min_clear_depth_mm','min_clear_area_m2'):row[key]=number(room.get(key),key,1 if key.endswith('_mm') else .01,100000)
  row['target_clear_area_m2']=number(room.get('target_clear_area_m2',row['min_clear_area_m2']),'target_area',row['min_clear_area_m2'],100000)
  row['max_clear_area_m2']=number(room.get('max_clear_area_m2',100000),'max_area',row['target_clear_area_m2'],100000)
  sizes=room.get('size_options_mm')
  if sizes is not None:
   if not isinstance(sizes,list) or not 1<=len(sizes)<=16:raise ValueError('size_options_mm needs 1..16 explicit clear size pairs')
   sizes=[[number(p[0],'clear width',1,100000),number(p[1],'clear depth',1,100000)] for p in sizes if isinstance(p,list) and len(p)==2]
   if len(sizes)!=len(room['size_options_mm']):raise ValueError('Size choices are two-vectors')
   row['size_options_mm']=sizes
  result['rooms'].append(row)
 for kind in ('circulation','obstacles'):
  values=value.get(kind,[])
  if not isinstance(values,list) or len(values)>16:raise ValueError(kind+' must have at most 16 rectangles')
  result[kind]=[rect_input(v) for v in values]
  for rect in result[kind]:
   if rect['id'] in seen:raise ValueError('Node IDs must be unique')
   seen.add(rect['id'])
   if kind=='circulation' and min(rect['width_mm'],rect['depth_mm'])-result['wall_thickness_mm']<result['minimum_circulation_clear_width_mm']-EPS:raise ValueError('Circulation has insufficient measured clear width')
   checked=reference(rect,result) if kind=='circulation' else rect
   if not contains_rect(result['boundary_mm'],checked):raise ValueError(kind+' rectangle is outside its boundary reference')
 for a,b in itertools.combinations(result['circulation']+result['obstacles'],2):
  if overlap(a,b):raise ValueError('Fixed circulation/obstacles overlap')
 node_ids={r['id'] for r in result['rooms']+result['circulation']}
 adjacency=value.get('adjacency',[])
 if not isinstance(adjacency,list) or len(adjacency)>32:raise ValueError('At most 32 required adjacencies')
 result['adjacency']=[]
 for item in adjacency:
  if not isinstance(item,dict) or set(item)-{'a','b','minimum_shared_length_mm'} or item.get('a') not in node_ids or item.get('b') not in node_ids or item['a']==item['b']:raise ValueError('Adjacency needs two distinct room/circulation IDs')
  result['adjacency'].append({'a':item['a'],'b':item['b'],'minimum_shared_length_mm':number(item.get('minimum_shared_length_mm',result['minimum_door_clear_width_mm']+result['wall_thickness_mm']),'shared length',1,100000)})
 entry=value.get('entry')
 if not isinstance(entry,dict) or set(entry)-{'node_id','point_mm','clear_width_mm'} or entry.get('node_id') not in node_ids:raise ValueError('Entry needs a real room/circulation node')
 point=entry.get('point_mm')
 if not isinstance(point,list) or len(point)!=2:raise ValueError('Entry point must be a two-vector')
 point=[number(v,'entry coordinate',-100000,100000) for v in point]
 if not any(on_segment(point,a,b) for a,b in edges(result['boundary_mm'])):raise ValueError('Entry must lie on the selected boundary reference')
 result['entry']={'node_id':entry['node_id'],'point_mm':point,'clear_width_mm':number(entry.get('clear_width_mm',result['minimum_door_clear_width_mm']),'entry clear width',600,1600)}
 return result

def shared(a,b):
 for axis in ('V','H'):
  crosskey,alongkey,sizekey,alongsize=('x_mm','y_mm','width_mm','depth_mm') if axis=='V' else ('y_mm','x_mm','depth_mm','width_mm')
  fixed=None
  if abs(a[crosskey]+a[sizekey]-b[crosskey])<=EPS:fixed=b[crosskey]
  elif abs(b[crosskey]+b[sizekey]-a[crosskey])<=EPS:fixed=a[crosskey]
  if fixed is None:continue
  lo=max(a[alongkey],b[alongkey]);hi=min(a[alongkey]+a[alongsize],b[alongkey]+b[alongsize])
  if hi-lo>EPS:return {'a':a['id'],'b':b['id'],'axis':axis,'fixed_mm':fixed,'start_mm':lo,'end_mm':hi,'shared_length_mm':hi-lo}
 return None

def entry_opening(req,nodes):
 node=next((r for r in nodes if r['id']==req['entry']['node_id']),None)
 if node is None:return None
 ref=reference(node,req);p=req['entry']['point_mm'];t=req['wall_thickness_mm'];width=req['entry']['clear_width_mm']
 x,y,w,d=(ref[k] for k in ('x_mm','y_mm','width_mm','depth_mm'))
 for axis,fixed,lo,hi,crossindex in [('V',x,y,y+d,0),('V',x+w,y,y+d,0),('H',y,x,x+w,1),('H',y+d,x,x+w,1)]:
  along=p[1-crossindex]
  cell_lo=node['y_mm'] if axis=='V' else node['x_mm'];cell_hi=cell_lo+(node['depth_mm'] if axis=='V' else node['width_mm'])
  if abs(p[crossindex]-fixed)>EPS or along-width/2<cell_lo+t/2-EPS or along+width/2>cell_hi-t/2+EPS:continue
  # Map the requested wall face back to the actual wall centreline.
  cellfixed=node['x_mm'] if axis=='V' and abs(fixed-x)<EPS else node['x_mm']+node['width_mm'] if axis=='V' else node['y_mm'] if abs(fixed-y)<EPS else node['y_mm']+node['depth_mm']
  return {'id':'entrance','kind':'entrance','a':'entry','b':node['id'],'axis':axis,'fixed_mm':cellfixed,'start_mm':along-width/2,'end_mm':along+width/2,'clear_width_mm':width,'height_mm':2100}
 return None

def analyze(req,rooms):
 failures=[];nodes=rooms+req['circulation'];t=req['wall_thickness_mm'];constraints={r['id']:r for r in req['rooms']}
 if len(rooms)!=len(constraints) or {r.get('id') for r in rooms}!=set(constraints):return {'ok':False,'failures':[{'code':'ROOM_IDENTITIES'}]}
 clear=[]
 for rect in nodes:
  if not isinstance(rect,dict) or any(type(rect.get(k)) not in (int,float) or not math.isfinite(rect[k]) for k in ('x_mm','y_mm','width_mm','depth_mm')):return {'ok':False,'failures':[{'code':'NONFINITE_RECTANGLE'}]}
  if not contains_rect(req['boundary_mm'],reference(rect,req)):failures.append({'code':'OUTSIDE_BOUNDARY','id':rect['id']})
  if any(overlap(offset(rect,t/2),obstacle) for obstacle in req['obstacles']):failures.append({'code':'OBSTACLE_INTERSECTION','id':rect['id']})
  if rect['id'] in constraints:
   requirement=constraints[rect['id']];w=rect['width_mm']-t;d=rect['depth_mm']-t;area=w*d/1e6
   metrics={'id':rect['id'],'clear_width_mm':w,'clear_depth_mm':d,'clear_area_m2':area,'centerline_area_m2':rect['width_mm']*rect['depth_mm']/1e6};clear.append(metrics)
   if w<requirement['min_clear_width_mm']-EPS or d<requirement['min_clear_depth_mm']-EPS or area<requirement['min_clear_area_m2']-EPS or area>requirement['max_clear_area_m2']+EPS:failures.append({'code':'CLEAR_REQUIREMENT','id':rect['id']})
 for a,b in itertools.combinations(nodes,2):
  if overlap(a,b):failures.append({'code':'CELL_OVERLAP','a':a['id'],'b':b['id']})
 all_edges=[edge for a,b in itertools.combinations(nodes,2) if (edge:=shared(a,b))]
 for requested in req['adjacency']:
  edge=next((e for e in all_edges if {e['a'],e['b']}=={requested['a'],requested['b']}),None)
  if edge is None or edge['shared_length_mm']<requested['minimum_shared_length_mm']-EPS:failures.append({'code':'REQUIRED_ADJACENCY','a':requested['a'],'b':requested['b']})
 passage=[e for e in all_edges if e['shared_length_mm']-t>=req['minimum_door_clear_width_mm']-EPS]
 entrance=entry_opening(req,nodes)
 if entrance is None:failures.append({'code':'ENTRY_GEOMETRY'})
 reachable={req['entry']['node_id']} if entrance else set();tree=[]
 while True:
  additions=[]
  for edge in passage:
   if (edge['a'] in reachable)!=(edge['b'] in reachable):
    other=edge['b'] if edge['a'] in reachable else edge['a'];reachable.add(other);additions.append(edge)
  tree.extend(additions)
  if not additions:break
 missing=sorted({r['id'] for r in rooms}-reachable)
 if missing:failures.append({'code':'ENTRY_UNREACHABLE','room_ids':missing})
 openings=[]
 for edge in tree:
  middle=(edge['start_mm']+edge['end_mm'])/2;dw=req['minimum_door_clear_width_mm']
  openings.append({**edge,'id':'door-'+hashlib.sha256(json.dumps(sorted((edge['a'],edge['b']))).encode()).hexdigest()[:12],'kind':'door','start_mm':middle-dw/2,'end_mm':middle+dw/2,'clear_width_mm':dw,'height_mm':2100})
 if entrance:openings.append(entrance)
 coverage=sum(r['width_mm']*r['depth_mm'] for r in nodes)
 return {'ok':not failures,'failures':failures,'room_clear_metrics':clear,'adjacency_graph':all_edges,'passage_graph':passage,'entry_reachable_nodes':sorted(reachable),'openings':openings,'cell_area_m2':coverage/1e6,'boundary_area_m2':polygon_area(req['boundary_mm'])/1e6,'area_reference':'Cell area and boundary reference area can differ with wall-face mode; this family may leave unused boundary space.'}

def validate_candidate(request,candidate):
 req=validate_request(request)
 if not isinstance(candidate,dict) or not isinstance(candidate.get('rooms'),list):return {'ok':False,'failures':[{'code':'INVALID_CANDIDATE'}]}
 return analyze(req,candidate['rooms'])

def dimensions(room,req):
 if 'size_options_mm' in room:return [tuple(v+req['wall_thickness_mm'] for v in pair) for pair in room['size_options_mm']]
 step=req['grid_mm'];t=req['wall_thickness_mm'];target=room['target_clear_area_m2']*1e6
 w0=math.ceil((room['min_clear_width_mm']+t)/step)*step;d0=math.ceil((room['min_clear_depth_mm']+t)/step)*step
 widths={w0+i*step for i in range(4)};depths={d0+i*step for i in range(4)}
 widths.add(math.ceil((math.sqrt(target)+t)/step)*step);depths.add(math.ceil((math.sqrt(target)+t)/step)*step)
 return sorted(((w,d) for w in widths for d in depths if room['min_clear_area_m2']-EPS<=(w-t)*(d-t)/1e6<=room['max_clear_area_m2']+EPS),key=lambda s:(abs((s[0]-t)*(s[1]-t)-target),s))

def generate(request):
 req=validate_request(request);poly=req['boundary_mm'];xs=[p[0] for p in poly];ys=[p[1] for p in poly];step=req['grid_mm'];margin=req['wall_thickness_mm']/2*{'outer':1,'centerline':0,'clear':-1}[req['dimension_mode']]
 placements={};checks={};truncated=[]
 for room in req['rooms']:
  found=[];checked=0;limit=False
  for w,d in dimensions(room,req):
   nx=math.floor((max(xs)-min(xs)-2*margin-w+EPS)/step);ny=math.floor((max(ys)-min(ys)-2*margin-d+EPS)/step)
   if nx<0 or ny<0:continue
   for ix,iy in itertools.product(range(nx+1),range(ny+1)):
    if checked>=req['max_placement_checks_per_room']:limit=True;break
    checked+=1;rect=rectangle(min(xs)+margin+ix*step,min(ys)+margin+iy*step,w,d,room['id'])
    if not contains_rect(poly,reference(rect,req)) or any(overlap(rect,c) for c in req['circulation']) or any(overlap(offset(rect,req['wall_thickness_mm']/2),o) for o in req['obstacles']):continue
    if req['entry']['node_id']==room['id'] and entry_opening(req,[rect]) is None:continue
    found.append(rect)
   if limit:break
  placements[room['id']]=found;checks[room['id']]=checked
  if limit:truncated.append(room['id'])
 ordered=sorted(req['rooms'],key=lambda r:(len(placements[r['id']]),r['id']));results=[];visited=0;node_limit=False;rejections={'cell_overlap':0,'required_adjacency':0,'complete_hard_validation':0};last_failures=[]
 def visit(selected,index):
  nonlocal visited,node_limit,last_failures
  if len(results)>=req['max_candidates']:return
  if index==len(ordered):
   report=analyze(req,selected)
   if report['ok']:
    rows=sorted(selected,key=lambda r:r['id']);results.append({'candidate_id':len(results)+1,'model_id':req['model_id']+'-c'+str(len(results)+1),'rooms':rows,'circulation':req['circulation'],'validation':report})
   else:rejections['complete_hard_validation']+=1;last_failures=report['failures']
   return
  sid=ordered[index]['id']
  for rect in placements[sid]:
   if visited>=req['max_search_nodes']:node_limit=True;return
   visited+=1
   if any(overlap(rect,other) for other in selected):rejections['cell_overlap']+=1;continue
   selected_by_id={r['id']:r for r in selected+req['circulation']}
   violated=False
   for needed in req['adjacency']:
    if sid not in (needed['a'],needed['b']):continue
    other=selected_by_id.get(needed['b'] if sid==needed['a'] else needed['a'])
    if other:
     edge=shared(rect,other)
     if edge is None or edge['shared_length_mm']<needed['minimum_shared_length_mm']-EPS:violated=True;break
   if violated:rejections['required_adjacency']+=1;continue
   visit(selected+[rect],index+1)
   if len(results)>=req['max_candidates']:return
 visit([],0)
 reasons=[]
 if not results:
  reasons=[{'code':'NO_VALID_PLACEMENT_IN_BOUNDED_GRID','room_id':sid} for sid,rows in placements.items() if not rows]
  if node_limit:reasons.append({'code':'SEARCH_NODE_BUDGET_REACHED'})
  if truncated:reasons.append({'code':'PLACEMENT_CHECK_BUDGET_REACHED','room_ids':truncated})
  if not reasons:reasons.append({'code':'NO_COMPLETE_CANDIDATE_SATISFIED_HARD_CONSTRAINTS','rejection_counts':rejections,'last_complete_candidate_failures':last_failures})
 return {'ok':bool(results),'status':'CANDIDATES_FOUND' if results else 'NO_SOLUTION_IN_SEARCH_FAMILY','solver':'polygon-constrained-rectangles/1','request':req,'candidates':results,'failure_reasons':reasons,'search':{'nodes_explored':visited,'node_budget':req['max_search_nodes'],'node_limit_reached':node_limit,'placement_checks_by_room':checks,'placement_limits_reached':truncated,'placement_count_by_room':{k:len(v) for k,v in placements.items()},'rejection_counts':rejections},'mathematical_infeasibility_proven':False,'limitations':['Finite grid, bounded size choices and node budget; failure does not prove a globally infeasible layout.','All rooms are axis-aligned rectangles; polygon holes, curved walls, stairs and jurisdictional compliance are unsupported.','Boundary may remain partly unallocated; adjacency is measured shared wall length, while access is a separate graph of generated clear door openings.']}

def union_area(rects):
 xs=sorted({v for r in rects for v in (r[0],r[2])});area=0
 for a,b in zip(xs,xs[1:]):
  spans=sorted((r[1],r[3]) for r in rects if r[0]<(a+b)/2<r[2]);length=0;end=None
  for lo,hi in spans:
   if end is None or lo>end:length+=hi-lo;end=hi
   elif hi>end:length+=hi-end;end=hi
  area+=(b-a)*length
 return area
def union_volume(boxes):
 zs=sorted({v for box in boxes for v in (box['origin_mm'][2],box['origin_mm'][2]+box['size_mm'][2])});total=0
 for a,b in zip(zs,zs[1:]):
  rects=[]
  for box in boxes:
   x,y,z=box['origin_mm'];w,d,h=box['size_mm']
   if z<(a+b)/2<z+h:rects.append((x,y,x+w,y+d))
  total+=(b-a)*union_area(rects)
 return total

def build_shell(request,candidate):
 req=validate_request(request);report=analyze(req,candidate['rooms'])
 if not report['ok']:raise ValueError('Candidate violates independent geometry/clear/access constraints: '+json.dumps(report['failures']))
 candidate_id=integer(candidate.get('candidate_id',1),'candidate_id',1,10);expected_id=req['model_id']+'-c'+str(candidate_id)
 if candidate.get('model_id',expected_id)!=expected_id:raise ValueError('Candidate model identity does not match its request/candidate ID')
 if candidate.get('circulation',req['circulation'])!=req['circulation']:raise ValueError('Candidate circulation differs from the independently validated request')
 t=req['wall_thickness_mm'];height=req['wall_height_mm'];lines={};elements=[];walls=[]
 for rect in candidate['rooms']+req['circulation']:
  x,y,w,d=(rect[k] for k in ('x_mm','y_mm','width_mm','depth_mm'))
  for axis,fixed,a,b in [('H',y,x,x+w),('H',y+d,x,x+w),('V',x,y,y+d),('V',x+w,y,y+d)]:lines.setdefault((axis,round(fixed,6)),[]).append((a,b,rect['id']))
 def solid(sid,axis,fixed,a,b,z,h):
  if b-a<=EPS or h<=EPS:return
  origin=[a,fixed-t/2,z] if axis=='H' else [fixed-t/2,a,z];size=[b-a,t,h] if axis=='H' else [t,b-a,h]
  elements.append({'source_id':sid,'kind':'box','name':sid,'origin_mm':origin,'size_mm':size})
 for (axis,fixed),spans in sorted(lines.items()):
  cuts=sorted({v for a,b,_ in spans for v in (a,b)})
  for lo,hi in zip(cuts,cuts[1:]):
   owners=sorted({sid for a,b,sid in spans if a-EPS<(lo+hi)/2<b+EPS})
   if not owners:continue
   openings=[o for o in report['openings'] if o['axis']==axis and abs(o['fixed_mm']-fixed)<EPS and o['start_mm']>=lo-EPS and o['end_mm']<=hi+EPS]
   if len(openings)>1:raise ValueError('Multiple openings occupy one wall segment; revise layout')
   sid='wall-'+hashlib.sha256(json.dumps([axis,fixed,lo,hi]).encode()).hexdigest()[:14]
   walls.append({'id':sid,'axis':axis,'fixed_mm':fixed,'start_mm':lo,'end_mm':hi,'owners':owners})
   if not openings:solid(sid,axis,fixed,lo,hi,0,height);continue
   opening=openings[0]
   if opening['height_mm']>=height:raise ValueError('Door opening must leave a real lintel segment')
   solid(sid+'-a',axis,fixed,lo,opening['start_mm'],0,height);solid(sid+'-b',axis,fixed,opening['end_mm'],hi,0,height);solid(sid+'-lintel',axis,fixed,opening['start_mm'],opening['end_mm'],opening['height_mm'],height-opening['height_mm'])
 # Every intended door must have been cut from an actual wall.
 for opening in report['openings']:
  along=opening['start_mm'];fixed=opening['fixed_mm'];width=opening['end_mm']-along
  void={'origin_mm':[along,fixed-t/2,0] if opening['axis']=='H' else [fixed-t/2,along,0],'size_mm':[width,t,opening['height_mm']] if opening['axis']=='H' else [t,width,opening['height_mm']]}
  if any(all(min(e['origin_mm'][i]+e['size_mm'][i],void['origin_mm'][i]+void['size_mm'][i])-max(e['origin_mm'][i],void['origin_mm'][i])>EPS for i in range(3)) for e in elements):raise ValueError('A generated door volume is blocked by another wall solid')
  if not any(w['axis']==opening['axis'] and abs(w['fixed_mm']-opening['fixed_mm'])<EPS and w['start_mm']<=opening['start_mm']+EPS and w['end_mm']>=opening['end_mm']-EPS for w in walls):raise ValueError('Opening did not match a complete wall segment')
 raw=sum(math.prod(e['size_mm']) for e in elements);merged=union_volume(elements)
 source={'schema_version':'archjia-boxes/1','model_id':expected_id+'-shell','units':'mm','elements':elements}
 bbox={'minimum_mm':[min(e['origin_mm'][i] for e in elements) for i in range(3)],'maximum_mm':[max(e['origin_mm'][i]+e['size_mm'][i] for e in elements) for i in range(3)]}
 return {'ok':True,'status':'CONCEPT_SHELL_EXPORTED','source':source,'walls':walls,'openings':report['openings'],'room_clear_metrics':report['room_clear_metrics'],'dimension_mode':req['dimension_mode'],'boundary_reference_mm':req['boundary_mm'],'actual_shell_bounds':bbox,'geometric_wall_volume':{'separate_boxes_mm3':raw,'union_mm3':merged,'overlap_removed_mm3':raw-merged,'method':'Exact axis-aligned z slicing and planar rectangle union; not a material quantity estimate.'},'limitations':['Independent editable axis-aligned wall solids with actual door voids.','No door leaves, glazing, structural lintel design, slab, MEP or regulatory compliance is inferred.']}

def svg(request,candidate):
 req=validate_request(request);points=req['boundary_mm'];xs=[p[0] for p in points];ys=[p[1] for p in points];margin=500
 parts=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="'+str(min(xs)-margin)+' '+str(min(ys)-margin)+' '+str(max(xs)-min(xs)+2*margin)+' '+str(max(ys)-min(ys)+2*margin)+'">','<polygon points="'+' '.join(str(p[0])+','+str(p[1]) for p in points)+'" fill="#f7fafc" stroke="#15394d" stroke-width="30"/>']
 for kind,rows,color in [('room',candidate['rooms'],'#b8dce8'),('circulation',req['circulation'],'#dbeccb'),('obstacle',req['obstacles'],'#6d7277')]:
  for r in rows:
   parts.append('<rect x="'+str(r['x_mm'])+'" y="'+str(r['y_mm'])+'" width="'+str(r['width_mm'])+'" height="'+str(r['depth_mm'])+'" fill="'+color+'" stroke="#26485b" stroke-width="20"/><text x="'+str(r['x_mm']+50)+'" y="'+str(r['y_mm']+200)+'" font-size="160">'+html.escape(r['id'])+'</text>')
 parts.append('</svg>');return ''.join(parts)

def preflight():return {'ok':True,'backend':'stdlib-polygon-rectangles/1','dependencies':'Python standard library only','arbitrary_polygon_rooms':False,'simple_boundary_polygon_supported':True,'holes_supported':False,'host_connection_required':False,'compliance_certified':False}

def tools():
 path={'type':'string','minLength':1}
 return [{'name':name,'description':description,'inputSchema':{'type':'object','additionalProperties':False,'properties':properties,'required':required},'annotations':{'readOnlyHint':True,'openWorldHint':False}} for name,description,properties,required in (
  ('archjia_task_layout_preflight','Check the local bounded polygon layout backend without opening a host.',{},[]),
  ('archjia_task_layout_generate','Generate bounded rectangular-room candidates inside a simple polygon, with hard clear dimensions, adjacency and entry access; not a global feasibility solver.',{'request_path':path},['request_path']),
  ('archjia_task_layout_build_shell','Build independently validated orthogonal wall boxes with real doors and deduplicated geometric volume; no host modifications.',{'layout_result_path':path,'candidate_id':{'type':'integer','minimum':1,'maximum':10}},['layout_result_path','candidate_id']))]

def read_request(path):
 path=Path(path)
 if not path.is_absolute() or path.suffix.lower()!='.json' or not path.is_file() or path.stat().st_size>4*1024*1024:raise ValueError('Use an existing absolute JSON file <=4MiB')
 return json.loads(path.read_text(encoding='utf-8-sig'))

def call(name,params,context):
 try:
  if name=='archjia_task_layout_preflight':return preflight()
  if name=='archjia_task_layout_generate':
   from core import task_jobs
   result=generate(read_request(params['request_path']));folder=task_jobs.new_job(context['root'],'task-layout')
   path=folder/'layout-result.json'
   for candidate in result['candidates']:
    (folder/('candidate-'+str(candidate['candidate_id'])+'.svg')).write_text(svg(result['request'],candidate),encoding='utf-8')
   path.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
   return {**result,'result_path':str(path)}
  if name=='archjia_task_layout_build_shell':
   from core import task_jobs
   identifier=integer(params.get('candidate_id'),'candidate_id',1,10);layout=read_request(params['layout_result_path']);candidate=next(c for c in layout['candidates'] if c['candidate_id']==identifier);result=build_shell(layout['request'],candidate)
   folder=task_jobs.new_job(context['root'],'task-shell');source=result.pop('source');source_path=folder/'shell-boxes.json';source_path.write_text(json.dumps(source,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8');result.update(source_path=str(source_path),element_count=len(source['elements']),result_path=str(folder/'shell-result.json'));(folder/'shell-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8');return result
  raise ValueError('Unknown task layout tool')
 except (ValueError,TypeError,KeyError,OSError,StopIteration) as error:return {'ok':False,'status':'INVALID_TASK_LAYOUT_REQUEST','error':str(error)}
