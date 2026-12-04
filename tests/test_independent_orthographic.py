"""Hand-derived geometry expectations for the new drafting implementation.

No baseline compiler or copied algorithm is used to compute expected results.
The module under test is loaded from this staging directory only.
"""
import ast
import copy
import importlib.util
import math
from pathlib import Path
import sys
import unittest


STAGING = Path(__file__).resolve().parents[1]
SOURCE = STAGING/'core'/'orthographic.py'
spec = importlib.util.spec_from_file_location('independent_drafting_subject',SOURCE)
draft = importlib.util.module_from_spec(spec)
spec.loader.exec_module(draft)


def snapshot(faces=(),edges=(),objects=()):
    return {'schema':draft.SOURCE_SCHEMA,'units':'mm','source':{'document_key':'independent-standard'},
            'objects':list(objects),'faces':list(faces),'edges':list(edges)}


def face(outer,holes=(),ident='surface',object_id='object'):
    return {'id':ident,'object_id':object_id,'outer':outer,'holes':list(holes)}


def edge(a,b,ident='segment',object_id='object'):
    return {'id':ident,'object_id':object_id,'start_mm':a,'end_mm':b}


def line_pairs(result):
    return sorted(tuple(sorted(tuple(round(v,6) for v in p) for p in (e['start'],e['end'])))
                  for e in result['plan']['entities'] if e['type']=='line')


def wall_with_two_holes():
    wall=face([[0,0,0],[6000,0,0],[6000,0,3000],[0,0,3000]],
        [[[1000,0,500],[2000,0,500],[2000,0,2500],[1000,0,2500]],
         [[3500,0,500],[4500,0,500],[4500,0,2500],[3500,0,2500]]])
    return snapshot([wall],objects=[{'id':'object','semantic_role':'wall'}])


class IndependentDraftingTests(unittest.TestCase):
    def test_module_has_only_standard_library_imports(self):
        tree=ast.parse(SOURCE.read_text(encoding='utf-8'))
        allowed={'__future__','copy','hashlib','json','math'}
        imports=[]
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):imports.extend(n.name for n in node.names)
            if isinstance(node,ast.ImportFrom):imports.append(node.module)
        self.assertTrue(set(imports)<=allowed,imports)
        self.assertFalse(any(isinstance(node,ast.Call) and isinstance(node.func,ast.Name)
                             and node.func.id in ('open','eval','exec','__import__') for node in ast.walk(tree)))

    def test_two_holes_are_three_true_material_intervals(self):
        result=draft.compile_snapshot(wall_with_two_holes(),{'cut_height_mm':1200})
        self.assertEqual(line_pairs(result),[((0.,0.),(1000.,0.)),((2000.,0.),(3500.,0.)),((4500.,0.),(6000.,0.))])
        material=[s['value_mm'] for s in result['analysis']['dimension_scope'] if s['kind']!='opening-source-gap-width']
        self.assertEqual(sorted(material),[1000,1500,1500])
        gaps=[s['value_mm'] for s in result['analysis']['dimension_scope'] if s['kind']=='opening-source-gap-width']
        self.assertEqual(gaps,[1000,1000])
        self.assertTrue(all(gap['dimension_created'] for gap in result['analysis']['opening_scope']))

    def test_concave_face_cut_is_not_its_bounding_width(self):
        # A notch removes x=2000..6000 at this height.
        outline=[[0,0,0],[6000,0,0],[6000,0,1000],[2000,0,1000],
                 [2000,0,2000],[6000,0,2000],[6000,0,3000],[0,0,3000]]
        result=draft.compile_snapshot(snapshot([face(outline)]),{'cut_height_mm':1500})
        self.assertEqual(line_pairs(result),[((0.,0.),(2000.,0.))])
        self.assertEqual(result['plan']['sourceDimensions'][0]['value'],2000)

    def test_section_of_horizontal_face_keeps_hole_and_absolute_z(self):
        surface=face([[0,0,800],[4000,0,800],[4000,3000,800],[0,3000,800]],
            [[[1000,700,800],[2000,700,800],[2000,1400,800],[1000,1400,800]]])
        result=draft.compile_snapshot(snapshot([surface]),{'view':'section','section_axis':'x',
            'section_position_mm':1500,'base_elevation_mm':900})
        self.assertEqual(line_pairs(result),[((0.,800.),(700.,800.)),((1400.,800.),(3000.,800.))])

    def test_cut_of_oblique_wall_remains_oblique_and_source_anchored(self):
        surface=face([[0,0,0],[4000,1000,0],[4000,1000,3000],[0,0,3000]],
            [[[1000,250,500],[2000,500,500],[2000,500,2000],[1000,250,2000]]])
        result=draft.compile_snapshot(snapshot([surface]),{'cut_height_mm':1200})
        self.assertEqual(line_pairs(result),[((0.,0.),(1000.,250.)),((2000.,500.),(4000.,1000.))])
        self.assertAlmostEqual(min(d['value'] for d in result['plan']['sourceDimensions']),math.hypot(1000,250))
        for row in result['provenance']['entities'].values():
            for derivation in row.get('derivations',[]):
                self.assertEqual(derivation['start_world_mm'][2],1200)
                self.assertEqual(derivation['end_world_mm'][2],1200)
                self.assertIn('start_boundary_events',derivation)

    def test_coplanar_face_retains_outer_and_hole_boundaries(self):
        surface=face([[0,0,1200],[4000,0,1200],[4000,3000,1200],[0,3000,1200]],
            [[[1000,700,1200],[2000,700,1200],[2000,1400,1200],[1000,1400,1200]]])
        result=draft.compile_snapshot(snapshot([surface]))
        self.assertEqual(len(line_pairs(result)),8)
        self.assertEqual({d['method'] for r in result['provenance']['entities'].values()
                         for d in r.get('derivations',[])},{'coplanar-face-boundary'})

    def test_cut_through_vertex_has_no_missing_or_zero_segment(self):
        triangle=face([[0,0,0],[3000,0,1500],[0,0,3000]])
        result=draft.compile_snapshot(snapshot([triangle]),{'cut_height_mm':1500})
        self.assertEqual(line_pairs(result),[((0.,0.),(3000.,0.))])

    def test_cut_outside_geometry_rejects_without_fake_section(self):
        with self.assertRaises(draft.OrthographicError) as caught:
            draft.compile_snapshot(wall_with_two_holes(),{'cut_height_mm':4000})
        self.assertEqual(caught.exception.code,'EMPTY_PROJECTION')

    def test_band_clip_retains_exact_edge_parameters(self):
        source=snapshot(edges=[edge([500,500,-100],[2500,500,1500])])
        result=draft.compile_snapshot(source)
        self.assertEqual(line_pairs(result),[((625.,500.),(2125.,500.))])
        row=next(r for r in result['provenance']['entities'].values() if 'derivations' in r)
        self.assertEqual(row['derivations'][0]['source_parameters'],[.0625,.8125])

    def test_narrow_band_on_long_edge_is_not_lost_by_parameter_tolerance(self):
        source=snapshot(edges=[edge([0,0,-1e8],[1e8,0,1e8])])
        result=draft.compile_snapshot(source,{'base_elevation_mm':0,'cut_height_mm':10})
        endpoints=line_pairs(result)[0]
        self.assertAlmostEqual(endpoints[1][0]-endpoints[0][0],5,places=5)

    def test_plan_explicit_roles_filter_wall_column_edges_only(self):
        edges=[edge([0,i*100,500],[1000,i*100,500],role,role) for i,role in enumerate(draft.ROLES)]
        objects=[{'id':role,'semantic_role':role} for role in draft.ROLES]
        result=draft.compile_snapshot(snapshot(edges=edges,objects=objects))
        roles={e['semanticRole'] for e in result['plan']['entities'] if e['type']=='line'}
        self.assertEqual(roles,set(draft.ROLES)-{'wall','column'})
        self.assertTrue({'door','window'}<=roles)

    def test_coincident_roles_keep_separate_drawable_layers(self):
        a,b=[0,0,0],[1000,0,0]
        data=snapshot(edges=[edge(a,b,'a','wall'),edge(a,b,'b','window')],
            objects=[{'id':'wall','semantic_role':'wall'},{'id':'window','semantic_role':'window'}])
        result=draft.compile_snapshot(data,{'view':'elevation'})
        self.assertEqual({e['layer'] for e in result['plan']['entities'] if e['type']=='line'},{'AJ-WALL','AJ-WINDOW'})

    def test_names_and_ids_do_not_infer_semantics(self):
        source=snapshot(edges=[edge([0,0,500],[1000,0,500],ident='WALL-door-window',object_id='wall')],
                        objects=[{'id':'wall','name':'Wall with door'}])
        result=draft.compile_snapshot(source)
        self.assertEqual(result['analysis']['role_assignments'][0]['role'],'geometry')

    def test_four_elevations_project_faces_and_explicit_edges(self):
        source=snapshot([face([[100,200,50],[1100,700,50],[1100,700,2050],[100,200,2050]])],
                        [edge([50,20,500],[80,40,700])])
        for direction,expected in (('front',((100.,50.),(1100.,50.))),
                                   ('back',((-1100.,50.),(-100.,50.))),
                                   ('right',((200.,50.),(700.,50.))),
                                   ('left',((-700.,50.),(-200.,50.)))):
            result=draft.compile_snapshot(source,{'view':'elevation','direction':direction,'base_elevation_mm':1000})
            self.assertIn(expected,line_pairs(result),direction)
            self.assertEqual(len(line_pairs(result)),5)

    def test_same_geometry_merges_all_primitive_evidence(self):
        first=face([[0,0,0],[2000,0,0],[2000,0,3000],[0,0,3000]],ident='first')
        second=copy.deepcopy(first);second['id']='second'
        result=draft.compile_snapshot(snapshot([first,second]))
        self.assertEqual(len(line_pairs(result)),1)
        row=result['provenance']['entities']['line-1']
        self.assertEqual(row['source_ids'],['first','second'])
        self.assertEqual(len(row['derivations']),2)

    def test_dimensions_resolve_to_real_line_endpoints_and_values(self):
        result=draft.compile_snapshot(wall_with_two_holes())
        by_id={e['id']:e for e in result['plan']['entities']}
        for dim in [e for e in by_id.values() if e['type']=='dimension']:
            for end in ('start','end'):
                ref=dim[end+'Reference']
                self.assertEqual(dim[end],by_id[ref['entityId']][ref['point']])
            self.assertNotIn('textOverride',dim)
        for measurement in result['plan']['sourceDimensions']:
            a=measurement['start'];b=measurement['end']
            self.assertAlmostEqual(measurement['value'],math.dist(by_id[a['entityId']][a['point']],by_id[b['entityId']][b['point']]))

    def test_inputs_unchanged_and_outputs_deterministic(self):
        data=wall_with_two_holes();opts={'cut_height_mm':1200,'output_scale':100}
        original=copy.deepcopy((data,opts))
        first=draft.compile_snapshot(data,opts)
        second=draft.compile_snapshot(data,opts)
        self.assertEqual((data,opts),original)
        self.assertEqual(first,second)

    def test_geometry_change_changes_source_evidence_hash(self):
        first=wall_with_two_holes();second=copy.deepcopy(first)
        second['faces'][0]['outer'][1][0]+=100
        # Also move its upper vertex so the face remains a rectangle.
        second['faces'][0]['outer'][2][0]+=100
        self.assertNotEqual(draft.compile_snapshot(first)['provenance']['source_sha256'],
                            draft.compile_snapshot(second)['provenance']['source_sha256'])

    def test_reject_bad_units_boolean_numbers_and_unknown_options(self):
        for mutate in (lambda d:d.update(units='in'),
                       lambda d:d['faces'][0]['outer'][0].__setitem__(0,True),
                       lambda d:d['faces'][0]['outer'][0].__setitem__(0,math.inf)):
            data=wall_with_two_holes();mutate(data)
            with self.assertRaises(draft.OrthographicError):draft.compile_snapshot(data)
        for opts in ({'output_scale':True},{'view':'section'},{'base_elevation_mm':2000},
                     {'cut_height_mm':math.nan},{'command':'arbitrary'},{'role_overrides':{'absent':'wall'}}):
            with self.assertRaises(draft.OrthographicError):draft.compile_snapshot(wall_with_two_holes(),opts)

    def test_reject_nonplanar_self_crossing_outside_and_nested_holes(self):
        bad=[]
        nonplanar=wall_with_two_holes();nonplanar['faces'][0]['outer'][0][1]=20;bad.append(nonplanar)
        crossing=snapshot([face([[0,0,0],[2000,0,2000],[0,0,2000],[2000,0,0]])]);bad.append(crossing)
        outside=wall_with_two_holes();outside['faces'][0]['holes'][0][0][0]=-100;bad.append(outside)
        nested=wall_with_two_holes();nested['faces'][0]['holes'][1]=[[1100,0,800],[1800,0,800],[1800,0,1900],[1100,0,1900]];bad.append(nested)
        for data in bad:
            with self.assertRaises(draft.OrthographicError):draft.compile_snapshot(data)


if __name__=='__main__':unittest.main()
