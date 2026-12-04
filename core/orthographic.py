"""Independent orthographic drafting from the published snapshot contract.

This module is a new implementation. Its inputs are polygon faces, explicit
segments, object roles and view options; it does not load another compiler.
Cut intervals are established in each face's own plane. A bounding rectangle
is used only to position annotations, never to create model geometry.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math


SOURCE_SCHEMA = 'archjia-orthographic-source/1'
EPS = 1e-6
PLANAR_EPS = 1e-4
LIMIT = 100000
SCALES = (20, 25, 50, 75, 100, 125, 150, 200)
ROLES = ('geometry', 'wall', 'column', 'door', 'window', 'furniture',
         'equipment', 'grid', 'annotation')
LAYERS = [
    {'name': 'AJ-GEOMETRY', 'color': 7, 'lineweight': 25, 'purpose': 'Source geometry'},
    {'name': 'AJ-WALL', 'color': 7, 'lineweight': 35, 'purpose': 'Explicit wall role'},
    {'name': 'AJ-COLUMN', 'color': 7, 'lineweight': 35, 'purpose': 'Explicit column role'},
    {'name': 'AJ-DOOR', 'color': 3, 'lineweight': 18, 'purpose': 'Explicit door geometry'},
    {'name': 'AJ-WINDOW', 'color': 4, 'lineweight': 18, 'purpose': 'Explicit window geometry'},
    {'name': 'AJ-FURNITURE', 'color': 8, 'lineweight': 13, 'purpose': 'Explicit furniture geometry'},
    {'name': 'AJ-EQUIPMENT', 'color': 8, 'lineweight': 13, 'purpose': 'Explicit equipment geometry'},
    {'name': 'AJ-GRID', 'color': 1, 'lineweight': 13, 'purpose': 'Explicit grid geometry'},
    {'name': 'AJ-ANNOTATION', 'color': 7, 'lineweight': 13, 'purpose': 'Notes'},
    {'name': 'AJ-DIMENSION', 'color': 2, 'lineweight': 13, 'purpose': 'Source endpoint measurements'},
    {'name': 'AJ-TABLE', 'color': 7, 'lineweight': 18, 'purpose': 'Source register'},
    {'name': 'AJ-SHEET', 'color': 7, 'lineweight': 25, 'purpose': 'Title block'},
]


class OrthographicError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _fail(code, message):
    raise OrthographicError(code, message)


def _number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e9:
        _fail('INVALID_GEOMETRY', label + ' must be a finite number within 1e9 mm')
    return float(value)


def _point(value, label):
    if not isinstance(value, list) or len(value) != 3:
        _fail('INVALID_GEOMETRY', label + ' must have three coordinates')
    return [_number(x, label) for x in value]


def _identifier(value, label):
    if not isinstance(value, str) or not value or len(value) > 1000 or any(ord(c) < 32 for c in value):
        _fail('SOURCE_IDENTITY_MISSING', label + ' requires bounded text without control characters')
    return value


def _sub(a, b):
    return [x-y for x, y in zip(a, b)]


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def _lerp(a, b, t):
    return [x+(y-x)*t for x, y in zip(a, b)]


def _pairs(ring):
    return zip(ring, ring[1:]+ring[:1])


def _flat(p, drop):
    return [p[i] for i in range(3) if i != drop]


def _turn(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def _on_segment(p, a, b):
    length = math.dist(a, b)
    return (abs(_turn(a, b, p)) <= EPS*max(1., length)
            and all(min(a[i], b[i])-EPS <= p[i] <= max(a[i], b[i])+EPS for i in (0, 1)))


def _location(p, ring):
    """Return -1 outside, 0 on boundary, 1 inside using a horizontal ray."""
    inside = False
    for a, b in _pairs(ring):
        if _on_segment(p, a, b):
            return 0
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0]+(p[1]-a[1])*(b[0]-a[0])/(b[1]-a[1])
            if x > p[0]:
                inside = not inside
    return 1 if inside else -1


def _segments_touch(a, b, c, d):
    if any(_on_segment(p, u, v) for p, u, v in ((a,c,d),(b,c,d),(c,a,b),(d,a,b))):
        return True
    return (_turn(a,b,c)*_turn(a,b,d) < 0
            and _turn(c,d,a)*_turn(c,d,b) < 0)


def _valid_ring(ring):
    if len(ring) > 4000:
        _fail('GEOMETRY_COMPLEXITY_LIMIT', 'Split faces exceeding 4000 ring vertices before drafting')
    origin = ring[0]
    area2 = sum(_turn(origin,a,b) for a, b in _pairs(ring))
    if abs(area2) <= EPS:
        _fail('INVALID_GEOMETRY', 'Face ring has no area')
    edges = list(_pairs(ring))
    for i, (a, b) in enumerate(edges):
        if math.dist(a, b) <= EPS:
            _fail('INVALID_GEOMETRY', 'Face ring repeats a consecutive vertex')
        for j in range(i+1, len(edges)):
            if j == i+1 or (i == 0 and j == len(edges)-1):
                continue
            if _segments_touch(a, b, *edges[j]):
                _fail('INVALID_GEOMETRY', 'Face ring intersects itself')


def _rings_touch(first, second):
    return any(_segments_touch(a,b,c,d) for a,b in _pairs(first) for c,d in _pairs(second))


def _prepare_face(face):
    outer, holes = face.get('outer'), face.get('holes', [])
    if not isinstance(outer, list) or not isinstance(holes, list):
        _fail('INVALID_GEOMETRY', 'Face requires outer and optional holes arrays')
    rings = []
    for source_ring in [outer]+holes:
        if not isinstance(source_ring, list) or len(source_ring) < 3:
            _fail('INVALID_GEOMETRY', 'A face ring needs at least three vertices')
        ring = [_point(p, 'face vertex') for p in source_ring]
        # A repeated closing vertex is an accepted serialization of a ring.
        if len(ring) > 3 and math.dist(ring[0], ring[-1]) <= EPS:
            ring.pop()
        rings.append(ring)
    origin = rings[0][0]
    normal = None
    for a, b in zip(rings[0][1:], rings[0][2:]):
        candidate = _cross(_sub(a,origin), _sub(b,origin))
        length = math.sqrt(_dot(candidate,candidate))
        if length > EPS:
            normal = [x/length for x in candidate]
            break
    if normal is None:
        _fail('INVALID_GEOMETRY', 'Degenerate face has no plane')
    if any(abs(_dot(_sub(p,origin),normal)) > PLANAR_EPS for ring in rings for p in ring):
        _fail('INVALID_GEOMETRY', 'Face is not planar within 0.0001 mm')
    drop = max(range(3), key=lambda i: abs(normal[i]))
    local = [[_flat(p,drop) for p in ring] for ring in rings]
    for ring in local:
        _valid_ring(ring)
    for i, hole in enumerate(local[1:], 1):
        if _location(hole[0], local[0]) != 1 or _rings_touch(hole,local[0]):
            _fail('INVALID_GEOMETRY', 'Hole must lie strictly inside its face')
        for previous in local[1:i]:
            if (_rings_touch(hole, previous) or _location(hole[0],previous) >= 0
                    or _location(previous[0],hole) >= 0):
                _fail('INVALID_GEOMETRY', 'Face holes overlap or contain one another')
    return dict(face, rings=rings, normal=normal, drop=drop, local=local)


def _validate(snapshot, options):
    if not isinstance(snapshot, dict) or snapshot.get('schema') != SOURCE_SCHEMA:
        _fail('SNAPSHOT_SCHEMA_MISMATCH', 'Expected '+SOURCE_SCHEMA)
    if snapshot.get('units') != 'mm':
        _fail('UNITS_MISMATCH', 'Orthographic source must use millimetres')
    if not isinstance(options, dict):
        _fail('INVALID_VIEW', 'Drawing options must be an object')
    allowed = {'view','base_elevation_mm','cut_height_mm','section_axis','section_position_mm',
               'direction','project_title','output_scale','role_overrides'}
    if set(options)-allowed:
        _fail('INVALID_VIEW', 'Unknown drawing options: '+', '.join(sorted(set(options)-allowed)))
    opts = dict(view='plan', base_elevation_mm=0., cut_height_mm=1200., direction='front',
                output_scale=50, project_title='ArchJIA drawing')
    opts.update(options)
    if opts['view'] not in ('plan','section','elevation'):
        _fail('INVALID_VIEW', 'view must be plan, section or elevation')
    for key in ('base_elevation_mm','cut_height_mm','section_position_mm'):
        if key in opts:
            opts[key] = _number(opts[key], key)
    if opts['view'] == 'plan' and opts['cut_height_mm'] < opts['base_elevation_mm']:
        _fail('INVALID_VIEW', 'Plan cut height must be at or above its base')
    if opts.get('section_axis','x') not in ('x','y'):
        _fail('INVALID_VIEW', 'section_axis must be x or y')
    if opts['view'] == 'section' and ('section_axis' not in opts or 'section_position_mm' not in opts):
        _fail('INVALID_VIEW', 'Section requires section_axis and section_position_mm')
    if opts['direction'] not in ('front','right','back','left'):
        _fail('INVALID_VIEW', 'Invalid elevation direction')
    if type(opts['output_scale']) not in (int,float) or opts['output_scale'] not in SCALES:
        _fail('INVALID_VIEW', 'Unsupported output_scale')
    title = opts['project_title']
    if not isinstance(title,str) or len(title) > 160 or any(ord(c)<32 for c in title):
        _fail('INVALID_VIEW', 'project_title requires at most 160 printable characters')
    groups = {}
    objects = snapshot.get('objects', [])
    if not isinstance(objects,list) or len(objects)>LIMIT:
        _fail('INPUT_TOO_LARGE', 'Objects must be a bounded array')
    for obj in objects:
        if not isinstance(obj,dict):
            _fail('INVALID_GEOMETRY','Each object must be an object')
        ident = _identifier(obj.get('id'), 'object id')
        if ident in groups:
            _fail('SOURCE_IDENTITY_AMBIGUOUS','Duplicate object id')
        role = obj.get('semantic_role','geometry')
        if role not in ROLES:
            _fail('INVALID_ROLE_OVERRIDE','Unsupported semantic_role')
        groups[ident] = {'id':ident,'role':role,'basis':'explicit-semantic-role' if 'semantic_role' in obj else 'unclassified'}
    normalized = {'faces':[],'edges':[]}
    seen = set()
    total_vertices = 0
    for collection in normalized:
        items = snapshot.get(collection,[])
        if not isinstance(items,list) or len(items)>LIMIT:
            _fail('INPUT_TOO_LARGE','Geometry must be bounded arrays')
        for item in items:
            if not isinstance(item,dict):
                _fail('INVALID_GEOMETRY','Geometry record must be an object')
            ident = _identifier(item.get('id'),'primitive id')
            if ident in seen:
                _fail('SOURCE_IDENTITY_AMBIGUOUS','Primitive ids must be unique')
            seen.add(ident)
            object_id = _identifier(item.get('object_id',ident),'object reference')
            if object_id not in groups:
                # A source with no object hierarchy still has exact primitive identity.
                groups[object_id]={'id':object_id,'role':'geometry','basis':'unclassified'}
            entry = dict(item,id=ident,object_id=object_id)
            if collection == 'faces':
                entry = _prepare_face(entry)
                total_vertices += sum(len(r) for r in entry['rings'])
            else:
                entry['start_mm'] = _point(entry.get('start_mm'),'edge start')
                entry['end_mm'] = _point(entry.get('end_mm'),'edge end')
                if math.dist(entry['start_mm'],entry['end_mm']) <= EPS:
                    _fail('INVALID_GEOMETRY','Source edge has zero length')
                total_vertices += 2
            if total_vertices > LIMIT:
                _fail('INPUT_TOO_LARGE','Total geometry exceeds 100000 vertices')
            normalized[collection].append(entry)
    if not seen:
        _fail('NO_GEOMETRY','Source has no geometry')
    overrides = opts.get('role_overrides',{})
    if not isinstance(overrides,dict) or len(overrides)>10000:
        _fail('INVALID_ROLE_OVERRIDE','role_overrides must be a bounded object')
    for ident, role in overrides.items():
        if ident not in groups and ident not in seen or role not in ROLES:
            _fail('INVALID_ROLE_OVERRIDE','Override must bind a source object or primitive and supported role')
    for obj in groups.values():
        if obj['id'] in overrides:
            obj.update(role=overrides[obj['id']],basis='explicit-override')
    for items in normalized.values():
        for entry in items:
            entry['role']=overrides.get(entry['id'],groups[entry['object_id']]['role'])
    return normalized, groups, opts


def _project(point, opts):
    if opts['view'] == 'plan':
        return point[:2]
    if opts['view'] == 'section':
        return [point[1] if opts['section_axis']=='x' else point[0], point[2]]
    direction = opts['direction']
    horizontal = point[0] if direction in ('front','back') else point[1]
    return [-horizontal if direction in ('back','left') else horizontal,point[2]]


def _edge_derivation(item, a, b, method, **extra):
    return dict(primitive_id=item['id'], object_id=item['object_id'], method=method,
                start_world_mm=list(a),end_world_mm=list(b),**extra)


def _face_cut(face, axis, position, opening_gaps):
    """Split the intersection line by boundary events and test material intervals.

    Events retain their actual 3-D coordinates. A midpoint in each interval is
    tested against the face rings in the face's own 2-D plane. No assumption is
    made that a concave face or a face with holes has just two intersections.
    """
    rings = face['rings']
    distances = [abs(p[axis]-position) for ring in rings for p in ring]
    if max(distances) <= EPS:
        for ring_index, ring in enumerate(rings):
            for edge_index, (a,b) in enumerate(_pairs(ring)):
                yield a,b,_edge_derivation(face,a,b,'coplanar-face-boundary',ring_index=ring_index,edge_index=edge_index)
        return
    normal_to_cut = [0.,0.,0.]
    normal_to_cut[axis] = 1.
    direction = _cross(face['normal'],normal_to_cut)
    length = math.sqrt(_dot(direction,direction))
    if length <= 1e-12:
        return
    direction = [x/length for x in direction]
    events = []
    for ring_index, ring in enumerate(rings):
        for edge_index,(a,b) in enumerate(_pairs(ring)):
            da, db = a[axis]-position,b[axis]-position
            candidates = []
            if abs(da) <= EPS:
                candidates.append((a,0.))
            if abs(db) <= EPS:
                candidates.append((b,1.))
            if da*db < 0 and abs(da)>EPS and abs(db)>EPS:
                t = -da/(db-da)
                candidates.append((_lerp(a,b,t),t))
            for point,t in candidates:
                events.append((_dot(point,direction),list(point),dict(ring_index=ring_index,edge_index=edge_index,edge_parameter=t)))
    events.sort(key=lambda event:event[0])
    unique=[]
    for param,point,evidence in events:
        if unique and math.dist(point,unique[-1][1]) <= EPS:
            unique[-1][2].append(evidence)
        else:
            unique.append([param,point,[evidence]])
    for first,second in zip(unique,unique[1:]):
        a,b=first[1],second[1]
        if math.dist(a,b)<=EPS:
            continue
        midpoint=_flat(_lerp(a,b,.5),face['drop'])
        if _location(midpoint,face['local'][0]) < 0:
            continue
        # Hole boundary edges are material boundaries and remain drawable;
        # intervals strictly inside a hole contain no face material.
        inside_holes=[i for i,hole in enumerate(face['local'][1:]) if _location(midpoint,hole)>0]
        if inside_holes:
            opening_gaps.append(dict(source_id=face['id'],object_id=face['object_id'],
                hole_indices=inside_holes,classification='source-face-hole',
                start_world_mm=list(a),end_world_mm=list(b)))
            continue
        yield a,b,_edge_derivation(face,a,b,'face-plane-material-interval',
            cut_axis='xyz'[axis],cut_position_mm=position,
            start_boundary_events=first[2],end_boundary_events=second[2])


def _clip_band(edge, low, high):
    a,b=edge['start_mm'],edge['end_mm']
    delta=b[2]-a[2]
    if abs(delta)<=EPS:
        return (a,b,0.,1.) if low-EPS<=a[2]<=high+EPS else None
    first=(low-a[2])/delta
    second=(high-a[2])/delta
    lo=max(0.,min(first,second))
    hi=min(1.,max(first,second))
    if hi<=lo:
        return None
    return _lerp(a,b,lo),_lerp(a,b,hi),lo,hi


def _geometry(normalized,opts,opening_gaps):
    view=opts['view']
    axis=2 if view=='plan' else (0 if opts.get('section_axis')=='x' else 1)
    position=opts['cut_height_mm'] if view=='plan' else opts.get('section_position_mm',0.)
    for face in normalized['faces']:
        if view=='elevation':
            for ring_index,ring in enumerate(face['rings']):
                for edge_index,(a,b) in enumerate(_pairs(ring)):
                    yield face,a,b,_edge_derivation(face,a,b,'elevation-face-boundary',ring_index=ring_index,edge_index=edge_index)
        else:
            for a,b,evidence in _face_cut(face,axis,position,opening_gaps):
                yield face,a,b,evidence
    for edge in normalized['edges']:
        a,b=edge['start_mm'],edge['end_mm']
        if view=='elevation':
            yield edge,a,b,_edge_derivation(edge,a,b,'elevation-source-edge',source_parameters=[0.,1.])
        elif view=='plan':
            if edge['role'] in ('wall','column'):
                continue
            clipped=_clip_band(edge,opts['base_elevation_mm'],opts['cut_height_mm'])
            if clipped:
                a,b,lo,hi=clipped
                yield edge,a,b,_edge_derivation(edge,a,b,'plan-height-band-edge',source_parameters=[lo,hi])
        elif abs(a[axis]-position)<=EPS and abs(b[axis]-position)<=EPS:
            yield edge,a,b,_edge_derivation(edge,a,b,'section-coplanar-edge',source_parameters=[0.,1.])


def _canonical_segment(a,b):
    return tuple(sorted(tuple(round(x,6) for x in p) for p in (a,b)))


def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
                                    separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()


def _annotate(lines,provenance,groups,opts,opening_gaps):
    scale=opts['output_scale']
    height=2.5*scale
    offset=7.*scale
    entities=list(lines)
    dimensions=[]
    scope=[]
    measurements=[]
    for line in lines:
        a,b=line['start'],line['end']
        length=math.dist(a,b)
        ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
        kind='horizontal-source-edge-length' if abs(uy)<=EPS else 'vertical-source-edge-length' if abs(ux)<=EPS else 'aligned-source-edge-length'
        measurements.append((line['id'],a,b,{'entityId':line['id'],'point':'start'},
            {'entityId':line['id'],'point':'end'},kind,provenance[line['id']]['source_ids']))
    opening_scope=[]
    opening_seen=set()
    for gap in opening_gaps:
        a,b=_project(gap['start_world_mm'],opts),_project(gap['end_world_mm'],opts)
        if math.dist(a,b)<=EPS:
            continue
        key=(gap['source_id'],_canonical_segment(a,b))
        if key in opening_seen:
            continue
        opening_seen.add(key)
        refs=[]
        for endpoint in (a,b):
            ref=next(({'entityId':line['id'],'point':point} for line in lines
                if gap['source_id'] in provenance[line['id']]['source_ids']
                for point in ('start','end') if math.dist(endpoint,line[point])<=EPS),None)
            refs.append(ref)
        if all(refs):
            endpoints={line['id']:line for line in lines}
            a=list(endpoints[refs[0]['entityId']][refs[0]['point']])
            b=list(endpoints[refs[1]['entityId']][refs[1]['point']])
        record=dict(gap,projected_start_mm=a,projected_end_mm=b,
            width_mm=math.dist(a,b),dimension_created=all(refs))
        opening_scope.append(record)
        if all(refs):
            measurements.append((None,a,b,refs[0],refs[1],'opening-source-gap-width',[gap['source_id']]))
    for index,(source_line,a,b,start_ref,end_ref,measurement,source_ids) in enumerate(measurements,1):
        length=math.dist(a,b)
        ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
        annotation_offset=offset*(1.7 if measurement=='opening-source-gap-width' else 1.)
        line_point=[(a[0]+b[0])/2-uy*annotation_offset,(a[1]+b[1])/2+ux*annotation_offset]
        ident='dim-'+str(index)
        entities.append({'id':ident,'type':'dimension','layer':'AJ-DIMENSION','semanticRole':'dimension',
            'start':list(a),'end':list(b),'linePoint':line_point,'startReference':start_ref,
            'endReference':end_ref,'dimensionClass':measurement,'textHeight':height,'displayPrecision':0})
        dimensions.append({'id':'measurement-'+str(index),'kind':'distance','value':length,'units':'mm',
            'start':dict(start_ref),'end':dict(end_ref),'toleranceMm':.001,
            'evidence':{'status':'confirmed','source':'Exact derived endpoints '+start_ref['entityId']+' / '+end_ref['entityId']+'; model evidence, not a field measurement'}})
        scope.append({'entity_id':ident,'source_entity_id':source_line,'kind':measurement,'value_mm':length,
            'covers_projected_bounds':False,'start_reference':dict(start_ref),'end_reference':dict(end_ref)})
        provenance[ident]={'measured_source_ids':list(source_ids),
            'derived_from':list(dict.fromkeys([start_ref['entityId'],end_ref['entityId']])),
            'method':'euclidean-distance-of-derived-endpoints',
            'start_reference':dict(start_ref),'end_reference':dict(end_ref)}
    # Bounds organize the drawing furniture only; measured endpoints above come
    # exclusively from lines, never from these extrema.
    points=[p for line in lines for p in (line['start'],line['end'])]
    left=min(p[0] for p in points)
    right=max(p[0] for p in points)
    bottom=min(p[1] for p in points)
    top=max(p[1] for p in points)
    entities.append({'id':'view-note','type':'text','layer':'AJ-ANNOTATION','point':[left,top+offset*2],
        'text':opts['project_title']+' | '+opts['view']+' | 1:'+format(scale,'g'), 'height':height})
    entities.append({'id':'evidence-note','type':'text','layer':'AJ-ANNOTATION','point':[left,top+offset],
        'text':'Model geometry evidence; review dimensions, visibility and construction requirements.', 'height':height})
    rows=[['Source object','Role','Derived lines']]
    for object_id,obj in groups.items():
        count=sum(object_id in provenance[line['id']]['object_ids'] for line in lines)
        if count:
            actual_roles=sorted({role for line in lines
                if object_id in provenance[line['id']]['object_ids']
                for role in provenance[line['id']]['roles']})
            rows.append([object_id,', '.join(actual_roles),str(count)])
    cells=[{'row':r,'column':c,'text':text} for r,row in enumerate(rows) for c,text in enumerate(row)]
    entities.append({'id':'source-register','type':'table','layer':'AJ-TABLE','origin':[right+offset*3,bottom],
        'rows':len(rows),'columnWidths':[height*15,height*9,height*8],'rowHeight':height*2.2,
        'textHeight':height,'cells':cells})
    entities.append({'id':'drawing-title','type':'titleBlock','layer':'AJ-SHEET',
        'origin':[left,bottom-offset*8],'width':max(right-left,height*44),'height':height*11,
        'textHeight':height,'fields':[{'label':'Project','value':opts['project_title']},
        {'label':'View','value':opts['view']},{'label':'Output scale','value':'1:'+format(scale,'g')},
        {'label':'Evidence','value':'Source model; construction review required'}]})
    return entities,dimensions,scope,opening_scope


def compile_snapshot(snapshot, options=None):
    """Compile public polygon/edge input to editable drawing and provenance.

    The returned ImagePlan 1.0-shaped plan is an interchange result for the
    current independent native adapter. Model geometry is not modified by this
    module. Source dimensions describe measurements of the exact derived lines.
    """
    normalized,groups,opts=_validate(snapshot,{} if options is None else options)
    entities=[]
    provenance={}
    merged={}
    opening_gaps=[]
    for primitive,world_a,world_b,evidence in _geometry(normalized,opts,opening_gaps):
        a,b=_project(world_a,opts),_project(world_b,opts)
        if math.dist(a,b)<=EPS:
            continue
        key=(primitive['role'],_canonical_segment(a,b))
        if key not in merged:
            ident='line-'+str(len(entities)+1)
            line={'id':ident,'type':'line','start':a,'end':b,
                  'semanticRole':primitive['role'],'layer':'AJ-'+primitive['role'].upper()}
            entities.append(line)
            provenance[ident]={'source_ids':[],'object_ids':[],'roles':[],'derivations':[],'method':'real-source-projection'}
            merged[key]=ident
        ident=merged[key]
        row=provenance[ident]
        for field,value in (('source_ids',primitive['id']),('object_ids',primitive['object_id']),('roles',primitive['role'])):
            if value not in row[field]:
                row[field].append(value)
        row['derivations'].append(evidence)
    if not entities:
        _fail('EMPTY_PROJECTION','No nondegenerate source geometry intersects this view')
    if len(entities)>5000:
        _fail('DRAWING_COMPLEXITY_LIMIT','Split views exceeding 5000 unique derived segments')
    # Keep table generation and source-dimension reconciliation bounded.
    used_objects={obj for row in provenance.values() for obj in row['object_ids']}
    if len(used_objects)>999:
        _fail('DRAWING_COMPLEXITY_LIMIT','Split source tables exceeding 999 used objects')
    all_entities,dimensions,scope,opening_scope=_annotate(entities,provenance,groups,opts,opening_gaps)
    if len(dimensions)>10000:
        _fail('DRAWING_COMPLEXITY_LIMIT','Split views exceeding 10000 source measurements')
    plane={'view':opts['view'],'base_elevation_mm':opts['base_elevation_mm'],
           'vertical_coordinates':'absolute-world-z','direction':opts['direction']}
    if opts['view']=='plan':
        plane.update(axis='z',position_mm=opts['cut_height_mm'],height_band_mm=[opts['base_elevation_mm'],opts['cut_height_mm']])
    elif opts['view']=='section':
        plane.update(axis=opts['section_axis'],position_mm=opts['section_position_mm'])
    else:
        plane.update(axis='y' if opts['direction'] in ('front','back') else 'x',position_mm=None)
    limits=['Elevation is a full boundary projection without hidden-line removal.',
            'Door/window roles preserve exported geometry; no hinge or swing is inferred.',
            'Measurements describe source geometry, not site survey or construction approval.',
            'Annotation layout is deterministic; dense views can require manual drafting review.',
            'Source records without an explicit semantic role remain geometry.']
    plan={'schemaVersion':'1.0','metadata':{'units':'mm','title':opts['project_title']},
          'drawingSettings':{'outputScale':opts['output_scale'],'modelSpaceScale':1},
          'calibration':{'mode':'measured-source'},'entities':all_entities,
          'sourceDimensions':dimensions,'layers':copy.deepcopy(LAYERS),
          'assumptions':[{'statement':text} for text in limits]}
    analysis={'schema_version':'archjia-orthographic-analysis/1','plane':plane,
              'verifiedForConstructionUse':False,'role_assignments':list(groups.values()),
              'primitive_role_assignments':[{'source_id':entry['id'],'object_id':entry['object_id'],'role':entry['role']}
                  for items in normalized.values() for entry in items],
              'dimension_scope':scope,'projected_line_count':len(entities),
              'opening_scope':opening_scope,
              'source_face_count':len(normalized['faces']),'source_edge_count':len(normalized['edges']),
              'limitations':limits}
    return {'plan':plan,'analysis':analysis,'provenance':{
        'schema_version':'archjia-orthographic-provenance/1','source_sha256':_hash(snapshot),
        'options_sha256':_hash(opts),'entities':provenance,
        'source':copy.deepcopy(snapshot.get('source',{})),
        'implementation':'ArchJIA independent face-plane interval drafting'}}
