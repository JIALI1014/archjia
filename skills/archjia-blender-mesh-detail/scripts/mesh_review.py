"""Read-only evaluated mesh quality check; run inside Blender."""
import argparse
import json
import math
import sys

import bpy
import bmesh


def review(obj, graph, closed):
    ev = obj.evaluated_get(graph)
    data = ev.to_mesh()
    if data is None:
        raise ValueError("Evaluated mesh unavailable: " + obj.name)
    bm = bmesh.new()
    try:
        bm.from_mesh(data)
        bm.transform(ev.matrix_world)
        degenerate = sum(not math.isfinite(face.calc_area()) or face.calc_area() <= 0 for face in bm.faces)
        boundary = sum(edge.is_boundary for edge in bm.edges)
        loose = sum(edge.is_wire for edge in bm.edges)
        overused = sum(len(edge.link_faces) > 2 for edge in bm.edges)
        winding = sum(edge.is_manifold and not edge.is_contiguous for edge in bm.edges)
        isolated = sum(not vert.link_edges for vert in bm.verts)
        return {
            "object": obj.name, "modifiers": [mod.type for mod in obj.modifiers],
            "faces": len(bm.faces), "boundary_edges": boundary, "wire_edges": loose,
            "overused_edges": overused, "inconsistent_winding_edges": winding,
            "isolated_vertices": isolated, "zero_or_invalid_area_faces": degenerate,
            "mirrored_world_transform": ev.matrix_world.to_3x3().determinant() < 0,
            "ok": bool(bm.faces) and not (degenerate or loose or overused or winding or isolated or (closed and boundary)),
        }
    finally:
        bm.free()
        ev.to_mesh_clear()


def main(args):
    parser = argparse.ArgumentParser()
    parser.add_argument("--object", required=True, action="append", dest="names")
    parser.add_argument("--closed", action="store_true")
    opt = parser.parse_args(args)
    graph = bpy.context.evaluated_depsgraph_get()
    result = []
    for name in dict.fromkeys(opt.names):
        item = bpy.context.view_layer.objects.get(name)
        if item is None or item.type != "MESH":
            result.append({"object": name, "ok": False, "error": "missing_mesh_in_view_layer"})
        else:
            result.append(review(item, graph, opt.closed))
    ok = all(r["ok"] for r in result)
    print(json.dumps({"ok": ok, "version": bpy.app.version_string, "file": bpy.data.filepath,
                      "closed_required": opt.closed, "objects": result}, ensure_ascii=True))
    if not ok:
        raise ValueError("Mesh quality check failed")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
