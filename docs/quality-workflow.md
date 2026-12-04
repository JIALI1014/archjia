# 制图、精细建模与汇报检查

0.4.9-preview 的 7 项新增技能按任务调用。先读取同一版轴网、单位、楼层、构件尺寸和目标文档，再选择下面的路径。检查容差、图纸比例与材料构造由项目确定；案例中的数值属于教学约定。

| 任务 | 技能与实际入口 | 交付前检查 |
| --- | --- | --- |
| CAD 平立剖与尺寸 | [图纸尺寸](../skills/archjia-cad-sheet-qa/SKILL.md)；DXF 生成和读回 | 总尺寸、轴跨、净尺寸、单位、原生 DIMENSION、图层可见性、手改尺寸文字、DIMLFAC |
| SU 精细立面与构件 | [窗组和组件](../skills/archjia-sketchup-component-qa/SKILL.md)；窗框/中梃/玻璃助手与 SKP SDK 读回 | 样板开间、实际截面、组件复用、标签、场景及同版 D5 同步 |
| Rhino 曲面与实体 | [实体验收](../skills/archjia-rhino-solid-review/SKILL.md)；指定 GUID 的只读检查 | NURBS/挤出体有效性、闭合、单位、公差及三向尺寸 |
| Blender 建筑细部 | [网格细化](../skills/archjia-blender-mesh-detail/SKILL.md)；修改器求值后的网格检查 | 小倒角、接缝、实例、开边、孤立点、重边使用和法向连续性 |
| Revit 标高与宿主 | [楼层核对](../skills/archjia-revit-level-review/SKILL.md)；原生读回数据与计划 JSON 对照 | 实际 Level ID、统一高程基准、重复/丢失楼层及层间差 |
| WPS/PPT 图纸与效果图 | [汇报交付](../skills/archjia-ppt-delivery/SKILL.md)；离线 PPTX 图像检查 | 有效像素、长宽比、裁边、嵌入媒体和实际播放器表现 |
| 流线、邻接与方案讲解 | [可编辑流线图](../skills/archjia-circulation-diagrams/SKILL.md)；本地 Node 生成 PPTX 与 Mermaid | 同版平面来源、空间路径、住客/后勤分流、文字和箭头可编辑 |

## 初次体验

在完整解压目录中打开 PowerShell，选择新文件名执行 CAD 案例。

```powershell
.\runtime\python\python.exe -B skills/archjia-cad-sheet-qa/scripts/dxf_sheet.py sample 首次尺寸练习.dxf --min-dimensions 5 --expect-mm 8000 --expect-mm 4200 --expect-mm 900
```

输出带五个原生尺寸对象的 DXF，工具立即重新打开它并测量。正式图纸继续走当前 CAD 文档或原有独立文件入口，DWG 和 PDF 在目标应用中再次看图。

用可编辑流线案例测试本地 PPTX 后端。将输出目录换为一个尚不存在的位置。

```powershell
.\runtime\node\node.exe skills/archjia-circulation-diagrams/build.cjs skills/archjia-circulation-diagrams/example.json jobs/first-circulation
```

在 WPS 打开生成的 diagram.pptx，修改任意一个空间名称与箭头。完整方案用原有 Presentation ArchJIA.cmd 与方案汇报技能，插图后再用图像检查脚本复核放映清晰度。

## 环境和连接

完整包附本地 Python、Node、ezdxf 和 PPTX 后端。core 的工程文件检查需要 interop 包，PPTX 生成需要 scene 包，按 docs/package-flavors.md 安装对应可选包。

SketchUp 的保存文件检查读取使用者本机 SketchUpAPI.dll。Rhino 的当前文档检查运行在宿主 RhinoCommon 内；独立 3DM 检查需要使用者环境中的 rhino3dm。Blender 网格检查使用使用者的 Blender。Revit 对照脚本读取实际 Level 导出数据，原生建模仍依赖 Revit 插件和活动项目。

软件窗口操作继续使用已配置的原生桥接。先执行发现与目标 status，再绑定实际文档。保存文件检查、技能可读和活动工作文档连接各自获取证据。

0.5.0 的三个衔接技能见 [同版工作流](coordination-workflow.md)：单位/坐标与构件映射、纸空间出图、IFC 问题定位和复查。技能总数 27；不要一次加载全目录。
