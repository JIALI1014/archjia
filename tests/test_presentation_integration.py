"""The new offline route is discoverable without touching a native document."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import discovery
from core.schema import validate_arguments
from extensions import presentation, task_preflight


class PresentationIntegrationTests(unittest.TestCase):
    def test_chinese_report_query_finds_complete_schemas(self):
        catalog = presentation.tools()
        found = discovery.discover(catalog, "方案汇报 PPT", limit=25)
        self.assertEqual({r["name"] for r in found["results"]}, {r["name"] for r in catalog})
        described = discovery.describe(catalog, ["archjia_presentation_build"])
        schema = described["tools"][0]["inputSchema"]
        with self.assertRaises(ValueError):
            validate_arguments({"spec_path": "spec.json"}, schema)
        validate_arguments({"spec_path": "spec.json", "confirmed": True}, schema)

    def test_plan_does_not_launch_native_or_create_outputs(self):
        with tempfile.TemporaryDirectory(prefix="archjia-report-plan-") as temporary:
            folder = Path(temporary)
            source = folder / "presentation.json"
            source.write_text(json.dumps({
                "schema_version": "archjia-presentation/1", "project": "证据缺失检查",
                "assets": [{"id": "site", "path": "missing.png", "kind": "site", "caption": "待补场地",
                            "source": "用户指定，尚未提供"}],
                "slides": [{"layout": "hero", "title": "场地条件", "assets": ["site"]}],
            }), encoding="utf-8")
            before = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))
            result = presentation.call("archjia_presentation_plan", {"spec_path": str(source)}, {"root": ROOT})
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "MISSING_ASSETS")
            self.assertFalse(result["native_capture_performed"])
            self.assertFalse(result["files_written"])
            self.assertEqual(sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")), before)

    def test_core_without_optional_scene_reports_real_missing_dependencies(self):
        with tempfile.TemporaryDirectory(prefix="archjia-report-core-") as temporary:
            # Load the shipped backend, but inspect a core-like root with no optional Node/provider.
            result = presentation.backend(ROOT).preflight(root=Path(temporary))
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "MISSING_DEPENDENCY")
            self.assertIn("runtime/node/node.exe", [Path(p).as_posix() for p in result["missing"]])
            self.assertFalse(result["global_node_fallback"])

    def test_task_preflight_dispatches_to_same_offline_backend(self):
        direct = presentation.call("archjia_presentation_preflight", {}, {"root": ROOT})
        task = task_preflight.check("presentation", ROOT)
        self.assertEqual(task["ok"], direct["ok"])
        self.assertEqual(task["backend"], "PptxGenJS")
        self.assertFalse(task["native_capture_performed"])


if __name__ == "__main__":
    unittest.main()
