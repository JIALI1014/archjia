---
name: archjia-revision-review
description: 在建筑方案改版、局部返工或打包前，离线比对工作文件与交付副本，按依赖关系判断哪些图纸、模型、效果图和汇报需要复核，哪些旧证据可以沿用。
---

# 改版影响与交付副本核对

先从[版本记录](../archjia-model-versioning/SKILL.md)找到上次核准的版次及文件摘要。按实际来源登记依赖，逐项区分工作文件与已发出的副本。缺少可信记录时，说明无法判断历史一致性。先核准基线，再开展跨版比较。

按本次意图选择 `change`。改汇报文字或排版用 `presentation-only`，改构件用 `local-geometry`，只试效果用 `visual-proposal`，完整演示用 `full-demo`。可用 `targets` 指定同类成果的编号。省略时覆盖该类全部成果。完整演示始终覆盖清单全部成果。

按[交付复核说明](../../docs/delivery-review.md)准备本地 JSON。下例只改汇报，需将每个摘要替换为相应核准文件的 64 位 SHA-256。

~~~json
{
  "schema_version": "archjia-revision-review/1",
  "revision": "R02",
  "change": "presentation-only",
  "targets": ["deck"],
  "artifacts": [
    {"id": "plan", "role": "cad", "path": "work/plan.dwg", "sha256": "平面图摘要"},
    {"id": "deck", "role": "presentation", "path": "work/report.pptx", "sha256": "汇报摘要",
     "depends_on": ["plan"], "delivered": {"path": "issue/report.pptx", "sha256": "交付副本摘要"}},
    {"id": "book", "role": "pdf", "path": "issue/report.pdf", "sha256": "PDF摘要", "depends_on": ["deck"]}
  ]
}
~~~

每份清单限 1 至 1024 项，编号唯一，依赖须已登记且无循环。文件使用清单目录内的相对路径，避开网络盘、链接和上级目录。仅在有对应副本时填写 `delivered`。格式转换产生的独立成果用 `depends_on` 关联。

调用 `archjia_revision_review({"manifest_path":"D:/项目/复核/revision.json"})`，传入 JSON 绝对路径。也可从解压根目录运行。

~~~powershell
.\runtime\python\python.exe -B .\scripts\delivery_review.py "D:\项目\复核\revision.json"
~~~

分别报告三类结果。

- `planned_ids` 包含计划修改项和受影响的下游。上例中包括汇报和 PDF。
- `review_ids` 包含已发现的异常及其下游，可与计划重叠。按 `blocks` 从源文件查起。两份文件不一致时保留双方，查清版次和交付回执，避免用现值覆盖历史摘要。
- 仅 `reusable_ids` 可沿用已核对的文件证据，范围限已登记的依赖。遗漏的引用仍需补查。

`ok` 只说明本次文件核对是否发现阻断项。工具只读，不连接软件。试做备选效果图时使用[设计画布](../archjia-design-canvas/SKILL.md)，修改模型时先[核实选区和文档](../archjia-local-workbench/SKILL.md)，另行确认后执行并读回。汇报变更后重新导出并[核对插图](../archjia-deck-review/SKILL.md)。
