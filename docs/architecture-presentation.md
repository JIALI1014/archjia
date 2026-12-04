# ArchJIA 完整建筑方案汇报

此模块把本地已有的设计图纸、模型视图、效果图和技术资料组织成可编辑 PPTX。它包括完整方案叙事、两种视觉主题、讲解备注与素材来源记录，不只是立面截图。

## 使用顺序

1. 在具备本地执行能力的 AI 客户端打开 ArchJIA，让它使用 `skills/archjia-presentation/SKILL.md`。
2. 按项目阶段、对象和时长整理：场地与任务、概念推演、CAD 总平/平立剖、建模过程、空间与材料、真实效果图、技术依据、方案回应及下一步。已有信息优先复用，缺少资料时明确列出，不编造设计结果。
3. 各软件先独立检查连接、当前文档及实际输出。原生采集和演示文稿生成是不同操作；D5 图片可以作为本地素材，并不据此宣称已有 D5 自动控制。
4. 运行模板，替换为真实素材并审阅分页：

```powershell
runtime/python/python.exe -B scripts/presentation_workflow.py preflight
runtime/python/python.exe -B scripts/presentation_workflow.py template --confirmed
runtime/python/python.exe -B scripts/presentation_workflow.py plan --spec D:\Project\presentation.json
runtime/python/python.exe -B scripts/presentation_workflow.py build --spec D:\Project\presentation.json --confirmed
```

`template` 输出全方案示例 JSON、示例平面与轴测图片；示例始终标注为随包案例，不能冒充你的项目。默认每次新建独立 jobs 作业，不覆盖现有文件。`build` 可使用 `--output-dir NEW_ABSOLUTE_DIRECTORY`。

## 输出与验证

可编辑 PPTX 包含文字、图注、表格、标注和演讲备注。图片采用原始宽高比完整放置，避免把图纸关键部分裁掉。`black-gold` 为黑金品牌风格；`white-paper` 为白底建筑图纸风格。内容过密会要求缩短或拆页，不静默缩成难读小字。

同步输出讲稿、源图 SHA-256 清单和 HTML 内容审阅页。结构验收入口：

```powershell
runtime/python/python.exe -B scripts/presentation_workflow.py validate --path D:\Project\presentation.pptx
runtime/python/python.exe -B scripts/presentation_workflow.py standard-case --confirmed
```

结构检查覆盖 OOXML、ZIP CRC、内部关系、媒体、可编辑文字、备注及图元边界。标准案例真实生成两种主题的九页 PPTX。HTML 不是 PPTX 的渲染图；正式汇报前仍须用 PowerPoint 等真实软件查看字体、换行、图面清晰度和排版，再排练讲解时长。

## 依赖与边界

full 包包含固定 PptxGenJS 4.0.1 与包内 Node；core 的这一后端需对应 optional-scene。缺依赖时 `preflight` 明确返回 MISSING_DEPENDENCY，不使用全局 npm/Node，不调用云端或模型 API。许可证、固定来源和 vendor 文件哈希在 `providers/presentation`。

输入为本地 PNG/JPEG。DWG、IFC 需要先通过真实可用的独立输出路线取图；本后端不解释原生几何、不自动启动建模软件或执行渲染。已有 CAD 图纸或分析报告的本地 PDF 可以通过独立入口选页转 PNG：

```powershell
runtime/python/python.exe -B scripts/report_pdf.py preflight
runtime/python/python.exe -B scripts/report_pdf.py render --source D:\Project\drawings.pdf --pages 1 2 --dpi 144 --confirmed
```

PDF 栅格器属于 full/optional-interop，使用固定 pypdfium2 5.15.2、Pillow 13.0.0 与已有 pypdf。仅在包内 Python 的独立子进程运行，不调用网络；逐页记录 PDF 来源哈希、页号、页面大小、DPI 和 PNG 尺寸/哈希，源 PDF 保持不变。输出目录必须新建，拒绝加密、损坏、越界页码和超出预算的页面；最多 32 页、每页 3200 万像素、合计 1.2 亿像素，DPI 为 72–300。大幅图纸可降低 DPI 或分批选页。

截图及 PDF 栅格化不能证明 CAD 尺寸、纸面比例、物理性能或建筑合规。需要讲解立面时记录视角、剖切/导出参数，结合平面与剖面说明，不把一张图当成完整设计证据。

详细叙事、PPT 美化、软件取图、JSON 格式和版式限制见技能中的按需引用。
