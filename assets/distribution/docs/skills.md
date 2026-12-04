# ArchJIA 技能与接口说明

0.4.9-preview 提供 24 项技能与 141 个公开工具。日常采用 4 个发现/执行网关，按目标软件和任务读取相关技能。完整工具与参数以本目录的发现接口为准。

| 技能 | 用途 |
| --- | --- |
| [archjia](../skills/archjia/SKILL.md) | Operate ArchJIA native architectural modeling, constrained layouts, semantic box editing, CAD drawing preparation and optional engineering or scene providers using verified local capabilities. |
| [archjia-blender-mesh-detail](../skills/archjia-blender-mesh-detail/SKILL.md) | 为 Blender 建筑模型设计可复用的门窗、栏板、饰面接缝与倒角；用实际求值网格检查零面积面、边界和法向连续性。适用于构件深化及多视图交付。 |
| [archjia-blender-visuals](../skills/archjia-blender-visuals/SKILL.md) | Plan architectural Blender cameras, lighting, materials and multi-view visual checks for renders or presentation assets, using the existing ArchJIA host route and the actual installed Blender version. |
| [archjia-cad-sheet-qa](../skills/archjia-cad-sheet-qa/SKILL.md) | 为建筑 CAD 的平立剖、详图或总图配置可编辑尺寸链，按单位、锚点、标注样式、图层和输出比例检查 DXF；用于制图、改图和出图前检查。 |
| [archjia-circulation-diagrams](../skills/archjia-circulation-diagrams/SKILL.md) | Create editable WPS and PowerPoint circulation and adjacency diagrams from reviewed architectural routes, with matching Mermaid source. Use for guest, service, and arrival diagrams in a design review. |
| [archjia-d5-handoff](../skills/archjia-d5-handoff/SKILL.md) | Prepare and verify a D5 rendering handoff from a named SketchUp, Rhino, Blender or Revit document, collect real exported renders for architectural reports, and distinguish official LiveSync from ArchJIA native automation. |
| [archjia-design-reporting](../skills/archjia-design-reporting/SKILL.md) | Plan and review a complete architectural scheme presentation covering site, concept, CAD plans/sections/elevations, model development, space, materials, renders and technical evidence; use for studio reviews, client reports and design defenses. |
| [archjia-efficient-workflow](../skills/archjia-efficient-workflow/SKILL.md) | Discover ArchJIA tools and load only the schemas and references needed for a modeling task; use for repeated local modeling, targeted diagnostics and bounded architectural context. |
| [archjia-environment](../skills/archjia-environment/SKILL.md) | Configure and diagnose ArchJIA host bridges and optional dependencies, and manage reviewed portable or version-slot installations, recovery and release checks while preserving modeling-readiness boundaries. |
| [archjia-model-versioning](../skills/archjia-model-versioning/SKILL.md) | Preserve and compare ArchJIA model alternatives, semantic sources, generated scripts and native export snapshots without overwriting a user's active design. |
| [archjia-native-edit](../skills/archjia-native-edit/SKILL.md) | Create or edit native SketchUp, Rhino, Revit, Blender or CAD objects through ArchJIA after reading the active document, including script execution and verified object-level changes. |
| [archjia-openbim-review](../skills/archjia-openbim-review/SKILL.md) | Inspect user-supplied IFC files through ArchJIA, report available entity and unit evidence, and scope OpenBIM, IDS or clash review to the actual tools and dependencies present. |
| [archjia-parametric](../skills/archjia-parametric/SKILL.md) | Build or revise repeatable architecture geometry from named parameters through verified ArchJIA native generators, while distinguishing scripted regeneration from a live Grasshopper or Geometry Nodes dependency graph. |
| [archjia-plan-understanding](../skills/archjia-plan-understanding/SKILL.md) | Interpret raster or PDF floorplans into reviewable scaled room, wall and opening data for ArchJIA, with evidence and uncertainty, using recognition providers only when actually available and licensed. |
| [archjia-ppt-delivery](../skills/archjia-ppt-delivery/SKILL.md) | Check architectural WPS and PowerPoint decks for embedded figures, readable CAD drawings, picture distortion, crop and portable media. Use when preparing or reviewing a complete scheme presentation for delivery. |
| [archjia-presentation](../skills/archjia-presentation/SKILL.md) | Plan, design and build complete architectural scheme presentations from reviewed local CAD drawings, model views, renders and analysis; includes slide styling, editable PPTX, speaker notes and source checking. |
| [archjia-render](../skills/archjia-render/SKILL.md) | Capture actual ArchJIA host views and prepare or submit requested architectural visualizations, including ComfyUI jobs when that provider is reachable and its workflow models are available. |
| [archjia-revit-level-review](../skills/archjia-revit-level-review/SKILL.md) | 校核 Revit 的楼层、房间层高与墙板宿主。用实际楼层基准核对标高与层间差，识别丢层、错层、重复名称或单位不一致。适用于原生墙板建模与出图前检查。 |
| [archjia-rhino-solid-review](../skills/archjia-rhino-solid-review/SKILL.md) | 检查 Rhino 建筑构件的 NURBS 或挤出实体是否有效、闭合、处于正确单位和公差，并区分实体与有意开放的单片。适用于异形檐口、阳台与幕墙节点深化及 3DM 交付前复核。 |
| [archjia-sketchup-component-qa](../skills/archjia-sketchup-component-qa/SKILL.md) | 在 SketchUp 细化重复窗组、幕墙分格及外立面装配，管理组件复用、实体标签和场景，并通过 SketchUp 本机 SDK 读取已保存 SKP 核查。 |
| [archjia-sketchup-design](../skills/archjia-sketchup-design/SKILL.md) | Develop and explain architectural schemes in SketchUp using researched precedents, coordinated plan-section reasoning, area ledgers and model evidence; use for new building concepts or architectural revisions rather than routine dimension edits. |
| [archjia-slide-design](../skills/archjia-slide-design/SKILL.md) | Design the narrative, page hierarchy and visual system of an architectural scheme presentation covering CAD plans/elevations/sections, modeling development, analysis and renderings; use alongside the available ArchJIA PPT builder rather than replacing it. |
| [furniture-fit](../skills/furniture-fit/SKILL.md) | Assess a measured furniture footprint and requested clearances in a Pascal scene or explicitly dimensioned room, keeping height, access and delivery evidence separate from the tested footprint. |
| [pascal-3d](../skills/pascal-3d/SKILL.md) | Connect to an actual Pascal local or hosted MCP server to create, inspect and edit Pascal building scenes. Use for explicit Pascal projects or requests selecting Pascal; an ArchJIA installation alone does not provide Pascal tools. |

新手配置从包根的 AGENTS.md 与 00-先看这里.txt 开始。制图、建模与汇报的具体检查入口见 [质量工作流](quality-workflow.md)。来源固定版本、选择理由与验证范围见 [技能选择记录](github-skill-selection-20261130.md)。

技能内容由 AI 按需读取，实际写入由现有宿主桥接与文档身份控制。脚本前置检查、已保存文件读回和当前软件工作文档的验证各自记录。
