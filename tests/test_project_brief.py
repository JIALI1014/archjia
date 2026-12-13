import json
import unittest
from pathlib import Path

from core import discovery, project_brief
from extensions import delivery_review as gateway

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "docs/project-examples"


class ProjectBriefTests(unittest.TestCase):
    def setUp(self):
        self.d = json.loads((EXAMPLES / "learning.json").read_text(encoding="utf-8"))

    def review(self):
        return project_brief.review(self.d, EXAMPLES)

    def test_examples(self):
        files = sorted(EXAMPLES.glob("*.json"))
        self.assertGreaterEqual(len(files), 8)
        for path in files:
            with self.subTest(path=path):
                result = gateway.call("archjia_project_brief", {"manifest_path": str(path)}, None)
                self.assertTrue(result["ok"], result)
                self.assertFalse(result["geometry_checked"] or result["native_writes"])
                self.assertTrue(all((ROOT / "skills" / r["skill"] / "SKILL.md").is_file()
                                    for r in result["routes"]))

    def test_free_program(self):
        self.d.update(uses=["天文观测", "夜间开放"], targets=["blender"])
        result = self.review()
        self.assertEqual(result["uses"], self.d["uses"])
        self.assertEqual([r["target"] for r in result["routes"]], ["blender"])
        self.assertEqual(result["cross_level_links"], [["B", "E"]])

    def test_area_local_deficit(self):
        self.d["levels"][0]["budget_m2"] = 1269
        result = self.review()
        self.assertGreater(result["totals"]["remaining_m2"], 0)
        self.assertEqual(result["levels"][0]["remaining_m2"], -1)
        self.assertFalse(result["passed"])

    def test_decimal_balance(self):
        self.d.update(levels=[dict(id="X", budget_m2=0.3, reserve_m2=0.1)],
                      spaces=[dict(id="A", name="台", count=2, area_m2=0.1, level="X")],
                      entries=["A"], links=[], together=[], apart=[])
        self.assertEqual(self.review()["totals"]["remaining_m2"], 0)
        self.assertTrue(self.review()["passed"])

    def test_isolated(self):
        self.d["links"].remove(["B", "D"])
        self.assertEqual(self.review()["unreachable"], ["D"])
        self.assertFalse(self.review()["ok"])

    def test_direct_required(self):
        self.d["together"].append(["C", "A"])
        self.assertFalse(self.review()["ok"])
        self.assertFalse(self.review()["unreachable"])

    def test_conflict(self):
        self.d["apart"].append(["C", "B"])
        self.assertGreaterEqual(len(self.review()["blocks"]), 2)

    def test_unknown_and_duplicate(self):
        for key, val in (("links", [["A","B"],["B","A"]]), ("entries", ["Q"]),
                         ("targets", ["unknown"]), ("extra", True), ("uses", ["a","a"]),
                         ("spaces", self.d["spaces"]*2), ("levels", self.d["levels"]*2)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                project_brief.review({**self.d, key:val}, EXAMPLES)

    def test_counts(self):
        for val in (False, -3, 0, 1.5, "2"):
            self.d["spaces"][0]["count"] = val
            with self.assertRaises(ValueError):
                self.review()

    def test_discovery(self):
        for term, key in (("项目启动","project_brief"), ("图纸精查","sheet_detail"), ("模型精查","mesh_detail")):
            top = discovery.discover(gateway.tools(), term)["results"][0]
            self.assertEqual(top["name"], "archjia_" + key)
