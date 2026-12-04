"""Prepare isolated, pinned engineering dependencies and optional plugin files.

No Rhino/Grasshopper library folder, existing application configuration or host
document is modified. Rhino itself and simulator engines are not installed.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "runtime/backends-site"
PINS = {"honeybee-energy": "1.128.6", "honeybee-radiance": "1.66.308", "specklepy": "2026.9.3"}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def canonical(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def inventory():
    result = {}
    for dist in importlib.metadata.distributions(path=[str(TARGET)]):
        name = dist.metadata["Name"]
        result[canonical(name)] = (dist, {"name": name, "version": dist.version,
            "requires_python": dist.metadata.get("Requires-Python"),
            "license": dist.metadata.get("License-Expression") or dist.metadata.get("License")})
    return result


def record():
    installed = inventory()
    for name, version in PINS.items():
        if name not in installed or installed[name][1]["version"] != version:
            raise RuntimeError("Pinned package is not installed: " + name + "==" + version)
    check = "import sys;sys.dont_write_bytecode=True;sys.path.insert(0,sys.argv[1]);import honeybee_energy,honeybee_radiance,specklepy;from specklepy.serialization.base_object_serializer import BaseObjectSerializer"
    smoke = subprocess.run([sys.executable, "-B", "-c", check, str(TARGET)], capture_output=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if smoke.returncode:
        raise RuntimeError("Pinned backend entrypoints did not import on this interpreter; no compatibility verification was recorded.")
    report_path = ROOT / "runtime/backends-install-report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    artifacts = {}
    for item in report.get("install", []):
        artifacts[canonical(item["metadata"]["name"])] = item.get("download_info", {})
    packages, lines = [], []
    license_root = ROOT / "runtime/backend-licenses"
    for name, (dist, data) in sorted(installed.items()):
        notices = []
        for entry in dist.files or []:
            leaf = str(entry).replace("\\", "/").rsplit("/", 1)[-1]
            if not re.search(r"license|copying|notice", leaf, re.I) or not str(entry).endswith((".txt", ".md", "LICENSE", "COPYING", "NOTICE")):
                continue
            source = Path(dist.locate_file(entry))
            if source.is_file() and source.stat().st_size < 3 * 1024 * 1024:
                output = license_root / name / (hashlib.sha256(str(entry).encode()).hexdigest()[:8] + "-" + leaf)
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, output)
                notices.append(str(output.relative_to(ROOT)))
        download = artifacts.get(name, {})
        hashes = download.get("archive_info", {}).get("hashes", {})
        packages.append({**data, "license_files": notices, "download": download})
        requirement = data["name"] + "==" + data["version"]
        if hashes.get("sha256"):
            requirement += " --hash=sha256:" + hashes["sha256"]
        lines.append(requirement)
    manifest = {"schema_version": "1.0", "python": platform.python_version(), "platform": platform.platform(),
                "recorded_at": datetime.now(timezone.utc).isoformat(), "site": str(TARGET),
                "requested": PINS, "packages": packages,
                "scope": "Only ArchJIA runtime/backends-site; no existing application plugin files changed.",
                "python_compatibility": "Installed wheels were resolved for this runtime and pinned Honeybee/Speckle entrypoints imported successfully. Honeybee metadata has no Requires-Python upper bound; runtime verification is not an upstream claim of exhaustive 3.13 support."}
    write(ROOT / "runtime/backends-lock.json", manifest)
    lock = ROOT / "runtime/backends-requirements.lock.txt"
    lock.write_text("# Windows CPython 3.13 resolved wheel lock. See backends-lock.json for license/provenance.\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return manifest


def download(url, destination):
    if destination.exists():
        return {"url": url, "path": str(destination), "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(), "bytes": destination.stat().st_size}
    request = urllib.request.Request(url, headers={"User-Agent": "ArchJIA-backend-preparer/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(25 * 1024 * 1024 + 1)
    if len(data) > 25 * 1024 * 1024:
        raise RuntimeError("Provider artifact exceeded 25 MiB limit")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    return {"url": url, "path": str(destination), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def prepare_providers():
    directory = ROOT / "runtime/provider-artifacts"
    files = []
    errors = []
    artifacts = [
        ("https://github.com/mcneel/RhinoAI/releases/download/connector-v0.1.6/connector.mcpb", directory / "rhinoai/connector.mcpb"),
        ("https://raw.githubusercontent.com/mcneel/RhinoAI/2c689598ada3baae5bcdf4bbd304bb2dc7fcf13e/LICENSE", directory / "rhinoai/LICENSE"),
        ("https://raw.githubusercontent.com/alfredatnycu/grasshopper-mcp/master/releases/GH_MCP.gha", directory / "grasshopper/GH_MCP.gha"),
        ("https://raw.githubusercontent.com/alfredatnycu/grasshopper-mcp/master/LICENSE", directory / "grasshopper/LICENSE"),
    ]
    for url, path in artifacts:
        try:
            files.append(download(url, path))
        except Exception as error:
            errors.append({"url": url, "reason": str(error)})
    manifest = {"status": "ARTIFACTS_PREPARED" if not errors else "PREPARATION_INCOMPLETE", "files": files, "errors": errors,
                "activated": False, "rhinoai_required_host": "Licensed Rhino 8 or 9; installed Rhino 7 is unsupported.",
                "grasshopper_requirements": "GH_MCP.gha must be deliberately installed and added to a Grasshopper canvas, and the community grasshopper_mcp Python bridge must be installed in its own environment. No global plugin folder was modified."}
    write(directory / "manifest.json", manifest)
    template = {"mcp_providers": {
        "rhinoai": {"transport": "stdio", "command": "rhino-mcp-router", "args": ["--default-version", "8"], "requires_rhino_major": 8, "timeout": 30},
        "grasshopper": {"transport": "stdio", "command": "REPLACE_WITH_BRIDGE_PYTHON", "args": ["-m", "grasshopper_mcp.bridge"], "requires_rhino_major": 7, "timeout": 20}}}
    path = ROOT / "config/backends.example.json"
    if not path.exists():
        write(path, template)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Install the pinned engineering wheels into isolated backends-site")
    parser.add_argument("--record-only", action="store_true", help="Record an already completed installation without downloading packages")
    parser.add_argument("--prepare-providers", action="store_true", help="Download only optional RhinoAI/GH installer files and licenses into this project; never activates them")
    args = parser.parse_args()
    if not (args.apply or args.record_only or args.prepare_providers):
        print(json.dumps({"ok": True, "mode": "PLAN", "pins": PINS, "target": str(TARGET), "host_activation": False}, indent=2))
        return 0
    result = {"ok": True}
    if args.apply:
        installed = inventory()
        if not all(name in installed and installed[name][1]["version"] == version for name, version in PINS.items()):
            TARGET.parent.mkdir(parents=True, exist_ok=True)
            if TARGET.exists() and any(TARGET.iterdir()):
                raise RuntimeError("Existing backend environment does not match the pins; preserved. Use a fresh isolated target instead of overwriting it.")
            command = [sys.executable, "-B", str(ROOT / "tools/pip.pyz"), "--isolated", "install", "--disable-pip-version-check", "--index-url", "https://pypi.org/simple",
                       "--target", str(TARGET), "--only-binary=:all:", "--report", str(ROOT / "runtime/backends-install-report.json"),
                       "--cache-dir", str(ROOT / "runtime/backends-wheel-cache")]
            lock = ROOT / "runtime/backends-requirements.lock.txt"
            if lock.exists():
                command += ["--require-hashes", "-r", str(lock)]
            else:
                command += [name + "==" + version for name, version in PINS.items()]
            completed = subprocess.run(command, capture_output=True, timeout=900, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            (ROOT / "runtime/backends-install.log").write_bytes(completed.stdout + b"\n" + completed.stderr)
            if completed.returncode:
                raise RuntimeError("Backend wheel installation failed; inspect runtime/backends-install.log. No host plugin was changed.")
        args.record_only = True
    if args.record_only:
        manifest = record()
        result.update(installed_packages=len(manifest["packages"]), lock_file=str(ROOT / "runtime/backends-lock.json"))
    if args.prepare_providers:
        result["providers"] = prepare_providers()
        result["ok"] = result["providers"]["status"] == "ARTIFACTS_PREPARED"
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        raise SystemExit(1)
