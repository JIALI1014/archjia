# ArchJIA 旧调用兼容

`scripts/compat_import.py tool` 将已知旧工具名转换为当前 ArchJIA 名称，再按当前公开参数契约校验。它不加载旧 broker、旧插件或旧桥接协议，也不改写参数文件里的模型路径、尺寸和几何。

本轮明确处理三个差异：

| 项目 | 当前契约 | 旧调用的迁移方式 |
|---|---|---|
| MCP-018 · `cad_create_image_plan_template` | `title` 最多 160 个 Unicode 码点 | 159/160 字原样通过；161 字及以上返回 `TITLE_MIGRATION_REQUIRED`，保留来源 JSON。使用新参数文件或明确的 `--title` 审阅替换，绝不自动截断。 |
| MCP-020 · `cad_draw_image_plan` | 必须明确 `confirmed:true` | 缺少、false、数字 1 等值均在 broker 调用前拒绝。仅可在已请求的建模动作上明确提供 true。 |
| MCP-022 · `cad_export_pdf_proof` | 必须明确 `confirmed:true` | 与绘图相同；旧工具别名、dry-run 或历史执行成功都不构成此次授权。 |

## 先检查，再执行

```powershell
runtime/python/python.exe -B scripts/compat_import.py tool cad_create_image_plan_template --params "F:\work\旧 参数.json" --dry-run
runtime/python/python.exe -B scripts/compat_import.py tool cad_create_image_plan_template --params "F:\work\旧 参数.json" --title "已审阅的完整图纸标题" --dry-run
```

`--dry-run` 现在执行真实参数校验，包括必填字段、类型、额外字段、长度、const/enum 和执行网关的实际目标 schema；无效参数返回非零退出码。成功只表示参数契约通过，**不表示引用文件有效、宿主在线或可以建模**。它不获取工作流锁，不创建输出，不连接宿主。完整文件、几何、授权和当前文档身份仍在实际调用时检查。

显式替换标题后去掉 `--dry-run` 才会调用 broker。返回的 `compatibility_review` 记录来源参数哈希、目标 schema 哈希、此次明确改变的字段及最终参数哈希；源 JSON 始终保留。超长原文仍在源文件，审阅记录保留其字符数和哈希，不把截断值伪装成原文。

`--confirmed` 是本次命令的明确授权，可为缺少该字段的已审阅原生操作添加 true；不会保存回源文件。若源 JSON 已写 `confirmed:false` 或其它非 true 值，而命令又给 `--confirmed`，返回 `CONFLICTING_CONFIRMATION`，须先澄清并修订参数，不能静默覆盖拒绝值。一次 dry-run 通过也不会授权下一次不带确认的调用。

重复 JSON 字段（包括重复 confirmed）和 NaN/Infinity 输入拒绝；避免同一参数文件产生两种解释。实际执行仅提交一次正常 broker 调用，超时或未知结果不会自动重放。

## 验收范围

`tests/test_compat_call_contract.py` 覆盖 159/160/161 字、中文/emoji、两工具的 missing/false/true、数字伪真值、明确授权与冲突、无效 schema、重复字段、未知结果零重放以及中文空格路径。`tests/test_compat_import.py` 保留便携项目导入与旧 CLI 的检查。

实际离线测试比较规范入口与兼容入口生成的模板字节；标题和来源图像路径保持一致。绘图/PDF 参数与回执等价用内存原生适配器进行契约测试，**不当作 CAD 实机验收**。静态原包 schema 比较不执行原 broker，也不等同于原版应用行为的 A/B 证明。这三处安全契约仍有意保留，兼容入口提供明确迁移结果，不承诺不加审阅即可重放全部旧参数。
