---
name: archjia-render
description: Capture actual ArchJIA host views and prepare or submit requested architectural visualizations, including ComfyUI jobs when that provider is reachable and its workflow models are available.
---

# ArchJIA rendering

Use when the user requests a host screenshot, standard view, effect image, render or concept visualization. Read [render contracts](references/render-contracts.md).

For SketchUp, use `archjia_capture_view` after reading its catalog schema. This new endpoint currently targets SketchUp only. The current view uses the user's actual camera; Front/Right/Top/Axon derive from geometry without a preexisting named scene. Do not require the user to create a scene merely for capture. The code preserves the camera/selected scene and verifies readback; report actual native acceptance separately from code or mock tests. For another host use its advertised native capture/export tool and its own schema. Verify the output file exists.

For image generation inspect `archjia_provider_status`. If ComfyUI is actually reachable, inspect `archjia_comfy_submit` and `archjia_comfy_history`. Submit only the requested API-format workflow; poll the returned job ID and inspect errors/output metadata. History does not download images. Display an image only after its real local output path is available and verified. Queued is not rendered. Do not download/install a heavy model or start a paid/external provider as a side effect of choosing a style.

ComfyUI installation, service reachability, workflow node support and a usable checkpoint are four separate checks. Installation may be in progress or complete; use actual returned state. A server with no required checkpoint cannot produce the requested AI image. For Pascal scenes use [the local Pascal aggregation route](../archjia/references/pascal-local.md) and its actual view/export tools; do not capture a different native host to stand in for the source.

If the provider/model is absent, finish a traceable job description and report the exact missing dependency. Never present a prompt or captured viewport as an AI-rendered result. Compare camera, crop, floor count, silhouette and openings against the source; label the result concept visualization.

When the requested deliverable is an offline concept image from a generated ArchJIA layout, use the local route in [architecture tasks](../../docs/architecture-tasks.md). `archjia_local_render_preflight` runs a private Cycles CPU probe; `archjia_local_render` rebuilds validated layout geometry and writes a new PNG without opening the user's Blender document. Only `IMAGE_READY` with verified image/receipt is a completed image. After an unknown timeout, inspect the existing job using `archjia_local_render_inspect_job`; do not resubmit. This is deterministic local 3D rendering, not AI generation or a physical-lighting certification, and does not replace a user-requested native screenshot.
