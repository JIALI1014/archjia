"""Independent outcomes for newly restored options, gates, evidence and updates."""
import base64,copy,hashlib,importlib.util,json,os,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts'),str(ROOT/'tests')]
from core import architecture as a,evidence,plans
from test_architecture_workflow import model
import maintenance,connect_hosts,install_bridge

class CompletionTests(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory(prefix='archjia-completion-');self.path=Path(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def package(self,files):
  path=self.path/'update.zip';manifest={'schema_version':'archjia-update/1','version':'test','files':{n:hashlib.sha256(b).hexdigest() for n,b in files.items()}}
  with zipfile.ZipFile(path,'w') as z:
   z.writestr('archjia-update.json',json.dumps(manifest))
   for name,raw in files.items():z.writestr(name,raw)
  return path,hashlib.sha256(path.read_bytes()).hexdigest()
 def test_labeled_requirements_preserve_units_and_program(self):
  path=self.path/'brief.txt';path.write_text('Site area: 400 m2\nBCR: 60%\nFAR: 180%\nheight: 12 m\nroad width: 6 m\n3 bedrooms, 2 parking\nRC residential house',encoding='utf-8')
  r=a.parse_requirements(path);x=r['extracted_candidates']
  self.assertEqual([x[k] for k in ['site_area_m2','building_coverage_max_percent','floor_area_ratio_max_percent','max_height_mm','road_width_mm','bedrooms','parking_spaces']],[400,60,180,12000,6000,3,2])
  self.assertEqual(r['project']['structure_intent'],'rc');self.assertTrue(r['requires_human_review'])
 def test_default_slab_and_space_match_documented_coordinates(self):
  p=a.prisms(model());slab=next(x for x in p if x['id']=='floor');space=next(x for x in p if x['id']=='living')
  self.assertEqual((slab['z_mm'],slab['height_mm']),(0,200));self.assertEqual((space['z_mm'],space['height_mm']),(5,5))
 def test_compare_uses_symmetric_scale_and_legal_gate(self):
  small=model();small['storeys'][0]['spaces'][0]['polygon']=[[1000,1000],[9000,1000],[9000,7000],[1000,7000]];small['storeys'][0]['slabs'][0]['polygon']=small['storeys'][0]['spaces'][0]['polygon']
  runs=[]
  for i,m in enumerate([small,model()]):
   m['legal_constraints']={'max_height_mm':5000};p=self.path/(str(i)+'.json');p.write_text(json.dumps(m));runs.append(a.prepare(p,self.path/'runs',['sketchup'])['run_path'])
  options={'objectives':[{'metric':'gross_floor_area_m2','direction':'maximize','weight':1}]}
  r=a.compare(*runs,options);self.assertAlmostEqual(r['candidate_score'],.25);self.assertTrue(r['candidate_eligible'])
  r=a.compare(*runs,dict(options,require_verified_legal_checks=True));self.assertFalse(r['candidate_eligible']);self.assertFalse(r['candidate_better_on_supplied_metrics'])
 def test_layer_map_real_dxf_color_and_material_does_not_change_input(self):
  m=model();original=copy.deepcopy(m);colored=a.materialize(m,{'default':{'color':'#123456'}});self.assertEqual(m,original)
  self.assertEqual(next(x for x in a.prisms(colored) if x['id']=='floor')['color'],'#123456')
  plan=a.drawing_plan(m,{'internal_wall':{'pattern':'AJ-{storey}-CUSTOM','aci':2}});path=self.path/'mapped.dxf';path.write_text(plans.dxf(plan))
  script="import sys,json;sys.path.insert(0,sys.argv[1]);import ezdxf;d=ezdxf.readfile(sys.argv[2]);assert d.layers.get('AJ-ground-CUSTOM').color==2;assert any(e.dxf.layer=='AJ-ground-CUSTOM' for e in d.modelspace())"
  r=subprocess.run([sys.executable,'-X','utf8','-c',script,str(ROOT/'runtime/interop-site'),str(path)],capture_output=True,text=True);self.assertEqual(r.returncode,0,r.stderr)
 def test_custom_style_default_and_registry_reach_artifacts(self):
  style={'default_style':'ink','styles':[{'id':'ink','aliases':['墨线'],'prompt':'Precise ink architecture'}],'base_negative_prompt':'Do not alter geometry'}
  png=self.path/'source.png';png.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
  job=a.render_prepare(png,style_catalog=style);self.assertEqual(job['style'],'ink');self.assertIn('Precise ink',job['prompt']);self.assertEqual(job['negative_prompt'],style['base_negative_prompt'])
  registry={'skills':[{'id':'custom-space','priority':1,'activation':{'all':['spatial_program']}}]}
  path=self.path/'model.json';path.write_text(json.dumps(model()));run=a.prepare(path,self.path/'runs',['sketchup'],style_catalog=style,registry=registry)
  self.assertEqual(run['review']['routing']['selected'][0]['id'],'custom-space');self.assertTrue((Path(run['output_dir'])/'overrides.json').is_file())
  self.assertIn('Precise ink',(Path(run['output_dir'])/'view-prompts.json').read_text())
 def test_evidence_missing_metadata_cannot_pass_on_hash_alone(self):
  folder=self.path/'evidence';evidence.init(folder,'Example','2026-11-21');p=self.path/'source.txt';p.write_text('Article 1')
  evidence.attach(folder,p,'https://example.gov/rule','Example','Article 1')
  r=evidence.verify(folder);self.assertFalse(r['ok']);self.assertTrue(r['integrity_ok']);self.assertIn('sources[0].title is missing',r['issues'])
 def test_stage_rejects_bad_code_before_switch(self):
  root=self.path/'project';(root/'core').mkdir(parents=True);old=root/'core/value.py';old.write_text('value=1')
  package,sha=self.package({'core/value.py':b'def broken('})
  with self.assertRaises(SyntaxError):maintenance.apply_update(root,package,sha,True)
  self.assertEqual(old.read_text(),'value=1')
 def test_post_switch_failure_rolls_back_new_and_existing_files(self):
  root=self.path/'project';(root/'core').mkdir(parents=True);old=root/'core/value.py';old.write_text('value=1')
  package,sha=self.package({'core/value.py':b'value=2','core/new.py':b'created=True'})
  with mock.patch.object(maintenance,'health_check',side_effect=[{'ok':True},ValueError('post-switch failure')]):
   with self.assertRaisesRegex(ValueError,'post-switch'):maintenance.apply_update(root,package,sha,True)
  self.assertEqual(old.read_text(),'value=1');self.assertFalse((root/'core/new.py').exists())
 def test_config_migration_preserves_overrides_and_rejects_wrong_source(self):
  root=self.path/'project';(root/'config').mkdir(parents=True);p=root/'config/owned.json';p.write_text(json.dumps({'schema_version':'1','nested':{'keep':9}}))
  spec={'schema_version':'archjia-config-migration/1','path':'config/owned.json','from_schema':'1','to_schema':'2','defaults':{'nested':{'keep':1,'new':2}}}
  maintenance.migrate_config(root,spec,True);self.assertEqual(json.loads(p.read_text())['nested'],{'keep':9,'new':2})
  with self.assertRaises(ValueError):maintenance.migrate_config(root,spec,True)
 def test_existing_process_is_preserved_without_launch(self):
  class Offline:
   def __init__(self,*args):pass
   def call(self,*args):raise ValueError('offline')
  with mock.patch.object(connect_hosts,'discover',return_value={'hosts':{'rhino':{'installed':True,'executables':[{'path':'unused'}],'running_processes':[123]}}}),mock.patch.object(connect_hosts.subprocess,'Popen') as start:
   r=connect_hosts.connect('rhino',self.path,True,True,process_provider=lambda:[],native_factory=Offline,popen=start)
   self.assertEqual(r['code'],'EXISTING_HOST_REQUIRES_UI');start.assert_not_called()
 def test_real_dotnet_signature_is_verified_and_tampering_fails(self):
  if os.name!='nt':self.skipTest('Windows .NET cross-verification')
  feed={'schema_version':'archjia-release-feed/1','product':'ArchJIA','version':'test','artifact':{'url':'https://example.test/update.zip','size_bytes':10,'sha256':'0'*64}}
  payload=self.path/'payload.json';payload.write_bytes(maintenance._canonical(feed));script=self.path/'sign.ps1'
  script.write_text('''param([string]$Payload)
$rsa=New-Object Security.Cryptography.RSACryptoServiceProvider(2048)
$rsa.PersistKeyInCsp=$false
try {$public=$rsa.ExportParameters($false);$signature=$rsa.SignData([IO.File]::ReadAllBytes($Payload),[Security.Cryptography.CryptoConfig]::MapNameToOID('SHA256'));@{key=@{modulus_base64=[Convert]::ToBase64String($public.Modulus);exponent_base64=[Convert]::ToBase64String($public.Exponent)};signature=[Convert]::ToBase64String($signature)} | ConvertTo-Json -Compress}finally{$rsa.Dispose()}
''',encoding='utf-8')
  process=subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(script),'-Payload',str(payload)],capture_output=True,text=True,timeout=20);self.assertEqual(process.returncode,0,process.stderr);signed=json.loads(process.stdout)
  feed['signature']={'algorithm':'RSA-SHA256','value_base64':signed['signature']};self.assertTrue(maintenance.verify_feed_signature(feed,signed['key'])['signature_verified'])
  feed['version']='tampered'
  with self.assertRaises(ValueError):maintenance.verify_feed_signature(feed,signed['key'])
 def test_all_six_reference_builds_are_real_and_match_current_sources(self):
  path=ROOT/'_audit/acceptance/revit-builds.json'
  if not path.is_file():self.skipTest('Reference builds not provisioned in this environment')
  report=json.loads(path.read_text());self.assertEqual(report['expected_profile_count'],6);self.assertEqual(report['compiled_profile_count'],6)
  for result in report['results']:
   assembly=Path(result['assembly']);self.assertEqual(assembly.read_bytes()[:2],b'MZ');self.assertEqual(hashlib.sha256(assembly.read_bytes()).hexdigest(),result['assembly_sha256']);self.assertEqual(hashlib.sha256(Path(result['source_file']).read_bytes()).hexdigest(),result['source_sha256'])

if __name__=='__main__':unittest.main()
