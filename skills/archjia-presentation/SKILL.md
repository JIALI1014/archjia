---
name: archjia-presentation
description: Plan, design and build complete architectural scheme presentations from reviewed local CAD drawings, model views, renders and analysis; includes slide styling, editable PPTX, speaker notes and source checking.
---

# Architectural presentations

Use for a complete design review, studio crit, client proposal or technical presentation. Resolve the ArchJIA root two levels above this skill. Read [story and visual design](references/story-and-design.md) to choose the argument and slide hierarchy; read [asset collection](references/asset-collection.md) for the actual source software in use. Cover site, concept, drawings, modeling, spatial/material decisions, render evidence, technical basis and conclusion as relevant to the user's stage and audience. Do not require every topic in every presentation.

Use the local offline backend:

1. `runtime/python/python.exe -B scripts/presentation_workflow.py preflight`. Core packages need the matching optional-scene payload; no global Node fallback is used.
2. `template --confirmed` creates an editable full-scheme example specification and example images in a new job. Its images are clearly labeled bundled examples, not the user's design.
3. Replace the JSON brief, slides and asset paths with the user's reviewed materials. `plan --spec ABSOLUTE_JSON` is read-only; missing assets block generation. Read [schema and layouts](references/specification.md) as needed.
4. `build --spec ABSOLUTE_JSON --confirmed` creates a new PPTX, speaker notes, image/source manifest and HTML content review. An existing output directory is refused. `--output-dir NEW_ABSOLUTE_DIRECTORY` is optional.
5. `validate --path ABSOLUTE_PPTX` checks OOXML, media relationships, notes, editable text and slide-boundary geometry. Open and inspect the PPTX in a real slide renderer for font substitution, crowded text, unreadable linework and cropping. The HTML companion is not a PowerPoint render.

The backend uses fixed PptxGenJS 4.0.1, bundled Node, local PNG/JPEG images and native editable text/tables/callouts/notes. It does not automatically capture a software document, interpret native CAD/BIM geometry, render a model, upload files or call a model API. Use the existing verified ArchJIA routes for those upstream tasks, with current document identity and the user's requested writes. For a local PDF drawing/report, use `scripts/report_pdf.py preflight`, then `render --source ABSOLUTE_PDF --pages 1 2 --dpi 144 --confirmed`; it needs full or the matching optional-interop dependencies and writes selected pages into a new job. Record the PDF receipt/hash and original page indices as image sources. Encrypted, damaged or excessive pages are refused; rasterization does not prove drawing scale. Keep `source`, `kind`, captions and scale evidence with each image. A screenshot is not a proof of CAD dimensions, physical print scale or energy/daylight compliance.

Build with `black-gold` for brand presentations or `white-paper` for drawing-dense reviews. Keep drawing images contained at their original aspect ratio. Choose a dominant visual, show comparable alternatives at consistent views and state missing evidence. Shorten or split dense content instead of reducing it to unreadable text. Speaker notes should explain what to point at, the design reason and its evidence, not merely repeat slide text.

`standard-case --confirmed` creates two real nine-slide local example decks and independent structural receipts. It does not certify client/PowerPoint rendering, real user capture or architectural design quality. PptxGenJS and its dependencies retain their licenses in `providers/presentation`.
