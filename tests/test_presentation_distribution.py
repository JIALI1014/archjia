"""Release the offline presentation backend with pinned vendor bytes and scope."""
import base64,copy,json,sys,tempfile,unittest
from datetime import date
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'scripts')]
import build_distribution as dist,package_layout,release,release_documents

def encode(value):return json.dumps(value,sort_keys=True).encode()

def presentation_fixture():
 prefix='providers/presentation/'
 project={'name':'archjia-presentation-provider','version':'1.0.0','private':True,'dependencies':{'pptxgenjs':'4.0.1'}}
 package={'name':'pptxgenjs','version':'4.0.1','license':'MIT'}
 lock={'name':project['name'],'version':'1.0.0','lockfileVersion':3,'packages':{'':copy.deepcopy(project),'node_modules/pptxgenjs':{'version':'4.0.1','license':'MIT','resolved':'https://registry.npmjs.org/pptxgenjs/-/pptxgenjs-4.0.1.tgz','integrity':'sha512-'+base64.b64encode(b'a'*64).decode()}}}
 values={prefix+'package.json':encode(project),prefix+'package-lock.json':encode(lock),prefix+'LICENSE-PptxGenJS.txt':b'MIT original license\n',prefix+'node_modules/pptxgenjs/LICENSE':b'MIT original license\n',prefix+'node_modules/pptxgenjs/package.json':encode(package),prefix+'node_modules/pptxgenjs/dist/pptxgen.cjs.js':b'module.exports = {};\n'}
 pins={path[len(prefix):]:{'sha256':dist.digest(raw),'bytes':len(raw)} for path,raw in values.items() if path!=prefix+'package.json'}
 values[prefix+'source-lock.json']=encode({'schema_version':'archjia-presentation-provider-lock/1','name':'PptxGenJS','version':'4.0.1','license':'MIT','upstream':{'repository':'https://github.com/gitbrent/PptxGenJS','ref':'v4.0.1','commit':'1'*40},'files':pins})
 return values

class PresentationDistributionTests(unittest.TestCase):
 def test_provider_belongs_to_scene_not_core_and_vendor_pin_is_checked(self):
  self.assertEqual(package_layout.group_for('providers/presentation/build.cjs'),'scene')
  self.assertEqual(package_layout.group_for('providers/presentation/node_modules/pptxgenjs/LICENSE'),'scene')
  self.assertIsNone(package_layout.group_for('scripts/presentation_workflow.py'))
  result=dist.validate_dependencies(presentation_fixture())
  self.assertEqual(result['presentation_npm_modules_checked'],1)
  self.assertTrue(result['presentation_npm_pinned_content_verified'])
  self.assertFalse(result['npm_tarball_integrity_reverified'])

 def test_changed_vendor_code_and_missing_files_fail_even_with_same_version(self):
  values=presentation_fixture();key='providers/presentation/node_modules/pptxgenjs/dist/pptxgen.cjs.js'
  values[key]+=b'// changed code\n'
  with self.assertRaisesRegex(ValueError,'pinned content differs'):dist.validate_dependencies(values)
  values=presentation_fixture();del values[key]
  with self.assertRaisesRegex(ValueError,'content inventory differs'):dist.validate_dependencies(values)

 def test_lock_and_installed_version_or_module_inventory_must_match(self):
  values=presentation_fixture();key='providers/presentation/node_modules/pptxgenjs/package.json'
  info=json.loads(values[key]);info['version']='9.0.0';values[key]=encode(info)
  with self.assertRaisesRegex(ValueError,'metadata differs'):dist.validate_dependencies(values)
  values=presentation_fixture();values['providers/presentation/node_modules/extra/package.json']=encode({'name':'extra','version':'1.0.0'})
  with self.assertRaisesRegex(ValueError,'module inventory differs'):dist.validate_dependencies(values)
  values=presentation_fixture();del values['providers/presentation/source-lock.json']
  with self.assertRaisesRegex(ValueError,'lock/member missing'):dist.validate_dependencies(values)

 def test_sbom_keeps_upstream_license_origin_and_notice_paths(self):
  values=presentation_fixture();sbom=dist._sbom(values,'0.4.5-preview')
  pptx=next(row for row in sbom['packages'] if row['name']=='pptxgenjs')
  self.assertEqual(pptx['licenseDeclared'],'MIT')
  self.assertEqual(pptx['downloadLocation'],'https://registry.npmjs.org/pptxgenjs/-/pptxgenjs-4.0.1.tgz')
  self.assertIn('node_modules/pptxgenjs/LICENSE',pptx['comment'])
  self.assertTrue(any(row['name']=='archjia-presentation-provider' for row in sbom['packages']))

 def test_maintained_js_is_frozen_and_vendor_changes_use_content_pin(self):
  with tempfile.TemporaryDirectory() as directory:
   source=Path(directory);provider=source/'providers/presentation';provider.mkdir(parents=True)
   for name in ('build.cjs','loader.mjs','helper.js','package-lock.json'):(provider/name).write_text('{}')
   vendor=provider/'node_modules/pptxgenjs';vendor.mkdir(parents=True);(vendor/'index.js').write_text('vendor')
   inventory=release.source_inventory(source)
   self.assertEqual(inventory,{'providers/presentation/'+name for name in ('build.cjs','loader.mjs','helper.js','package-lock.json')})
   receipt=source/'regression.json'
   receipt.write_bytes(encode({'ok':True,'returncode':0,'tests':1,'skipped':0,'source_files_changed_during_run':[],'code_source_sha256':'a'*64,'sources':{name:release.sha(source/name) for name in inventory}}))
   result=release.evidence_from_receipt(source,receipt,'0.4.5-preview')
   self.assertEqual(set(result['source_files']),inventory)
   (provider/'build.cjs').write_text('changed')
   with self.assertRaisesRegex(ValueError,'changed after regression'):release.evidence_from_receipt(source,receipt,'0.4.5-preview')

 def test_public_examples_allowlist_excludes_generated_decks_and_private_images(self):
  with tempfile.TemporaryDirectory() as directory:
   source=Path(directory);examples=source/'examples/presentation';examples.mkdir(parents=True)
   for name in ('request.json','guide.md','elevation.svg','private-shot.png','generated.pptx'):(examples/name).write_text('{}')
   (examples/'assets').mkdir();(examples/'assets/layout-top.png').write_bytes(b'public-example')
   selected=dist.select_files(source,include_runtime=False)
   self.assertTrue({'examples/presentation/request.json','examples/presentation/guide.md','examples/presentation/elevation.svg'}<=set(selected))
   self.assertNotIn('examples/presentation/private-shot.png',selected)
   self.assertNotIn('examples/presentation/generated.pptx',selected)
   self.assertIn('examples/presentation/assets/layout-top.png',selected)

 def test_release_documents_explain_presentation_dependencies_and_validation_scope(self):
  values=release_documents.generate('0.4.5-preview','core',{'tool_count':136,'skill_count':17,'tool_names':['archjia_presentation_build','archjia_presentation_pdf_images']},{'code_tests':{'tests':800,'skipped':2}})
  facts=values['reports/ArchJIA-发布审查摘要.json']
  # The selected build supplies its release date; backend scope must not depend
  # on the historical date when this presentation feature was introduced.
  self.assertEqual(date.fromisoformat(facts['date']).isoformat(),facts['date'])
  self.assertEqual(facts['presentation_workflow']['required_optional_group'],'scene')
  self.assertFalse(facts['presentation_workflow']['recipient_native_capture_certified'])
  self.assertFalse(facts['presentation_workflow']['recipient_pptx_visual_review_certified'])
  self.assertFalse(facts['presentation_workflow']['d5_automated_control_certified'])
  self.assertIn('Presentation ArchJIA.cmd',values['README.md'])
  self.assertIn('docs/architecture-presentation.md',values['新手小白配置教程.html'])
  self.assertIn('optional-scene',values['README.md'])
  self.assertEqual(facts['presentation_pdf_images']['required_optional_group'],'interop')
  self.assertIn('report_pdf.py preflight',values['README.md'])
  self.assertFalse(facts['presentation_pdf_images']['external_service_required'])

if __name__=='__main__':unittest.main()
