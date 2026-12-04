---
name: archjia-plan-understanding
description: Interpret raster or PDF floorplans into reviewable scaled room, wall and opening data for ArchJIA, with evidence and uncertainty, using recognition providers only when actually available and licensed.
---

# ArchJIA plan understanding

Use for floorplan-image recognition, raster-to-vector reconstruction, drawing interpretation or image-to-editable-building requests. Read [plan contract](references/plan-contract.md).

If the user wants new room layouts from requirements rather than reconstruction of a supplied drawing, route to the actual offline `archjia_layout_generate`: rectangular boundary, room minimum areas/X-Y dimensions and corridor width; it exports non-overlapping scored candidates, reviewable semantic box sources and layout metadata. Read [layout.md](../../docs/layout.md). Choose a candidate, then use `archjia_model_sync_preview` and separately authorized apply; this needs no training dataset or GPU. It does not infer walls, doors, structure or legal compliance.

For a chosen candidate's wall/slab/door-window shell use the separate `archjia_layout_build_shell` when advertised and read `docs/layout-shell.md` from the root. This generates explicit concept wall segments/opening voids and net-space metrics; it is an additional modeling stage, not recognition evidence or full BIM.

Inspect the supplied drawing, its scale/dimension evidence, floor identity and desired native host. Preserve the source. The current `archjia_provider_status` does not probe recognition models. Discover an actual recognition provider and use its own advertised status/schema to verify runtime and required weights before calling it; a missing status entry means unprobed. Check the selected code/weight/data licenses independently.

When recognition is unavailable, a reviewable manual/AI-assisted vector interpretation is possible from supplied evidence. Mark inferred geometry, unknown dimensions and symbols separately. Do not invent a real-world scale from pixels. Produce a structured intermediate with coordinate transform, rooms, wall axes/thickness, hosted openings, source/uncertainty and stable IDs before native generation.

Overlay the interpretation on the source and validate closure, adjacency, shared walls, opening hosts and units. Route the approved source through the native modeling skill; successful image segmentation is not proof of editable BIM or construction dimensions.

