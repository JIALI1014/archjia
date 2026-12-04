# Native adapter routing

ArchJIA uses `archjia.bridge/1` NDJSON requests with unique request IDs and a separate local token in `state/native/bridge-token`. Configuration is `state/native/bridge.json`. The default IPv4 loopback ports are SketchUp 19877, Rhino 19878, Blender 19879 and Revit 19880; isolated acceptance instances may use explicit separate ports. A port accepting TCP is not proof of a protocol handshake or a usable document.

| Host | Project adapter | Document and execution boundary |
| --- | --- | --- |
| SketchUp | `bridges/sketchup/bridge.rb` | UI timer dispatch; mm converted to internal inches. Writes bind PID/document key and reject component edit contexts. Read [adapter contract](../../../bridges/sketchup/README.md). |
| Rhino | `bridges/rhino/bridge.py` | Host UI dispatch; document units are converted explicitly. Ordinary edits bind PID/document key even in unsaved documents; reviewed scripts additionally require runtime serial and saved path. |
| Blender | `bridges/blender/bridge.py` | App timer dispatch; scene units and object context matter. Native mesh objects do not establish BIM semantics. |
| Revit | `bridges/revit/Bridge.cs` | Version-matched Revit API/runtime and ExternalEvent transactions. Source readiness without a compiled installed add-in is not a live connection. |
| CAD | `bridges/cad/worker.ps1` or `scripts/cad_file_job.py` | STA COM attaches to an existing CAD document. The separate file route uses a reviewed input and signed Core Console executable; it creates private DWG/DXF/PDF output without an interactive COM connection. Select the requested backend explicitly. |

The client performs a fresh document read before writes and includes `expected.process_id` plus `expected.document_key`. Host-side validation rejects a changed document. Runtime scripts require an owned configured root, matching SHA-256, explicit confirmation and the ArchJIA header; they are reviewed code, not sandboxed content. Never replay an uncertain mutation automatically.

Three public SketchUp script entry points (`archjia_sketchup_run_archjia_script`, `archjia_sketchup_run_modeling_script`, `archjia_sketchup_run_script`) resolve to the same native `run_script` method. Read the advertised tool schema; public tool names and native wire methods are separate namespaces.

SketchUp's `archjia-sketchup-open-session/2` binding remains stable when the same open model is edited and saved to the same normalized path. `model_guid` is saved-revision information, not document identity. Lifecycle observation, the actual Model wrapper, a memory-only nonce, PID and normalized path distinguish New/Open, Save As and restart; inspect a fresh identity after an upgrade. Geometry hashes/readback remain separate. See the [adapter identity contract](../../../bridges/sketchup/README.md).

Keep unrelated host plugins, ports and configurations intact. Bridge installation/loading may require the actual host UI or a matching SDK build. Native handshakes and document reads must be tested after deployment. For current provider and optional backend routes read [current workflows](current-workflows.md).
