"""Numeric CAD migration acceptance: independent fixtures, no real CAD process."""
import copy,json,math,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from core import plans


def legacy(entities,dimensions=None):
    return {'schemaVersion':'1.0','metadata':{'units':'mm','title':'Independent numeric test'},'calibration':{'mode':'measured-source'},'drawingSettings':{'outputScale':50},'entities':entities,'sourceDimensions':dimensions or []}


def all_types():
    def entity(id,typ,**kw):return dict(id=id,type=typ,layer='A-GEOM',**kw)
    return [entity('line','line',start=[0,0],end=[1000,0]),
        entity('polyline','polyline',points=[[0,0],[1000,0],[1000,500]],closed=False),
        entity('rectangle','rectangle',origin=[0,0],width=1000,height=500),
        entity('wall','wall',path=[[0,0],[4000,0]],thickness=200,openings=[{'offset':1000,'width':900,'kind':'door','tag':'D1'}]),
        entity('door','door',hinge=[1000,0],width=900,rotation=90,swing='cw'),
        entity('window','window',start=[2000,0],end=[3000,0],thickness=100),
        entity('column','column',center=[2500,2500],width=400,height=400),
        entity('circle','circle',center=[400,400],radius=150),
        entity('arc','arc',center=[800,800],radius=150,startAngle=30,endAngle=170),
        entity('text','text',point=[0,0],text='QA <&>',height=175),
        entity('room','roomLabel',point=[0,0],text='Room',height=175,boundary=[[0,0],[2000,0],[2000,1000],[0,1000]]),
        entity('equipment','equipment',center=[1000,1000],width=600,height=800),
        entity('furniture','furniture',center=[1000,2000],width=1200,height=600,rotation=30),
        entity('grid','grid',start=[0,0],end=[0,5000],label='A',bubbleRadius=150),
        entity('dimension','dimension',start=[0,0],end=[1000,0],linePoint=[0,500],textOverride=''),
        entity('hatch','hatch',boundary=[[0,0],[1000,0],[1000,1000],[0,1000]],pattern='SOLID'),
        entity('table','table',origin=[0,-1000],columnWidths=[1000,1500],rows=2,rowHeight=400,cells=[{'row':0,'column':0,'text':'Name'},{'row':1,'column':1,'text':'Value'}]),
        entity('title','titleBlock',origin=[3000,-1000],width=4000,height=2000,fields=[{'label':'Project','value':'QA'},{'label':'Scale','value':'1:50'}])]


class CADParityTests(unittest.TestCase):
    def test_all_eighteen_types_become_real_geometry(self):
        source=legacy(all_types());before=copy.deepcopy(source);converted,receipt=plans.convert_legacy(source)
        self.assertEqual(source,before);self.assertEqual(18,len(receipt['entity_types']))
        self.assertTrue(plans.validate(converted)['ready_to_draw'])
        self.assertTrue(all(receipt['source_to_primitives'].values()))
        self.assertEqual({'circle','arc','hatch','line','polyline','text','dimension'},set(e['type'] for e in converted['entities']))
        self.assertEqual(2,len(converted['walls']))
        self.assertEqual(1,len(converted['rooms']))
        self.assertIn('&lt;&amp;&gt;',plans.preview(converted))
        self.assertIn('\nARC\n',plans.dxf(converted));self.assertIn('\nCIRCLE\n',plans.dxf(converted))

    def test_real_wall_gaps_survive_union(self):
        converted,_=plans.convert_legacy(legacy([all_types()[3]]));compiled=plans.compile_walls(converted)
        self.assertEqual(2,plans.topology(converted)['components'])
        from shapely.geometry import Polygon,Point
        self.assertFalse(any(Polygon(e['points_mm']).covers(Point(1400,0)) for e in compiled['entities']))

    def test_native_circle_arc_and_hatch_validation(self):
        p=plans.template();p['entities']=[{'id':'circle','type':'circle','center_mm':[0,0],'radius_mm':10}, {'id':'arc','type':'arc','center_mm':[0,0],'radius_mm':20,'start_angle_deg':350,'end_angle_deg':10}, {'id':'hatch','type':'hatch','pattern':'SOLID','loops_mm':[[[0,0],[100,0],[100,100],[0,100]],[[20,20],[40,20],[40,40],[20,40]]]}]
        self.assertTrue(plans.validate(p)['valid']);svg=plans.preview(p);self.assertIn('fill-rule="evenodd"',svg)
        for mutate in (lambda p:p['entities'][0].update(radius_mm=-1),lambda p:p['entities'][1].update(end_angle_deg=350),lambda p:p['entities'][2].update(pattern='../../bad')):
            bad=copy.deepcopy(p);mutate(bad)
            with self.assertRaises(plans.PlanError):plans.validate(bad)

    def test_source_dimensions_adjust_actual_wall_faces(self):
        entities=[{'id':'west','type':'wall','layer':'A-WALL','path':[[0,6000],[0,0]],'thickness':200}, {'id':'east','type':'wall','layer':'A-WALL','path':[[9600,0],[9600,6000]],'thickness':200}]
        dimension={'id':'width','kind':'horizontal','value':10000,'units':'mm','start':{'entityId':'west','point':'wallFace','side':'right','endpoint':'start'},'end':{'entityId':'east','point':'wallFace','side':'right','endpoint':'end'},'evidence':{'status':'confirmed','source':'independent numeric definition'}}
        source=legacy(entities,[dimension])
        with self.assertRaisesRegex(plans.PlanError,'apply_source_dimensions'):plans.convert_legacy(source)
        result,receipt=plans.convert_legacy(source,True)
        actual=plans.topology(result);self.assertAlmostEqual(2400000,actual['area_mm2'])
        walls=result['walls'];outside=walls[1]['start_mm'][0]+100-(walls[0]['start_mm'][0]-100)
        self.assertAlmostEqual(10000,outside,places=6);self.assertAlmostEqual(10000,receipt['source_dimensions']['checks'][0]['actual_mm'])
        self.assertEqual(9600,source['entities'][1]['path'][0][0])

    def test_confirmed_opening_width_and_thickness(self):
        source=legacy([all_types()[3]],[{'id':'width','kind':'opening-width','value':1.2,'units':'m','target':{'entityId':'wall','openingTag':'D1'},'evidence':{'status':'confirmed','source':'test'}},{'id':'thickness','kind':'wall-thickness','value':.3,'units':'m','target':{'entityId':'wall'},'evidence':{'status':'confirmed','source':'test'}}])
        result,receipt=plans.convert_legacy(source,True);self.assertEqual(300,result['walls'][0]['thickness_mm'])
        self.assertAlmostEqual(1200,result['walls'][1]['start_mm'][0]-result['walls'][0]['end_mm'][0])
        self.assertEqual(2,receipt['source_dimensions']['verified_count'])

    def test_contradictory_or_unconfirmed_dimensions_fail(self):
        entity=all_types()[0];ref={'entityId':'line','point':'start'};end={'entityId':'line','point':'end'}
        constraint={'id':'a','kind':'horizontal','value':1000,'units':'mm','start':ref,'end':end,'evidence':{'status':'confirmed','source':'test'}}
        other=copy.deepcopy(constraint);other.update(id='b',value=2000)
        with self.assertRaisesRegex(plans.PlanError,'contradict'):plans.convert_legacy(legacy([entity],[constraint,other]),True)
        constraint['evidence']['status']='inferred'
        with self.assertRaisesRegex(plans.PlanError,'confirmed'):plans.convert_legacy(legacy([entity],[constraint]),True)

    def test_unit_conversion_and_unconfirmed_image_scale(self):
        source=legacy([all_types()[0]]);source['metadata']['units']='m';p,_=plans.convert_legacy(source);self.assertEqual([1000000.,0.],p['entities'][0]['end_mm'])
        source['calibration']['mode']='inferred-visual-scale';p,_=plans.convert_legacy(source);self.assertFalse(plans.validate(p)['ready_to_draw'])

    def test_conversion_writes_new_artifacts_and_source_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);original=legacy(all_types());(root/'old.json').write_text(json.dumps(original),encoding='utf-8')
            result=plans.call('archjia_cad_convert_legacy_plan',{'plan_path':'old.json','output_path':'new.json'},{'root':root})
            self.assertTrue(result['ok'],result);self.assertTrue(Path(result['receipt_path']).is_file());self.assertEqual(original,json.loads((root/'old.json').read_text()))
            again=plans.call('archjia_cad_convert_legacy_plan',{'plan_path':'old.json','output_path':'new.json'},{'root':root});self.assertFalse(again['ok'])

    def test_custom_drafting_profile_checks_scale_layers_and_categories(self):
        plan=plans.template();plan['entities']=[{'id':'l','type':'line','start_mm':[0,0],'end_mm':[100,0],'layer':'AJ-GEOMETRY'}]
        profile={'id':'my-project','drawing':{'units':'mm','modelSpaceScale':1,'allowedOutputScales':[100]},'requiredLayers':[{'name':'AJ-WALL'}],'requiredPlanContent':{'entityCategories':['walls']}}
        result=plans.standards(plan,profile);self.assertIn('OUTPUT_SCALE_NOT_IN_PROFILE',result['issues']);self.assertIn('MISSING_LAYER:AJ-WALL',result['issues']);self.assertIn('MISSING_CONTENT:walls',result['issues']);self.assertFalse(result['certified'])

    def test_native_endpoint_constraint_modifies_geometry_not_text(self):
        plan=plans.template();plan['entities']=[{'id':'l','type':'line','start_mm':[0,0],'end_mm':[960,0]}]
        plan['source_dimensions']=[{'id':'known','kind':'horizontal','value_mm':1000,'start':{'entity_id':'l','point':'start'},'end':{'entity_id':'l','point':'end'},'evidence':{'status':'confirmed','source':'numeric fixture'}}]
        self.assertFalse(plans.validate(plan)['ready_to_draw']);changed,receipt=plans.apply_dimensions(plan)
        self.assertAlmostEqual(1000,math.dist(changed['entities'][0]['start_mm'],changed['entities'][0]['end_mm']));self.assertTrue(plans.validate(changed)['ready_to_draw']);self.assertEqual(1,receipt['verified_count'])

    def test_role_override_uses_exported_identity(self):
        snapshot={'schema_version':plans.SNAPSHOT_SCHEMA,'units':'mm','process_id':1,'document_key':'doc','path':'a.skp','faces':[],'edges':[{'start_mm':[0,0,0],'end_mm':[1000,0,0],'source_id':'wall-42'}]}
        plan=plans.project(snapshot,{'view':'elevation','role_overrides':{'wall-42':'wall'}},'s.json');self.assertEqual('wall',plan['entities'][0]['role']);self.assertEqual('AJ-WALL',plan['entities'][0]['layer'])
        with self.assertRaisesRegex(plans.PlanError,'source_id'):plans.project(snapshot,{'view':'elevation','role_overrides':{'missing':'wall'}},'s.json')

    def test_source_quality_gates_are_not_dropped(self):
        source=legacy([all_types()[0]]);source['entities'][0]['confidence']=.5
        source['qualityGates']={'minimumScore':80,'minimumEntityConfidence':.9,'requiredCategories':['walls']}
        plan,_=plans.convert_legacy(source);result=plans.validate(plan)
        self.assertFalse(result['ready_to_draw']);self.assertIn('LOW_SOURCE_CONFIDENCE:line',result['issues']);self.assertIn('MISSING_REQUIRED_ROLE:wall',result['issues'])

    def test_failed_conversion_does_not_leave_unreceipted_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'old.json').write_text(json.dumps(legacy(all_types())),encoding='utf-8');(root/'new.conversion.json').write_text('{}')
            result=plans.call('cad_convert_legacy_plan',{'plan_path':'old.json','output_path':'new.json'},{'root':root})
            self.assertEqual('OUTPUT_EXISTS',result['code']);self.assertFalse((root/'new.json').exists())

    def test_drafting_profile_normalizes_paper_sizes_and_owned_style(self):
        profile={'id':'design-office','drawing':{'units':'mm','modelSpaceScale':1,'angleUnit':'decimal-degrees'},'requiredLayers':[{'name':'A-WALL','color':7,'lineweight':35,'linetype':'Continuous'}],'textStyle':{'name':'Existing style must not be modified','fontCandidates':['txt.shx'],'defaultPaperHeight':3.5,'widthFactor':.8},'dimensionStyle':{'paperTextHeight':3.5,'paperArrowSize':2.5,'paperExtensionOffset':1,'paperExtensionBeyond':2,'precision':4,'suppressTrailingZeros':True}}
        native=plans.normalize_profile(profile,50)
        self.assertTrue(native['text_style']['name'].startswith('AJ-'));self.assertEqual(175,native['text_style']['height_mm']);self.assertEqual(125,native['dimension_style']['arrow_size_mm']);self.assertEqual(1,native['dimension_style']['scale_factor']);self.assertEqual(50,native['dimension_style']['extension_offset_mm']);self.assertEqual(35,native['layers'][0]['lineweight'])
        self.assertEqual(native,plans.normalize_profile(copy.deepcopy(profile),50))
        profile['dimensionStyle']['doSomethingUnknown']=True
        with self.assertRaisesRegex(plans.PlanError,'Unknown'):plans.normalize_profile(profile,50)

    def test_profile_semantic_checks_report_missing_specific_fields(self):
        plan,_=plans.convert_legacy(legacy(all_types()))
        profile={'requiredPlanContent':{'dimensionClasses':['overall'],'wallRoles':['exterior'],'titleBlockFields':['Date'],'requireDoorTags':True,'requireWindowTags':True,'requireRoomArea':True,'requireNorthArrowForSitePlans':True}}
        audit=plans.standards(plan,profile)
        for issue in ('MISSING_DIMENSION_CLASS:overall','MISSING_WALL_ROLE:exterior','MISSING_TITLE_FIELD:Date','MISSING_DOOR_TAG:door','MISSING_WINDOW_TAG:window','MISSING_DECLARED_ROOM_AREA:room','NORTH_ARROW_EVIDENCE_REQUIRED'):
            self.assertIn(issue,audit['issues'])
        self.assertFalse(audit['certified'])

    def test_profile_is_sent_without_mutating_plan_or_default_styles(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);plan=plans.template('Profile acceptance');plan['notes']=['Independent QA'];plan['entities']=[{'id':'dimension','type':'dimension','start_mm':[0,0],'end_mm':[1000,0],'offset_mm':200}]
            profile={'textStyle':{'fontCandidates':['txt.shx'],'widthFactor':.8},'dimensionStyle':{'paperTextHeight':3.5,'paperArrowSize':2.5}}
            (root/'plan.json').write_text(json.dumps(plan),encoding='utf-8');(root/'profile.json').write_text(json.dumps(profile),encoding='utf-8');calls=[]
            def native(app,method,params):
                calls.append(params)
                return {'ok':True,'result':{'completed':True,'process_id':100,'document_key':'private','created_ids':['A1'],'plan_sha256':params['plan_sha256'],'drafting_profile':params['drafting_profile']}}
            result=plans.call('cad_draw_image_plan',{'plan_path':'plan.json','standard_profile_path':'profile.json','confirmed':True},{'root':root,'native_call':native})
            self.assertTrue(result['ok'],result);self.assertTrue(calls[0]['drafting_profile']['text_style']['name'].startswith('AJ-'));self.assertEqual(plan,json.loads((root/'plan.json').read_text()));self.assertEqual(175,calls[0]['drafting_profile']['dimension_style']['text_height_mm'])

    def test_professional_prepare_corrects_semantic_layers_with_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);plan=plans.template('Layer QA');plan['entities']=[{'id':'furniture','type':'polyline','role':'furniture','layer':'A-WALL','points_mm':[[0,0],[1200,0],[1200,600],[0,600]],'closed':True}]
            (root/'plan.json').write_text(json.dumps(plan),encoding='utf-8')
            result=plans.call('cad_prepare_professional_plan',{'plan_path':'plan.json','output_path':'professional.json','receipt_path':'receipt.json'},{'root':root})
            self.assertTrue(result['ok'],result);prepared=json.loads((root/'professional.json').read_text());self.assertEqual('A-FURN',prepared['entities'][0]['layer']);self.assertEqual('A-WALL',json.loads((root/'plan.json').read_text())['entities'][0]['layer']);self.assertEqual('furniture',result['receipt']['semantic_layer_changes'][0]['role'])

    def test_swing_quadrant_and_text_rotation_are_preserved(self):
        source=legacy([all_types()[4],all_types()[9]]);source['entities'][1]['rotation']=30
        plan,_=plans.convert_legacy(source);arc=next(e for e in plan['entities'] if e['type']=='arc');self.assertEqual(0,arc['start_angle_deg']);self.assertEqual(90,arc['end_angle_deg'])
        text=next(e for e in plan['entities'] if e['source_id']=='text');self.assertEqual(30,text['rotation_deg']);self.assertIn('rotate(-30',plans.preview(plan));self.assertIn('50\n30\n',plans.dxf(plan))
        source['entities'][0]['swing']='ccw';plan,_=plans.convert_legacy(source);arc=next(e for e in plan['entities'] if e['type']=='arc');self.assertEqual(90,arc['start_angle_deg']);self.assertEqual(180,arc['end_angle_deg'])

    def test_original_hatch_spacing_and_upward_table_geometry(self):
        source=legacy([{'id':'old-hatch','type':'hatch','layer':'A-HATCH','origin':[10,20],'width':100,'height':60,'spacing':20},all_types()[16],all_types()[17]])
        plan,receipt=plans.convert_legacy(source)
        strokes=[e for e in plan['entities'] if e['source_id']=='old-hatch'];self.assertEqual(7,len(strokes))
        self.assertTrue(all(e['type']=='line' and math.isclose(e['end_mm'][0]-e['start_mm'][0],e['end_mm'][1]-e['start_mm'][1]) for e in strokes))
        table=[e for e in plan['entities'] if e['source_id']=='table' and e['type']=='line'];ys=[p[1] for e in table for p in (e['start_mm'],e['end_mm'])];self.assertEqual(-1000,min(ys));self.assertEqual(-200,max(ys))
        dividers=[e for e in plan['entities'] if e['source_id']=='title' and e['type']=='line'];self.assertEqual(1,len(dividers));self.assertEqual([3000,0],dividers[0]['start_mm'])

    def test_multiline_room_area_width_and_rotated_tag(self):
        entities=[all_types()[4],all_types()[10],all_types()[11]];entities[0].update(tag='D1',tagRotation=45);entities[1].update(area=12.5,textWidth=2400,rotation=30);entities[2].update(label='Equipment')
        plan,_=plans.convert_legacy(legacy(entities));texts=[e for e in plan['entities'] if e['type']=='text'];room=next(e for e in texts if e['source_id']=='room');self.assertEqual('Room\n12.5 m²',room['text']);self.assertEqual(2400,room['width_mm']);self.assertEqual(30,room['rotation_deg'])
        tag=next(e for e in texts if e['source_id']=='door');self.assertEqual(45,tag['rotation_deg']);self.assertEqual(3,len([e for e in plan['entities'] if e['source_id']=='equipment' and e['type']!='text']))
        self.assertIn('<tspan',plans.preview(plan))

    def test_long_text_and_unknown_curved_geometry_fail_with_source_path(self):
        source=legacy([all_types()[9]]);source['entities'][0]['text']='x'*1001
        with self.assertRaisesRegex(plans.PlanError,r'entities\[text\]'):plans.convert_legacy(source)
        source=legacy([all_types()[1]]);source['entities'][0]['bulges']=[0,1,0]
        with self.assertRaisesRegex(plans.PlanError,r'entities\[polyline\].bulges'):plans.convert_legacy(source)

    def test_fake_dimension_override_refused(self):
        source=legacy([all_types()[14]]);source['entities'][0]['textOverride']='10000'
        with self.assertRaisesRegex(plans.PlanError,'Fixed dimension'):plans.convert_legacy(source)

if __name__=='__main__':unittest.main()
