# GitHub 技能选择与改进记录

检索日期为 2026-11-30。本次以 GitHub 仓库 Star、维护内容、许可证、软件适配和可运行案例共同筛选。Star 是检索时看到的热度快照，专业领域的技能也按实际作用选入。

| 来源 | 已取得的 Star 快照 | ArchJIA 用途与采纳方式 |
| --- | --- | --- |
| [arjun988/blender-skills](https://github.com/arjun988/blender-skills) | 5,396 | 建筑可视化与硬表面细化方法，适配成网格细化技能与自有只读检查脚本 |
| [softaworks/agent-toolkit](https://github.com/softaworks/agent-toolkit) | 2,728 | Mermaid 流程图方法，适配为建筑流线及本地可编辑 PPTX 生成器 |
| [Haruhi764/OmniCAD-Skill](https://github.com/Haruhi764/OmniCAD-Skill) | 294 | 制图范围、单位和证据方法，适配为 DXF 原生尺寸生成/检查 |
| [Nice3point/revit-skills](https://github.com/Nice3point/revit-skills) | 25 | 元素和参数读取方法，适配为同一高程基准的楼层及层间差核对 |
| [euphraetes/sketchup-ai-skill](https://github.com/euphraetes/sketchup-ai-skill) | 14 | Ruby 事务与几何方法，补窗框、中梃、玻璃和组件读回 |
| [mcneel/rhino3dm](https://github.com/mcneel/rhino3dm) | 未取得可靠快照 | 选用软件厂商公开的 Brep 检查示例，补实体有效性、闭合与单位检查 |
| [vedraut/slidesage](https://github.com/vedraut/slidesage) | 未取得可靠快照 | 延用包内已固定来源的叙事与 QA 方法，增加建筑图纸插版、媒体和清晰度检查 |

各项技能的 UPSTREAM.json 记录固定提交、原始文件散列、许可证与本地改写范围。包内保留原始许可文本，发布 SBOM 列出新增来源。新增执行脚本由本项目实现，并按原文档连接方式操作。

现有 SketchUp 设计技能、Blender 视觉技能、Pascal、家具适配、OpenBIM、参数化、版本、D5 交接和完整方案汇报继续在技能目录中提供。IFC、DXF 及 PPTX 使用已有隔离运行库和固定依赖，不同宿主的数据交接按已有协议和版本证据执行。

还检查了通用 Blender MCP、Rhino MCP、SketchUp MCP 和 Slidev 路线。它们通常需要另一套插件、端口或播放器，因此此次采纳与现有工作流相容的方法及示例。以 Proprietary 条款分发的 PPTX 技能需要逐份许可审查，公开可见页面不会自动成为本包再分发内容。

GitHub 连接器检索及取文件在本轮前段成功，后续返回需重新授权，后续补充检索通过公开 GitHub 页面完成。没有为缺失的 Star 或未取得的来源填入猜测值。固定提交和当前软件版本之间仍需用目标应用验收。

本版自动检查覆盖 DXF 真实单位与尺寸、尺寸文字覆盖和显示倍率、楼层缺失与标高偏差、PPT 图像降采样反例以及可编辑流线图。实际使用本机 SketchUp SDK 读取了一份保存的 SKP，并在隔离 Blender 5.0 会话检查倒角闭网格和有意开放单片。Revit 活动工程与 Rhino 全版本行为按实际宿主另验。第二台干净 Windows 的验收入口仍随包提供。
