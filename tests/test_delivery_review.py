import argparse
import json
from pathlib import Path
import tempfile
import unittest

from core import discovery
from extensions import delivery_review as gateway
from scripts import delivery_review as cli


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.path = self.base / "交付.json"

    def test_rank(self):
        for term, key in (("只改汇报", "revision"), ("效果图计数", "deck"), ("SU 尺寸复核", "dimension")):
            top = discovery.discover(gateway.tools(), term)["results"][0]
            self.assertEqual(top["name"], "archjia_" + key + "_review")

    def test_ambiguous_and_wrong_input(self):
        for raw in ('{"a":1,"a":1}', '{"n":NaN}', "[]", "{}", " " * 2097153):
            self.path.write_text(raw, encoding="utf-8")
            with self.assertRaises(ValueError):
                gateway.check(str(self.path))

    def test_sample(self):
        self.assertTrue(cli.run(argparse.Namespace(input=None, minimum=0, revision="LOCAL", renders=None, draft=None))["ok"])

    def test_routes(self):
        path = str(cli.ROOT / "docs/review-example/revision.json")
        for tool in gateway.tools():
            res = gateway.call(tool["name"], {"manifest_path": path}, None)
            self.assertEqual(res["ok"], tool["name"] == "archjia_revision_review")
            self.assertFalse(res["native_writes"])
            self.assertTrue(tool["annotations"]["readOnlyHint"])

    def test_no_overwrite(self):
        deck = self.base / "概念.pptx"
        deck.write_bytes(b"draft only")
        args = argparse.Namespace(input=str(deck), minimum=2, revision="R01", renders=None, draft=self.path.name)
        self.assertIsNone(cli.run(args)["passed"])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["min_renders"], 2)
        with self.assertRaises(FileExistsError):
            cli.run(args)
        self.assertFalse(gateway.check(str(self.path))["ok"])

    def test_local_only(self):
        for name in ("a.json", str(self.base / ".." / "a.json"), r"\\server\share\x.json"):
            self.assertFalse(gateway.call("archjia_deck_review", {"manifest_path":name}, {})["ok"])
