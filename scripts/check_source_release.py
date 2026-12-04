"""Offline source-only hygiene check; not a legal or host-readiness certificate."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_TOP = {"state", "jobs", "_audit", "reports", "runtime", "tools", ".codex", ".agents"}
FORBIDDEN_PARTS = {"node_modules", "__pycache__", ".pytest_cache", "obj", "bin", "reference-builds", "deployment"}
FORBIDDEN_SUFFIXES = {".exe", ".dll", ".pdb", ".pyc", ".pyo", ".skp", ".skb", ".3dm", ".3dmbak", ".blend", ".rvt", ".dwg", ".dxf", ".pptx", ".psd", ".ai", ".indd", ".mp4", ".pem", ".key", ".pfx", ".p12", ".zip", ".rbz"}
GENERATED_NAMES = {"source-export-manifest.json"}
KEY_PATTERNS = (
    ("github-token", re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("github-fine-grained-token", re.compile(rb"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("provider-api-key", re.compile(rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}\b")),
    ("slack-token", re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{24,}\b")),
    ("private-key", re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("wechat-profile", re.compile(rb"wxid_[A-Za-z0-9_]{6,}|[xX]wechat_files")),
)
REQUIRED_REVIEW_GATES = ("source_rights", "maintainer_identity", "dependency_scope", "repository_target", "security_channel")


def linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def member_files(root: Path):
    if linked(root):
        raise ValueError("linked root refused")
    for parent, directories, files in os.walk(root, followlinks=False):
        directories.sort()
        for name in list(directories):
            path = Path(parent) / name
            if name == ".git":
                directories.remove(name)
            elif linked(path):
                raise ValueError("linked directory refused: " + path.relative_to(root).as_posix())
        for name in sorted(files):
            path = Path(parent) / name
            if linked(path):
                raise ValueError("linked file refused: " + path.relative_to(root).as_posix())
            yield path


def inspect(root: Path) -> dict:
    errors, warnings, files, reviewed_fixtures = [], [], [], []
    exception_path = root / "source-scan-fixtures.json"
    exceptions = json.loads(exception_path.read_text(encoding="utf-8")).get("fixtures", []) if exception_path.is_file() else []
    for path in member_files(root):
        relative = path.relative_to(root).as_posix()
        parts = path.relative_to(root).parts
        if parts[0] in FORBIDDEN_TOP or any(p in FORBIDDEN_PARTS for p in parts):
            errors.append({"path": relative, "kind": "private-or-generated-path"})
        if path.suffix.lower() in FORBIDDEN_SUFFIXES or path.name.startswith(".env") or path.name in ("bridge-token", "archjia-token"):
            errors.append({"path": relative, "kind": "binary-project-or-credential-file"})
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if len(raw) > 2 * 1024 * 1024:
            errors.append({"path": relative, "kind": "source-file-size-limit"})
        for kind, pattern in KEY_PATTERNS:
            match = pattern.search(raw)
            if match:
                fixture = next((row for row in exceptions if row.get("path") == relative and row.get("kind") == kind and row.get("sha256") == digest and row.get("reason")), None)
                finding = {"path": relative, "kind": kind, "line": raw[:match.start()].count(b"\n") + 1}
                if fixture:
                    reviewed_fixtures.append(finding | {"reason": fixture["reason"], "exact_file_digest_matched": True})
                else:
                    errors.append(finding)
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            errors.append({"path": relative, "kind": "non-utf8-content"})
            continue
        try:
            if path.suffix == ".py":
                ast.parse(text, filename=relative)
            elif path.suffix == ".json":
                json.loads(text)
        except (SyntaxError, ValueError):
            errors.append({"path": relative, "kind": "invalid-source-syntax"})
        # Generic user paths can be examples or test fixtures; report without excerpts.
        if re.search(r"[A-Za-z]:[\\/]Users[\\/]", text):
            warnings.append({"path": relative, "kind": "review-user-path-example"})
        files.append({"path": relative, "bytes": len(raw), "sha256": digest})
    review_path = root / "PUBLICATION_REVIEW.json"
    review = json.loads(review_path.read_text(encoding="utf-8")) if review_path.is_file() else {}
    gates = review.get("gates", {})
    pending = [name for name in REQUIRED_REVIEW_GATES if gates.get(name, {}).get("status") != "approved"]
    return {"ok": not errors, "scope": "offline source hygiene; no network, model, software or rights certification", "files_checked": len(files), "errors": errors, "warnings": warnings, "reviewed_test_fixtures": reviewed_fixtures, "pending_publication_gates": pending, "ready_to_publish": not errors and not pending, "files": files}


def verify_export(root: Path, actual_files: list[dict]) -> list[dict]:
    manifest_path = root / "source-export-manifest.json"
    if not manifest_path.is_file():
        return [{"path": "source-export-manifest.json", "kind": "missing-export-manifest"}]
    value = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected = {row["path"]: (row["bytes"], row["sha256"]) for row in value["files"]}
    actual = {row["path"]: (row["bytes"], row["sha256"]) for row in actual_files if row["path"] not in GENERATED_NAMES}
    return [{"path": name, "kind": "export-membership-or-digest-changed"} for name in sorted(set(expected) | set(actual)) if expected.get(name) != actual.get(name)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="No writes and no host access (the default).")
    parser.add_argument("--release", action="store_true", help="Also require the explicitly approved publication review gates.")
    parser.add_argument("--verify-export", action="store_true", help="Verify this initial candidate's frozen export manifest.")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    result = inspect(args.root.resolve())
    if args.verify_export:
        result["export_errors"] = verify_export(args.root.resolve(), result["files"])
        result["ok"] = result["ok"] and not result["export_errors"]
    result.pop("files")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    if not result["ok"]:
        return 1
    return 2 if args.release and not result["ready_to_publish"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
