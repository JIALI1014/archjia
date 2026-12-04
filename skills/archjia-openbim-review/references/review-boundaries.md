# OpenBIM review boundaries

Separate parsing, semantics, geometry and domain rules. The basic IFC inspection endpoint need not perform geometry tessellation or run IfcTester/IDS, IfcClash, BCF, structural checks or jurisdiction-specific rules. No such package is implied installed.

For a requested deeper check, inspect actual providers first, locate the user-supplied IDS/rules and affected entities, then use a supported checker. A rule source needs an exact version and scope. Keep findings tied to file hash and GlobalId. Do not replace a source IFC in place or imply that the review modifies a live Revit model.

