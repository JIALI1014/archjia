"""SU 2025 view capture through the authenticated ArchJIA native bridge.

No bridge installation, geometry, scene creation, or model save is performed.
API references: https://ruby.sketchup.com/Sketchup/View.html#write_image-instance_method
https://ruby.sketchup.com/Sketchup/Camera.html
https://ruby.sketchup.com/Sketchup/Pages.html#selected_page=-instance_method
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
from datetime import datetime, timezone
import uuid
import zlib


NAME = "archjia_capture_view"
VIEWS = ("current", "front", "right", "top", "axon")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class CaptureError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def tools():
    return [{
        "name": NAME,
        "title": "Capture a SketchUp view and restore the camera",
        "description": "Capture current/front/right/top/axon to a NEW PNG using the ArchJIA native bridge. Standard views need no saved scenes. Restores an independently reconstructed camera and selection of scene; checks PID, model modified state and entity count. Two-point/match-photo cameras support current capture only. Never retries execution after timeout.",
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "output_path": {"type": "string", "minLength": 1, "description": "Absolute NEW .png path; existing files are refused."},
                "view": {"type": "string", "enum": list(VIEWS), "default": "current"},
                "width": {"type": "integer", "minimum": 320, "maximum": 4096, "default": 2000},
                "height": {"type": "integer", "minimum": 320, "maximum": 4096, "default": 1600},
                "expected_process_id": {"type": "integer", "minimum": 1},
                "confirmed": {"const": True, "description": "Records the user's request to create this image."},
            },
            "required": ["output_path", "confirmed"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False},
    }]


def _get(context, key):
    return context[key] if isinstance(context, dict) else getattr(context, key)


def _json_write(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def _upstream(context, name, arguments):
    value = _get(context, "call_upstream")(name, arguments)
    if not isinstance(value, dict):
        raise CaptureError("E_UPSTREAM", "Upstream returned a non-object response")
    if "jsonrpc" in value:
        if "error" in value:
            raise CaptureError("E_UPSTREAM", str(value["error"]))
        value = value.get("result", {})
    if value.get("isError") is True:
        raise CaptureError("E_UPSTREAM", str(value.get("structuredContent") or value.get("content") or value))
    if isinstance(value.get("structuredContent"), dict):
        value = value["structuredContent"]
    elif "content" in value:
        texts = [item.get("text", "") for item in value["content"] if item.get("type") == "text"]
        if not texts:
            raise CaptureError("E_UPSTREAM", "Upstream has no JSON text response")
        value = json.loads(texts[0])
    if not isinstance(value, dict) or value.get("ok") is False:
        raise CaptureError("E_UPSTREAM", str(value.get("error", value)) if isinstance(value, dict) else "Invalid upstream payload")
    return value["result"] if isinstance(value.get("result"), dict) else value


def _observe(context):
    bridge = _upstream(context, "sketchup_bridge_status", {})
    scene = _upstream(context, "sketchup_get_scene_info", {})
    pid = bridge.get("process_id")
    if type(pid) is not int or pid <= 0:
        raise CaptureError("E_BINDING", "Bridge did not report a valid process_id")
    if type(scene.get("modified")) is not bool or type(scene.get("top_level_entity_count")) is not int:
        raise CaptureError("E_SCENE", "Scene lacks model modified state or entity count")
    return {"process_id": pid, "scene": scene}


def _validate(params):
    if not isinstance(params, dict):
        raise CaptureError("E_ARGUMENTS", "Arguments must be an object")
    allowed = set(tools()[0]["inputSchema"]["properties"])
    if set(params) - allowed:
        raise CaptureError("E_ARGUMENTS", "Unknown capture argument")
    if params.get("confirmed") is not True:
        raise CaptureError("E_ARGUMENTS", "confirmed must be JSON true for the requested image output")
    path = params.get("output_path")
    if not isinstance(path, str) or not path or "\x00" in path:
        raise CaptureError("E_ARGUMENTS", "output_path must be an absolute .png path")
    output = Path(path)
    if not output.is_absolute() or output.suffix.lower() != ".png":
        raise CaptureError("E_ARGUMENTS", "output_path must be an absolute .png path")
    if output.exists() or output.is_symlink():
        raise CaptureError("E_OUTPUT_EXISTS", "Refusing to overwrite an existing image")
    view = params.get("view", "current")
    if view not in VIEWS:
        raise CaptureError("E_ARGUMENTS", "Unsupported view")
    width, height = params.get("width", 2000), params.get("height", 1600)
    if any(type(value) is not int or not 320 <= value <= 4096 for value in (width, height)):
        raise CaptureError("E_ARGUMENTS", "width and height must be integers in 320..4096")
    expected = params.get("expected_process_id")
    if expected is not None and (type(expected) is not int or expected <= 0):
        raise CaptureError("E_ARGUMENTS", "expected_process_id must be a positive integer")
    return output, view, width, height, expected


def _same(left, right):
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_same(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(_same(a, b) for a, b in zip(left, right))
    if type(left) in (int, float) and type(right) in (int, float):
        return math.isclose(left, right, rel_tol=1e-8, abs_tol=0.002)
    return type(left) is type(right) and left == right


def _check_observations(before, after):
    if before["process_id"] != after["process_id"]:
        raise CaptureError("E_BINDING_CHANGED", "SketchUp process changed during capture; execution will not be replayed")
    for key in ("path", "title", "modified", "top_level_entity_count", "top_level_entity_types", "scenes", "selected_scene", "camera"):
        if not _same(before["scene"].get(key), after["scene"].get(key)):
            raise CaptureError("E_SCENE_CHANGED", "Scene state changed during capture: " + key)


def _png_info(path, width, height):
    """Validate signature, IHDR dimensions/CRC and a complete bounded PNG stream."""
    total = Path(path).stat().st_size
    if total > 128 * 1024 * 1024:
        raise CaptureError("E_PNG", "PNG exceeds the capture size limit")
    with Path(path).open("rb") as handle:
        if handle.read(8) != PNG_SIGNATURE:
            raise CaptureError("E_PNG", "Capture has no PNG signature")
        first, idat, ended = True, False, False
        while True:
            header = handle.read(8)
            if len(header) != 8:
                break
            length, kind = struct.unpack(">I4s", header)
            if length > total or length > 128 * 1024 * 1024:
                raise CaptureError("E_PNG", "Invalid PNG chunk length")
            data, crc = handle.read(length), handle.read(4)
            if len(data) != length or len(crc) != 4 or struct.unpack(">I", crc)[0] != zlib.crc32(kind + data):
                raise CaptureError("E_PNG", "PNG is truncated or has an invalid chunk checksum")
            if first:
                if kind != b"IHDR" or length != 13:
                    raise CaptureError("E_PNG", "PNG has no valid IHDR")
                actual_width, actual_height = struct.unpack(">II", data[:8])
                if (actual_width, actual_height) != (width, height):
                    raise CaptureError("E_PNG", "PNG dimensions differ from the request")
                first = False
            idat |= kind == b"IDAT" and length > 0
            if kind == b"IEND":
                if length != 0 or handle.read(1):
                    raise CaptureError("E_PNG", "Invalid PNG ending")
                ended = True
                break
        if not ended or not idat:
            raise CaptureError("E_PNG", "Incomplete PNG image")
    return {"width": width, "height": height, "bytes": total, "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def _render_ruby(spec):
    # A single-quoted Ruby literal prevents #{...} interpolation in user paths.
    encoded = json.dumps(spec, ensure_ascii=True, separators=(",", ":"))
    literal = "'" + encoded.replace("\\", "\\\\").replace("'", "\\'") + "'"
    return "# Generated by ArchJIA\n# Controlled view capture.\n" + r'''
require 'json'
spec = JSON.parse(__SPEC__)
raise 'SketchUp PID binding changed' unless Process.pid == spec.fetch('process_id')
model = Sketchup.active_model
raise 'No active model' unless model
raise 'Document path changed' unless model.path == spec.fetch('document_path')
raise 'Document title changed' unless model.title == spec.fetch('document_title')
raise 'Entity count changed before capture' unless model.entities.length == spec.fetch('object_count')
raise 'Modified state changed before capture' unless model.modified? == spec.fetch('modified')
raise 'Staged image already exists' if File.exist?(spec.fetch('stage_image'))
raise 'Native receipt already exists' if File.exist?(spec.fetch('native_receipt'))
view = model.active_view
saved_page = model.pages.selected_page
camera_state = lambda do |camera|
  # Serialize values now: View#camera returns a model-bound object, not a copy.
  result = {'eye'=>camera.eye.to_a, 'target'=>camera.target.to_a, 'up'=>camera.up.to_a,
            'perspective'=>camera.perspective?, 'aspect_ratio'=>camera.aspect_ratio}
  if camera.perspective?
    result['fov'] = camera.fov
    result['fov_is_height'] = camera.fov_is_height? if camera.respond_to?(:fov_is_height?)
    result['image_width'] = camera.image_width if camera.respond_to?(:image_width)
  else
    result['height'] = camera.height.to_f
  end
  if camera.respond_to?(:is_2d?)
    result['is_2d'] = camera.is_2d?
    result['center_2d'] = camera.center_2d.to_a if camera.is_2d?
    result['scale_2d'] = camera.scale_2d if camera.is_2d?
  end
  result
end
snapshot = lambda do
  page = model.pages.selected_page
  {'process_id'=>Process.pid, 'document_object_id'=>model.object_id,
   'modified'=>model.modified?, 'object_count'=>model.entities.length,
   'scene_count'=>model.pages.length, 'selected_page_id'=>page ? page.entityID : nil,
   'camera'=>camera_state.call(view.camera)}
end
same_value = nil
same_value = lambda do |left, right|
  if left.is_a?(Hash) && right.is_a?(Hash)
    left.keys.sort == right.keys.sort && left.all? { |key, value| same_value.call(value, right[key]) }
  elsif left.is_a?(Array) && right.is_a?(Array)
    left.length == right.length && left.zip(right).all? { |a,b| same_value.call(a,b) }
  elsif left.is_a?(Numeric) && right.is_a?(Numeric)
    (left-right).abs <= 1.0e-7 * [1.0,left.abs,right.abs].max
  else
    left == right
  end
end
before = snapshot.call
receipt = {'ok'=>false, 'process_id'=>Process.pid, 'before'=>before, 'view'=>spec.fetch('view')}
saved_camera = nil
camera_changed = false
camera_from_state = lambda do |state|
  # Camera has no documented deep-copy API. Construct a standalone native camera
  # from numeric values, including the projection framing, BEFORE changing View.
  raise 'Cannot reconstruct two-point/match-photo camera; capture current view instead' if state['is_2d']
  restored = Sketchup::Camera.new(Geom::Point3d.new(state.fetch('eye')),
                                 Geom::Point3d.new(state.fetch('target')),
                                 Geom::Vector3d.new(state.fetch('up')),
                                 state.fetch('perspective'))
  restored.aspect_ratio = state.fetch('aspect_ratio')
  if state.fetch('perspective')
    restored.image_width = state.fetch('image_width') if state.key?('image_width')
    restored.fov = state.fetch('fov')
  else
    restored.height = state.fetch('height')
  end
  raise 'Camera cannot be reconstructed exactly; original view was not changed' unless same_value.call(state, camera_state.call(restored))
  restored
end
begin
  unless spec.fetch('view') == 'current'
    saved_camera = camera_from_state.call(before.fetch('camera'))
    bounds = model.bounds
    center = bounds.valid? ? bounds.center : Geom::Point3d.new(0,0,0)
    distance = bounds.valid? ? [bounds.diagonal.to_f,1.0].max * 2.0 : 10.0
    offsets = {'front'=>[0,-1,0], 'right'=>[1,0,0], 'top'=>[0,0,1], 'axon'=>[1,-1,1]}
    offset = offsets.fetch(spec.fetch('view')).map { |value| value * distance }
    eye = center + Geom::Vector3d.new(offset)
    up = spec.fetch('view') == 'top' ? Geom::Vector3d.new(0,1,0) : Geom::Vector3d.new(0,0,1)
    camera = Sketchup::Camera.new(eye, center, up, false)
    ratio = spec.fetch('width').to_f / spec.fetch('height')
    camera.aspect_ratio = ratio
    if bounds.valid?
      points = (0..7).map { |index| bounds.corner(index) - center }
      xs = points.map { |point| point.dot(camera.xaxis) }
      ys = points.map { |point| point.dot(camera.yaxis) }
      camera.height = [ys.max-ys.min, (xs.max-xs.min)/ratio, 1.0].max * 1.10
    else
      camera.height = 10.0
    end
    # Set the flag first so ensure restores the value snapshot even if assignment raises.
    camera_changed = true
    view.camera = camera
  end
  view.refresh
  receipt['capture_camera'] = camera_state.call(view.camera)
  success = view.write_image(filename: spec.fetch('stage_image'), width: spec.fetch('width'),
                             height: spec.fetch('height'), antialias: true, transparent: false)
  raise 'SketchUp write_image failed' unless success && File.file?(spec.fetch('stage_image'))
  receipt['ok'] = true
rescue StandardError => error
  receipt['error'] = error.message
ensure
  begin
    raise 'Active document changed during capture' unless Sketchup.active_model == model
    page_restore_error = nil
    begin
      if model.pages.selected_page != saved_page
        raise 'Selected scene changed; cannot safely restore nil scene' unless saved_page
        model.pages.selected_page = saved_page
      end
    rescue StandardError => error
      page_restore_error = error.message
    ensure
      # Camera restoration must still run if scene restoration was refused.
      # Never reassign an unchanged current/two-point camera. A View-bound camera
      # reference would already contain the temporary view here; saved_camera
      # is instead a separately constructed object which was never assigned.
      view.camera = saved_camera if camera_changed
      view.refresh
    end
    receipt['after'] = snapshot.call
    receipt['restore_error'] = page_restore_error if page_restore_error
    receipt['camera_restored'] = same_value.call(before['camera'],receipt['after']['camera'])
    receipt['selected_page_restored'] = before['selected_page_id'] == receipt['after']['selected_page_id']
    unless page_restore_error.nil? && receipt['camera_restored'] && receipt['selected_page_restored'] &&
           before['modified'] == receipt['after']['modified'] &&
           before['object_count'] == receipt['after']['object_count'] &&
           before['scene_count'] == receipt['after']['scene_count']
      receipt['ok'] = false
      receipt['error'] = 'Camera, scene, modified state or entity count changed during capture'
    end
  rescue StandardError => error
    receipt['ok'] = false
    receipt['restore_error'] = error.message
  end
  File.open(spec.fetch('native_receipt'),'wx:UTF-8') { |file| file.write(JSON.pretty_generate(receipt)) }
end
raise(receipt['error'] || receipt['restore_error'] || 'Capture verification failed') unless receipt['ok']
'''.replace("__SPEC__", literal)


def call(name, params, context):
    """Return a JSON result. A script execution is issued at most once per call."""
    job = None
    dispatched = False
    result = {"ok": False, "tool": NAME, "retry_safe": True}
    try:
        if name != NAME:
            raise CaptureError("E_TOOL", "Unknown capture tool")
        output, view, width, height, expected = _validate(params)
        before = _observe(context)
        if expected is not None and before["process_id"] != expected:
            raise CaptureError("E_BINDING", "Requested SketchUp PID does not match the running bridge")
        job = Path(_get(context, "root")).resolve() / "jobs" / "capture" / uuid.uuid4().hex
        job.mkdir(parents=True, exist_ok=False)
        result.update(job_path=str(job), before=copy.deepcopy(before))
        spec = {
            "process_id": before["process_id"], "document_path": before["scene"].get("path", ""),
            "document_title": before["scene"].get("title", ""),
            "object_count": before["scene"]["top_level_entity_count"], "modified": before["scene"]["modified"],
            "view": view, "width": width, "height": height, "output_path": str(output),
            "stage_image": str(job / "capture.png"), "native_receipt": str(job / "native-receipt.json"),
        }
        _json_write(job / "request.json", spec)
        _json_write(job / "before.json", before)
        script = job / "capture.rb"
        script.write_text(_render_ruby(spec), encoding="utf-8", newline="\n")
        digest = hashlib.sha256(script.read_bytes()).hexdigest()
        result["script_sha256"] = digest
        dispatched = True
        result.update(retry_safe=False, execution_state="unknown")
        transport_error = None
        try:
            _upstream(context, "sketchup_run_modeling_script", {"script_path": str(script), "sha256": digest, "confirmed": True})
        except Exception as error:
            transport_error = error
        after = _observe(context)
        _json_write(job / "after.json", after)
        result["after"] = after
        _check_observations(before, after)
        if transport_error is not None:
            raise CaptureError("E_EXECUTION_UNKNOWN", "Capture execution did not return success; inspect job evidence before any new request: " + str(transport_error))
        native = json.loads((job / "native-receipt.json").read_text(encoding="utf-8-sig"))
        result["native_receipt"] = native
        if native.get("ok") is not True or native.get("process_id") != before["process_id"]:
            raise CaptureError("E_NATIVE", "Native capture did not verify success and the bound PID")
        if native.get("camera_restored") is not True or native.get("selected_page_restored") is not True:
            raise CaptureError("E_RESTORE", "Native camera or selected page was not restored")
        native_before, native_after = native.get("before", {}), native.get("after", {})
        for key in ("process_id", "document_object_id", "modified", "object_count", "scene_count", "selected_page_id", "camera"):
            if not _same(native_before.get(key), native_after.get(key)):
                raise CaptureError("E_NATIVE_CHANGED", "Native state changed: " + key)
        if native_after.get("modified") != before["scene"]["modified"] or native_after.get("object_count") != before["scene"]["top_level_entity_count"]:
            raise CaptureError("E_NATIVE_CHANGED", "Native model state differs from preflight")
        image = _png_info(job / "capture.png", width, height)
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as destination, (job / "capture.png").open("rb") as source:
            shutil.copyfileobj(source, destination)
        result.update(ok=True, execution_state="succeeded", output_path=str(output), view=view, image=image)
    except Exception as error:
        result.update(code=getattr(error, "code", "E_CAPTURE"), error=str(error))
        if not dispatched:
            result["execution_state"] = "not_dispatched"
    result["completed_at"] = datetime.now(timezone.utc).isoformat()
    if job is not None:
        try:
            _json_write(job / "receipt.json", result)
        except OSError as error:
            result.update(ok=False, code="E_RECEIPT", error="Could not write capture receipt: " + str(error))
    return result
