"""Explicit property/units profiles with real IDS validation.

No IFC is changed. Thresholds in the standard case are illustrative project
information requirements, never an architectural or safety certification.
"""
from __future__ import annotations
import argparse,hashlib,json,math,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'runtime/interop-site')]

def sha(path):
 with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with path.open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
def libraries():
 import ifcopenshell
 from ifctester import ids
 from ifcopenshell.util import element,unit
 return ifcopenshell,ids,element,unit
def preflight():
 try:
  ifcopenshell,ids,_,_=libraries()
  return {'ok':True,'status':'DEPENDENCIES_AVAILABLE','ifcopenshell_version':ifcopenshell.version,'ifctester_source':ids.__file__,'profile_check_executed':False,'geometry_clashes_checked':False,'building_code_certification':False}
 except ImportError:
  return {'ok':False,'status':'DEPENDENCY_MISSING','missing_capability':'IFC profile needs matching interop optional pack (IfcOpenShell / IfcTester)','profile_check_executed':False,'geometry_clashes_checked':False}
def profile_spec(profile):
 if not isinstance(profile,dict) or profile.get('schema_version')!='archjia-ifc-profile/1':raise ValueError('Expected archjia-ifc-profile/1')
 if set(profile)-{'schema_version','title','entity','fields'}:raise ValueError('Unknown profile fields')
 title=profile.get('title','ArchJIA information profile')
 if not isinstance(title,str) or not title.strip() or len(title)>160:raise ValueError('Use a short nonempty profile title up to 160 characters')
 if profile.get('entity') not in ('IfcSpace','IfcWall','IfcDoor','IfcWindow'):raise ValueError('Unsupported explicit IFC class')
 fields=profile.get('fields')
 if not isinstance(fields,list) or not fields or len(fields)>100:raise ValueError('Use 1..100 property fields')
 seen=set()
 for field in fields:
  if not isinstance(field,dict) or not all(isinstance(field.get(k),str) and field[k].strip() for k in ('key','pset','property','data_type','target_unit')):raise ValueError('Each field needs key/pset/property/data_type/target_unit')
  if set(field)-{'key','pset','property','data_type','target_unit','minimum','maximum'}:raise ValueError('Unknown property field; check threshold spelling')
  if field['key'] in seen:raise ValueError('Duplicate canonical field key')
  seen.add(field['key'])
  if (field['data_type'],field['target_unit']) not in (('IfcLengthMeasure','mm'),('IfcAreaMeasure','m2')):raise ValueError('Only explicit length-mm and area-m2 measures are supported')
  for name in ('minimum','maximum'):
   if name in field and (type(field[name]) not in (int,float) or not math.isfinite(field[name])):raise ValueError('Thresholds must be finite numbers')
  if field.get('minimum',-math.inf)>field.get('maximum',math.inf):raise ValueError('Thresholds are inverted')
 return profile
def prepare_ids(profile,path):
 _,ids,_,_=libraries();profile_spec(profile)
 document=ids.Ids(title=profile.get('title','ArchJIA project information profile'))
 spec=ids.Specification(name='Explicit class and canonical project properties',ifcVersion=['IFC4','IFC4X3_ADD2'])
 spec.applicability.append(ids.Entity(name=profile['entity'].upper()))
 spec.requirements.append(ids.Attribute(name='Name'))
 for field in profile['fields']:
  factor=1000 if field['target_unit']=='mm' else 1
  options={term:field[name]/factor for name,term in (('minimum','minInclusive'),('maximum','maxInclusive')) if name in field}
  value=ids.Restriction(options,base='double') if options else None
  spec.requirements.append(ids.Property(propertySet=field['pset'],baseName=field['property'],dataType=field['data_type'].upper(),value=value))
 document.specifications.append(spec)
 path=Path(path)
 if not path.is_absolute() or path.exists():raise ValueError('Use a NEW absolute IDS path')
 path.parent.mkdir(parents=True,exist_ok=True);document.to_xml(str(path));return document
def inspect(ifc_path,profile,output):
 ifcopenshell,ids,element,unit=libraries();profile_spec(profile)
 source=Path(ifc_path)
 if not source.is_absolute() or source.suffix.lower()!='.ifc' or not source.is_file():raise ValueError('Expected absolute IFC input')
 if source.stat().st_size>256*1024*1024:raise ValueError('IFC exceeds 256MiB')
 output=Path(output)
 if not output.is_absolute() or output.exists():raise ValueError('Use a NEW absolute output directory')
 raw=source.read_bytes();before=hashlib.sha256(raw).hexdigest();output.mkdir(parents=True)
 snapshot=output/'input.ifc';snapshot.write_bytes(raw);model=ifcopenshell.open(str(snapshot))
 ids_path=output/'requirements.ids';document=prepare_ids(profile,ids_path);document.validate(model)
 rows=[]
 for entity in model.by_type(profile['entity']):
  values=[]
  for field in profile['fields']:
   row={'key':field['key'],'property_set':field['pset'],'property':field['property'],'target_unit':field['target_unit'],'ok':False}
   try:
    prop=element.get_pset(entity,field['pset'],field['property'],verbose=True)
    if not isinstance(prop,dict) or 'id' not in prop:raise ValueError('MISSING_PROPERTY')
    prop_entity=model.by_id(prop['id'])
    if not prop_entity.is_a('IfcPropertySingleValue') or prop_entity.NominalValue is None:raise ValueError('ONLY_SINGLE_VALUE_PROPERTY_SUPPORTED')
    nominal=prop_entity.NominalValue
    if nominal.is_a()!=field['data_type']:raise ValueError('DATA_TYPE_MISMATCH')
    raw=nominal.wrappedValue
    if type(raw) not in (int,float) or not math.isfinite(raw):raise ValueError('INVALID_NUMERIC_VALUE')
    source_unit=unit.get_property_unit(prop_entity,model)
    if source_unit is None:raise ValueError('MISSING_UNIT_NO_ASSUMPTION')
    expected='LENGTHUNIT' if field['target_unit']=='mm' else 'AREAUNIT'
    if getattr(source_unit,'UnitType',None)!=expected:raise ValueError('UNIT_TYPE_MISMATCH')
    factor=unit.get_unit_scale(source_unit)*(1000 if field['target_unit']=='mm' else 1)
    normalized=raw*factor
    if not math.isfinite(normalized):raise ValueError('INVALID_CONVERSION')
    passes=field.get('minimum',-math.inf)<=normalized<=field.get('maximum',math.inf)
    row.update(ok=passes,raw_value=raw,data_type=nominal.is_a(),source_unit={'class':source_unit.is_a(),'type':source_unit.UnitType,'name':getattr(source_unit,'Name',None),'prefix':getattr(source_unit,'Prefix',None)},normalized_value=normalized,conversion_factor=factor)
    if not passes:row['error']='PROJECT_THRESHOLD_FAILED'
   except Exception as error:row['error']=str(error)
   values.append(row)
  rows.append({'global_id':entity.GlobalId,'ifc_class':entity.is_a(),'name':entity.Name,'properties':values,'ok':bool(entity.Name) and all(r['ok'] for r in values)})
 unchanged=sha(source)==before
 result={'schema_version':'archjia-ifc-profile-result/1','ok':unchanged,'profile_valid':bool(rows) and all(r['ok'] for r in rows),'source_sha256':before,'source_unchanged':unchanged,'source_snapshot_path':str(snapshot),'source_snapshot_sha256':sha(snapshot),'profile_semantics_sha256':hashlib.sha256(json.dumps(profile,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest(),'ids_path':str(ids_path),'ids_sha256':sha(ids_path),'ids_passed':all(s.status for s in document.specifications),'entities':rows,'ifc_schema':model.schema,'geometry_clashes_checked':False,'building_code_certification':False,'unit_policy':'Property explicit unit overrides project units. Missing/unsupported units fail; no silent millimetre assumption.'}
 result['overall_valid']=unchanged and result['profile_valid'] and result['ids_passed']
 if not unchanged:result['status']='SOURCE_CHANGED_DURING_INSPECTION'
 result['separate_evidence']='IDS and explicit unit mapping are reported separately; mapping may reject absent units even when an IDS numeric facet accepts the raw value.'
 write(output/'report.json',result);return result
def standard_case(folder):
 ifcopenshell,_,_,_=libraries();folder=Path(folder);folder.mkdir(parents=True,exist_ok=False)
 profile={'schema_version':'archjia-ifc-profile/1','title':'Illustrative room information acceptance','entity':'IfcSpace','fields':[{'key':'clear_height_mm','pset':'ArchJIA_Space','property':'ClearHeight','data_type':'IfcLengthMeasure','target_unit':'mm','minimum':2400,'maximum':4000},{'key':'usable_area_m2','pset':'ArchJIA_Space','property':'UsableArea','data_type':'IfcAreaMeasure','target_unit':'m2','minimum':8}]}
 write(folder/'profile.json',profile);model=ifcopenshell.file(schema='IFC4');length=model.createIfcSIUnit(None,'LENGTHUNIT','MILLI','METRE');area=model.createIfcSIUnit(None,'AREAUNIT',None,'SQUARE_METRE');units=model.createIfcUnitAssignment([length,area]);project=model.create_entity('IfcProject',GlobalId=ifcopenshell.guid.new(),Name='Project',UnitsInContext=units)
 space=model.create_entity('IfcSpace',GlobalId=ifcopenshell.guid.new(),Name='Room A',CompositionType='ELEMENT',PredefinedType='INTERNAL')
 h=model.create_entity('IfcPropertySingleValue',Name='ClearHeight',NominalValue=model.create_entity('IfcLengthMeasure',2700.));a=model.create_entity('IfcPropertySingleValue',Name='UsableArea',NominalValue=model.create_entity('IfcAreaMeasure',12.));pset=model.create_entity('IfcPropertySet',GlobalId=ifcopenshell.guid.new(),Name='ArchJIA_Space',HasProperties=[h,a]);model.create_entity('IfcRelDefinesByProperties',GlobalId=ifcopenshell.guid.new(),RelatedObjects=[space],RelatingPropertyDefinition=pset)
 model.write(str(folder/'good-mm.ifc'));good=inspect(folder/'good-mm.ifc',profile,folder/'good-mm-report')
 length.Prefix=None;h.NominalValue.wrappedValue=2.7;model.write(str(folder/'good-m.ifc'));metres=inspect(folder/'good-m.ifc',profile,folder/'good-m-report')
 h.Unit=model.createIfcSIUnit(None,'LENGTHUNIT','MILLI','METRE');h.NominalValue.wrappedValue=2700.;model.write(str(folder/'explicit-mm.ifc'));explicit=inspect(folder/'explicit-mm.ifc',profile,folder/'explicit-mm-report')
 h.Unit=None;h.NominalValue.wrappedValue=2.7;project.UnitsInContext=None;model.write(str(folder/'unknown-units.ifc'));unknown=inspect(folder/'unknown-units.ifc',profile,folder/'unknown-units-report');project.UnitsInContext=units
 h.NominalValue.wrappedValue=2.1;model.write(str(folder/'bad-height.ifc'));bad=inspect(folder/'bad-height.ifc',profile,folder/'bad-height-report')
 pset.HasProperties=[a];model.write(str(folder/'missing-property.ifc'));missing=inspect(folder/'missing-property.ifc',profile,folder/'missing-property-report')
 result={'ok':good['overall_valid'] and metres['overall_valid'] and explicit['overall_valid'] and not unknown['overall_valid'] and not bad['overall_valid'] and not missing['overall_valid'],'cases':{'good_mm':good,'good_m':metres,'explicit_mm_overrides_project_m':explicit,'unknown_unit_rejected':unknown,'bad_height':bad,'missing_property':missing},'same_global_id':len({v['entities'][0]['global_id'] for v in (good,metres,explicit,unknown,bad,missing)})==1,'profile_sha256':sha(folder/'profile.json'),'interop_lock_sha256':sha(ROOT/'runtime/interop-lock.json'),'ifcopenshell_version':ifcopenshell.version,'scope':'Real IfcOpenShell and IfcTester property/unit information checks only. Independent schemas/geometry/clashes are not certified.'}
 write(folder/'acceptance.json',result);return result
if __name__=='__main__':
 sys.stdout.reconfigure(encoding='utf-8');p=argparse.ArgumentParser();p.add_argument('--standard-case',type=Path,required=True);a=p.parse_args();result=standard_case(a.standard_case.absolute());print(json.dumps({'ok':result['ok'],'report':str(a.standard_case/'acceptance.json')}));raise SystemExit(0 if result['ok'] else 1)
