"""Offline delivery audit. No arguments runs a deterministic training example."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from extensions import delivery_review as gateway
from core import deck_review


def digest(file, limit):
    if not file.is_file() or not 0 < file.stat().st_size <= limit * 1024**2:
        raise ValueError(f"请确认文件非空且不超过 {limit} MiB")
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def deck_manifest(path, folder=None, minimum=0, revision="LOCAL"):
    path = deck_review._local(path)
    if path.suffix.lower() != ".pptx":
        raise ValueError("请选择 .pptx 文件")
    data = {"schema_version": deck_review.SCHEMA, "revision": revision,
            "deck": {"path": path.name, "sha256": digest(path, 256)},
            "min_renders": minimum, "required_spaces": [], "renders": []}
    if folder:
        if Path(folder).name != folder or folder in (".", ".."):
            raise ValueError("请仅填写 PPTX 旁的原图子文件夹名称")
        sub = deck_review._local(folder, path.parent)
        if not sub.is_dir():
            raise ValueError("未找到原图子文件夹")
        for p in sorted(sub.iterdir()):
            if p.suffix.lower() not in deck_review.RASTER:
                continue
            if len(data["renders"]) >= 500:
                raise ValueError("单次最多核对 500 幅图")
            p = deck_review._local(p)
            data["renders"].append({"id": p.name, "space": "待分类", "path": p.relative_to(path.parent).as_posix(),
                                    "sha256": digest(p, 64)})
        if not data["renders"]:
            raise ValueError("没有找到 PNG 或 JPEG 原图")
    return data


def run(args):
    if args.input and Path(args.input).suffix.lower() == ".pptx":
        path = Path(args.input).absolute()
        data = deck_manifest(path, args.renders, args.minimum, args.revision)
        if args.draft:
            if args.draft != Path(args.draft).name or not args.draft.lower().endswith(".json"):
                raise ValueError("新清单只能使用简单的 .json 文件名")
            destination = deck_review._local(args.draft, path.parent)
            deck_review._manifest(data, path.parent)
            with destination.open("x", encoding="utf-8") as stream:
                json.dump(data, stream, ensure_ascii=False, indent=2)
            return {"ok": True, "passed": None, "draft": destination.name,
                    "scope": "仅在汇报旁新建清单草稿。请核对版次、原图、空间和数量目标后再检查。"}
        return deck_review.review(data, path.parent)
    if args.renders or args.minimum or args.draft or args.revision != "LOCAL":
        raise ValueError("这些选项仅适用于直接传入的 PPTX")
    if args.input:
        return gateway.check(str(Path(args.input).absolute()))
    folder = ROOT / "docs/review-example"
    good = gateway.check(str(folder / "revision.json"))
    problem = gateway.check(str(folder / "dimensions.json"))
    passed = good["ok"] and good["planned_ids"] == ["deck", "pdf"] and not problem["ok"] and any(
        value["host"] == "Rhino" and value["delta_cad_mm"] == -20
        for row in problem["comparisons"] for value in row["observations"])
    return {"ok": passed, "demo": True, "passed": None,
            "scope": "两个独立练习。第一项只查文件版本。第二项故意让 Rhino 的走道比 CAD 窄 20 mm，须复测后才能交付。",
            "planned_ids": good["planned_ids"], "reusable_ids": good["reusable_ids"],
            "示例拦截": problem["blocks"], "下一步": "把项目 JSON 或已保存的 PPTX 拖到 Delivery Review ArchJIA.cmd。新项目可打开 docs/project-start.html。"}


def display(result):
    print("ArchJIA   /   交付复核")
    if "project_id" in result:
        print("项目", result["project_id"], " / ", "、".join(result["uses"]), " / ", result["stage"])
        for row in result["levels"]:
            print(row["level"], "  空间合计", row["program_m2"], "㎡   预留", row["reserve_m2"], "㎡   剩余", row["remaining_m2"], "㎡")
        print("任务范围", " → ".join(r["target"] for r in result["routes"]))
    metrics = result.get("metrics", {})
    for field, name in (("dimensions","尺寸"),("overrides","文字替换"),("hidden_annotations","隐藏标注"),
                        ("objects","对象"),("faces","面"),("extent_mm","外包尺寸 mm"),("boundary_edges","边界边"),
                        ("non_manifold_edges","非流形边"),("winding_conflicts","朝向冲突")):
        if field in metrics:
            print(name, metrics[field])
    label = "请复核" if not result["ok"] else (
        "示例运行正常   /   练习一  仅改汇报时的文件版本检查" if result.get("demo") else "已新建草稿" if result.get("draft") else
        "图片清点完成，尚未验收" if result.get("inventory_only") else "所列检查通过")
    print("\n" + label)
    for key, desc in (("revision", "版次"), ("draft", "清单"), ("planned_ids", "计划更新"),
                      ("reusable_ids", "可复用"), ("review_ids", "需复核"), ("slide_count", "页数"),
                      ("distinct_renders", "匹配原图数"), ("min_renders", "目标数"), ("unmet_spaces", "缺少空间")):
        if key in result:
            value = result[key]
            print(desc, " / ".join(value) or "无" if isinstance(value, list) else value)
    for key in ("示例拦截", "blocks", "warnings", "corrective_actions", "plan"):
        if key == "示例拦截" and result.get("demo"):
            print("\n练习二  跨软件尺寸复核")
        for line in result.get(key, []):
            print("  •", line)
    if result.get("inventory_only"):
        print("直接引用的不同图片共", len(result.get("media", [])), "份。以下为在演示文稿中的位置。")
        for row in result.get("media", [])[:60]:
            print("  ", row["sha256"][:12], "  页码", row["slides"])
    for row in result.get("matches", []):
        print("  ", row["id"], "  页码", row["slides"] or "待查")
    print("\n" + result.get("scope", ""), result.get("下一步", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?")
    parser.add_argument("--renders", help="Sibling PNG/JPEG folder name")
    parser.add_argument("--minimum", type=int, default=0)
    parser.add_argument("--revision", default="LOCAL")
    parser.add_argument("--draft", help="Create a new JSON draft next to the PPTX, no overwrite")
    parser.add_argument("--human", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args)
    except FileExistsError:
        result = gateway.failure(ValueError("清单已存在，请使用新的文件名，保留上版记录"))
    except (ValueError, TypeError, OSError, OverflowError, RecursionError, KeyError) as exc:
        result = gateway.failure(exc)
    if args.human:
        display(result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
