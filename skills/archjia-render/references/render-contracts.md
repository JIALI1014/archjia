# View and render evidence

Capture the user's intended native document through its advertised host tool. SketchUp standard views derive from model bounds and restore the camera; current capture uses the actual camera. Verify the returned native receipt and a nonempty image with the requested dimensions. Read [native adapters](../../archjia/references/native-bridges.md) for host differences.

For a requested AI image, create a job record containing the source image path/SHA-256, host/document/camera identity, desired style, geometry constraints, provider/workflow/model, output location and current execution state. This record can be prepared locally without claiming image generation has run.

ComfyUI submission needs a reachable service, supported API-format workflow and its required models. Record the returned prompt ID, inspect history/errors and verify the final output path. A queued workflow is not a rendered file; history metadata alone does not download it. Missing models or services are concrete blockers, while capture/brief preparation can still be delivered.

Compare the output with its source for camera/crop, silhouettes, floor count and openings. AI visualization may alter geometry and does not establish dimensions, native model validity or design compliance. Preserve original source images.
