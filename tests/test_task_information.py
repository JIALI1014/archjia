import copy,hashlib,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from extensions import task_information as info,ifc_property_profile as profile,task_handoff as handoff

def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False),encoding='utf-8');return path

class TaskInformationTests(unittest.TestCase):
 def profile(self):
  return {'schema_version':'archjia-ifc-profile/1','title':'Explicit test requirements','entity':'IfcSpace','fields':[{'key':'height_mm','pset':'ArchJIA_Space','property':'ClearHeight','data_type':'IfcLengthMeasure','target_unit':'mm','minimum':2400}]}
 def ifc_fixture(self,path):
  try:ifc,*_=profile.libraries()
  except ImportError:self.skipTest('Optional interop libraries are unavailable')
  model=ifc.file(schema='IFC4');unit=model.createIfcSIUnit(None,'LENGTHUNIT','MILLI','METRE');units=model.createIfcUnitAssignment([unit]);model.create_entity('IfcProject',GlobalId=ifc.guid.new(),Name='Project',UnitsInContext=units)
  room=model.create_entity('IfcSpace',GlobalId=ifc.guid.new(),Name='Original room',CompositionType='ELEMENT',PredefinedType='INTERNAL');height=model.create_entity('IfcPropertySingleValue',Name='ClearHeight',NominalValue=model.create_entity('IfcLengthMeasure',2700.));properties=model.create_entity('IfcPropertySet',GlobalId=ifc.guid.new(),Name='ArchJIA_Space',HasProperties=[height]);model.create_entity('IfcRelDefinesByProperties',GlobalId=ifc.guid.new(),RelatedObjects=[room],RelatingPropertyDefinition=properties);model.write(str(path));return ifc
 def test_schemas_reject_unknown_sensitive_keys_types_and_unconfirmed_writes_before_spawn(self):
  cases=[('archjia_handoff_package',{'input_path':'x','confirmed':False}),('archjia_handoff_package',{'input_path':'x','confirmed':True,'access_token':'fixture-secret'}),('archjia_handoff_preflight',{'token_env':[]}),('archjia_ifc_profile_check',{'ifc_path':None,'profile_path':'x'}),('archjia_unknown',{})]
  with tempfile.TemporaryDirectory() as directory:
   with mock.patch.object(info.subprocess,'run') as child:
    for name,args in cases:
     result=info.call(name,args,{'root':directory});self.assertFalse(result['ok']);self.assertNotIn('fixture-secret',json.dumps(result))
   child.assert_not_called();self.assertEqual(list(Path(directory).iterdir()),[])
 def test_profile_schema_rejects_unknown_fields_units_thresholds_and_nontext_title(self):
  cases=[]
  for key,value in [('title',{}),('title','x'*161),('private_key','sensitive'),('entity','IfcBuilding')]:
   item=self.profile();item[key]=value;cases.append(item)
  for key,value in [('target_unit','ft'),('minimum',True),('maximum',float('nan')),('minimum',3000),('private_key','sensitive')]:
   item=self.profile();item['fields'][0][key]=value
   if key=='minimum' and value==3000:item['fields'][0]['maximum']=2000
   cases.append(item)
  for item in cases:
   with self.subTest(item=item),self.assertRaises(ValueError):profile.profile_spec(item)
 def test_handoff_rejects_recursive_sensitive_aliases_without_creating_output(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)
   for key in ('APIKey','apiKey','accessToken','refresh_token','authorization','privateKeyPEM','password','client-secret','speckle_token','credentials'):
    path=write(root/'input.json',{'units':'mm','elements':[{'properties':{key:'fixture-secret'}}]})
    with mock.patch.object(handoff,'worker') as worker,self.assertRaises(ValueError):handoff.package(path,root/'output',True)
    worker.assert_not_called();self.assertFalse((root/'output').exists())
 def test_handoff_requires_units_and_local_write_intent(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);path=write(root/'input.json',{'elements':[]})
   with self.assertRaises(ValueError):handoff.package(path,root/'out',False)
   with self.assertRaises(ValueError):handoff.package(path,root/'out',True)
   self.assertFalse((root/'out').exists())
 def test_cloud_preflight_rejects_credentials_or_nonorigin_before_dependency_probe(self):
  for server in ('http://example.invalid','https://user:pass@example.invalid','https://example.invalid/path','https://example.invalid?q=secret','https://example.invalid:70000','https://bad host.invalid'):
   with self.subTest(server=server),mock.patch.object(handoff.subprocess,'run') as child,self.assertRaises(ValueError):handoff.preflight({'server':server})
   child.assert_not_called()
 def test_cloud_missing_config_cannot_claim_network_authentication(self):
  response=SimpleNamespace(returncode=0,stdout=b'{"module":"fixture/specklepy.py"}',stderr=b'')
  with mock.patch.dict(os.environ,{},clear=True),mock.patch.object(handoff.subprocess,'run',return_value=response):result=handoff.preflight()
  self.assertTrue(result['local_sdk_available']);self.assertEqual(result['remote_status'],'MISSING_CONFIG');self.assertEqual(result['network_requests'],0);self.assertFalse(result['remote_connected']);self.assertEqual(result['remote_roundtrip_status'],'NOT_EXECUTED')
 def test_malformed_or_timed_out_worker_is_not_reported_successful(self):
  with tempfile.TemporaryDirectory() as directory:
   for response in (SimpleNamespace(returncode=0,stdout=b'[]',stderr=b''),SimpleNamespace(returncode=0,stdout=b'{"ok":"yes"}',stderr=b''),SimpleNamespace(returncode=1,stdout=b'',stderr=b'secret must not be echoed')):
    with mock.patch.object(info.subprocess,'run',return_value=response):result=info.call('archjia_ifc_profile_preflight',{}, {'root':directory})
    self.assertFalse(result['ok']);self.assertNotIn('secret must not',json.dumps(result))
   with mock.patch.object(info.subprocess,'run',side_effect=subprocess.TimeoutExpired('worker',180)):result=info.call('archjia_ifc_profile_preflight',{}, {'root':directory})
   self.assertEqual(result['status'],'INFORMATION_TIMEOUT');self.assertFalse(result['remote_write_submitted']);self.assertFalse(result['automatic_retry'])
 def test_real_ifc_source_edit_during_parse_cannot_validate_a_different_snapshot(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);source=root/'source.ifc';ifc=self.ifc_fixture(source);original=source.read_bytes();open_model=ifc.open
   def changed(path,*args,**kwargs):
    source.write_bytes(original.replace(b'Original room',b'Later edited room'));return open_model(path,*args,**kwargs)
   with mock.patch.object(ifc,'open',side_effect=changed):result=profile.inspect(source,self.profile(),root/'report')
   self.assertFalse(result['ok']);self.assertFalse(result['overall_valid']);self.assertFalse(result['source_unchanged']);self.assertEqual(result['status'],'SOURCE_CHANGED_DURING_INSPECTION');self.assertEqual(result['entities'][0]['name'],'Original room');self.assertEqual(Path(result['source_snapshot_path']).read_bytes(),original);self.assertNotEqual(source.read_bytes(),original)
 def test_profile_mapping_edit_during_check_is_rejected_and_original_snapshot_kept(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);source=root/'source.ifc';self.ifc_fixture(source);mapping=write(root/'profile.json',self.profile());original=mapping.read_bytes();inspect=profile.inspect
   def changed(*args,**kwargs):
    result=inspect(*args,**kwargs);write(mapping,dict(self.profile(),title='Later profile'));return result
   with mock.patch.object(profile,'inspect',side_effect=changed),self.assertRaisesRegex(ValueError,'PROFILE_INPUT_CHANGED'):info.execute('archjia_ifc_profile_check',{'ifc_path':str(source),'profile_path':str(mapping)},root)
   snapshots=list((root/'jobs/ifc-profile').glob('*/profile.json'));self.assertEqual(len(snapshots),1);self.assertEqual(snapshots[0].read_bytes(),original)
 def test_real_sdk_source_change_keeps_incomplete_review_materials_without_manifest(self):
  if not handoff.preflight()['local_sdk_available']:self.skipTest('Optional engineering Speckle SDK is unavailable')
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);source=write(root/'source.json',{'units':'mm','width':3200});original=source.read_bytes();worker=handoff.worker
   def changed(name,params,folder):
    result=worker(name,params,folder)
    if name=='archjia_speckle_serialize':write(source,{'units':'mm','width':3400})
    return result
   with mock.patch.object(handoff,'worker',side_effect=changed),self.assertRaisesRegex(ValueError,'Source changed'):handoff.package(source,root/'output',True)
   self.assertTrue((root/'output/object.speckle.json').is_file());self.assertEqual((root/'output/payload.json').read_bytes(),original);self.assertFalse((root/'output/handoff-manifest.json').exists());self.assertEqual(json.loads(source.read_text())['width'],3400)
 def test_actual_core_without_optional_libraries_reports_explicit_downgrade(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory)/'core';root.mkdir();shutil.copytree(ROOT/'runtime/python',root/'runtime/python',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
   for name in ('task_information.py','task_handoff.py','ifc_property_profile.py'):
    target=root/'extensions'/name;target.parent.mkdir(exist_ok=True);shutil.copy2(ROOT/'extensions'/name,target)
   for name in ('task_jobs.py','managed_runtime.py'):
    target=root/'core'/name;target.parent.mkdir(exist_ok=True);shutil.copy2(ROOT/'core'/name,target)
   code="import json;from pathlib import Path;from extensions import task_information as i;r=Path.cwd();print(json.dumps({n:i.call(n,{}, {'root':str(r)}) for n in ('archjia_ifc_profile_preflight','archjia_handoff_preflight')}))"
   child=subprocess.run([str(root/'runtime/python/python.exe'),'-B','-c',code],cwd=str(root),capture_output=True,timeout=60,env={**os.environ,'PYTHONIOENCODING':'utf-8'},creationflags=0x08000000 if os.name=='nt' else 0)
   self.assertEqual(child.returncode,0,child.stderr.decode('utf-8',errors='replace'));result=json.loads(child.stdout.decode('utf-8-sig'))
   for row in result.values():self.assertFalse(row['ok']);self.assertEqual(row['status'],'DEPENDENCY_MISSING');self.assertTrue(row['missing_capability'])
   self.assertFalse(result['archjia_handoff_preflight']['remote_connected']);self.assertEqual(result['archjia_handoff_preflight']['network_requests'],0)

if __name__=='__main__':unittest.main()
