---
name: archjia-mesh-detail
description: 对 SketchUp、Rhino、Blender、Revit 等导出的 OBJ 建筑构件做离线网格复核。用于定位破面、重面、翻面、非流形、对象重名和导出尺度错误，区分实体与开放表面。
---

# 建筑构件网格复核

从已确认版本导出目标构件的 UTF-8 多边形 OBJ，保留对象名、实例编号及导出轴向。记录实际导出单位，独立取得图纸或原生模型的目标尺寸。墙、梁等闭合构件选 `solid`。单片玻璃、膜面等允许开口的对象选 `surface`。两类分开导出检查。不能导出时写明缺少该版网格。

参照[交付复核说明](../../docs/delivery-review.md)在本机准备 JSON。示例中尺寸、容差和版次按项目替换。用 `Get-FileHash -Algorithm SHA256 -LiteralPath '导出文件路径'` 核对原件，填写核准 OBJ 的 64 位摘要。仅使用清单目录下的相对路径，避开共享盘、上级路径及链接。

~~~json
{
  "schema_version": "archjia-mesh-detail/1",
  "revision": "R03",
  "source": {"path": "exports/bay.obj", "unit": "m", "sha256": "核准OBJ文件摘要"},
  "mode": "solid",
  "tolerance_mm": 0.1,
  "expected_extent_mm": [12300, 7700, 4200],
  "require_names": true
}
~~~

调用 `archjia_mesh_detail({"manifest_path":"D:/项目/复核/mesh.json"})`，传入 JSON 绝对路径。也可从解压根目录运行。

~~~powershell
.\runtime\python\python.exe -B .\scripts\delivery_review.py "D:\项目\复核\mesh.json"
~~~

- `unit` 支持 mm、cm、m、in、ft。可选 `expected_extent_mm` 是全部面引用顶点沿导出 X、Y、Z 轴的包围盒边长。先检查 `metrics.extent_mm` 和实测减目标的 `delta_mm`。没有目标时不能确认比例。超差先查单位、轴交换和导出范围。
- `tolerance_mm` 也用于筛查短边和狭长面。三角形最短高不超过容差时记作退化，复杂多边形用面积向量估算，建议保留一份三角化副本交叉检查。拓扑仅按对象内完全相同的坐标拼接，不会焊接近邻点。
- 按 `blocks`、`warnings` 及 `samples` 逐项报告数量、对象名和 OBJ 行号，每类最多列五例。按 `o` 分对象，文件没有 `o` 时按 `g` 分段。可选 `require_names` 为真时未命名或重名会阻止通过。开放面允许边界，仍检查相邻面绕序。负体积闭壳先判别是否为内腔，避免批量翻转法线。
- 按来源回到 [SketchUp 组件](../archjia-sketchup-component-qa/SKILL.md)、[Rhino 实体](../archjia-rhino-solid-review/SKILL.md)、[Blender 网格](../archjia-blender-mesh-detail/SKILL.md) 或 [Revit 楼层](../archjia-revit-level-review/SKILL.md) 核实原构件。确认修改范围后再修复，另存新版并按相同导出设置复查。

单次限 32 MiB、25 万个顶点、48 万个面角、4096 个对象、每面 4096 个顶点。过大时按完整构件拆分，分别设置尺寸目标。检查只读，不访问材质库。结果不证明原生实体有效，也不覆盖自交、跨对象碰撞、材质、渲染法线或 BIM 语义。
