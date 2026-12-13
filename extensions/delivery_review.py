"""Read-only JSON delivery checks shared by MCP and the offline launcher."""
import json
from pathlib import Path
from core import revision_review, deck_review, dimension_review, project_brief, sheet_detail, mesh_detail

TOOLS = {
    "archjia_project_brief": (project_brief, "建筑任务书、项目启动、面积分配、房间邻接和流线可达。根据当前用途组织目标软件与复核内容。"),
    "archjia_sheet_detail": (sheet_detail, "CAD 制图精度、图纸精查。核对 DXF 模型空间直接标注、字高、图层、倍率与关键尺寸。"),
    "archjia_mesh_detail": (mesh_detail, "SketchUp、Rhino、Revit、Blender 模型精查。核对 OBJ 实体或开放曲面的网格拓扑、面方向与尺寸。"),
    "archjia_revision_review": (revision_review, "变更影响、版本核对、仅改汇报、局部改模或完整演示。对比工作件和交付件摘要，追踪依赖。"),
    "archjia_dimension_review": (dimension_review, "尺寸对账、跨软件尺寸、净宽复核。按楼层与构件核对 CAD、SketchUp、Rhino、Blender、Revit 的已登记实测数据。"),
    "archjia_deck_review": (deck_review, "汇报验收、效果图计数、PPTX 图片页码。校验可见页的图片引用、转码复核记录和空间覆盖。"),
}


def tools():
    return [{"name": name, "description": desc + " 只读本地清单，不连接应用。",
             "inputSchema": {"type": "object", "additionalProperties": False,
                             "properties": {"manifest_path": {"type": "string", "minLength": 1,
                                             "maxLength": 4096, "description": "本机 JSON 清单绝对路径"}},
                             "required": ["manifest_path"]},
             "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
            for name, (_, desc) in TOOLS.items()]


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("JSON 内有重复字段，请检查清单")
    return result


def _reject(_):
    raise ValueError("请使用有限数值")


def check(path, name=None):
    if not isinstance(path, str) or not Path(path).is_absolute() or Path(path).suffix.lower() != ".json":
        raise ValueError("请提供本机 JSON 清单的绝对路径")
    path = deck_review._local(path)
    if not path.is_file():
        raise ValueError("未找到本机清单文件")
    with path.open("rb") as stream:
        raw = stream.read(2 * 1024**2 + 1)
    if len(raw) > 2 * 1024**2:
        raise ValueError("清单超过 2 MiB，请按任务拆分")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_reject)
    if isinstance(data, dict):
        for tool, (module, _) in TOOLS.items():
            if data.get("schema_version") == module.SCHEMA and name in (None, tool):
                return dict(module.review(data, path.parent), tool=tool, native_writes=False)
    raise ValueError("请核对清单与工具类型，参见 docs/project-workflow.md 和 docs/delivery-review.md")


def failure(exc):
    msg = str(exc) if type(exc) is ValueError else "请检查文件、路径、编码或清单结构（" + type(exc).__name__ + "）"
    return {"ok": False, "code": "INVALID_REVIEW", "blocks": [msg], "native_writes": False}


def call(name, params, context):
    try:
        if name not in TOOLS or not isinstance(params, dict) or set(params) != {"manifest_path"}:
            raise ValueError("仅接受 manifest_path")
        return check(params["manifest_path"], name)
    except (ValueError, TypeError, OSError, OverflowError, RecursionError, KeyError) as exc:
        return failure(exc)
