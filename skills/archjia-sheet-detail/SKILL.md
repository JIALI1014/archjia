---
name: archjia-sheet-detail
description: 离线检查建筑项目 DXF 模型空间的图层、有效线性标注、手工覆盖、显示倍率和估算纸面字高。用于交付前核查单张图纸的可编辑标注与出图条件。
license: Apache-2.0
---

# 模型空间图纸复核

选择当版工程导出的文本 DXF。由项目图纸要求确定标注数量、打印比例、最小字高和必检长度。多个出图比例应分区导出或在各视口另验。将 UTF-8 JSON 清单放在图纸旁，或将图纸放在清单的子目录。使用核准文件的完整 SHA-256，保留旧版本。

下面是 1:100 的教学样例。可用 archjia-cad-sheet-qa 的 sample 命令生成对应练习图，再用 PowerShell 的 Get-FileHash -Algorithm SHA256 -LiteralPath .\sample.dxf 获取摘要。实际项目要替换示例值。

~~~json
{
  "schema_version":"archjia-sheet-detail/1",
  "revision":"R01",
  "drawing":{"path":"sample.dxf","sha256":"替换为图纸的完整摘要"},
  "unit":"mm",
  "scale":100,
  "min_text_mm":2.5,
  "min_dimensions":5,
  "required_layers":["A-DIMS"],
  "expected_mm":[8000,4200,900],
  "tolerance_mm":1
}
~~~

- unit 必须与模型空间的 INSUNITS 一致，可用 mm、cm、m、in、ft。scale 是 1:N 的分母。普通文字按模型高度换算到纸面，标注文字按有效 DIMTXT × DIMSCALE 估算。min_text_mm 为约定的纸面最小字高，填 0 可取消最小值要求。
- min_dimensions 统计通过检查的模型空间直线及对齐标注。可选 expected_mm 逐项匹配几何长度，同一个标注只能匹配一次。tolerance_mm 默认 0.01 mm。expected_dimlfac 默认 1，按项目显示单位调整，例如模型用米且尺寸显示毫米时可填 1000。
- 可选 required_layers 指定要检查的图层，各层须有可见且可打印的直接对象。关闭、冻结、不打印的图层和隐藏对象不能提供有效尺寸。手工覆盖或隐藏尺寸文字、缺失显示块均需处理。

调用 archjia_sheet_detail({"manifest_path":"清单绝对路径"})，也可在交付包根目录执行以下命令。

~~~powershell
.\runtime\python\python.exe -B .\scripts\delivery_review.py "D:\项目\图纸\sheet.json"
~~~

在 blocks 和 warnings 中按图层与对象句柄定位问题。每类最多展示前 100 项。对照 metrics.anchors 的句柄、实测值和设计图核实目标构件。相同长度可能属于其他位置。改后从正确工程重导新修订，再登记摘要并复查。

本工具在独立进程读取本地 UTF-8 文本 DXF，支持 R2010、R2013 和 R2018 格式。单份上限 32 MiB、200 万行、25 万个直接对象。读取超时或依赖缺失时不能视为通过。它不操作 CAD，不检查 DWG、块内部对象、外参、纸空间或视口覆盖。文字局部格式、字体替换、标注关联、布局碰撞、打印输出比例仍需在原生文档和最终 PDF 中核对。
