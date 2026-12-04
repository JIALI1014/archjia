# ArchJIA local Pascal aggregation

ArchJIA installed Pascal CLI 1.1.4 and verified a real local MCP handshake advertising 89 tools at acceptance time. This is distinct from importing the two MIT skills. It does not create a hosted account or upload a local model.

1. Call archjia_pascal_status to inspect the actual local runtime/service. Status alone does not open a connector or reset a scene.
2. Catalog and scene calls require a **persistent MCP broker session**. The one-shot CLI refuses them. The upstream connector resets the active in-memory scene on its first connection: safeguard existing Pascal work and obtain explicit user intent for a new/reset private Pascal session before passing `reset_active_scene:true, confirmed:true` to archjia_pascal_tools or the first archjia_pascal_call. General setup or modeling permission does not authorize that reset. Do not initialize merely to inspect the catalog without this intent.
3. Reuse the same cached session for catalog and modeling; no repeat reset authorization is needed there. A lost/uncertain session must not be automatically reopened or a mutation replayed. Read the actual catalog, which defines this installed release's supported parameters. Forward through archjia_pascal_call with tool and arguments; non-readOnly work requires confirmed=true for the user's actual requested mutation/output. `get_project_status` can switch the active scene and also requires confirmed=true.
4. Read the intended scene before editing, validate the result, then use advertised persistence/view tools. Return only an actual editor URL supplied by the server, if any.

Example wrapper shape **after an explicitly authorized first initialization**, in the reused persistent session (verify the tool/arguments in its live catalog):

```json
{"tool":"get_scene","arguments":{}}
```

Do not assume this sample name exists without checking the catalog. An unavailable resource such as pascal://agent-guide must not be fabricated; obtain the actual advertised guide/tools. Do not silently redirect an existing Rhino/SketchUp model into Pascal. Native host PID/document binding and Pascal scene IDs are different identities.

MCP host sampling is not implemented by this adapter; sampling-dependent image calls return unsupported. Remote images/assets/uploads require separate explicit `allow_network:true` intent. A loopback MCP transport does not make upstream tool execution offline; do not infer network/upload permission from modeling or setup consent.

The upstream pascal-3d/furniture-fit bodies and linked references remain version-pinned. Their named operations, measured-evidence requirements and account/privacy boundaries apply when the actual server supports them. Version differences mean an upstream feature can be unavailable locally. A successful 89-tool handshake alone is not a persisted scene or a completed furniture assessment.

