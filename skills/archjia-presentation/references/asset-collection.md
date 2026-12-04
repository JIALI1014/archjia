# Collecting architectural evidence

The presentation backend only reads local PNG/JPEG. It does not grant extra host access. Use discovery for the selected software and inspect the intended current document before taking a view or exporting. Preserve cameras, scene state, unsaved work and source files; never automatically retry an uncertain native submission.

| Source | Existing ArchJIA route | Evidence to retain |
|---|---|---|
| SketchUp | Discover `capture view`; `archjia_capture_view` supports current/front/right/top/axon through the authenticated bridge and restores camera/scene | Process/document identity, requested view, full output receipt; a named front view does not prove geographic north |
| Rhino | Discover `rhino capture view`; inspect the current document and exact selected tool schema | Projection type, display mode, chosen viewport, source document/version |
| Blender | Discover `blender capture view` / named views or actual local render preflight | Camera, viewport versus render, source model/version and actual render receipt |
| CAD | Use reviewed drawing/file jobs or current verified interactive route; export/plot the intended layout | Actual drawing/layout, units, paper, viewport and scale evidence; an SVG concept preview is not a native CAD plot |
| Derived plan/section/elevation | `archjia_link_prepare_drawing` with `drawing_mode: annotated`; see `docs/annotated-orthographic.md` | Source snapshot hash/IDs, cut/plane/view parameters, dimension sources; projections have stated occlusion and semantics limits |
| D5 | Use already available actual render images or an explicitly verified installed LiveSync route | Original render file, source host/model version, camera/material context; LiveSync presence alone does not establish ArchJIA control |
| Analysis/OpenBIM | Existing independent preflight and actual analysis/IFC reports | Parameters, units, engine/version, assumptions and real results; library installation is not simulation completion |

For local PDF pages, use `scripts/report_pdf.py preflight`, then `render --source ABSOLUTE_PDF --pages 1 2 --dpi 144 --confirmed`. Full and optional-interop include pinned pypdfium2/Pillow; core alone reports missing dependencies. The rasterizer runs PDFium in a short-lived child Python process, preserves source PDF bytes and records page indices, original page sizes, requested DPI, output pixel sizes and hashes. Retain this receipt with the original PDF source/hash. Encrypted or damaged PDFs are refused; at most 32 selected pages, 32 million pixels per page and 120 million pixels total are allowed, DPI 72–300. Lower DPI or select fewer pages when limits are exceeded.

DWG, PDF, IFC, SVG and arbitrary code are not accepted as direct PPTX image assets. PDF pages must first pass the separate explicit rasterization route above; DWG/IFC need their own verified export path. Do not silently convert unsupported sources or claim scale without a checked print route. Rasterizing a plotted page reproduces its appearance; it does not independently verify the drawing's native dimensions or final physical print scale.

## Review package

Collect a small deliberate set: site/context, primary floor plans, a section through the key spatial event, elevations relevant to envelope decisions, model process views, a few key rendered cameras and the necessary technical evidence. Ask only for sources that materially affect the requested review; do not block a concept presentation because it lacks construction documentation.

Every image's spec entry records a stable `id`, local `path`, `kind`, factual `caption`, and `source`. Add `view` and `scale_note` for drawings. `source` should name the original model/drawing/version and capture/export method or the external source URL/license. The job copies exact image bytes and records SHA-256 in `sources.json`; the manifest establishes file identity, not the truth of its content.

Do not replace live project images with generated images to hide missing work. Label generated image concepts, stock/reference photographs, demonstration screenshots and actual model output distinctly. Obtain permission for external uploads separately; the offline presentation workflow makes no network requests.
