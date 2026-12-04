---
name: archjia-efficient-workflow
description: Discover ArchJIA tools and load only the schemas and references needed for a modeling task; use for repeated local modeling, targeted diagnostics and bounded architectural context.
---

# ArchJIA efficient workflow

Resolve the project root two levels above this skill. Keep the user's target software and task; context savings do not authorize a different host or weaker verification.

The project MCP can advertise four small gateways with `ARCHJIA_TOOL_PROFILE=discovery`: `archjia_discover_tools`, `archjia_describe_tools`, `archjia_inspect_host`, and `archjia_execute_tool`. The complete registry remains callable through the validated execution gateway; the server's default profile remains the complete catalogue for existing clients.

Search with the host and action, such as `SketchUp screenshot`, then request complete schemas only for the selected names. Obtain the intended host's fresh identity with `archjia_inspect_host`. Execute the selected tool through `archjia_execute_tool` using `tool_name` and its exact `arguments`. Read/write confirmation and document binding apply to the target tool as usual. Discovery and schema reads never perform modeling.

For local CLI work, use `runtime/python/python.exe -B scripts/discover.py search "SketchUp screenshot"`, then `describe TOOL_NAME`, or `status sketchup`. These avoid printing every schema and probing every provider. `context "TASK" --host sketchup --context-chars 4000` returns a bounded set of maintained file pointers, hashes and excerpts. Read the relevant full skill before executing; excerpts are pointers, not a replacement for its operational contract. [Details and measurements](../../docs/token-efficiency.md).

Reuse static schemas/reference content only while their hashes match. Always refresh document identity, selection and relevant geometry before a dependent edit. Native outputs, warnings, errors, IDs and uncertain outcomes are never cached or cut to fit a context budget. Do not replay an uncertain write, round geometric coordinates to save text, omit conflicts, or hide missing licenses/backends.

Use deterministic local validation, structured source files and reviewed native batches where the task supports them. Store complete receipts on disk and carry their path, hash, outcome and unresolved issues forward. Read changed sources or specific receipt fields when needed; avoid reloading whole histories. Do not send project data to a remote compression service for this workflow.

Actual model-usage comparisons are separate from `measure`'s static bytes. Use `scripts/token_benchmark.py preflight`, then an explicitly configured model and authorized `run --model MODEL --confirmed` only when real API usage is requested; it incurs provider usage. Read [architecture tasks](../../docs/architecture-tasks.md). Without API configuration report `MISSING_CONFIG`, with no actual-usage or cost-saving percentage. Mock response tests verify collection and no-replay behavior only, never provider token savings.
