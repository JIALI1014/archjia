# ArchJIA 独立 CAD 文件任务

此路线调用已安装且 Autodesk 数字签名有效的 `accoreconsole.exe`，从明确指定的 DWG/DXF 在独立进程生成新 DWG、回检 DXF 和可选 PDF。它不使用桌面当前文档，不设置 COM 注册，不修改许可。

先通过 `archjia_plan_export_dxf` 从已校验的图纸生成毫米制 DXF，再发现 `archjia_cad_file_job_prepare` 与 `archjia_cad_file_job_run` 的精确 schema。也可使用 CLI：

```powershell
runtime/python/python.exe -B scripts/cad_file_job.py prepare --input F:\projects\house\reviewed.dxf
runtime/python/python.exe -B scripts/cad_file_job.py run --manifest F:\ArchJIA\jobs\cad-file\JOB_ID\job.json --sha256 MANIFEST_SHA256 --executable "F:\AutoCAD 2023\accoreconsole.exe" --confirmed
```

准备不启动 CAD，返回 manifest、SCR 脚本和哈希供审阅。运行再次核对来源及脚本内容，先在隔离子进程检查 DXF 来源和验证依赖，再写排他的提交回执、PID、原始日志和产物哈希。输出已存在、来源被改动、重复提交、无效程序签名或输出缺失都会阻止成功结论。超时只停止本任务创建的独立进程，保留日志和已有产物，禁止自动重放。

退出码为零仍需通过 `validation.json`：读回 DXF 必须能被 ezdxf 解析和审核；DXF 输入还比较 Model 空间的实体类型/数量、图层数量、单位及主要几何属性。几何比较覆盖 LINE、LWPOLYLINE、ARC、CIRCLE、TEXT、DIMENSION 和多段线边界 HATCH，坐标按图纸单位保留六位小数进行保守比较。尺寸分别记录几何实测和原厂缓存；缓存 `actual_measurement=-1` 不等于几何尺寸为负。未覆盖的实体类型会明确列在 `geometry_unchecked_types`，不能把类型数量一致解释为全部几何、块内容、字体或样式完全一致。审核只在内存中进行，不保存或修复来源文件。

PDF 使用 pypdf 解析，检查页数、有效页框、非空内容和绘制操作；只有文件头或空白页不能通过。自动验证的 `visual_layout_verified` 保持 false，中文可读性、字形、尺寸避让和整页排版需要另行渲染并记录目视复核。检查日志中的原厂 PDF 字典警告会保留。DWG 文件头和读回 DXF 均会检查，但二进制 DWG 输入没有可直接比较的源 DXF 几何基线，回执会明确标注。以上可选库只加载在子进程，不改变桥接或工程库环境。

默认 `plot_mode: "fit"` 保留 Model 范围、横向、居中、适合纸面的原行为。默认纸名为空，使用 `DWG To PDF.pc3` 的当前纸张；不能据此称为 A3 或固定比例出图。

固定比例使用 `plot_mode: "fixed"`，同时明确 `paper_name`、`paper_size_mm`、`plot_window_mm` 和 `scale_denominator`。窗口为毫米世界坐标 `[xmin, ymin, xmax, ymax]`；比例分母 50 表示纸上 1 mm 对应模型 50 mm。纸名必须是当前驱动实际支持的完整名称，中文语言包的“毫米”与英文“MM”不可相互假定。`orientation` 可选 `landscape` / `portrait`，`lineweights` 控制线宽打印。新 manifest 为 `archjia-cad-file-job/2`；既有 version 1 manifest 仍按原来的 fit 脚本核对。

```powershell
runtime/python/python.exe -B scripts/cad_file_job.py prepare --input F:\projects\house\reviewed.dxf --plot-mode fixed --paper-name "ISO full bleed A3 (420.00 x 297.00 毫米)" --paper-size-mm 420 297 --plot-window-mm 0 0 20000 14000 --scale-denominator 50 --scale-proof F:\projects\house\scale-proof.json
```

上述纸名是本机 AutoCAD 2023 中文驱动的实测值，收件电脑应先确认。准备阶段拒绝无效比例、倒置窗口、纸张方向不一致和控制字符，不启动引擎；执行前再次核对 manifest、SCR 和来源哈希。毫米 DXF 在启动前检查单位，原生脚本也检查 `INSUNITS`。含中文路径或纸名的 SCR 保持 ASCII，通过 LISP 字符表达式传入 Unicode；若该安装的 Unicode LISP 条件不满足，任务失败并保留证据，不修改全局 `LISPSYS`。

固定比例的请求与实际印刷长度验证分开。可选 `scale_proof` 指定源 DXF 中一条唯一、明确颜色的平面 LINE；例如下面的线长 1000 mm，在 1:50 下应为 20 mm：

```json
{"line_mm":[1500,10500,2500,10500],"color_rgb":[240,0,200],"tolerance_mm":0.1}
```

验证先核对源/读回 DXF 的真实端点、颜色和毫米单位，再解析 PDF 描边线，合成图形矩阵、Form XObject、`UserUnit` 与页框，量测物理长度。文字写着“1000”或“1:50”不能充当比例证据。页面尺寸容差为 0.2 mm；标尺容差显式给出，最大 0.2 mm。复杂且无法证明的裁切形状会阻止标尺通过；后续遮挡和整页字形仍属于目视复核。没有提供有效标尺时，`physical_scale_verified` 为 false，不能仅凭 requested fixed 状态宣称物理比例已验证。

C12 本机实测使用全新独立文件任务：A3 页框为 420.1583 × 297.0389 mm，1:50 的 1000 mm 标尺在 PDF 中为 20.0237 mm。另一个全新 1:100 输出实测为 9.9907 mm，按预期 1:50 契约复验被拒绝；错误 A4 页框声明也被拒绝。原始来源和首次 PDF 哈希保持不变。两种渲染器 Poppler/PDFium 的整页 PNG 已目视确认中文、尺寸留白、页框和三档线宽；PDF 描边宽度分别约 0.1693、0.5080、1.0160 mm，对应 0.18、0.50、1.00 mm 的示例，差异在 0.03 mm 容差内。原厂矢量量化与所选打印机影响输出，正式图纸仍应按项目的比例、字体和排版要求逐份核验。

开发验收证据分别保留在 `jobs/stage2-c12/9398815c370948a79e32d26420dce05e/acceptance.json`、`jobs/stage2-c12-negative/9a087a89e8be4bc3a62c612ccc2f082c/acceptance.json` 和 `jobs/stage2-c12-review/a60aa6055c124853af7a0026acdfe00a/review-final.json`。这些是本机固定测试图的证据，不代表全部宿主版本、图纸和收件电脑已经验收。临时 PDFium/Pillow 渲染依赖及许可证只保存在审计目录，未加入产品运行环境。

真实测试覆盖 18 类输入构件的转换，原厂引擎保存 DWG、读回 DXF，实体类型/数量与毫米单位一致，并生成原生 PDF。增强验证另外检查中文源文件名、主要几何、尺寸实测，并将新保存的 DWG 在另一个独立进程重新打开，比较两次读回的几何。具体回执见 `_audit/deployment-completion/cad-file-semantic-validation.json`。交互 COM 的安装与连接条件需在收件电脑重新检查。文件任务成功不代表桌面 COM 已连接。

原厂依据：[Core Console 脚本课程](https://static.au-uw2-prd.autodesk.com/Class_Handout_BES227196_AutoCAD_Scripting_from_the_Core_AutoCAD_Core_Console_Mike_Best.pdf)、[SAVEAS](https://help.autodesk.com/cloudhelp/2023/ENG/AutoCAD-Core/files/GUID-1FF801F9-7FEE-4494-854D-4704A7784232.htm)、[打印](https://help.autodesk.com/cloudhelp/2023/ENU/AutoCAD-GettingStarted/files/GUID-F5A39DF2-41FE-4341-BF26-AC620B3905F3.htm)。


## 分发包说明

本文中的 `_audit/`、开发者作业和早期验收数字是开发过程记录，不随干净包分发，也不是收件电脑已连接的证据。收件电脑需重新运行安装与当前文档检查。版本与范围以[发布审查摘要](../reports/ArchJIA-发布审查摘要.html)为准。
