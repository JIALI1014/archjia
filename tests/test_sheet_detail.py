"""Offline DXF fixtures. Keep the broker interpreter free of the interop dependencies."""
import hashlib
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from core import sheet_detail as sd


MAKE = r"""
import runpy,sys
from pathlib import Path
base=Path(sys.argv[1])
script=runpy.run_path('skills/archjia-cad-sheet-qa/scripts/dxf_sheet.py')
e=script['load_engine']()
script['sample'](e,base/'sample.dxf')
doc=e.readfile(base/'sample.dxf')
m=doc.modelspace()
dims=list(m.query('DIMENSION'))
dims[0].dxf.text='8100'
dims[1].dxf.text=' '
s=dims[2].override()
s['dimlfac']=2
s.commit()
dims[3].dxf.geometry=''
doc.layers.new('A-HIDE')
doc.layers.get('A-HIDE').off()
dims[4].dxf.layer='A-HIDE'
m.add_text('name',height=180)
m.add_mtext('floor',dxfattribs={'char_height':200})
doc.saveas(base/'issues.dxf')
doc=e.new('R2018')
doc.units=6
doc.dimstyles.new("METRES",dxfattribs={"dimscale":1,"dimtxt":0.25,"dimasz":0.1,"dimlfac":1000})
doc.modelspace().add_aligned_dim(p1=(0,0),p2=(3,4),distance=1,dimstyle='METRES').render()
doc.saveas(base/'metres.dxf')
doc=e.new('R2007')
doc.modelspace().add_line((0,0),(1,1))
doc.saveas(base/'old.dxf')
"""


@unittest.skipUnless(sd.PYTHON.exists() and (sd.LIB/"ezdxf").is_dir(), "Requires bundled interop reader")
class SheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        subprocess.run([str(sd.PYTHON), "-I", "-B", "-X", "utf8", "-c", MAKE, temp.name],
                       cwd=sd.ROOT, timeout=60, check=True, capture_output=True)

    def manifest(self, name="sample.dxf", **fields):
        drawing = {"path":name, "sha256":hashlib.sha256((self.base/name).read_bytes()).hexdigest()}
        data = {"schema_version":sd.SCHEMA, "revision":"X", "drawing":drawing, "unit":"mm",
                "min_text_mm":2.5, "min_dimensions":5, "scale":100, "required_layers":["a-dims"],
                "expected_mm":[900, 8000, 4200]}
        data.update(fields)
        return data

    def test_real_modelspace_references_no_write(self):
        data = self.manifest()
        report = sd.review(data,self.base)
        self.assertTrue(report["ok"],report)
        self.assertEqual(self.manifest(),data)
        self.assertFalse(report["plot_verified"])
        self.assertEqual(report["metrics"]["valid_linear_dimensions"],5)
        self.assertAlmostEqual(report["metrics"]["smallest_paper_text_mm"],2.5)
        self.assertEqual(len({row["handle"] for row in report["metrics"]["anchors"]}),3)

    def test_overrides_multiplier_hidden_layer_text_height_and_display_block(self):
        report = sd.review(self.manifest("issues.dxf",required_layers=["A-HIDE"]),self.base)
        self.assertFalse(report["ok"])
        self.assertEqual(report["metrics"]["valid_linear_dimensions"],0)
        self.assertEqual(report["metrics"]["overrides"],2)
        self.assertEqual(report["metrics"]["hidden_annotations"],1)
        self.assertEqual(report["metrics"]["text_entities"],2)
        self.assertEqual(report["metrics"]["sizes_below_minimum"],2)
        self.assertIn("DIMLFAC"," ".join(report["blocks"]))
        self.assertIn("显示块"," ".join(report["blocks"]))

    def test_duplicate_anchor_needs_two_independent_dimensions(self):
        data = self.manifest(expected_mm=[900,900],required_layers=["UNUSED"])
        report = sd.review(data,self.base)
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["metrics"]["anchors"]),1)
        self.assertIn("UNUSED"," ".join(report["blocks"]))

    def test_metres_and_declared_multiplier(self):
        data = self.manifest("metres.dxf",unit="m",min_dimensions=1,expected_mm=[5000],
                             required_layers=[],expected_dimlfac=1000)
        report = sd.review(data,self.base)
        self.assertTrue(report["ok"],report)
        self.assertAlmostEqual(report["metrics"]["anchors"][0]["measured_mm"],5000)

    def test_version_and_units(self):
        for data in (self.manifest("old.dxf"),self.manifest(unit="ft")):
            self.assertFalse(sd.review(data,self.base)["ok"])

    def test_invalid_manifest_or_foreign_paths(self):
        for fields in ({"min_dimensions":True},{"scale":float("nan")},{"expected_mm":[0]},
                       {"tolerance_mm":-1},{"required_layers":["abc","ABC"]}):
            with self.assertRaises(ValueError):
                sd.review(self.manifest(**fields),self.base)
        for path in ("../file.dxf", "https://example.org/plan.dxf", "file.dwg",r"\\server\folder\a.dxf"):
            data = self.manifest()
            data["drawing"]["path"] = path
            with self.assertRaises(ValueError):
                sd.review(data,self.base)

    def test_stale_truncated_or_unavailable_engine(self):
        data = self.manifest()
        data["drawing"]["sha256"] = "0"*64
        self.assertIn("SHA-256",sd.review(data,self.base)["blocks"][0])
        (self.base/"broken.dxf").write_bytes(b'0\nSECTION\n')
        self.assertFalse(sd.review(self.manifest("broken.dxf"),self.base)["ok"])
        with patch.object(sd,"LIB",self.base):
            self.assertIn("ezdxf",sd.review(self.manifest(),self.base)["blocks"][0])


if __name__=="__main__":
    unittest.main()
