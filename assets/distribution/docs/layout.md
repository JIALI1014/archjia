# ArchJIA 无训练户型候选生成 v1

`archjia_layout_generate` 使用确定性几何算法生成并评分候选，不需要 GPU、训练数据或预训练模型。版本 1 的搜索族是：**矩形外轮廓 + 一条贯通的水平或竖直走廊 + 两侧矩形房间条带**。它不是任意轮廓、楼梯、结构与法规的通用户型求解器。

## 输入

把请求保存为 UTF-8 JSON，工具参数为其绝对路径：

```json
{"request_path":"F:/ArchJIA/jobs/layout-request.json"}
```

请求示例：

```json
{
  "model_id":"house",
  "width_mm":10000,
  "depth_mm":12000,
  "corridor_width_mm":1200,
  "room_height_mm":2800,
  "origin_mm":[0,0,0],
  "seed":12,
  "max_candidates":5,
  "rooms":[
    {"id":"living","name":"起居室","min_area_m2":20,"target_area_m2":30,"min_width_mm":3000,"min_depth_mm":3000},
    {"id":"bedroom-a","name":"卧室 A","min_area_m2":12,"target_area_m2":20,"min_width_mm":2400,"min_depth_mm":2800},
    {"id":"bedroom-b","name":"卧室 B","min_area_m2":12,"target_area_m2":20,"min_width_mm":2400,"min_depth_mm":2800},
    {"id":"service","name":"服务区","min_area_m2":8,"target_area_m2":18,"min_width_mm":2000,"min_depth_mm":2000}
  ]
}
```

- 支持 1–16 个房间、最多返回 20 个方案；相同输入和 seed 可复现。
- 每个房间的最小面积、最小 X 向宽度、最小 Y 向进深为硬约束；可设置 `max_area_m2`。
- `target_area_m2` 是评分目标，不保证精确等于目标面积。它必须不低于最小面积，有上限时也不超过上限。
- 外轮廓、走廊宽度和房间最小尺寸使用毫米，面积使用平方米；不根据像素猜比例。
- 保留 `archjia-corridor`、`archjia-slab` 两个生成 ID，房间不能占用它们。

## 结果与评分

算法枚举走廊方向、房间分配和走廊位置，在每条带里进行带上下限的长度分配。所有输出都重新检查：房间 ID 完整、面积/尺寸满足硬约束、落在边界内、房间及走廊无内部重叠、总分区面积等于矩形面积。

按面积目标偏差加长宽比惩罚排序，`score` 越低越接近这些目标；它不评价采光、通风、私密、消防、疏散、真实门通行或造价。输出提供各房间的矩形坐标、面积、走廊和评分项，供用户比较。

最小房间总面积已不可能留下正宽走廊时，返回 `INFEASIBLE_AREA`。搜索族内找不到候选时，返回 `NO_SOLUTION_IN_V1_FAMILY`、原约束和搜索次数；这不是对所有可能户型“无解”的证明。不会输出重叠或违反硬约束的假方案。

## 交给原生建模

每个候选写出两份源文件：

1. `candidate-N-boxes.json`：可直接交给 `archjia_model_sync_preview` 的 `archjia-boxes/1` 语义源。房间为可编辑体块，走廊为 50 mm 薄盒；**不是已建好的墙、门窗或 BIM 房间**。
2. `candidate-N-building-model.json`：基础 `building_model` 数据导出，包含场地边界、楼层、空间、走廊和楼板；墙、门窗、梁柱数组为空，保留 concept 标记与待核项。独立离线测试将房间多边形送入新 plan 几何校验，并交叉核对房间面积、边界、无重叠/面积守恒及盒体源的位置、尺寸和高度。

每个候选另写 `candidate-N-plan.svg`，返回 `preview_svg_path`：无外部依赖的静态分区图，标注中文房名、平方米面积、毫米外轮廓尺寸与概念设计/非墙体声明。房名等输入均转义为文本；不插入可执行标签、外部图片或脚本。

需要进一步形成墙体与洞口时，另调用 `archjia_layout_build_shell` 并阅读 `docs/layout-shell.md`。它把选定分区转成概念墙段、slab、门窗开口分割及净房间指标，再输出能交给 sync 的源；原始房间体块和可选概念壳体是两个阶段，都不声称完整 BIM。

工具只写入独立 `jobs/layout/<job-id>/`，不操作正在打开的模型。各候选使用不同 model_id；选定方案后，把返回的 `source_path` 传给同步预览，检查差异后再授予 create/update/delete。模型布局修改可回到语义源，或者通过同步 pull 接纳支持的原生盒体编辑。

完整闭环为：**生成候选 → 选择 → preview → 按操作授权 apply → 原生收据/对象回检 → pull**。原生同步范围和幂等规则见 [model-sync.md](model-sync.md)。本版本不自动推断门洞、墙厚、结构、楼梯或地方规范；需要这些功能时应先补明确的构件和约束。

算法、参数边界、SVG/XML 文本逃逸及文件导出有离线测试。0.3 新桥接在专用 SketchUp 测试副本完成支持盒体的 preview/apply/pull，记录见 开发验收记录（不随干净包分发）；原始模型未改动。完整布局的 create/update/手动冲突/adopt 闭环曾在 0.2 验收，历史记录随版本保存在 开发者单独归档，不能作为新协议已重新覆盖这些分支的证明。无需训练的布局和同步不等于施工图或专业合规认证。


## 分发包说明

本文中的 `_audit/`、开发者作业和早期验收数字是开发过程记录，不随干净包分发，也不是收件电脑已连接的证据。收件电脑需重新运行安装与当前文档检查。版本与范围以[发布审查摘要](../reports/ArchJIA-发布审查摘要.html)为准。
