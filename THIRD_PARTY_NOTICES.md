# Third-party components

ArchJIA's own additions use Apache-2.0. This package also contains independently licensed components; their licenses remain in their distributions.


- CPython and its bundled libraries: Python Software Foundation License and component licenses under `runtime/python`.
- Node.js 24.22.3 (Windows x64 distribution): MIT and the embedded component licenses in `runtime/node/LICENSE`. Official artifact URL, archive SHA-256 and extracted-member hashes are retained in `runtime/node/source.json`.
- IfcOpenShell: LGPL-3.0-or-later, installed distribution under `runtime/site-packages`.
- Pascal CLI 1.1.4 and imported skills/references: MIT, notices and source pins retained in `runtime/pascal` and `skills/upstream-lock.json`.
- Native solid-operation reference: zinin/sketchup-mcp2, MIT, full notice retained in `assets/native_edit/edit.rb`.
- Honeybee and related engineering libraries: each distribution's license, including AGPL-3.0 for Honeybee; full copies and pins in `runtime/backend-licenses` and `runtime/backends-lock.json`.
- Speckle SDK: Apache-2.0 and bundled component licenses.
- ComfyUI source: GPL-3.0 in `providers/comfyui/LICENSE`; optional runtime installation is separate from source availability.
- npm 11.6.2: Artistic-2.0 plus dependency notices under `tools/npm`.
- PptxGenJS 4.0.1: MIT, upstream https://github.com/gitbrent/PptxGenJS, pinned tag/commit and content hashes in `providers/presentation/source-lock.json`; original license in `providers/presentation/LICENSE-PptxGenJS.txt`. Its npm dependencies retain their own metadata and notices, with exact versions in package-lock.json. ArchJIA's offline layout adapter is separate from the library.
- SketchUp Architect design guidance by Mentat-Uran: MIT, https://github.com/Mentat-Uran/sketchup-architect-skill; fixed source, original license and adapted-file changes in `skills/archjia-sketchup-design/UPSTREAM.json` and `LICENSE`. No upstream host executor or bridge is shipped by this adaptation.
- Blender Agent Skills by EL4CTEO: MIT, https://github.com/EL4CTEO/blender-skills; selected architectural camera, lighting and QA guidance adapted in `skills/archjia-blender-visuals`. Original license, fixed commit/source hashes and API/version limits remain with the skill. Importing guidance does not certify native host behavior.
- SlideSage by Ved Raut: MIT, https://github.com/vedraut/slidesage; narrative and visual-design guidance adapted in `skills/archjia-slide-design`. Original license and fixed source/changes retained in its UPSTREAM.json. Its separate renderer and animation injectors are not shipped.
- ezdxf 1.4.5: MIT, upstream https://github.com/mozman/ezdxf; distribution notices retained under `runtime/interop-site/ezdxf-1.4.5.dist-info`.
- pypdf 7.1.1: BSD-3-Clause, upstream https://github.com/py-pdf/pypdf; license retained with the isolated wheel distribution. Used for text-PDF requirement candidates; scanned drawings still require OCR.
- pypdfium2 5.15.2: BSD-3-Clause/Apache-2.0 and the separately retained PDFium component notices, upstream https://github.com/pypdfium2-team/pypdfium2. Pillow 13.0.0: MIT-CMU and component notices, upstream https://github.com/python-pillow/Pillow. Used for local PDF-page rendering; exact official wheel URLs/SHA-256 and dependency metadata are retained in `runtime/interop-lock.json`, with original licenses/RECORD under `runtime/interop-site`. No OCR or semantic CAD reconstruction is implied by page rendering.
- IfcTester 0.9.0: LGPL-3.0-or-later, upstream https://github.com/IfcOpenShell/IfcOpenShell/tree/v0.9.0/src/ifctester; distribution notices retained under `runtime/interop-site/ifctester-0.9.0.dist-info`. Only the tested Python IDS engine is provisioned; optional web, BCF and spreadsheet applications are not provisioned.
- Interoperability dependencies fonttools, xmlschema, elementpath, pytest, iniconfig, packaging, pluggy, pygments and colorama: their own distribution licenses and notices under `runtime/interop-site/*dist-info`. Exact versions, official wheel URLs and SHA-256 pins are recorded in `runtime/interop-lock.json`.

CAD, SketchUp, Rhino, Revit and Blender applications and their SDKs remain separately licensed. Revit bridge builds require matching locally installed Revit SDK assemblies. No model weights or commercial host licenses are included.

Third-party source and binary provenance are recorded in the release SBOM and the respective component manifests. Component notices remain with their actual selected payloads; no third-party work is relabeled as exclusively authored by ArchJIA.

## Quality skills added in 0.4.9

Each adapted skill retains its original LICENSE and fixed UPSTREAM.json, with repository, commit, source-file hashes and ArchJIA changes. New local quality scripts and examples are identified separately in those modification records. The retained source notices are included in the package SBOM. See docs/github-skill-selection-20261130.md.

## Source candidate scope

This source-only candidate excludes bundled runtimes, installed engines, node_modules, host SDK binaries, models and private state. Entries above describe the maintained full distribution and do not mean those binaries are included here. Use DEPENDENCY_INVENTORY.json to distinguish excluded optional components. Preserve actual included licenses and fixed skill sources. Apache-2.0 applies only where the rights holder may grant it; it does not replace third-party licenses. Historical foundation notices and applicability limits remain in licenses/historical-foundation.
