# ArchJIA SketchUp bridge

## Self-contained RBZ and local pairing

Build a new package with `runtime/python/python.exe -B scripts/build_sketchup_rbz.py --output ABSOLUTE_NEW.rbz`.
It contains the extension loader, complete native bridge, pairing logic and notices. No fixed project directory,
credential value, private state, user model or Python runtime is included. The bridge code continues to work from
the installed SketchUp Plugins directory when the original project source directory is moved or unavailable.

Authentication and reviewed script roots remain local. Declare pairing with:

```powershell
runtime/python/python.exe -B scripts/build_sketchup_rbz.py --pair NEW_PROJECT_DIRECTORY
runtime/python/python.exe -B scripts/build_sketchup_rbz.py --pair NEW_PROJECT_DIRECTORY --confirmed
```

The first command only reviews. The second writes a JSON pointer at
`%LOCALAPPDATA%/ArchJIA/sketchup-pairing.json` on Windows or
`~/Library/Application Support/ArchJIA/sketchup-pairing.json` on macOS. Set
`ARCHJIA_SKETCHUP_PAIRING_FILE` to select another explicit local pointer. The pointer names the project's
native configuration; its credential stays in the project's existing private token file.
An unpaired extension does not open a listener or modify a model. SketchUp's Extensions menu also offers
“ArchJIA Bridge → Pair with local project…” and “Start paired bridge”.

For a moved project, copy the entire project first, then run from the new directory:

```powershell
runtime/python/python.exe -B scripts/build_sketchup_rbz.py --pair NEW_PROJECT_DIRECTORY --migrate-from EXACT_OLD_PROJECT_DIRECTORY --confirmed
runtime/python/python.exe -B scripts/setup.py --skills
```

The migration rebases only that declared project's token path and script-root prefixes, preserves credentials
and port overrides, and backs up replaced config/pairing files. The old project is unchanged. Setup refreshes
project MCP paths at the new location. Re-pairing never stops an active bridge or closes a document;
`RESTART_REQUIRED` means the currently running bridge still belongs to the previous pairing.

## Explicit session startup

When a new SketchUp session needs an explicit entry, the project launcher passes
`-RubyStartup ABSOLUTE_PROJECT_ROOT/bridges/sketchup/start.rb` to SketchUp. This
small entry loads the local bridge and pairing modules only when they are not already
defined, then schedules the paired listener on SketchUp's UI timer. An existing
listener stays intact, including its configuration, request history and document.
Unpaired or invalid configuration never edits a model or resets a credential.

This route leaves the Plugins directory, other extensions and application loading
preferences unchanged. It can establish the ArchJIA session when the host's default
plugin scan fails, but does not repair or certify that scan. An existing SketchUp
process must be attached and inspected; the launcher never silently reopens it.
The eight-member portable RBZ remains independent of this project-only entry.

SketchUp's maintained [extension development project](https://github.com/SketchUp/sketchup-extension-vscode-project)
documents the `-RubyStartup` switch. A real authenticated document read is still
required after launch before reporting the session ready.

## Explicit portable-project and CLI import

`scripts/compat_import.py project SOURCE_MANIFEST --output NEW_DIRECTORY` reads a selected portable
project schema `0.1` and copies its model, requirements, site CAD and legal reference files into a new
`archjia-project/1` project. Original files and geometry bytes remain unchanged. The receipt keeps source
hashes and original provider preference; it does not turn old output logs into fresh native execution evidence.

The old project commands can be used explicitly through:

```powershell
runtime/python/python.exe -B scripts/compat_import.py cli -- check SOURCE_MANIFEST
runtime/python/python.exe -B scripts/compat_import.py cli --import-to NEW_DIRECTORY -- run SOURCE_MANIFEST --stage build --plan
runtime/python/python.exe -B scripts/compat_import.py tool sketchup_get_scene_info --dry-run
```

Running an old manifest requires an explicit destination import. Tool-name translation preserves actual
arguments and the current broker's schema, confirmation, script-hash and document checks. No old broker,
plugin or generated script is executed; a former script header is not rewritten to bypass review.

## Native bridge contract

`bridge.rb` is an independently implemented SketchUp Ruby adapter for `archjia.bridge/1`. Loading it defines the module; it does not open a listener, change the active model, or save a document.

Load from a trusted main-thread Ruby entry point and start explicitly:

```ruby
load 'F:/ArchJIA/bridges/sketchup/bridge.rb'
ArchJIA::SketchUpBridge.start('F:/ArchJIA/state/native/bridge.json')
```

The configuration contains `protocol`, `token_file`, `script_roots` and `endpoints.sketchup.{host,port}`. The host must be `127.0.0.1`; the default independent port is `19877`. A second isolated SketchUp process can use a separate configuration and port for acceptance. `stop` closes only this adapter's listener and UI timer.

Every connection carries one newline-terminated UTF-8 JSON request with `protocol`, unique `request_id`, `token`, `method`, `params`. Responses carry the same protocol and request ID, `ok`, then `result` or `error.{code,message}`. Requests are bounded to one MiB. A fixed socket worker pool authenticates and queues work; the UI timer alone touches SketchUp SDK objects. Queue expiry cancels undispatched work. A response timeout can leave an executing write's outcome uncertain and must never trigger automatic replay.

Read methods: `bridge_status`, `get_document_info`, `get_scene_info`, `get_selection`, `extract_model`.

Write methods: `create_box`, `transform_entity`, `set_material`, `delete_entity`, `export_scene`, `capture_view`, `run_script`. Each requires `params.confirmed=true`, plus `expected.process_id` and `expected.document_key` from a fresh document read. All writes reject active group/component edit contexts. Request IDs are single use within the bridge session, including failed requests. The bridge stops accepting requests after ten thousand IDs until restarted, instead of forgetting a previous write ID.

The `archjia-sketchup-open-session/2` document key is SHA-256 of `[Process.pid, model.object_id, open_session_nonce, normalized_document_path].join("\0")`. The nonce is random process memory, never stored in the SKP. An identity hash holds the actual Model wrapper; equal paths/GUIDs or recycled numeric object IDs cannot adopt another document. The application observer rotates the session on New/Open (including same-wrapper/same-path reopen); save observers rotate it when the normalized path changes. Save As A→B→A therefore does not revive the original A key. A normal edit and Save to the same path preserves the binding. A new process or bridge session obtains a fresh nonce. Path normalization expands path segments, uses forward slashes, and folds case on Windows.

`Model#guid` is returned separately as informational `model_guid`; it is not part of document identity. SketchUp documents that the GUID changes after a modified model is saved, so including it in the key would reject ordinary Save or a D5-triggered save as `DOCUMENT_CHANGED`. See the [official Model GUID contract](https://ruby.sketchup.com/Sketchup/Model.html#guid-instance_method), [application lifecycle callbacks](https://ruby.sketchup.com/Sketchup/AppObserver.html) and [model save callbacks](https://ruby.sketchup.com/Sketchup/ModelObserver.html). Application observation is required before serving the listener; missing observer support fails explicitly. `onCloseModel` provides additional cleanup on SketchUp 2027+, while New/Open notifications provide invalidation on earlier supported versions.

This remains exact process/document binding, not a geometry fingerprint. Geometry mutations, source hashes and native readback have their own checks. After upgrading from the older GUID-based recipe, inspect the current document again and use a new reviewed workflow binding; do not rewrite an already submitted journal to bypass its outcome checks.

Script execution requires an existing Ruby file within a configured owned root, exactly matching SHA-256, UTF-8 and the first line `# Generated by ArchJIA`. Reviewed code is evaluated directly; syntax errors, runtime errors and nonstandard exceptions are explicit failures. A script can mutate the model; its detailed modeling receipt remains authoritative. No automatic undo/save is inferred for arbitrary scripts.

Box/transformation/material/deletion operations run in one native undo operation. Existing materials with different color/opacity are refused so a request cannot implicitly recolor unrelated entities. Exports and captures refuse existing files. Standard capture directions restore the camera; two-point/match-photo cameras support current capture. No named scenes are created. Exports depend on installed edition/API support; `.skp` requires `Model#save_copy`.

Extraction returns `archjia-snapshot/1`, millimetres and world-space face outer loops, holes and edge endpoints. Nested instance transforms are applied. Hidden entities and invisible tags are omitted; extraction is not a render-visibility engine and does not apply section-plane clipping or style filters. Limits fail the entire snapshot rather than silently returning partial geometry.

Read-only self-test:

```ruby
load 'F:/ArchJIA/bridges/sketchup/self_test.rb'
ArchJIA::SketchUpBridge::SelfTest.run
```

This validates authentication, binding, duplicate IDs, UI-thread enforcement, reviewed script roots/hash/header and accurate syntax/runtime failures. It writes only temporary test files and does not edit the active model. Real SDK geometry/export/capture acceptance must be recorded separately.

SDK references: [UI timers](https://ruby.sketchup.com/UI.html#start_timer-class_method), [model operations and export](https://ruby.sketchup.com/Sketchup/Model.html), [entities](https://ruby.sketchup.com/Sketchup/Entities.html), [image capture](https://ruby.sketchup.com/Sketchup/View.html#write_image-instance_method).
