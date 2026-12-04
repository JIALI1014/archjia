# Native host editing contracts

Use the actual advertised schemas and read the selected host's document before dispatch. The transport, paths and execution contexts are described in [native bridges](../../archjia/references/native-bridges.md).

SketchUp uses persistent IDs, top-level groups/components and native undo operations; input millimetres convert to SDK inches. Scripts and native operations bind the active PID/document key. Active component edit contexts are rejected. Solid Boolean tools preserve source solids and require the licensed native solid API; profile boxes are new XY extrusions with four treated vertical corners.

Rhino writes require the intended document, valid units and exact identity. A saved 3DM path and runtime document serial requested by a script cannot be replaced by the latest active document. Native geometry and exported mesh geometry are different deliverables.

Blender operations must run through the host timer and inspect actual scene units/object context. Revit edits need a matching installed add-in/API build, valid document and appropriate transactions/types/levels. An available source adapter is not proof that either host is connected.

CAD drawing generation uses reviewed `archjia-plan/1` geometry and a native execution receipt. A local SVG/DXF preview is not proof of geometry creation in the live CAD document. Preserve the source drawing and use a separate target unless active-document edits were requested.

When the user explicitly selects an existing CAD window/document, set `use_active_document:true`, bind the current PID/document key and preserve that target. Do not call a new-document factory or switch to a file engine on connection failure. The millimetre `draw_plan` route requires `INSUNITS=4`; an existing inch drawing must not be silently relabeled. Rhino ordinary tools can edit an unsaved document when `mutation_ready` is true, while reviewed `run_script` separately requires a saved current document.

Write UTF-8 JSON to an absolute file and call `runtime/python/python.exe -B scripts/archjia.py --tool TOOL --params C:/absolute/params.json`. Do not embed model scripts in shell arguments. A write timeout can leave an unknown outcome; inspect IDs/receipts before recovery.
