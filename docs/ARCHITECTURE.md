# ArchJIA architecture

The source repository is for maintained adapters, task orchestration and reviewable skills. A Windows recipient bundle is a separate built artifact with separately licensed dependencies and machine-local setup.

| Directory | Responsibility | Evidence boundary |
| --- | --- | --- |
| `mcp/` | Local stdio tool broker and dispatch | A listed tool is not a host connection |
| `core/` | Native protocol, schema, plans, IDs, discovery and design-canvas service | Values and hashes do not certify construction compliance |
| `bridges/` | CAD, SU, Rhino, Blender, Revit and Adobe adapters | Each app/version requires a real loaded adapter and document read |
| `extensions/` | Drawing, layout, model coordination, editing, images and presentation tasks | Optional engines and native writes keep independent preflight |
| `skills/` | Task guidance, quality checklists and retained upstream licenses | More skills do not automatically make a model accurate |
| `providers/presentation/` | Maintained PPT layout adapter and pinned dependency metadata | Renderer installation and reader-layout checks are separate |
| `assets/` | Canvas/workbench UI, native edit scripts and distribution template sources | Templates are build inputs, not current acceptance reports |
| `scripts/` | Setup, deployment, maintenance, verification and distribution build entrypoints | Source-only clones need approved runtimes first |
| `tests/` | Unit, contract and integration test source | Most full-distribution tests require extra runtimes or SDKs |

```mermaid
flowchart LR
    A[User request] --> B[Current AI client]
    B --> C[MCP discovery and exact schema]
    C --> D[Read current document and source revision]
    D --> E[Preview and confirmed plan]
    E --> F[Native host adapter]
    F --> G[Readback and saved evidence]
    G --> H[Versioned drawing/model/presentation delivery]
```

The image-design path is intentionally separate: native screenshot/import → local canvas request → current client's actual image editor → new image card. A visual choice becomes a separate native-model request after the user accepts it. Screen pixels do not identify editable CAD or model objects.

D5 reception depends on the real supported sync/import path and the current project; it is not a general public bidirectional API. WPS/Adobe interfaces and exported artifacts also require independent native/reader checks. Timeout after a native write is an uncertain outcome: inspect receipts and the current document before recovery, and never replay blindly.

Do not commit machine state, projects, recordings, host installers, SDK binaries or provider credentials. The initial source export has no imported Git history. Future releases must correspond to an audited source tag, dependency pins and a separately verified artifact manifest.

## 0.10 · Project and delivery checks

The offline project form writes a versioned JSON brief. Both the CLI and the MCP server dispatch manifests to extensions/delivery_review.py. Six read-only checks cover the brief, model-space DXF, OBJ, revisions, measured dimensions and presentation evidence. Project rules travel with the selected input. A passing review does not grant write access to an application. [Workflow and examples](project-workflow.md)
