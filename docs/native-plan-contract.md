# ArchJIA plan conversion, drafting and native verification

`link_prepare_drawing` and `link_run_workflow` accept the explicit additive
`drawing_mode: "annotated"` for full source-derived drawing content. The default
`basic` mode keeps the existing cut/wireframe and relative-height contract.
See [annotated orthographic drawing](annotated-orthographic.md) for dimensions,
source tables, title blocks, absolute-world-Z coordinates and paired test scope.

## Drawing into the already open CAD document

`archjia_cad_draw_image_plan`, `archjia_link_draw_prepared` and
`archjia_link_run_workflow` accept `use_active_document:true`. The drawing is
created inside the current existing CAD document, without calling a new-document
factory or falling back to a file engine. Read that document first and supply its
`expected_process_id` and `expected_document_key` when a particular session is
selected. The target is read again before submission, and both identities are
passed into the native client's final mutation guard. A target mismatch stops
the write; it never redirects to another drawing.

The existing target must report writable and `INSUNITS=4`. These tools do not
relabel an inch drawing, change units, close a document or open a replacement to
pass the check. Resolving a unit mismatch is a separate, reviewed action, based
on the actual geometry and the user's intended units.

For both link execution tools, omitting `save_dwg` keeps the current document's
path unchanged when `use_active_document:true`. Explicit `save_dwg:true` saves
the same document to the new job's `drawing.dwg`; it does not create another CAD
document or overwrite an existing file. The default new-document route remains
`use_active_document:false`, with the established save-by-default behavior.

The three drawing/execution tools also accept `timeout_seconds` from 1 to 3600
(default 60). The selected link budget also reaches native handle verification
and PDF export. A longer bounded budget is useful for a reviewed drawing with
many COM entities; it is not permission to retry a timed-out write. Every phase
has its own receipt and must be inspected after an uncertain outcome. Small
reviewed batches can make the visible progression clearer; this addition does
not automatically split or replay a large plan.

`link_run_workflow` still derives a drawing from an actual SU snapshot. It is
the **SU-to-CAD** route, not a universal CAD-to-SU/Rhino live conversion. A
CAD-first project must schedule the actual CAD plan execution before dispatching
the corresponding reviewed modeling stages. Preparing their files alone is not
native execution. The link route still requires a correctly configured PDF
layout for its PDF proof; a PDF failure does not mean already drawn geometry can
be safely replayed.

ArchJIA uses its independent `archjia-plan/1` two-dimensional millimetre contract,
`archjia-snapshot/1` world-space extraction contract, and authenticated native
adapter. There are 21 original plan/link entry points plus the additional
`archjia_cad_convert_legacy_plan` tool. No previous runtime is imported.

## Reviewed conversion

Legacy `ImagePlan` `schemaVersion: 1.0` is accepted only by the explicit converter.
Pass `plan_path`, a new `output_path`, and `apply_source_dimensions: true` when the
source contains confirmed dimensions. Source bytes are preserved. The converter
writes a new native plan and adjacent `*.conversion.json` receipt with input and
output hashes, source-to-primitive IDs, type counts, and independent numeric
constraint checks. Renaming a schema string is not conversion.

All 18 legacy entity types have deterministic conversion: line, polyline,
rectangle, wall, door, window, column, circle, arc, text, roomLabel, equipment,
furniture, grid, dimension, hatch, table and titleBlock. Walls are split around
actual opening intervals before union. Door leaf/swing, three parallel window strokes, circular grid bubbles, table grids/cell text and title fields become
editable drawing geometry. Tagged inserts follow their wall openings after
constraint reconciliation. Semantic records preserve explicit tags, wall roles,
dimension classes and declared room areas for configured drafting audits.
These primitives do not become parametric BIM families or associative source
objects. Source confidence/required-category gates are retained, and may block
drawing. Declared confidence and room area remain source assertions.

Original image recognition is not embedded: an AI/user must supply reviewed
coordinates. An inferred visual calibration remains unready to draw. Only
confirmed dimensions with an identified evidence source may alter geometry.
The solver handles wall thickness, tagged opening width, horizontal/vertical
length and axial distance through a closest-identity piecewise axis warp.
Physical wall-face offsets retain actual thickness. It independently checks all
requested lengths within at most 0.001 mm. Contradictions, reversed/collapsed
coordinate order and mismatching diagonal distances fail explicitly. The original
source implementation also requires explicit reconstruction for a non-axial
mismatching distance; this is not a newly removed capability.

Native plans may contain `source_dimensions` with `id`, `kind` (horizontal,
vertical or distance), `value_mm`, `start`/`end` references
(`entity_id`, `point`, optional `vertex_index`), and confirmed `evidence`.
They block direct drawing until `cad_prepare_professional_plan` is called with
`apply_source_dimensions: true`. Semantic wall/opening corrections belong in
legacy conversion before compiling walls. Preparation preserves the input,
unions wall strips separately by layer, assigns explicit semantic presets
(A-WALL/A-FURN/A-DOOR/A-WIND/A-COLS/A-EQPM/A-ANNO/A-GRID/A-DIMS/A-HATCH/A-SHEET/
A-GEOM), and records each changed layer and dimension check.

## Native geometry and previews

A plan contains `schema_version`, `units: mm`, `source`, `entities`, optional
`walls`, `rooms`, `notes`, `quality`, `semantics`, and `source_dimensions`.
IDs are unique across drawable entities/walls/rooms. Geometry is finite and
bounded to 1e9 mm; collections are bounded to 100,000 items. Supported primitives:

| Type | Required geometry |
| --- | --- |
| line | `start_mm`, `end_mm` |
| polyline | `points_mm`, `closed` |
| text | `position_mm`, `text`, `height_mm`; optional `rotation_deg`, `width_mm` (MTEXT) |
| dimension | `start_mm`, `end_mm`, `offset_mm`; optional `precision` |
| circle | `center_mm`, `radius_mm` |
| arc | `center_mm`, `radius_mm`, `start_angle_deg`, `end_angle_deg` |
| hatch | `loops_mm` (outer then holes), `pattern`; optional `scale`, `angle_deg` |

Optional `source_id` and `role` preserve references. NaN, infinities, degenerate
lines/rings, self-intersections, invalid hatch holes and fixed dimension-value
text overrides are rejected. Shapely unions finite square-ended wall strips and
preserves holes; no miter extension or implicit structural joining is inferred.
SVG is a local preview with sampled arc strokes, escaped text and even/odd hatch
fill. Portable ASCII R12 DXF contains exact LINE/CIRCLE/ARC/TEXT and real hatch
boundary rings. R12 has no native HATCH; use the ezdxf export tool or native CAD
creation for true HATCH and DIMENSION entities. Local previews are not native CAD
rendering or PDF proof.

Snapshots bind process/document identity and root-world millimetre faces/edges.
Plan/section intersects face loops with a plane and retains real face-hole gaps.
Elevation is orthographic wireframe without hidden-line removal. `role_overrides`
can explicitly assign a supported role to an actual exported `source_id`, and
place projected edges on the corresponding layer. Unknown references fail.
Section requires axis and position; section/elevation vertical coordinates use
the requested base elevation. No unprovided BIM classification is inferred.

## Reviewed drafting profiles

`standard_profile_path` reads the reviewed profile JSON. Audits cover mm/1:1,
output scale, layers, required content, dimension/wall roles, title fields,
door/window tags, declared room areas, general notes, configured wall thickness,
closed wall boundaries and north-arrow evidence. These checks are not building
code, structural or life-safety certification.

Native drawing normalizes `requiredLayers`, `textStyle`, and `dimensionStyle`
into `archjia-drafting/1`. Paper text/arrow/gap/extension dimensions are converted
to model mm using output scale, with native dimension scale factor 1. Each
explicit text `height_mm` is retained. The worker creates an AJ-hash font style,
applies configured color/linetype/lineweight to its newly created entities, and
applies dimension text height, arrow size, gap, extension offsets, precision and
trailing-zero suppression. Existing user styles and layer definitions are not
edited. Styles and resolved local font are recorded in the native receipt and
checked on readback. Missing fonts/linetypes and unknown required drawing rules
fail preflight, before adding geometry. Source metadata such as reference dates
and standard identifiers is not treated as an independently verified normative
source. Missing entity usage of a required layer is reported; drawing may create
that declared layer without inventing geometry.

## Writes, receipts and real software acceptance

Writes require `confirmed: true` and exact current process/document binding.
CAD uses an existing COM application session and creates a new drawing by
default. `use_active_document: true` is explicit. New DWG/PDF/report paths must
not exist. A durable executing receipt precedes submission; uncertain outcomes
are not replayed automatically. Completed drawing needs the matching plan hash,
native identity and one primary native handle per compiled primitive. Hatch
boundary handles are separately recorded as auxiliary IDs.

Saved receipt verification checks source/receipt integrity only. `live: true`
passes the compiled plan and verifies document identity, handle/object type,
layer and real native geometry/property values. The worker reports
`geometry_verified`, actual entities, missing IDs, mismatches and real dimension
`Measurement`. It also checks all requested style properties. Native dimension
synchronization first validates saved evidence, then checks native identity,
updates only the mapped dimensions' extension endpoints/text position, removes
fixed text overrides, and independently reads back real measurement. It does
not falsify measurement through displayed text and does not save a DWG.

PDF proof additionally requires live readback and a native plot producing an
actual PDF. The user CAD session needs a usable PDF plot configuration.
`link_draw_prepared` also re-extracts the source, checks every artifact hash and
runs once. Partial jobs remain reviewable; no existing SketchUp document is
closed or saved for this process.

Offline acceptance is recorded in `_audit/cad-parity.json`: 18-type independent
fixture coverage, 59 Python checks (37 existing plus 22 parity checks), and
conversion of all three original numeric examples with 1, 1 and 7 confirmed
dimensions verified. Converted files and receipts are under
`jobs/cad-migration-acceptance/`. Worker COM-double checks and native-client
failure checks are documented separately in `cad-native-validation.md`.
COM doubles validate SDK call behavior; they are not a connection to real CAD.
No real CAD process was available during this acceptance.

### Legacy render-field review

The complete 18 original rendering branches and their helper fields were checked,
not just the schema type names. `_audit/cad-parity.json` contains the per-type
field matrix. This includes equipment diagonals/labels, furniture labels, room
area on multiline labels, MTEXT width, tag rotation, door swing quadrant, window
parallel strokes, native dimension display precision, grid optional bubbles,
table positive-Y rows and title-block dividers. The original hatch form uses
`origin`, `width`, `height`, `spacing` and produces a 45-degree line family; that
form converts to the same real line family, with zero-length endpoint strokes
omitted. The independent boundary/pattern form additionally creates actual HATCH.

Multiline text uses native MTEXT when `width_mm` is present. Legacy multiline
without `textWidth` uses the original documented default `height*12`. SVG/R12
preserve explicit lines; exact font wrapping is a native/ezdxf responsibility.
Long text/title/assumption values that exceed native limits fail with a source
path instead of truncating. Unsupported curved-polyline/3D transform fields
likewise fail explicitly. Source references become reviewed coordinates and
source IDs; they do not establish native object associativity.
