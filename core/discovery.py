"""Local, read-only progressive tool discovery; no broker import or model calls.

Only static catalogue/reference content is cached. Native observations are fetched
fresh and returned without size-based pruning. Character/token numbers are local
estimates, never a model tokenizer or an API billing claim.
"""
from __future__ import annotations
import copy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import stat

HOSTS = ("sketchup", "rhino", "blender", "revit", "cad")
NAMES = ("archjia_discover_tools", "archjia_describe_tools", "archjia_inspect_host")
_CATALOG_CACHE = {}
_REFERENCE_CACHE = {}
_SECRETS = frozenset(("token", "access_token", "refresh_token", "bridge_token", "authorization", "api_key", "password", "secret"))
_WORDS = {
    "brief": ("brief","项目启动","建筑任务书","功能策划","项目策划","空间需求","新建项目","面积核对","面积分配","房间邻接","流线可达","自定义项目"),
    "sheetdetail": ("图纸精查","制图精度","标注复核","标注精查","字高复核","dxf检查","DXF质检"),
    "meshdetail": ("模型精查","模型精度","网格质检","网格检查","拓扑复核","网格拓扑","OBJ检查","obj复核"),
    "prototype": ("prototype","精细建模","节点样板","节点建模","构造深化","构件样板"),
    "drawset": ("图纸深化","成套制图","多比例","详图索引","精细制图","成套出图"),
    "programflow": ("功能流线","流线分析","房间邻接","功能分区","人流物流","流线可达"),
    "revision": ("revision", "变更影响", "版本核对", "仅改汇报", "只改汇报", "只改ppt", "只改PPT", "工作版", "同名不同版", "交付版本"),
    "deck": ("deck", "图片页码", "效果图计数", "效果图数量", "效果图验收", "汇报验收", "图片清点", "转码复核"),
    "dimension": ("dimension", "尺寸对账", "尺寸对比", "尺寸核对", "跨软件尺寸", "净宽复核", "尺寸复核"),
    "canvas": ("canvas", "设计画布", "图片画布", "截图改图", "图片编辑", "区域改图", "无限画布"),
    "workbench": ("workbench", "局部编辑", "局部修改", "三维工作台", "冻结选区", "选区预览"),
    "photoshop": ("photoshop", "ps", "分层后期", "效果图后期"),
    "illustrator": ("illustrator", "AI矢量", "矢量分析图"),
    "indesign": ("indesign", "ID排版", "出版排版"),
    "graphics": ("graphics", "adobe", "展板", "图册", "设计图纸"),
    "coordinate": ("coordinate", "coordination", "数据链", "坐标", "原点", "单位一致", "联动一致性"),
    "paper": ("paper", "paperspace", "视口", "纸空间", "出图比例", "打印比例"),
    "issue": ("issue", "问题单", "复查", "闭环", "问题清单"),
    "presentation": ("presentation", "ppt", "pptx", "powerpoint", "汇报", "演示", "讲稿", "答辩", "幻灯片", "排版美化"),
    "visuals": ("visuals", "lighting", "布光", "渲染检查"),
    "handoff": ("handoff", "d5", "交接"),
    "polygon": ("polygon", "多边形", "异形", "净尺寸", "净面积", "邻接"),
    "furniture": ("furniture", "家具", "通行", "搬运", "门净宽"),
    "sketchup": ("sketchup", "草图大师", "草图", "su"),
    "rhino": ("rhino", "犀牛"), "blender": ("blender",), "revit": ("revit",),
    "cad": ("autocad", "cad", "dwg"),
    "capture": ("capture", "screenshot", "截图", "拍图", "视图输出"),
    "export": ("export", "导出", "输出文件"), "create": ("create", "创建", "建模", "新增"),
    "transform": ("transform", "move", "移动", "旋转", "缩放"),
    "material": ("material", "材质", "颜色", "上色"), "delete": ("delete", "删除"),
    "boolean": ("boolean", "布尔", "相交", "并集", "差集"),
    "profile": ("profile", "fillet", "chamfer", "圆角", "倒角"),
    "layout": ("layout", "户型", "房间", "空间布局"), "shell": ("shell", "壳体", "墙体", "洞口"),
    "sync": ("sync", "synchronize", "同步", "回读"), "preview": ("preview", "预览"),
    "status": ("status", "diagnose", "check", "状态", "连接", "连上", "检测", "查看", "检查环境"),
    "selection": ("selection", "选中", "选择集"),
    "scene": ("scene", "场景", "文档"), "document": ("document", "文档"),
    "context": ("context", "上下文"),
    "plan": ("plan", "floorplan", "平面", "图纸", "出图"),
    "architecture": ("architecture", "architectural", "建筑审查", "建筑校验"),
    "building": ("building", "建筑模型", "建筑校验"),
    "review": ("review", "审查", "审图"), "compare": ("compare", "对比", "比较"),
    "requirements": ("requirements", "需求", "任务书"),
    "validate": ("validate", "校验", "核验"), "convert": ("convert", "迁移", "转换"),
    "dxf": ("dxf",), "ids": ("ids", "信息要求"),
    "render": ("render", "rendering", "comfy", "效果图", "渲染"),
    "ifc": ("ifc", "openbim", "bim检查"), "honeybee": ("honeybee", "能耗", "日照", "热工"),
    "pascal": ("pascal", "室内场景"), "speckle": ("speckle", "版本对比"),
}
_STOP = frozenset(("archjia", "the", "my", "please", "help", "tool", "tools", "a", "an", "to", "in", "for", "with"))
_ROUTES = (
    (("programflow",), ("skills/archjia-program-flow/SKILL.md",)),
    (("brief","programflow"), ("skills/archjia-project-brief/SKILL.md","docs/project-workflow.md")),
    (("prototype","meshdetail"), ("skills/archjia-detail-prototype/SKILL.md","skills/archjia-mesh-detail/SKILL.md")),
    (("drawset","sheetdetail"), ("skills/archjia-drawing-set/SKILL.md","skills/archjia-sheet-detail/SKILL.md")),
    (("revision",), ("skills/archjia-revision-review/SKILL.md", "docs/delivery-review.md")),
    (("deck",), ("skills/archjia-deck-review/SKILL.md", "docs/delivery-review.md")),
    (("dimension",), ("skills/archjia-dimension-review/SKILL.md", "docs/delivery-review.md")),
    (("canvas",), ("skills/archjia-design-canvas/SKILL.md", "docs/design-canvas.md")),
    (("workbench",), ("skills/archjia-local-workbench/SKILL.md", "docs/local-workbench.md")),
    (("graphics",), ("docs/graphics-reporting-workflow.md",)),
    (("photoshop",), ("skills/archjia-photoshop-design/SKILL.md",)),
    (("illustrator",), ("skills/archjia-illustrator-diagrams/SKILL.md",)),
    (("indesign",), ("skills/archjia-indesign-publication/SKILL.md",)),
    (("coordinate",), ("skills/archjia-spatial-coordination/SKILL.md", "docs/coordination-workflow.md")),
    (("paper",), ("skills/archjia-cad-paper-layout/SKILL.md",)),
    (("issue",), ("skills/archjia-openbim-issues/SKILL.md",)),
    (("presentation",), ("skills/archjia-design-reporting/SKILL.md", "skills/archjia-presentation/SKILL.md", "docs/architecture-presentation.md")),
    (("handoff",), ("skills/archjia-d5-handoff/SKILL.md",)),
    (("visuals",), ("skills/archjia-blender-visuals/SKILL.md", "skills/archjia-render/SKILL.md")),
    (("polygon", "furniture"), ("docs/architecture-tasks.md", "skills/archjia-parametric/SKILL.md")),
    (("capture", "render"), ("skills/archjia-render/SKILL.md", "docs/native-edit.md")),
    (("layout", "shell"), ("skills/archjia/references/current-workflows.md", "docs/layout.md", "docs/layout-shell.md")),
    (("sync",), ("skills/archjia-parametric/SKILL.md", "docs/model-sync.md")),
    (("boolean", "profile", "create", "transform", "material", "delete", "selection"), ("skills/archjia-native-edit/SKILL.md", "docs/native-edit.md")),
    (("plan",), ("skills/archjia-plan-understanding/SKILL.md", "docs/native-plan-contract.md")),
    (("status",), ("skills/archjia-environment/SKILL.md", "skills/archjia/references/native-bridges.md")),
    (("architecture",), ("skills/archjia/references/architectural-review.md",)),
    (("ifc", "honeybee", "speckle"), ("skills/archjia-openbim-review/SKILL.md", "docs/backends.md")),
    (("pascal",), ("skills/pascal-3d/SKILL.md", "skills/archjia/references/pascal-local.md")),
)


class DiscoveryError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def _integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise DiscoveryError("INVALID_ARGUMENT", name + " must be an integer from " + str(minimum) + " to " + str(maximum))
    return value


def _host(value, allow_any=False):
    if value is None or value == "any":
        if allow_any:return None
    if value not in HOSTS:raise DiscoveryError("INVALID_HOST", "Use one named host: " + ", ".join(HOSTS))
    return value


def _terms(query):
    if not isinstance(query, str) or len(query) > 1000:raise DiscoveryError("INVALID_QUERY", "query must be a string up to 1000 characters")
    lower = query.casefold()
    terms = {part for part in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", lower) if part not in _STOP}
    for canonical, aliases in _WORDS.items():
        for alias in aliases:
            if (re.search(r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])", lower) if alias.isascii() else alias in lower):
                terms.add(canonical)
                break
    return terms


def _catalog(catalog):
    if not isinstance(catalog, (list, tuple)):raise DiscoveryError("INVALID_CATALOG", "A catalogue list is required")
    signature = hashlib.sha256(_json(catalog).encode("utf-8")).hexdigest()
    if signature in _CATALOG_CACHE:return _CATALOG_CACHE[signature], signature, True
    entries = []
    names = set()
    for tool in catalog:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or not isinstance(tool.get("inputSchema"), dict):
            raise DiscoveryError("INVALID_CATALOG", "Every tool needs a name and inputSchema")
        name = tool["name"]
        if name in names:raise DiscoveryError("INVALID_CATALOG", "Duplicate tool name: " + name)
        names.add(name)
        description = str(tool.get("description", tool.get("title", name)))
        name_text = name.casefold().replace("_", " ")
        search_text = (name_text + " " + description).casefold()
        hosts = {host for host in HOSTS if host in search_text}
        if name.startswith("archjia_model_sync_") or name in ("archjia_capture_view", "archjia_sketchup_boolean", "archjia_sketchup_create_profile_box"):
            hosts.add("sketchup")
        brief = re.sub(r"\s+", " ", description).strip()
        if len(brief) > 160:brief = brief[:157].rstrip() + "..."
        entries.append({"name": name, "description": brief, "name_text": name_text,
                        "search_text": search_text, "hosts": hosts, "tool": copy.deepcopy(tool)})
    if len(_CATALOG_CACHE) >= 8:_CATALOG_CACHE.clear()
    _CATALOG_CACHE[signature] = entries
    return entries, signature, False


def tools():
    def tool(name, description, properties, required=()):
        return {"name": name, "description": description,
                "inputSchema": {"type": "object", "additionalProperties": False, "properties": properties, "required": list(required)},
                "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
    return [
        tool(NAMES[0], "Find ArchJIA tool names and short descriptions locally. Optional bounded static reference context; never executes a model operation.", {
            "query": {"type": "string", "maxLength": 1000}, "host": {"type": "string", "enum": ["any", *HOSTS]},
            "limit": {"type": "integer", "minimum": 1, "maximum": 25, "default": 6},
            "offset": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0},
            "context_budget_chars": {"type": "integer", "minimum": 0, "maximum": 32000, "default": 0},
        }, ("query",)),
        tool(NAMES[1], "Read exact schemas for selected complete ArchJIA tool names. Schemas are returned whole or a budget error; execution is separate.", {
            "names": {"type": "array", "items": {"type": "string", "pattern": "^archjia_[a-z0-9_]+$"}, "minItems": 1, "maxItems": 12, "uniqueItems": True},
            "max_chars": {"type": "integer", "minimum": 1024, "maximum": 524288, "default": 65536},
        }, ("names",)),
        tool(NAMES[2], "Read a fresh authenticated handshake and document identity for one host only. Never uses cached live state or truncates native diagnostics and IDs.", {
            "host": {"type": "string", "enum": list(HOSTS)},
        }, ("host",)),
    ]


def discover(catalog, query="", host=None, limit=6, offset=0, context_budget_chars=0, root=None):
    terms = _terms(query)
    host = _host(host, True)
    query_hosts = terms.intersection(HOSTS)
    inferred = host is None and len(query_hosts) == 1
    if inferred:host = next(iter(query_hosts))
    _integer(limit, "limit", 1, 25);_integer(offset, "offset", 0, 10000)
    _integer(context_budget_chars, "context_budget_chars", 0, 32000)
    if 0 < context_budget_chars < 1024:raise DiscoveryError("INVALID_BUDGET", "Context budget must be zero or at least 1024 characters")
    entries, signature, cached = _catalog(catalog)
    scored = []
    task_terms = terms - set(HOSTS)
    for entry in entries:
        if host and entry["hosts"] and host not in entry["hosts"]:continue
        routed = (entry["name"] == "archjia_project_brief" and terms.intersection(("brief","programflow"))
                  or entry["name"] == "archjia_sheet_detail" and terms.intersection(("sheetdetail","drawset"))
                  or entry["name"] == "archjia_mesh_detail" and terms.intersection(("meshdetail","prototype")))
        if not routed and task_terms and not any(term in entry["search_text"] for term in task_terms):continue
        score = sum(12 if term in entry["name_text"].split() else 4 if term in entry["search_text"] else 0 for term in terms)
        if terms and score == 0 and not routed:continue
        # Match task words before a host-only match when queries mix both.
        score += sum(20 for term in task_terms if term in entry["name_text"].split())
        # Prefer an explicit delivery intent over generic host, deck or drawing words.
        if any(entry["name"] == "archjia_" + kind + "_review"
               for kind in terms.intersection(("revision", "deck", "dimension"))):
            score += 80
        if routed:
            score += 90
        scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
    rows = [{"name": entry["name"], "description": entry["description"]} for _, entry in scored[offset:offset+limit]]
    result = {"ok": True, "query": query, "host": host or "any", "host_inferred_from_query": inferred, "results": rows,
              "total_matches": len(scored), "next_offset": offset + len(rows) if offset+len(rows)<len(scored) else None,
              "catalog_sha256": signature, "static_index_cache_hit": cached, "executes_model_operations": False}
    if context_budget_chars:
        if root is None:raise DiscoveryError("PROJECT_REQUIRED", "Reference context needs the project root")
        result["context"] = context_pack(root, query, host, context_budget_chars)
    return result


def describe(catalog, names, max_chars=65536):
    _integer(max_chars, "max_chars", 1024, 524288)
    if not isinstance(names, list) or not 1 <= len(names) <= 12 or any(not isinstance(name,str) for name in names) or len(set(names)) != len(names):
        raise DiscoveryError("INVALID_NAMES", "Select one to twelve unique complete tool names")
    entries, signature, cached = _catalog(catalog)
    lookup = {entry["name"]: entry["tool"] for entry in entries}
    missing = [name for name in names if name not in lookup]
    if missing:return {"ok": False, "code": "UNKNOWN_TOOL", "missing_names": missing, "tools": []}
    result = {"ok": True, "tools": [copy.deepcopy(lookup[name]) for name in names], "catalog_sha256": signature,
              "schemas_complete": True, "executes_model_operations": False}
    required = len(_json(result))
    if required > max_chars:return {"ok": False, "code": "SCHEMA_BUDGET_EXCEEDED", "required_chars": required, "max_chars": max_chars,
        "requested_names": names, "message": "Request fewer tool schemas or a larger budget; no schema was truncated."}
    return result


def _redact(value):
    if isinstance(value, dict):return {key: "[redacted]" if str(key).casefold() in _SECRETS else _redact(item) for key,item in value.items()}
    if isinstance(value, list):return [_redact(item) for item in value]
    return value


def _unwrap(reply):
    if not isinstance(reply, dict):raise DiscoveryError("HOST_REPLY_INVALID", "Native response must be an object")
    if reply.get("ok") is False:raise DiscoveryError("HOST_ERROR", _json(_redact(reply.get("error", reply))))
    value = reply.get("result", reply)
    if not isinstance(value, dict):raise DiscoveryError("HOST_REPLY_INVALID", "Native response must contain document metadata")
    return value


def inspect_host(host, native_call):
    host = _host(host)
    if not callable(native_call):raise DiscoveryError("NATIVE_CLIENT_REQUIRED", "A native read callback is required")
    result = {"ok": True, "host": host, "observed_at": datetime.now(timezone.utc).isoformat(), "cached": False,
              "connected": False, "document_read_verified": False, "modeling_ready": False,
              "read_scope": ["bridge_status", "get_document_info"]}
    try:
        bridge_reply = native_call(host, "bridge_status", {})
        result["bridge"] = _redact(copy.deepcopy(bridge_reply))
        bridge = _unwrap(bridge_reply)
        document_reply = native_call(host, "get_document_info", {})
        result["document"] = _redact(copy.deepcopy(document_reply))
        document = _unwrap(document_reply)
        pid, key = document.get("process_id"), document.get("document_key")
        if type(pid) is not int or pid <= 0 or not isinstance(key,str) or re.fullmatch(r"[0-9a-fA-F]{64}",key) is None:
            raise DiscoveryError("DOCUMENT_IDENTITY_MISSING", "Readback lacks process/document identity")
        if "process_id" in bridge and bridge["process_id"] != pid:
            raise DiscoveryError("DOCUMENT_CHANGED", "Handshake and document read refer to different processes")
        ready = document.get("mutation_ready") is True
        if host == "sketchup" and "mutation_ready" not in document:
            ready = type(document.get("active_edit_path_count")) is int and document["active_edit_path_count"] == 0 and document.get("geometry_export_ready") is True
        if host == "sketchup" and document.get("active_edit_path_count") not in (None,0):ready=False
        result.update(connected=True, document_read_verified=True, modeling_ready=ready)
    except Exception as error:
        result.update(ok=False, error={"code": getattr(error,"code","HOST_UNAVAILABLE"), "message":str(error)})
    return result


def _reference(root, relative):
    candidate = root
    for part in Path(relative).parts:
        candidate = candidate / part
        info = candidate.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400):
            raise DiscoveryError("REFERENCE_LINK", "Reference links are not traversed: " + relative)
    path = candidate.resolve(strict=True)
    try:path.relative_to(root)
    except ValueError as exc:raise DiscoveryError("REFERENCE_ESCAPE", "Reference resolves outside the project: " + relative) from exc
    if not path.is_file() or path.stat().st_size > 262144:raise DiscoveryError("REFERENCE_UNAVAILABLE", "Reference is not a bounded text file: " + relative)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    cache_key = (str(path), digest)
    if cache_key not in _REFERENCE_CACHE:
        if len(_REFERENCE_CACHE) >= 64:_REFERENCE_CACHE.clear()
        _REFERENCE_CACHE[cache_key] = raw.decode("utf-8-sig")
    return str(path), digest, _REFERENCE_CACHE[cache_key]


def context_pack(root, query, host=None, budget_chars=6000):
    terms = _terms(query);host = _host(host,True);_integer(budget_chars,"budget_chars",1024,32000)
    query_hosts = terms.intersection(HOSTS)
    if host is None and len(query_hosts) == 1:host = next(iter(query_hosts))
    root = Path(root).resolve(strict=True)
    paths = ["skills/archjia/SKILL.md"]
    for triggers, references in _ROUTES:
        if terms.intersection(triggers):paths.extend(references)
    if host:paths.append("skills/archjia/references/native-bridges.md")
    paths = list(dict.fromkeys(paths))[:7]
    result = {"kind":"static_reference_context", "query":query, "host":host or "any", "budget_chars":budget_chars,
              "sources":[], "omitted_source_count":0, "errors":[], "excerpts_only":True,
              "fresh_host_observation_included":False,
              "essential_contract":"Inspect the intended live document. Keep native IDs, errors, warnings and uncertain outcomes intact. Confirm actual writes, bind PID/document, review script SHA-256, and never replay uncertain writes. Read the relevant full skill before executing.",
              "cache_scope":"Static catalogue and allowlisted document bytes by SHA-256 only; no credentials or live observations."}
    minimum_rows = []
    texts = []
    for relative in paths:
        try:
            path,digest,text = _reference(root,relative)
            minimum_rows.append({"path":path,"sha256":digest,"excerpt":"","full_text_included":False})
            texts.append(text)
        except Exception as error:
            result["errors"].append({"path":relative,"code":getattr(error,"code","REFERENCE_UNAVAILABLE"),"message":str(error)})
    for index,row in enumerate(minimum_rows):
        candidate = copy.deepcopy(result);candidate["sources"].append(row)
        if len(_json(candidate))+120 > budget_chars:
            result["omitted_source_count"] += 1
            continue
        result["sources"].append(row)
        # Allocate excerpts after source pointers, so earlier long documents cannot hide the other sources.
    per_source = max(0,(budget_chars - len(_json(result)) - 140)//max(len(result["sources"]),1))
    text_by_path = {row["path"]:text for row,text in zip(minimum_rows,texts)}
    for row in result["sources"]:
        text = text_by_path[row["path"]]
        excerpt = text[:per_source]
        row["excerpt"] = excerpt
        row["full_text_included"] = len(excerpt)==len(text)
    # JSON escaping can cost more than raw excerpt characters. Trim excerpts, never diagnostics or contracts.
    while len(_json(result)) + 100 > budget_chars and any(row["excerpt"] for row in result["sources"]):
        row = max(result["sources"],key=lambda value:len(value["excerpt"]))
        row["excerpt"] = row["excerpt"][:-max(1,(len(_json(result))+100-budget_chars)//2)]
        row["full_text_included"] = False
    result["budget_exceeded_for_diagnostics"] = len(_json(result))+100 > budget_chars
    result["estimated_tokens_utf8_div4"] = math.ceil(len(_json(result).encode("utf-8"))/4)
    return result


def measure(catalog, query="sketchup screenshot", host="sketchup", names=None):
    search = discover(catalog,query,host)
    selected = names or [row["name"] for row in search["results"][:1]]
    exact = describe(catalog,selected) if selected else {"ok":False,"code":"NO_MATCHES"}
    def size(value):
        raw = _json(value).encode("utf-8")
        return {"utf8_bytes":len(raw), "characters":len(raw.decode("utf-8")), "estimated_tokens_utf8_div4":math.ceil(len(raw)/4)}
    full = size({"tools":catalog});compact = size(search);described = size(exact)
    _, signature, _ = _catalog(catalog)
    result = {"ok":True, "query":query, "catalogue":full, "catalogue_tool_count":len(catalog), "catalog_sha256":signature,
            "compact_discovery":compact, "selected_schemas":described,
            "discovered_names":[row["name"] for row in search["results"]], "selected_names":selected,
            "compact_discovery_byte_reduction_percent":round(100*(1-compact["utf8_bytes"]/full["utf8_bytes"]),2),
            "discovery_plus_selected_byte_reduction_percent":round(100*(1-(compact["utf8_bytes"]+described["utf8_bytes"])/full["utf8_bytes"]),2),
            "measurement":"UTF-8 bytes of compact JSON; tokens=ceil(bytes/4) is a rough estimate, not an actual tokenizer or API cost saving.",
            "live_results_compressed":False}
    gateway_names = {*NAMES,"archjia_execute_tool"}
    gateway_tools = [tool for tool in catalog if tool["name"] in gateway_names]
    if len(gateway_tools)==4:
        gateway = size({"tools":gateway_tools})
        combined = gateway["utf8_bytes"]+compact["utf8_bytes"]+described["utf8_bytes"]
        result["four_gateway_profile"] = {"available":True,"tool_schema_overhead":gateway,
            "profile_plus_one_discovery_and_selected_schemas_utf8_bytes":combined,
            "profile_plus_one_discovery_and_selected_schemas_byte_reduction_percent":round(100*(1-combined/full["utf8_bytes"]),2),
            "scope":"Initial four gateway schemas plus one search result and selected schemas; target arguments, round-trip framing and native outputs are excluded."}
    else:result["four_gateway_profile"]={"available":False,"reason":"The supplied catalogue does not contain all four gateway definitions."}
    return result


def call(name, params, context):
    if name==NAMES[0]:return discover(context["catalog"],root=context.get("root"),**params)
    if name==NAMES[1]:return describe(context["catalog"],**params)
    if name==NAMES[2]:return inspect_host(params["host"],context.get("native_call"))
    raise DiscoveryError("UNKNOWN_TOOL","Unknown discovery tool")
