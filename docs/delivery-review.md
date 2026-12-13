# 交付复核　｜　先试一次，再换成自己的项目

> 以下双击命令适用于 Windows 完整配置包。GitHub 源码用户可以直接打开 [离线任务书](project-start.html)，也可参照[源码使用说明](SOURCE_DEVELOPMENT.md)用本机 Python 运行检查。

双击根目录的 **Delivery Review ArchJIA.cmd**，即可离线试跑。第一个练习只改汇报，计划更新 deck 与 pdf。第二个练习中，三层 C03 走道在 CAD 为 3000 mm，在 SU 为 3 m，在 Rhino 为 2980 mm。看到偏差 −20 mm 表示程序识别出了预设问题。示例只用教学 JSON，不附带客户工程。

也可以把一个已保存的 PPTX 拖到这个入口，查看图片在哪几页。未指定原图和目标时，只出清点结果。需要正式复核时，可把 JSON 清单拖入同一入口。

## 交给当前 AI 客户端

在已接入 ArchJIA 的会话使用下面任一句话。请把文件夹或清单路径一并告诉它。

- “这次只改汇报第 8 页。先核对我的工作件和交付件，列出能继续用的文件与要重出的 PDF。保留旧版。”
- “复核三层走道净宽。用同一版 CAD、SU、Rhino 的实测记录，按楼层和构件列差异。缺证据时告诉我需要补哪个软件的读数。”
- “这份汇报要求至少 6 张不同的效果图，覆盖入口、展厅和庭院。给我页码、未匹配的图片和需要人工复核的转码图。”

三种清单均为 UTF-8 JSON，最多 2 MiB。工具只有一个参数 manifest_path，传本机清单的绝对路径。清单内部用相对于该目录的路径，文件放在同一文件夹或其下级。避免共享盘、映射盘、符号链接及上级路径。归档前由负责人保留原始核准版本及其 SHA-256，可用 PowerShell 的 `Get-FileHash -Algorithm SHA256 -LiteralPath '文件路径'` 计算。验证旧版时不要用待查文件重新生成历史基线。

## 1　版本和影响范围

参考 [revision.json](review-example/revision.json) 与 [技能](../skills/archjia-revision-review/SKILL.md)。示例中的 deck.json 和 pdf.json 只是占位的教学文本。实用时换成真实成果与各自的摘要。给同一成果的外发副本增加 delivered，填写其 path 和 sha256。依赖方向写成“下游 depends_on 上游”。若交付图纸另存后摘要不同，先核对图元和原生回执，再决定是否建立新基线。

| change | 使用时机 |
| --- | --- |
| presentation-only | 只改汇报或 PDF，先复核引用的图纸 |
| visual-proposal | 截图改图，保留原图，视觉确认和模型修改分开 |
| local-geometry | 选定主模型及构件，预览后再单独确认，回读并复核依赖 |
| full-demo | 按 CAD、SU 与 Rhino、D5 实时接收、WPS 放映的顺序分别验收 |

planned_ids 是本次计划，review_ids 是异常文件及其下游，reusable_ids 只表示从文件版次看可以复用。未登记的依赖无法自动推断。若计划为空，应补齐本次目标。只要其他专项检查未通过，仍需复查对应成果。执行真实改动前先核对当前文档、选区与授权。

## 2　跨软件尺寸

参考 [dimensions.json](review-example/dimensions.json)、[单份记录](review-example/cad.json) 与 [技能](../skills/archjia-dimension-review/SKILL.md)。建议各软件分别提供带有 host、revision、unit、measurements 的原始 JSON。清单 sources 只登记其路径、摘要和相同的三项元数据，工具从核过摘要的记录读数。单位允许 mm、m、in。每项按楼层、稳定构件编号、测量项对齐，CAD 在前。容差按项目填写。缺测、超差、不同版均需复核。

如果 sources 直接内填 measurements，程序按填写值比较并校验所指文件摘要。内填值与原生模型的对应必须另验。对账不直接测量 DWG、SKP、3DM 或 RVT。走道要量饰面或柱边间的最小净距，手工覆盖的标注和轴距都不能代替实测。

## 3　汇报图片与空间

将核准原图放在 PPTX 旁的“效果图”子目录。在包根目录用 PowerShell 运行以下示例，换成实际文件路径。第一条命令在汇报旁新建草稿，拒绝覆盖已有文件。

```powershell
.\runtime\python\python.exe -B scripts/delivery_review.py "D:\项目\汇报.pptx" --renders "效果图" --revision R02 --minimum 10 --draft review-R02.json
.\runtime\python\python.exe -B scripts/delivery_review.py "D:\项目\review-R02.json" --human
```

运行第二条前，将草稿内各图的“待分类”改成实际空间，在 required_spaces 指定必须覆盖的空间。可用 expected_slide_count 指定总页数，slides 列出必需页码，从 1 开始。去掉 --human 可以获取完整摘要和逐页 media 列表。返回码 0 表示请求成功，2 表示发现问题或输入错误。草稿和 INVENTORY_ONLY 的 passed 为空。

核对可见页直接引用的 PNG、JPEG。只认核准原图的字节摘要和已有署名复核的转码关系。同一原图重复放置只计一次。未自动识别相似构图、主观质量、遮挡和错误的空间标签。转码图需人工打开核对，再按[技能示例](../skills/archjia-deck-review/SKILL.md)登记 reviewed_media。严禁代填复核人。单份 PPTX 最大 256 MiB，单张图片最大 64 MiB。最后另做 WPS 放映、PDF 逐页检查和视频播放验证。
