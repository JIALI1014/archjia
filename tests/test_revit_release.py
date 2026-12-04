"""Revit runtime metadata and recipient relocation, with no Revit process."""
import hashlib,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import revit_runtime as r,install_bridge as install,owned_components

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

class RevitRuntimeTests(unittest.TestCase):
 def test_version_transition_fallback_and_framework_profiles(self):
  expected={'18.0.0.0':'netframework','24.0.0.0':'net48','25.4.0.0':'net8.0','25.5.0.57':'net10.0','26.4.2.0':'net8.0','26.5.0.55':'net10.0','27.0.0.0':'net10.0','2026.5.0.55':'net10.0'}
  for version,runtime in expected.items():
   year=r._year(version)
   self.assertEqual(r.runtime_profile(year,version),(runtime,'product-version'))
  with self.assertRaises(ValueError):r.runtime_profile(2026,'25.5.0.57')
  with self.assertRaises(ValueError):r.runtime_profile(2028,'28.0.0.0')

 def test_runtimeconfig_overrides_year_update_guess_and_supports_shapes(self):
  for options in ({'tfm':'net8.0-windows'},{'framework':{'name':'Microsoft.NETCore.App','version':'8.0.10'}},{'frameworks':[{'name':'Microsoft.WindowsDesktop.App','version':'8.0.10'},{'name':'Microsoft.NETCore.App','version':'8.0.10'}]}):
   self.assertEqual(r.runtime_profile(2026,'26.5.0.55',{'runtimeOptions':options}),('net8.0','runtimeconfig'))
  self.assertEqual(r.runtime_profile(2025,'25.0.0.0',{'runtimeOptions':{'tfm':'net10.0','framework':{'name':'Microsoft.NETCore.App','version':'10.0.9'}}}),('net10.0','runtimeconfig'))

 def test_conflicting_or_unknown_runtime_is_not_silently_guessed(self):
  for config in ({},{'runtimeOptions':{}},{'runtimeOptions':{'tfm':'net9.0'}},{'runtimeOptions':{'tfm':'net8.0','framework':{'name':'Microsoft.NETCore.App','version':'10.0.9'}}},{'runtimeOptions':{'frameworks':{}}}):
   with self.assertRaises(ValueError):r.runtime_profile(2026,'26.5.0.55',config)

 def test_real_temp_installation_metadata_and_full_api_requirement(self):
  with tempfile.TemporaryDirectory(prefix='archjia-revit-metadata-') as tmp:
   folder=Path(tmp);exe=folder/'Revit.exe';exe.write_bytes(b'not executed')
   with mock.patch.object(r,'file_version',return_value='26.5.0.55'):
    self.assertEqual(r.inspect_installation(exe)['code'],'REVIT_SDK_MISSING')
    for name in ('RevitAPI.dll','RevitAPIUI.dll'):(folder/name).write_bytes(b'metadata only')
    (folder/'Revit.runtimeconfig.json').write_text(json.dumps({'runtimeOptions':{'tfm':'net10.0'}}))
    value=r.inspect_installation(exe)
    self.assertTrue(value['ok']);self.assertEqual(value['runtime'],'net10.0');self.assertTrue(value['api_metadata_verified']);self.assertFalse(value['application_started'])
   with mock.patch.object(r,'file_version',side_effect=lambda p:'25.0.0.0' if Path(p).name=='RevitAPIUI.dll' else '26.5.0.55'):
    self.assertEqual(r.inspect_installation(exe)['code'],'REVIT_SDK_VERSION_CONFLICT')
   (folder/'Revit.runtimeconfig.json').write_text('{broken')
   with mock.patch.object(r,'file_version',return_value='26.5.0.55'):
    self.assertEqual(r.inspect_installation(exe)['code'],'REVIT_RUNTIME_CONFIG_INVALID')

class RevitPortableDeploymentTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='archjia-revit-release-');self.base=Path(self.tmp.name)
  self.root=self.base/'New recipient 中文 setup';self.root.mkdir();self.profile=self.base/'private-profile'
  self.source=self.root/'bridges/revit';self.source.mkdir(parents=True)
  for name in ('Bridge.cs','Bridge.Framework.cs'):(self.source/name).write_bytes((ROOT/'bridges/revit'/name).read_bytes())
  native=self.root/'state/native';native.mkdir(parents=True);(native/'bridge-token').write_text('1'*64)
  self.config=native/'bridge.json';self.config.write_text(json.dumps({'protocol':'archjia.bridge/1','token_file':str(native/'bridge-token'),'script_roots':[str(self.root)],'endpoints':{'revit':{'host':'127.0.0.1','port':19880}}}))
  self.env=mock.patch.dict(os.environ,{'APPDATA':str(self.profile)});self.env.start()
  self.override=os.environ.pop('ARCHJIA_BRIDGE_CONFIG',None)
  self.rootpatch=mock.patch.object(install,'ROOT',self.root);self.rootpatch.start()
 def tearDown(self):
  self.rootpatch.stop();self.env.stop()
  if self.override is not None:os.environ['ARCHJIA_BRIDGE_CONFIG']=self.override
  self.tmp.cleanup()
 def build(self,year='2025',runtime='net8.0',legacy=False):
  folder=self.source/('deployment' if legacy else 'reference-builds')/(year+'-'+runtime);binary=folder if legacy else folder/'bin';binary.mkdir(parents=True)
  assembly=binary/'ArchJIA.Revit.dll';assembly.write_bytes(b'owned test artifact, never loaded '+year.encode()+runtime.encode())
  source=self.source/('Bridge.Framework.cs' if runtime in ('netframework','net48') else 'Bridge.cs')
  manifest=folder/'ArchJIA.Revit.addin';manifest.write_text('<RevitAddIns><AddIn Type="Application"><Name>ArchJIA Native Bridge</Name><Assembly>F:/developer-only/ArchJIA.Revit.dll</Assembly><AddInId>4F609174-B787-428B-9F1D-A26B3D56D183</AddInId><FullClassName>ArchJIA.Revit.BridgeApplication</FullClassName><VendorId>AJIA</VendorId></AddIn></RevitAddIns>')
  # Deliberately stale source-machine references must never be followed.
  receipt={'ok':True,'compiled':True,'year':int(year),'runtime':runtime,'assembly':'F:/developer-only/ArchJIA.Revit.dll','manifest':'F:/developer-only/ArchJIA.Revit.addin','source_sha256':sha(source),'assembly_sha256':sha(assembly)}
  (folder/'build-receipt.json').write_text(json.dumps(receipt));(binary/'bridge.json').write_text('{"token_file":"F:/developer-private-token"}')
  return folder,assembly

 def test_relocated_build_deploys_recipient_manifest_config_and_component_baseline(self):
  _,source=self.build();value=install.install_revit('2025',runtime='net8.0')
  self.assertTrue(value['ok']);assembly=Path(value['assembly']);manifest=Path(value['manifest'])
  self.assertTrue(assembly.is_relative_to(self.root/'state/native/revit-slots'));self.assertEqual(assembly.read_bytes(),source.read_bytes())
  self.assertEqual(assembly.with_name('bridge.json').read_bytes(),self.config.read_bytes())
  self.assertEqual(ET.fromstring(manifest.read_bytes()).find('AddIn/Assembly').text,str(assembly))
  self.assertNotIn('developer-only',manifest.read_text(encoding='utf-8'));self.assertFalse(value['loaded_in_running_host'])
  self.assertTrue(owned_components.plan_restore(self.root,'revit-2025')['ok'])
  second=install.install_revit('2025',runtime='net8.0');self.assertFalse(second['changed']);self.assertEqual(second['assembly'],value['assembly'])

 def test_dry_run_selects_only_requested_runtime_and_writes_nothing(self):
  self.build(runtime='net8.0');self.build(runtime='net10.0')
  self.assertFalse(install.install_revit('2025',True)['ok'])
  value=install.install_revit('2025',True,'net10.0')
  self.assertTrue(value['ok']);self.assertEqual(value['runtime'],'net10.0')
  self.assertFalse(self.profile.exists());self.assertFalse((self.root/'state/native/revit-slots').exists());self.assertFalse((self.root/'state/owned-components').exists())

 def test_modified_manifest_or_immutable_slot_is_preserved(self):
  self.build();value=install.install_revit('2025',runtime='net8.0');manifest=Path(value['manifest']);manifest.write_text('user manual edit')
  with self.assertRaisesRegex(ValueError,'preserved'):install.install_revit('2025',runtime='net8.0')
  self.assertEqual(manifest.read_text(),'user manual edit')
  Path(value['assembly']).write_bytes(b'changed')
  with self.assertRaisesRegex(ValueError,'immutable Revit slot changed'):install.install_revit('2025',runtime='net8.0')

 def test_new_config_creates_new_slot_and_foreign_environment_blocks_deploy(self):
  self.build();first=install.install_revit('2025',runtime='net8.0');old=Path(first['assembly'])
  config=json.loads(self.config.read_text());config['endpoints']['revit']['port']=29880;self.config.write_text(json.dumps(config))
  second=install.install_revit('2025',runtime='net8.0');self.assertNotEqual(first['assembly'],second['assembly']);self.assertTrue(old.is_file())
  with mock.patch.dict(os.environ,{'ARCHJIA_BRIDGE_CONFIG':str(self.base/'different-project.json')}):
   refused=install.install_revit('2025',runtime='net8.0');self.assertFalse(refused['ok']);self.assertEqual(refused['state'],'ENV_OVERRIDE_REQUIRES_REVIEW')

 def test_detected_runtime_conflict_stops_before_profile_or_slot_write(self):
  self.build()
  with mock.patch.object(r,'inspect_installation',return_value={'ok':True,'year':2025,'runtime':'net10.0'}):
   value=install.install_revit('2025',runtime='net8.0',executable=self.base/'Revit.exe')
  self.assertFalse(value['ok']);self.assertEqual(value['state'],'REVIT_RUNTIME_TARGET_CONFLICT');self.assertFalse(self.profile.exists())

if __name__=='__main__':unittest.main()
