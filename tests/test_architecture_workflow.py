"""Geometry, source integrity and offline preparation acceptance."""
import ast,base64,copy,json,math
from pathlib import Path
import re,sys,tempfile,unittest,zipfile
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import architecture as a


def model():
    return {'schema_version':'1.0','units':'mm','project':{'id':'example','title':'example','mode':'concept','use':'house'},
        'site':{'boundary':[[0,0],[10000,0],[10000,10000],[0,10000]]},
        'storeys':[{'id':'ground','name':'Ground','z_mm':0,'height_mm':3000,
            'spaces':[{'id':'living','name':'Living','usage':'living','polygon':[[1000,1000],[9000,1000],[9000,9000],[1000,9000]]}],
            'slabs':[{'id':'floor','polygon':[[1000,1000],[9000,1000],[9000,9000],[1000,9000]],'thickness_mm':200}],
            'walls':[{'id':'south','axis':[[1000,1000],[9000,1000]],'height_mm':3000,'thickness_mm':200}],
            'openings':[{'id':'entry','type':'door','host_wall_id':'south','offset_mm':1000,'width_mm':1000,'height_mm':2200,'sill_mm':0}],
            'columns':[],'beams':[]}]}


class ArchitectureTests(unittest.TestCase):
    def test_valid_metrics_are_screening(self):
        report=a.validate_model(model());self.assertTrue(report['ok']);self.assertAlmostEqual(report['metrics']['gross_floor_area_m2'],64)
        self.assertAlmostEqual(report['metrics']['footprint_area_m2'],64);self.assertFalse(report['legal_compliance_certified'])

    def test_footprint_uses_union_of_disconnected_slabs(self):
        m=model();s=m['storeys'][0];s['slabs']=[{'id':'a','polygon':[[1000,1000],[3000,1000],[3000,3000],[1000,3000]],'thickness_mm':200},{'id':'b','polygon':[[5000,5000],[8000,5000],[8000,8000],[5000,8000]],'thickness_mm':200}]
        self.assertAlmostEqual(a.validate_model(m)['metrics']['footprint_area_m2'],13)

    def test_nonfinite_and_boolean_dimensions_rejected(self):
        for bad in (math.nan,math.inf,True,0,-1):
            m=model();m['storeys'][0]['height_mm']=bad;self.assertFalse(a.validate_model(m)['ok'])

    def test_duplicate_ids_and_self_intersection(self):
        m=model();m['storeys'][0]['slabs'][0]['id']='living';self.assertFalse(a.validate_model(m)['ok'])
        m=model();m['site']['boundary']=[[0,0],[10000,10000],[0,10000],[10000,0]];self.assertFalse(a.validate_model(m)['ok'])

    def test_concave_boundary_crossing_is_detected(self):
        m=model();m['site']['boundary']=[[0,0],[10000,0],[10000,3000],[3000,3000],[3000,10000],[0,10000]]
        self.assertTrue(any(x['code']=='OUTSIDE_SITE' for x in a.validate_model(m)['issues']))

    def test_space_overlap_rejected(self):
        m=model();s=copy.deepcopy(m['storeys'][0]['spaces'][0]);s['id']='overlap';m['storeys'][0]['spaces'].append(s)
        self.assertTrue(any(x['code']=='SPACE_OVERLAP' for x in a.validate_model(m)['issues']))

    def test_slab_context_blocker_stops_preparation(self):
        m=model();m['storeys'][0]['slabs'][0]['polygon']=[[2000,2000],[8000,2000],[8000,8000],[2000,8000]]
        self.assertTrue(a.validate_model(m)['ok']);review=a.architect_review(m)
        self.assertFalse(review['ok']);self.assertTrue(any(x['code']=='SPACE_OUTSIDE_SLAB' and x['severity']=='BLOCKER' for x in review['findings']))
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'model.json';path.write_text(json.dumps(m));run=a.prepare(path,Path(temp)/'jobs')
            self.assertEqual(run['status'],'architect_review_blocked');self.assertFalse(run['target_results'])

    def test_coordination_evidence_parameters_and_raised_sill(self):
        m=model();m['storeys'][0]['openings'][0]['sill_mm']=100
        m['storeys'][0]['columns']=[{'id':'c','center':[500,500],'width_mm':200,'depth_mm':200,'height_mm':3000}]
        m['unresolved']=['MEP to review'];r=a.architect_review(m)
        codes={x['code'] for x in r['findings']}
        self.assertTrue({'DOOR_HAS_RAISED_SILL','COLUMN_OUTSIDE_SLAB_CONTEXT','UNRESOLVED_INPUT_REGISTER_ACTIVE'}<=codes)
        self.assertTrue(all('editable_targets' in x and 'evidence' in x for x in r['findings']))

    def test_malformed_source_link_is_validation_error(self):
        m=model();m['legal_constraints']={'constraint_source_ids':42}
        self.assertFalse(a.validate_model(m)['ok'])
        self.assertFalse(a.architect_review([])['ok'])

    def test_opening_invalid_host_fit_and_overlap(self):
        for change in ({'host_wall_id':'missing'},{'offset_mm':7800},{'sill_mm':2000}):
            m=model();m['storeys'][0]['openings'][0].update(change);self.assertFalse(a.validate_model(m)['ok'])
        m=model();o=copy.deepcopy(m['storeys'][0]['openings'][0]);o['id']='collision';m['storeys'][0]['openings'].append(o)
        self.assertTrue(any(x['code']=='OPENING_OVERLAP' for x in a.validate_model(m)['issues']))

    def test_real_wall_void_volume(self):
        pieces=a.prisms(model());walls=[p for p in pieces if p['role']=='walls']
        volume=sum(a.polygon(p['polygon'],'p').area*p['height_mm'] for p in walls)
        self.assertAlmostEqual(volume,8000*200*3000-1000*200*2200)
        self.assertTrue(any(p['role']=='door' and p['source_id']=='entry' for p in pieces))

    def test_courtyard_hole_preserved(self):
        m=model();m['storeys'][0]['slabs'][0]['holes']=[[[3000,3000],[3000,5000],[5000,5000],[5000,3000]]]
        m['storeys'][0]['spaces'][0]['holes']=copy.deepcopy(m['storeys'][0]['slabs'][0]['holes'])
        self.assertTrue(a.validate_model(m)['ok']);floor=next(p for p in a.prisms(m) if p['role']=='slabs')
        self.assertEqual(len(floor['holes']),1);self.assertAlmostEqual(a.polygon(floor['polygon'],'p',floor['holes']).area,60e6)

    def test_sources_metadata_never_becomes_legal_verification(self):
        m=model();m['legal_constraints']={'building_coverage_max_percent':80,'constraint_source_ids':['r1'],'sources':[dict(id='r1',authority='unknown',title='Claim',version='1',locator='1',url_or_file='https://example.test')]}
        r=a.validate_model(m);self.assertEqual(r['checks'][0]['status'],'UNVERIFIED');self.assertFalse(r['checks'][0]['legal_authority_verified'])

    def test_exceeded_numeric_limit_blocks_generation(self):
        m=model();m['legal_constraints']={'max_height_mm':2000}
        self.assertFalse(a.validate_model(m)['ok'])
        with self.assertRaises(a.ArchitectureError):a.generate_script(m,'sketchup')

    def test_six_domains_and_user_supplied_area_criterion(self):
        report=a.architect_review(model(),{'min_room_area_m2':70})
        self.assertEqual(len(report['domains']),6);self.assertTrue(any(x['code']=='ROOM_AREA_CRITERION' for x in report['findings']))

    def test_native_python_scripts_compile_and_source_is_encoded(self):
        m=model();m['project']['id']="bad'); raise Exception('injection"
        for target in ('rhino','blender'):
            text=a.generate_script(m,target);self.assertTrue(text.startswith('# Generated by ArchJIA\n'));compile(text,'generated','exec')
            self.assertNotIn(m['project']['id'],text)
        text=a.generate_script(m,'sketchup');self.assertNotIn(m['project']['id'],text)

    def test_blender_closed_meshes_preserve_hole_and_volume(self):
        m=model();hole=[[[3000,3000],[3000,5000],[5000,5000],[5000,3000]]]
        m['storeys'][0]['slabs'][0]['holes']=hole;m['storeys'][0]['spaces'][0]['holes']=hole
        script=a.generate_script(m,'blender');payload=json.loads(base64.b64decode(re.search(r"base64.b64decode\('([A-Za-z0-9+/=]+)'\)",script)[1]))
        from collections import Counter
        meshes=payload['meshes']
        for mesh in meshes:
            edges=Counter(tuple(sorted((p,q))) for face in mesh['faces'] for p,q in zip(face,face[1:]+face[:1]))
            self.assertTrue(all(count==2 for count in edges.values()),mesh['id'])
        slab=next(x for x in meshes if x['id']=='floor');volume=0
        for face in slab['faces']:
            p=slab['vertices'][face[0]]
            for i in range(1,len(face)-1):
                q=slab['vertices'][face[i]];r=slab['vertices'][face[i+1]]
                cross=(q[1]*r[2]-q[2]*r[1],q[2]*r[0]-q[0]*r[2],q[0]*r[1]-q[1]*r[0])
                volume+=sum(p[j]*cross[j] for j in range(3))/6
        self.assertAlmostEqual(volume,60*0.2)

    def test_generated_blender_exec_respects_scene_units_and_semantic_materials(self):
        class Item(dict):
            def __init__(self,name,**kw):super().__init__();self.name=name;self.__dict__.update(kw)
        objects=[];meshes=[];materials=[];collections=[]
        def mesh_new(name):
            item=Item(name,materials=[],users=1)
            item.from_pydata=lambda vertices,edges,faces:item.update(vertices=vertices,faces=faces)
            item.update=lambda *args,**kw:dict.update(item,*args,**kw)
            meshes.append(item);return item
        def object_new(name,mesh):
            item=Item(name,data=mesh);objects.append(item);return item
        def material_new(name):
            item=Item(name,users=1,node_tree=SimpleNamespace(nodes=SimpleNamespace(get=lambda name:None)))
            materials.append(item);return item
        def collection_new(name):
            entries=[];item=Item(name,objects=SimpleNamespace(link=entries.append));collections.append(item);return item
        scene=SimpleNamespace(unit_settings=SimpleNamespace(scale_length=.001),collection=SimpleNamespace(children=SimpleNamespace(link=lambda value:None)))
        bpy=SimpleNamespace(context=SimpleNamespace(scene=scene),data=SimpleNamespace(filepath='',
            meshes=SimpleNamespace(new=mesh_new),objects=SimpleNamespace(new=object_new),materials=SimpleNamespace(new=material_new),collections=SimpleNamespace(new=collection_new)))
        with mock.patch.dict(sys.modules,{'bpy':bpy}):
            namespace={};exec(compile(a.generate_script(model(),'blender'),'generated-blender','exec'),namespace)
        floor=next(x for x in meshes if x.name=='floor')
        self.assertAlmostEqual(max(p[0] for p in floor['vertices']),9000)
        wall=next(x for x in objects if x.get('ArchJIA.SourceId')=='south')
        self.assertEqual(wall['ArchJIA.ProjectId'],'example');self.assertEqual(wall['ArchJIA.Role'],'walls')
        self.assertEqual(wall['ArchJIA.StoreyId'],'ground');self.assertTrue(wall.data.materials)
        self.assertEqual(namespace['ARCHJIA_RESULT']['source_units'],'mm')
        scene.unit_settings.scale_length=0
        with mock.patch.dict(sys.modules,{'bpy':bpy}),self.assertRaisesRegex(RuntimeError,'unit scale'):
            exec(compile(a.generate_script(model(),'blender'),'generated-blender','exec'),{})

    def test_generated_rhino_metadata_is_recognized_by_project_audit(self):
        script=a.generate_script(model(),'rhino');tree=ast.parse(script)
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='add_brep')
        class Attributes:
            def __init__(self):self.values={}
            def SetUserString(self,key,value):self.values[key]=value
            def AddToGroup(self,value):pass
        attrs=[]
        def insert(brep,attributes):attrs.append(attributes);return 'native-id'
        ns={'data':{'project_id':'example','source_sha256':'a'*64},'materials':{'default#C9C9C9':2},'group':1,'created':[],
            'Rhino':SimpleNamespace(DocObjects=SimpleNamespace(ObjectAttributes=Attributes,ObjectMaterialSource=SimpleNamespace(MaterialFromObject=1))),
            'System':SimpleNamespace(Guid=SimpleNamespace(Empty='empty')),'doc':SimpleNamespace(Objects=SimpleNamespace(AddBrep=insert))}
        module=ast.Module(body=[function],type_ignores=[]);exec(compile(module,'rhino-generated-add','exec'),ns)
        ns['add_brep'](SimpleNamespace(IsValid=True,IsSolid=True),{'id':'south-part-1','source_id':'south','role':'walls','storey_id':'ground'})
        self.assertEqual(attrs[0].values['ArchJIA.ProjectId'],'example')
        self.assertEqual(attrs[0].values['ArchJIA.Role'],'walls');self.assertEqual(attrs[0].values['ArchJIA.SourceId'],'south')

    def test_sketchup_generated_script_ruby_compiles(self):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from test_native_sketchup import run_ruby
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp);script=directory/'generated.rb';script.write_text(a.generate_script(model(),'sketchup'),encoding='utf-8')
            run_ruby('RubyVM::InstructionSequence.compile_file('+json.dumps(str(script).replace(chr(92),'/'))+')',directory)

    def test_sketchup_generated_receipt_uses_supported_exclusive_file_mode(self):
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from test_native_sketchup import run_ruby
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp);output=directory/'receipt.txt'
            source=a.generate_script(model(),'sketchup')
            mode=re.search(r"File\.open\(data\['receipt_path'\], ([^\n]+)\) \{",source)[1]
            path=json.dumps(str(output).replace(chr(92),'/'))
            run_ruby('File.open('+path+', '+mode+') { |file| file.write("回执".force_encoding("UTF-8")) }; begin; File.open('+path+', '+mode+') { |file| file.write("bad") }; raise "replayed"; rescue Errno::EEXIST; end',directory)
            self.assertEqual(output.read_text(encoding='utf-8'),'回执')

    def test_advanced_geometry_validated_and_target_explicit(self):
        m=model();m['advanced_geometry']=[{'id':'tube','kind':'pipe','material':'rc','rail':[[0,0,0],[0,0,1000]],'radius_mm':100}]
        self.assertTrue(a.validate_model(m)['ok']);compile(a.generate_script(m,'rhino'),'rhino','exec')
        for target in ('sketchup','blender'):
            with self.assertRaisesRegex(a.ArchitectureError,'Freeform'):a.generate_script(m,target)
        m['advanced_geometry'][0]['radius_mm']=0;self.assertFalse(a.validate_model(m)['ok'])

    def test_all_four_rhino_freeform_contracts(self):
        examples=[{'kind':'profile_extrusion','profile':[[0,0,0],[100,0,0],[0,100,0]],'vector_mm':[0,0,100]},
            {'kind':'loft','sections':[[[0,0,0],[100,0,0],[0,100,0]],[[0,0,100],[200,0,100],[0,200,100]]]},
            {'kind':'revolve','profile':[[100,0,0],[100,0,100]],'axis_start':[0,0,0],'axis_end':[0,0,100]},
            {'kind':'pipe','rail':[[0,0,0],[0,0,100]],'radius_mm':10}]
        for example in examples:
            m=model();m['advanced_geometry']=[dict(example,id='advanced',material='rc')]
            self.assertTrue(a.validate_model(m)['ok']);compile(a.generate_script(m,'rhino'),'rhino','exec')

    def test_malformed_advanced_collection_and_items(self):
        for bad in ('bad',[None],[{}]):
            m=model();m['advanced_geometry']=bad;self.assertFalse(a.validate_model(m)['ok'])

    def test_plan_contains_semantic_layers_and_safe_ids(self):
        from core import plans
        m=model();m['storeys'][0]['walls'][0]['id']='墙体 南';m['storeys'][0]['openings'][0]['host_wall_id']='墙体 南'
        p=a.drawing_plan(m);self.assertTrue(plans.validate(p)['ready_to_draw']);self.assertTrue(any(x.get('role')=='walls' or x['layer'].endswith('WALLS') for x in p['entities']))

    def test_run_hashes_and_compared_metrics(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'model.json';source.write_text(json.dumps(model()))
            one=a.prepare(source,root/'jobs',targets=['sketchup','blender']);two=a.prepare(source,root/'jobs',targets=['sketchup'])
            self.assertTrue(one['ok']);self.assertFalse(one['host_executed']);self.assertTrue(a.verify_run(one['run_path'])['ok'])
            r=a.compare(one['run_path'],two['run_path'],{'objectives':[{'metric':'gross_floor_area_m2','direction':'target','target':64}]})
            self.assertEqual(r['weighted_improvement'],0);self.assertFalse(r['automatic_design_generated'])
            (Path(one['output_dir'])/'preview.svg').write_text('tampered')
            self.assertFalse(a.verify_run(one['run_path'])['ok'])

    def test_project_cli_stages_preserve_source_and_verify_latest_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp);source=directory/'input.json';source.write_text(json.dumps(model()))
            before=source.read_bytes();root=directory/'project'
            created=a.project_init(root,'New project','concept',source,targets=['blender'])
            manifest=Path(created['manifest_path']);self.assertTrue(a.project_check(manifest)['ok'])
            self.assertEqual(source.read_bytes(),before);self.assertEqual(a.project_status(manifest)['status'],'not_run')
            planned=a.project_run(manifest,plan=True);self.assertTrue(planned['plan_only']);self.assertFalse((root/'outputs').exists())
            for stage in ('parse','validate','build'):
                result=a.project_run(manifest,stage);self.assertTrue(result['ok']);self.assertFalse(result['host_executed'])
                self.assertTrue(a.project_status(manifest)['ok']);self.assertEqual(a.project_status(manifest)['stage'],stage)
            (Path(result['run_path']).parent/'parsed-requirements.json').write_text('tampered')
            self.assertFalse(a.project_status(manifest)['ok'])
            with self.assertRaises(a.ArchitectureError):a.project_init(root,'Do not overwrite')

    def test_empty_project_never_invents_site_dimensions_and_blocks_generation(self):
        with tempfile.TemporaryDirectory() as temp:
            created=a.project_init(Path(temp)/'project','Needs input')
            self.assertFalse(created['model_ready']);check=a.project_check(created['manifest_path']);self.assertFalse(check['ok'])
            result=a.project_run(created['manifest_path'],'build');self.assertFalse(result['ok']);self.assertEqual(result['status'],'validation_failed')
            self.assertFalse(list(Path(result['run_path']).parent.rglob('model-*.rb')))

    def test_project_manifest_paths_and_status_pointer_cannot_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'project';created=a.project_init(root,'Project')
            path=Path(created['manifest_path']);manifest=a.read(path);manifest['model_path']='../private.json';path.write_text(json.dumps(manifest))
            with self.assertRaises(a.ArchitectureError):a.project_check(path)
            manifest['model_path']='model/building_model.json';path.write_text(json.dumps(manifest))
            (root/'archjia.status.json').write_text(json.dumps({'schema_version':'archjia-project-status/1','run_path':'../elsewhere/project-run.json'}))
            with self.assertRaises(a.ArchitectureError):a.project_status(path)

    def test_project_cli_parser_executes_init_and_plan(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'source.json';source.write_text(json.dumps(model()))
            script=Path(__file__).resolve().parents[1]/'scripts/architecture_workflow.py'
            init=subprocess.run([sys.executable,'-B',str(script),'project','init',str(root/'project'),'--title','CLI','--mode','concept','--model',str(source)],capture_output=True,timeout=30)
            self.assertEqual(init.returncode,0,init.stdout.decode(errors='replace'))
            prepared=subprocess.run([sys.executable,'-B',str(script),'project','run',str(root/'project/archjia.project.json'),'--stage','build','--plan'],capture_output=True,timeout=30)
            self.assertEqual(prepared.returncode,0,prepared.stdout.decode(errors='replace'));self.assertTrue(json.loads(prepared.stdout)['plan_only'])

    def test_blender_background_job_contract_and_exact_hash_execution(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import blender_job
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'model.json';source.write_text(json.dumps(model()));script=root/'job.py'
            prepared=blender_job.prepare(source,script,{'blend_path':str(root/'new.blend'),'export_path':str(root/'new.glb'),'captures':[{'view':'top','output_path':str(root/'top.png')}],'named_views':['top']})
            compile(script.read_text(),'blender-job','exec');self.assertFalse(prepared['host_executed'])
            executable=root/'blender.exe';executable.write_bytes(b'host-placeholder-not-executed')
            with mock.patch.object(blender_job.subprocess,'run') as launch:
                for intent,sha in [(False,prepared['sha256']),(True,'0'*64)]:
                    with self.assertRaises(ValueError):blender_job.run(executable,script,sha,intent)
                launch.assert_not_called();launch.return_value=SimpleNamespace(returncode=0,stdout='actual captured output',stderr='')
                result=blender_job.run(executable,script,prepared['sha256'],True)
                command=launch.call_args.args[0];self.assertIn('--factory-startup',command);self.assertIn('--disable-autoexec',command);self.assertIn('--background',command)
                self.assertFalse(result['existing_application_session_used']);self.assertEqual(Path(result['stdout_path']).read_text(),'actual captured output')
                with self.assertRaises(ValueError):blender_job.run(executable,script,prepared['sha256'],True)
                self.assertEqual(launch.call_count,1)

    def test_blender_background_job_rejects_colliding_outputs_and_existing_receipts(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import blender_job
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'model.json';source.write_text(json.dumps(model()))
            for job in ({'status_path':str(root/'x.png'),'captures':[{'view':'top','output_path':str(root/'x.png')}]},{'captures':[{'view':'top','output_path':'relative.png'}]}):
                with self.assertRaises(ValueError):blender_job.prepare(source,root/'job.py',job)
            (root/'status.json.started').write_text('previous job')
            with self.assertRaises(ValueError):blender_job.prepare(source,root/'job.py',{'status_path':str(root/'status.json')})

    def test_requirements_docx_and_text_keep_source_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);path=root/'requirements.txt';path.write_text('用地面积：100\n层数：2',encoding='utf-8')
            r=a.parse_requirements(path);self.assertEqual(r['extracted_candidates']['site_area_m2'],100);self.assertTrue(r['requires_human_review'])
            path=root/'requirements.docx'
            with zipfile.ZipFile(path,'w') as z:z.writestr('word/document.xml','<w:document xmlns:w="urn:w"><w:t>site area: 80</w:t></w:document>')
            self.assertEqual(a.parse_requirements(path)['extracted_candidates']['site_area_m2'],80)

    def test_real_text_pdf_requirements_without_overlaying_sys_path(self):
        before=list(sys.path)
        try:module=a._pdf_module()
        except a.ArchitectureError:self.skipTest('Pinned PDF text package is not installed')
        from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'brief.pdf';writer=module.PdfWriter();page=writer.add_blank_page(width=612,height=792)
            font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
            page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):font})})
            stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 50 700 Td (site area: 120) Tj ET')
            page[NameObject('/Contents')]=writer._add_object(stream)
            with path.open('wb') as output:writer.write(output)
            result=a.parse_requirements(path);self.assertEqual(result['extracted_candidates']['site_area_m2'],120)
            self.assertEqual(result['source_sha256'],a.file_hash(path));self.assertTrue(result['requires_human_review'])
        self.assertEqual(sys.path,before)

    def test_render_prepare_does_not_submit_or_claim_render(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'ref.png';path.write_bytes(b'\x89PNG\r\n\x1a\n')
            r=a.render_prepare(path,style='custom',custom_style='brick and soft light')
            self.assertEqual(r['source_image']['sha256'],a.file_hash(path));self.assertFalse(r['submitted']);self.assertFalse(r['rendered'])
            self.assertEqual(a.render_prepare(path,style=' 黄昏 ')['style'],'golden-hour')
            self.assertEqual(a.render_prepare(path,style='WHITE MODEL')['style'],'white-clay-model')
            with self.assertRaises(a.ArchitectureError):a.render_prepare(path,style='invented')


if __name__=='__main__':unittest.main()
