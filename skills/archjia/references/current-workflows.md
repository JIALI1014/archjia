# Actual local workflow routes

Use the current catalog as the authority for implemented names and parameters.

| Requested outcome | Actual route | Boundary |
| --- | --- | --- |
| New rectangular room layouts from constraints | archjia_layout_generate -> choose candidate -> archjia_model_sync_preview -> authorized apply | No training/GPU. Rectangular plate + straight corridor + rectangular rooms; massing boxes, not walls/BIM. |
| Concept wall/slab/opening shell for a selected layout | archjia_layout_build_shell -> semantic box source -> sync preview/apply | Wall segments leave actual opening voids; concept shell with opening list/net-room metrics, not a complete BIM model. Read docs/layout-shell.md from the project root. |
| Incremental supported SketchUp geometry | archjia_model_sync_preview/apply/pull/rebind | archjia-boxes/1 top-level groups; source_id to persistent_id mapping; v2 canonical fingerprints; manual conflicts; separate create/update/delete grants; native receipt required. Rebind changes only local session binding after exact identity/fingerprint audit. |
| Native SketchUp solids | archjia_sketchup_boolean | Copies of two unlocked top-level manifold solids; preserve original inputs; native solid API/license required. |
| New corner-profile solid | archjia_sketchup_create_profile_box | New chamfered/segmented-rounded rectangle extrusion; not arbitrary existing edge fillets; top/bottom rims remain sharp. |
| Pascal scene | archjia_pascal_status/tools/call | Persistent MCP session only; first connector resets its active scene, requiring explicit reset_active_scene:true + confirmed:true intent. Reuse cached session; no automatic reopen. Non-readOnly forwarding needs confirmed:true; remote images/assets/uploads need allow_network:true. Sampling unsupported. |
| Honeybee model/geometry/solar | archjia_backend_status, archjia_honeybee_create_model/analyze | Real metre-based HBJSON and library checks, geometry/assembly UA and sun positions. Missing EnergyPlus/Radiance executables still block annual/daylight simulation. |
| Local SDK model properties | archjia_speckle_serialize/diff | Actual SDK local JSON rail; no automatic BIM topology matching or bundle-only support. |
| Remote Speckle | archjia_speckle_connect/send/receive | Exact user server/project and environment token; token missing -> AUTH_REQUIRED. Authorized uploads only; no automatic uncertain-write retry. |
| Official RhinoAI / community GH | archjia_backend_status, archjia_mcp_backend_discover/call | Check the detected host/version against this connector; official RhinoAI has its own supported licensed host versions. Prepared connector/GHA is not a handshake. |
| AI image output | archjia_provider_status, archjia_comfy_submit/history | Service installation, service reachability, API workflow support and required checkpoint are separate. A server without the model cannot render. |

Read [layout](../../../docs/layout.md), [sync](../../../docs/model-sync.md), [native solid tools](../../../docs/native-edit.md), [engineering backends](../../../docs/backends.md) and [local Pascal](pascal-local.md) only as needed.

For [layout shells](../../../docs/layout-shell.md), width/depth denote the perimeter wall centreline rectangle: actual outer dimensions are W+t and D+t for wall thickness t. A requested outer envelope Wout/Dout requires solving Wout−t/Dout−t and shifting a minimum-envelope origin by +t/2 in X/Y, then checking actual outer and clear dimensions. Segment IDs can change when partition coordinates move; height-only updates preserve them. Openings are local coordinates, while source boxes already have the world origin applied.

Honeybee/Ladybug use metres, while the native box source uses millimetres: convert explicitly. Never call sun altitude/azimuth an obstruction-hours analysis, or UA a design heat load/annual energy result. Speckle upload and Pascal local work have different data boundaries.

Legacy sync manifests require read-only pull review followed by explicit `adopt:true, confirmed:true` to upgrade to fingerprint v2. Preview/apply/rebind return BASELINE_UPGRADE_REQUIRED instead of silently adopting current geometry. Changed legacy paths need allow_path_change:true. Rebind after reopening a saved document must match all original source IDs, persistent IDs and v2 fingerprints, and cannot adopt changed geometry.

The actual engineering libraries are installed in an isolated backend runtime. Query archjia_backend_status for this process's current library/import/simulator/host state. ComfyUI may be installed or installing; query actual status and models rather than declaring completion from package files. No new training data/checkpoint is implied by the deterministic layout and native modeling workflows.

