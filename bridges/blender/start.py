"""Run in Blender's Python console/script workspace for the active session."""
from pathlib import Path
import sys
import types
import bpy

ROOT = Path(__file__).resolve().parents[2]
KEY = "ArchJIA.Native.Blender"
existing = bpy.app.driver_namespace.get(KEY)
if existing is not None and getattr(existing, "_server", None) is not None and existing._server.running:
    print(existing.start(str(ROOT / "state/native/bridge.json")))
else:
    path = ROOT / "bridges/blender/bridge.py"
    module = types.ModuleType("archjia_blender_bridge")
    module.__file__ = str(path)
    sys.modules[module.__name__] = module
    exec(compile(path.read_text(encoding="utf-8-sig"), str(path), "exec"), module.__dict__, module.__dict__)
    result = module.start(str(ROOT / "state/native/bridge.json"))
    bpy.app.driver_namespace[KEY] = module
    print(result)
