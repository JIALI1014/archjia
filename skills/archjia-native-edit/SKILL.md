---
name: archjia-native-edit
description: Create or edit native SketchUp, Rhino, Revit, Blender or CAD objects through ArchJIA after reading the active document, including script execution and verified object-level changes.
---

# ArchJIA native editing

Use for an actual create, modify, material, transform or delete request in a native host. For setup-only requests, use the environment skill and avoid geometry creation.

1. From the project root run `runtime/python/python.exe scripts/archjia.py --list-tools`. Select the host's advertised read tools, such as `archjia_sketchup_get_scene_info` or `archjia_rhino_get_document_info`; inspect the exact active document and selected objects.
2. Read the host reference in [host contracts](references/host-contracts.md). Bind the requested change to that host/document; state the intended edit and relevant dimensions.
   For supported semantic SketchUp boxes, prefer `archjia_model_sync_preview`/`apply`/`pull` and read [model-sync.md](../../docs/model-sync.md). Inspect conflicts; create/update/delete grants are separate. For native solid work inspect `archjia_sketchup_boolean` (copies of two root manifold solids, preserves inputs) or `archjia_sketchup_create_profile_box` (new chamfered/segmented-rounded XY profile box, not arbitrary edge filleting). Read [native-edit.md](../../docs/native-edit.md).
3. Use the selected `archjia_` tool and its actual schema. `archjia_sketchup_run_script` is available only when listed; use the returned script path/hash and recorded user intent. A script marker/hash is an integrity check, not a sandbox.
4. Read back object IDs, counts, bounds and, when useful, a view capture. Record changed objects and the native undo/transaction outcome. A timeout with unknown write outcome requires readback before any retry.

Never close an unsaved host, overwrite an unrelated document or execute a generated test just to prove connectivity. Native Blender meshes are not Rhino NURBS or Revit BIM. Use the explicit version-1 sync path when its supported boxes match the task. Native load success alone is insufficient: these extensions require native nonce/document/shape receipts. Read [edit identity](references/edit-identity.md) and [current integrations](../archjia/references/current-workflows.md) for continuous changes and Pascal routing.

