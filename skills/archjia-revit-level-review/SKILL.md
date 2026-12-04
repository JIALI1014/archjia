---
name: archjia-revit-level-review
description: 校核 Revit 的楼层、房间层高与墙板宿主。用实际楼层基准核对标高与层间差，识别丢层、错层、重复名称或单位不一致。适用于原生墙板建模与出图前检查。
license: MIT
---

# Revit 楼层与宿主复核

1. 在项目根执行 `runtime/python/python.exe -B scripts/discover.py status revit`，再用 `search "revit level floor wall"` 和 `describe` 查当前安装提供的实际工具。先读项目文档与目标墙、楼板的原生类型 ID。族文档、链接文档与项目文档分别处理。类型参数和实例参数分别定位，遇到名称相同的参数时优先识别内置 ID 或共享参数 GUID；依据数据类型读取。原生插件按需要使用原生类别/类过滤器，限制到目标文档及元素集合。
2. 以一个实际对齐基准统一模型坐标与任务书标高。在 Revit API 中区分相对项目原点的 ProjectElevation 与可能按共享高程显示的 Elevation。只把同一基准的值放进对照表；长度只转换一次。ArchJIA 对外的毫米字段可直接使用，不再乘 304.8。不要按显示字符串排序楼层，地库和夹层尤其容易排错。
3. 确认第一个标准跨墙轴线、Location Line、墙底宿主和偏移，门窗按对应墙放置。楼板轮廓必须闭合，核对内洞与承载等级、板顶相对楼层的偏移；以一次小事务创建并回读一个原生墙/板后，再沿计划楼层复用构件。记录类型 ID、元素 ID、实际基准与各层偏移。若桥接当前没有所需的宿主/族操作，列出需要在 Revit 内完成的项目。
4. 将计划楼层和当前版本工程中核实的同范围楼层整理成 UTF-8 JSON，键为 `expected`、`observed`，每行有 `name`、`elevation_mm`，读取行额外包含该文档的 `element_id`。读取来源可以是同一文档的原生回读或导出明细表；创建回执只能证明该次提交返回的数值。建模后用剖面和明细表复核当前状态。

```text
runtime/python/python.exe -B skills/archjia-revit-level-review/scripts/check_levels.py levels.json --tolerance-mm 2
```

从[三层对照案例](examples/three-levels.json)起步。将示例里的标高和 ID 换成实际项目的数据；不要把示例当作工程连接证明。输出列出缺失、额外、重复、标高偏差和层间差。退出码 0 为该范围通过，1 为发现差异，2 为输入错误。容差来自项目精度要求。

参考 [Element Collector](https://github.com/Nice3point/revit-skills/blob/abc56575092af1ca143844be9a78f81d35396cc0/plugins/revit-api/skills/revit-element-collector/SKILL.md) 和 [Element and Parameter Access](https://github.com/Nice3point/revit-skills/blob/abc56575092af1ca143844be9a78f81d35396cc0/plugins/revit-api/skills/revit-element-and-parameter-access/SKILL.md)。当前技能走原生桥接，未引入外部 NuGet 扩展。保留[许可证](LICENSE)。
