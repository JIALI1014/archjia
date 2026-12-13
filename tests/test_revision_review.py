"""Real local files, no writes to design hosts or user documents."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core import revision_review as revisions


class RevisionReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "方案 A"
        self.root.mkdir()
        self.data = {"schema_version": revisions.SCHEMA, "revision": "R02",
                     "change": "presentation-only", "artifacts": []}
        self.add("pdf", "pdf", ["deck"])
        self.add("deck", "presentation", ["plan", "view"])
        self.add("view", "image", ["model"])
        self.add("plan", "cad", ["model"])
        self.add("model", "rhino")
        self.add("lobby", "sketchup")

    def add(self, key, role, deps=None):
        raw = (key + " 原件").encode()
        name = key + ".dat"
        (self.root / name).write_bytes(raw)
        self.data["artifacts"].append({"id": key, "path": name, "role": role,
                                       "sha256": hashlib.sha256(raw).hexdigest(),
                                       "depends_on": deps or []})

    def run_review(self):
        return revisions.review(self.data, self.root)

    def test_authoring_paths_do_not_execute_or_change_files(self):
        saved = copy.deepcopy(self.data)
        before = {p.name:p.read_bytes() for p in self.root.iterdir()}
        report = self.run_review()
        self.assertTrue(report["ok"])
        self.assertEqual(["deck", "pdf"], report["planned_ids"])
        self.assertCountEqual(["plan", "view", "model", "lobby"], report["reusable_ids"])
        self.assertFalse(report["native_writes"])
        self.assertEqual(saved, self.data)
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.root.iterdir()})

    def test_missing_geometry_stales_only_its_dependents(self):
        (self.root / "model.dat").unlink()
        report = self.run_review()
        self.assertFalse(report["ok"])
        self.assertCountEqual(["model","plan","view","deck","pdf"],report["review_ids"])
        self.assertEqual(["lobby"],report["reusable_ids"])
        self.assertEqual(["deck","pdf"],report["planned_ids"])

    def test_delivery_fork_even_when_both_digests_are_current(self):
        saved = self.root / "交付"
        saved.mkdir()
        raw = b"earlier approved version"
        (saved / "plan.dat").write_bytes(raw)
        plan = self.data["artifacts"][3]
        plan["delivered"] = {"path":"交付\\plan.dat", "sha256":hashlib.sha256(raw).hexdigest()}
        report = self.run_review()
        row = next(a for a in report["artifacts"] if a["id"] == "plan")
        self.assertEqual("match", row["delivered"]["status"])
        self.assertFalse(row["same_bytes"])
        self.assertFalse(row["reusable"])
        self.assertEqual(["plan","deck","pdf"], report["review_ids"])
        (saved / "plan.dat").write_bytes((self.root / "plan.dat").read_bytes())
        self.assertFalse(self.run_review()["ok"])  # delivered reference is still stale
        plan["delivered"]["sha256"] = plan["sha256"].upper()
        self.assertIn("plan", self.run_review()["reusable_ids"])

    def test_changed_file_breaks_reuse_despite_matching_filename(self):
        (self.root / "view.dat").write_bytes(b"not the original")
        report = self.run_review()
        self.assertFalse(report["ok"])
        self.assertEqual(["view", "deck", "pdf"], report["review_ids"])
        self.assertIn("plan", report["reusable_ids"])

    def test_routes_and_explicit_selection_use_declared_graph(self):
        self.data["change"] = "visual-proposal"
        self.assertEqual(["view","deck","pdf"],self.run_review()["planned_ids"])
        self.data.update(change="local-geometry",targets=["model"])
        report = self.run_review()
        self.assertEqual(["lobby"],report["reusable_ids"])
        self.assertEqual([],report["review_ids"])
        self.data.update(change="full-demo")
        self.assertEqual(6, len(self.run_review()["planned_ids"]))
        self.data.update(change="presentation-only")
        with self.assertRaises(ValueError):
            self.run_review()

    def test_stable_read_requires_unchanged_input_until_last_hash(self):
        original = hashlib.file_digest
        def replace_when_hashing_deck(stream, algorithm):
            if Path(stream.name).name=="deck.dat":
                (self.root / "model.dat").write_bytes(b"replaced while reading another dependency")
            return original(stream, algorithm)
        with patch.object(hashlib, "file_digest", side_effect=replace_when_hashing_deck):
            report = self.run_review()
        row = next(a for a in report["artifacts"] if a["id"] == "model")
        self.assertEqual("unstable", row["working"]["status"])
        self.assertIn("pdf", report["review_ids"])

    def test_unknowns_cycles_and_duplicate_ids_rejected(self):
        for modification in ({"id":"deck"},{"sha256":"z"*64},{"depends_on":["not-there"]},
                             {"depends_on":["model","model"]},{"depends_on":["pdf"]},
                             {"role":"unknown"},{"approved": True}):
            with self.subTest(modification=modification):
                original = copy.deepcopy(self.data)
                self.data["artifacts"][0].update(modification)
                with self.assertRaises(ValueError):
                    self.run_review()
                self.data = original

    def test_paths_rejected_before_reading_files(self):
        for path in ("../plan","..\\escape","C:\\folder\\file","\\\\remote\\share\\x",
                     "//server/file", "/tmp/x", "https://x","nul.txt","xxx:stream",
                     "folder/AUX","path/../file","d:partial", ".",""):
            with self.subTest(path=path), patch.object(hashlib, "file_digest") as reader:
                self.data["artifacts"][-1]["path"] = path
                with self.assertRaises(ValueError):
                    self.run_review()
                reader.assert_not_called()

    def test_redirected_directory_is_rejected(self):
        link = self.root / "shortcut"
        try:
            link.symlink_to(self.root.parent, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                # Standard Windows accounts can create directory junctions.
                import subprocess
                subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(self.root.parent)],
                               check=True, stdout=subprocess.DEVNULL)
            else:
                raise
        try:
            self.data["artifacts"][0]["path"] = "shortcut/file.dat"
            with self.assertRaises(ValueError):
                self.run_review()
        finally:
            if link.is_symlink():
                link.unlink()
            else:
                link.rmdir()


if __name__ == "__main__":
    unittest.main()
