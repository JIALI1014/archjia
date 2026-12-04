"""Actual local PDF rasterization and preservation/failure boundaries."""
import importlib.util,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'runtime/interop-site'))
spec=importlib.util.spec_from_file_location('tested_report_pdf',ROOT/'scripts/report_pdf.py');pdf=importlib.util.module_from_spec(spec);spec.loader.exec_module(pdf)

class ReportPdfTests(unittest.TestCase):
    def setUp(self):
        if not pdf.preflight(ROOT)['ok']:self.skipTest('PDF reporting optional-interop not installed')
        self.tmp=tempfile.TemporaryDirectory(prefix='archjia-report-pdf-');self.base=Path(self.tmp.name).resolve()
        self.source=self.base/'vector-fixture.pdf';self.fixture(self.source)
    def tearDown(self):
        if hasattr(self,'tmp'):self.tmp.cleanup()
    def fixture(self,path,encrypted=False,large=False):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject,NameObject
        writer=PdfWriter()
        page=writer.add_blank_page(width=20000 if large else 72,height=20000 if large else 144)
        stream=DecodedStreamObject();stream.set_data(b'0 0 1 rg 10 10 52 124 re f')
        page[NameObject('/Contents')]=writer._add_object(stream)
        writer.add_blank_page(width=144,height=72)
        if encrypted:writer.encrypt('test-fixture-only')
        with path.open('wb') as handle:writer.write(handle)
        writer.close()
    def test_real_vector_pdf_to_png_dimensions_content_and_source_preserved(self):
        original=pdf.sha(self.source);result=pdf.render(self.source,self.base/'images',[1],144,True,ROOT)
        self.assertTrue(result['ok']);self.assertEqual(pdf.sha(self.source),original);self.assertTrue(result['source_pdf_preserved'])
        image=result['images'][0];self.assertEqual((image['width_px'],image['height_px']),(144,288));self.assertEqual(image['page'],1)
        from PIL import Image
        with Image.open(image['path']) as check:
            self.assertEqual(check.size,(144,288));self.assertEqual(check.convert('RGB').getpixel((72,144)),(0,0,255))
        self.assertFalse(result['physical_drawing_scale_verified']);self.assertFalse(result['native_cad_connection_verified']);self.assertEqual(result['network_requests'],0)
    def test_requested_pages_are_one_based_and_order_preserved(self):
        result=pdf.render(self.source,self.base/'selected',[2,1],72,True,ROOT)
        self.assertEqual([x['page'] for x in result['images']],[2,1]);self.assertEqual((result['images'][0]['width_px'],result['images'][0]['height_px']),(144,72))
    def test_existing_output_never_overwritten(self):
        folder=self.base/'keep';folder.mkdir();sentinel=folder/'work.txt';sentinel.write_text('user work',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'existing'):pdf.render(self.source,folder,[1],144,True,ROOT)
        self.assertEqual(sentinel.read_text(encoding='utf-8'),'user work');self.assertEqual(len(list(folder.iterdir())),1)
    def test_confirmation_required_and_bad_pages_leave_no_output(self):
        with self.assertRaisesRegex(ValueError,'confirmed'):pdf.render(self.source,self.base/'not-created',[1],144,False,ROOT)
        for pages in ([],[0],[True],[1,1],[3],list(range(1,34))):
            with self.subTest(pages=pages),self.assertRaises(ValueError):pdf.render(self.source,self.base/'not-created',pages,144,True,ROOT)
            self.assertFalse((self.base/'not-created').exists())
    def test_encrypted_pdf_is_explicitly_refused_and_untouched(self):
        encrypted=self.base/'encrypted.pdf';self.fixture(encrypted,encrypted=True);original=pdf.sha(encrypted)
        with self.assertRaisesRegex(ValueError,'Encrypted'):pdf.render(encrypted,self.base/'no-encrypted',[1],144,True,ROOT)
        self.assertFalse((self.base/'no-encrypted').exists());self.assertEqual(pdf.sha(encrypted),original)
    def test_corrupt_pdf_and_pixel_budget_block_before_output(self):
        corrupt=self.base/'corrupt.pdf';corrupt.write_bytes(b'%PDF-1.7\nnot a valid PDF body')
        with self.assertRaises(ValueError):pdf.render(corrupt,self.base/'no-corrupt',[1],144,True,ROOT)
        self.assertFalse((self.base/'no-corrupt').exists())
        large=self.base/'large.pdf';self.fixture(large,large=True)
        with self.assertRaisesRegex(ValueError,'pixel budget'):pdf.render(large,self.base/'no-large',[1],144,True,ROOT)
        self.assertFalse((self.base/'no-large').exists())
    def test_dpi_limits_and_relative_paths_are_refused(self):
        for dpi in (0,71,301,float('nan'),True):
            with self.subTest(dpi=dpi),self.assertRaisesRegex(ValueError,'dpi'):pdf.render(self.source,self.base/'bad-dpi',[1],dpi,True,ROOT)
        with self.assertRaisesRegex(ValueError,'absolute'):pdf.render(Path('relative.pdf'),self.base/'bad-source',[1],144,True,ROOT)
        with self.assertRaisesRegex(ValueError,'absolute'):pdf.render(self.source,Path('relative-output'),[1],144,True,ROOT)
    def test_missing_interop_does_not_use_global_libraries(self):
        result=pdf.preflight(self.base)
        self.assertFalse(result['ok']);self.assertEqual(result['state'],'MISSING_DEPENDENCY');self.assertFalse(result['global_python_fallback'])

if __name__=='__main__':unittest.main()
