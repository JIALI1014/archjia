"""Version 1 semantic boxes <-> owned SketchUp groups, via existing bridge.

No bridge installation or general BIM round-trip is implied. Native execution is
accepted only with a matching nonce receipt and audited post-state.
"""
from __future__ import annotations
import base64
import hashlib
import json
import math
from pathlib import Path
import re
import uuid
from datetime import datetime, timezone

SCHEMA = "archjia-boxes/1"
FINGERPRINT_VERSION = "archjia-native-box/2"
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$")


class SyncError(RuntimeError):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def _fail(code, message, **details):
    raise SyncError(code, message, **details)


def _id(value, label):
    if not isinstance(value, str) or not ID.fullmatch(value) or value in (".", ".."):
        _fail("INVALID_ID", label + " must be a safe 1..96 character identifier")
    return value


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def canonical_evidence(evidence):
    """Enumeration-independent native fingerprint input, shared with Ruby.

    Position grid is 1e-6 inch; transformation/alpha grid is 1e-9. Integer
    quantization avoids Python/Ruby float JSON formatting differences. Face loop
    rotation is normalized, but winding is deliberately preserved.
    """
    def quantize(value, digits):
        if type(value) not in (int, float) or not math.isfinite(value):
            _fail("INVALID_FINGERPRINT", "Native evidence contains a non-finite number")
        scaled = abs(value) * (10 ** digits)
        return math.floor(scaled + 0.5) * (-1 if value < 0 else 1)
    def point(values):
        return [quantize(v, 6) for v in values]
    def cycle(values):
        values = [point(v) for v in values]
        return min((values[i:] + values[:i] for i in range(len(values))), key=_json) if values else []
    def material(value):
        return None if value is None else [value[0], value[1], quantize(value[2], 9)]
    vertices = sorted({tuple(point(v)) for v in evidence["vertices"]})
    edges = [[sorted(point(v) for v in edge["points"]), edge["style"]] for edge in evidence["edges"]]
    faces = [[cycle(face["outer"]), sorted([cycle(loop) for loop in face["holes"]], key=_json),
              material(face["front"]), material(face["back"]), face["style"]] for face in evidence["faces"]]
    return [evidence["name"], [quantize(v, 9) for v in evidence["transform"]], [list(v) for v in vertices],
            sorted(edges, key=_json), sorted(faces, key=_json), material(evidence["material"]), evidence["style"]]


def fingerprint_evidence(evidence):
    return hashlib.sha256(_json(canonical_evidence(evidence)).encode("utf-8")).hexdigest()


def _require_fingerprint_version(manifest):
    if manifest and manifest.get("fingerprint_version") != FINGERPRINT_VERSION:
        _fail("BASELINE_UPGRADE_REQUIRED", "Legacy fingerprint baseline needs explicit read-only pull review and confirmed adopt; no current native state was automatically adopted.",
              current_version=manifest.get("fingerprint_version", "legacy/1"), required_version=FINGERPRINT_VERSION)


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write(path, value, exclusive=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if exclusive:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(_json(value) + "\n")
    else:
        temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        temp.write_text(_json(value) + "\n", encoding="utf-8")
        temp.replace(path)


def validate_source(value):
    if not isinstance(value, dict) or set(value) - {"schema_version", "model_id", "units", "elements", "provenance"}:
        _fail("INVALID_SOURCE", "Source must be a boxes object with supported fields")
    if value.get("schema_version") != SCHEMA or value.get("units") != "mm":
        _fail("INVALID_SOURCE", "Expected archjia-boxes/1 and mm units")
    model_id = _id(value.get("model_id"), "model_id")
    if not isinstance(value.get("elements"), list) or len(value["elements"]) > 500:
        _fail("INVALID_SOURCE", "elements must be an array of at most 500 boxes")
    elements, seen = [], set()
    for item in value["elements"]:
        if not isinstance(item, dict) or set(item) - {"source_id", "kind", "name", "origin_mm", "size_mm", "rotation_z_deg"}:
            _fail("UNSUPPORTED_ELEMENT", "Only box fields are supported")
        sid = _id(item.get("source_id"), "source_id")
        if sid in seen:
            _fail("DUPLICATE_SOURCE_ID", "Duplicate source_id: " + sid)
        seen.add(sid)
        if item.get("kind") != "box":
            _fail("UNSUPPORTED_ELEMENT", "Only kind=box is supported", source_id=sid)
        name = item.get("name", sid)
        if not isinstance(name, str) or len(name) > 240 or "\x00" in name:
            _fail("INVALID_SOURCE", "Invalid name", source_id=sid)
        vectors = {}
        for field in ("origin_mm", "size_mm"):
            vector = item.get(field)
            if not isinstance(vector, list) or len(vector) != 3 or any(type(n) not in (int, float) or not math.isfinite(n) for n in vector):
                _fail("INVALID_SOURCE", "Expected finite 3-vector: " + field, source_id=sid)
            if field == "size_mm" and any(n <= 0 for n in vector):
                _fail("INVALID_SOURCE", "Box sizes must be positive", source_id=sid)
            vectors[field] = [float(n) for n in vector]
        rotation = item.get("rotation_z_deg", 0)
        if type(rotation) not in (int, float) or not math.isfinite(rotation):
            _fail("INVALID_SOURCE", "Rotation must be finite", source_id=sid)
        elements.append(dict(source_id=sid, kind="box", name=name, rotation_z_deg=float(rotation) % 360, **vectors))
    return dict(schema_version=SCHEMA, model_id=model_id, units="mm", elements=sorted(elements, key=lambda x: x["source_id"]))


def _path(value, suffix=".json"):
    if not isinstance(value, str) or not Path(value).is_absolute() or Path(value).suffix.lower() != suffix:
        _fail("INVALID_PATH", "Expected an absolute " + suffix + " path")
    return Path(value)


def _unwrap(reply):
    if not isinstance(reply, dict):
        _fail("UPSTREAM_ERROR", "Upstream response is not an object")
    if reply.get("isError") or "error" in reply or reply.get("ok") is False:
        _fail("UPSTREAM_ERROR", str(reply.get("error") or reply))
    if isinstance(reply.get("structuredContent"), dict):
        return _unwrap(reply["structuredContent"])
    if "content" in reply:
        for item in reply["content"]:
            if item.get("type") == "text":
                return _unwrap(json.loads(item["text"]))
    return reply.get("result", reply)


def _up(context, name, args):
    return _unwrap(context["call_upstream"](name, args))


NATIVE = r'''
require 'json'
require 'base64'
require 'digest'
spec = JSON.parse(Base64.strict_decode64('__SPEC__'))
model = Sketchup.active_model
dict = 'ArchJIA'
result = {'ok'=>false,'nonce'=>spec['nonce'],'phase'=>spec['phase'],'model_id'=>spec['model_id'],'job_id'=>spec['job_id']}
binding = {'process_id'=>Process.pid,'document_object_id'=>model.object_id,'document_path'=>model.path.to_s}
result['binding'] = binding
near = lambda { |a,b| (a-b).abs < 0.000001 }
quantize = lambda { |v,digits| ((v.to_f.abs * (10 ** digits)) + 0.5).floor * (v.to_f < 0 ? -1 : 1) }
point_key = lambda { |p| p.map { |v| quantize.call(v,6) } }
cycle_key = lambda do |points|
  values=points.map { |p| point_key.call(p) }
  values.empty? ? [] : (0...values.length).map { |i| values.rotate(i) }.min_by { |p| JSON.generate(p) }
end
material_evidence = lambda { |m| m ? [m.name,m.color.to_a,m.alpha] : nil }
material_key = lambda { |m| m ? [m[0],m[1],quantize.call(m[2],9)] : nil }
canonical = lambda do |e|
  vertex_keys=e['vertices'].map { |p| point_key.call(p) }.uniq.sort
  edge_keys=e['edges'].map { |edge| [edge['points'].map { |p| point_key.call(p) }.sort,edge['style']] }.sort_by { |r| JSON.generate(r) }
  face_keys=e['faces'].map do |face|
    [cycle_key.call(face['outer']),face['holes'].map { |loop| cycle_key.call(loop) }.sort_by { |r| JSON.generate(r) },
     material_key.call(face['front']),material_key.call(face['back']),face['style']]
  end.sort_by { |r| JSON.generate(r) }
  [e['name'],e['transform'].map { |v| quantize.call(v,9) },vertex_keys,edge_keys,face_keys,material_key.call(e['material']),e['style']]
end
audit = lambda do |g|
  edges = g.entities.grep(Sketchup::Edge)
  faces = g.entities.grep(Sketchup::Face)
  vertices = edges.flat_map { |e| [e.start.position.to_a,e.end.position.to_a] }.uniq.sort
  evidence = {'name'=>g.name,'transform'=>g.transformation.to_a,'vertices'=>vertices,
              'edges'=>edges.map { |e| {'points'=>[e.start.position.to_a,e.end.position.to_a], 'style'=>[e.soft?,e.smooth?,e.hidden?,e.layer.name]} },
              'faces'=>faces.map { |f| {'outer'=>f.outer_loop.vertices.map { |v| v.position.to_a },
                'holes'=>f.loops.reject { |l| l==f.outer_loop }.map { |l| l.vertices.map { |v| v.position.to_a } },
                'front'=>material_evidence.call(f.material),'back'=>material_evidence.call(f.back_material),'style'=>[f.layer.name,f.hidden?]} },
              'material'=>material_evidence.call(g.material),'style'=>[g.layer.name,g.hidden?]}
  fingerprint = Digest::SHA256.hexdigest(JSON.generate(canonical.call(evidence)))
  unsupported = []
  unsupported << 'unsupported_surface_materials' if faces.any? { |f| f.material || f.back_material }
  unsupported << 'unsupported_child_tags_or_edge_style' if faces.any? { |f| f.layer != model.layers[0] || f.hidden? } ||
    edges.any? { |e| e.layer != model.layers[0] || e.soft? || e.smooth? || e.hidden? }
  b = g.definition.bounds
  rectangular = vertices.length == 8 && edges.length == 12 && faces.length == 6 &&
    g.entities.length == 18 && faces.all? { |f| f.loops.length == 1 && f.vertices.length == 4 } &&
    vertices.all? { |p| (0..2).all? { |i| near.call(p[i],b.min.to_a[i]) || near.call(p[i],b.max.to_a[i]) } } &&
    edges.all? { |e| (0..2).count { |i| !near.call(e.start.position.to_a[i],e.end.position.to_a[i]) } == 1 }
  unsupported << 'unsupported_deformation_or_nested_geometry' unless rectangular
  t = g.transformation
  x,y,z = t.xaxis,t.yaxis,t.zaxis
  sx,sy,sz = x.length,y.length,z.length
  supported_t = sx>0 && sy>0 && sz>0 && near.call(x.z,0) && near.call(y.z,0) &&
    near.call(z.x,0) && near.call(z.y,0) && z.z>0 && near.call(x.dot(y),0) &&
    (x.cross(y).dot(z) > 0)
  unsupported << 'unsupported_tilt_shear_or_reflection' unless supported_t
  shape = nil
  if unsupported.empty?
    shape = {'source_id'=>g.get_attribute(dict,'source_id'),'kind'=>'box','name'=>g.name,
             'origin_mm'=>(t*b.min).to_a.map { |v| v*25.4 },
             'size_mm'=>[b.width*sx*25.4,b.height*sy*25.4,b.depth*sz*25.4],
             'rotation_z_deg'=>(Math.atan2(x.y,x.x)*180.0/Math::PI+360.0)%360.0}
  end
  {'source_id'=>g.get_attribute(dict,'source_id'),'persistent_id'=>g.persistent_id,
   'fingerprint'=>fingerprint,'fingerprint_version'=>'archjia-native-box/2','evidence'=>evidence,'shape'=>shape,'unsupported'=>unsupported}
end
owned = lambda { model.entities.grep(Sketchup::Group).select { |g| g.get_attribute(dict,'model_id') == spec['model_id'] } }
snapshot = lambda { owned.call.map { |g| audit.call(g) }.sort_by { |r| [r['source_id'].to_s,r['persistent_id']] } }
signature = lambda { |rows| rows.map { |r| [r['source_id'],r['persistent_id'],r['fingerprint']] } }
operation = false
begin
  raise 'PID changed' unless Process.pid == spec['expected_process_id']
  normalize = lambda { |p| p.to_s.tr('\\','/').downcase }
  raise 'Document path changed' unless normalize.call(model.path) == normalize.call(spec['expected_path'])
  if spec['binding']
    raise 'Bound document changed' unless binding == spec['binding']
  end
  before = snapshot.call
  result['before'] = before
  if spec['phase'] == 'apply'
    prior = model.get_attribute(dict,'job:'+spec['model_id']+':'+spec['job_id'])
    raise 'Job already exists; recover its receipt instead of replaying' if prior
    raise 'Native state changed after preview' unless signature.call(before) == spec['expected_native']
    raise 'Create permission missing' if !spec['create'].empty? && !spec['allow_create']
    raise 'Update permission missing' if !spec['update'].empty? && !spec['allow_update']
    raise 'Delete permission missing' if !spec['delete'].empty? && !spec['allow_delete']
    groups = owned.call.map { |g| [g.get_attribute(dict,'source_id'),g] }.to_h
    model.start_operation('ArchJIA semantic box sync',true)
    operation = true
    spec['delete'].each do |sid|
      g=groups.fetch(sid)
      raise 'Ownership changed' unless g.get_attribute(dict,'model_id')==spec['model_id'] && g.get_attribute(dict,'source_id')==sid
      g.erase!
    end
    spec['elements'].each do |item|
      sid=item['source_id']
      next unless spec['create'].include?(sid) || spec['update'].include?(sid)
      g=groups[sid] || model.entities.add_group
      g.entities.clear!
      w,d,h=item['size_mm'].map { |v| v/25.4 }
      face=g.entities.add_face([[0,0,0],[w,0,0],[w,d,0],[0,d,0]])
      raise 'Cannot build box face' unless face
      face.reverse! if face.normal.z<0
      face.pushpull(h)
      g.entities.each { |e| e.layer=model.layers[0] }
      origin=item['origin_mm'].map { |v| v/25.4 }
      g.transformation=Geom::Transformation.translation(origin)*Geom::Transformation.rotation(ORIGIN,Z_AXIS,item['rotation_z_deg']*Math::PI/180.0)
      g.name=item['name']
      g.set_attribute(dict,'model_id',spec['model_id'])
      g.set_attribute(dict,'source_id',sid)
      g.set_attribute(dict,'schema_version','archjia-boxes/1')
      g.set_attribute(dict,'source_json',JSON.generate(item))
    end
    result['groups']=snapshot.call
    wanted=spec['elements'].map { |e| e['source_id'] }.sort
    raise 'Post-state source IDs mismatch' unless result['groups'].map { |r| r['source_id'] }.sort==wanted
    raise 'Post-state has unsupported geometry' unless result['groups'].all? { |r| r['unsupported'].empty? }
    model.set_attribute(dict,'job:'+spec['model_id']+':'+spec['job_id'],spec['source_hash'])
    model.commit_operation
    operation=false
  else
    result['groups']=before
  end
  result['ok']=true
rescue => error
  model.abort_operation if operation
  result['ok']=false
  result['error']=error.message
end
File.open(spec['receipt'],File::WRONLY|File::CREAT|File::EXCL) { |f| f.write(JSON.generate(result)) }
'''


def _root(context):
    return Path(context["root"]).resolve()


def _manifest(root, model_id):
    path = root / "state/model-sync" / (model_id + ".json")
    return path, _read(path) if path.is_file() else None


def _native(context, directory, spec):
    directory.mkdir(parents=True, exist_ok=False)
    spec = dict(spec, nonce=uuid.uuid4().hex, receipt=str(directory / "native-receipt.json"))
    _write(directory / "request.json", spec, exclusive=True)
    script = directory / "sync.rb"
    encoded = base64.b64encode(_json(spec).encode("utf-8")).decode("ascii")
    script.write_text("# Generated by ArchJIA\n# Audited native operation.\n" + NATIVE.replace("__SPEC__", encoded), encoding="utf-8")
    upstream_error = None
    try:
        _up(context, "sketchup_run_modeling_script", {"script_path": str(script), "sha256": hashlib.sha256(script.read_bytes()).hexdigest(), "confirmed": True})
    except Exception as error:
        upstream_error = str(error)
    receipt = Path(spec["receipt"])
    if not receipt.is_file():
        _fail("NATIVE_OUTCOME_UNKNOWN", "No native receipt. Do not replay this operation automatically.", job_id=spec.get("job_id"), upstream_error=upstream_error)
    return _checked_receipt(spec, _read(receipt))


def _checked_receipt(spec, data):
    if not isinstance(data, dict) or any(data.get(key) != spec.get(key) for key in ("nonce", "phase", "model_id", "job_id")):
        _fail("INVALID_RECEIPT", "Native receipt identity mismatch")
    if data.get("ok") is not True:
        _fail("NATIVE_REFUSED", str(data.get("error", "Native operation failed")), receipt=spec["receipt"])
    binding = data.get("binding", {})
    normalize = lambda value: str(value).replace("\\", "/").casefold()
    if (binding.get("process_id") != spec["expected_process_id"] or type(binding.get("document_object_id")) is not int
            or binding["document_object_id"] <= 0 or normalize(binding.get("document_path")) != normalize(spec["expected_path"])
            or (spec.get("binding") and binding != spec["binding"])):
        _fail("INVALID_RECEIPT", "Native receipt document binding mismatch")
    if not isinstance(data.get("groups"), list):
        _fail("INVALID_RECEIPT", "Native receipt has no group audit")
    for row in data["groups"]:
        if row.get("fingerprint_version") != FINGERPRINT_VERSION or not isinstance(row.get("evidence"), dict) or fingerprint_evidence(row["evidence"]) != row.get("fingerprint"):
            _fail("INVALID_FINGERPRINT", "Ruby/Python canonical native fingerprint differs", source_id=row.get("source_id"))
    return data


def _probe(context, model_id, directory, binding=None):
    ping = _up(context, "sketchup_bridge_status", {})
    scene = _up(context, "sketchup_get_scene_info", {})
    pid = ping.get("process_id")
    if type(pid) is not int or pid <= 0:
        _fail("BINDING_REQUIRED", "Bridge did not report an exact process ID")
    return _native(context, directory, dict(phase="probe", model_id=model_id, job_id="probe", expected_process_id=pid,
                                          expected_path=scene.get("path", ""), binding=binding))


def _signature(groups):
    return sorted([[r["source_id"], r["persistent_id"], r["fingerprint"]] for r in groups], key=lambda x: (str(x[0]), x[1]))


def _diff(source, groups, manifest):
    wanted = {e["source_id"]: e for e in source["elements"]}
    old = {e["source_id"]: e for e in (manifest or {}).get("source", {}).get("elements", [])}
    previous = (manifest or {}).get("mapping", {})
    native, conflicts = {}, []
    for row in groups:
        sid = row.get("source_id")
        if sid in native or not isinstance(sid, str):
            conflicts.append(dict(source_id=sid, reason="duplicate_or_invalid_native_source_id"))
        native[sid] = row
        if sid not in previous:
            conflicts.append(dict(source_id=sid, reason="untracked_owned_group"))
        elif row.get("persistent_id") != previous[sid]["persistent_id"] or row.get("fingerprint") != previous[sid]["fingerprint"]:
            conflicts.append(dict(source_id=sid, reason="native_manual_change"))
        if row.get("unsupported"):
            conflicts.append(dict(source_id=sid, reason="unsupported_native_geometry", details=row["unsupported"]))
    for sid in previous.keys() - native.keys():
        conflicts.append(dict(source_id=sid, reason="native_group_missing_or_reparented"))
    return dict(create=sorted(wanted.keys() - native.keys()),
                update=sorted(sid for sid in wanted.keys() & native.keys() if wanted[sid] != old.get(sid)),
                delete=sorted(native.keys() - wanted.keys()),
                unchanged=sorted(sid for sid in wanted.keys() & native.keys() if wanted[sid] == old.get(sid)), conflicts=conflicts)


def preview(context, source_path):
    root = _root(context)
    source = validate_source(_read(_path(source_path)))
    model_id = source["model_id"]
    path, manifest = _manifest(root, model_id)
    _require_fingerprint_version(manifest)
    preview_id = uuid.uuid4().hex
    folder = root / "jobs/model-sync/previews" / preview_id
    receipt = _probe(context, model_id, folder / "probe", (manifest or {}).get("binding"))
    plan = dict(ok=True, preview_id=preview_id, source=source, source_path=str(Path(source_path)), source_hash=_hash(source),
                model_id=model_id, binding=receipt["binding"], fingerprint_version=FINGERPRINT_VERSION, expected_native=_signature(receipt["groups"]),
                manifest_hash=_hash(manifest), diff=_diff(source, receipt["groups"], manifest))
    _write(folder / "preview.json", plan, exclusive=True)
    return plan


def _close(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    if type(a) in (int, float) and type(b) in (int, float):
        return math.isclose(a, b, abs_tol=0.0001, rel_tol=1e-8)
    return a == b


def _finish(root, job_path, plan, receipt):
    rows = receipt["groups"]
    wanted = {e["source_id"]: e for e in plan["source"]["elements"]}
    if len(rows) != len(wanted) or set(wanted) != {r.get("source_id") for r in rows}:
        _fail("INVALID_POST_STATE", "Native IDs/count do not match source; inspect job before retry")
    for row in rows:
        if row.get("unsupported") or not _close(row.get("shape"), wanted[row["source_id"]]) or type(row.get("persistent_id")) is not int or not row.get("fingerprint"):
            _fail("INVALID_POST_STATE", "Native shape/fingerprint does not match source", source_id=row.get("source_id"))
    manifest = dict(schema_version=SCHEMA, fingerprint_version=FINGERPRINT_VERSION, model_id=plan["model_id"], binding=receipt["binding"], source=plan["source"],
                    source_hash=plan["source_hash"], mapping={r["source_id"]: dict(persistent_id=r["persistent_id"], fingerprint=r["fingerprint"]) for r in rows})
    path, _ = _manifest(root, plan["model_id"])
    _write(path, manifest)
    result = dict(ok=True, status="APPLIED", model_id=plan["model_id"], job_id=receipt["job_id"], binding=receipt["binding"],
                  diff=plan["diff"], mapping=manifest["mapping"], manifest_path=str(path))
    _write(job_path, dict(status="complete", preview_id=plan["preview_id"], source_hash=plan["source_hash"], result=result))
    return result


def apply(context, params):
    if params.get("confirmed") is not True:
        _fail("AUTHORIZATION_REQUIRED", "Apply requires the actual user's requested edit")
    root = _root(context)
    preview_id = _id(params.get("preview_id"), "preview_id")
    job_id = _id(params.get("job_id"), "job_id")
    plan_path = root / "jobs/model-sync/previews" / preview_id / "preview.json"
    plan = _read(plan_path)
    _require_fingerprint_version(plan)
    job_folder = root / "jobs/model-sync/applies" / job_id
    job_path = job_folder / "job.json"
    if job_path.is_file():
        old = _read(job_path)
        if old.get("preview_id") != preview_id or old.get("source_hash") != plan["source_hash"]:
            _fail("JOB_ID_REUSED", "job_id is already bound to another request")
        if old.get("status") == "complete":
            return dict(old["result"], idempotent_replay=True)
        receipt_path, request_path = job_folder / "execute/native-receipt.json", job_folder / "execute/request.json"
        if receipt_path.is_file() and request_path.is_file():
            spec = _read(request_path)
            if any(spec.get(key) != value for key, value in dict(phase="apply", model_id=plan["model_id"], job_id=job_id, source_hash=plan["source_hash"], binding=plan["binding"]).items()):
                _fail("INVALID_RECEIPT", "Attempted job request identity changed")
            receipt = _checked_receipt(spec, _read(receipt_path))
            current = _probe(context, plan["model_id"], root / "jobs/model-sync/recovery-checks" / uuid.uuid4().hex, plan["binding"])
            if _signature(current["groups"]) != _signature(receipt["groups"]):
                _fail("RECOVERY_CONFLICT", "Native objects changed after the attempted job; no baseline was replaced")
            _, manifest = _manifest(root, plan["model_id"])
            if _hash(manifest) != plan["manifest_hash"] and (manifest or {}).get("source_hash") != plan["source_hash"]:
                _fail("RECOVERY_CONFLICT", "Local baseline changed after the attempted job")
            result = _finish(root, job_path, plan, receipt)
            result["recovered_without_reexecution"] = True
            return result
        _fail("JOB_OUTCOME_UNKNOWN", "Existing attempted job must be inspected; it will not be executed again", job_id=job_id)
    if plan["diff"]["conflicts"]:
        _fail("CONFLICT", "Preview has unresolved native conflicts", conflicts=plan["diff"]["conflicts"])
    if _hash(validate_source(_read(plan["source_path"]))) != plan["source_hash"]:
        _fail("SOURCE_CHANGED", "Source changed after preview")
    _, manifest = _manifest(root, plan["model_id"])
    _require_fingerprint_version(manifest)
    if _hash(manifest) != plan["manifest_hash"]:
        _fail("MANIFEST_CHANGED", "Manifest changed after preview")
    for name in ("create", "update", "delete"):
        if plan["diff"][name] and params.get("allow_" + name) is not True:
            _fail("AUTHORIZATION_REQUIRED", "Separate allow_" + name + "=true is required for these changes")
    if not any(plan["diff"][key] for key in ("create", "update", "delete")):
        current = _probe(context, plan["model_id"], root / "jobs/model-sync/noop-checks" / uuid.uuid4().hex, plan["binding"])
        if _signature(current["groups"]) != plan["expected_native"]:
            _fail("CONFLICT", "Native state changed after preview")
        job_folder.mkdir(parents=True, exist_ok=False)
        current["job_id"] = job_id
        result = _finish(root, job_path, plan, current)
        result["status"] = "UNCHANGED"
        _write(job_path, dict(status="complete", preview_id=preview_id, source_hash=plan["source_hash"], result=result))
        return result
    job_folder.mkdir(parents=True, exist_ok=False)
    _write(job_path, dict(status="attempted", preview_id=preview_id, source_hash=plan["source_hash"]), exclusive=True)
    binding = plan["binding"]
    spec = dict(phase="apply", model_id=plan["model_id"], job_id=job_id, expected_process_id=binding["process_id"],
                expected_path=binding["document_path"], binding=binding, source_hash=plan["source_hash"],
                expected_native=plan["expected_native"], elements=plan["source"]["elements"],
                **{key: plan["diff"][key] for key in ("create", "update", "delete")},
                **{"allow_" + key: params.get("allow_" + key) is True for key in ("create", "update", "delete")})
    receipt = _native(context, job_folder / "execute", spec)
    return _finish(root, job_path, plan, receipt)


def pull(context, params):
    root = _root(context)
    model_id = _id(params.get("model_id"), "model_id")
    path, manifest = _manifest(root, model_id)
    if not manifest:
        _fail("MANIFEST_REQUIRED", "Pull requires a previously verified sync manifest")
    legacy = manifest.get("fingerprint_version") != FINGERPRINT_VERSION
    output = _path(params.get("output_path"))
    if output.exists():
        _fail("OUTPUT_EXISTS", "Pull writes a new source file, never replaces an existing one")
    if params.get("adopt") and params.get("confirmed") is not True:
        _fail("AUTHORIZATION_REQUIRED", "Adopting native edits requires explicit confirmed=true")
    folder = root / "jobs/model-sync/pulls" / uuid.uuid4().hex
    receipt = _probe(context, model_id, folder / "probe", None if legacy else manifest["binding"])
    rows = receipt["groups"]
    problems = [dict(source_id=r.get("source_id"), reasons=r.get("unsupported") or ["missing_shape"]) for r in rows if r.get("unsupported") or not r.get("shape")]
    ids = [r.get("source_id") for r in rows]
    if len(set(ids)) != len(ids) or set(ids) != set(manifest["mapping"]):
        problems.append(dict(reason="missing_duplicate_or_untracked_owned_group"))
    if any(r.get('source_id') in manifest['mapping'] and r.get('persistent_id')!=manifest['mapping'][r['source_id']]['persistent_id'] for r in rows):
        problems.append(dict(reason='persistent_id_replaced'))
    result = dict(ok=not problems, status="UNSUPPORTED" if problems else "PULLED", model_id=model_id, unsupported=problems,
                  baseline_upgrade_required=legacy, fingerprint_version=FINGERPRINT_VERSION,
                  binding=receipt["binding"], binding_changed_since_baseline=receipt['binding']!=manifest['binding'],
                  native_changes_comparable=not legacy,
                  native_changes=[] if legacy else [r["source_id"] for r in rows if r.get("source_id") in manifest["mapping"] and r["fingerprint"] != manifest["mapping"][r["source_id"]]["fingerprint"]])
    if problems:
        _write(folder / "result.json", result)
        return result
    source = validate_source(dict(schema_version=SCHEMA, model_id=model_id, units="mm", elements=[r["shape"] for r in rows]))
    prior_shapes={item['source_id']:item for item in manifest.get('source',{}).get('elements',[])}
    result['source_shape_changes']=[item['source_id'] for item in source['elements'] if not _close(item,prior_shapes.get(item['source_id']))]
    if legacy and params.get('adopt'):
        normalize=lambda value:str(value).replace('\\','/').casefold()
        if normalize(receipt['binding']['document_path'])!=normalize(manifest['binding']['document_path']) and params.get('allow_path_change') is not True:
            _fail('PATH_CHANGE_REQUIRED','Legacy adoption at a changed path requires allow_path_change=true after reviewing the returned native binding')
    _write(output, source, exclusive=True)
    result["source_path"] = str(output)
    if params.get("adopt"):
        if legacy:
            history=list(manifest.get('fingerprint_history',[]))
            history.append(dict(previous_version=manifest.get('fingerprint_version','legacy/1'),new_version=FINGERPRINT_VERSION,changed_at=datetime.now(timezone.utc).isoformat(),reason='explicit_reviewed_pull_adopt'))
            manifest['fingerprint_history']=history
            if receipt['binding']!=manifest['binding']:
                bindings=list(manifest.get('binding_history',[]))
                bindings.append(dict(previous_binding=manifest['binding'],new_binding=receipt['binding'],changed_at=datetime.now(timezone.utc).isoformat(),reason='explicit_legacy_pull_adopt'))
                manifest['binding_history']=bindings
                manifest['binding']=receipt['binding']
        manifest.update(fingerprint_version=FINGERPRINT_VERSION,source=source, source_hash=_hash(source), mapping={r["source_id"]: dict(persistent_id=r["persistent_id"], fingerprint=r["fingerprint"]) for r in rows})
        _write(path, manifest)
        result["native_edits_adopted"] = True
        result["baseline_upgraded"] = legacy
        result["baseline_upgrade_required"] = False
    _write(folder / "result.json", result)
    return result


def rebind(context, params):
    """Adopt a new native session identity only after an exact read-only audit."""
    if params.get("confirmed") is not True:
        _fail("AUTHORIZATION_REQUIRED", "Rebinding requires explicit user intent")
    model_id = _id(params.get("model_id"), "model_id")
    expected_pid = params.get("expected_process_id")
    expected_path = params.get("expected_document_path")
    if type(expected_pid) is not int or expected_pid <= 0:
        _fail("INVALID_BINDING", "expected_process_id must be a positive integer")
    if not isinstance(expected_path, str) or not expected_path.strip() or not Path(expected_path).is_absolute():
        _fail("SAVED_DOCUMENT_REQUIRED", "Rebinding requires an explicit absolute saved document path")
    root = _root(context)
    path, manifest = _manifest(root, model_id)
    if not manifest:
        _fail("MANIFEST_REQUIRED", "There is no verified baseline to rebind")
    _require_fingerprint_version(manifest)
    normalize = lambda value: str(value).replace("\\", "/").casefold()
    prior = manifest.get("binding", {})
    if normalize(prior.get("document_path", "")) != normalize(expected_path) and params.get("allow_path_change") is not True:
        _fail("PATH_CHANGE_REQUIRED", "A changed document path requires allow_path_change=true")
    ping = _up(context, "sketchup_bridge_status", {})
    if ping.get("process_id") != expected_pid:
        _fail("EXPECTED_PID_MISMATCH", "The current native PID differs from the explicitly selected PID")
    scene = _up(context, "sketchup_get_scene_info", {})
    if not scene.get("path") or normalize(scene["path"]) != normalize(expected_path):
        _fail("EXPECTED_DOCUMENT_MISMATCH", "The current saved document path differs from the explicitly selected path")
    receipt = _probe(context, model_id, root / "jobs/model-sync/rebinds" / uuid.uuid4().hex / "probe", binding=None)
    binding = receipt["binding"]
    if binding["process_id"] != expected_pid or not binding["document_path"] or normalize(binding["document_path"]) != normalize(expected_path):
        _fail("BINDING_CHANGED", "Native document changed while rebinding; no manifest was modified")
    rows = receipt["groups"]
    expected = sorted([[sid, item["persistent_id"], item["fingerprint"]] for sid, item in manifest["mapping"].items()], key=lambda row: row[0])
    if any(row.get("unsupported") or not row.get("shape") for row in rows) or _signature(rows) != expected:
        _fail("REBIND_CONFLICT", "Native source IDs, persistent IDs or geometry fingerprints differ from the old baseline; rebind cannot adopt changes")
    if binding == prior:
        return dict(ok=True, status="ALREADY_BOUND", model_id=model_id, binding=binding, native_mutated=False)
    history = list(manifest.get("binding_history", []))
    history.append(dict(previous_binding=prior, new_binding=binding, changed_at=datetime.now(timezone.utc).isoformat(), reason="explicit_verified_rebind"))
    manifest.update(binding=binding, binding_history=history)
    _write(path, manifest)
    return dict(ok=True, status="REBOUND", model_id=model_id, previous_binding=prior, binding=binding, verified_group_count=len(rows),
                manifest_path=str(path), native_mutated=False)


def tools():
    def tool(name, description, properties, required, readonly=True):
        return dict(name=name, description=description, inputSchema=dict(type="object", additionalProperties=False, properties=properties, required=required),
                    annotations=dict(readOnlyHint=readonly, destructiveHint=False, openWorldHint=False))
    string = {"type": "string", "minLength": 1}
    boolean = {"type": "boolean"}
    return [tool("archjia_model_sync_preview", "Read and diff version-1 semantic boxes against owned SketchUp groups. No geometry changes; native receipt required.", {"source_path": string}, ["source_path"]),
            tool("archjia_model_sync_apply", "Apply a reviewed box diff to bound SketchUp groups. Create/update/delete require separate grants. Preserves foreign geometry; job ID is never replayed.", {"preview_id": string, "job_id": string, "confirmed": {"const": True}, "allow_create": boolean, "allow_update": boolean, "allow_delete": boolean}, ["preview_id", "job_id", "confirmed"], False),
            tool("archjia_model_sync_pull", "Read native box bounds/transforms to a NEW source. Legacy baselines are reviewable read-only; explicit confirmed adopt upgrades their fingerprint baseline. A changed legacy path needs allow_path_change.", {"model_id": string, "output_path": string, "adopt": boolean, "confirmed": boolean, "allow_path_change": boolean}, ["model_id", "output_path"]),
            tool("archjia_model_sync_rebind", "Explicitly rebind a saved SketchUp document after restart only when all owned IDs/fingerprints exactly match the prior baseline. Read-only native audit; local manifest only.", {"model_id": string, "expected_process_id": {"type": "integer", "minimum": 1}, "expected_document_path": string, "confirmed": {"const": True}, "allow_path_change": boolean}, ["model_id", "expected_process_id", "expected_document_path", "confirmed"], False)]


def call(name, params, context):
    try:
        if name == "archjia_model_sync_preview":
            return preview(context, params["source_path"])
        if name == "archjia_model_sync_apply":
            return apply(context, params)
        if name == "archjia_model_sync_pull":
            return pull(context, params)
        if name == "archjia_model_sync_rebind":
            return rebind(context, params)
        _fail("UNKNOWN_TOOL", "Unknown model sync tool")
    except (SyncError, OSError, ValueError, KeyError, TypeError) as error:
        return dict(ok=False, code=getattr(error, "code", "SYNC_ERROR"), error=str(error), **getattr(error, "details", {}))
