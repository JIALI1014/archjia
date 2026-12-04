# Dependency and claim boundaries

Use the status endpoint for the requested capability: `archjia_provider_status` probes ComfyUI/IFC; `archjia_backend_status` probes isolated Honeybee/Speckle libraries, simulation executables and RhinoAI/GH compatibility; `archjia_pascal_status/tools` inspect the actual installed local Pascal service/catalog. A provider omitted from one result is not necessarily absent. Distinguish documentation, import, service, authentication, required model/checkpoint, document readiness and verified operation. Read [current workflows](current-workflows.md).

- Native hosts: licensed user-supplied applications. Native plugin deployment and a real document handshake are separate states.
- Pascal: CLI 1.1.4 was actually installed and its local MCP handshaken (89-tool catalog). Use a persistent ArchJIA MCP session. First initialization resets its active in-memory scene, so obtain explicit new/reset private session intent with reset_active_scene:true + confirmed:true and safeguard existing work. Do not initialize just to discover tools without that authorization. Reuse the cached connector, never auto reopen a lost session. Sampling is unsupported; remote images/assets/uploads require separate allow_network:true intent. Hosted accounts, scans and persistence are separate capabilities; no account/upload is implied.
- ComfyUI: broker submit/history endpoints require a reachable configured service and an API-format workflow whose node classes and models exist there. Do not equate queue acceptance with finished files.
- IFC: `archjia_ifc_inspect` depends on the implementation's IFC parser. If unavailable, report that capability unavailable; do not invent entity counts or claim a validation run.
- Parametric providers: no Grasshopper, Sverchok, Geometry Nodes or bespoke CAD kernel is implied installed. Use an existing verified native route or offer inspectable source for the selected runtime.
- Layout/sync/native edits: deterministic rectangle layouts and semantic box increment/pull exist now; native Boolean copies and new corner-profile boxes also have explicit tools. None establishes arbitrary BIM round-trip, general edge filleting or live Grasshopper.
- Honeybee/Speckle: real libraries and local operations are installed. Honeybee geometry/UA/sun positions do not require an annual simulator; missing EnergyPlus/Radiance still blocks their simulations. Speckle remote work requires the user's token, absent at acceptance; local SDK round-trip/diff remains usable.
- Plan recognition: no neural recognition provider/checkpoint is implied installed. Annotated/manual vectorization from provided evidence is a separate mode. Raster2Seq/CubiCasa pretrained grants and datasets have noncommercial restrictions; keep license checks specific to the chosen version/provider.
- OpenBIM compliance: basic parse/type counts do not establish IDS conformance, structural validity, geometric clash freedom or jurisdictional compliance.
- Model versions: file hashes and isolated run folders do not establish application-native revision history or safe bidirectional synchronization.

Preserve actual third-party licensing and provenance. Pascal skills retain their MIT notice and pinned source references. Independently implemented native bridges use ArchJIA's own protocol; source readiness and verified live operation remain separate states.

