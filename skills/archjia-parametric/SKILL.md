---
name: archjia-parametric
description: Build or revise repeatable architecture geometry from named parameters through verified ArchJIA native generators, while distinguishing scripted regeneration from a live Grasshopper or Geometry Nodes dependency graph.
---

# ArchJIA parametric modeling

Use for named dimensions, repeated façade elements, variants, geometry families or requested parametric edits. Read [parameter contract](references/parameter-contract.md).

Read the current scene and parameter source, then state units, variable names, valid ranges and dependent geometry. Reuse a verified native host/generator when it represents the requested geometry. Keep stable semantic IDs and run geometry checks before applying changes; use native undo and read back resulting dimensions/bounds.

For rectangular room programs, use `archjia_layout_generate` rather than requiring a learned model: minimum room area/dimensions and corridor width are hard constraints; target areas are scored. Select a candidate before native edits. For repeated native boxes use the explicit `archjia-boxes/1` preview/apply/pull path; exact source IDs map to actual persistent IDs and conflicts never imply permission to overwrite. Read [layout.md](../../docs/layout.md), [model-sync.md](../../docs/model-sync.md) and [current integrations](../archjia/references/current-workflows.md).

Discover the actual Grasshopper, Geometry Nodes, Sverchok or external solver runtime and advertised tools before promising a connection. The current `archjia_provider_status` only probes ComfyUI and IfcOpenShell; it cannot verify these parametric engines. None is implied installed by this skill. If no engine is connected, an inspectable native script or parameter JSON is a deliverable; say whether it has actually executed.

For continuous edits outside that supported sync schema, retain actual host IDs and disclose unsupported mappings. A separately generated root remains a design variant unless an explicit supported mapping updates existing objects. Pascal semantic operations are another actual local route through `archjia_pascal_tools`/`call`; do not present them as a live Grasshopper graph.

For a simple polygon boundary with rectangular rooms and hard net dimensions, discover `archjia_task_layout_preflight`, `archjia_task_layout_generate` and `archjia_task_layout_build_shell`; read [architecture tasks](../../docs/architecture-tasks.md). Room requirements always mean measured clear sizes; boundary `outer`, `centerline` and `clear` modes name different reference faces. Review containment, obstacle, shared-edge adjacency and generated-door entry access independently. A finite-grid/node-budget miss is not mathematical infeasibility; this family may leave boundary space unassigned. The shell source has real door voids and deduplicated geometric wall volume, without a material-quantity, slab or code-compliance claim.
