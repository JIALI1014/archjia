# CAD、模型与效果图素材

## 不同素材需要不同证据

PNG/JPEG 是屏幕或图像证据；CAD 矢量图、原生模型、渲染和模拟结果用途不同。记录 source、caption、view、revision 和 evidence kind。不要从像素图推导没有标注的精确尺寸，不从效果图推导结构安全或环境性能。

## 采集路线

| 软件/来源 | ArchJIA 内路线 | 注意事项 |
|---|---|---|
| CAD | `discover.py search "CAD file PDF"`；读取 [CAD文件任务](../../../docs/cad-file-jobs.md) | 文件引擎和交互COM分开；导出独立副本，明确图层、线宽、纸张/窗口和实际比例，PDF整页复核 |
| SketchUp | `archjia_capture_view`，标准front/right/top/axon或current | 先刷新文档/PID，选用户指定模型；该路线恢复相机和scene，不保存模型；current不等于正投影立面 |
| Rhino | 搜索 `Rhino capture`，读取精确schema | 标准正投影视图和透视截图不同；截面需要真实剖切对象/平面，不拿侧视图冒充剖面 |
| Blender | 搜索 `Blender capture` / `create named views` | 绑定目标文档和集合，保留相机/渲染设置；视口截图与最终渲染分别标注 |
| 模型快照转CAD | 搜索 `link prepare drawing`，读取 [正投影图纸](../../../docs/annotated-orthographic.md) | 源构件ID、坐标、切高、视向、单位与role overrides要明确；生成线稿不是全套施工图 |
| D5 | [D5汇报交接](../../archjia-d5-handoff/SKILL.md) | 官方LiveSync与ArchJIA桥是两个系统；仅在真实导出文件存在并读取后纳入汇报 |
| 已有PDF/图纸/图片 | `scripts/report_pdf.py preflight`，`archjia_presentation_pdf_images` 选页导出；PPT后端接收PNG/JPEG | PDF导出记录页尺寸、DPI和源哈希；屏幕图片不证明实际纸面比例，不执行OCR或重建原生CAD |

常规命令使用项目的嵌入式 Python，不要求全局解释器。上表工具均需先搜索和describe，避免猜测参数或启动不存在的服务。

## 一组可讲清楚的立剖面

先在总平/平面标定正北、立面方向与剖切位置。将同版本图面并列，采用一致的高度/标尺。立面讨论材料分段、开窗、层高和入口；剖面讨论空间序列、上下联系、采光和构造意向。放大节点时保留总图定位，不用局部图暗示整套技术设计已经完成。

## CAD与图面可读性

投影仪上能辨认的线宽、图名、轴号、尺寸和材料图例优先；太密的图拆为总览与局部。抠白底或改配色前保留原始图纸；保持设计数据/线型本意。多张图裁切与缩放后，只有有真实比例依据的图才能标比例，屏幕截图可标“示意/不按比例”。

## 模型过程与效果图

过程图从同一原生版本的明确阶段或已保存版本获取；记录修改内容和参数，不用随机旋转制造推演。效果图按总览—到达—公共空间—重点室内/细节组织。后期处理和AI增强图标注“意向”，不能替代可编辑模型、几何尺寸和模拟数据。完整图像优先用contain；需要裁切时说明画面目的并保留原图。
