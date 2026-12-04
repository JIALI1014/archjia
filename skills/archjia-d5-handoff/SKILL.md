---
name: archjia-d5-handoff
description: Prepare and verify a D5 rendering handoff from a named SketchUp, Rhino, Blender or Revit document, collect real exported renders for architectural reports, and distinguish official LiveSync from ArchJIA native automation.
---

# ArchJIA D5 渲染与汇报交接

Use when the user requests D5 rendering, a D5 handoff or D5 images for a report. Resolve the project root from this skill. Read [handoff checklist](references/handoff.md); existing ArchJIA modeling/capture tools and the official D5 Sync are separate systems.

Inspect the requested source document through ArchJIA before a native change. Check the installed D5 product/version, GPU/driver requirements, and the matching official host Sync/LiveSync plugin. Use [D5 official model connection](https://docs.d5render.com/getting-started/d5-workflow/model-connection) and [downloads/version support](https://www.d5render.com/download) for the current matrix. Plugin files or an opened D5 window alone do not establish a live sync session.

Choose the recipient's available official sync/file route, preserving the source model and unrelated plugins. Prepare object/material naming, units, export scope, views and expected revision. Starting or changing a D5 session through UI requires the environment's actual desktop tool and the intended visible project. No D5 API, MCP endpoint or unattended UI capability is bundled by this skill. Never install another bridge to impersonate ArchJIA connectivity.

For SketchUp LiveSync, save the intended current SKP to the user's selected path before freezing document bindings. The inspected official plugin refuses a model without a saved path (`NOT_SAVE`) and an empty model. After the native modeling stage, preserve that path and save the intended revision as authorized; then use the plugin's Connect control and enable LiveSync in the actual UI. A persisted `LiveSyncOn` preference, toolbar visibility or successful launch alone is not proof a particular D5 project received the model. Observe a controlled source change in both applications and retain actual before/after evidence. Do not edit third-party preferences to manufacture a connected state.

An enabled extension registration does not prove its Ruby modules are loaded in the current SketchUp process. If read-only native inspection finds both `D5Converter` and `D5MeshSync` absent, resolve the actually installed official `d5_converter.rb` through the host's actual plugin directories, inspect its identity and load that existing entry once in the intended session. Preserve existing plugins and loading policies. If the modules are already present, do not blindly reload them; inspect the official UI/log and current connection instead. A successful module load remains separate from D5 receiving a model revision.

Verify the expected model revision, material assignments and at least one agreed camera in D5. Render the user's requested views with explicit resolution and output paths; if no executable/UI route is available, provide the concrete handoff steps and mark rendering unexecuted. Do not report a prepared scene or imported file as a completed render.

Collect only actual exported images. Record output hashes, camera/scene, source revision and render settings, then hand them to [design reporting](../archjia-design-reporting/SKILL.md) and [presentation](../archjia-presentation/SKILL.md). Do not infer engineering metrics from render appearance or silently upload models/assets.
