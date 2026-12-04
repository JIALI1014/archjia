"""Security regression for the new source-export checker, not application tests."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("checker", Path(__file__).resolve().parents[1] / "scripts/check_source_release.py")
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)


class SourceCheckerTests(unittest.TestCase):
    def test_secret_is_blocked_without_echo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = "gh" + "p_" + "x" * 36
            (root / "bad.txt").write_text(key)
            result = checker.inspect(root)
            self.assertFalse(result["ok"])
            self.assertNotIn(key, json.dumps(result))
            self.assertEqual(result["errors"][0]["kind"], "github-token")

    def test_state_and_binary_are_blocked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "state").mkdir()
            (root / "state" / "bridge-token").write_text("x" * 64)
            (root / "model.skp").write_text("fixture")
            self.assertFalse(checker.inspect(root)["ok"])

    def test_hygiene_does_not_approve_rights(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "hello.py").write_text("print('hello')\n")
            result = checker.inspect(root)
            self.assertTrue(result["ok"])
            self.assertFalse(result["ready_to_publish"])
            self.assertIn("source_rights", result["pending_publication_gates"])

    def test_export_tamper_and_extra_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "hello.txt"
            path.write_text("original")
            before = checker.inspect(root)["files"]
            (root / "source-export-manifest.json").write_text(json.dumps({"files": before}))
            self.assertFalse(checker.verify_export(root, checker.inspect(root)["files"]))
            path.write_text("changed")
            (root / "extra.txt").write_text("unreviewed")
            changed = checker.verify_export(root, checker.inspect(root)["files"])
            self.assertEqual(len(changed), 2)

    def test_invalid_code_and_json_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bad.py").write_text("if:\n")
            (root / "bad.json").write_text("{oops}")
            self.assertEqual(len(checker.inspect(root)["errors"]), 2)

    def test_reviewed_fixture_requires_exact_unchanged_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "fixture.txt"
            raw = ("gh" + "p_" + "x" * 36).encode()
            path.write_bytes(raw)
            row = {"path": "fixture.txt", "kind": "github-token", "sha256": checker.hashlib.sha256(raw).hexdigest(), "reason": "Deliberate fake credential regression"}
            (root / "source-scan-fixtures.json").write_text(json.dumps({"fixtures": [row]}))
            self.assertTrue(checker.inspect(root)["ok"])
            path.write_bytes(raw + b"changed")
            self.assertFalse(checker.inspect(root)["ok"])


if __name__ == "__main__":
    unittest.main()
