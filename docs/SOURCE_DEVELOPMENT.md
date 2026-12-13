# Source development scope

The 0.10.0-preview repository contains source code and a standalone offline project form. It intentionally contains no runtime executable, host SDK, installed optional dependency, token, active document or project model.

With an existing Python 3.13 interpreter, basic offline checks are:

```text
python -B scripts/check_source_release.py --check-only
python -B scripts/delivery_review.py docs/project-examples/learning.json
python -B -m unittest discover -s tests -p test_project_brief.py
python -B scripts/archjia.py --list-tools
python -B scripts/discover.py search "Rhino screenshot"
python -B -m unittest discover -s tests -p test_source_checker.py
```

These commands do not deploy plugins or certify any running application. The source-only check and catalogue have been tested locally; the 1,053-test Windows distribution suite was run separately in the maintained environment.

The existing Windows setup and GUI helpers expect an approved CPython 3.13 runtime at runtime/python/python.exe, and some jobs also expect Node, Pillow, interop packages or locally supplied commercial SDKs. Provision those from verified official artifacts and their matching licenses. Do not copy a developer's runtime/state or use an unreviewed installer. A fully reproducible source-to-beginner-bundle bootstrap remains a pre-release task; double-clicking Install ArchJIA.cmd in a source-only clone is not the supported beginner path.

For the presentation adapter, providers/presentation/package-lock.json pins the JavaScript dependencies; installing them is a separate explicitly reviewed step, not performed by source checks. Revit bridge compilation requires separately installed, correctly versioned SDK assemblies. Optional engines and image-model accounts remain optional and separately verified.

Source export integrity can be checked using --verify-export. It is a byte inventory for the tagged source snapshot, not a permanent restriction on contributors; regenerate it with an independently reviewed release process after future changes. --release intentionally exits 2 while PUBLICATION_REVIEW.json contains pending gates. Updating a JSON flag is not evidence of legal clearance.

## Local checks

Open [the project form](project-start.html) from the extracted directory. You can edit and export a brief without an API account. For the Python entry point, run the commands above from the repository root. The project brief and OBJ reviews use local files. The DXF review checks for the full Windows helper environment, including runtime/python/python.exe and runtime/interop-site/ezdxf. A missing runtime is a blocked check.

The Windows distribution notes in docs describe an independently provisioned full package. The source snapshot leaves out project files, local state, bundled dependencies and license-restricted host components. See [dependency metadata](../DEPENDENCY_INVENTORY.json) and [release review](OPEN_SOURCE_RELEASE_CHECKLIST.md).
