---
name: archjia-model-versioning
description: Preserve and compare ArchJIA model alternatives, semantic sources, generated scripts and native export snapshots without overwriting a user's active design.
---

# ArchJIA model versioning

Use for named options, design branches, before/after comparisons, recovery points or model change tracking. Read [version record](references/version-record.md).

Read current file/document identity and modification state. Place each authorized snapshot or variant in its own job directory. Record source hashes, semantic model/script hashes, actual native object IDs, host build, parameters and outputs. Export a copy through an advertised native export tool only when requested or needed for the authorized edit's recovery.

Compare equivalent units and scope; distinguish semantic parameter deltas, host-object deltas, metric deltas and visual differences. Preserve manual changes. `archjia_model_sync_preview` gives actual supported-box create/update/delete/conflicts; `pull` exports native bounds/transforms to a new source, with explicit adopt before changing its local baseline. This is limited box synchronization, not arbitrary BIM history. Native file snapshots and actual application Undo have different recovery scopes.

Canonical fingerprint v2 normalizes native enumeration while retaining geometry/style changes. A legacy baseline needs read-only pull review followed by explicit confirmed adopt; do not upgrade by silently accepting current state. Reopening a saved document can use archjia_model_sync_rebind only when all owned IDs/fingerprints match; it updates local binding history and cannot adopt edits. See [sync recovery](../../docs/model-sync.md).

Use `archjia_speckle_serialize` for an actual SDK local round-trip and `archjia_speckle_diff` for JSON property differences/hashes. Remote connect/send/receive require a real server and environment token; no token means AUTH_REQUIRED, and an uncertain remote write is never automatically retried. SDK JSON rail does not prove bundle-only server support. Read [backend routes](../archjia/references/current-workflows.md) and [backends.md](../../docs/backends.md). ArchJIA lifecycle snapshots restore managed code/config, not host models.

To restore, inspect the exact selected version and active document first. Do not close or replace unsaved work merely to implement a version switch.

For local SDK delivery packages, use the `handoff` route in [architecture tasks](../../docs/architecture-tasks.md). Retain explicit units, original payload, SDK content ID and separate file hashes; the package label does not convert numeric units. A local roundtrip or property diff is not a cloud send/version/receive result. Missing remote configuration stays `MISSING_CONFIG` / `NOT_EXECUTED`; only an explicitly authorized real test project can establish remote delivery.
