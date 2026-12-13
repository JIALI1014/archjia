# 用自己的项目启动 ArchJIA

> 以下双击命令适用于 Windows 完整配置包。GitHub 源码用户可以直接打开 [离线任务书](project-start.html)，也可参照[源码使用说明](SOURCE_DEVELOPMENT.md)用本机 Python 运行检查。

同一套包可接收不同用途、楼栋、分期和改造范围。没有预先选中的项目。已有图纸只做校核时，可以直接进入第三步。

## 1　给项目单独建档

解压到本机可写目录，在包外给本项目建一个文件夹。首次双击[离线任务书](project-start.html)，自行填写或从下列文件导入。修改项目代号与版次，替换示例数字，下载 JSON 到自己的项目文件夹。把文件拖到包根目录的 `Delivery Review ArchJIA.cmd`，查看逐层余量、连接冲突和后续工作建议。浏览器编辑器不需要账户，桌面检查使用随包提供的本地运行环境。

| 示例 | 建议试验 |
|---|---|
| [住宅](project-examples/courtyard.json) | 增加一组居住空间，确认只改变对应分区的余量 |
| [教学与社区共享](project-examples/learning.json) | 删除 B 与 E 的跨栋连接，比较两个入口的覆盖情况 |
| [门诊](project-examples/outpatient.json) | 给两类需要分开的空间加一条不允许的直连 |
| [办公研发](project-examples/workplace.json) | 调整研发空间面积与公共空间预留 |
| [生产与仓储](project-examples/fabrication.json) | 按工艺顺序核对物流入口和空间关系 |
| [展馆改造](project-examples/gallery.json) | 区分保留区域和新增区域并复核跨区通道 |
| [商业与社区](project-examples/market.json) | 按不同运营时段分别保存两版入口与连接 |
| [自定义复合用途](project-examples/custom.json) | 把生态观测换成自己的功能组合，添加楼栋、分区或新空间 |

这些都是虚构的教学数据，不能用作规范指标。项目另需约定场地依据、坐标原点、北向、轴网、单位、高程、保留范围、成果深度和责任人。资料不足的字段登记为待确认，避免沿用其他项目参数。

## 2　先核对面积与空间关系

[任务书](../skills/archjia-project-brief/SKILL.md)和[功能与流线](../skills/archjia-program-flow/SKILL.md)配合使用。可把下面的请求发给已接入的助手。

> 以我指定的任务书为唯一项目来源，先做项目启动检查。把每层超额、缺失连接和跨区关系按编号列出。只为所选软件排任务，先提交一个代表性构件和一张带尺寸的样板图供我确认。不要修改其他项目。

手写文件时按 `archjia-project-brief/1` 的示例结构保存 UTF-8 JSON。

- `project_id` 和 `revision` 区分项目与修订。用 `uses` 自由填写一个或多个功能，用 `stage` 表示设计阶段。
- `levels` 按楼栋、楼层或区域给唯一编号。每区余量等于 `budget_m2` 扣除 `reserve_m2` 和所有空间的数量乘单间面积。已列为空间的面积不要再预留。某区超额会单独报错。
- `spaces` 的 id 全项目唯一，name 为名称，level 引用分区，count 是正整数，area_m2 为单间净面积。若各间有不同的通行条件，请拆成多个编号。
- `entries` 是入口所在空间的编号列表。按两个空间编号组成一对，分别填写已有直连 links、必须直连 together、禁止直连 apart。各对无方向。入口连通性不代表距离、实体通道或疏散合规。需要区分人员、物流或开放时段时，分别建表复查。
- `targets` 只选需要的 cad、sketchup、rhino、revit、blender、d5、adobe、presentation。检查给出后续建议，不自动启动或改写软件。

## 3　验证一个局部，再扩展到全套

1. 按[构件样板](../skills/archjia-detail-prototype/SKILL.md)选择最能暴露问题的交接处，例如洞口、幕墙转角、新旧结构界面。确认截面、缝宽、拆分逻辑与局部改动范围。先改一个实例，复查相邻构件，再决定是否批量应用。
2. 按[成套图纸](../skills/archjia-drawing-set/SKILL.md)建立图号与剖切索引，选择平面、剖面、节点三个观察尺度。先做带真实尺寸的样板图，再核查跨图一致性、打印线宽与版次。
3. 交给助手为当版导出物准备检查清单，带上相对路径、真实文件摘要和核准尺寸。按[图纸精查](../skills/archjia-sheet-detail/SKILL.md)或[网格精查](../skills/archjia-mesh-detail/SKILL.md)填写。将清单 JSON 拖到同一检查入口。发现错误后回原软件修，另存并重新导出，更新摘要复查。不要单靠更改目标值消除错误。
4. 报告区分原软件实测、导出文件检查、待验证。多软件协同需核对每一端实际打开的文档、修订和接收记录。D5 单独确认同步源与显示结果。展示图、图册和汇报只选本版已核对的素材。

立项检查不读取几何。文本 DXF 和 OBJ 的检查范围见各自说明。正式技术审查、无障碍与疏散验算、原生文件检查和实际试印需单独安排。
