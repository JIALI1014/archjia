"""Independent ArchJIA snapshots, rollback and project-local disable.

This module never invokes an upstream installer, a host bridge, or model tools.
Rollback restores recorded managed files only; later additions are retained.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tomllib
import uuid


ROOT = Path(__file__).resolve().parents[1]
ARCHIVED_CHECKPOINT_ROLLBACK_GUARD_VERSION = 1
MANAGED_DIRS = ("core", "bridges", "tests", "mcp", "extensions", "scripts", "skills", "assets", "docs", ".codex-plugin", "config")
MANAGED_FILES = (".mcp.json", ".codex/config.toml", "AGENTS.md", "CLAUDE.md", "README.md", "NOTICE", "THIRD_PARTY_NOTICES.md", "ArchJIA.Setup.ps1", "ArchJIA.AutoConfigure.ps1",
                 "release-config.json", "release-contract.json", "release-contract.schema.json", "release-evidence.json", "release-gates.json", "platform-capabilities.json", "00-先看这里.txt", "新手小白配置教程.html",
                 "Install ArchJIA.cmd", "Check ArchJIA.cmd", "Repair ArchJIA.cmd", "Start ArchJIA MCP.cmd", "Generate Layout.cmd", "Recipient Check ArchJIA.cmd",
                 "Snapshot ArchJIA.cmd", "Rollback ArchJIA.cmd", "Disable ArchJIA.cmd", "Update ArchJIA.cmd", "Uninstall ArchJIA.cmd",
                 "Managed ArchJIA.cmd", "Optional Packs ArchJIA.cmd", "Remove Installation ArchJIA.cmd", "Architecture Tasks ArchJIA.cmd", "examples/layout-request.json", "examples/task-layout-request.json")
EXCLUDED_DIRS = frozenset(("__pycache__", "_audit", "state", "jobs", "runtime", "vendor"))
EXCLUDED_MODEL_SUFFIXES = frozenset((".skp", ".skb", ".3dm", ".3dmbak", ".rvt", ".rfa",
                                   ".blend", ".blend1", ".blend2", ".dwg", ".dxf", ".ifc",
                                   ".ifczip", ".obj", ".stl", ".fbx", ".glb", ".gltf", ".dae"))
ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_INVALID_COMPONENT = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED_COMPONENT = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.I)


class LifecycleError(RuntimeError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def _now():
    return datetime.now(timezone.utc).isoformat()


def _linked(path):
    """Windows junctions and other reparse points must never be traversed."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def _root(root=None):
    path = Path(ROOT if root is None else root).absolute()
    if _linked(path) or not path.is_dir():
        raise LifecycleError("INVALID_ROOT", "An existing, non-linked ArchJIA root directory is required")
    return path.resolve(strict=True)


def _relative(value, managed=False):
    if not isinstance(value, str) or not value or "\\" in value:
        raise LifecycleError("INVALID_PATH", "Snapshot paths must use canonical relative '/' paths")
    relative = PurePosixPath(value)
    if relative.is_absolute() or relative.as_posix() != value or any(
        part in (".", "..") or part.endswith((".", " "))
        or _INVALID_COMPONENT.search(part) or _RESERVED_COMPONENT.match(part)
        for part in relative.parts
    ):
        raise LifecycleError("INVALID_PATH", "Unsafe snapshot path: " + value)
    if managed and not (
        value in MANAGED_FILES or (
            len(relative.parts) > 1 and relative.parts[0] in MANAGED_DIRS
            and not any(part.casefold() in EXCLUDED_DIRS for part in relative.parts[1:-1])
            and relative.suffix.casefold() not in EXCLUDED_MODEL_SUFFIXES
        )
    ):
        raise LifecycleError("UNMANAGED_PATH", "Snapshot cannot manage this path: " + value)
    return relative


def _safe_path(root, relative, managed=False):
    relative = _relative(relative, managed)
    path = root
    for index, component in enumerate(relative.parts):
        path = path / component
        if _linked(path):
            raise LifecycleError("LINK_REFUSED", "Refusing a symlink, junction or reparse point: " + str(path))
        if path.exists() and index < len(relative.parts) - 1 and not path.is_dir():
            raise LifecycleError("PATH_COLLISION", "A parent path is not a directory: " + str(path))
    try:
        path.resolve(strict=False).relative_to(root)
    except ValueError as error:
        raise LifecycleError("PATH_ESCAPE", "Path escapes the ArchJIA-owned root") from error
    return path


def _read(path):
    if _linked(path):
        raise LifecycleError("LINK_REFUSED", "Refusing linked file: " + str(path))
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise LifecycleError("INVALID_FILE", "Expected a regular file: " + str(path))
    data = path.read_bytes()
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise LifecycleError("SOURCE_CHANGED", "File changed while reading: " + str(path))
    return data, stat.S_IMODE(before.st_mode) & 0o777


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _exclusive(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _component_api():
    # Support both normal script execution and import-by-file callers. Restrict
    # the additional import directory to this module's owned sibling folder.
    import importlib
    previous=list(sys.path)
    try:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        return importlib.import_module('owned_components')
    finally:sys.path[:]=previous


def _atomic_replace(root, relative, data, expected, mode=None):
    target = _safe_path(root, relative, managed=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name("." + target.name + ".lifecycle-" + uuid.uuid4().hex + ".tmp")
    try:
        _exclusive(temporary, data)
        if mode is not None:
            temporary.chmod(mode)
        # Do not overwrite an edit made after the recovery snapshot/preflight.
        current = _digest(_read(target)[0]) if target.exists() else None
        if current != expected:
            raise LifecycleError("DESTINATION_CHANGED", "File changed since backup; preserved: " + relative)
        _safe_path(root, relative, managed=True)
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()  # Only this operation's single temporary file.


@contextmanager
def _lock(root):
    path = _safe_path(root, "state/locks/lifecycle.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if handle.seek(0, 2) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise LifecycleError("BUSY", "Another ArchJIA lifecycle operation is active") from error
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _inventory(root):
    found, skipped = [], []

    def visit(directory):
        for path in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
            relative = path.relative_to(root).as_posix()
            if _linked(path):
                skipped.append({"path": relative, "reason": "link_or_reparse_point"})
            elif path.is_dir():
                if path.name.casefold() in EXCLUDED_DIRS:
                    skipped.append({"path": relative, "reason": "excluded_directory"})
                else:
                    visit(path)
            elif path.is_file():
                if path.suffix.casefold() in EXCLUDED_MODEL_SUFFIXES:
                    skipped.append({"path": relative, "reason": "model_file"})
                else:
                    _relative(relative, managed=True)
                    found.append(relative)
            else:
                raise LifecycleError("INVALID_FILE", "Non-regular managed entry: " + relative)

    for name in MANAGED_DIRS:
        path = root / name
        if _linked(path):
            skipped.append({"path": name, "reason": "link_or_reparse_point"})
        elif path.exists():
            if not path.is_dir():
                raise LifecycleError("PATH_COLLISION", "Managed directory is a file: " + name)
            visit(path)
    for name in MANAGED_FILES:
        # A linked .codex directory must also be excluded without traversal.
        parts = PurePosixPath(name).parts
        if any(_linked(root.joinpath(*parts[:index])) for index in range(1, len(parts) + 1)):
            skipped.append({"path": name, "reason": "link_or_reparse_point"})
            continue
        path = _safe_path(root, name, managed=True)
        if path.exists():
            if not path.is_file():
                raise LifecycleError("PATH_COLLISION", "Managed file is a directory: " + name)
            found.append(name)
    return sorted(found), skipped


def _make_snapshot(root, reason="manual", source_snapshot=None):
    directory = _safe_path(root, "state/snapshots/" + uuid.uuid4().hex)
    files, skipped = _inventory(root)
    entries, keys = [], set()
    for relative in files:
        if relative.casefold() in keys:
            raise LifecycleError("DUPLICATE_PATH", "Case-colliding managed filenames cannot be archived")
        keys.add(relative.casefold())
        data, mode = _read(_safe_path(root, relative, managed=True))
        destination = _safe_path(directory, "files/" + relative)
        _exclusive(destination, data)
        entries.append({"path": relative, "sha256": _digest(data), "size": len(data), "mode": mode})
    manifest = {"schema_version": 1, "product": "ArchJIA", "snapshot_id": directory.name,
                "created_at": _now(), "reason": reason, "source_snapshot": source_snapshot,
                "managed_directories": list(MANAGED_DIRS), "managed_files": list(MANAGED_FILES),
                "files": entries, "skipped": skipped}
    owned_components=_component_api()
    manifest['owned_components']=owned_components.snapshot_references(root)
    _exclusive(directory / "manifest.json", _json_bytes(manifest))  # Manifest last marks completion.
    return {"ok": True, "snapshot_id": directory.name, "manifest_path": str(directory / "manifest.json"),
            "file_count": len(entries), "bytes": sum(item["size"] for item in entries), "reason": reason}


def snapshot(root=None, *, reason="manual"):
    base = _root(root)
    with _lock(base):
        return _make_snapshot(base, reason)


def _verify_snapshot(root, snapshot_id):
    if not isinstance(snapshot_id, str) or not ID_PATTERN.fullmatch(snapshot_id):
        raise LifecycleError("INVALID_SNAPSHOT_ID", "Snapshot ID must be a 32-character lowercase UUID hex string")
    directory = _safe_path(root, "state/snapshots/" + snapshot_id)
    manifest_path = _safe_path(directory, "manifest.json")
    data, _ = _read(manifest_path)
    if len(data) > 16 * 1024 * 1024:
        raise LifecycleError("INVALID_MANIFEST", "Snapshot manifest is too large")
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeError, ValueError) as error:
        raise LifecycleError("INVALID_MANIFEST", "Snapshot manifest is invalid JSON") from error
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1
            or manifest.get("product") != "ArchJIA" or manifest.get("snapshot_id") != snapshot_id
            or not isinstance(manifest.get("files"), list) or len(manifest["files"]) > 100000):
        raise LifecycleError("INVALID_MANIFEST", "Snapshot identity or file list is invalid")
    keys = set()
    for entry in manifest["files"]:
        if not isinstance(entry, dict):
            raise LifecycleError("INVALID_MANIFEST", "Snapshot file record must be an object")
        relative = entry.get("path")
        _relative(relative, managed=True)
        key = relative.casefold()
        if key in keys:
            raise LifecycleError("DUPLICATE_PATH", "Snapshot contains duplicate or case-colliding paths")
        keys.add(key)
        if (not isinstance(entry.get("sha256"), str) or not HASH_PATTERN.fullmatch(entry["sha256"])
                or type(entry.get("size")) is not int or entry["size"] < 0
                or type(entry.get("mode")) is not int or not 0 <= entry["mode"] <= 0o777):
            raise LifecycleError("INVALID_MANIFEST", "Snapshot file hash, size or mode is invalid")
        payload = _safe_path(directory, "files/" + relative)
        raw, _ = _read(payload)
        if len(raw) != entry["size"] or _digest(raw) != entry["sha256"]:
            raise LifecycleError("SNAPSHOT_CORRUPT", "Snapshot file failed SHA-256/size verification: " + relative)
        destination = _safe_path(root, relative, managed=True)
        if destination.exists() and not destination.is_file():
            raise LifecycleError("PATH_COLLISION", "Restore destination is not a file: " + relative)
    return directory, manifest


def rollback(snapshot_id, root=None, *, restore_components=False):
    base = _root(root)
    with _lock(base):
        directory, manifest = _verify_snapshot(base, snapshot_id)
        owned_components=_component_api()
        owned_components.require_code_archive_compatibility(base,directory,snapshot=True)
        component_plans=[]
        if restore_components:
            references=manifest.get('owned_components',[])
            if not isinstance(references,list):raise LifecycleError('INVALID_MANIFEST','Invalid component checkpoint references')
            for entry in references:
                if not isinstance(entry,dict) or set(entry)!={'component','checkpoint_id','phase'}:raise LifecycleError('INVALID_MANIFEST','Invalid component checkpoint reference')
                component_plans.append(owned_components.plan_restore(base,entry['component'],entry['checkpoint_id'],entry['phase']))
        recovery = _make_snapshot(base, "pre-rollback", snapshot_id)
        _, backup_manifest = _verify_snapshot(base, recovery["snapshot_id"])
        previous = {entry["path"].casefold(): entry["sha256"] for entry in backup_manifest["files"]}
        restored = []
        try:
            for entry in manifest["files"]:
                relative = entry["path"]
                raw, _ = _read(_safe_path(directory, "files/" + relative))
                if len(raw) != entry["size"] or _digest(raw) != entry["sha256"]:
                    raise LifecycleError("SNAPSHOT_CORRUPT", "Snapshot changed after verification: " + relative)
                _atomic_replace(base, relative, raw, previous.get(relative.casefold()), entry["mode"])
                restored.append(relative)
            components=[owned_components._restore(base,p['component'],p['checkpoint_id'],p['phase']) for p in component_plans]
        except Exception as error:
            raise LifecycleError("ROLLBACK_INCOMPLETE", "Rollback did not finish. Recovery snapshot is preserved; no files were deleted.",
                                 recovery_snapshot_id=recovery["snapshot_id"], restored_files=restored,
                                 reason=str(error)) from error
        return {"ok": True, "action": "rollback", "snapshot_id": snapshot_id,
                "recovery_snapshot_id": recovery["snapshot_id"], "restored_files": restored,
                "file_count": len(restored), "new_files_preserved": True,
                "deleted_files": [], "restart_required": True,'component_restore_requested':restore_components,'components':components}


def _disabled_toml(text):
    """Surgical change, accepted only when TOML semantics differ at our flag."""
    before = tomllib.loads(text)
    expected = copy.deepcopy(before)
    servers = expected.setdefault("mcp_servers", {})
    if not isinstance(servers, dict):
        raise LifecycleError("INVALID_CONFIG", "mcp_servers must be a TOML table")
    owned = servers.setdefault("archjia", {})
    if not isinstance(owned, dict):
        raise LifecycleError("INVALID_CONFIG", "mcp_servers.archjia must be a TOML table")
    if owned.get("enabled") is False:
        return text
    had_table = "archjia" in before.get("mcp_servers", {})
    had_flag = "enabled" in owned
    owned["enabled"] = False
    newline = "\r\n" if "\r\n" in text else "\n"
    candidates = []
    if not had_table:
        candidates.append(text.rstrip() + newline * 2 + "[mcp_servers.archjia]" + newline + "enabled = false" + newline)
    else:
        header = re.compile(r"(?m)^[ \t]*\[[ \t]*mcp_servers[ \t]*\.[ \t]*archjia[ \t]*\][ \t]*(?:#[^\r\n]*)?(?:\r?\n|$)")
        for match in header.finditer(text):
            if not had_flag:
                candidates.append(text[:match.end()] + ("" if text[:match.end()].endswith("\n") else newline)
                                  + "enabled = false" + newline + text[match.end():])
                continue
            later = re.search(r"(?m)^[ \t]*\[", text[match.end():])
            end = match.end() + later.start() if later else len(text)
            flag = re.compile(r"(?m)^([ \t]*enabled[ \t]*=[ \t]*)(true|false)([ \t]*(?:#[^\r\n]*)?)(\r?)$")
            for found in flag.finditer(text, match.end(), end):
                candidates.append(text[:found.start(2)] + "false" + text[found.end(2):])
    for candidate in candidates:
        try:
            if tomllib.loads(candidate) == expected:
                return candidate
        except tomllib.TOMLDecodeError:
            pass
    raise LifecycleError("UNSUPPORTED_TOML", "Could not safely locate the ArchJIA table/flag. Configuration was preserved without changes")


def disable(root=None):
    base = _root(root)
    with _lock(base):
        json_path = _safe_path(base, ".mcp.json", managed=True)
        toml_path = _safe_path(base, ".codex/config.toml", managed=True)
        json_raw = _read(json_path)[0] if json_path.exists() else None
        toml_raw = _read(toml_path)[0] if toml_path.exists() else None
        try:
            settings = json.loads(json_raw.decode("utf-8-sig")) if json_raw is not None else {}
            if not isinstance(settings, dict) or not isinstance(settings.get("mcpServers", {}), dict):
                raise LifecycleError("INVALID_CONFIG", ".mcp.json mcpServers must be an object")
            owned = settings.setdefault("mcpServers", {}).setdefault("archjia", {})
            if not isinstance(owned, dict):
                raise LifecycleError("INVALID_CONFIG", "The .mcp.json archjia entry must be an object")
            owned["disabled"] = True
            toml_text = _disabled_toml(toml_raw.decode("utf-8-sig") if toml_raw is not None else "")
        except (ValueError, UnicodeError) as error:
            raise LifecycleError("INVALID_CONFIG", "Configuration could not be parsed; no changes were made: " + str(error)) from error
        recovery = _make_snapshot(base, "pre-disable")
        changed = []
        try:
            for relative, data, original in ((".mcp.json", _json_bytes(settings), json_raw),
                                             (".codex/config.toml", toml_text.encode("utf-8"), toml_raw)):
                if data == original:
                    continue
                _atomic_replace(base, relative, data, None if original is None else _digest(original))
                changed.append(relative)
        except Exception as error:
            raise LifecycleError("DISABLE_INCOMPLETE", "Project disable did not finish; recovery snapshot is preserved",
                                 recovery_snapshot_id=recovery["snapshot_id"], changed_files=changed, reason=str(error)) from error
        return {"ok": True, "action": "disable", "enabled": False, "changed_files": changed,
                "recovery_snapshot_id": recovery["snapshot_id"], "scope": "project-only",
                "running_processes_stopped": False, "restart_required": True}


def status(root=None):
    base = _root(root)
    configs = {}
    for relative, kind in ((".mcp.json", "json"), (".codex/config.toml", "toml")):
        try:
            path = _safe_path(base, relative, managed=True)
            if not path.exists():
                configs[relative] = {"configured": False}
                continue
            raw, _ = _read(path)
            parsed = json.loads(raw.decode("utf-8-sig")) if kind == "json" else tomllib.loads(raw.decode("utf-8-sig"))
            entry = parsed.get("mcpServers" if kind == "json" else "mcp_servers", {}).get("archjia")
            if entry is None:
                configs[relative] = {"configured": False}
            elif not isinstance(entry, dict):
                raise LifecycleError("INVALID_CONFIG", "ArchJIA configuration must be an object/table")
            else:
                flag = entry.get("disabled", False) if kind == "json" else entry.get("enabled", True)
                if type(flag) is not bool:
                    raise LifecycleError("INVALID_CONFIG", "The enabled/disabled flag must be a boolean")
                configs[relative] = {"configured": True, "enabled": not flag if kind == "json" else flag}
        except (LifecycleError, OSError, ValueError, UnicodeError, AttributeError) as error:
            configs[relative] = {"configured": None, "error": str(error)}
    enabled = [value["enabled"] for value in configs.values() if "enabled" in value]
    state = "unknown" if any("error" in value for value in configs.values()) else (
        "not_configured" if not enabled else "enabled" if all(enabled) else "disabled" if not any(enabled) else "mixed"
    )
    snapshots = []
    directory = _safe_path(base, "state/snapshots")
    if directory.exists():
        for path in sorted(directory.iterdir(), key=lambda item: item.name):
            if not ID_PATTERN.fullmatch(path.name):
                continue
            item = {"snapshot_id": path.name, "integrity_verified": False}
            try:
                if _linked(path) or not path.is_dir():
                    raise LifecycleError("LINK_REFUSED", "Snapshot directory is linked or invalid")
                raw, _ = _read(_safe_path(path, "manifest.json"))
                manifest = json.loads(raw.decode("utf-8"))
                if manifest.get("product") != "ArchJIA" or manifest.get("snapshot_id") != path.name or not isinstance(manifest.get("files"), list):
                    raise LifecycleError("INVALID_MANIFEST", "Invalid snapshot identity")
                item.update(status="recorded", created_at=manifest.get("created_at"), reason=manifest.get("reason"),
                            file_count=len(manifest["files"]))
            except (LifecycleError, OSError, ValueError, UnicodeError, AttributeError) as error:
                item.update(status="invalid_or_incomplete", error=str(error))
            snapshots.append(item)
    return {"ok": True, "product": "ArchJIA", "root": str(base), "enable_state": state,
            "configs": configs, "snapshots": snapshots, "snapshot_count": len(snapshots),
            "scope": "project-only", "host_processes_inspected": False}


def main(argv=None, *, root=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--action", choices=("snapshot", "rollback", "disable", "status"), required=True)
    parser.add_argument("--snapshot", help="Snapshot UUID hex ID; required by rollback")
    parser.add_argument('--restore-components',action='store_true',help='Restore hash-bound external components recorded in the snapshot')
    parser.add_argument('--confirmed',action='store_true',help='Record explicit intent for external component restore')
    args = parser.parse_args(argv)
    try:
        if args.action == "rollback":
            if args.restore_components and not args.confirmed:raise LifecycleError('CONFIRMATION_REQUIRED','External component restore needs --confirmed')
            result = rollback(args.snapshot, root,restore_components=args.restore_components)
        elif args.action == "snapshot":
            result = snapshot(root)
        elif args.action == "disable":
            result = disable(root)
        else:
            result = status(root)
    except Exception as error:
        result = {"ok": False, "code": getattr(error, "code", "LIFECYCLE_ERROR"), "error": str(error),
                  **getattr(error, "details", {})}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
