"""Read-only source imports and explicit old project/tool CLI compatibility."""
import hashlib,json,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT/'tests'));sys.path.insert(0,str(ROOT))
import compat_import as compat
from test_architecture_workflow import model


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-compat-');self.folder=Path(self.temp.name);self.source=self.folder/'legacy-project';self.source.mkdir()
        (self.source/'model').mkdir();(self.source/'inputs/legal').mkdir(parents=True)
        self.building=model();self.building['project']['mode']='preliminary';(self.source/'model/building.json').write_text(json.dumps(self.building),encoding='utf-8')
        (self.source/'inputs/program.txt').write_text('Two rooms. Review all dimensions.');(self.source/'inputs/site.dxf').write_text('source CAD bytes')
        (self.source/'inputs/legal/reference.txt').write_text('source evidence bytes')
        manifest={'schema_version':'0.1','project':{'id':'source-house','title':'Imported house','mode':'preliminary'},'inputs':{'site_cad':'inputs/site.dxf','requirements':'inputs/program.txt','legal_sources':['inputs/legal/reference.txt']},'model':{'building_model':'model/building.json'},'pipeline':{'output_root':'outputs/runs','execute_sketchup':False,'render_provider':'auto'}}
        self.manifest=self.source/'source.project.json';self.manifest.write_text(json.dumps(manifest),encoding='utf-8')
    def tearDown(self):self.temp.cleanup()

    def hashes(self):return {p.relative_to(self.source).as_posix():compat.sha(p) for p in self.source.rglob('*') if p.is_file()}

    def test_explicit_import_preserves_every_input_and_creates_usable_project(self):
        before=self.hashes();result=compat.import_project(self.manifest,self.folder/'new-project',['sketchup','blender']);self.assertTrue(result['ok'])
        self.assertEqual(before,self.hashes());self.assertTrue(result['model_ready']);self.assertFalse(result['host_execution_submitted'])
        manifest=Path(result['manifest_path']);new=json.loads(manifest.read_text());self.assertEqual(new['schema_version'],'archjia-project/1')
        self.assertEqual(new['targets'],['sketchup','blender']);self.assertEqual(compat.sha(manifest.parent/'model/building_model.json'),before['model/building.json'])
        receipt=json.loads(Path(result['receipt_path']).read_text());self.assertEqual(len(receipt['files']),4)
        self.assertFalse(receipt['old_output_history_imported']);self.assertEqual(len([x for x in receipt['files'] if x['role'].startswith('legal_source')]),1)
        from core.architecture import project_check
        self.assertTrue(project_check(manifest)['ok'])
        with self.assertRaises(ValueError):compat.import_project(self.manifest,manifest.parent)

    def test_import_refuses_source_escape_links_unknown_fields_and_execution(self):
        original=json.loads(self.manifest.read_text())
        changes=[('model','building_model','../outside.json'),('model','building_model','C:/outside.json'),('pipeline','output_root','../outside'),('pipeline','output_root',r'..\outside'),('pipeline','output_root','C:/outside'),('pipeline','output_root','C:outside'),('pipeline','output_root',r'\\server\share'),('pipeline','output_root','.'),('pipeline','output_root','model/building.json'),('pipeline','execute_sketchup',True),('pipeline','unknown_setting',1)]
        for section,key,value in changes:
            changed=json.loads(json.dumps(original));changed[section][key]=value;self.manifest.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):compat.import_project(self.manifest,self.folder/'refused')
            self.assertFalse((self.folder/'refused').exists())
        self.manifest.write_text(json.dumps(original))
        with self.assertRaises(ValueError):compat.import_project(self.manifest,self.source/'inside')

    def test_cli_old_check_is_read_only_run_requires_explicit_destination(self):
        before=self.hashes();review=compat.project_cli(['check',str(self.manifest)])
        self.assertTrue(review['ok']);self.assertTrue(review['explicit_import_required_for_run']);self.assertEqual(before,self.hashes())
        with self.assertRaisesRegex(ValueError,'EXPLICIT_IMPORT_REQUIRED'):compat.project_cli(['run',str(self.manifest),'--plan'])
        planned=compat.project_cli(['run',str(self.manifest),'--stage','build','--plan'],self.folder/'cli-import')
        self.assertTrue(planned['ok']);self.assertFalse(planned['host_execution_planned']);self.assertEqual(before,self.hashes())

    def test_tool_alias_translation_never_rewrites_arguments(self):
        catalog=[{'name':'archjia_sketchup_get_scene_info'},{'name':'archjia_rhino_audit_archjia_model'}]
        self.assertEqual(compat.translate_tool_name('sketchup_get_scene_info',catalog),'archjia_sketchup_get_scene_info')
        legacy='arch'+'flow';self.assertEqual(compat.translate_tool_name('rhino_audit_'+legacy+'_model',catalog),'archjia_rhino_audit_archjia_model')
        with self.assertRaises(ValueError):compat.translate_tool_name('unknown_tool',catalog)

    def test_import_then_execute_real_offline_build_preserves_source(self):
        before=self.hashes();result=compat.project_cli(['run',str(self.manifest),'--stage','build'],self.folder/'actual-build')
        self.assertTrue(result['ok'],result);self.assertEqual(result['stage'],'build');self.assertFalse(result['host_executed'])
        run=Path(result['run_path']);self.assertTrue((run.parent/result['architecture_run']).is_file());self.assertEqual(before,self.hashes())
        with self.assertRaises(ValueError):compat.project_cli(['run',str(self.manifest),'--core-skill',str(self.folder/'missing'),'--plan'],self.folder/'must-not-import')
        self.assertFalse((self.folder/'must-not-import').exists())

    def test_custom_portable_output_directory_preference_is_preserved(self):
        source=json.loads(self.manifest.read_text());source['pipeline']['output_root']='review-output/custom-runs';self.manifest.write_text(json.dumps(source))
        before=self.hashes()
        result=compat.import_project(self.manifest,self.folder/'custom-import');manifest=json.loads(Path(result['manifest_path']).read_text())
        self.assertEqual(manifest['output_path'],'review-output/custom-runs')
        self.assertTrue(json.loads(Path(result['receipt_path']).read_text())['output_root_preference_preserved'])
        self.assertFalse((Path(result['manifest_path']).parent/'review-output').exists())
        built=compat.project_cli(['run',result['manifest_path'],'--stage','build'])
        run=Path(built['run_path']);self.assertTrue(run.is_relative_to(Path(result['manifest_path']).parent/'review-output/custom-runs'))
        self.assertTrue(run.is_file());self.assertFalse(built['host_executed']);self.assertEqual(before,self.hashes())

    def test_actual_cli_subprocess_import_and_tool_dry_run(self):
        command=[sys.executable,'-X','utf8','-B',str(ROOT/'scripts/compat_import.py')]
        process=subprocess.run(command+['cli','--','check',str(self.manifest)],capture_output=True,text=True,encoding='utf-8',timeout=20)
        self.assertEqual(process.returncode,0,process.stderr);self.assertTrue(json.loads(process.stdout)['ok'])
        process=subprocess.run(command+['tool','sketchup_get_scene_info','--dry-run'],capture_output=True,text=True,encoding='utf-8',timeout=20)
        self.assertEqual(process.returncode,0,process.stderr);result=json.loads(process.stdout);self.assertEqual(result['resolved_tool'],'archjia_sketchup_get_scene_info');self.assertFalse(result['execution_submitted'])


if __name__=='__main__':unittest.main()
