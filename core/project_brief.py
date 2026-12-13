"""Project-scoped programming and connectivity, independent of all host sessions."""
from collections import deque
from decimal import Decimal
from core.deck_review import _fields, _label

SCHEMA = "archjia-project-brief/1"
TARGETS = {
    "cad": ("archjia-drawing-set", "确认图幅、比例、图层和出图要求。先完成一张含真实尺寸的样板图，核对其余图号及索引。"),
    "sketchup": ("archjia-sketchup-component-qa", "用有名称的组和组件制作代表性节点，验证实例范围、真实截面和原生文件。"),
    "rhino": ("archjia-rhino-solid-review", "记录建模单位、公差与对象编号，分别检验实体闭合及有意开放的曲面。"),
    "revit": ("archjia-revit-level-review", "核对标高、轴网、族类型与实例约束，再复查明细表及视图。"),
    "blender": ("archjia-blender-mesh-detail", "核实场景单位和变换，分别检查修改器求值后边界、倒角与法向。"),
    "d5": ("archjia-d5-handoff", "确认实际模型来源、接收状态和材质变化，保留接收证据。"),
    "adobe": ("archjia-indesign-publication", "按任务选 PS 分层、Illustrator 矢量或 InDesign 图册。核对图幅、链接与导出。"),
    "presentation": ("archjia-design-reporting", "按本项目功能、约束与方案选择编排汇报。核对图纸版本、图片页码和放映。"),
}


def _items(value, label, minimum=1, maximum=500):
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise ValueError(f"{label} 请提供 {minimum} 至 {maximum} 项")
    return value


def _names(values, label, limit):
    names = [_label(x, label) for x in _items(values, label, maximum=limit)]
    if len(set(names)) != len(names):
        raise ValueError(label + " 的编号或名称重复")
    return names


def _area(value, allow_zero=False):
    if type(value) not in (int, float) or not 0 <= value <= 10**9 or not (allow_zero or value):
        raise ValueError("面积请填有效平方米数，只有预留面积可以为零")
    dec = Decimal(str(value))
    if dec.as_tuple().exponent < -6:
        raise ValueError("面积最多保留六位小数")
    return dec


def _pairs(data, field, spaces):
    result = set()
    for pair in _items(data[field], field, 0, 5000):
        a, b = _names(_items(pair, field, 2, 2), field, 2)
        key = tuple(sorted((a, b)))
        if a not in spaces or b not in spaces or key in result:
            raise ValueError(field + " 引用了未登记空间或重复连接 " + " / ".join(key))
        result.add(key)
    return result


def review(data, base):
    _fields(data, ("schema_version", "project_id", "revision", "uses", "stage", "levels",
                   "spaces", "entries", "links", "together", "apart", "targets"))
    if data["schema_version"] != SCHEMA:
        raise ValueError("请核对任务书格式")
    project, rev, stage = (_label(data[k], k) for k in ("project_id", "revision", "stage"))
    uses = _names(data["uses"], "功能类型", 64)
    targets = _names(data["targets"], "目标输出", len(TARGETS))
    if not set(targets) <= TARGETS.keys():
        raise ValueError("请从支持的目标中选择 " + "、".join(TARGETS))
    levels, spaces, graph = {}, {}, {}
    blocks, warnings, analysis = [], [], []
    for row in _items(data["levels"], "楼层或分区"):
        _fields(row, ("id", "budget_m2", "reserve_m2"))
        key = _label(row["id"], "楼层或分区编号")
        if key in levels:
            raise ValueError("楼层或分区重复 " + key)
        levels[key] = [_area(row["budget_m2"]), _area(row["reserve_m2"], True), Decimal(0), 0]
    for row in _items(data["spaces"], "空间", maximum=2000):
        _fields(row, ("id", "name", "level", "count", "area_m2"))
        key = _label(row["id"], "空间编号")
        level = _label(row["level"], "楼层或分区编号")
        _label(row["name"], "空间名称")
        count = row["count"]
        if key in spaces or level not in levels or type(count) is not int or not 1 <= count <= 100000:
            raise ValueError(key + " 请核对编号唯一性、楼层归属及正整数数量")
        spaces[key], graph[key] = row, set()
        levels[level][2] += count * _area(row["area_m2"])
        levels[level][3] += count
    for name, (budget, reserve, net, n) in levels.items():
        free = budget - reserve - net
        analysis.append({"level": name, "count": n, "budget_m2": float(budget),
                         "reserve_m2": float(reserve), "program_m2": float(net), "remaining_m2": float(free)})
        if free < 0:
            blocks.append(f"{name} 超出约定面积 {float(-free)} ㎡，请调整空间数量、面积或预算")
        if not n:
            warnings.append(name + " 尚未分配空间，请确认保留范围")
    entries = _names(data["entries"], "入口", len(spaces))
    if not set(entries) <= spaces.keys():
        raise ValueError("入口须指向已登记空间")
    links, together, apart = (_pairs(data, k, spaces) for k in ("links", "together", "apart"))
    for pairs, message in ((together & apart, "直接相连的约束互相冲突"), (together-links, "缺少要求的直接连接"),
                           (apart & links, "存在禁止的直接连接")):
        for a, b in sorted(pairs):
            blocks.append(f"{message}　{a} / {b}")
    vertical = []
    for a, b in sorted(links):
        graph[a].add(b)
        graph[b].add(a)
        if spaces[a]["level"] != spaces[b]["level"]:
            vertical.append([a, b])
    if vertical:
        warnings.append("跨层或跨区关系需在平面、剖面中核对实际连接方式和高差")
    queue = deque(entries)
    parent = dict.fromkeys(entries)
    while queue:
        current = queue.popleft()
        for other in sorted(graph[current]):
            if other not in parent:
                parent[other] = current
                queue.append(other)
    unreachable = sorted(set(spaces) - parent.keys())
    if unreachable:
        blocks.append("按登记的连接无法从入口到达 " + "、".join(unreachable))
    if "d5" in targets and not set(targets).intersection(("sketchup", "rhino", "revit", "blender")):
        warnings.append("单独检查 D5 时须指明已有的源模型和同步方式")
    hosts = [{"target": k, "skill": skill, "check": check}
             for k, (skill, check) in TARGETS.items() if k in targets]
    totals = {k: float(sum(row[i] for row in levels.values()))
              for i, k in enumerate(("budget_m2", "reserve_m2", "program_m2"))}
    totals["remaining_m2"] = float(sum(v[0]-v[1]-v[2] for v in levels.values()))
    return {"schema_version": "archjia-project-brief-result/1", "ok": not blocks, "passed": not blocks,
            "project_id": project, "revision": rev, "uses": uses, "stage": stage,
            "blocks": blocks, "warnings": warnings, "levels": analysis, "totals": totals,
            "unreachable": unreachable, "entry_predecessors": parent, "cross_level_links": vertical,
            "plan": ["先处理阻断项并重新核对任务书"] if blocks else [row["check"] for row in hosts],
            "routes": hosts, "native_writes": False, "geometry_checked": False,
            "scope": "仅核对约定面积、空间组和无向连接关系。组内各间、真实几何、无障碍、疏散、法定面积及合规性需另验。"}
