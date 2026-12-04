"""Audit the specified 3DM or active Rhino document without changing it."""
import argparse
import json
import math
import sys
import uuid


def report(rows, ids, units, tolerance, closed):
    ids = list(dict.fromkeys(str(uuid.UUID(str(k))) for k in ids))
    if not ids:
        raise ValueError("Select at least one Brep or Extrusion GUID")
    results = []
    for key in ids:
        geometry = rows.get(key)
        if geometry is None:
            results.append({"id": key, "ok": False, "error": "object_not_found"})
            continue
        kind = type(geometry).__name__
        if kind not in {"Brep", "Extrusion"}:
            results.append({"id": key, "kind": kind, "ok": False, "error": "unsupported_geometry"})
            continue
        if kind == "Extrusion":
            geometry = geometry.ToBrep(True)
        if geometry is None or not geometry.IsValid:
            results.append({"id": key, "kind": kind, "ok": False, "error": "invalid_geometry"})
            continue
        try:
            bbox = geometry.GetBoundingBox(True)
        except TypeError:
            # rhino3dm 8.x exposes the parameterless overload; RhinoCommon takes accurate.
            bbox = geometry.GetBoundingBox()
        span = [getattr(bbox.Max, axis)-getattr(bbox.Min, axis) for axis in "XYZ"]
        solid = bool(geometry.IsSolid)
        valid_bounds = bool(bbox.IsValid) and all(math.isfinite(v) and v >= 0 for v in span)
        results.append({"id": key, "kind": kind, "valid": True, "closed_solid": solid,
                        "world_bbox_size": span if valid_bounds else None, "ok": valid_bounds and (solid or not closed)})
    return {"ok": all(row["ok"] for row in results), "model_units": str(units),
            "absolute_tolerance": tolerance, "closed_required": closed, "objects": results}


def audit_active(doc, ids, closed=True):
    from System import Guid
    ids = list(ids)
    geometry = {}
    for value in ids:
        key = str(uuid.UUID(str(value)))
        obj = doc.Objects.FindId(Guid(key))
        if obj is not None:
            geometry[key] = obj.Geometry
    result = report(geometry, ids, doc.ModelUnitSystem, doc.ModelAbsoluteTolerance, closed)
    result["runtime_serial_number"] = int(doc.RuntimeSerialNumber)
    return result


def audit_file(path, ids, closed):
    import rhino3dm
    model = rhino3dm.File3dm.Read(path)
    if model is None:
        raise ValueError("Unreadable 3DM file")
    selected = {str(uuid.UUID(str(k))) for k in ids}
    rows = {str(o.Attributes.Id).lower():o.Geometry for o in model.Objects if str(o.Attributes.Id).lower() in selected}
    return report(rows, ids, model.Settings.ModelUnitSystem, model.Settings.ModelAbsoluteTolerance, closed)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("file")
    p.add_argument("--object", action="append", required=True)
    p.add_argument("--closed", action="store_true")
    args = p.parse_args()
    try:
        r = audit_file(args.file, args.object, args.closed)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        p.exit(2, "3DM review: " + str(exc) + "\n")
    print(json.dumps(r, ensure_ascii=True, indent=2))
    sys.exit(0 if r["ok"] else 1)
