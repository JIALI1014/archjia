"""Read-only CAD-to-model dimension checks on declared, local observations."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from fractions import Fraction
from pathlib import Path, PureWindowsPath

from core.deck_review import _fields, _label, _local, _sha


SCHEMA = "archjia-dimension-review/1"
KEY = ("member_id", "floor", "dimension")
FACTORS = {"mm": 1, "m": 1000, "in": Fraction(127, 5)}
MAX_JSON = 8 * 1024 * 1024


def _number(value, field):
    if type(value) not in (int, float) or not -1e12 <= value <= 1e12:
        raise ValueError(field + " 需要有限数字，绝对值不得超过 10¹²")
    if field == "tolerance_mm" and value < 0:
        raise ValueError("尺寸容差不得小于零")
    # Compare decimal input before rounding the report, including exact inches.
    return Fraction(str(value))


def _host(value):
    name = _label(value, "host").casefold()
    return {"autocad": "cad", "sketchup": "su"}.get(name, name)


def _index(rows, measurements=False):
    if not isinstance(rows, list) or len(rows) > 5000 or (not measurements and not rows):
        raise ValueError("请指定至少一个检查项，每份清单或观测表最多 5000 行")
    indexed = {}
    for row in rows:
        if measurements:
            _fields(row, (*KEY, "value"))
        else:
            _fields(row, KEY, ("target_mm", "tolerance_mm"))
        key = tuple(_label(row[k], k) for k in KEY)
        if key in indexed:
            raise ValueError("构件、楼层和测量项组合重复 " + " / ".join(key))
        indexed[key] = {k: _number(v, k) for k, v in row.items() if k not in KEY}
    return indexed


def _parse(data, base):
    _fields(data, ("schema_version", "revision", "required_hosts", "checks", "sources", "tolerance_mm"))
    if data["schema_version"] != SCHEMA:
        raise ValueError("清单版本应为 " + SCHEMA)
    _label(data["revision"], "revision")
    tolerance = _number(data["tolerance_mm"], "tolerance_mm")
    names = data["required_hosts"]
    if not isinstance(names, list) or not 2 <= len(names) <= 16:
        raise ValueError("required_hosts 须包含 CAD 和至少一个对比软件，最多 16 项")
    hosts = {_host(name): name for name in names}
    if len(hosts) != len(names) or next(iter(hosts)) != "cad":
        raise ValueError("required_hosts 从 CAD 开始，软件名及其别名不能重复")
    checks = _index(data["checks"])
    sources = {}
    if not isinstance(data["sources"], list) or len(data["sources"]) > len(hosts):
        raise ValueError("sources 应为数组，每个约定软件只列一项")
    for source in data["sources"]:
        _fields(source, ("host", "revision", "path", "sha256", "unit"), ("measurements",))
        host = _host(source["host"])
        if host not in hosts or host in sources:
            raise ValueError("软件重复或不在 required_hosts 中 " + source["host"])
        _label(source["revision"], "revision")
        unit = source["unit"]
        if not isinstance(unit, str) or unit not in FACTORS:
            raise ValueError("请为每份观测表注明原始单位 mm、m 或 in")
        raw = source["path"]
        if (not isinstance(raw, str) or not raw.strip()
                or (os.path.isreserved(raw) if hasattr(os.path, "isreserved") else PureWindowsPath(raw).is_reserved())):
            raise ValueError("请指定本地普通文件")
        path = _local(raw, base)
        if "measurements" in source:
            values = _values(source)
        elif path.suffix.lower() == ".json":
            values = None
        else:
            raise ValueError("省略 measurements 时，来源文件须为本地 JSON 观测表")
        sources[host] = (source, path, _sha(source["sha256"]), values)
    return hosts, checks, sources, tolerance


def _stamp(info):
    # Windows path.stat() and fstat() can expose different meanings of ctime.
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _values(source):
    rows = _index(source["measurements"], measurements=True)
    return {k: row["value"] * FACTORS[source["unit"]] for k, row in rows.items()}


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("观测表 JSON 中存在重复字段")
        result[k] = v
    return result


def _verified_values(payload, source):
    try:
        export = json.loads(payload.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("请检查观测表的 UTF-8 编码和 JSON 格式") from exc
    _fields(export, ("host", "revision", "unit", "measurements"))
    for key in ("host", "revision", "unit"):
        if export[key] != source[key]:
            raise ValueError("观测表与清单不符，请核对 " + key)
    return _values(export)


def _digest(path, read_json):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
        raise ValueError("请使用非空的本地普通文件")
    with path.open("rb") as stream:
        payload = None
        if read_json:
            payload = stream.read(MAX_JSON + 1)
            if len(payload) > MAX_JSON:
                raise ValueError("JSON 观测表不得超过 8 MiB")
            digest = hashlib.sha256(payload).hexdigest()
        else:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if _stamp(info) != _stamp(os.fstat(stream.fileno())) or _stamp(info) != _stamp(path.stat()):
            raise ValueError("读取期间文件发生变化")
    return digest, (info.st_dev, info.st_ino), payload


def review(data, base):
    """Invalid schemas raise ValueError. Missing or stale evidence blocks acceptance."""
    hosts, checks, sources, default = _parse(data, _local(Path(base).absolute()))
    result = {
        "schema_version": "archjia-dimension-review-result/1", "revision": data["revision"],
        "ok": False, "passed": False, "required_hosts": list(hosts.values()),
        "blocks": [], "warnings": [], "corrective_actions": [], "sources": [],
        "comparisons": [], "native_geometry_verified": False, "regulatory_reviewed": False,
        "scope": "核对已校验 JSON 或清单内填报的测量值、修订号和本地文件摘要。来源和采集方式由填写者负责。未连接或修改宿主，未验证实际几何或规范符合性。",
    }

    def block(issue, action):
        result["blocks"].append(issue)
        result["corrective_actions"].append(action)

    valid, seen = {}, {}
    for host, name in hosts.items():
        if host not in sources:
            block(f"缺少 {name} 的观测来源", f"补齐 {name} 当版导出文件、摘要、单位和实测值")
            continue
        src, path, expected, values = sources[host]
        evidence = {"host": name, "revision": src["revision"], "unit": src["unit"],
                    "mode": "verified_json" if values is None else "inline",
                    "sha256": expected, "actual_sha256": None, "verified": False}
        result["sources"].append(evidence)
        if src["revision"] != data["revision"]:
            block(f"{name} 引用了其他修订 {src['revision']}，要求 {data['revision']}",
                  f"重新从 {name} 的目标修订导出并复测，保留旧版记录")
            continue
        try:
            actual, identity, payload = _digest(path, values is None)
        except ValueError as exc:
            block(f"{name} 文件不可用，{exc}", f"重新导出 {name} 观测文件，再核对摘要")
            continue
        except OSError:
            block(f"{name} 的来源文件缺失、为空或读取不稳定", f"确认 {name} 文件保存完毕，恢复原导出文件后重试")
            continue
        evidence["actual_sha256"] = actual
        if actual != expected:
            block(f"{name} 文件摘要不符，观测可能过期", f"核实 {name} 修订和导出文件，重新测量后再登记 SHA-256")
            continue
        if identity in seen:
            block(f"{name} 和 {seen[identity]} 引用了同一份文件", f"为 {name} 提供独立的本机导出证据")
            continue
        if values is None:
            try:
                values = _verified_values(payload, src)
            except ValueError as exc:
                block(f"{name} 观测表无效，{exc}", f"从 {name} 重新导出正确修订的观测表并更新摘要")
                continue
        else:
            result["warnings"].append(f"{name} 使用清单内的测量值，文件摘要只核对来源字节")
        seen[identity] = name
        evidence["verified"] = True
        valid[host] = values
        extra = len(values.keys() - checks.keys())
        if extra:
            result["warnings"].append(f"{name} 有 {extra} 项观测未列入检查范围，请复核楼层和构件编号")

    for key, spec in checks.items():
        tolerance = spec.get("tolerance_mm", default)
        target = spec.get("target_mm")
        label = " / ".join((key[1], key[0], key[2]))
        baseline = valid.get("cad", {}).get(key)
        row = dict(zip(KEY, key))
        row.update(tolerance_mm=float(tolerance), target_mm=None if target is None else float(target),
                   observations=[], passed=True)
        result["comparisons"].append(row)
        for host, name in hosts.items():
            value = valid.get(host, {}).get(key)
            obs = {"host": name, "value_mm": None, "delta_cad_mm": None, "delta_target_mm": None}
            row["observations"].append(obs)
            if value is None:
                row["passed"] = False
                if host in valid:
                    obs["status"] = "MISSING"
                    block(f"{label} 缺少 {name} 实测值", f"在 {name} 按同一楼层、编号和测量基点补测 {label}")
                else:
                    obs["status"] = "INVALID_SOURCE"
                continue
            obs["value_mm"] = float(value)
            failures = []
            for field, ref, title in (("delta_cad_mm", baseline, "CAD"), ("delta_target_mm", target, "目标")):
                if ref is None:
                    continue
                delta = value - ref
                obs[field] = float(delta)
                if abs(delta) > tolerance:
                    failures.append(f"相对{title}偏差 {float(delta):+.10g} mm")
            if failures:
                row["passed"] = False
                obs["status"] = "OUT_OF_TOLERANCE"
                block(f"{label} 在 {name} " + "，".join(failures) + f"，容差 {float(tolerance):g} mm",
                      f"复核 {name} 的 {label} 单位、构件实例及测量基点，确认主设计值后修正并重测")
            else:
                obs["status"] = "COMPARED" if baseline is not None else "NO_CAD_BASELINE"
    result["ok"] = result["passed"] = not result["blocks"]
    return result
