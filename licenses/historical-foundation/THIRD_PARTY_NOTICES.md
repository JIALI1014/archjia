# Third-party boundary

ArchFlow Studio's bundled CAD adapter, MCP stdio server, SketchUp Ruby bridge, deployment scripts, validators, and generators are ArchFlow source code licensed under Apache-2.0. No third-party SketchUp MCP implementation or RBZ is bundled.

ArchFlow interoperates with user-supplied applications through installed automation or file interfaces. AutoCAD, AutoLISP, Autodesk, SketchUp, Trimble, BricsCAD, ZWCAD, GstarCAD, D5, Twinmotion, Windows, macOS, Apple, and Codex are products or trademarks of their respective owners. ArchFlow does not bundle those applications or their licenses.

The Windows 0.3 preview bundles the official CPython 3.13.16 x64 embeddable runtime, downloaded from python.org and verified against its pinned SHA-256. Copyright Python Software Foundation and contributors; PSF License Version 2 and included third-party terms are in `payload/archflow-studio/runtime/python/LICENSE.txt`. The payload inventory is included in the SPDX SBOM.

The ArchFlow Revit bridge bundles Newtonsoft.Json 13.0.3 (James Newton-King and contributors), under the MIT license. Its license is in `skills/archflow-studio/assets/revit-addin/lib/Newtonsoft.Json.LICENSE.md`. Autodesk Revit API reference assemblies used to compile the bridge are build inputs and are excluded from this distribution. At runtime the bridge uses the user's installed Revit APIs. Rhino, Blender, and the other desktop applications are not redistributed.


CAD 0.5.0 的许可证和署名在 payload/archflow-studio/mcp/archflow_cad_su/vendor/cad，SU 联动组件的许可证与第三方声明在 archflow_cad_su 下。
