# ArchJIA 0.9.0-preview · Windows 完整包

> 以下双击命令适用于 Windows 完整配置包。GitHub 源码用户可以直接打开 [离线任务书](project-start.html)，也可参照[源码使用说明](SOURCE_DEVELOPMENT.md)用本机 Python 运行检查。

2026-12-13　｜　基于 0.8.0-preview　｜　35 项技能 · 169 个工具

这版优先解决返工和发错版本。原有 CAD、SU、Rhino、Blender、Revit、D5 交接、设计画布、Adobe 与汇报流程继续保留。新增三种本地检查，均可独立运行。先看[实操与验收边界](delivery-review.md)。

| 问题 | 新工具 | 应采取的行动 |
| --- | --- | --- |
| 同名图纸是否仍是核准版本 | archjia_revision_review | 分列计划改动、异常依赖与复用候选 |
| 同一构件在几个软件里是否同尺寸 | archjia_dimension_review | 从已登记 JSON 读数，按毫米比较 CAD、各模型及设计目标 |
| 约定的效果图是否上了指定页 | archjia_deck_review | 检查引用、原图摘要、复核过的转码与缺少的空间 |

## 接入与回退

先在独立短路径解压。双击 Delivery Review ArchJIA.cmd 试跑，不需登录或打开设计软件。确认后按包内新手教程接入所需客户端。已打开的客户端需重新加载技能和工具清单。切换前保存原项目，保留旧包、授权配置及各自的任务目录，勿把新文件直接覆盖到在用目录。托管安装按原维护流程切换，切回旧程序无法撤销模型修改。

当前客户端选择模型。可使用已经开通的 6.3 会话，包内不写死模型编号，不复制登录信息或发放 API 权限。图片编辑、原生宿主、D5 同步与 WPS 放映分别验证。没有修改宿主桥接协议。发行仍为未签名的开发者预览。

## GitHub 选型记录

2026-12-13 复核公开仓库的下列文档。最后一列是查询时对应文件的 Git blob SHA，用于复核所读版本。链接指向各自分支，后续内容可能变化。新增检查由 ArchJIA 自行实现，未引入新第三方技能正文、依赖、后台服务或在线上传。

| 来源 | 取舍 | 文件指纹 |
| --- | --- | --- |
| [specklesystems/specklepy](https://github.com/specklesystems/specklepy/blob/main/README.md) | 对照项目版次与对象关联，保留本地文件流程 | `06bcc212bc28def94da367275932e26146f81e94` |
| [mozman/ezdxf](https://github.com/mozman/ezdxf/blob/master/README.md) | 参考 DXF 实体读取与标注检查，保留原有 DXF 工具 | `bddd26af7d9224d3bbb2b3cb7fe03089e7298055` |
| [buildingSMART/IDS](https://github.com/buildingSMART/IDS/blob/development/README.md) | 把信息要求列成可校验的检查项，尺寸清单另有独立格式 | `976c97b69bed2bdf9265a35d74faee15d244894c` |
| [IfcOpenShell/IfcOpenShell](https://github.com/IfcOpenShell/IfcOpenShell/blob/v0.9.0/README.md) | 继续走既有 IFC 交换与复核流程 | `e21f8f9a3d871608af3a64361bd3eebc52bddb88` |
| [dotnet/Open-XML-SDK](https://github.com/dotnet/Open-XML-SDK/blob/main/README.md) | 按演示顺序和关系文件核对图片 | `017de9265c0f1e561ee5c756ea3377edeb1492d2` |
| [gitbrent/PptxGenJS](https://github.com/gitbrent/PptxGenJS/blob/master/README.md) | 沿用包内的可编辑汇报生成流程 | `19b19e8cedb97e99cc48ad7b7d75693f4c9e5258` |
| [anthropics/skills](https://github.com/anthropics/skills/blob/main/skills/pptx/SKILL.md) | 核对了 PPTX 技能的适用场景，采用自写的建筑交付规则 | `6857031b6d9942039b9fe1871887910e8f5c5ff5` |
| [apache/poi](https://github.com/apache/poi/blob/trunk/README.md) | 对照 Office 文档处理方案，没有引入 JVM | `c67dcb7181912627e0ff13ea875b46810f0eb938` |

下一步优先考虑在各宿主的只读回执中直接写出同一格式的测量记录，再做独立新电脑实测。跨软件自动回写、自动批准改模、转码图无人工确认即通过均未启用。
