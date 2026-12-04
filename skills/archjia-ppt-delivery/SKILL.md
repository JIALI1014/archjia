---
name: archjia-ppt-delivery
description: Check architectural WPS and PowerPoint decks for embedded figures, readable CAD drawings, picture distortion, crop and portable media. Use when preparing or reviewing a complete scheme presentation for delivery.
---

# 建筑方案汇报与图纸插版

沿用项目的 [方案叙事](../archjia-design-reporting/SKILL.md)、[页面设计](../archjia-slide-design/SKILL.md) 和 [PPT 生成](../archjia-presentation/SKILL.md) 入口。先从同一修订的总平、平立剖、模型、效果图和指标选取能说明设计决策的证据，把图纸编号及版本写进页面备注。建筑图纸应保留必要轴号、尺寸和标高，复杂总图配一处局部放大图。

编排时先确定读图区域，再按最终占幅准备图片。平立剖优先选原始 CAD/PDF 导出的图，不以软件全屏截图充当图纸。插入成品渲染图时保持长宽比，裁边后检查是否切掉入口、檐口和重要空间。文字和解释箭头采用可编辑对象。不同图纸的单位、比例、北向和坐标来源分别注明。

从完整包根目录运行只读检查，替换成实际 PPTX 和放图的页码。

```powershell
.\runtime\python\python.exe -B skills/archjia-ppt-delivery/scripts/figure_check.py "我的方案.pptx" --drawing-slides 4,6-9 --viewport-width 1920 --strict
```

报告包含每个图像的原始像素、显示尺寸、有效清晰度、裁边和长宽比。CAD 页出现放大或裁边提示时，换用更高分辨率导出，或改为完整图加局部放大。SVG 等矢量图需在 WPS 放映视图看线型与字体；数值检查和目视检查共同完成。退出码 1 表示格式缺陷或 strict 模式下有待复核项，0 表示当前自动检查通过。预制图片可直接嵌入，源图路径只记在本项目证据清单中。

用 [讲图与动态展示](references/presentation-review.md) 设计演讲顺序。动画把空间分区、竖向流线和构件层次逐步展开。WPS 的转场和嵌入视频需要在收件人实际播放器中播放确认。交付 PPTX 与同版 PDF，附可直接播放的独立视频及相应图纸来源。最终检查封面、页面编号、图名和尾页之间的工程名称及指标一致。
