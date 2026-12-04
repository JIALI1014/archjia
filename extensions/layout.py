"""Deterministic constrained rectangular layouts; no training/model required.

Version 1 partitions a rectangular plate with one straight full-length corridor
and rectangular rooms on its two sides. It is not a general CAD plan solver.
"""
from __future__ import annotations
import itertools
import html
import json
import math
from pathlib import Path
import random
import re
import uuid

NAME = "archjia_layout_generate"
SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,70}$")


class LayoutError(ValueError):
    pass


def _number(value, label, positive=True):
    if type(value) not in (int, float) or not math.isfinite(value) or (positive and value <= 0):
        raise LayoutError(label + " must be a finite positive number" if positive else label + " must be finite")
    return float(value)


def validate_request(data):
    allowed = {"model_id", "width_mm", "depth_mm", "corridor_width_mm", "rooms", "room_height_mm", "max_candidates", "seed", "origin_mm"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise LayoutError("Request must contain only the supported rectangle-layout fields")
    model_id = data.get("model_id")
    if not isinstance(model_id, str) or not SAFE.fullmatch(model_id) or model_id in (".", ".."):
        raise LayoutError("model_id must be a safe 1..71 character identifier")
    values = {key: _number(data.get(key), key) for key in ("width_mm", "depth_mm", "corridor_width_mm")}
    if values["corridor_width_mm"] >= min(values["width_mm"], values["depth_mm"]):
        raise LayoutError("corridor_width_mm must be less than both plate dimensions")
    values["room_height_mm"] = _number(data.get("room_height_mm", 2800), "room_height_mm")
    maximum = data.get("max_candidates", 5)
    seed = data.get("seed", 0)
    if type(maximum) is not int or not 1 <= maximum <= 20 or type(seed) is not int:
        raise LayoutError("max_candidates must be 1..20 and seed must be an integer")
    origin = data.get("origin_mm", [0, 0, 0])
    if not isinstance(origin, list) or len(origin) != 3:
        raise LayoutError("origin_mm must be a finite three-vector")
    origin = [_number(v, "origin_mm", False) for v in origin]
    rooms = data.get("rooms")
    if not isinstance(rooms, list) or not 1 <= len(rooms) <= 16:
        raise LayoutError("rooms must contain 1..16 room constraints")
    result, seen = [], set()
    for room in rooms:
        if not isinstance(room, dict) or set(room) - {"id", "name", "min_area_m2", "target_area_m2", "max_area_m2", "min_width_mm", "min_depth_mm"}:
            raise LayoutError("Each room must contain supported constraint fields only")
        sid = room.get("id")
        if not isinstance(sid, str) or not SAFE.fullmatch(sid) or sid in (".", "..", "archjia-corridor", "archjia-slab") or sid in seen:
            raise LayoutError("Room IDs must be unique safe identifiers; generated corridor/slab IDs are reserved")
        seen.add(sid)
        name = room.get("name", sid)
        if not isinstance(name, str) or not name or len(name) > 240 or "\x00" in name:
            raise LayoutError("Room name must be a nonempty string up to 240 characters")
        row = {key: _number(room.get(key), sid + "." + key) for key in ("min_area_m2", "min_width_mm", "min_depth_mm")}
        row["target_area_m2"] = _number(room.get("target_area_m2", row["min_area_m2"]), sid + ".target_area_m2")
        if row["target_area_m2"] < row["min_area_m2"]:
            raise LayoutError("Target area cannot be below minimum area: " + sid)
        upper = room.get("max_area_m2")
        row["max_area_m2"] = None if upper is None else _number(upper, sid + ".max_area_m2")
        if row["max_area_m2"] is not None and (row["max_area_m2"] < row["min_area_m2"] or row["target_area_m2"] > row["max_area_m2"]):
            raise LayoutError("Maximum area cannot be below minimum/target area: " + sid)
        result.append(dict(id=sid, name=name, **row))
    return dict(model_id=model_id, rooms=result, origin_mm=origin, max_candidates=maximum, seed=seed, **values)


def _allocate(rooms, fixed, length, vertical):
    """Bounded frontage allocation, filling one band without overlaps/gaps."""
    if not rooms:
        return [] if fixed <= 1e-8 else None
    minimum, maximum, targets = [], [], []
    for room in rooms:
        fixed_min = room["min_width_mm"] if vertical else room["min_depth_mm"]
        along_min = room["min_depth_mm"] if vertical else room["min_width_mm"]
        if fixed + 1e-6 < fixed_min:
            return None
        lo = max(along_min, room["min_area_m2"] * 1e6 / fixed)
        hi = length if room["max_area_m2"] is None else room["max_area_m2"] * 1e6 / fixed
        if hi + 1e-6 < lo:
            return None
        minimum.append(lo)
        maximum.append(hi)
        targets.append(min(hi, max(lo, room["target_area_m2"] * 1e6 / fixed)))
    if sum(minimum) > length + 1e-6 or sum(maximum) < length - 1e-6:
        return None
    amounts = list(minimum)
    remaining = max(0.0, length - sum(amounts))
    # First approach soft targets; then share leftover frontage under hard maxima.
    for upper in (targets, maximum):
        active = [i for i in range(len(rooms)) if upper[i] - amounts[i] > 1e-7]
        while active and remaining > 1e-7:
            share = remaining / len(active)
            for i in active:
                added = min(share, upper[i] - amounts[i])
                amounts[i] += added
                remaining -= added
            active = [i for i in active if upper[i] - amounts[i] > 1e-7]
    if remaining > 1e-4:
        return None
    amounts[-1] += length - sum(amounts)
    return amounts


def _partitions(count, rng):
    if count == 1:
        return [((), (0,)), ((0,), ())]
    if count <= 8:
        return [(tuple(i for i in range(count) if mask & (1 << i)), tuple(i for i in range(count) if not mask & (1 << i))) for mask in range(1, (1 << count) - 1)]
    result, seen = [], set()
    for _ in range(128):
        order = list(range(count)); rng.shuffle(order)
        cut = rng.randint(1, count - 1)
        a, b = tuple(sorted(order[:cut])), tuple(sorted(order[cut:]))
        if (a, b) not in seen:
            seen.add((a, b)); result.append((a, b))
    return result


def _rectangle(sid, name, x, y, width, depth):
    return dict(id=sid, name=name, x_mm=x, y_mm=y, width_mm=width, depth_mm=depth, area_m2=width * depth / 1e6)


def validate_candidate(request, candidate):
    """Independent numeric check of every room, corridor and overlap."""
    rows = candidate["rooms"] + [candidate["corridor"]]
    constraints = {r["id"]: r for r in request["rooms"]}
    if {r["id"] for r in candidate["rooms"]} != set(constraints) or len(candidate["rooms"]) != len(constraints):
        return False
    for row in rows:
        if row["width_mm"] <= 0 or row["depth_mm"] <= 0 or row["x_mm"] < -1e-5 or row["y_mm"] < -1e-5 or row["x_mm"] + row["width_mm"] > request["width_mm"] + 1e-5 or row["y_mm"] + row["depth_mm"] > request["depth_mm"] + 1e-5:
            return False
        if row["id"] in constraints:
            room = constraints[row["id"]]
            area = row["width_mm"] * row["depth_mm"] / 1e6
            if row["width_mm"] < room["min_width_mm"] - 1e-5 or row["depth_mm"] < room["min_depth_mm"] - 1e-5 or area < room["min_area_m2"] - 1e-7 or (room["max_area_m2"] is not None and area > room["max_area_m2"] + 1e-7):
                return False
    for a, b in itertools.combinations(rows, 2):
        dx = min(a["x_mm"] + a["width_mm"], b["x_mm"] + b["width_mm"]) - max(a["x_mm"], b["x_mm"])
        dy = min(a["y_mm"] + a["depth_mm"], b["y_mm"] + b["depth_mm"]) - max(a["y_mm"], b["y_mm"])
        if dx > 1e-5 and dy > 1e-5:
            return False
    corridor = candidate["corridor"]
    if abs(min(corridor["width_mm"], corridor["depth_mm"]) - request["corridor_width_mm"]) > 1e-5:
        return False
    return math.isclose(sum(r["width_mm"] * r["depth_mm"] for r in rows), request["width_mm"] * request["depth_mm"], abs_tol=0.1, rel_tol=1e-9)


def generate(request):
    request = validate_request(request)
    rooms = request["rooms"]
    area = request["width_mm"] * request["depth_mm"] / 1e6
    if sum(r["min_area_m2"] for r in rooms) >= area:
        return dict(ok=False, code="INFEASIBLE_AREA", error="Minimum room areas leave no space for the positive-width corridor", candidates=[], constraints=request)
    rng = random.Random(request["seed"])
    partitions = _partitions(len(rooms), rng)
    candidates, seen, tried = [], set(), 0
    for vertical in (True, False):
        cross = request["width_mm"] if vertical else request["depth_mm"]
        along = request["depth_mm"] if vertical else request["width_mm"]
        available = cross - request["corridor_width_mm"]
        for left, right in partitions:
            ratios = [0.0] if not left else [1.0] if not right else [0.25, 1 / 3, 0.4, 0.5, 0.6, 2 / 3, 0.75]
            for ratio in ratios:
                tried += 1
                bands = [available * ratio, available * (1 - ratio)]
                allocations = [_allocate([rooms[i] for i in group], fixed, along, vertical) for group, fixed in zip((left, right), bands)]
                if any(value is None for value in allocations):
                    continue
                rows = []
                for side, indices in enumerate((left, right)):
                    cursor = 0.0
                    cross_start = 0.0 if side == 0 else bands[0] + request["corridor_width_mm"]
                    for i, frontage in zip(indices, allocations[side]):
                        x, y, w, d = (cross_start, cursor, bands[side], frontage) if vertical else (cursor, cross_start, frontage, bands[side])
                        rows.append(_rectangle(rooms[i]["id"], rooms[i]["name"], x, y, w, d))
                        cursor += frontage
                corridor = _rectangle("archjia-corridor", "Corridor", bands[0] if vertical else 0, 0 if vertical else bands[0], request["corridor_width_mm"] if vertical else along, along if vertical else request["corridor_width_mm"])
                item = dict(orientation="vertical" if vertical else "horizontal", rooms=sorted(rows, key=lambda r: r["id"]), corridor=corridor)
                if not validate_candidate(request, item):
                    raise LayoutError("Internal candidate validation failed; no invalid plan will be exported")
                key = tuple((r["id"], round(r["x_mm"], 4), round(r["y_mm"], 4), round(r["width_mm"], 4), round(r["depth_mm"], 4)) for r in item["rooms"])
                if key in seen:
                    continue
                seen.add(key)
                target_error = sum(abs(r["area_m2"] - next(q["target_area_m2"] for q in rooms if q["id"] == r["id"])) / next(q["target_area_m2"] for q in rooms if q["id"] == r["id"]) for r in rows)
                aspect_penalty = sum(max(r["width_mm"] / r["depth_mm"], r["depth_mm"] / r["width_mm"]) - 1 for r in rows)
                item.update(score=round(target_error + 0.05 * aspect_penalty, 8), target_area_relative_error=target_error, aspect_penalty=aspect_penalty)
                candidates.append(item)
    candidates.sort(key=lambda c: (c["score"], c["orientation"], repr(c["rooms"])))
    return dict(ok=bool(candidates), code=None if candidates else "NO_SOLUTION_IN_V1_FAMILY", solver="rectangular-corridor-strips/1", search_trials=tried,
                error=None if candidates else "No solution in the searched straight-corridor strip family; this is not proof of infeasibility for arbitrary layouts.",
                constraints=request, candidates=candidates[:request["max_candidates"]])


def boxes(request, candidate, model_id):
    x0, y0, z0 = request["origin_mm"]
    elements = []
    for room in candidate["rooms"] + [candidate["corridor"]]:
        elements.append(dict(source_id=room["id"], kind="box", name=room["name"], origin_mm=[x0 + room["x_mm"], y0 + room["y_mm"], z0],
                             size_mm=[room["width_mm"], room["depth_mm"], 50.0 if room["id"] == "archjia-corridor" else request["room_height_mm"]], rotation_z_deg=0))
    return dict(schema_version="archjia-boxes/1", model_id=model_id, units="mm", elements=elements)


def building_model(request, candidate, model_id):
    x, y, z = request["origin_mm"]
    def polygon(room):
        a, b, w, d = room["x_mm"] + x, room["y_mm"] + y, room["width_mm"], room["depth_mm"]
        return [[a, b], [a + w, b], [a + w, b + d], [a, b + d]]
    boundary = [[x, y], [x + request["width_mm"], y], [x + request["width_mm"], y + request["depth_mm"]], [x, y + request["depth_mm"]]]
    return dict(schema_version="1.0", units="mm", project=dict(id=model_id, title=model_id, mode="concept", use="layout_massing"), site=dict(boundary=boundary),
                storeys=[dict(id="level-0", name="Layout massing", z_mm=z, height_mm=request["room_height_mm"],
                              spaces=[dict(id=r["id"], name=r["name"], usage="circulation" if r["id"] == "archjia-corridor" else "room", polygon=polygon(r), material="default") for r in candidate["rooms"] + [candidate["corridor"]]],
                              slabs=[dict(id="archjia-slab", polygon=boundary, thickness_mm=100, material="default")], walls=[], openings=[], columns=[], beams=[])],
                assumptions=["Concept rectangular massing; no wall thickness, doors, structure or code compliance is inferred."],
                unresolved=["Confirm real site, room uses, doors, wall construction, circulation and jurisdiction before detailed design."])


def tools():
    return [dict(name=NAME, description="Generate and score offline rectangular room layouts under hard minimum area/dimension/corridor constraints. Exports semantic boxes and concept building_model; never changes a host.",
                 inputSchema=dict(type="object", additionalProperties=False, properties={"request_path": dict(type="string", minLength=1)}, required=["request_path"]),
                 annotations=dict(readOnlyHint=True, destructiveHint=False, openWorldHint=False))]


def plan_svg(request, candidate):
    """Standalone, escaped concept diagram. No script, external asset or CSS."""
    w, d = request["width_mm"], request["depth_mm"]
    font = max(100.0, min(w, d) / 45)
    margin = max(900.0, font * 5)
    number = lambda value: format(value, ".8g")
    text = lambda value: html.escape(str(value), quote=True)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-margin} {-margin * 1.8} {number(w + margin * 2)} {number(d + margin * 3)}" role="img">',
           '<title>ArchJIA 概念户型分区图</title>',
           '<desc>矩形房间与走廊分区；非墙体、门窗施工图或合规证明。</desc>',
           f'<rect x="{-margin}" y="{-margin * 1.8}" width="{number(w + margin * 2)}" height="{number(d + margin * 3)}" fill="white"/>',
           f'<g font-family="Microsoft YaHei, Arial, sans-serif" font-size="{number(font)}" fill="#17232f">']
    palette = ["#d9e9f2", "#e4edd3", "#f4e2cb", "#e8def0", "#d1eae6", "#f2d8dc"]
    for i, room in enumerate(candidate["rooms"] + [candidate["corridor"]]):
        x, y, rw, rd = (room[key] for key in ("x_mm", "y_mm", "width_mm", "depth_mm"))
        is_corridor = room["id"] == "archjia-corridor"
        fill = "#f1f1f1" if is_corridor else palette[i % len(palette)]
        name = "走廊" if is_corridor else room["name"]
        label_font = min(font, rw * 0.85 / max(1, len(name)))
        out.extend([f'<rect x="{number(x)}" y="{number(y)}" width="{number(rw)}" height="{number(rd)}" fill="{fill}" stroke="#667786" stroke-width="8"/>',
                    f'<text x="{number(x + rw / 2)}" y="{number(y + rd / 2 - font * .2)}" text-anchor="middle" font-size="{number(label_font)}">{text(name)}</text>',
                    f'<text x="{number(x + rw / 2)}" y="{number(y + rd / 2 + font * 1.1)}" text-anchor="middle">{room["area_m2"]:.2f} m²</text>'])
    out.extend([f'<rect x="0" y="0" width="{number(w)}" height="{number(d)}" fill="none" stroke="#152432" stroke-width="20"/>',
                f'<line x1="0" y1="{-margin * .5}" x2="{number(w)}" y2="{-margin * .5}" stroke="#152432" stroke-width="8"/>',
                f'<text x="{number(w / 2)}" y="{-margin * .7}" text-anchor="middle">外轮廓 {text(number(w))} mm</text>',
                f'<line x1="{-margin * .5}" y1="0" x2="{-margin * .5}" y2="{number(d)}" stroke="#152432" stroke-width="8"/>',
                f'<text x="{-margin * .7}" y="{number(d / 2)}" text-anchor="middle" transform="rotate(-90 {-margin * .7} {number(d / 2)})">外轮廓 {text(number(d))} mm</text>',
                f'<text x="0" y="{-margin * 1.3}" font-size="{number(font * 1.1)}">ArchJIA 概念设计 · 方案评分 {candidate["score"]:.4f}</text>',
                f'<text x="0" y="{number(d + margin * .7)}">房间体块分区，非墙体/门窗施工图；不代表结构、日照或规范审核。</text>',
                '</g></svg>'])
    return "\n".join(out) + "\n"


def call(name, params, context):
    try:
        if name != NAME:
            raise LayoutError("Unknown layout tool")
        path = Path(params["request_path"])
        if not path.is_absolute() or path.suffix.lower() != ".json":
            raise LayoutError("request_path must be an absolute JSON path")
        result = generate(json.loads(path.read_text(encoding="utf-8-sig")))
        folder = Path(context["root"]).resolve() / "jobs/layout" / uuid.uuid4().hex
        folder.mkdir(parents=True, exist_ok=False)
        for number, candidate in enumerate(result["candidates"], 1):
            model_id = result["constraints"]["model_id"] + "-c" + str(number)
            source, exported = folder / ("candidate-" + str(number) + "-boxes.json"), folder / ("candidate-" + str(number) + "-building-model.json")
            source.write_text(json.dumps(boxes(result["constraints"], candidate, model_id), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            exported.write_text(json.dumps(building_model(result["constraints"], candidate, model_id), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            svg_path = folder / ("candidate-" + str(number) + "-plan.svg")
            svg_path.write_text(plan_svg(result["constraints"], candidate), encoding="utf-8")
            candidate.update(candidate_id=number, model_id=model_id, source_path=str(source), building_model_path=str(exported), preview_svg_path=str(svg_path))
        result["result_path"] = str(folder / "result.json")
        (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return result
    except (LayoutError, ValueError, OSError, KeyError, TypeError) as error:
        return dict(ok=False, code="INVALID_LAYOUT_REQUEST", error=str(error), candidates=[])
