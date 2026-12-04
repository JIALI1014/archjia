---
name: archjia-blender-visuals
description: Plan architectural Blender cameras, lighting, materials and multi-view visual checks for renders or presentation assets, using the existing ArchJIA host route and the actual installed Blender version.
license: MIT
---

# ArchJIA Blender architectural visuals

Use for architectural look development, consistent render comparisons, multi-view review and image handoff. This skill adds guided visual decisions; it does not install Blender, another MCP bridge, GPU drivers, HDRIs or model weights.

Read [architectural visual workflow](references/architecture-visuals.md) for camera, material and image-quality decisions. The upstream knowledge targets Blender 5.2+/5.3. Treat its API changes as version-specific reference, not proof of compatibility with the recipient's Blender. Discover actual version, available enum/node properties, render engine and current document before authoring a native script.

Use the current ArchJIA route: `runtime/python/python.exe -B scripts/discover.py search "Blender capture render"`, describe selected tools and refresh `status blender`. For an authorized separate background scene use the project's documented Blender job route. Read [rendering](../archjia-render/SKILL.md) for provider/local-render distinctions and actual output verification.

- Separate measured orthographic views from illustrative perspective renders. Preserve orientation, units, model revision and camera metadata.
- Establish neutral material/lighting checks before choosing atmosphere. Compare important materials in both a diagnostic view and the intended hero lighting.
- Review silhouette, openings, contacts, face normals, duplicate/coincident surfaces, textures and clipping with more than one view. Tune tolerances to the scene scale; an intentional open facade or separated assembly is not automatically defective.
- Keep geometry correction separate from image creation. An image request does not grant permission to globally apply transforms, reverse all normals, delete hidden meshes, reset the scene or replace the user's camera settings.
- Inspect the actual resulting PNG/render and native receipt. A queued render or imported `bpy` module is not a finished image. Include unresolved visual issues in the handoff.

For D5, use a separately verified export/LiveSync or user-supplied D5 image route; this skill does not expose a D5 controller or certify a Blender-to-D5 live connection.

[Provenance](UPSTREAM.json) retains the MIT source and scope of adaptation. Upstream script runners, look-dev collection replacement and Blender-MCP commands are deliberately absent; native writes continue to use ArchJIA's document-bound workflow.

