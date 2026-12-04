"""Bounded furniture footprint and fixed-orientation passage checks, in mm.

This is 2D concept clearance, not 3D lifting, swept rotation or code approval.
"""
import math,collections,json,uuid,hashlib
from pathlib import Path

def number(value,low=0,high=100000):
 if type(value) not in (int,float) or not math.isfinite(value) or not low<=value<=high:raise ValueError('Finite bounded millimetre value required')
 return float(value)

def rect(value):
 if not isinstance(value,dict) or set(value)-{'x_mm','y_mm','width_mm','depth_mm','rotation_deg'}:raise ValueError('Unsupported rectangle')
 x=number(value['x_mm'],-100000);y=number(value['y_mm'],-100000);w=number(value['width_mm'],1);d=number(value['depth_mm'],1);a=number(value.get('rotation_deg',0),-360,360)*math.pi/180
 return [(x+u*math.cos(a)-v*math.sin(a),y+u*math.sin(a)+v*math.cos(a)) for u,v in ((0,0),(w,0),(w,d),(0,d))]

def overlap(a,b):
 for poly in (a,b):
  for p,q in zip(poly,poly[1:]+poly[:1]):
   axis=(p[1]-q[1],q[0]-p[0]);aa=[x*axis[0]+y*axis[1] for x,y in a];bb=[x*axis[0]+y*axis[1] for x,y in b]
   if max(aa)<=min(bb)+1e-7 or max(bb)<=min(aa)+1e-7:return False
 return True

def preflight():return {'ok':True,'backend':'archjia-furniture-2d/1','dependencies':'Python standard library','scope':'2D oriented footprints and fixed-orientation grid translation; not rotating transport or 3D/code compliance.'}

def check(request):
 if not isinstance(request,dict) or set(request)-{'room','furniture','obstacles','passage'}:raise ValueError('Unsupported furniture request')
 room=request['room'];boundary=rect(room)
 if room.get('rotation_deg',0)!=0:raise ValueError('Room must be axis aligned')
 pieces=request['furniture'];obstacles=request.get('obstacles',[])
 if not isinstance(pieces,list) or not 1<=len(pieces)<=100 or not isinstance(obstacles,list) or len(obstacles)>100:raise ValueError('Bounded furniture/obstacle lists required')
 polys=[rect(x) for x in pieces];walls=[rect(x) for x in obstacles]
 xmin,ymin=boundary[0];xmax,ymax=boundary[2]
 inside=lambda p:all(xmin-1e-6<=x<=xmax+1e-6 and ymin-1e-6<=y<=ymax+1e-6 for x,y in p)
 issues=[]
 for i,p in enumerate(polys):
  if not inside(p):issues.append({'code':'OUTSIDE_ROOM','furniture':i})
  if any(overlap(p,w) for w in walls):issues.append({'code':'OBSTACLE_COLLISION','furniture':i})
  for j in range(i):
   if overlap(p,polys[j]):issues.append({'code':'FURNITURE_COLLISION','furniture':[j,i]})
 result={'ok':not issues,'issues':issues,'footprints_mm':polys,'preflight':preflight(),'placement_checked_at_original_pose':True,'unsupported_checks':{'vertical_clearance':'NOT_CHECKED','rotating_transport':'NOT_CHECKED','structural_or_code_compliance':'NOT_CHECKED','door_leaf_swing':'NOT_CHECKED'}}
 if 'passage' not in request:return result
 p=request['passage']
 if not isinstance(p,dict) or set(p)-{'furniture_index','start_mm','end_mm','step_mm','clearance_mm','max_nodes'}:raise ValueError('Unsupported passage request')
 index=p.get('furniture_index',0)
 if type(index) is not int or not 0<=index<len(pieces):raise ValueError('Invalid furniture index')
 step=number(p.get('step_mm',100),10,1000);clearance=number(p.get('clearance_mm',0),0,1000);limit=p.get('max_nodes',50000)
 if type(limit) is not int or not 1<=limit<=100000:raise ValueError('max_nodes must be 1..100000')
 def point(value):
  if not isinstance(value,list) or len(value)!=2:raise ValueError('Passage points must be 2-vectors')
  return tuple(number(x,-100000) for x in value)
 start,end=point(p['start_mm']),point(p['end_mm']);base=pieces[index];w=number(base['width_mm'],1);d=number(base['depth_mm'],1)
 original_angle=number(base.get('rotation_deg',0),-360,360)
 if abs(original_angle/90-round(original_angle/90))>1e-7:raise ValueError('Passage currently supports cardinal fixed orientations only')
 a=original_angle%360
 # start/end are the same local origin used by rect(), never an unreported
 # lower-left AABB anchor. At 90/180/270 degrees these are different points.
 local=rect({'x_mm':0,'y_mm':0,'width_mm':w,'depth_mm':d,'rotation_deg':a})
 left,right=min(v[0] for v in local),max(v[0] for v in local);bottom,top=min(v[1] for v in local),max(v[1] for v in local)
 blockers=walls+[v for j,v in enumerate(polys) if j!=index]
 def footprint(point):
  x,y=point;return [(x+left-clearance,y+bottom-clearance),(x+right+clearance,y+bottom-clearance),(x+right+clearance,y+top+clearance),(x+left-clearance,y+top+clearance)]
 def valid(point):
  shape=footprint(point);return inside(shape) and not any(overlap(shape,b) for b in blockers)
 def sweep(x,y):
  # Translation between axis-aligned neighbors occupies exactly this rectangle.
  aa=footprint(x);bb=footprint(y);xs=[v[0] for v in aa+bb];ys=[v[1] for v in aa+bb];r=[(min(xs),min(ys)),(max(xs),min(ys)),(max(xs),max(ys)),(min(xs),max(ys))]
  return inside(r) and not any(overlap(r,b) for b in blockers)
 if not valid(start) or not valid(end):result.update(ok=False,passage={'found':False,'state':'ENDPOINT_BLOCKED','path_anchor':'furniture_rectangle_local_origin','fixed_orientation_deg':a,'start_footprint_with_clearance_mm':footprint(start),'end_footprint_with_clearance_mm':footprint(end)});return result
 # Both coordinates must belong to the same finite grid; no rounding away hard geometry.
 delta=tuple((end[i]-start[i])/step for i in (0,1))
 if any(abs(v-round(v))>1e-7 for v in delta):raise ValueError('Endpoint difference must be an exact multiple of step_mm')
 target=tuple(round(v) for v in delta);queue=collections.deque([(0,0)]);previous={(0,0):None};found=False;expanded=0
 while queue and expanded<limit:
  node=queue.popleft();expanded+=1
  if node==target:found=True;break
  old=(start[0]+node[0]*step,start[1]+node[1]*step)
  for dx,dy in ((1,0),(0,1),(-1,0),(0,-1)):
   nxt=(node[0]+dx,node[1]+dy)
   if nxt in previous:continue
   xy=(start[0]+nxt[0]*step,start[1]+nxt[1]*step)
   if valid(xy) and sweep(old,xy):previous[nxt]=node;queue.append(nxt)
 path=[]
 if found:
  node=target
  while node is not None:path.append([start[0]+node[0]*step,start[1]+node[1]*step]);node=previous[node]
  path.reverse()
 result.update(ok=result['ok'] and found,passage={'found':found,'state':'FOUND' if found else 'SEARCH_BUDGET_EXHAUSTED' if queue else 'NO_PATH_ON_THIS_GRID','path_mm':path,'path_anchor':'furniture_rectangle_local_origin','start_footprint_with_clearance_mm':footprint(start),'end_footprint_with_clearance_mm':footprint(end),'expanded_nodes':expanded,'fixed_orientation_deg':a,'clearance_mm':clearance,'step_mm':step,'continuous_axis_translation_checked':True,'rotation_during_transport_checked':False})
 return result

def tools():
 return [{'name':'archjia_furniture_preflight','description':'Check the local 2D furniture footprint and fixed-orientation path backend; no native host or network.','inputSchema':{'type':'object','additionalProperties':False,'properties':{}},'annotations':{'readOnlyHint':True,'openWorldHint':False}},
 {'name':'archjia_furniture_check','description':'Read a millimetre furniture request, check exact oriented 2D footprints and bounded grid translation through door openings. Saves a local report; does not claim rotating transport, 3D lifting or legal clearance.','inputSchema':{'type':'object','additionalProperties':False,'required':['request_path'],'properties':{'request_path':{'type':'string'}}},'annotations':{'readOnlyHint':True,'openWorldHint':False}}]
def call(name,params,context):
 try:
  if name=='archjia_furniture_preflight':return preflight()
  if name!='archjia_furniture_check':raise ValueError('Unknown furniture tool')
  source=Path(params['request_path'])
  if not source.is_absolute() or source.suffix.lower()!='.json' or source.stat().st_size>2*1024*1024:raise ValueError('Use an absolute JSON request up to 2 MiB')
  from core.task_jobs import new_job
  raw=source.read_bytes();result=check(json.loads(raw.decode('utf-8-sig')));folder=new_job(context['root'],'furniture')
  result.update(input_sha256=hashlib.sha256(raw).hexdigest(),report_path=str(folder/'result.json'));(folder/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8');return result
 except (OSError,KeyError,TypeError,ValueError) as error:return {'ok':False,'code':'INVALID_FURNITURE_REQUEST','error':str(error)}
