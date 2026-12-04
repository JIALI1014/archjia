"""Physical scale requires vector evidence, not a numeric dimension label."""
import copy,json,math,sys,tempfile,unittest
from pathlib import Path
from unittest import mock
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import cad_file_job as job


class PlotContractTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=self.root/'source.dxf';self.source.write_bytes(b'fixture-not-executed')
        self.options={'plot_mode':'fixed','scale_denominator':50,'paper_name':'ISO full bleed A3 (420.00 x 297.00 MM)',
                      'paper_size_mm':[420,297],'plot_window_mm':[0,0,20000,14000]}
    def tearDown(self):self.temp.cleanup()
    def test_default_fit_and_old_manifest_are_preserved(self):
        result=job.prepare(self.source,self.root);m=json.loads(Path(result['manifest_path']).read_text())
        self.assertEqual(m['plot']['mode'],'fit');self.assertIn('"_E" "_F"',Path(result['script_path']).read_text())
        # The byte-identical legacy contract is for ASCII SCR strings. A v2
        # Unicode folder deliberately adds the LISPSYS guard and chr() strings;
        # that separate behavior is checked below. Do not let the machine's
        # TEMP directory silently change which contract this assertion tests.
        ascii_manifest={**m,'folder':str(Path(self.root.anchor)/'archjia-legacy-ascii')}
        old={k:v for k,v in ascii_manifest.items() if k!='plot'};old['schema_version']='archjia-cad-file-job/1'
        self.assertEqual(job.script_for(ascii_manifest),job.script_for(old))
    def test_fixed_contract_binds_window_paper_and_scale_to_script(self):
        r=job.prepare(self.source,self.root,**self.options);m=json.loads(Path(r['manifest_path']).read_text());s=Path(r['script_path']).read_text()
        self.assertEqual(m['schema_version'],'archjia-cad-file-job/2');self.assertIn('"_W" "0,0" "20000,14000" "1=50"',s)
        self.assertNotIn('"_F"',s);self.assertIn('ARCHJIA_PLOT_MM_UNITS_REQUIRED',s)
        self.assertEqual(job.digest(r['manifest_path']),r['sha256'])
    def test_invalid_plot_options_create_no_job_and_never_execute(self):
        changes=[{'scale_denominator':0},{'scale_denominator':True},{'scale_denominator':float('nan')},
                 {'paper_name':''},{'paper_size_mm':[297,420]},{'plot_window_mm':[0,0,0,1]},
                 {'plot_window_mm':[0,0,30000,20000]},{'plot_mode':'fit'},
                 {'pdf':False},{'paper_name':'bad\n(command injected)'},
                 {'scale_proof':{'line_mm':[0,0,1000,0],'color_rgb':[1,2,3],'tolerance_mm':2}}]
        with mock.patch.object(job,'verify_executable') as verify,mock.patch.object(job.subprocess,'Popen') as execute:
            for change in changes:
                with self.subTest(change=change),self.assertRaises(ValueError):job.prepare(self.source,self.root,**{**self.options,**change})
            verify.assert_not_called();execute.assert_not_called()
        self.assertFalse((self.root/'jobs').exists())
    def test_reviewed_manifest_does_not_allow_edited_scale_with_old_script(self):
        r=job.prepare(self.source,self.root,**self.options);p=Path(r['manifest_path']);m=json.loads(p.read_text());m['plot']['scale_denominator']=100;p.write_text(json.dumps(m))
        with mock.patch.object(job,'verify_executable') as verify,mock.patch.object(job.subprocess,'Popen') as execute:
            with self.assertRaisesRegex(ValueError,'changed'):job.run(p,job.digest(p),'not-executed',True,root=self.root)
            verify.assert_not_called();execute.assert_not_called()
    def test_non_mm_source_is_rejected_before_engine_signature_or_execution(self):
        r=job.prepare(self.source,self.root,**self.options)
        with mock.patch.object(job,'inspect_artifacts',return_value={'ok':True,'source':{'units':6}}),mock.patch.object(job,'verify_executable') as verify,mock.patch.object(job.subprocess,'Popen') as execute:
            with self.assertRaisesRegex(ValueError,'millimetre'):job.run(r['manifest_path'],r['sha256'],'not-executed',True,root=self.root)
            verify.assert_not_called();execute.assert_not_called()
    def test_localized_media_and_unicode_output_use_ascii_scr_without_global_engine_change(self):
        options={**self.options,'paper_name':'ISO A3 (420.00 x 297.00 毫米)'}
        r=job.prepare(self.source,self.root/'中文目录',**options);s=Path(r['script_path']).read_text()
        self.assertTrue(s.isascii());self.assertIn('(chr 27627)',s)
        self.assertIn('ARCHJIA_UNICODE_LISP_REQUIRED',s);self.assertNotIn('(setvar "LISPSYS"',s)


class PhysicalPdfTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Optional libraries are used in a separate interpreter in production;
        # the dedicated test process can load them to build actual PDF fixtures.
        sys.path.insert(0,str(ROOT/'runtime/interop-site'))
        from scripts import cad_pdf_validation
        cls.validator=cad_pdf_validation
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        import ezdxf
        d=ezdxf.new();d.units=4;e=d.modelspace().add_line((0,0),(1000,0));e.rgb=(240,0,200);self.source=self.root/'source.dxf';d.saveas(self.source)
        self.plot=job.plot_options('fixed',50,[0,0,20000,14000],[420,297],scale_proof={'line_mm':[0,0,1000,0],'color_rgb':[240,0,200],'tolerance_mm':0.05},paper_name='A3')
    def tearDown(self):self.temp.cleanup()
    def pdf(self,length=20,paper=(420,297),user_unit=1,form=False):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject,NameObject,DictionaryObject,ArrayObject,FloatObject,NumberObject
        w=PdfWriter();p=w.add_blank_page(width=paper[0]*72/25.4/user_unit,height=paper[1]*72/25.4/user_unit)
        if user_unit!=1:p[NameObject('/UserUnit')]=FloatObject(user_unit)
        line=f'0.9411764706 0 0.7843137255 RG 0 0 m {length*72/25.4/user_unit} 0 l S\n'.encode()
        s=DecodedStreamObject()
        if form:
            target=DecodedStreamObject();target.set_data(line)
            target.update({NameObject('/Type'):NameObject('/XObject'),NameObject('/Subtype'):NameObject('/Form'),NameObject('/BBox'):ArrayObject([NumberObject(-1),NumberObject(-1),NumberObject(1000),NumberObject(1000)]),NameObject('/Matrix'):ArrayObject([NumberObject(1),NumberObject(0),NumberObject(0),NumberObject(1),NumberObject(10),NumberObject(10)])})
            p[NameObject('/Resources')]=DictionaryObject({NameObject('/XObject'):DictionaryObject({NameObject('/Ruler'):w._add_object(target)})})
            s.set_data(b'q 1 0 0 1 10 10 cm /Ruler Do Q')
        else:s.set_data(b'q 1 0 0 1 10 10 cm '+line+b'Q')
        p[NameObject('/Contents')]=w._add_object(s);path=self.root/(str(length)+'-'+str(form)+'-'+str(user_unit)+'.pdf');w.write(path);return path
    def test_actual_physical_vector_length_not_label_is_verified(self):
        r=self.validator.validate_pdf_plot(self.pdf(),self.plot,self.source)
        self.assertTrue(r['ok'],r);self.assertTrue(r['physical_scale_verified']);self.assertAlmostEqual(r['pages'][0]['ruler_candidates'][0]['length_mm'],20)
        self.assertFalse(r['visual_layout_verified'])
    def test_wrong_ratio_and_wrong_paper_fail(self):
        self.assertFalse(self.validator.validate_pdf_plot(self.pdf(10),self.plot,self.source)['ok'])
        self.assertFalse(self.validator.validate_pdf_plot(self.pdf(paper=(297,210)),self.plot,self.source)['ok'])
    def test_form_matrix_and_userunit_are_included(self):
        self.assertTrue(self.validator.validate_pdf_plot(self.pdf(user_unit=2,form=True),self.plot,self.source)['ok'])
    def test_missing_or_ambiguous_model_ruler_fails(self):
        import ezdxf
        d=ezdxf.readfile(self.source);e=d.modelspace().add_line((0,0),(1000,0));e.rgb=(240,0,200);d.saveas(self.source)
        self.assertFalse(self.validator.validate_pdf_plot(self.pdf(),self.plot,self.source)['ok'])


if __name__=='__main__':unittest.main()
