# Architectural cameras, look development and visual QA

Adapted from the MIT Blender Core, Lighting & Look-dev and Asset QA instructions identified in ../UPSTREAM.json. No upstream execution scripts are bundled with this skill.

## Frame according to the architectural question

| Intended explanation | Image choice | Required context |
| --- | --- | --- |
| Overall massing and site relationship | Axonometric or controlled perspective | Site boundary/context and visible entrance |
| Elevation rhythm and floor datums | Orthographic view perpendicular to the facade | Direction, level marks and whether scale is calibrated |
| Spatial section and vertical circulation | Verified section geometry/drawing | Cut location/direction and source evidence |
| Interior depth and material experience | Eye-level perspective | Camera height, focal length and artificial/daylight intent |
| Assembly/material review | Close-up plus wider reference view | Affected assembly ID and a readable scale cue |
| Alternatives or modeling stages | Matched camera/crop | Revision/time and only intentionally changed properties |

For perspectives, level the camera or use lens shift to preserve verticals where appropriate. Start from a moderate architectural focal length and inspect distortion; do not reuse product/portrait focal lengths as a universal building preset. Orthographic output needs explicit bounds and known size before adding a scale bar.

Fit against the narrower output dimension, with margins for roofline, podium, landscape and captions. Check near/far clip ranges, aspect ratio and source camera restoration. Cropping cannot remove a defect that the presentation is supposed to explain.

## Establish a neutral look before atmosphere

Read scene units and actual material node/socket schemas in the installed version. Keep a neutral light/color-management comparison of important exterior and interior materials. Distinguish base-color images from non-color roughness/metal/normal data; verify paths, UV scale, material assignments and missing textures.

For an exterior, coordinate the chosen sun/HDRI direction with visible shadows and the stated design intent. A generic sky is concept lighting unless true location/date/orientation and a verified physical calculation were requested and provided. For interiors, check window openings, light entry and emissive/practical sources rather than increasing exposure to hide missing illumination.

Use broad reflected sources for reflective materials and inspect roughness/transmission at relevant viewing angles. Decide on one tone-mapping/exposure basis for comparisons. Keep lighting, render engine and version recorded when presenting material alternatives. HDRIs, textures and logos need their own source/license records if imported.

Upstream 5.x names such as render-engine, sky, compositor or geometry-node constants are not cross-version promises. Probe the actual API; prefer data access over context-dependent operators. Confirm context and outcomes when an operator is needed. Use evaluated mesh access with matching cleanup, and do not retain freed datablock references after a modifier operation.

## Visual checks in useful layers

1. Inspect counts, source IDs, dimensions/units and transform state for the targeted assemblies.
2. Review a neutral solid/material view, then a topology/normal diagnostic only where relevant.
3. Look for z-fighting, disconnected/floating pieces, inverted/inconsistent normals, degeneracy, unexpected holes, wrong material assignments, missing textures and unintentional intersections.
4. Match warnings to intent: open boundaries can be correct in schematic walls; separate structural members are not defects merely because they are separate. Do not impose game/3D-print manifold or triangle budgets on every building model.
5. Inspect the intended hero view and at least the views that expose its hidden risks: rear elevation, roof, critical interior or a representative facade opening.
6. Recheck only affected assemblies and shared dependencies after correction. Preserve the user's untouched geometry and parameter history.

A screenshot cannot prove exact clear dimensions or engineering performance. Mesh metrics cannot judge architectural experience. Use the evidence appropriate to the claim.

## Render and presentation handoff

Create a low-cost framing/material preview before a requested final render when resolution, noise or texture uncertainty is material. Inspect the image for blank output, clipping, texture scale, contact shadows, unwanted glare and denoising artifacts. Verify the written file's size/dimensions and actual receipt before saying ready.

For each presentation image carry source document/revision, image role, camera/direction, crop, output resolution, render/capture method, image path and any conceptual assumptions. Keep measured plans/sections separate from AI concept imagery. A D5 screenshot is usable as user-provided presentation evidence with its source noted, without claiming ArchJIA executed D5.

