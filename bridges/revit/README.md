# ArchJIA Revit native adapter

Two independently implemented source adapters cover Framework and modern Revit runtimes. `Bridge.Framework.cs` has compiled against a Revit 2018 API and the Revit 2024 reference API; `Bridge.cs` has compiled against the five 2025–2027 API/runtime combinations below. Source availability, successful compilation, deployment, authenticated document read and native modeling acceptance are separate states. Revit live testing remains excluded from this delivery's acceptance scope.

| Revit year | Packaged own adapter runtime |
| --- | --- |
| 2018 | netframework (local SDK build) |
| 2024 | net48 |
| 2025 | net8.0 / net10.0 |
| 2026 | net8.0 / net10.0 |
| 2027 | net10.0 |

Other Framework-era versions require a matching local SDK build. No Autodesk API/UI DLL or application license is redistributed with these own adapters.

Prepare a version-specific local DLL, manifest and adjacent configuration:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./bridges/revit/build.ps1 -RevitInstallDir 'C:\Program Files\Autodesk\Revit 2026'
```

The build checks matching API/UI assembly versions. API majors 18–24 use the local Framework compiler; 25–27 require the actual `Revit.runtimeconfig.json` and a suitable .NET SDK. Runtimes alone cannot build a modern adapter. Generated files live under `deployment/<year>-<runtime>/`. Each `build-receipt.json` records the API version and hashes. The separately provided reference-build matrix contains only ArchJIA's compiled output, receipt, manifest and own dependency metadata for recipient deployment; a compiler/SDK is not needed to install an already matching compiled adapter.

`scripts/revit_runtime.py` reads executable/API VERSIONINFO and `Revit.runtimeconfig.json` without launching Revit. Runtime configuration takes precedence over year-only guesses; unsupported, conflicting or missing API metadata blocks selection. When configuration is absent, the numeric product version distinguishes 2025.5/2026.5 and later from earlier .NET 8 releases. Autodesk documents this transition in its [Revit .NET 10 requirements](https://help.autodesk.com/view/NAV/2026/ENU/?caas=caas%2Fsfdcarticles%2Fsfdcarticles%2FRevit--Requirements-for-products-affected-by-the-Microsoft--NET-10-transition.html). Explicit deployment can be previewed with:

```powershell
runtime/python/python.exe -B scripts/install_bridge.py --host revit --version 2026 --executable 'C:/Program Files/Autodesk/Revit 2026/Revit.exe' --dry-run
```

Build receipts resolve their own assembly/manifest relative to the packaged profile, never by following a developer's old absolute path. Installation verifies the source/assembly hashes, copies only the own adapter into a configuration-bound immutable `state/native/revit-slots` directory, and creates a manifest pointing to that recipient location. Its adjacent `bridge.json` is regenerated from the recipient's fresh project configuration; an archived developer credential path is not used. Component tracking preserves the previous owned manifest and refuses manual edits. A different existing `ARCHJIA_BRIDGE_CONFIG` environment override is reported for review rather than overwritten.

Install **only** the generated `ArchJIA.Revit.addin` into the matching per-user `%APPDATA%\Autodesk\Revit\Addins\<year>` directory. Its absolute assembly path must exist. The add-in reads an explicitly supplied `ARCHJIA_BRIDGE_CONFIG` or its adjacent `bridge.json`; the latter points to the project credential file and contains no token value. Existing plugins and global environment values need not change. Revit loads an installed manifest at its next startup; never close a user project for installation. The default loopback port is `19880`.

Socket workers authenticate and queue; all SDK work runs in `IExternalEventHandler.Execute`. Native writes require confirmed intent and exact PID/document-key plus explicit runtime/path binding. Project modeling additionally needs a saved, writable local RVT without an active transaction. Family, linked, cloud-path and read-only documents return explicit blockers.

Operations provide document/selection/type readback, levels, native walls/floors, movement/deletion and active-view PNG export. Each geometry change has one native transaction. Warning messages are returned; errors roll back. Deletion reports dependent element IDs. Persistent single-use write claims prevent task replay after a lost receipt or listener restart. Image export first writes a unique private temporary directory, validates a single new PNG, then moves it to the requested new path.

The 2018 DLL's successful SDK compilation is not live Revit acceptance. No Revit host was launched or user document modified during that build. Inspect `archjia_revit_bridge_status` and the actual project before claiming the software is connected or ready to model.
