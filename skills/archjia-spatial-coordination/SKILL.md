---
name: archjia-spatial-coordination
description: Check coordinate frames, units, project source IDs and delivery revisions across CAD, SketchUp, Rhino, Blender and Revit observations. Use when coordinating several software models or diagnosing offset, scale, mirror and stale-version problems.
license: Apache-2.0
---

# 同版模型与坐标衔接

先阅读 [衔接流程](../../docs/coordination-workflow.md)。选定主模型、当前修订与本轮要一致的构件范围。沿用项目的建筑源文件、轴网、楼层和原生文档身份，给同一构件保留稳定的 source_id。原生句柄/GUID/ElementId 由每个软件实际读回。

用 `archjia_coordinate_example` 在新任务目录创建教学样例，理解 exchange.json、宿主观察文件和检查报告的关系。该例以合成记录演示五种单位/坐标转换。真正工程用新鲜原生读回或文件 SDK 结果替换观察数据，再调用 `archjia_coordinate_check`。

坐标字段按以下含义填写。

- 项目控制点用毫米记录。宿主 units 表示观察坐标的真实长度单位。
- to_project_mm 为行优先 4×4 刚性变换，先把局部坐标换成毫米，再旋转和平移。平移列也用毫米。单位换算只做一次。
- 平面用三个非共线控制点。空间模型用至少四个非共面控制点，包含一处真实高度，便于发现轴向和镜像问题。
- observation 绑定文件字节、修订和源文件散列。native-api 记录实际进程与 document_key，file-sdk 记录实际保存文件路径及散列。
- elements 保存 source_id 与 native_ids 对照，可加入 level_id、material_key 和 category。材料键用于映射名称，实际贴图、透光和渲染外观继续目视核对。

检查通过后，对使用原有 CAD→SU/Rhino 阶段清单的任务，在 preflight 或 run-step 中传 `--exchange 绝对路径`。该路径会核对同一源文件、修订与文档身份，并随阶段结果保存检查记录。教学/声明值需要先换成原生或 SDK 观察。运行中的应用仍执行原有实际几何读回，提交超时继续按原有回执处理。

报告的数值一致性来自输入观察文件，原生接口、实际读回和应用接收各自记录证据。发现 source_id、材料或楼层映射缺失时，先明确该构件的转换规则，再创建后续模型与图纸。
