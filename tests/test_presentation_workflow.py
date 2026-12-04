"""Portable offline PPTX: real files, sources, notes and failure boundaries."""
import importlib.util,json,sys,tempfile,unittest,zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
spec=importlib.util.spec_from_file_location('tested_presentation_workflow',ROOT/'scripts/presentation_workflow.py')
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)

class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='archjia-presentation-test-');self.base=Path(self.temp.name).resolve()
        self.template=p.template(self.base/'input',True,ROOT);self.path=Path(self.template['spec_path'])
    def tearDown(self):self.temp.cleanup()
    def edit(self,fn):
        data=p.read_json(self.path);fn(data);self.path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    def test_plan_has_complete_story_without_host_or_disk_writes(self):
        before=set(self.base.rglob('*'));result=p.plan(self.path)
        self.assertTrue(result['ok']);self.assertEqual(result['slide_count'],9)
        self.assertFalse(result['files_written']);self.assertFalse(result['native_capture_performed']);self.assertEqual(set(self.base.rglob('*')),before)
        self.assertTrue(any('No render supplied' in s for s in result['warnings']))
    def test_missing_asset_blocks_before_output(self):
        self.edit(lambda d:d['assets'][0].update(path='assets/missing.png'))
        result=p.build(self.path,self.base/'blocked',True,ROOT)
        self.assertFalse(result['ok']);self.assertEqual(result['state'],'MISSING_ASSETS');self.assertFalse((self.base/'blocked').exists())
    def test_missing_bundled_node_never_falls_back(self):
        result=p.preflight(self.base)
        self.assertFalse(result['ok']);self.assertEqual(result['state'],'MISSING_DEPENDENCY');self.assertFalse(result['global_node_fallback'])
    def test_confirmed_is_required_before_writes(self):
        with self.assertRaisesRegex(ValueError,'confirmed'):p.build(self.path,self.base/'unconfirmed',False,ROOT)
        self.assertFalse((self.base/'unconfirmed').exists())
        with self.assertRaisesRegex(ValueError,'confirmed'):p.template(self.base/'unconfirmed',False,ROOT)
    def test_existing_output_preserved(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        output=self.base/'existing';output.mkdir();sentinel=output/'keep.txt';sentinel.write_text('foreign data',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'existing'):p.build(self.path,output,True,ROOT)
        self.assertEqual(sentinel.read_text(encoding='utf-8'),'foreign data');self.assertEqual(len(list(output.iterdir())),1)
    def test_urls_and_traversal_refused(self):
        for value in ('https://example.invalid/private.png','../escape.png'):
            with self.subTest(value=value):
                self.edit(lambda d:d['assets'][0].update(path=value))
                with self.assertRaisesRegex(ValueError,'local paths'):p.plan(self.path)
    def test_unknown_ids_duplicate_ids_and_nonfinite_coordinates(self):
        original=p.read_json(self.path)
        for change in (lambda d:d['slides'][0].update(assets=['not-supplied']),lambda d:d['assets'].append(dict(d['assets'][0])),lambda d:d['assets'][0].update(callouts=[{'label':'标注','x':float('nan'),'y':.5}])):
            self.path.write_text(json.dumps(original),encoding='utf-8');self.edit(change)
            with self.assertRaises(ValueError):p.plan(self.path)
    def test_table_is_rectangular_and_layout_specific(self):
        self.edit(lambda d:d['slides'][7].update(table=[['a','b'],['c']]))
        with self.assertRaisesRegex(ValueError,'rectangular'):p.plan(self.path)
    def test_image_signature_and_bounds_checked(self):
        bogus=self.base/'bogus.png';bogus.write_bytes(b'Not PNG'*20)
        with self.assertRaisesRegex(ValueError,'signature'):p.image_info(bogus)
    def test_real_deck_embeds_exact_media_editable_text_notes_and_sources(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        self.edit(lambda d:d['assets'][1].update(callouts=[{'label':'空间示例','x':.5,'y':.5}]))
        result=p.build(self.path,self.base/'deck',True,ROOT)
        self.assertTrue(result['ok']);self.assertEqual(result['validation']['slide_count'],9)
        self.assertEqual(result['validation']['notes_slide_count'],9);self.assertEqual(result['validation']['slides_with_editable_text'],9)
        self.assertFalse(result['powerpoint_rendering_verified']);self.assertFalse(result['preview_is_pptx_render']);self.assertEqual(result['network_requests'],0)
        sources=p.read_json(result['sources_path'])
        for row in sources['assets']:
            copied=self.base/'deck'/row['packaged_path'];self.assertEqual(p.sha(copied),row['sha256']);self.assertEqual(p.sha(Path(row['original_path'])),row['sha256'])
        with zipfile.ZipFile(result['pptx_path']) as z:
            media=[z.read(n) for n in z.namelist() if n.startswith('ppt/media/')]
            for row in sources['assets']:self.assertIn((self.base/'deck'/row['packaged_path']).read_bytes(),media)
            notes=z.read('ppt/notesSlides/notesSlide1.xml').decode('utf-8');self.assertIn('Source:',notes)
            slide=z.read('ppt/slides/slide1.xml').decode('utf-8');self.assertIn('建筑方案设计汇报',slide)
        self.assertIn('内容审阅页',Path(result['preview_path']).read_text(encoding='utf-8'))
        self.assertIn('图源',Path(result['notes_path']).read_text(encoding='utf-8'))
    def test_external_relationship_rejected(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        result=p.build(self.path,self.base/'original',True,ROOT);target=self.base/'external.pptx'
        with zipfile.ZipFile(result['pptx_path']) as src,zipfile.ZipFile(target,'w') as dst:
            for info in src.infolist():
                raw=src.read(info.filename)
                if info.filename=='ppt/slides/_rels/slide1.xml.rels':
                    text=raw.decode('utf-8');text=text.replace('</Relationships>','<Relationship Id="external" Type="https://example.invalid/type" Target="https://example.invalid/model.png" TargetMode="External"/></Relationships>');raw=text.encode('utf-8')
                dst.writestr(info,raw)
        validated=p.validate(target);self.assertFalse(validated['ok']);self.assertTrue(any('external relationship' in item for item in validated['errors']))
    def test_dense_text_and_table_refused_instead_of_silent_shrinking(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        self.edit(lambda d:d['slides'][1].update(body=['这是需要拆页的长句。'*9]*6))
        with self.assertRaisesRegex(ValueError,'capacity'):p.build(self.path,self.base/'crowded',True,ROOT)
    def test_eight_row_metrics_and_body_are_refused_instead_of_overlapping(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        self.edit(lambda d:d.update(slides=[{'layout':'metrics','title':'指标表','table':[['项目','数值']]*8,'body':['补充说明不能覆盖表格。']}]))
        with self.assertRaisesRegex(ValueError,'capacity'):p.build(self.path,self.base/'crowded-table',True,ROOT)
    def test_closing_with_image_uses_separate_text_column(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        self.edit(lambda d:d.update(slides=[{'layout':'closing','title':'总结','assets':['axon'],'body':['回顾方案回应与下一步。']}]))
        result=p.build(self.path,self.base/'closing',True,ROOT)
        with zipfile.ZipFile(result['pptx_path']) as z:
            slide=ET.fromstring(z.read('ppt/slides/slide1.xml'));image=slide.find('.//p:pic/a:spPr',p.NS)
            # The picture transform is p:spPr/a:xfrm, and body text cannot intrude.
            pic=slide.find('.//p:pic/p:spPr/a:xfrm',p.NS);left=int(pic.find('a:off',p.NS).get('x'))
            bodyshape=next(s for s in slide.findall('.//p:sp',p.NS) if '回顾方案回应' in ''.join(s.itertext()))
            bx=bodyshape.find('p:spPr/a:xfrm',p.NS);right=int(bx.find('a:off',p.NS).get('x'))+int(bx.find('a:ext',p.NS).get('cx'))
            self.assertLess(right,left)
    def test_validator_uses_real_table_rows_not_only_graphic_frame_extents(self):
        if not p.preflight(ROOT)['ok']:self.skipTest('PptxGenJS optional-scene unavailable')
        result=p.build(self.path,self.base/'table-original',True,ROOT);target=self.base/'table-outside.pptx'
        with zipfile.ZipFile(result['pptx_path']) as src,zipfile.ZipFile(target,'w') as dst:
            for info in src.infolist():
                raw=src.read(info.filename)
                if info.filename=='ppt/slides/slide8.xml':
                    node=ET.fromstring(raw)
                    for row in node.findall('.//a:tbl/a:tr',p.NS):row.set('h','4000000')
                    raw=ET.tostring(node,encoding='utf-8',xml_declaration=True)
                dst.writestr(info,raw)
        validated=p.validate(target);self.assertFalse(validated['ok']);self.assertTrue(any('table outside' in item for item in validated['errors']))

if __name__=='__main__':unittest.main()
