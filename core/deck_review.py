"""Read only the slide-referenced render evidence in a local PPTX.

The office application may re-encode an image. A named review can bind those
additional bytes to the original; no similarity inference or uploads occur.
"""
from __future__ import annotations

import hashlib
import os
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

from core.task_jobs import ordinary


SCHEMA = "archjia-deck-review/1"
MIB = 1024 * 1024
PPT = "http://schemas.openxmlformats.org/presentationml/2006/main"
DRAW = "http://schemas.openxmlformats.org/drawingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
STRICT = "http://purl.oclc.org/ooxml/"
RASTER = (".png", ".jpg", ".jpeg")


def _fields(row, required, optional=()):
    if not isinstance(row, dict) or set(required) - row.keys() or row.keys() - set(required) - set(optional):
        raise ValueError("请核对字段，必填 " + "、".join(required) + "，可选 " + "、".join(optional))


def _label(value, field):
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or value != value.strip() or not value.isprintable():
        raise ValueError(field + " 需为 1–160 字的非空文本，首尾不可有空格")
    return value


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch("[a-fA-F0-9]{64}", value):
        raise ValueError("请提供完整的 64 位 SHA-256")
    return value.lower()


def _local(value, base=None):
    raw = str(value)
    win = PureWindowsPath(raw)
    path = Path(raw)
    if (raw.startswith(("\\", "//")) or ".." in win.parts
            or ":" in raw[len(path.drive):] or "\0" in raw
            or any(part.endswith((" ", ".")) for part in win.parts)
            or (win.drive and not path.is_absolute())):
        raise ValueError("请使用清单目录内的本地文件，禁止网址、共享路径和上级路径")
    if base is not None:
        path = base / path
        if not path.is_relative_to(base):
            raise ValueError("请将文件放进验收清单所在目录或其子目录")
    if os.name == "nt" and base is None:
        import ctypes
        # A mapped drive can point to a network share even without a UNC prefix.
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            raise ValueError("请将清单及文件放在本地磁盘，不能使用网络映射盘")
    return ordinary(path)


def _source(row, base, extensions):
    if not isinstance(row["path"], str) or not row["path"].strip():
        raise ValueError("缺少本地文件路径")
    path = _local(row["path"], base)
    if path.suffix.lower() not in extensions:
        raise ValueError("文件格式必须为 " + " / ".join(extensions))
    return path, _sha(row["sha256"])


def _manifest(data, base):
    _fields(data, ("schema_version", "revision", "deck", "renders", "min_renders", "required_spaces"),
            ("expected_slide_count",))
    if data["schema_version"] != SCHEMA:
        raise ValueError("清单版本应为 " + SCHEMA)
    _label(data["revision"], "revision")
    _fields(data["deck"], ("path", "sha256"))
    deck = _source(data["deck"], base, (".pptx",))
    minimum = data["min_renders"]
    if type(minimum) is not int or not 0 <= minimum <= 500:
        raise ValueError("min_renders 须为 0–500 的整数")
    pages = data.get("expected_slide_count", 1)
    if type(pages) is not int or not 1 <= pages <= 1000:
        raise ValueError("expected_slide_count 须为 1–1000 的整数")
    for key in ("renders", "required_spaces"):
        if not isinstance(data[key], list) or len(data[key]) > 500:
            raise ValueError(key + " 应为不超过 500 项的数组")
    spaces = [_label(s, "space") for s in data["required_spaces"]]
    if len(set(spaces)) != len(spaces):
        raise ValueError("请勿重复填写必需空间")
    ids, owners, checked = set(), {}, []
    for row in data["renders"]:
        _fields(row, ("id", "space", "path", "sha256"), ("slides", "reviewed_media"))
        name, space = _label(row["id"], "id"), _label(row["space"], "space")
        if name in ids:
            raise ValueError("效果图 ID 重复 " + name)
        ids.add(name)
        source, sha = _source(row, base, RASTER)
        slides = row.get("slides", [])
        if (not isinstance(slides, list) or len(slides) > 1000
                or any(type(n) is not int or not 1 <= n <= 1000 for n in slides)
                or len(set(slides)) != len(slides)):
            raise ValueError("请填写不重复的页码，从第 1 页起")
        aliases = row.get("reviewed_media", [])
        if not isinstance(aliases, list) or len(aliases) > 32:
            raise ValueError("每幅图可对应至多 32 份经复核的转码记录")
        reviewers = {}
        for alias in aliases:
            _fields(alias, ("sha256", "reviewer"))
            key = _sha(alias["sha256"])
            if key == sha or key in reviewers:
                raise ValueError("转码记录重复或与原图相同 " + name)
            reviewers[key] = _label(alias["reviewer"], "reviewer")
        for key in (sha, *reviewers):
            if owners.setdefault(key, (sha, space)) != (sha, space):
                raise ValueError("同一媒体不能同时证明不同原图或不同空间，请核对 " + name)
        checked.append((row, source, sha, reviewers))
    return deck, checked


def _archive(z):
    entries = z.infolist()
    if len(entries) > 10000 or sum(x.file_size for x in entries) > 512 * MIB:
        raise ValueError("PPTX 解压后超过 512 MiB 或条目过多，请拆分检查")
    names = set()
    for info in entries:
        name = info.filename
        if (name.startswith("/") or "\\" in name or ".." in name.split("/") or name.casefold() in names
                or info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                or info.file_size > max(1, info.compress_size) * 500):
            raise ValueError("PPTX 含有重复、加密或异常压缩条目，请重新导出")
        names.add(name.casefold())
    if "[content_types].xml" not in names or "_rels/.rels" not in names:
        raise ValueError("文件缺少 PPTX 包结构，请重新导出")
    if z.testzip() is not None:
        raise ValueError("PPTX 内部文件校验未通过，请从原始文档重新保存")


def _xml(z, part):
    if z.getinfo(part).file_size > 8 * MIB:
        raise ValueError("PPTX 的单个 XML 超过 8 MiB，请简化后重试")
    raw = z.read(part)
    if b"\0" in raw or b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("需要无外部文档声明的 UTF-8 幻灯片 XML")
    root = ET.fromstring(raw)
    if sum(1 for _ in root.iter()) > 100000:
        raise ValueError("单页内容过多，请拆分幻灯片")
    return root


def _relations(z, part):
    folder, leaf = posixpath.split(part)
    name = posixpath.join(folder, "_rels", leaf + ".rels")
    if name not in z.NameToInfo:
        return {}
    links = {}
    node = _xml(z, name)
    if node.tag != "{%s}Relationships" % PKG:
        raise ValueError("无法识别 PPTX 关系表")
    for link in node:
        rid = link.get("Id")
        if not rid or rid in links:
            raise ValueError("幻灯片关系 ID 缺失或重复")
        links[rid] = link
    return links


def _part(link, parent, kind):
    if (link is None or link.get("TargetMode", "Internal") != "Internal"
            or link.get("Type") not in (REL + "/" + kind, STRICT + "officeDocument/relationships/" + kind)):
        raise ValueError("缺少有效的内嵌 " + kind + " 关系，请检查对应幻灯片")
    target = unquote(link.get("Target", ""))
    dest = posixpath.normpath(posixpath.join(posixpath.dirname(parent), target))
    if not target or dest.startswith(("../", "//")) or dest == ".." or any(c in target for c in "\\:#?\0"):
        raise ValueError("幻灯片引用的内部路径无效")
    return dest.lstrip("/")


def _pictures(node, ns):
    """Only declared slide pictures, shape fills and backgrounds, no notes or video posters."""
    for tag in ("bg/bgPr", "sp/spPr", "pic", "grpSp"):
        first = tag.split("/")[0]
        for shape in node.findall("p:" + first, ns):
            prop = shape.find("./*/p:cNvPr", ns)
            if prop is not None and prop.get("hidden") in ("true", "1", "on"):
                continue
            if first == "grpSp":
                yield from _pictures(shape, ns)
                continue
            if first == "pic":
                if any(shape.find(".//a:" + k, ns) is not None for k in ("videoFile", "audioFile", "quickTimeFile")):
                    continue
                expr = "p:blipFill/a:blip"
            else:
                expr = "p:" + tag.split("/")[1] + "/a:blipFill/a:blip"
            yield from shape.findall(expr, ns)


def _image_digest(stream, size):
    if not 24 <= size <= 64 * MIB:
        raise ValueError("效果图大小须在 24 字节至 64 MiB 之间")
    start = stream.read(24)
    stream.seek(-12, 2)
    end = stream.read(12)
    png = (start.startswith(b"\x89PNG\r\n\x1a\n") and start[12:16] == b"IHDR" and end[4:8] == b"IEND")
    jpeg = start.startswith(b"\xff\xd8\xff") and end.endswith(b"\xff\xd9")
    if not (png or jpeg):
        raise ValueError("图片头尾不完整或格式异常，请导出为 PNG 或 JPEG")
    stream.seek(0)
    return hashlib.file_digest(stream, "sha256").hexdigest()


def _inventory(z, result):
    _archive(z)
    office = [v for v in _relations(z, "").values() if v.get("Type", "").endswith("/officeDocument")]
    if len(office) != 1 or _part(office[0], "", "officeDocument") != "ppt/presentation.xml":
        raise ValueError("未找到唯一的 PPTX 主文档")
    main = "ppt/presentation.xml"
    root = _xml(z, main)
    ns = {"p": PPT, "a": DRAW, "r": REL}
    if root.tag == "{%spresentationml/main}presentation" % STRICT:
        ns = {"p":STRICT+"presentationml/main", "a":STRICT+"drawingml/main", "r":STRICT+"officeDocument/relationships"}
    if root.tag != "{%s}presentation" % ns["p"]:
        raise ValueError("PPTX 主文档不完整")
    rel = "{%s}" % ns["r"]
    links = _relations(z, main)
    pages = [_part(links.get(x.get(rel+"id")), main, "slide")
             for x in root.findall("p:sldIdLst/p:sldId", ns)]
    if not 1 <= len(pages) <= 1000 or len(set(pages)) != len(pages):
        raise ValueError("幻灯片缺失、重复或超过 1000 页")
    result["slide_count"] = len(pages)
    references, skipped = {}, set()
    for number, page in enumerate(pages, 1):
        slide = _xml(z, page)
        content = slide.find("p:cSld", ns)
        if slide.tag != "{%s}sld" % ns["p"] or content is None:
            raise ValueError(f"第 {number} 页缺少幻灯片内容")
        if slide.get("show") in ("0","false","off"):
            result["hidden_slides"].append(number)
            continue
        refs = _relations(z, page)
        for parent in (content, content.find("p:spTree", ns)):
            if parent is None:
                continue
            for pic in _pictures(parent, ns):
                rid = pic.get(rel+"embed")
                if not rid and pic.get(rel+"link"):
                    skipped.add(number)
                    continue
                img = _part(refs.get(rid), page, "image")
                if img not in z.NameToInfo:
                    raise ValueError(f"第 {number} 页图片缺失，请重新嵌入原图")
                if img.lower().endswith(RASTER):
                    references.setdefault(img, set()).add(number)
                else:
                    skipped.add(number)
    warnings = result["warnings"]
    if skipped:
        warnings.append(f"以下页面含外链或其它格式，相关图片未计数 {sorted(skipped)}")
    if result["hidden_slides"]:
        warnings.append(f"已跳过隐藏页 {result['hidden_slides']}，页码仍按编辑器中的实际顺序编号")
    unused = sorted(n for n in z.namelist() if n.startswith("ppt/slides/") and re.fullmatch(r"ppt/slides/[^/]+\.xml", n) and n not in pages)
    result["unlisted_slides"] = unused
    unreferenced = sorted(n for n in z.namelist() if n.startswith("ppt/media/") and n.lower().endswith(RASTER) and n not in references)
    result["uncounted_images"] = unreferenced
    if unused or unreferenced:
        warnings.append(f"未计入 {len(unused)} 个未列入目录的页面、{len(unreferenced)} 份未在可见页直接使用的图片（可包括母版和视频封面）")
    media = {}
    for name, nums in sorted(references.items()):
        with z.open(name) as stream:
            key = _image_digest(stream, z.getinfo(name).file_size)
        item = media.setdefault(key, {"sha256":key,"parts":[],"slides":set()})
        item["parts"].append(name)
        item["slides"].update(nums)
    result["media"] = [dict(v, slides=sorted(v["slides"])) for v in media.values()]
    return media


def _audit(row, source, digest, reviewers, media, result):
    name = row["id"]
    exact = media.get(digest, {}).get("slides", set())
    reviewed = [{"sha256":key,"reviewer":person,"slides":sorted(media[key]["slides"])}
                for key, person in reviewers.items() if key in media]
    manual = {n for match in reviewed for n in match["slides"]}
    pages = exact | manual
    valid = False
    try:
        if source.is_file():
            with source.open("rb") as stream:
                valid = _image_digest(stream, source.stat().st_size) == digest
    except (OSError, ValueError):
        pass
    if not valid:
        result["blocks"].append(f"{name} 的原图缺失、损坏或已变更，请找回核准版本并重验")
    if not pages:
        result["warnings"].append(f"{name} 未在可见页匹配。若已转码，请核对媒体清单并记录复核者及转码摘要")
    absent = sorted(set(row.get("slides", [])) - pages)
    if absent:
        result["blocks"].append(f"{name} 在指定页 {absent} 未找到，请核对页序和插图")
    result["matches"].append({"id":name,"space":row["space"],"sha256":digest,"source_verified":valid,
                              "slides":sorted(pages),"exact_slides":sorted(exact),
                              "reviewed_slides":sorted(manual),"reviewed_media":reviewed})
    return bool(pages) and valid


def review(data, base):
    """Check one user-supplied manifest. An inventory never grants acceptance."""
    (deck, expected), checked = _manifest(data, _local(Path(base).absolute()))
    inventory = not (data["min_renders"] or data["required_spaces"]
                     or any(row.get("slides") for row, *_ in checked))
    blocks = []
    result = {"schema_version":"archjia-deck-review-result/1","revision":data["revision"],
              "state":"RENDER_TARGET_MISSED","ok":False,"passed":False,"inventory_only":inventory,
              "slide_count":0,"hidden_slides":[],"deck_sha256":None,"distinct_renders":0,
              "min_renders":data["min_renders"],"required_spaces":data["required_spaces"],
              "unmet_spaces":list(data["required_spaces"]),"matches":[],"media":[],
              "blocks":blocks,"warnings":[], "visual_playback_verified":False,
              "scope":"仅核对文件摘要、可见页的直接图片引用和登记的转码对应。空间名称与复核者由清单提供。实际显示、遮挡、动画播放与设计准确性须另验。"}
    try:
        if not deck.is_file() or not 0 < deck.stat().st_size <= 256 * MIB:
            raise ValueError("请选用已保存且不超过 256 MiB 的 PPTX")
        with deck.open("rb") as stream:
            result["deck_sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
            if result["deck_sha256"] != expected:
                raise ValueError("汇报与登记的摘要不符，请确认交付版本并重新核对页面")
            stream.seek(0)
            with zipfile.ZipFile(stream) as z:
                media = _inventory(z, result)
            stream.seek(0)
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("核对期间汇报已变更，请重新检查")
    except ValueError as exc:
        blocks.append(str(exc))
        return result
    except (OSError, zipfile.BadZipFile, zlib.error, ET.ParseError, EOFError, RuntimeError, LookupError) as exc:
        blocks.append("PPTX 无法完整读取，请重新保存后检查文件及内部引用（" + type(exc).__name__ + "）")
        return result
    if data.get("expected_slide_count", result["slide_count"]) != result["slide_count"]:
        blocks.append(f"清单要求 {data['expected_slide_count']} 页，实际 {result['slide_count']} 页")
    images, spaces = set(), set()
    for row, source, digest, reviewers in checked:
        if _audit(row, source, digest, reviewers, media, result):
            images.add(digest)
            spaces.add(row["space"])
    result["distinct_renders"] = len(images)
    result["unmet_spaces"] = [s for s in data["required_spaces"] if s not in spaces]
    if result["unmet_spaces"]:
        blocks.append("缺少已核对的空间图，请补入 " + "、".join(result["unmet_spaces"]))
    if len(images) < data["min_renders"]:
        blocks.append(f"核对到 {len(images)} 张不同原图，至少需要 {data['min_renders']} 张，请核对可见页或补图")
    if inventory and not blocks:
        result.update(state="INVENTORY_ONLY", ok=True, passed=None)
        result["warnings"].append("本次仅盘点媒体。请设置最少张数、必需空间或指定图片页码后再验收。")
    elif not blocks:
        result.update(state="RENDER_TARGET_MET", ok=True, passed=True)
    return result
