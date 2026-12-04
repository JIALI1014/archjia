"""Bound, receipt-verified SketchUp solid tools using the existing bridge.

Native booleans preserve both source solids. Profile boxes are new XY-section
extrusions, not a general-purpose edge fillet/chamfer operation.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re


BOOLEAN = "archjia_sketchup_boolean"
PROFILE_BOX = "archjia_sketchup_create_profile_box"
ASSET = Path(__file__).resolve().parents[1] / "assets/native_edit/edit.rb"
JOB_ID = re.compile(r"^[A-Za-z0-9_-]{8,100}$")
HASH = re.compile(r"^[0-9a-fA-F]{64}$")
MAX_COORD = 10_000_000.0
MIN_EDGE_MM = 0.1


class NativeEditError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def tools():
    common = {
        "job_id": {"type": "string", "pattern": JOB_ID.pattern, "description": "Unique operation ID. An attempted ID is never executed again, including after timeout."},
        "expected_process_id": {"type": "integer", "minimum": 1},
        "expected_document_key": {"type": "string", "pattern": "^[0-9a-fA-F]{64}$"},
        "confirmed": {"const": True, "description": "Records the user's request to modify the active model."},
    }
    def schema(name, description, props, required):
        return {"name": name, "description": description,
                "inputSchema": {"type": "object", "additionalProperties": False,
                                "properties": {**copy.deepcopy(common), **props},
                                "required": ["job_id", "confirmed", *required]},
                "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}}
    vector = {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number"}}
    return [
        schema(BOOLEAN, "Native SketchUp union, target-minus-other subtraction, or intersection on copies of two unlocked top-level manifold solids. Same-parent/root entities only; originals are always preserved. One undo operation; no save, camera change, or automatic replay. Requires licensed native solid APIs; empty/failing results abort.", {
            "operation": {"type": "string", "enum": ["union", "subtract", "intersect"]},
            "target_id": {"type": "integer", "minimum": 1, "description": "Exact SketchUp persistent ID from a readback."},
            "other_id": {"type": "integer", "minimum": 1},
            "preserve_inputs": {"const": True, "default": True},
            "name": {"type": "string", "minLength": 1, "maxLength": 200},
        }, ["operation", "target_id", "other_id"]),
        schema(PROFILE_BOX, "Create a NEW solid from a convex chamfered or segmented rounded rectangle in XY, extruded along +Z. Only four vertical corner profiles are treated; top/bottom rims stay sharp. Fillets are polygonal approximations. Does not edit arbitrary objects/edges; unsupported/small features are rejected.", {
            "name": {"type": "string", "minLength": 1, "maxLength": 200},
            "profile": {"type": "string", "enum": ["chamfer", "fillet"]},
            "position_mm": vector,
            "dimensions_mm": vector,
            "corner_mm": {"type": "number", "exclusiveMinimum": 0, "description": "Chamfer offset or fillet radius, strictly less than half the smaller XY dimension."},
            "segments_per_corner": {"type": "integer", "minimum": 2, "maximum": 32, "default": 8, "description": "Fillet chord segments per quadrant; not used for chamfer."},
        }, ["name", "profile", "position_mm", "dimensions_mm", "corner_mm"]),
    ]


def _get(context, key):
    return context[key] if isinstance(context, dict) else getattr(context, key)


def _unwrap(value):
    if not isinstance(value, dict):
        raise NativeEditError("E_UPSTREAM", "Upstream response must be an object")
    if "jsonrpc" in value:
        if "error" in value:
            raise NativeEditError("E_UPSTREAM", str(value["error"]))
        value = value.get("result", {})
    if value.get("isError") is True:
        raise NativeEditError("E_UPSTREAM", str(value.get("structuredContent") or value.get("content")))
    if isinstance(value.get("structuredContent"), dict):
        value = value["structuredContent"]
    elif "content" in value:
        texts = [item["text"] for item in value["content"] if item.get("type") == "text"]
        value = json.loads(texts[0]) if texts else {}
    if not isinstance(value, dict) or value.get("ok") is False:
        raise NativeEditError("E_UPSTREAM", str(value))
    return value["result"] if isinstance(value.get("result"), dict) else value


def _call(context, name, params):
    return _unwrap(_get(context, "call_upstream")(name, params))


def _observe(context):
    ping = _call(context, "sketchup_bridge_status", {})
    scene = _call(context, "sketchup_get_scene_info", {})
    # This is the existing bridge's read-only identity action, not a new host API.
    adapter = _get(context, "upstream").application_client("sketchup")
    identity = _unwrap(adapter.call("get_document_info", {}))
    pid, key = identity.get("process_id"), identity.get("document_key")
    if type(pid) is not int or pid <= 0 or ping.get("process_id") != pid:
        raise NativeEditError("E_BINDING", "Bridge process identity is inconsistent")
    if not isinstance(key, str) or not HASH.fullmatch(key):
        raise NativeEditError("E_BINDING", "Bridge did not report a strong document_key")
    if identity.get("active_edit_path_count") != 0 or identity.get("geometry_export_ready") is not True:
        raise NativeEditError("E_EDIT_CONTEXT", "Close the active component/group edit context before this operation")
    if type(scene.get("modified")) is not bool or type(scene.get("top_level_entity_count")) is not int:
        raise NativeEditError("E_SCENE", "Scene lacks modification state or entity count")
    if identity.get("top_level_entity_count") != scene["top_level_entity_count"] or identity.get("modified") != scene["modified"]:
        raise NativeEditError("E_SCENE_CHANGED", "Scene changed while binding the request")
    return {"identity": identity, "scene": scene}


def _number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > MAX_COORD:
        raise NativeEditError("E_ARGUMENTS", name + " must be a finite bounded number")
    return float(value)


def _vector(value, name, positive=False):
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise NativeEditError("E_ARGUMENTS", name + " must have three millimetre coordinates")
    result = [_number(item, name) for item in value]
    if positive and any(item < 1.0 for item in result):
        raise NativeEditError("E_ARGUMENTS", "All dimensions must be at least 1 mm")
    return result


def polygon_area(points):
    return 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))


def profile_polygon(width, depth, corner, profile, segments=8):
    """Return a counterclockwise, convex millimetre outline, without duplicate closure."""
    width, depth, corner = (_number(value, "profile dimension") for value in (width, depth, corner))
    if min(width, depth) < 1 or not 0 < corner < min(width, depth) / 2:
        raise NativeEditError("E_PROFILE", "Require positive XY dimensions and 0 < corner < min(width, depth)/2")
    if type(segments) is not int or not 2 <= segments <= 32:
        raise NativeEditError("E_PROFILE", "segments_per_corner must be an integer in 2..32")
    if profile == "chamfer":
        points = [(corner, 0.0), (width-corner, 0.0), (width, corner), (width, depth-corner),
                  (width-corner, depth), (corner, depth), (0.0, depth-corner), (0.0, corner)]
    elif profile == "fillet":
        points = []
        for cx, cy, start in ((width-corner, corner, -90), (width-corner, depth-corner, 0),
                              (corner, depth-corner, 90), (corner, corner, 180)):
            for step in range(segments + 1):
                angle = math.radians(start + step * 90.0 / segments)
                x, y = cx + corner * math.cos(angle), cy + corner * math.sin(angle)
                points.append((min(width, max(0.0, x)), min(depth, max(0.0, y))))
    else:
        raise NativeEditError("E_PROFILE", "Only chamfer or fillet XY profiles are supported")
    for index, a in enumerate(points):
        b, c = points[(index + 1) % len(points)], points[(index + 2) % len(points)]
        if math.hypot(b[0]-a[0], b[1]-a[1]) < MIN_EDGE_MM:
            raise NativeEditError("E_PROFILE_SMALL", "A profile edge is below the supported 0.1 mm minimum; enlarge the feature or reduce segments")
        if (b[0]-a[0]) * (c[1]-b[1]) - (b[1]-a[1]) * (c[0]-b[0]) < -1e-7:
            raise NativeEditError("E_PROFILE", "Profile is not convex")
    area = polygon_area(points)
    if not 0 < area < width * depth:
        raise NativeEditError("E_PROFILE", "Profile area is degenerate")
    return points


def _validate(name, params):
    catalog = {tool["name"]: tool for tool in tools()}
    if name not in catalog or not isinstance(params, dict):
        raise NativeEditError("E_ARGUMENTS", "Unknown native-edit tool or invalid argument object")
    schema = catalog[name]["inputSchema"]
    if set(params) - set(schema["properties"]) or any(key not in params for key in schema["required"]):
        raise NativeEditError("E_ARGUMENTS", "Missing or unsupported native-edit arguments; arbitrary objects/edge lists are not accepted")
    p = copy.deepcopy(params)
    if p.get("confirmed") is not True or not isinstance(p["job_id"], str) or not JOB_ID.fullmatch(p["job_id"]):
        raise NativeEditError("E_ARGUMENTS", "Require confirmed:true and a unique 8..100 character job_id")
    if "expected_process_id" in p and (type(p["expected_process_id"]) is not int or p["expected_process_id"] <= 0):
        raise NativeEditError("E_ARGUMENTS", "Invalid expected_process_id")
    if "expected_document_key" in p and (not isinstance(p["expected_document_key"], str) or not HASH.fullmatch(p["expected_document_key"])):
        raise NativeEditError("E_ARGUMENTS", "Invalid expected_document_key")
    if name == BOOLEAN:
        if p["operation"] not in ("union", "subtract", "intersect"):
            raise NativeEditError("E_ARGUMENTS", "Unsupported boolean operation")
        if any(type(p[key]) is not int or p[key] <= 0 for key in ("target_id", "other_id")) or p["target_id"] == p["other_id"]:
            raise NativeEditError("E_ARGUMENTS", "Provide two distinct positive persistent entity IDs")
        if p.get("preserve_inputs", True) is not True:
            raise NativeEditError("E_PRESERVE_REQUIRED", "This version always preserves both input solids")
        p["preserve_inputs"] = True
        p.setdefault("name", "ArchJIA " + p["operation"] + " " + p["job_id"])
    else:
        p["position_mm"] = _vector(p["position_mm"], "position_mm")
        p["dimensions_mm"] = _vector(p["dimensions_mm"], "dimensions_mm", True)
        p["corner_mm"] = _number(p["corner_mm"], "corner_mm")
        p.setdefault("segments_per_corner", 8)
        profile_polygon(p["dimensions_mm"][0], p["dimensions_mm"][1], p["corner_mm"], p["profile"], p["segments_per_corner"])
    if not isinstance(p["name"], str) or not 1 <= len(p["name"].strip()) <= 200 or "\x00" in p["name"]:
        raise NativeEditError("E_ARGUMENTS", "name must have 1..200 characters")
    return p


def _encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def _write(path, value):
    with path.open("xb") as handle:
        handle.write(_encode(value))


def _render(spec):
    value = json.dumps(spec, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    literal = "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return ASSET.read_text(encoding="utf-8").replace("__ARCHJIA_SPEC__", literal)


def _same(left, right):
    if type(left) in (int, float) and type(right) in (int, float):
        return math.isclose(left, right, rel_tol=1e-7, abs_tol=0.002)
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    return type(left) is type(right) and left == right


def _verify_receipt(native, spec, before, after):
    if not isinstance(native, dict) or any(native.get(key) != spec[key] for key in ("job_id", "request_sha256", "tool")):
        raise NativeEditError("E_RECEIPT", "Native receipt is missing or belongs to another request")
    if native.get("ok") is not True or native.get("committed") is not True:
        raise NativeEditError("E_NATIVE", str(native.get("error") or "Native operation did not commit"))
    for observation in (before, after):
        identity = observation["identity"]
        if identity["process_id"] != spec["binding"]["process_id"] or identity["document_key"] != spec["binding"]["document_key"]:
            raise NativeEditError("E_BINDING_CHANGED", "SketchUp process/document binding changed; operation will not be replayed")
    for phase, observation in (("before", before), ("after", after)):
        state = native.get(phase, {})
        if state.get("document_key") != observation["identity"]["document_key"] or state.get("process_id") != observation["identity"]["process_id"]:
            raise NativeEditError("E_RECEIPT", "Native document identity differs from read-only readback")
        if state.get("object_count") != observation["scene"]["top_level_entity_count"] or state.get("modified") != observation["scene"]["modified"]:
            raise NativeEditError("E_RECEIPT", "Native scene state differs from read-only readback")
    if after["scene"]["top_level_entity_count"] != before["scene"]["top_level_entity_count"] + 1:
        raise NativeEditError("E_ENTITY_COUNT", "Expected exactly one new root entity, preserving originals")
    for field in ("path", "title", "camera", "scenes", "selected_scene", "selection_count"):
        if not _same(before["scene"].get(field), after["scene"].get(field)):
            raise NativeEditError("E_SCENE_CHANGED", "Unrequested scene state changed: " + field)
    result = native.get("result", {})
    if type(result.get("id")) is not int or result["id"] <= 0 or result.get("manifold") is not True:
        raise NativeEditError("E_RESULT", "No valid native manifold result ID was verified")
    volume = result.get("volume_mm3")
    if type(volume) not in (int, float) or not math.isfinite(volume) or volume <= 0:
        raise NativeEditError("E_RESULT", "Native result volume is invalid")
    if not isinstance(result.get("geometry_sha256"), str) or not HASH.fullmatch(result["geometry_sha256"]):
        raise NativeEditError("E_RESULT", "Native geometry fingerprint is missing")
    _check_bounds(result.get("bounds_mm"))
    for key in ("camera", "scene_count"):
        if not _same(native["before"].get(key), native["after"].get(key)):
            raise NativeEditError("E_SCENE_CHANGED", "Native unrequested state changed: " + key)
    if spec["tool"] == BOOLEAN:
        if result["id"] in (spec["arguments"]["target_id"], spec["arguments"]["other_id"]):
            raise NativeEditError("E_RESULT", "Boolean result reused an original entity ID")
        originals = native.get("originals_before")
        if native.get("originals_preserved") is not True or not isinstance(originals, list) or len(originals) != 2 or originals != native.get("originals_after"):
            raise NativeEditError("E_ORIGINALS_CHANGED", "Original solid fingerprints were not preserved")
        if [item.get("id") for item in originals] != [spec["arguments"]["target_id"], spec["arguments"]["other_id"]]:
            raise NativeEditError("E_ORIGINALS_CHANGED", "Receipt input IDs differ from the request")
        for item in originals:
            if item.get("manifold") is not True or not isinstance(item.get("geometry_sha256"), str) or not HASH.fullmatch(item["geometry_sha256"]):
                raise NativeEditError("E_ORIGINALS_CHANGED", "Source manifold/fingerprint verification is incomplete")
            _check_bounds(item.get("bounds_mm"))
        _check_boolean_volume(spec["arguments"]["operation"], originals[0]["volume_mm3"], originals[1]["volume_mm3"], volume)
    else:
        expected = spec["expected_geometry"]
        if not math.isclose(volume, expected["volume_mm3"], rel_tol=1e-5, abs_tol=0.01):
            raise NativeEditError("E_GEOMETRY", "Native profile extrusion volume differs from polygon area × height")
        if not _same(result.get("bounds_mm"), expected["bounds_mm"]):
            raise NativeEditError("E_GEOMETRY", "Native profile-box bounds differ from the request")


def _check_bounds(value):
    if not isinstance(value, dict) or set(value) != {"min", "max"}:
        raise NativeEditError("E_GEOMETRY", "Native millimetre bounds are missing")
    for side in ("min", "max"):
        if not isinstance(value[side], list) or len(value[side]) != 3 or any(type(v) not in (int, float) or not math.isfinite(v) for v in value[side]):
            raise NativeEditError("E_GEOMETRY", "Native bounds must contain finite three-dimensional vectors")
    if any(b <= a for a, b in zip(value["min"], value["max"])):
        raise NativeEditError("E_GEOMETRY", "Native solid bounds are degenerate")


def _check_boolean_volume(operation, target, other, result):
    if any(type(value) not in (int, float) or not math.isfinite(value) or value <= 0 for value in (target, other, result)):
        raise NativeEditError("E_GEOMETRY", "Boolean operands/result must have positive finite volumes")
    tolerance = max(0.01, (target + other) * 1e-6)
    low, high = {"union": (max(target, other), target + other), "subtract": (0.0, target), "intersect": (0.0, min(target, other))}[operation]
    if result < low - tolerance or result > high + tolerance:
        raise NativeEditError("E_GEOMETRY", "Native boolean volume contradicts requested operation/direction")


def _existing_job(directory, request_hash):
    try:
        request = json.loads((directory / "request.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": False, "code": "E_JOB_IN_PROGRESS", "error": "Job already exists without a complete record; no operation was replayed", "job_path": str(directory), "replayed": False}
    if request.get("request_sha256") != request_hash:
        return {"ok": False, "code": "E_JOB_CONFLICT", "error": "job_id is already bound to different arguments", "job_path": str(directory), "replayed": False}
    try:
        receipt = json.loads((directory / "receipt.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": False, "code": "E_JOB_ALREADY_ATTEMPTED", "error": "Unfinished/uncertain job. Inspect native receipt/model before a new request; execution was not replayed", "job_path": str(directory), "replayed": False}
    return {**receipt, "cached": True, "replayed": False, "live_verification": False,
            "message": "Previously recorded outcome only; geometry was not recreated or re-verified in the current scene."}


def call(name, params, context):
    directory, dispatched = None, False
    result = {"ok": False, "tool": name, "replayed": False, "automatic_retry": False}
    try:
        arguments = _validate(name, params)
        request_hash = hashlib.sha256(_encode({"tool": name, "arguments": arguments})).hexdigest()
        root = Path(_get(context, "root")).resolve()
        directory = root / "jobs/native-edit" / arguments["job_id"]
        for path in (root / "jobs", root / "jobs/native-edit", directory):
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise NativeEditError("E_JOB_PATH", "Linked job directories are refused")
        if directory.exists():
            return _existing_job(directory, request_hash)
        before = _observe(context)
        if arguments.get("expected_process_id", before["identity"]["process_id"]) != before["identity"]["process_id"]:
            raise NativeEditError("E_BINDING", "Requested PID does not match the current bridge")
        if arguments.get("expected_document_key", before["identity"]["document_key"]) != before["identity"]["document_key"]:
            raise NativeEditError("E_BINDING", "Requested document key does not match the current model")
        directory.parent.mkdir(parents=True, exist_ok=True)
        try:
            directory.mkdir(exist_ok=False)
        except FileExistsError:
            return _existing_job(directory, request_hash)
        spec = {"schema": "archjia-native-edit/1", "tool": name, "job_id": arguments["job_id"],
                "request_sha256": request_hash, "arguments": arguments, "binding": before["identity"],
                "expected_scene": before["scene"], "native_receipt": str(directory / "native-receipt.json"),
                "native_claim": str(directory / "native-started.json")}
        if name == PROFILE_BOX:
            w, d, h = arguments["dimensions_mm"]
            points = profile_polygon(w, d, arguments["corner_mm"], arguments["profile"], arguments["segments_per_corner"])
            position = arguments["position_mm"]
            spec["polygon_mm"] = points
            spec["expected_geometry"] = {"area_mm2": polygon_area(points), "volume_mm3": polygon_area(points) * h,
                                         "bounds_mm": {"min": position, "max": [position[i] + arguments["dimensions_mm"][i] for i in range(3)]}}
        _write(directory / "request.json", spec)
        _write(directory / "before.json", before)
        script = directory / "edit.rb"
        script.write_text(_render(spec), encoding="utf-8", newline="\n")
        script_sha = hashlib.sha256(script.read_bytes()).hexdigest()
        result.update(job_id=arguments["job_id"], job_path=str(directory), request_sha256=request_hash, script_sha256=script_sha,
                      execution_state="prepared")
        _write(directory / "dispatch-started.json", {"at": datetime.now(timezone.utc).isoformat(), "sha256": script_sha})
        dispatched = True
        result["execution_state"] = "unknown"
        transport_error = None
        try:
            _call(context, "sketchup_run_modeling_script", {"confirmed": True, "script_path": str(script), "sha256": script_sha})
        except Exception as error:
            transport_error = error
        after = _observe(context)
        _write(directory / "after.json", after)
        result.update(before=before, after=after)
        native_path = directory / "native-receipt.json"
        native = json.loads(native_path.read_text(encoding="utf-8-sig")) if native_path.is_file() else None
        result["native_receipt"] = native
        if transport_error is not None:
            raise NativeEditError("E_EXECUTION_UNKNOWN", "Native write outcome is uncertain; no automatic replay: " + str(transport_error))
        if native is None:
            raise NativeEditError("E_NATIVE_RECEIPT_MISSING", "SketchUp returned without a native receipt; script execution is not proven. Do not replay this job")
        _verify_receipt(native, spec, before, after)
        result.update(ok=True, execution_state="succeeded", result=native["result"], live_verification=True)
    except Exception as error:
        result.update(code=getattr(error, "code", "E_NATIVE_EDIT"), error=str(error))
        if not dispatched:
            result["execution_state"] = "not_dispatched"
    result["completed_at"] = datetime.now(timezone.utc).isoformat()
    if directory is not None and directory.is_dir() and (directory / "request.json").is_file() and not (directory / "receipt.json").exists():
        try:
            _write(directory / "receipt.json", result)
        except OSError as error:
            result.update(ok=False, code="E_RECORDING", error="Outcome could not be recorded; do not replay: " + str(error))
    return result
