"""Check a selected project scope across exported coordinate and identity records."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
from core.task_jobs import ordinary

SCHEMA = 'archjia-coordinate-exchange/1'
HOSTS = ('cad', 'sketchup', 'rhino', 'blender', 'revit')
UNIT_MM = {'mm': 1., 'cm': 10., 'm': 1000., 'in': 25.4, 'ft': 304.8}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e9:
        raise ValueError('Use finite coordinates within 1e9')
    return float(value)


def point(value):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError('Use three explicit XYZ coordinates')
    return [number(n) for n in value]


def label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 160 or any(ord(c) < 32 for c in value):
        raise ValueError('Use bounded nonblank identifiers')
    return value


def fields(value, required, optional=()):
    if not isinstance(value, dict) or set(value)-set(required)-set(optional) or set(required)-set(value):
        raise ValueError('Missing or unexpected exchange fields')


def index(rows, key):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError('Use a nonempty bounded record list')
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('Expected named records')
        name = label(row.get(key))
        if name in result:
            raise ValueError('Duplicate ' + key + ': ' + name)
        result[name] = row
    return result


def read(path):
    path = ordinary(Path(path).absolute())
    raw = path.read_bytes()
    if len(raw) > 4*1024*1024:
        raise ValueError('JSON input exceeds 4 MiB')
    def unique(items):
        result = {}
        for k,v in items:
            if k in result:
                raise ValueError('Duplicate JSON field: ' + k)
            result[k] = v
        return result
    value = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique,
                       parse_constant=lambda v: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
    return value, {'path': str(path), 'sha256': hashlib.sha256(raw).hexdigest()}


def reference(ref, base, checked):
    fields(ref, ('path', 'sha256'))
    if not isinstance(ref['path'], str) or not isinstance(ref['sha256'], str) or len(ref['sha256']) != 64:
        raise ValueError('Use a path and complete SHA-256')
    path = Path(ref['path'])
    if not path.is_absolute():
        path = base/path
    path = ordinary(path.absolute())
    if not path.is_file() or path.stat().st_size > 64*1024*1024:
        raise ValueError('Missing or oversized referenced artifact')
    digest = sha(path)
    if digest != ref['sha256']:
        raise ValueError('Referenced bytes changed: ' + str(path))
    checked.append({'path': str(path), 'sha256': digest})
    return path


def verify_files(records):
    for row in records:
        if sha(ordinary(Path(row['path']))) != row['sha256']:
            raise ValueError('An input changed during the coordinate check')


def transform_matrix(value):
    if not isinstance(value, list) or len(value) != 4 or any(not isinstance(r,list) or len(r)!=4 for r in value):
        raise ValueError('Use a row-major 4 by 4 transform')
    matrix = [[number(v) for v in row] for row in value]
    if matrix[3] != [0., 0., 0., 1.]:
        raise ValueError('An affine transform must end with [0,0,0,1]')
    for i in range(3):
        for j in range(3):
            dot = sum(matrix[k][i]*matrix[k][j] for k in range(3))
            if abs(dot-(1. if i==j else 0.)) > 1e-6:
                raise ValueError('Use a rigid transform; length scaling belongs in units')
    a,b,c = [row[:3] for row in matrix[:3]]
    determinant = a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0])
    return matrix, determinant


def project(point_local, matrix, unit):
    v = [v*UNIT_MM[unit] for v in point(point_local)]+[1.]
    return [sum(row[k]*v[k] for k in range(4)) for row in matrix[:3]]


def independent(points, mode):
    # Origin plus two distinct directions are sufficient for a floor-plan check.
    a = points[0]
    vectors = [[x-y for x,y in zip(p,a)] for p in points[1:]]
    b = next((v for v in vectors if math.sqrt(sum(x*x for x in v)) > 1e-6),None)
    if b is None:
        return False
    for c in vectors:
        cross = [b[1]*c[2]-b[2]*c[1], b[2]*c[0]-b[0]*c[2], b[0]*c[1]-b[1]*c[0]]
        length = math.sqrt(sum(v*v for v in cross))
        if length > 1e-6:
            return mode=='planar' or any(abs(sum(x*y for x,y in zip(cross,d))) > length*1e-6 for d in vectors)
    return False


def check(path):
    path = ordinary(Path(path).absolute())
    data, receipt = read(path)
    fields(data, ('schema_version','revision','source','anchors_mm','elements','hosts','tolerance_mm'))
    if data['schema_version'] != SCHEMA:
        raise ValueError('Unsupported coordinate exchange version')
    revision = label(data['revision'])
    tolerance = number(data['tolerance_mm'])
    if not 0 < tolerance <= 100:
        raise ValueError('Use a project tolerance above zero and at most 100 mm')
    checked = [receipt]
    reference(data['source'], path.parent, checked)
    anchors = index(data['anchors_mm'], 'id')
    for row in anchors.values():
        fields(row, ('id','point'))
        point(row['point'])
    elements = index(data['elements'], 'source_id')
    for row in elements.values():
        fields(row, ('source_id',), ('level_id','material_key','category'))
        for key,value in row.items():
            label(value)
    hosts = index(data['hosts'], 'host')
    if set(hosts)-set(HOSTS):
        raise ValueError('Unknown host')
    issues, results = [], []
    for host,frame in hosts.items():
        fields(frame, ('host','units','to_project_mm','mode','observation'))
        if frame['units'] not in UNIT_MM or frame['mode'] not in ('planar','spatial'):
            raise ValueError('Expected explicit host units and planar/spatial mode')
        matrix,determinant = transform_matrix(frame['to_project_mm'])
        if determinant < 0:
            issues.append({'host':host,'code':'MIRRORED_FRAME'})
        observed_path = reference(frame['observation'],path.parent,checked)
        observed, actual_ref = read(observed_path)
        if actual_ref['sha256'] != frame['observation']['sha256']:
            raise ValueError('Observation changed while reading')
        fields(observed, ('host','revision','source_sha256','reader','document','anchors','elements'))
        if observed['host'] != host or observed['revision'] != revision or observed['source_sha256'] != data['source']['sha256']:
            issues.append({'host':host,'code':'STALE_OR_FOREIGN_REVISION'})
        if observed['reader'] not in ('native-api','file-sdk','declared','synthetic'):
            raise ValueError('Identify how observations were obtained')
        if not isinstance(observed['document'],dict) or not observed['document']:
            raise ValueError('Record the actual document/file identity')
        document=observed['document']
        if observed['reader']=='native-api':
            fields(document,('path','process_id','document_key'))
            if not isinstance(document['path'],str) or type(document['process_id']) is not int or document['process_id']<=0:
                raise ValueError('Native observations require the actual process and document identity')
            key=document['document_key']
            if not isinstance(key,str) or len(key)!=64 or any(c not in '0123456789abcdef' for c in key):
                raise ValueError('Native observations require the complete document key')
        elif observed['reader']=='file-sdk':
            fields(document,('path','file_sha256'))
            if not isinstance(document['path'],str) or not Path(document['path']).is_absolute():
                raise ValueError('Use the absolute SDK-observed model path')
            file=ordinary(Path(document['path']).absolute())
            if not file.is_file() or sha(file)!=document['file_sha256']:
                raise ValueError('The SDK-observed model file has changed')
        measured = index(observed['anchors'],'id')
        comparable = []
        maximum = 0.
        for key,row in measured.items():
            fields(row,('id','point'))
            if key not in anchors:
                raise ValueError('Observation names an unknown control point')
            target = point(anchors[key]['point'])
            actual = project(row['point'],matrix,frame['units'])
            error = math.dist(target,actual)
            maximum = max(error,maximum)
            comparable.append(target)
            if error > tolerance:
                issues.append({'host':host,'code':'ANCHOR_OFFSET','anchor':key,'error_mm':error})
        if not independent(comparable,frame['mode']):
            issues.append({'host':host,'code':'INSUFFICIENT_CONTROL_GEOMETRY'})
        native = index(observed['elements'],'source_id')
        used = set()
        for source_id,expected in elements.items():
            current = native.get(source_id)
            if current is None:
                issues.append({'host':host,'code':'MISSING_SOURCE_ID','source_id':source_id})
                continue
            fields(current,('source_id','native_ids'),('level_id','material_key','category'))
            if not isinstance(current['native_ids'],list) or not 1 <= len(current['native_ids']) <= 1000:
                raise ValueError('Provide the actual native identifiers')
            for ident in current['native_ids']:
                ident = label(ident)
                if ident in used:
                    issues.append({'host':host,'code':'NATIVE_ID_REUSED','native_id':ident})
                used.add(ident)
            for key,value in expected.items():
                if key!='source_id' and current.get(key)!=value:
                    issues.append({'host':host,'code':'ELEMENT_METADATA_MISMATCH','source_id':source_id,'field':key})
        for key in native.keys()-elements.keys():
            issues.append({'host':host,'code':'UNEXPECTED_SOURCE_ID','source_id':key})
        results.append({'host':host,'reader_declared':observed['reader'],'document':document,'mode':frame['mode'],
                        'unit_to_mm':UNIT_MM[frame['units']],'control_points':len(comparable),
                        'max_error_mm':maximum,'elements_compared':len(elements)})
    verify_files(checked)
    return {'ok':not issues,'schema_version':'archjia-coordinate-review/1','revision':revision,
            'source_sha256':data['source']['sha256'],'hosts':results,'issues':issues,'input_files':checked,
            'native_execution_independently_verified':False,
            'scope':'Numeric agreement of the selected, hash-bound export/observation records. Refresh native reads separately; this does not authenticate who produced a record or prove arbitrary BIM synchronization.'}


def example(output_dir, confirmed=False):
    if confirmed is not True:
        raise ValueError('Confirm creation of a new teaching case')
    folder = ordinary(Path(output_dir).absolute())
    folder.mkdir(parents=True,exist_ok=False)
    def save(name,value):
        file = folder/name
        with file.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
        return {'path':name,'sha256':sha(file)}
    source = save('shared-model.json',{'kind':'synthetic teaching case','revision':'R01',
                                       'size_mm':[8000,4200,6000]})
    controls = [[0.,0.,0.],[8000.,0.,0.],[0.,4200.,0.],[0.,0.,6000.]]
    anchors = [{'id':name,'point':p} for name,p in zip(('origin','axis-x','axis-y','height'),controls)]
    elements = [{'source_id':'wall-south','level_id':'L01','material_key':'stone','category':'wall'}]
    frames = []
    for host,unit in zip(HOSTS,('mm','in','mm','m','ft')):
        matrix = [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]
        mode = 'planar' if host=='cad' else 'spatial'
        points = controls[:3] if mode=='planar' else controls
        if host=='rhino':
            matrix = [[0,-1,0,1200],[1,0,0,-600],[0,0,1,0],[0,0,0,1]]
            measured = [[p[1]+600,1200-p[0],p[2]] for p in points]
        else:
            measured = [[v/UNIT_MM[unit] for v in p] for p in points]
        exported = {'host':host,'revision':'R01','source_sha256':source['sha256'],'reader':'synthetic',
                    'document':{'teaching_case':True},
                    'anchors':[{'id':a['id'],'point':p} for a,p in zip(anchors,measured)],
                    'elements':[{**elements[0],'native_ids':[host+'-example-1']}]}
        ref = save(host+'-observation.json',exported)
        frames.append({'host':host,'units':unit,'mode':mode,'to_project_mm':matrix,'observation':ref})
    save('exchange.json',{'schema_version':SCHEMA,'revision':'R01','source':source,
                         'anchors_mm':anchors,'elements':elements,'hosts':frames,'tolerance_mm':.5})
    result = check(folder/'exchange.json')
    save('review.json',result)
    return {'ok':result['ok'],'exchange_path':str(folder/'exchange.json'),'review_path':str(folder/'review.json'),
            'synthetic_case':True,'hosts_executed':False}
