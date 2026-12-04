"""Read a saved SKP with the recipient's installed SketchUp C API (Windows x64)."""
import argparse
import ctypes as c
import json
import os
from pathlib import Path
import sys

Ref = c.c_void_p
Size = c.c_size_t


class ModelReader:
    def __init__(self, dll):
        self.dll = dll
        self.calls = {}

    def call(self, name, types, *args):
        func = self.calls.get(name)
        if func is None:
            func = getattr(self.dll, name)
            func.argtypes = types
            func.restype = c.c_int
            self.calls[name] = func
        code = func(*args)
        if code:
            raise ValueError(f"{name} returned SUResult {code}")

    def child(self, name, subject):
        ref = Ref()
        self.call(name, [Ref, c.POINTER(Ref)], subject, c.byref(ref))
        return ref.value

    def count(self, name, subject):
        size = Size()
        self.call(name, [Ref, c.POINTER(Size)], subject, c.byref(size))
        return size.value

    def refs(self, name, subject, count):
        if count == 0:
            return ()
        if count > 1_000_000:
            raise ValueError("Entity collection exceeds readback budget")
        refs = (Ref * count)()
        written = Size()
        self.call(name, [Ref, Size, c.POINTER(Ref), c.POINTER(Size)],
                  subject, count, refs, c.byref(written))
        return refs[:written.value]

    def inspect(self, model):
        root = self.child("SUModelGetEntities", model)
        pending = [root]
        visited = set()
        references = {}
        root_stats = None
        totals = {"faces": 0, "groups": 0, "component_instances": 0}
        while pending:
            container = pending.pop()
            if container in visited:
                continue
            visited.add(container)
            count = {"faces": self.count("SUEntitiesGetNumFaces", container),
                     "groups": self.count("SUEntitiesGetNumGroups", container),
                     "component_instances": self.count("SUEntitiesGetNumInstances", container)}
            if container == root:
                root_stats = count.copy()
            for key in totals:
                totals[key] += count[key]
            for group in self.refs("SUEntitiesGetGroups", container, count["groups"]):
                pending.append(self.child("SUGroupGetEntities", group))
            for instance in self.refs("SUEntitiesGetInstances", container, count["component_instances"]):
                definition = self.child("SUComponentInstanceGetDefinition", instance)
                if definition not in references:
                    pending.append(self.child("SUComponentDefinitionGetEntities", definition))
                references[definition] = references.get(definition, 0) + 1
        return {"root":root_stats, "reachable_unique_container_totals":totals,
                "reachable_containers":len(visited), "reachable_component_definitions":len(references),
                "reused_definitions":sum(n>=2 for n in references.values()),
                "scene_count":self.count("SUModelGetNumScenes",model),
                "material_count":self.count("SUModelGetNumMaterials",model),
                "tag_count_including_default":self.count("SUModelGetNumLayers",model)}


def inventory(model_path, install):
    if sys.platform != "win32" or c.sizeof(Ref) != 8:
        raise ValueError("Requires 64-bit Windows and desktop SketchUp")
    model_path = model_path.resolve(strict=True)
    if model_path.suffix.lower() != ".skp":
        raise ValueError("Select a saved .skp")
    install = install.resolve(strict=True)
    if not (install / "SketchUp.exe").is_file():
        raise ValueError("Choose the installed SketchUp directory containing SketchUp.exe")
    dll_path = (install / "SketchUpAPI.dll").resolve(strict=True)
    with os.add_dll_directory(str(install)):
        dll = c.CDLL(str(dll_path))
        reader = ModelReader(dll)
        dll.SUInitialize.argtypes = []; dll.SUInitialize.restype = None
        dll.SUTerminate.argtypes = []; dll.SUTerminate.restype = None
        model = Ref()
        dll.SUInitialize()
        try:
            reader.call("SUModelCreateFromFile",[c.POINTER(Ref),c.c_char_p],
                        c.byref(model), str(model_path).encode("utf-8"))
            return reader.inspect(model.value)
        finally:
            try:
                if model.value:reader.call("SUModelRelease",[c.POINTER(Ref)],c.byref(model))
            finally:
                dll.SUTerminate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--sketchup-dir", type=Path, required=True,
                        help="Trusted SketchUp install directory beside SketchUp.exe and SketchUpAPI.dll")
    parser.add_argument("--min-scenes", type=int, default=0)
    parser.add_argument("--min-reused-definitions", type=int, default=0)
    args = parser.parse_args()
    try:
        if min(args.min_scenes,args.min_reused_definitions)<0:
            raise ValueError("Minimum counts must be nonnegative")
        report = inventory(args.file,args.sketchup_dir)
        issues = []
        if report["scene_count"]<args.min_scenes:issues.append("fewer scenes than requested")
        if report["reused_definitions"]<args.min_reused_definitions:issues.append("fewer shared definitions than requested")
        report.update(status="failed" if issues else "passed",errors=issues,
                      scope="Saved SKP; each reachable entities collection counted once; excludes unused definitions. Counts do not certify geometry, materials or D5 synchronization.")
    except (AttributeError,OSError,ValueError) as exc:
        report = {"status":"failed","errors":[str(exc)]}
    print(json.dumps(report,ensure_ascii=True))
    return 0 if report["status"]=="passed" else 1


if __name__=="__main__":sys.exit(main())
