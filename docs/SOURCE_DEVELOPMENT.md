# Source development scope

This is a local review candidate, not the Windows beginner installer. It intentionally contains no runtime executable, host SDK, installed optional dependency, token, active document or project model.

With an existing Python 3.13 interpreter, basic offline checks are:

```text
python -B scripts/check_source_release.py --check-only
python -B scripts/archjia.py --list-tools
python -B scripts/discover.py search "Rhino screenshot"
python -B -m unittest discover -s tests -p test_source_checker.py
```

These commands do not deploy plugins or certify any running application. The source-only check and catalogue have been tested locally; the full 983-test Windows distribution suite has separate prerequisites and is not claimed here.

The existing Windows setup and GUI helpers expect an approved CPython 3.13 runtime at runtime/python/python.exe, and some jobs also expect Node, Pillow, interop packages or locally supplied commercial SDKs. Provision those from verified official artifacts and their matching licenses. Do not copy a developer's runtime/state or use an unreviewed installer. A fully reproducible source-to-beginner-bundle bootstrap remains a pre-release task; double-clicking Install ArchJIA.cmd in a source-only clone is not the supported beginner path.

For the presentation adapter, providers/presentation/package-lock.json pins the JavaScript dependencies; installing them is a separate explicitly reviewed step, not performed by source checks. Revit bridge compilation requires separately installed, correctly versioned SDK assemblies. Optional engines and image-model accounts remain optional and separately verified.

Initial export integrity can be checked using --verify-export. It is a byte inventory for this initial candidate, not a permanent restriction on contributors; regenerate it with an independently reviewed release process after future changes. --release intentionally exits 2 while PUBLICATION_REVIEW.json contains pending gates. Updating a JSON flag is not evidence of legal clearance.
