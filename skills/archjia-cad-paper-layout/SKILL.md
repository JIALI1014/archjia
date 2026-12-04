---
name: archjia-cad-paper-layout
description: Create and check millimetre DXF A1 to A4 paper layouts with a locked 1:N viewport, editable border, title and calibration bar. Use for CAD plotting, paper-space preparation and scale checks.
license: Apache-2.0
---

# 图框、纸空间和出图比例

先用 [CAD 尺寸检查](../archjia-cad-sheet-qa/SKILL.md) 查看原生尺寸、真实单位、图层和文字。确认目标纸幅、项目图框/打印样式与本张图的模型空间范围。纸面比例和模型单位分别设置。

调用 `archjia_cad_paper_layout_create`，选择已有毫米 DXF、尚不存在的输出 DXF、布局名、比例分母及模型坐标中心。paper_format 支持 A1、A2、A3、A4，默认 A3 横向 420×297 mm。纸空间按 1:1，模型视口按 1:N 并锁定。图框、标题与比例尺保持可编辑。它读取几何范围，遇到图形超出视口时给出提示；需要局部详图时显式使用 allow_crop，并在图名说明范围。

随后调用 `archjia_cad_paper_layout_check` 读回布局参数。源图中字母、尺寸样式与模型几何保持各自的工程含义。该入口处理已有二维平面图、立面图或剖面图的顶视布局；空间模型先走原生投影/剖切出图。

新副本的打印设备留作 None，便于在实际 CAD 中选择可用的 PDF 打印机和正确纸幅。打开副本，核对布局、字体、线宽、实际打印样式，按纸空间 1:1 输出 PDF，关闭“适合纸张”。用图中纸面 30 mm 校准线复核 PDF，再用一条已知模型长度检查 1:N。最终 DWG/PDF 的打印验收要记录实际设备名称、纸幅和结果。

教学图框用于首次体验。项目正式制图采用使用者指定的合格图框和 CTB/STB 打印样式。将通过的 PDF 送入 [PPT 图纸插版](../archjia-ppt-delivery/SKILL.md)，保留图名、比例、修订及必要标注。
