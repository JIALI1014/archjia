"""Validate ArchJIA skill packaging without installing dependencies.

This structural check complements, rather than impersonates, skill-creator's
PyYAML-based quick_validate.py. It never calls a host or optional provider.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(PROJECT / "runtime/site-packages"))


def adapted_skill_sources(skills_root=ROOT):
    """Check fixed source metadata and retained original licenses, not upstream runtime behavior."""
    errors, rows = [], []
    for record in sorted(Path(skills_root).glob("*/UPSTREAM.json")):
        folder = record.parent
        try:
            value = json.loads(record.read_text(encoding="utf-8-sig"))
            repo, commit = value.get("source_repository", ""), value.get("commit", "")
            if value.get("schema_version") != "archjia-adapted-skill-source/1" or value.get("skill") != folder.name:
                raise ValueError("adapted source identity mismatch")
            if not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ValueError("fixed GitHub repository/commit required")
            if value.get("license") != "MIT" or value.get("license_file") != "LICENSE":
                raise ValueError("retained MIT license declaration required")
            sources = value.get("source_files")
            if not isinstance(sources, list) or not sources:
                raise ValueError("source file hashes required")
            names = set()
            for row in sources:
                name = row.get("path", "")
                if name in names or not name or "\\" in name or Path(name).is_absolute() or ".." in Path(name).parts:
                    raise ValueError("invalid/duplicate upstream path")
                names.add(name)
                if not re.fullmatch(r"[0-9a-f]{64}", row.get("sha256", "")) or type(row.get("bytes")) is not int or row["bytes"] < 1:
                    raise ValueError("invalid upstream digest/size")
                if row.get("url") != repo + "/blob/" + commit + "/" + name:
                    raise ValueError("upstream file URL is not pinned to the declared commit")
            original = next((row for row in sources if row["path"] == "LICENSE"), None)
            license_path = folder / "LICENSE"
            if original is None or license_path.is_symlink() or not license_path.is_file():
                raise ValueError("original LICENSE missing")
            raw = license_path.read_bytes()
            if len(raw) != original["bytes"] or hashlib.sha256(raw).hexdigest() != original["sha256"]:
                raise ValueError("original LICENSE differs from fixed source")
            for name in value.get("adapted_files", []):
                if not isinstance(name, str) or Path(name).is_absolute() or ".." in Path(name).parts or "\\" in name:
                    raise ValueError("unsafe adapted file path")
                if not (folder / name).is_file():
                    raise ValueError("adapted file missing: " + name)
            rows.append({"skill": folder.name, "repository": repo, "commit": commit,
                         "license": "MIT", "original_license_verified": True,
                         "upstream_runtime_verified": False})
        except (OSError, ValueError, KeyError, TypeError, StopIteration) as error:
            errors.append(folder.name + ": " + str(error))
    return rows, errors


def check() -> dict:
    errors = []
    rows = []
    links_checked = 0
    try:
        import yaml
    except ImportError:
        yaml = None
    allowed = {"name", "description", "license", "allowed-tools", "metadata"}
    for folder in sorted(p for p in ROOT.iterdir() if p.is_dir()):
        path = folder / "SKILL.md"
        if not path.is_file():
            errors.append(f"{folder.name}: missing SKILL.md")
            continue
        text = path.read_text(encoding="utf-8-sig")
        match = re.match(r"\A---\n(.*?)\n---(?:\n|$)", text, re.S)
        if not match:
            errors.append(f"{folder.name}: frontmatter delimiters")
            continue
        fields = dict(re.findall(r"^([a-z][a-z-]*):[ \t]*(.*)$", match[1], re.M))
        if yaml is not None:
            try:
                parsed_frontmatter = yaml.safe_load(match[1])
                if not isinstance(parsed_frontmatter, dict):
                    errors.append(f"{folder.name}: YAML frontmatter must be a mapping")
                elif parsed_frontmatter.get("name") != folder.name:
                    errors.append(f"{folder.name}: parsed YAML skill name mismatch")
            except yaml.YAMLError as exc:
                errors.append(f"{folder.name}: invalid YAML: {exc}")
        if set(fields) - allowed:
            errors.append(f"{folder.name}: unsupported top-level frontmatter keys")
        name = fields.get("name", "").strip('"\'')
        if name != folder.name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) or len(name) >= 64:
            errors.append(f"{folder.name}: invalid skill name")
        description = fields.get("description", "").strip('"\'')
        if not description or len(description) > 1024 or "<" in description or ">" in description:
            errors.append(f"{folder.name}: invalid description")
        if re.search(r"^\[TODO:", text, re.M):
            errors.append(f"{folder.name}: unfinished scaffold")
        metadata = folder / "agents" / "openai.yaml"
        if not metadata.is_file():
            errors.append(f"{folder.name}: missing UI metadata")
        else:
            data = metadata.read_text(encoding="utf-8-sig")
            for key in ("display_name", "short_description", "default_prompt"):
                value = re.search(rf'^  {key}: (".*")$', data, re.M)
                if value is None:
                    errors.append(f"{folder.name}: missing/invalid quoted {key}")
                    continue
                try:
                    parsed = json.loads(value[1])
                except json.JSONDecodeError:
                    errors.append(f"{folder.name}: invalid {key} string")
                    continue
                if key == "short_description" and not 25 <= len(parsed) <= 64:
                    errors.append(f"{folder.name}: UI description length")
                if key == "default_prompt" and "$" + name not in parsed:
                    errors.append(f"{folder.name}: default prompt does not invoke skill")
        for markdown in folder.rglob("*.md"):
            content = markdown.read_text(encoding="utf-8-sig")
            for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", content):
                target = target.split("#", 1)[0]
                if not target or re.match(r"[a-z]+:", target, re.I) or target.startswith("/"):
                    continue
                if target.lower().endswith(".md") or Path(target).name in {"LICENSE", "license"}:
                    links_checked += 1
                    if not (markdown.parent / target).resolve().is_file():
                        errors.append(f"{markdown.relative_to(ROOT)}: missing link {target}")
        rows.append({"name": name, "description_length": len(description)})

    lock_path = ROOT / "upstream-lock.json"
    verified_pascal_references = 0
    if lock_path.is_file():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        for item in lock["files"]:
            if item["modified"]:
                continue
            path = PROJECT / item["path"]
            raw = path.read_bytes()
            actual = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
            if actual != item["source_blob"]:
                errors.append(f"{item['path']}: upstream blob mismatch")
            else:
                verified_pascal_references += 1

    native_sources = (
        "bridges/sketchup/bridge.rb", "bridges/sketchup/README.md",
        "bridges/sketchup/workbench.rb", "bridges/rhino/workbench.py",
        "assets/workbench/index.html",
        "assets/design-canvas/index.html",
        "bridges/rhino/bridge.py", "bridges/blender/bridge.py",
        "bridges/revit/Bridge.cs", "bridges/cad/worker.ps1",
        "core/native.py", "core/schema.py", "core/plans.py",
        "docs/native-plan-contract.md",
    )
    source_checks = []
    for relative in native_sources:
        path = PROJECT / relative
        exists = path.is_file() and path.stat().st_size > 0
        source_checks.append({"path": relative, "present": exists})
        if not exists:
            errors.append("missing native source/reference: " + relative)

    catalog_tools = []
    try:
        catalog = json.loads((PROJECT / "core/catalog.json").read_text(encoding="utf-8"))
        if catalog.get("schema_version") != "archjia-tool-catalog/1":
            errors.append("native catalog has an unsupported schema")
        for tool in catalog["tools"]:
            name = tool.get("name", "")
            if not name.startswith("archjia_") or not isinstance(tool.get("inputSchema"), dict):
                errors.append("invalid native catalog entry: " + str(name))
            catalog_tools.append(name)
        if not catalog_tools or len(set(catalog_tools)) != len(catalog_tools):
            errors.append("native catalog is empty or has duplicate names")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append("native catalog could not be checked: " + str(exc))

    plan_schemas = {}
    try:
        tree = ast.parse((PROJECT / "core/plans.py").read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in ("PLAN_SCHEMA", "SNAPSHOT_SCHEMA"):
                        plan_schemas[target.id] = node.value.value
        if plan_schemas != {"PLAN_SCHEMA": "archjia-plan/1", "SNAPSHOT_SCHEMA": "archjia-snapshot/1"}:
            errors.append("native plan/snapshot schema constants do not match the skill contract")
    except (OSError, SyntaxError) as exc:
        errors.append("native plan schema source could not be checked: " + str(exc))

    for folder in (p for p in ROOT.iterdir() if p.is_dir() and p.name.startswith("archjia")):
        for markdown in folder.rglob("*.md"):
            if re.search(r"vendor[/\\]", markdown.read_text(encoding="utf-8-sig"), re.I):
                errors.append(f"{markdown.relative_to(ROOT)}: inactive vendor dependency")
    adapted_sources, adapted_errors = adapted_skill_sources()
    errors.extend(adapted_errors)
    return {
        "ok": not errors,
        "validator": "skill structure, local links, UI metadata, native package contracts and retained Pascal source blob identity",
        "yaml_parse": "passed" if yaml is not None else "not performed: optional PyYAML unavailable",
        "skill_count": len(rows),
        "skills": rows,
        "local_links_checked": links_checked,
        "pascal_verbatim_markdown_verified": verified_pascal_references,
        "github_adapted_skill_sources": adapted_sources,
        "native_sources": source_checks,
        "native_catalog_entries_checked": len(catalog_tools),
        "native_plan_schemas": plan_schemas,
        "live_hosts_or_providers_tested": False,
        "scope": "skill packaging only; native screenshot/render/provider acceptance is recorded separately",
        "errors": errors,
    }


if __name__ == "__main__":
    result = check()
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    (ROOT / "validation.json").write_text(output, encoding="utf-8")
    print(output, end="")
    raise SystemExit(0 if result["ok"] else 1)
