# ArchJIA 新手小白配置包

Windows x64 · 0.4.9-preview · 先完整解压，再配置。

1. 双击 `Install ArchJIA.cmd`。
2. 在支持本地项目的 AI 工具中打开整个解压目录。
3. 输入：“识别并配置 ArchJIA，检查已安装软件、部署对应插件，成功读取当前工作文档后，再按我的要求建模。”

详见 [新手教程](新手小白配置教程.html) 和 [发布审查摘要](reports/ArchJIA-发布审查摘要.html)。安装结果为 0=所选路线就绪，2=需要处理环境或连接条件，1=参数/程序错误。没有目标软件也会明确返回待处理。

本包包含独立MCP、24项技能、软件内桥接、Python与可分发依赖、户型候选、语义建筑、原生编辑/截图、CAD文件与DXF/IFC/IDS检查、参数同步、工程后端接口以及完整方案汇报、PPT美化和离线可编辑PPTX。第三方软件、模型权重、账号和商业许可证另行准备。

只配置本项目及自己的软件内入口，保留已有插件与模型。项目级Codex配置需要在受信任项目中加载，见[官方MCP说明](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)。配置后重新打开项目/新会话核对工具加载；不修改用户全局信任或权限。

用 [host-setup](docs/host-setup.md) 查看目标选择、软件版本、真实连接和独立会话启动。用 [维护说明](docs/maintenance-evidence.md) 和 [组件恢复](docs/owned-components.md) 查看更新/修复/回滚/卸载与清理。卸载默认预览，模型与其它插件保留。

本版增加默认 SketchUp 启动修复、带门禁的目录迁移、固定纸张/比例 PDF 检查、明确的旧参数迁移，以及带尺寸/来源表/标题栏的完整正投影模式。Rhino 已有指定版本/引擎的原生验收；这些本机证据不替代收件电脑的新握手。新功能的参数与范围见对应技能和文档。

第二台电脑按 [交付验收步骤](docs/recipient-windows-acceptance.md) 操作，安装后可双击 `Recipient Check ArchJIA.cmd`。该入口检查真实本地 MCP、依赖和文档状态，不会启动宿主或改模型。本版已准备第二机验收工具；独立干净 Windows 实机仍待执行。Revit 实机按本轮范围排除；未安装厂商、其它版本和外部服务不标为通过。

ArchJIA自身增量与第三方复用组件分开标明。第三方作者、商标、许可证与必要署名保留在 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 和 `licenses/`。不将第三方依赖改称自有源码。

方案汇报：先用 `Presentation ArchJIA.cmd` 预检，再按[建筑方案汇报说明](docs/architecture-presentation.md)组织场地、概念、CAD平立剖、建模与效果图，生成可编辑PPTX、讲稿及来源清单。

0.4.9 增加 CAD 尺寸、SketchUp 构件、Rhino 实体、Blender 网格、Revit 楼层、PPT 插版与流线汇报 7 项技能。见 [质量工作流](docs/quality-workflow.md) 和 [来源选择记录](docs/github-skill-selection-20261130.md)。
