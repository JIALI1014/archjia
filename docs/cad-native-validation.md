# CAD native geometry and dimension verification

The Windows adapter attaches to an existing accessible `AutoCAD.Application` COM
session using PowerShell 5 in STA mode. It never launches AutoCAD, bypasses a
license, closes a drawing or changes units in an existing drawing. Every write
requires confirmed intent and the current process/document identity.

`archjia-plan/1` entities are compiled before dispatch. The adapter creates native
LINE, LWPOLYLINE, TEXT, CIRCLE, ARC, HATCH and aligned DIMENSION entities. Dimensions
use actual extension endpoints and `Measurement`; a display-only text override
cannot satisfy verification. Newly created dimensions have a linear measurement
factor of one. Angles in the plan are degrees; ActiveX receives radians.

Hatches contain one closed polyline for each outer/inner boundary, use normal
island handling and are associative. Boundary handles are returned separately as
`auxiliary_ids`; `created_ids` and the source mapping contain only the requested
entities. Both loops and the actual filled area are read back, so a filled opening
cannot silently pass as a void. These are editable drafting entities rather than
parametric BIM door/window objects.

`verify_plan` requires the compiled plan, original receipt and source plan hash.
It checks document identity, millimeter units, source/handle uniqueness, native
entity type, world XY geometry, explicit layers, text content/height, arc angles,
hatch pattern/scale/angle/loops/area, and dimension endpoints/text location/native
measurement. Closed loops tolerate a different starting vertex or orientation.
Text supports optional `rotation_deg` in degrees (default zero); creation converts
it to native radians and verification detects rotation edits.
Text with explicit `width_mm` or line breaks uses native MTEXT, with literal
backslashes/braces escaped and paragraph breaks preserved. Multiline text without
an explicit width uses exactly twelve times `height_mm`; native results report
`resolved_width_mm`. MTEXT character height uses the ActiveX `Height` property,
while its `Width` remains the text rectangle width. Native width, text, rotation,
height and attachment point are read back. Unexpected inline formatting fails
verification instead of being silently stripped.
The default coordinate tolerance is 0.0001 mm; hatch area tolerance is the larger
of 0.001 mm² and one billionth of the expected area. The response includes actual
geometry, missing handles and field-level mismatches. Handle existence alone
does not produce `geometry_verified: true`.

`sync_dimensions` maps only the plan's dimension IDs to their receipt handles. It
preflights all mappings before changing anything, sets actual extension points
and dimension location, clears textual measurement overrides, and reads native
measurement back. Readback failure restores the captured values of these owned
dimensions and reports failure. A failed restoration reports an uncertain result
requiring inspection. It does not save the drawing, edit other entities or replay
a submitted operation automatically.

`export_context` now includes native geometry for these seven types; unsupported
objects are identified with `supported: false`, preserving their handle/type/layer.
It does not pretend to extract complete block, spline, solid or BIM semantics.

## Drafting profiles

The plan compiler passes a reviewed `archjia-drafting/1` profile with `layers`,
`text_style` and `dimension_style`. Native receipts retain that normalized profile
and the resolved local font path. Later verification uses the receipt rather than
reopening a profile file whose contents might have changed.

Layer rules are applied as explicit color, lineweight and linetype on the newly
created entities. Existing layer definitions are preserved. Dimension and
extension line colors/weights are set explicitly as well. Named linetypes must
already be loaded in the target drawing; a missing linetype is an explicit
`LINETYPE_REQUIRED` failure. No fallback silently substitutes a continuous line.

Font candidates must resolve to an existing local TTF/TTC/SHX file in the named
absolute path, Windows Fonts or CAD support/font directories. A separate `AJ-`
text style is created with fixed style height zero, the requested width factor,
and normal orientation. An existing conflicting style is refused and preserved.
Each text entity retains its explicitly reviewed `height_mm`; a profile's default
height does not silently change the plan. Font-file assignment and style properties
are read back. Glyph availability and rendered font substitution require visual
inspection and are reported as `font_glyph_rendering_verified: false`.
MTEXT width factor comes from its dedicated text style; the ActiveX MTEXT object
has no `ScaleFactor` property. A dimension entity's optional `precision` overrides
the profile's default precision, and native verification checks that priority.

Dimension entity overrides implement model-space text height, arrow size, text
gap, overall scale one, linear measurement scale one, decimal precision, trailing
zero suppression, extension offset and extension beyond. They preserve existing
global dimension styles. These properties are verified alongside native
measurement; a changed text height or lineweight can fail verification even when
the native handles and geometry endpoints are unchanged.

Unknown profile fields, unsupported numeric values, missing fonts, missing
linetypes and conflicting AJ styles fail preflight before geometry is created.
When a new drawing is requested, its own template must also satisfy the linetype
requirements. No required profile rule is marked satisfied by ignoring it.

The offline suite `tests/test_cad_worker_contract.py` executes the production
PowerShell helper functions against an in-memory COM double. It checks all seven
primitives, hatch islands, changed geometry despite unchanged handles, missing
objects, dimension synchronization, failed-readback restoration, rotated closed
loops, nonplanar edits, profile property readback and preflight refusal. PowerShell syntax and the existing
transport/client tests also pass. This proves adapter logic, not a real AutoCAD
handshake or actual COM marshaling. A licensed running AutoCAD document remains
required for live acceptance.

Implementation follows the official ActiveX contracts for
[hatch boundaries](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-ActiveX-Reference/files/GUID-4CA06494-CDFF-46FA-9E1D-A0E8220F69F4.htm),
[hatch loop readback](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-ActiveX-Reference/files/GUID-93E21F08-C55A-4D56-9A3B-DEADB29838C0.htm),
[aligned dimensions](https://help.autodesk.com/cloudhelp/2025/ENU/AutoCAD-ActiveX-Reference/files/GUID-38EB1E39-B67A-4B90-A394-5C3FA260F9F3.htm)
and [native measurement](https://help.autodesk.com/cloudhelp/2024/CHS/AutoCAD-ActiveX-Reference/files/GUID-A7FB34BA-81A6-4D75-9AA6-C3A56C93C9FD.htm).
Text style behavior follows
[Autodesk text style documentation](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-ActiveX/files/GUID-B6880624-B89C-4C7E-8276-6E21070CFBF6.htm).
