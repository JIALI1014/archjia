"""Read-only review of a declared revision and its local file dependencies."""
import hashlib
import os
import re
import stat
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


SCHEMA = "archjia-revision-review/1"
GEOMETRY = {"source", "cad", "sketchup", "rhino", "model", "blender", "revit"}
ROLES = GEOMETRY | {"image", "presentation", "pdf", "video", "other", "d5"}
ROUTES = {
    "presentation-only": ({"presentation", "pdf"}, (
        "锁定汇报版本和修改页，复用未受影响且核对一致的图纸与模型素材。",
        "在汇报副本中修改，重新导出相关 PDF，复核换行、版次和实际播放。",
    )),
    "local-geometry": (GEOMETRY, (
        "明确主模型、构件编号和保护范围，读取当前文档，先预览尺寸和位置差异。",
        "确认修改范围及文档身份后才执行原生修改，读回尺寸、构件和位置；超时先查回执。",
        "复核依赖的图纸、视图与汇报页，涉及实时预览时另查 D5 的实际接收状态。",
    )),
    "visual-proposal": ({"image"}, (
        "保留原图，记录截图来源、选区和意图，单独生成备选图。",
        "确认视觉方向后再单独提出原生修改请求，复核使用该图的版面。",
    )),
    "full-demo": (ROLES, (
        "核实已打开的文档与授权，按完整流程先绘制并读回 CAD。",
        "按受审版本推进 SketchUp 与 Rhino，核对原生构件，再观察 D5 实际变化。",
        "在 WPS 中检查汇报与播放，分别保留实录、演示动画和各阶段原生回执。",
    )),
}
_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])", re.I)


def _fields(obj, required, optional=()):
    if not isinstance(obj, dict) or not set(required) <= set(obj) <= set(required).union(optional):
        raise ValueError("清单缺少必填字段或包含未知字段")


def _label(text):
    if (not isinstance(text, str) or not 1 <= len(text) <= 128 or
            text.strip() != text or not text.isprintable()):
        raise ValueError("版次和成果编号须为 1 至 128 个可显示字符，首尾不留空格")
    return text


def _no_link(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("请使用项目内的普通文件，路径不能经过符号链接或重解析点")
    return info


def _base(base):
    root = Path(base).absolute()
    if (str(base).startswith(("//", "\\\\")) or str(root).startswith(("//", "\\\\"))
            or ".." in root.parts or root == Path(root.anchor)):
        raise ValueError("请使用本地项目目录")
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(root.anchor) not in (2, 3, 5, 6):
            raise ValueError("清单目录须位于本地磁盘")
    for part in (*reversed(root.parents), root):
        if not stat.S_ISDIR(_no_link(part).st_mode):
            raise ValueError("清单基目录必须是目录")
    return root


def _relative(ref):
    name, sha = ref["path"], ref["sha256"]
    if not isinstance(sha, str) or not re.fullmatch("[a-fA-F0-9]{64}", sha):
        raise ValueError("请提供 64 位十六进制 SHA-256")
    if not isinstance(name, str) or not name.isprintable() or len(name) > 2048:
        raise ValueError("请填写有效相对路径")
    parts = name.replace("\\", "/").split("/")
    for part in parts:
        if (not part or part.endswith((" ", ".")) or re.search(r'[:*?"<>|]', part)
                or _DEVICE.fullmatch(part.partition(".")[0].rstrip())):
            raise ValueError("仅支持清单目录下的相对路径，不能使用设备名、上级路径或网络地址")
    return Path(*parts)


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _observe(root, ref, checked):
    rel = _relative(ref)
    result = {"path": rel.as_posix(), "expected_sha256": ref["sha256"].lower(),
              "actual_sha256": None, "status": "unreadable"}
    try:
        path = root
        for part in rel.parts:
            path = path / part
            info = _no_link(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
            result["status"] = "invalid"
            return result
        with path.open("rb") as f:
            opened = _stamp(os.fstat(f.fileno()))
            # On Windows lstat and fstat can report different ctime semantics.
            # Compare ctime only between two observations of the same kind.
            if opened[:-1] != _stamp(info)[:-1]:
                result["status"] = "unstable"
                return result
            digest = hashlib.file_digest(f, "sha256").hexdigest()
            if _stamp(os.fstat(f.fileno())) != opened:
                result["status"] = "unstable"
                return result
        result.update(actual_sha256=digest, bytes=info.st_size,
                      status="match" if digest == result["expected_sha256"] else "changed")
        checked.append((path, _stamp(info), result))
    except FileNotFoundError:
        result["status"] = "missing"
    except OSError:
        result["status"] = "unreadable"
    return result


def _ids(values, maximum):
    if not isinstance(values, list) or len(values) > maximum:
        raise ValueError("请用成果编号列表指定依赖项或变更目标")
    if len({_label(v) for v in values}) != len(values):
        raise ValueError("同一列表不能重复指定成果编号")
    return values


def review(data, base):
    """Check baseline bytes and propose next steps. No host access or execution."""
    _fields(data, ("schema_version", "revision", "change", "artifacts"), ("targets",))
    change = data["change"]
    if data["schema_version"] != SCHEMA or not isinstance(change, str) or change not in ROUTES:
        raise ValueError("清单版本或变更类型不受支持")
    revision = _label(data["revision"])
    artifacts = data["artifacts"]
    if not isinstance(artifacts, list) or not 1 <= len(artifacts) <= 1024:
        raise ValueError("每份清单需包含 1 至 1024 项成果")
    inputs, deps = {}, {}
    for a in artifacts:
        _fields(a, ("id", "role", "path", "sha256"), ("depends_on", "delivered"))
        key = _label(a["id"])
        if key in inputs or not isinstance(a["role"], str) or a["role"] not in ROLES:
            raise ValueError("成果编号重复或角色无效：" + key)
        _relative(a)
        if "delivered" in a:
            _fields(a["delivered"], ("path", "sha256"))
            _relative(a["delivered"])
        deps[key] = _ids(a.get("depends_on", []), len(artifacts))
        inputs[key] = a
    roles, plan = ROUTES[change]
    targets = {k for k, a in inputs.items() if a["role"] in roles}
    if "targets" in data:
        requested = set(_ids(data["targets"], len(inputs)))
        if not requested or not requested <= targets:
            raise ValueError("变更目标必须存在，且角色与变更类型相符")
        if change != "full-demo":
            targets = requested
    try:
        order = list(TopologicalSorter(deps).static_order())
    except CycleError as exc:
        raise ValueError("成果依赖出现循环，请先区分源文件与派生成果") from exc
    if not inputs.keys() >= set(order):
        raise ValueError("依赖项中有未登记的成果编号")
    root = _base(base)
    checked, results = [], {}
    for key in order:
        a = inputs[key]
        row = {"id": key, "role": a["role"], "depends_on": deps[key][:],
               "working": _observe(root, a, checked)}
        if "delivered" in a:
            row["delivered"] = _observe(root, a["delivered"], checked)
        results[key] = row
    # A large model can take seconds to read. Recheck earlier files before propagating.
    for path, stamp, result in checked:
        try:
            for parent in reversed(path.parents):
                _no_link(parent)
            if _stamp(_no_link(path)) != stamp:
                result.update(status="unstable", actual_sha256=None)
        except OSError:
            result.update(status="unstable", actual_sha256=None)
    reasons = {"missing": "文件缺失，请恢复文件或核对路径", "unreadable": "无法读取，请检查路径和访问权限",
               "invalid": "请提供非空普通文件", "changed": "文件摘要与原记录不同，请复核并另存版次",
               "unstable": "核验期间文件变化，请保存稳定副本后重查"}
    blocks, review_ids, planned_ids, reusable = [], [], [], []
    for key in order:
        row = results[key]
        issues = []
        for field, label in (("working", "工作文件"), ("delivered", "交付文件")):
            if field in row and row[field]["status"] != "match":
                issues.append(label + "：" + reasons[row[field]["status"]])
        if "delivered" in row:
            left, right = row["working"]["actual_sha256"], row["delivered"]["actual_sha256"]
            row["same_bytes"] = (left == right) if left and right else None
            if row["same_bytes"] is False:
                issues.append("工作文件与交付文件内容不同，请分别核对适用版本和回执")
        upstream = [k for k in deps[key] if results[k]["needs_review"]]
        if upstream:
            issues.append("请先复核上游成果：" + "、".join(upstream))
        planned = key in targets or any(results[k]["planned"] for k in deps[key])
        row.update(issues=issues, needs_review=bool(issues), planned=planned,
                   reusable=not planned and not issues)
        if planned:
            planned_ids.append(key)
        if issues:
            review_ids.append(key)
            blocks.append(key + "：" + "；".join(issues))
        if row["reusable"]:
            reusable.append(key)
    return {"ok": not blocks, "revision": revision, "change": change, "plan": list(plan),
            "planned_ids": planned_ids, "review_ids": review_ids, "reusable_ids": reusable,
            "blocks": blocks, "artifacts": list(results.values()),
            "scope": "仅核对清单内文件摘要和声明的依赖。可复用范围不含计划修改项及其下游。原生修改仍需单独确认和读回。",
            "native_writes": False}
