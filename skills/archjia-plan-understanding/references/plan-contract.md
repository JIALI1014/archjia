# Floorplan interpretation and drawing contracts

Interpretation records source path/hash/page, pixel coordinate convention, trustworthy dimension evidence, scale/rotation/origin transform, floor elevations, wall axes/thickness, room polygons, opening hosts/dimensions and unresolved assumptions. Do not invent a physical scale from pixels. Recognition models/weights are separate optional dependencies; copying a skill installs none.

ArchJIA drawing data uses `archjia-plan/1`, units `mm`. It contains entities (`line`, `polyline`, `text`, `dimension`, `circle`, `arc`, `hatch`), optional wall strips, reference room polygons, source evidence and notes. Text supports rotation and explicit MTEXT width; dimension precision and scoped drafting styles are retained. Read [the executable plan contract](../../../docs/native-plan-contract.md) for exact fields. Use `archjia_cad_convert_legacy_plan` for reviewed legacy conversion; changing a schema label does not perform conversion.

Use `archjia_cad_create_image_plan_template`, validate it, establish image `mm_per_pixel` and `dimensions_confirmed`, then inspect the SVG preview. Native drawing requires confirmed dimensions and actual user intent; `force` cannot bypass absent scale. Local wall union preserves holes but does not infer structural joins or parametric openings. Native drawing and PDF plotting need the live CAD adapter and receipts.

For new room programs, use `archjia_layout_generate` and optional `archjia_layout_build_shell`, then supported-box sync. These deterministic rectangle/corridor workflows need no training dataset or GPU and do not recognize a supplied drawing. Read [layouts](../../../docs/layout.md) and [sync](../../../docs/model-sync.md).

SketchUp-to-CAD link tools consume `archjia-snapshot/1`: world-space millimetre face outer/inner loops and edge endpoints with document identity and explicit hidden-geometry inclusion. Plan/section cuts intersect faces; elevations are wireframes without hidden-line removal. A prepared job is bound to source hashes; drawing re-extracts the source to reject changed geometry. Report native handles and actual plotted files separately from local previews.
