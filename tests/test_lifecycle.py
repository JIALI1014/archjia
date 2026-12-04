"""Lifecycle tests exclusively use isolated temporary roots."""
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest
from unittest import mock


SPEC = importlib.util.spec_from_file_location("lifecycle_under_test", Path(__file__).resolve().parents[1] / "scripts/lifecycle.py")
lifecycle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lifecycle)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="archjia-lifecycle-test-")
        self.root = Path(self.temporary.name) / "archjia"
        self.root.mkdir()
        self.write("mcp/server.py", b"print('original')\n")
        self.write("extensions/capture.py", b"# original capture\n")
        self.write("scripts/setup.py", b"# original setup\n")
        self.write("assets/native_edit/edit.rb", b"# verified native implementation\n")
        self.write("skills/personal/SKILL.md", "中文自有技能\n".encode())
        self.write("config/archjia.json", b'{"own":true}\n')
        self.write(".codex-plugin/plugin.json", b'{"name":"archjia"}\n')
        self.write(".mcp.json", json.dumps({"outside": "keep", "mcpServers": {
            "archjia": {"command": "own-python", "env": {"keep": "yes"}},
            "other": {"command": "other-python", "disabled": False}}}).encode())
        self.toml = '# preserve heading\nmodel = "chosen"\n\n[mcp_servers.archjia] # preserve comment\ncommand = "own-python"\nenabled = true # consent flag\n\n[mcp_servers.other]\ncommand = "other-python"\nenabled = true\n'
        self.write(".codex/config.toml", self.toml.encode())
        for path in ("vendor/upstream/secret.py", "runtime/python/python.exe", "jobs/model.skp", "_audit/baseline.json", "state/token", "mcp/__pycache__/server.pyc", "skills/personal/example.skp"):
            self.write(path, b"protected/excluded\n")

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def take(self):
        return lifecycle.snapshot(self.root)

    def test_recipient_entry_and_release_metadata_restore_together(self):
        self.write('ArchJIA.AutoConfigure.ps1',b'# original recipient entry\n')
        self.write('release-config.json',b'{"version":"0.4.1-preview"}\n')
        snapshot=self.take()
        self.write('ArchJIA.AutoConfigure.ps1',b'# changed entry\n')
        self.write('release-config.json',b'{"version":"0.4.2-preview"}\n')
        lifecycle.rollback(snapshot['snapshot_id'],self.root)
        self.assertEqual((self.root/'ArchJIA.AutoConfigure.ps1').read_bytes(),b'# original recipient entry\n')
        self.assertEqual(json.loads((self.root/'release-config.json').read_bytes())['version'],'0.4.1-preview')

    def manifest(self, ident):
        return self.root / "state/snapshots" / ident / "manifest.json"

    def modify_manifest(self, ident, mutate):
        path = self.manifest(ident)
        data = json.loads(path.read_text(encoding="utf-8"))
        mutate(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def all_bytes(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes() for path in self.root.rglob("*") if path.is_file() and "snapshots" not in path.parts and "locks" not in path.parts}

    def symlink(self, target, path, directory=False):
        try:
            path.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError) as error:
            self.skipTest("Symlink creation unavailable: " + str(error))

    def junction(self, target, path):
        if os.name != "nt":
            self.skipTest("Windows junction test")
        # Both resolved locations are inside this test's explicitly created temp directory.
        boundary = Path(self.temporary.name).resolve()
        target.resolve().relative_to(boundary)
        path.parent.resolve().relative_to(boundary)
        quote = lambda value: "'" + str(value).replace("'", "''") + "'"
        command = "New-Item -ItemType Junction -Path " + quote(path) + " -Target " + quote(target) + " | Out-Null"
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, text=True)
        if result.returncode:
            self.skipTest("Junction creation unavailable: " + result.stderr[-500:])

    def test_snapshot_whitelist_hashes_and_exclusions(self):
        result = self.take()
        manifest = json.loads(self.manifest(result["snapshot_id"]).read_text(encoding="utf-8"))
        paths = {entry["path"] for entry in manifest["files"]}
        self.assertIn("mcp/server.py", paths)
        self.assertIn(".codex/config.toml", paths)
        self.assertIn("skills/personal/SKILL.md", paths)
        self.assertIn("assets/native_edit/edit.rb", paths)
        self.assertEqual(result["file_count"], 9)
        self.assertFalse(any(path.startswith(("vendor/", "runtime/", "jobs/", "_audit/", "state/")) or "__pycache__" in path for path in paths))
        self.assertNotIn("skills/personal/example.skp", paths)
        for entry in manifest["files"]:
            data = (self.manifest(result["snapshot_id"]).parent / "files" / entry["path"]).read_bytes()
            self.assertEqual(entry["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(entry["size"], len(data))

    def test_rollback_restores_only_recorded_files_and_snapshots_current_state(self):
        original = self.all_bytes()
        target = self.take()["snapshot_id"]
        self.write("mcp/server.py", b"new code\n")
        self.write("assets/native_edit/edit.rb", b"# changed native implementation\n")
        self.write("extensions/my_new_feature.py", b"keep my new feature\n")
        (self.root / "scripts/setup.py").unlink()
        result = lifecycle.rollback(target, self.root)
        self.assertTrue(result["ok"])
        self.assertEqual((self.root / "mcp/server.py").read_bytes(), original["mcp/server.py"])
        self.assertEqual((self.root / "scripts/setup.py").read_bytes(), original["scripts/setup.py"])
        self.assertEqual((self.root / "assets/native_edit/edit.rb").read_bytes(), original["assets/native_edit/edit.rb"])
        self.assertEqual((self.root / "extensions/my_new_feature.py").read_bytes(), b"keep my new feature\n")
        recovery = self.manifest(result["recovery_snapshot_id"]).parent
        self.assertEqual((recovery / "files/mcp/server.py").read_bytes(), b"new code\n")
        self.assertFalse((recovery / "files/scripts/setup.py").exists())
        for relative in ("vendor/upstream/secret.py", "runtime/python/python.exe", "jobs/model.skp", "_audit/baseline.json", "state/token"):
            self.assertEqual((self.root / relative).read_bytes(), original[relative])
        self.assertEqual(result["deleted_files"], [])

    def test_corrupt_snapshot_is_refused_before_creating_recovery(self):
        target = self.take()["snapshot_id"]
        directory = self.manifest(target).parent
        (directory / "files/mcp/server.py").write_bytes(b"bad snapshot\n")
        before = self.all_bytes()
        with self.assertRaises(lifecycle.LifecycleError) as caught:
            lifecycle.rollback(target, self.root)
        self.assertEqual(caught.exception.code, "SNAPSHOT_CORRUPT")
        self.assertEqual(self.all_bytes(), before)
        self.assertEqual(len(list((self.root / "state/snapshots").iterdir())), 1)

    def test_manifest_escape_unmanaged_and_duplicate_paths_are_refused(self):
        for bad_path in ("../outside.txt", "mcp/../../outside.txt", "C:/outside.txt", "vendor/upstream/secret.py", "jobs/model.skp", "skills/personal/example.skp", "mcp/..\\outside.py", "mcp/name.py:stream", "mcp/NUL.py"):
            with self.subTest(path=bad_path):
                target = self.take()["snapshot_id"]
                self.modify_manifest(target, lambda value: value["files"][0].update(path=bad_path))
                with self.assertRaises(lifecycle.LifecycleError):
                    lifecycle.rollback(target, self.root)
        target = self.take()["snapshot_id"]
        self.modify_manifest(target, lambda value: value["files"].append(copy.deepcopy(value["files"][0])))
        with self.assertRaises(lifecycle.LifecycleError) as caught:
            lifecycle.rollback(target, self.root)
        self.assertEqual(caught.exception.code, "DUPLICATE_PATH")

    def test_snapshot_id_cannot_escape_root(self):
        for ident in (None, "../outside", "a" * 31, "A" * 32, "a" * 32 + "/x"):
            with self.subTest(ident=ident), self.assertRaises(lifecycle.LifecycleError):
                lifecycle.rollback(ident, self.root)

    def test_snapshot_skips_directory_and_file_links(self):
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        (outside / "private.txt").write_bytes(b"do not archive\n")
        self.symlink(outside, self.root / "skills/linked", True)
        self.symlink(outside / "private.txt", self.root / "mcp/linked.txt")
        result = self.take()
        manifest = json.loads(self.manifest(result["snapshot_id"]).read_text(encoding="utf-8"))
        self.assertEqual({item["path"] for item in manifest["skipped"] if item["reason"] == "link_or_reparse_point"}, {"skills/linked", "mcp/linked.txt"})
        self.assertFalse(any("linked" in item["path"] for item in manifest["files"]))

    def test_rollback_refuses_linked_destination_and_does_not_touch_target(self):
        target = self.take()["snapshot_id"]
        path = self.root / "mcp/server.py"
        path.unlink()
        outside = Path(self.temporary.name) / "outside.py"
        outside.write_bytes(b"outside remains\n")
        self.symlink(outside, path)
        with self.assertRaises(lifecycle.LifecycleError) as caught:
            lifecycle.rollback(target, self.root)
        self.assertEqual(caught.exception.code, "LINK_REFUSED")
        self.assertEqual(outside.read_bytes(), b"outside remains\n")

    def test_windows_junction_is_excluded_from_snapshot(self):
        outside = Path(self.temporary.name) / "junction-target"
        outside.mkdir()
        (outside / "private.py").write_bytes(b"never archive\n")
        link = self.root / "skills/junction"
        self.junction(outside, link)
        try:
            result = self.take()
            manifest = json.loads(self.manifest(result["snapshot_id"]).read_text(encoding="utf-8"))
            self.assertIn({"path": "skills/junction", "reason": "link_or_reparse_point"}, manifest["skipped"])
            self.assertFalse(any("junction" in entry["path"] for entry in manifest["files"]))
        finally:
            link.rmdir()  # Removes only the junction itself, not its target.
        self.assertEqual((outside / "private.py").read_bytes(), b"never archive\n")

    def test_windows_junction_in_restore_destination_is_refused(self):
        target = self.take()["snapshot_id"]
        (self.root / "mcp/server.py").unlink()
        (self.root / "mcp/__pycache__/server.pyc").unlink()
        (self.root / "mcp/__pycache__").rmdir()
        (self.root / "mcp").rmdir()
        outside = Path(self.temporary.name) / "restore-junction-target"
        outside.mkdir()
        (outside / "server.py").write_bytes(b"outside unchanged\n")
        link = self.root / "mcp"
        self.junction(outside, link)
        try:
            with self.assertRaises(lifecycle.LifecycleError) as caught:
                lifecycle.rollback(target, self.root)
            self.assertEqual(caught.exception.code, "LINK_REFUSED")
        finally:
            link.rmdir()
        self.assertEqual((outside / "server.py").read_bytes(), b"outside unchanged\n")

    def test_disable_preserves_other_json_and_toml_settings(self):
        before_json = json.loads((self.root / ".mcp.json").read_text())
        before_toml = tomllib.loads(self.toml)
        protected = self.all_bytes()
        result = lifecycle.disable(self.root)
        after_json = json.loads((self.root / ".mcp.json").read_text())
        after_toml_text = (self.root / ".codex/config.toml").read_text()
        after_toml = tomllib.loads(after_toml_text)
        before_json["mcpServers"]["archjia"]["disabled"] = True
        before_toml["mcp_servers"]["archjia"]["enabled"] = False
        self.assertEqual(after_json, before_json)
        self.assertEqual(after_toml, before_toml)
        self.assertIn("# preserve heading", after_toml_text)
        self.assertIn("false # consent flag", after_toml_text)
        self.assertIn('[mcp_servers.other]\ncommand = "other-python"\nenabled = true', after_toml_text)
        self.assertTrue(self.manifest(result["recovery_snapshot_id"]).is_file())
        self.assertFalse(result["running_processes_stopped"])
        self.assertEqual(lifecycle.status(self.root)["enable_state"], "disabled")
        for name in ("vendor/upstream/secret.py", "jobs/model.skp", "state/token", "_audit/baseline.json"):
            self.assertEqual((self.root / name).read_bytes(), protected[name])

    def test_disable_adds_only_own_missing_flags(self):
        self.write(".mcp.json", b'{"mcpServers":{"other":{"command":"safe"}}}\n')
        self.write(".codex/config.toml", b'model = "keep"\n[mcp_servers.other]\ncommand="safe"\n')
        lifecycle.disable(self.root)
        self.assertTrue(json.loads((self.root / ".mcp.json").read_text())["mcpServers"]["archjia"]["disabled"])
        value = tomllib.loads((self.root / ".codex/config.toml").read_text())
        self.assertEqual(value["model"], "keep")
        self.assertFalse(value["mcp_servers"]["archjia"]["enabled"])

    def test_disable_invalid_config_never_partially_changes_json(self):
        before = (self.root / ".mcp.json").read_bytes()
        self.write(".codex/config.toml", b"[broken\n")
        with self.assertRaises(lifecycle.LifecycleError):
            lifecycle.disable(self.root)
        self.assertEqual((self.root / ".mcp.json").read_bytes(), before)
        self.assertFalse((self.root / "state/snapshots").exists())

    def test_nonstandard_or_fake_toml_table_is_not_corrupted(self):
        text = 'note = """\n[mcp_servers.archjia]\nenabled = true\n"""\n[mcp_servers."archjia"]\nenabled = true\n'
        self.write(".codex/config.toml", text.encode())
        before = self.all_bytes()
        with self.assertRaises(lifecycle.LifecycleError) as caught:
            lifecycle.disable(self.root)
        self.assertEqual(caught.exception.code, "UNSUPPORTED_TOML")
        self.assertEqual(self.all_bytes(), before)

    def test_fake_table_in_multiline_string_is_untouched_when_real_table_exists(self):
        text = 'note = """\n[mcp_servers.archjia]\nenabled = true\n"""\n[mcp_servers.archjia]\nenabled = true # real flag\n'
        self.write(".codex/config.toml", text.encode())
        lifecycle.disable(self.root)
        changed = (self.root / ".codex/config.toml").read_text()
        expected = tomllib.loads(text)
        expected["mcp_servers"]["archjia"]["enabled"] = False
        self.assertEqual(tomllib.loads(changed), expected)
        self.assertIn('note = """\n[mcp_servers.archjia]\nenabled = true\n"""', changed)

    def test_concurrent_lifecycle_operation_is_refused(self):
        with lifecycle._lock(self.root):
            with self.assertRaises(lifecycle.LifecycleError) as caught:
                lifecycle.snapshot(self.root)
        self.assertEqual(caught.exception.code, "BUSY")

    def test_late_destination_edit_is_preserved_and_temp_is_removed(self):
        expected = hashlib.sha256((self.root / "mcp/server.py").read_bytes()).hexdigest()
        self.write("mcp/server.py", b"late user edit\n")
        with self.assertRaises(lifecycle.LifecycleError) as caught:
            lifecycle._atomic_replace(self.root, "mcp/server.py", b"old snapshot\n", expected)
        self.assertEqual(caught.exception.code, "DESTINATION_CHANGED")
        self.assertEqual((self.root / "mcp/server.py").read_bytes(), b"late user edit\n")
        self.assertFalse(list((self.root / "mcp").glob("*.lifecycle-*.tmp")))

    def test_status_does_not_create_state_or_change_files(self):
        before = self.all_bytes()
        result = lifecycle.status(self.root)
        self.assertEqual(result["enable_state"], "enabled")
        self.assertEqual(result["snapshot_count"], 0)
        self.assertFalse((self.root / "state/locks").exists())
        self.assertEqual(self.all_bytes(), before)
        snapshot = self.take()
        result = lifecycle.status(self.root)
        self.assertEqual(result["snapshots"][0]["snapshot_id"], snapshot["snapshot_id"])
        self.assertFalse(result["snapshots"][0]["integrity_verified"])

    def test_restore_write_failure_keeps_recovery_snapshot(self):
        target = self.take()["snapshot_id"]
        self.write("mcp/server.py", b"edited after snapshot\n")
        with mock.patch.object(lifecycle, "_atomic_replace", side_effect=OSError("disk refused")):
            with self.assertRaises(lifecycle.LifecycleError) as caught:
                lifecycle.rollback(target, self.root)
        self.assertEqual(caught.exception.code, "ROLLBACK_INCOMPLETE")
        ident = caught.exception.details["recovery_snapshot_id"]
        self.assertEqual((self.manifest(ident).parent / "files/mcp/server.py").read_bytes(), b"edited after snapshot\n")
        self.assertEqual((self.root / "mcp/server.py").read_bytes(), b"edited after snapshot\n")

    def test_cli_status_uses_supplied_isolated_root(self):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            result = lifecycle.main(["--action", "status"], root=self.root)
        self.assertEqual(result, 0)
        self.assertEqual(json.loads(stream.getvalue())["root"], str(self.root.resolve()))


if __name__ == "__main__":
    unittest.main()
