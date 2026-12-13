"""Read-only OBJ face checks. All geometry is measured in declared export axes."""
from __future__ import annotations

import hashlib
import io
import math
import os
import re
from pathlib import Path

from core.revision_review import _base, _fields, _label, _relative
from core.task_jobs import ordinary


SCHEMA = "archjia-mesh-detail/1"
FACTORS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}
MAX_BYTES = 32 * 1024**2
MAX_VERTICES, MAX_CORNERS = 250_000, 480_000
_INDEX = re.compile(r"([+-]?[0-9]{1,10})(?:/(?:[+-]?[0-9]{1,10}|(?:[+-]?[0-9]{1,10})?/[+-]?[0-9]{1,10}))?")
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)
_ISSUES = {
    "degenerate_faces": "退化面，请检查重合顶点、短边及狭长面",
    "duplicate_faces": "重复面，请对照原构件清理重叠面",
    "boundary_edges": "边界边，请确认开口意图和导出对象划分",
    "non_manifold_edges": "多于两个面共用的边，请检查内部隔面或重复面",
    "non_manifold_vertices": "相邻面不连通的顶点，请检查仅点接触的壳体",
    "winding_conflicts": "相邻面绕序冲突边，请检查两侧面朝向",
    "inward_shells": "负有向体积的闭壳，请区分内腔和整体反向",
    "zero_volume_shells": "零体积闭壳，请检查折叠或共面几何",
    "unnamed_objects": "未命名对象，请导出稳定的构件名称",
    "duplicate_names": "重复对象名，请区分不同实例",
}


def _mm(value):
    return type(value) in (int, float) and 0 <= value <= 1e15


def _manifest(data, base):
    _fields(data, ("schema_version", "revision", "source", "mode", "tolerance_mm"),
            ("expected_extent_mm", "require_names"))
    if data["schema_version"] != SCHEMA or data["mode"] not in ("solid", "surface"):
        raise ValueError("清单版本或检查模式不符，请选择 solid 或 surface")
    _label(data["revision"])
    if not _mm(data["tolerance_mm"]) or not isinstance(data.get("require_names", False), bool):
        raise ValueError("请填非负毫米容差及布尔值 require_names")
    if "expected_extent_mm" in data:
        ext = data["expected_extent_mm"]
        if not isinstance(ext, list) or len(ext) != 3 or not all(map(_mm, ext)):
            raise ValueError("预期包围盒尺寸须按导出 X、Y、Z 轴填写三个非负毫米值")
    source = data["source"]
    _fields(source, ("path", "sha256", "unit"))
    if not isinstance(source["unit"], str) or source["unit"] not in FACTORS:
        raise ValueError("OBJ 不自带可靠的比例，请指定导出单位 mm、cm、m、in 或 ft")
    relative = _relative(source)
    if relative.suffix.lower() != ".obj":
        raise ValueError("请选择本地 OBJ 网格导出文件")
    return ordinary(_base(Path(base)) / relative)


def _stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _snapshot(path):
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("请选择非空且不超过 32 MiB 的本地 OBJ，过大时按构件拆分")
    before = _stamp(path.stat())
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
        if before != _stamp(os.fstat(stream.fileno())) or len(raw) != before[2]:
            raise ValueError("读取期间 OBJ 已变化，请稳定保存后重查")
    return raw, before


def _vertex(fields, scale):
    # Wavefront positions optionally carry a weight. Some exporters append RGB(A).
    if len(fields) not in (3, 4, 6, 7) or not all(
            len(t) <= 64 and _NUMBER.fullmatch(t) and math.isfinite(float(t)) for t in fields):
        raise ValueError("顶点坐标格式错误或不是有限数值")
    if len(fields) == 4 and float(fields[3]) != 1:
        raise ValueError("请将带权曲面转为普通多边形网格")
    xyz = tuple(float(t) * scale for t in fields[:3])
    if max(map(abs, xyz)) > 1e15:
        raise ValueError("顶点坐标超出范围，请检查单位与原点")
    return xyz


def _indices(fields, vertex_ids):
    for token in fields:
        match = _INDEX.fullmatch(token)
        if not match:
            raise ValueError("面索引格式有误")
        n = int(match[1])
        if n == 0 or abs(n) > len(vertex_ids):
            raise ValueError("面引用了不存在的顶点")
        yield vertex_ids[n - 1 if n > 0 else n]


def _parse(raw, scale, result):
    """Prefer object boundaries; a material group must not split a named solid."""
    groups = not re.search(rb"(?m)^[ \t]*o(?:\s|$)", raw)
    points, unique, vertex_ids, objects = [], {}, [], []
    name, faces, corners, extras = "", [], 0, 0
    for line, byte_line in enumerate(io.BytesIO(raw), 1):
        if len(byte_line) > 262144 or b"\0" in byte_line:
            raise ValueError(f"OBJ 第 {line} 行过长或有空字符，请重新导出")
        fields = byte_line.decode("utf-8").partition("#")[0].split()
        if not fields:
            continue
        tag, fields = fields[0], fields[1:]
        try:
            if tag == "v":
                if len(vertex_ids) >= MAX_VERTICES:
                    raise ValueError("超过 25 万个顶点，请按构件拆分")
                xyz = _vertex(fields, scale)
                key = unique.setdefault(xyz, len(points))
                if key == len(points):
                    points.append(xyz)
                vertex_ids.append(key)
            elif tag == ("g" if groups else "o"):
                name = " ".join(fields)
                if len(name) > 256 or not name.isprintable():
                    raise ValueError("对象名包含不可显示字符或超过 256 字")
                faces = []
            elif tag == "f":
                corners += len(fields)
                if not 3 <= len(fields) <= 4096 or corners > MAX_CORNERS:
                    raise ValueError("每面需 3 至 4096 个顶点，总面角数限 48 万，请三角化或拆分")
                if not faces:
                    if len(objects) >= 4096:
                        raise ValueError("对象超过 4096 个，请按构件拆分")
                    objects.append((name, faces))
                faces.append((line, tuple(_indices(fields, vertex_ids))))
            elif tag in ("l", "p"):
                extras += 1
            elif tag not in ("mtllib", "usemtl", "vt", "vn", "vp", "s", "g"):
                raise ValueError("含不支持的记录，请导出普通 OBJ 多边形面")
        except ValueError as e:
            raise ValueError(f"OBJ 第 {line} 行，{e}") from e
    if not objects:
        raise ValueError("OBJ 没有可核对的多边形面")
    if extras:
        result["warnings"].append(f"未核对 {extras} 条点或线记录")
    result["metrics"].update(objects=len(objects), vertices=len(vertex_ids), faces=sum(len(f) for _, f in objects),
                             unique_positions=len(points), naming_source="g" if groups else "o")
    return points, objects


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _area_vector(ids, points):
    """Twice the vector area, translated before products for georeferenced meshes."""
    origin = points[ids[0]]
    x = y = z = 0.0
    a, b, c = _sub(points[ids[1]], origin)
    for index in ids[2:]:
        d, e, f = _sub(points[index], origin)
        x += b*f - c*e
        y += c*d - a*f
        z += a*e - b*d
        a, b, c = d, e, f
    return x, y, z


class _Sets:
    """A connected component per shell, or per fan of faces at one vertex."""
    def __init__(self, n):
        self.parents = list(range(n))

    def root(self, n):
        while self.parents[n] != n:
            self.parents[n] = self.parents[self.parents[n]]
            n = self.parents[n]
        return n

    def join(self, a, b):
        self.parents[self.root(a)] = self.root(b)


def _object(points, faces, tol, report):
    valid, seen = [], {}
    for line, ids in faces:
        lengths = [math.dist(points[ids[i-1]], points[v]) for i, v in enumerate(ids)]
        vector = _area_vector(ids, points)
        if len(set(ids)) != len(ids) or min(lengths) <= tol or math.hypot(*vector) <= tol * max(lengths):
            report("degenerate_faces", line)
            continue
        # Canonical cyclic ordering independent of the starting point and winding.
        i = ids.index(min(ids))
        loop = ids[i:] + ids[:i]
        key = loop if loop[1] < loop[-1] else (loop[0],) + loop[:0:-1]
        if key in seen:
            report("duplicate_faces", line, seen[key])
        seen[key] = line
        valid.append((line, ids, vector))
    del seen
    shells = _Sets(len(valid))
    fans = _Sets(sum(len(ids) for _, ids, _ in valid))
    edges = {}
    offset = 0
    for k, (_, ids, _) in enumerate(valid):
        for i, b in enumerate(ids):
            a = ids[i-1]
            left, right = offset + (i-1) % len(ids), offset + i
            direction = a < b
            if not direction:
                a, b, left, right = b, a, right, left
            edge = edges.get((a, b))
            if edge is None:
                edges[a, b] = [k, left, right, direction, 1, None]
            else:
                shells.join(k, edge[0])
                fans.join(left, edge[1])
                fans.join(right, edge[2])
                edge[4] += 1
                if direction == edge[3]:
                    edge[5] = k
        offset += len(ids)

    incomplete = set()
    for k, _, _, _, count, conflict in edges.values():
        if count == 1:
            report("boundary_edges", valid[k][0])
        elif count > 2:
            report("non_manifold_edges", valid[k][0])
        elif conflict is not None:
            report("winding_conflicts", valid[k][0], valid[conflict][0])
        else:
            continue
        incomplete.add(shells.root(k))
    del edges

    heads, pinches, volumes = {}, set(), {}
    offset = 0
    for k, (line, ids, vector) in enumerate(valid):
        for i, vertex in enumerate(ids):
            fan = fans.root(offset + i)
            previous, old_line = heads.setdefault(vertex, (fan, line))
            if fan != previous and vertex not in pinches:
                report("non_manifold_vertices", line, old_line)
                pinches.add(vertex)
        offset += len(ids)
        shell = shells.root(k)
        if shell not in incomplete:
            origin = points[valid[shell][1][0]]
            delta = _sub(points[ids[0]], origin)
            volumes.setdefault(shell, []).append(sum(a*b for a, b in zip(delta, vector)))
    for shell, terms in volumes.items():
        six_volume = math.fsum(terms)
        if six_volume <= 0:
            report("inward_shells" if six_volume < 0 else "zero_volume_shells", valid[shell][0])
    return len(volumes)


def _analyse(data, raw, result):
    m = result["metrics"]
    tol = data["tolerance_mm"]
    points, objects = _parse(raw.removeprefix(b"\xef\xbb\xbf"), FACTORS[data["source"]["unit"]], result)
    m.update({kind: 0 for kind in _ISSUES})
    m["closed_oriented_shells"] = 0
    names, used = {}, set()
    for number, (name, faces) in enumerate(objects, 1):
        def report(kind, line, related=None):
            m[kind] += 1
            if m[kind] <= 5:
                item = {"object": name, "object_index": number, "line": line}
                if related is not None:
                    item["related_line"] = related
                result["samples"].setdefault(kind, []).append(item)

        first = faces[0][0]
        if not name or name.casefold() in ("default", "unnamed"):
            report("unnamed_objects", first)
        elif name.casefold() in names:
            report("duplicate_names", first, names[name.casefold()])
        names[name.casefold()] = first
        used.update(i for _, ids in faces for i in ids)
        m["closed_oriented_shells"] += _object(points, faces, tol, report)

    extent = [max(points[i][axis] for i in used) - min(points[i][axis] for i in used) for axis in range(3)]
    m["extent_mm"] = extent
    m["unused_positions"] = len(points) - len(used)
    if m["unused_positions"]:
        result["warnings"].append(f"包围盒排除了 {m['unused_positions']} 个未被面引用的位置")
    if "expected_extent_mm" in data:
        expected = data["expected_extent_mm"]
        delta = [a - b for a, b in zip(extent, expected)]
        m["delta_mm"] = delta
        for axis, difference, value, goal in zip("XYZ", delta, extent, expected):
            if abs(difference) > tol + max(math.ulp(float(value)), math.ulp(float(goal))):
                result["blocks"].append(f"{axis} 向实测 {value:g} mm，目标 {goal:g} mm，偏差 {difference:+g} mm，请复核导出单位、轴向和选区")
    else:
        result["warnings"].append("未提供包围盒目标尺寸，无法据此核对比例与导出单位")
    advisory = set()
    if not data.get("require_names", False):
        advisory.update(("unnamed_objects", "duplicate_names"))
    if data["mode"] == "surface":
        advisory.update(("boundary_edges", "inward_shells", "zero_volume_shells"))
    for kind, label in _ISSUES.items():
        if m[kind]:
            line = result["samples"][kind][0]["line"]
            result["warnings" if kind in advisory else "blocks"].append(f"{m[kind]} 处{label}，首例在 OBJ 第 {line} 行")


def review(data, base):
    path = _manifest(data, base)
    result = {"schema_version": "archjia-mesh-detail-result/1", "revision": data["revision"],
              "ok": False, "blocks": [], "warnings": [], "metrics": {}, "samples": {},
              "source_sha256": None, "unit": data["source"]["unit"], "mode": data["mode"],
              "tolerance_mm": data["tolerance_mm"], "native_writes": False,
              "scope": "只读 OBJ。按对象以完全相同坐标拼接，检查面绕序和面引用顶点的包围盒。未验证原生实体、自交、跨对象碰撞、材质或渲染法线。"}
    try:
        raw, before = _snapshot(path)
        result["source_sha256"] = hashlib.sha256(raw).hexdigest()
        if result["source_sha256"] != data["source"]["sha256"].lower():
            raise ValueError("OBJ 摘要不符，请确认导出版本并重新核对")
        _analyse(data, raw, result)
        if _stamp(ordinary(path).stat()) != before:
            raise ValueError("核对期间 OBJ 已变更，请重新检查")
    except UnicodeDecodeError:
        result["blocks"].append("OBJ 编码无效，请另存 UTF-8")
    except ValueError as e:
        result["blocks"].append(str(e))
    except OSError:
        result["blocks"].append("OBJ 读取失败，请检查本地文件和权限")
    result["ok"] = not result["blocks"]
    return result
