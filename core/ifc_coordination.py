"""Trace IFC data issues to element GUIDs and compare reviewed exports."""
from collections import Counter
import hashlib
import math
from pathlib import Path
from core.task_jobs import ordinary
from core.spatial_exchange import sha, read, label


def review(ifc_path, revision, required_guids=None, require_mapping=False, previous_report_path=None):
    import ifcopenshell
    from ifcopenshell.util import element, placement, unit
    path = ordinary(Path(ifc_path).absolute())
    if path.suffix.lower()!='.ifc' or not path.is_file() or path.stat().st_size > 256*1024*1024:
        raise ValueError('Select an IFC file of at most 256 MiB')
    label(revision)
    digest = sha(path)
    model = ifcopenshell.open(str(path))
    projects = model.by_type('IfcProject')
    if len(projects)!=1 or projects[0].UnitsInContext is None:
        raise ValueError('Identify one IFC project with explicit units')
    length_units = [u for u in projects[0].UnitsInContext.Units if getattr(u,'UnitType',None)=='LENGTHUNIT']
    if len(length_units)!=1:
        raise ValueError('Use one explicit project length unit')
    factor = float(unit.calculate_unit_scale(model))*1000.
    if not math.isfinite(factor) or factor<=0:
        raise ValueError('Invalid IFC project length scale')
    roots = model.by_type('IfcRoot')
    if len(roots)>100000:
        raise ValueError('Review a selected IFC export with at most 100,000 rooted records')
    issues = []
    def issue(code, guid, message, step_ids):
        key = hashlib.sha256((code+'|'+str(guid)).encode()).hexdigest()[:20]
        issues.append({'id':key,'code':code,'guid':guid,'step_ids':step_ids,'message':message,
                       'revision':revision,'source_sha256':digest,'status':'open'})
    groups = {}
    for obj in roots:
        groups.setdefault(obj.GlobalId,[]).append(obj)
    for guid,objects in groups.items():
        try:
            ifcopenshell.guid.expand(guid)
            valid = isinstance(guid,str) and len(guid)==22
        except (TypeError,ValueError,IndexError):
            valid = False
        if not valid:
            issue('INVALID_GUID',guid,'Invalid element identity',[obj.id() for obj in objects])
        if len(objects)>1:
            issue('DUPLICATE_GUID',guid,'Several rooted records use the same GUID',[obj.id() for obj in objects])
    if required_guids is not None and (not isinstance(required_guids,list) or len(required_guids)>10000):
        raise ValueError('Use a bounded list of required IFC GUIDs')
    for guid in dict.fromkeys(required_guids or []):
        label(guid)
        if guid not in groups:
            issue('REQUIRED_GUID_MISSING',guid,'An explicitly tracked element disappeared',[])
    records, mapped = [], {}
    for obj in model.by_type('IfcElement'):
        container = element.get_container(obj)
        row = {'guid':obj.GlobalId,'step_id':obj.id(),'class':obj.is_a(),'name':obj.Name,
               'container_guid':container.GlobalId if container is not None else None,
               'container_class':container.is_a() if container is not None else None}
        if container is None and not obj.is_a('IfcFeatureElement'):
            issue('SPATIAL_CONTAINER_MISSING',obj.GlobalId,'Review the element spatial/decomposition relationship',[obj.id()])
        if obj.ObjectPlacement is None:
            issue('PLACEMENT_MISSING',obj.GlobalId,'Element has no explicit placement',[obj.id()])
        else:
            try:
                matrix = placement.get_local_placement(obj.ObjectPlacement)
                xyz = [float(matrix[i,3])*factor for i in range(3)]
                if not all(math.isfinite(x) for x in xyz):
                    raise ValueError('Nonfinite placement')
                row['origin_project_mm'] = xyz
            except (AttributeError,TypeError,ValueError,RuntimeError):
                issue('PLACEMENT_INVALID',obj.GlobalId,'Placement could not be resolved',[obj.id()])
        properties = element.get_psets(obj).get('Pset_ArchJIA',{})
        source_id = properties.get('SourceId')
        actual_revision = properties.get('Revision')
        if source_id:
            row['source_id'] = source_id
            mapped.setdefault(str(source_id),[]).append(obj)
        if require_mapping and (not isinstance(source_id,str) or not source_id.strip()):
            issue('SOURCE_ID_MISSING',obj.GlobalId,'A selected coordination profile requires Pset_ArchJIA.SourceId',[obj.id()])
        if (actual_revision is not None or require_mapping) and actual_revision!=revision:
            issue('REVISION_MISMATCH',obj.GlobalId,'The mapped element revision differs from this delivery',[obj.id()])
        records.append(row)
    for key,objects in mapped.items():
        if len(objects)>1:
            issue('SOURCE_ID_DUPLICATED',sorted(obj.GlobalId for obj in objects)[0],
                  'Several IFC elements use one project source ID',[obj.id() for obj in objects])
            issues[-1]['source_id'] = key
    if sha(path)!=digest:
        raise ValueError('IFC changed during review')
    result = {'ok':True,'valid':not issues,'schema_version':'archjia-ifc-issues/1','revision':revision,
              'project_guid':projects[0].GlobalId,'source_sha256':digest,'ifc_schema':model.schema,
              'native_unit_to_mm':factor,'elements':records,'issue_count':len(issues),'issues':issues,
              'counts_by_rule':dict(Counter(i['code'] for i in issues)),
              'scope':'Exported IFC identity, unit, project-local placement and relationship data. MapConversion/georeferencing, geometry clashes, building-code compliance and current native app state require their own checks.'}
    if previous_report_path:
        previous,_ = read(previous_report_path)
        if previous.get('schema_version')!='archjia-ifc-issues/1' or previous.get('project_guid')!=result['project_guid']:
            raise ValueError('Compare issue reports from the same IFC project')
        old = {r['id'] for r in previous['issues']}
        current = {r['id'] for r in issues}
        result['comparison'] = {'previous_revision':previous['revision'],'new_issue_ids':sorted(current-old),
                                'persisting_issue_ids':sorted(current&old),'no_longer_observed_ids':sorted(old-current),
                                'resolution_review_required':True}
    return result
