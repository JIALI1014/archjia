---
name: archjia-openbim-review
description: Inspect user-supplied IFC files through ArchJIA, report available entity and unit evidence, and scope OpenBIM, IDS or clash review to the actual tools and dependencies present.
---

# ArchJIA OpenBIM review

Use for IFC inspection, semantic handoff or requested OpenBIM review; do not treat a native mesh as an IFC/BIM model. Read [review boundaries](references/review-boundaries.md).

Inspect `archjia_provider_status` and the actual `archjia_ifc_inspect` schema, then call it on the exact user-selected IFC file. Preserve the source, record parser/schema/units and actual counts or reported errors. If the parser is unavailable, name that dependency and stop the parser-dependent conclusion.

Type counts and successful parsing are basic inspection only. Claim IDS, georeferencing, property-set completeness, clash detection or geometry validity only after the corresponding explicit check actually runs and produces evidence. Return checked/not checked per requested topic, with relevant entity GlobalIds and source hash when available.

For requested engineering checks read [current backend routes](../archjia/references/current-workflows.md). `archjia_honeybee_create_model` makes actual metre-based HBJSON; `archjia_honeybee_analyze` reads it, checks geometry/assembly properties and optional solar positions. This is not automatic IFC conversion or an annual EnergyPlus/Radiance simulation. Speckle SDK local JSON round-trip/diff is available; remote send/receive needs the user's server/token and actual authorization. Preserve original IFC/BIM sources and identify every conversion assumption.

For project-specific property/type/unit requirements, discover the IFC property-profile route and read [architecture tasks](../../docs/architecture-tasks.md). The `ifc` standard case executes real IFC/IDS good/bad examples with stable GlobalId; explicit property units take precedence and missing required units fail. Example thresholds are illustrative information requirements, not jurisdictional rules. The `honeybee` case checks actual model geometry and exported engine inputs; `annual-energy` and `radiance` remain unexecuted when their engine/input preflight is blocked.
