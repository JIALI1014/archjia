# Architectural review of generated geometry

Use this checklist to review a particular design against its supplied brief. It is an independent review aid; it does not implement a jurisdiction's building code.

Start with an evidence table: requested spaces and capacities, verified dimensions, site/envelope constraints, floor elevations, orientation, existing elements to retain and unresolved assumptions. Keep measured, requested and inferred values distinguishable. Missing scale blocks dimensional claims.

For a generated layout, compare every room's net area and clear dimensions with the brief, then inspect adjacency and actual reachable paths from the entrance. A shared boundary alone does not establish a usable doorway. Inspect door swings/opening clearances against walls, furniture and other openings. Mark any path or stair that has only been sketched rather than modeled or measured.

For concept shells, read the generator's coordinate convention before asserting outer dimensions. The current shell width/depth describe perimeter wall centrelines: actual outer dimensions add one wall thickness; corridor clear width subtracts one wall thickness. Check the explicit opening voids in a top view and section, including sill/head elevations, remaining wall pieces and slab intersections. These massing boxes are not classified BIM wall/opening assemblies.

For multiple floors, compare levels and vertical continuity explicitly. Check whether stair landings, shafts, structural lines and floor openings coincide in world coordinates. Report an unsupported structural or service assumption as an unresolved design item, not as a verified clash result.

For any selected native host, inspect editable objects, stable IDs, units and the saved source/target relationship. Record the exact edited document and read back object bounds and counts. A screenshot provides view evidence; a native receipt provides execution evidence; neither alone proves dimensions or engineering adequacy.

Return findings tied to element/room IDs with the observed issue, its consequence for the brief, evidence and proposed correction. Preserve valid user choices. Use project-specific acceptance criteria; if a regulation check is requested, obtain the applicable jurisdiction/version and run a supported check against that source before making a compliance claim.
