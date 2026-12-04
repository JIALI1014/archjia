# Continuous editing identity

Record semantic source IDs, actual native IDs and the process/document identity in each job. Re-read objects before changing them; a matching display name is not proof of ownership or an unchanged shape.

The `archjia_model_sync_preview/apply/pull/rebind` route supports `archjia-boxes/1` top-level semantic boxes. Source IDs map to persistent IDs with native attribute dictionaries, canonical v2 shape/style fingerprints, conflict checks and nonce receipts. Create, update and delete grants are separate. These guarantees do not extend to nested arbitrary geometry or a complete BIM model.

Rebind after reopening a saved document changes only local binding and requires exact source IDs, persistent IDs and fingerprints. It cannot adopt manual changes. A legacy fingerprint baseline requires read-only pull review and explicitly confirmed adopt. Read [sync behavior](../../../docs/model-sync.md).
