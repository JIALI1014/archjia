"""Read-only model-space DXF checks. ezdxf runs only in the bundled child."""
from __future__ import annotations

from collections import Counter
import hashlib
import io
import json
import math
import os
from pathlib import Path
import subprocess
import sys


SCHEMA = "archjia-sheet-detail/1"
ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "runtime" / "interop-site"
PYTHON = ROOT / "runtime" / "python" / "python.exe"
LIMIT = 32 * 1024**2
UNITS = {"mm": (4, 1), "cm": (5, 10), "m": (6, 1000), "in": (1, 25.4), "ft": (2, 304.8)}


def _number(n, label, lower=0):
    if type(n) not in (int, float) or not lower <= n <= 1e12:
        raise ValueError(label + " 需填写范围内的有限数字")
    return n


def _validate(data, base):
    from core.deck_review import _fields, _source, _label, _local
    _fields(data, ("schema_version", "revision", "drawing", "unit", "scale", "min_text_mm", "min_dimensions"),
            ("required_layers", "expected_mm", "tolerance_mm", "expected_dimlfac"))
    _fields(data["drawing"], ("path", "sha256"))
    _label(data["revision"], "revision")
    if data["schema_version"] != SCHEMA or data["unit"] not in tuple(UNITS):
        raise ValueError("清单版本应为 " + SCHEMA + "，模型单位可用 mm、cm、m、in、ft")
    if type(data["min_dimensions"]) is not int or not 0 <= data["min_dimensions"] <= 250000:
        raise ValueError("min_dimensions 需为 0 至 250000 的整数")
    _number(data["scale"], "scale", 1e-6)
    _number(data["min_text_mm"], "min_text_mm")
    _number(data.get("tolerance_mm", 0.01), "tolerance_mm")
    _number(data.get("expected_dimlfac", 1), "expected_dimlfac", 1e-12)
    targets, layers = data.get("expected_mm", []), data.get("required_layers", [])
    if any(not isinstance(seq, list) or len(seq) > 500 for seq in (targets, layers)):
        raise ValueError("required_layers 与 expected_mm 应为不超过 500 项的数组")
    for n in targets:
        _number(n, "expected_mm", 1e-9)
    if len({_label(n, "图层名").casefold() for n in layers}) != len(layers):
        raise ValueError("请勿重复指定图层")
    return _source(data["drawing"], _local(Path(base).absolute()), (".dxf",))


def _result(data):
    return {"schema_version": "archjia-sheet-detail-result/1", "revision": data["revision"],
            "ok": False, "passed": False, "blocks": [], "warnings": [], "metrics": {},
            "drawing_sha256": data["drawing"]["sha256"].lower(), "plot_verified": False,
            "scope": "仅检查 DXF 模型空间直接对象。纸面字高按清单比例估算。块内图元、视口、字体替换、文字碰撞、标注关联性和 PDF 实际输出另验。"}


def _blocked(data, reason):
    report = _result(data)
    report["blocks"].append(reason)
    return report


def review(data, base):
    """Hash and pass the identical bytes to a short-lived isolated reader."""
    path, sha = _validate(data, base)
    try:
        if not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
            return _blocked(data, "请提供本地非空 DXF 文件，最大 32 MiB")
        with path.open("rb") as stream:
            raw = stream.read(LIMIT + 1)
    except OSError:
        return _blocked(data, "无法读取图纸，请确认文件已保存并可读取")
    if len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != sha:
        return _blocked(data, "图纸与登记的 SHA-256 不符，请检查修订及文件版本")
    if (b"\0" in raw or not raw.rstrip().endswith(b"\nEOF")
            or raw.count(b"\n") > 2000000):
        return _blocked(data, "仅支持完整的 R2010 及以上文本 DXF，最多 200 万行。请重新导出或拆分")
    if not PYTHON.is_file() or not (LIB / "ezdxf" / "__init__.py").is_file():
        return _blocked(data, "未找到交付包内的 Python 或 ezdxf，请恢复完整运行环境后再检查")
    try:
        env = dict(os.environ, XDG_CONFIG_HOME=str(ROOT / "runtime"), XDG_CACHE_HOME=str(ROOT / "runtime"))
        env.pop("EZDXF_CONFIG_FILE", None)
        run = subprocess.run([str(PYTHON), "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--inspect"],
                             cwd=ROOT, env=env, input=json.dumps(data).encode() + b"\n" + raw,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode == 0:
            return json.loads(run.stdout)
    except subprocess.TimeoutExpired:
        return _blocked(data, "读取 DXF 超过 60 秒，请拆分模型空间后重试")
    except (OSError, ValueError):
        pass
    return _blocked(data, "独立 DXF 读取器未能完成，请检查运行环境及图纸格式")


class _Inspector:
    def __init__(self, doc, data):
        self.doc, self.data = doc, data
        self.report = _result(data)
        self.metrics = self.report["metrics"]
        self.metrics.update(dxf_version=doc.dxfversion, units_code=int(doc.units), scale=data["scale"],
                            dimensions=0, text_entities=0, overrides=0, hidden_annotations=0,
                            smallest_paper_text_mm=None, sizes_below_minimum=0, anchors=[])
        self.factor = UNITS[data["unit"]][1]
        self.layers, self.types, self.used = {}, Counter(), set()
        self.lengths = []
        self.counts = Counter()

    def issue(self, msg, warn=False):
        key = "warnings" if warn else "blocks"
        self.counts[key] += 1
        if self.counts[key] <= 100:
            self.report[key].append(msg[:450])

    def height(self, amount, tag):
        size = amount * self.factor / self.data["scale"]
        if not math.isfinite(size) or size <= 0:
            self.issue(tag + " 的字高无效，请核对文字样式")
            return
        metric = "smallest_paper_text_mm"
        self.metrics[metric] = min(self.metrics[metric] or size, size)
        if size + 1e-9 < self.data["min_text_mm"]:
            self.metrics["sizes_below_minimum"] += 1
            self.issue(f"{tag} 估算纸面字高 {size:.4g} mm，低于要求 {self.data['min_text_mm']:g} mm")

    def dimension(self, ent, tag):
        self.metrics["dimensions"] += 1
        before = self.counts["blocks"]
        style = ent.dxf.get("dimstyle", "Standard")
        text = ent.dxf.get("text", "<>")
        if text and "<>" not in text:
            self.metrics["overrides"] += 1
            self.issue(tag + " 尺寸文字已手工覆盖或隐藏，请恢复实测占位符 <>")
        elif text not in ("", "<>"):
            self.issue(tag + " 带自定义尺寸前后缀，请核对显示值", True)
        block = ent.dxf.get("geometry", "")
        if not block or block not in self.doc.blocks or not len(self.doc.blocks[block]):
            self.issue(tag + " 缺失尺寸显示块，请在 CAD 中重建并复核")
        if style not in self.doc.dimstyles:
            self.issue(tag + " 找不到标注样式 " + style)
            return
        settings = ent.override()
        scale = float(settings.get("dimscale", 1))
        if not math.isfinite(scale) or scale <= 0:
            self.issue(tag + " 的 DIMSCALE 非正或为注释性标注，请在目标视口核对字高",
                       warn=scale == 0 and not self.data["min_text_mm"])
        else:
            self.height(float(settings.get("dimtxt", 2.5)) * scale, tag)
        if ent.dimtype not in (0, 1):
            return
        multiplier = float(settings.get("dimlfac", 1))
        expected = self.data.get("expected_dimlfac", 1)
        if not math.isclose(multiplier, expected, rel_tol=1e-9):
            self.issue(f"{tag} 的 DIMLFAC 为 {multiplier:g}，预期 {expected:g}，请复核显示单位")
        measured = float(ent.get_measurement()) * self.factor
        if not math.isfinite(measured) or measured <= 0:
            self.issue(tag + " 线性尺寸为零或不可测，请检查基点")
        elif self.counts["blocks"] == before:
            self.lengths.append((measured, ent.dxf.handle))

    def examine(self, ent):
        kind, layer = ent.dxftype(), ent.dxf.layer
        name = layer.casefold()
        self.types[kind] += 1
        tag = f"模型空间 {layer} / {ent.dxf.handle} / {kind}"
        if name not in self.layers:
            if layer not in self.doc.layers:
                self.issue(tag + " 的图层定义缺失")
                active = False
            else:
                record = self.doc.layers.get(layer)
                active = not (record.is_off() or record.is_frozen() or not record.dxf.get("plot", 1)
                              or name == "defpoints")
            self.layers[name] = active
        if not self.layers[name] or ent.dxf.get("invisible", 0):
            if kind in ("DIMENSION", "TEXT", "MTEXT"):
                self.metrics["hidden_annotations"] += 1
                self.issue(tag + " 被隐藏、图层关闭、冻结或不打印，请确认出图范围", warn=kind != "DIMENSION")
            return
        self.used.add(name)
        if kind == "DIMENSION":
            self.dimension(ent, tag)
        elif kind in ("TEXT", "MTEXT"):
            self.metrics["text_entities"] += 1
            if ent.dxf.get("style", "Standard") not in self.doc.styles:
                self.issue(tag + " 缺少文字样式")
            self.height(float(ent.dxf.height if kind == "TEXT" else ent.dxf.char_height), tag)

    def run(self):
        if self.doc.dxfversion not in ("AC1024", "AC1027", "AC1032"):
            return _blocked(self.data, "请使用 R2010、R2013 或 R2018 格式文本 DXF")
        if int(self.doc.units) != UNITS[self.data["unit"]][0]:
            return _blocked(self.data, f"DXF 的 $INSUNITS={self.doc.units}，与申报单位 {self.data['unit']} 不符")
        model = self.doc.modelspace()
        if not 1 <= len(model) <= 250000:
            return _blocked(self.data, "模型空间为空或超过 25 万个直接对象，请核对空间或拆图")
        for entity in model:
            self.examine(entity)
        self.metrics.update(entity_types=dict(self.types.most_common(100)), visible_layer_count=len(self.used),
                            valid_linear_dimensions=len(self.lengths), model_entities=len(model))
        if self.types["INSERT"]:
            self.issue("存在块参照，内部图元与外参未展开，请在 CAD 中另查", True)
        if not self.used:
            self.issue("未找到可打印图层上的可见直接对象")
        for layer in self.data.get("required_layers", []):
            if layer.casefold() not in self.used:
                self.issue("未发现可打印的直接对象，请核对图层 " + layer)
        if len(self.lengths) < self.data["min_dimensions"]:
            self.issue(f"有效直线及对齐标注共 {len(self.lengths)} 道，要求至少 {self.data['min_dimensions']} 道")
        # Equal tolerance intervals allow greedy one-to-one matching in ascending order.
        tolerance = self.data.get("tolerance_mm", .01)
        lengths = iter(sorted(self.lengths))
        candidate = next(lengths, None)
        for target in sorted(self.data.get("expected_mm", [])):
            while candidate and candidate[0] < target - tolerance - 1e-9:
                candidate = next(lengths, None)
            if candidate and candidate[0] <= target + tolerance + 1e-9:
                self.metrics["anchors"].append({"expected_mm": target, "measured_mm": candidate[0],
                                                "handle": candidate[1]})
                candidate = next(lengths, None)
            else:
                self.issue(f"缺少单独匹配 {target:g} mm 的有效标注，请核对基点和单位")
        for name in ("blocks", "warnings"):
            self.metrics[name + "_count"] = self.counts[name]
            if self.counts[name] > 100:
                self.report[name].append("仅列前 100 项，完整数量见 metrics，请分区复核")
        self.report["ok"] = self.report["passed"] = not self.report["blocks"]
        return self.report


def _worker():
    data = json.loads(sys.stdin.buffer.readline())
    sys.path.insert(0, str(LIB))
    try:
        import ezdxf
    except Exception:
        return _blocked(data, "无法加载交付包内的 ezdxf 依赖，请恢复完整运行环境")
    try:
        raw = sys.stdin.buffer.read(LIMIT + 1)
        doc = ezdxf.read(io.StringIO(raw.decode("utf-8-sig"), newline=None))
        report = _Inspector(doc, data).run()
        report["metrics"]["engine"] = "ezdxf " + ezdxf.__version__
        return report
    except Exception as exc:
        return _blocked(data, f"无法完整读取图纸（{type(exc).__name__}），请从实际工程重导 UTF-8 文本 DXF")


if __name__ == "__main__" and sys.argv[1:] == ["--inspect"]:
    print(json.dumps(_worker(), allow_nan=False))
