# ArchJIA 同版模型、图纸与交付衔接

0.5.0-preview 增加三个技能和五个可调用工具，复用原有 MCP、桥接及隔离 DXF/IFC 引擎。按任务选择软件，不必为了演示而让所有软件重复创建同一个主模型。需要展示当前软件时，执行仍在绑定的真实文档中完成。

## 从设计参数到最终汇报

1. 确定主模型、源文件、修订号、轴网、楼层、毫米单位及允许编辑的构件。源文件的 SHA-256 绑定本次设计，source_id 贯穿派生图纸和模型。
2. CAD 先完成当前阶段平面、立面、剖面及尺寸，实际读回对象和标注。使用 archjia-cad-sheet-qa 检查几何长度、DIMLFAC、文字和图层；参考值来自任务书。不能以画出来的尺寸文字代替原生尺寸。
3. 要检查多软件位置时，用 archjia-spatial-coordination 约定原点、XYZ 轴、单位和刚性变换，读取至少三个非共线平面控制点或四个非共面空间控制点。观察文件需要记录真实宿主文档和对象 ID。
4. SU 复用组件、Rhino 检查实体与容差、Blender 检查网格和修改器、Revit 检查原生楼层/构件。按本轮选定的软件执行；材料键、楼层及构件 ID 使用相同映射。每个阶段有自己的原生回执和实际读回。
5. CAD 纸空间副本用 archjia-cad-paper-layout 创建 A1/A2/A3/A4 图框、锁定视口和 1:N 比例。它保留原图，拒绝无声裁切。实际 CAD 中选择打印设备，按纸空间 1:1 输出，并量取 30 mm 校准线。设备、字体、CTB/STB 和打印后 PDF 独立检查。
6. IFC 交付先做已有 EXPRESS/IDS 验证，再用 archjia-openbim-issues 定位 GUID、放置、空间关系和本次约定的 source_id。重导出同项目的新修订，比较问题，保留重要构件 GUID；本次未再观察到的问题仍需人工或原生复查后关闭。
7. D5 采用实际版本支持的官方同步插件。保存当前 SU 修订，确认连接与 LiveSync，再改变一个可追踪构件，观察 D5 真正接收。记录前后画面和时间。插件存在、按钮亮起和文件导出分别不等于接收成功。
8. WPS/PPT 使用同修订图纸、模型视图和效果图，记录来源；真实截图、软件渲染和 AI 生成效果图分别注明。动画与最终模型版本相符。检查实际播放器中的清晰度、裁边和动画。

## 可运行入口

使用 discovery 搜索“坐标 数据链”“CAD 纸空间 出图比例”“IFC 问题单”，再 describe 所选工具查看精确字段。也可用统一 CLI：

```text
runtime/python/python.exe -X utf8 -B scripts/coordination_workflow.py --tool TOOL_NAME --params ABSOLUTE_JSON
```

| 工具 | 实际作用 |
| --- | --- |
| archjia_coordinate_example | 在新目录写入五宿主单位/坐标教学数据并计算验证；不操作任何宿主 |
| archjia_coordinate_check | 核对观察文件的散列、控制点、单位变换、source_id、原生 ID、材料/楼层和修订 |
| archjia_cad_paper_layout_create | 从毫米二维 DXF 创建新纸空间副本，保留可编辑图框、比例及校准线 |
| archjia_cad_paper_layout_check | 重新读取 DXF 布局和视口，检查单位、1:1 打印参数、视口锁定及 1:N |
| archjia_ifc_issue_review | 从真实 IFC 导出读取 GUID/单位/放置/空间关系并比较相邻修订的问题 |

创建副本或教学案例要求 confirmed:true。只读检查仍写入本地 jobs 下的检查报告，保留问题明细。

## 坐标观察契约

根 schema_version 为 archjia-coordinate-exchange/1；样例定义完整字段。项目控制点用毫米，宿主 units 可为 mm、cm、m、in、ft。to_project_mm 是行优先 4×4 刚性矩阵：先将宿主坐标转毫米，再旋转/平移；平移列用毫米。拒绝把单位缩放再塞进矩阵导致重复换算。

观察文件支持 native-api、file-sdk、synthetic、declared 读者类型。native-api 要带进程号、document_key 与路径；file-sdk 要指向实际存在的绝对保存文件并绑定文件散列。后两类只用于数值教学或声明值。哈希确认字节没有变化，不能证明是谁采集的或证明记录内容真实。检查器不会自行调用所有宿主来产生观察。

使用原有 scripts/live_workflow.py 时，可在 preflight 和 run-step 加 --exchange ABSOLUTE_PATH。检查会要求同一源文件/修订、本轮宿主齐备，且不是教学/声明记录；原生观察还要匹配阶段清单的目标文档。阶段前后检查输入字节，报告随阶段回执保存。实际几何读回、对象数量和原生身份校验仍由原有阶段执行器完成。提交后失败或断线时保留不确定状态，不自动重放。

这条链检查选定构件范围的数值及映射。它没有自动把任意 Revit 族、Rhino 曲面和 SU 组件变成完全等价、任意方向可编辑的 BIM 对象。地理坐标转换、碰撞检测和各专业规范另验。扩展双向编辑前，先选定主模型与具体可编辑字段，再做小样往返实验。
