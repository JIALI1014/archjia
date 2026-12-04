"""Fixed skill source records retain the exact original license bytes."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
loader = importlib.util.spec_from_file_location("skill_source_validator", ROOT / "skills/validate_skills.py")
validator = importlib.util.module_from_spec(loader)
loader.loader.exec_module(validator)


class SkillSourceTests(unittest.TestCase):
    def fixture(self, base):
        folder = base / "archjia-example"
        folder.mkdir()
        raw = b"MIT original notice retained\n"
        (folder / "LICENSE").write_bytes(raw)
        (folder / "SKILL.md").write_text("Adapted guidance", encoding="utf-8")
        value = {
            "schema_version": "archjia-adapted-skill-source/1", "skill": folder.name,
            "source_repository": "https://github.com/example/original", "commit": "a" * 40,
            "license": "MIT", "license_file": "LICENSE", "adapted_files": ["SKILL.md"],
            "source_files": [{"path": "LICENSE", "sha256": hashlib.sha256(raw).hexdigest(),
                              "bytes": len(raw), "url": "https://github.com/example/original/blob/" + "a" * 40 + "/LICENSE"}],
        }
        (folder / "UPSTREAM.json").write_text(json.dumps(value), encoding="utf-8")
        return folder, value

    def test_original_notice_is_verified_without_claiming_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            self.fixture(base)
            rows, errors = validator.adapted_skill_sources(base)
            self.assertEqual(errors, [])
            self.assertTrue(rows[0]["original_license_verified"])
            self.assertFalse(rows[0]["upstream_runtime_verified"])

    def test_missing_or_modified_license_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            folder, _ = self.fixture(base)
            (folder / "LICENSE").write_text("Replacement notice", encoding="utf-8")
            self.assertTrue(validator.adapted_skill_sources(base)[1])
            (folder / "LICENSE").unlink()
            self.assertTrue(validator.adapted_skill_sources(base)[1])

    def test_unpinned_source_url_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            folder, value = self.fixture(base)
            value["source_files"][0]["url"] = value["source_repository"] + "/blob/main/LICENSE"
            (folder / "UPSTREAM.json").write_text(json.dumps(value), encoding="utf-8")
            self.assertTrue(validator.adapted_skill_sources(base)[1])


if __name__ == "__main__":
    unittest.main()
