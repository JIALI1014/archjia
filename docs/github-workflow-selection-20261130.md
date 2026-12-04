# 补充 GitHub 调研与实际采用范围

2026-11-30。GitHub 连接器要求重新认证，本轮通过公开 GitHub 项目和官方文档继续调研。已有七项质量技能及其固定提交、许可证记录保留，详见 github-skill-selection-20261130.md。Star 是社区关注度，不代表软件版本适配、代码安全或建筑专业验收；本轮不虚报“最高评分全部安装”。

| 项目 | 对本工作流的价值 | 本轮处理 |
| --- | --- | --- |
| [mozman/ezdxf](https://github.com/mozman/ezdxf) | DXF、原生尺寸、图框、纸空间与视口 | 复用已固定的 1.4.5 本地依赖，新增可执行纸空间技能与两项工具；不覆盖原图 |
| [IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell) | IFC/Bonsai、单位、原生 GUID、关系、信息要求 | 复用已固定的 0.9.0.post1 本地依赖，新增 GUID 问题追踪、重要构件缺失与相邻修订复查 |
| [SketchUp 官方 Live C API 示例](https://github.com/SketchUp/sketchup-live-c-api) | 明确离线 SKP 与当前模型接口的区别 | 保留现有原生 Ruby 桥接；增加只读组件装配体拓扑检查，实际宿主测试另验 |
| [Speckle Python SDK](https://github.com/SpeckleSystems/specklepy) | 版本化模型交接与跨软件传递 | 保留已有本地 SDK 路线；没有真实服务和账号时不称云交接成功 |
| [buildingSMART BCF-XML](https://github.com/buildingSMART/BCF-XML) | 带 GUID、视点和状态的问题协作格式 | 作为问题闭环后续互操作目标；本轮产物是实际 JSON 问题报告，不声称实现 BCF ZIP |
| [GenEnv/rhino-gh-mcp skills](https://github.com/GenEnv/rhino-gh-mcp/blob/main/skills/README.md) | Grasshopper 数据树、立面模块、地形与 Ladybug 工作流 | 找到实际技能目录；工具名和插件依赖不同，列候选，未用其桥接替换原协议或声称插件已安装 |
| [hov172/rhino_mcp](https://github.com/hov172/rhino_mcp) | 参数化、城市体量、场地等技能候选 | 留待固定版本、插件兼容与当前 Rhino 小样验收；未按目录存在即算通过 |
| [pyrevitlabs/pyRevit](https://github.com/pyrevitlabs/pyRevit) | Revit 批量检查、图纸与原生自动化工具生态 | 是工具环境，不是可直接丢入的 SKILL.md；候选独立适配，不盲目部署第二套插件或将上游代码改署为自有 |

本轮真正新增的是三个 ArchJIA 自有任务技能：archjia-spatial-coordination、archjia-cad-paper-layout、archjia-openbim-issues。它们使用现有有许可证的引擎和原桥接，增加检查及阶段衔接。不是从候选仓库下载文案就宣称拥有该仓库全部功能。

对精细建模，继续按宿主使用已有技能：SU 组件装配与复用；Rhino 闭合体、裸边和容差；Blender 真实网格、倒角与修改器；Revit 楼层/标高和原生关系。精度来自尺寸、几何和原生语义检查，不来自安装技能数量。PPT 插版及流线节点沿用已验证的汇报后端。

新增入口与验证边界见 [同版衔接流程](coordination-workflow.md)。全部第三方来源记录和许可证继续保留。
