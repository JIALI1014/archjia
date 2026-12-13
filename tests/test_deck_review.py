"""Offline OOXML fixtures and byte-binding checks; no presentation host needed."""
import copy
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile
import zlib

from core import deck_review


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def pixel(rgb):
    def chunk(k, payload):
        return (struct.pack(">I", len(payload)) + k + payload
                + struct.pack(">I", zlib.crc32(k + payload)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,2,0,0,0))
            + chunk(b"IDAT", zlib.compress(b"\0"+bytes(rgb))) + chunk(b"IEND",b""))


def rels(*rows):
    links = "".join(f'<Relationship Id="{rid}" Type="{deck_review.REL}/{kind}" Target="{path}"/>'
                    for rid, kind, path in rows)
    return '<Relationships xmlns="' + deck_review.PKG + '">' + links + '</Relationships>'


NS = f'xmlns:p="{deck_review.PPT}" xmlns:a="{deck_review.DRAW}" xmlns:r="{deck_review.REL}"'


def pic(rid, hidden=0):
    return (f'<p:pic><p:nvPicPr><p:cNvPr id="5" name="render" hidden="{hidden}"/></p:nvPicPr>'
            f'<p:blipFill><a:blip r:embed="{rid}"/></p:blipFill></p:pic>')


def slide(content, show=1):
    return f'<p:sld {NS} show="{show}"><p:cSld><p:spTree>{content}</p:spTree></p:cSld></p:sld>'


class DeckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.deck = self.base/"报告.pptx"
        self.red, self.green, self.blue = pixel([255,0,0]), pixel([0,255,0]), pixel([0,0,255])
        (self.base/"a.png").write_bytes(self.red)
        (self.base/"b.png").write_bytes(self.green)
        # Presentation order is 3, 1, 2. Page 2 is hidden. Slide 4 and a
        # second relationship are present but never used.
        self.parts = {
            "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
            "_rels/.rels": rels(("m","officeDocument","ppt/presentation.xml")),
            "ppt/presentation.xml": (f'<p:presentation {NS}><p:sldIdLst>'
                                    '<p:sldId id="256" r:id="r3"/><p:sldId id="257" r:id="r1"/>'
                                    '<p:sldId id="258" r:id="r2"/></p:sldIdLst></p:presentation>'),
            "ppt/_rels/presentation.xml.rels":rels(*[(f"r{i}","slide",f"slides/slide{i}.xml") for i in (1,2,3,4)]),
            "ppt/slides/slide1.xml":slide(pic("green"),0),
            "ppt/slides/slide2.xml":slide(pic("red2")),
            "ppt/slides/slide3.xml":slide("<p:grpSp>"+pic("red")+pic("green",1)+"</p:grpSp>"),
            "ppt/slides/slide4.xml":slide(pic("green")),
            "ppt/media/red.png":self.red, "ppt/media/red2.png":self.red, "ppt/media/green.png":self.green,
        }
        for n in (1,2,3,4):
            self.parts[f"ppt/slides/_rels/slide{n}.xml.rels"] = rels(
                ("red","image","../media/red.png"),("red2","image","/ppt/media/red2.png"),
                ("green","image","../media/green.png"))
        self.a = {"id":"a","space":"外观","path":"a.png","sha256":sha(self.red)}
        self.b = {"id":"b","space":"大堂","path":"b.png","sha256":sha(self.green)}
        self.spec = {"schema_version":deck_review.SCHEMA,"revision":"R01","min_renders":1,
                     "required_spaces":["外观"],"renders":[self.a,self.b]}
        self.save()

    def save(self):
        with zipfile.ZipFile(self.deck,"w",compression=zipfile.ZIP_DEFLATED) as z:
            for key,value in self.parts.items():
                z.writestr(key, value)
        self.spec["deck"] = {"path":self.deck.name,"sha256":sha(self.deck.read_bytes())}

    def run_review(self):
        return deck_review.review(self.spec, self.base)

    def test_real_order_hidden_pages_duplicates_unreferenced_images(self):
        before = copy.deepcopy(self.spec)
        files = {p.name:sha(p.read_bytes()) for p in self.base.iterdir()}
        report = self.run_review()
        self.assertTrue(report["passed"])
        self.assertEqual(report["matches"][0]["exact_slides"], [1,3])
        self.assertEqual(report["matches"][1]["slides"], [])
        self.assertEqual(report["hidden_slides"], [2])
        self.assertEqual(report["unlisted_slides"], ["ppt/slides/slide4.xml"])
        self.assertEqual(report["uncounted_images"], ["ppt/media/green.png"])
        self.assertEqual(report["distinct_renders"], 1)
        self.assertEqual(len(report["media"]),1)
        self.assertFalse(report["visual_playback_verified"])
        self.assertEqual(before, self.spec)
        self.assertEqual(files,{p.name:sha(p.read_bytes()) for p in self.base.iterdir()})

    def test_multiple_file_names_and_declared_ids_do_not_inflate_count(self):
        self.spec["min_renders"]=2
        self.spec["required_spaces"].append("大堂")
        self.spec["renders"].append(dict(self.a,id="duplicate"))
        report = self.run_review()
        self.assertFalse(report["ok"])
        self.assertEqual(report["distinct_renders"], 1)
        self.assertEqual(report["unmet_spaces"], ["大堂"])

    def test_slide_loss_or_page_swap(self):
        self.a["slides"]=[2]
        self.spec["expected_slide_count"]=4
        report = self.run_review()
        self.assertFalse(report["passed"])
        self.assertEqual(len(report["blocks"]),2)
        self.assertIn("指定页",report["blocks"][1])

    def test_reviewed_reencoded_mapping_is_explicit_and_deduplicated(self):
        self.spec.update(min_renders=2,required_spaces=["外观","大堂"])
        self.parts["ppt/slides/slide2.xml"] = slide(pic("green"))
        self.parts["ppt/media/green.png"] = self.blue
        self.save()
        self.assertFalse(self.run_review()["ok"])
        self.b.update(slides=[3],reviewed_media=[{"sha256":sha(self.blue),"reviewer":"评审员"}])
        result = self.run_review()
        self.assertTrue(result["passed"])
        self.assertEqual(result["matches"][1]["exact_slides"], [])
        self.assertEqual(result["matches"][1]["reviewed_slides"], [3])
        self.assertEqual(result["matches"][1]["reviewed_media"][0]["reviewer"], "评审员")
        self.b["reviewed_media"][0]["sha256"]=sha(self.red)
        with self.assertRaises(ValueError):
            self.run_review()

    def test_changed_source_or_deck_blocks_inheritance(self):
        (self.base/"a.png").write_bytes(self.blue)
        result=self.run_review()
        self.assertFalse(result["ok"])
        self.assertEqual(result["distinct_renders"],0)
        self.spec["deck"]["sha256"]="0"*64
        self.assertIn("摘要",self.run_review()["blocks"][0])

    def test_inventory_does_not_pass_delivery(self):
        self.spec.update(renders=[],required_spaces=[],min_renders=0)
        result=self.run_review()
        self.assertTrue(result["ok"])
        self.assertIsNone(result["passed"])
        self.assertEqual(result["state"],"INVENTORY_ONLY")
        self.assertEqual(result["media"][0]["slides"],[1,3])

    def test_candidates_without_any_goal_only_report_matches(self):
        self.spec.update(required_spaces=[],min_renders=0)
        result=self.run_review()
        self.assertEqual(result["distinct_renders"],1)
        self.assertIsNone(result["passed"])
        self.a.update(slides=[1])
        self.assertTrue(self.run_review()["passed"])

    def test_missing_zip_part_or_truncation_fails_closed(self):
        del self.parts["ppt/media/red.png"]
        self.save()
        self.assertFalse(self.run_review()["ok"])
        broken=self.deck.read_bytes()[:-24]
        self.deck.write_bytes(broken)
        self.spec["deck"]["sha256"]=sha(broken)
        self.assertFalse(self.run_review()["ok"])

    def test_excessive_compression_and_xml_doctype_rejected(self):
        self.parts["notes.bin"]=bytes(1024*1024)
        self.save()
        self.assertFalse(self.run_review()["ok"])
        del self.parts["notes.bin"]
        self.parts["ppt/slides/slide2.xml"] = '<!DOCTYPE a>' + slide(pic("green"))
        self.save()
        self.assertFalse(self.run_review()["ok"])

    def test_paths_and_ambiguous_metrics_rejected(self):
        for p in ("../other.pptx",r"\\host\share\x.pptx",r"\\?\C:\x.pptx","https://example.org/file.pptx",
                  str(self.base.parent/"outside.pptx"),"deck.pptx:stream.pptx"):
            self.spec["deck"]["path"]=p
            with self.subTest(path=p), self.assertRaises(ValueError):
                self.run_review()
        self.spec["deck"]["path"]=self.deck.name
        self.spec["min_renders"] = True
        with self.assertRaises(ValueError):
            self.run_review()

    def test_video_poster_is_not_a_render(self):
        poster=pic("green").replace("</p:nvPicPr>",'<p:nvPr><a:videoFile r:link="v"/></p:nvPr></p:nvPicPr>')
        self.parts["ppt/slides/slide2.xml"] = slide(poster)
        self.save()
        self.spec["required_spaces"].append("大堂")
        result=self.run_review()
        self.assertFalse(result["ok"])
        self.assertEqual(result["unmet_spaces"],["大堂"])


if __name__=="__main__":
    unittest.main()
