# ArchJIA 分包说明

所有包的版本为 `0.4.9-preview`，平台为 Windows x64，Python ABI 为 `cp313-win_amd64`。full/core 含相同的核心代码、技能、桥接和 Python 基础环境，差别在于可选依赖是否随包附带。列出一个工具不代表相关依赖、软件、账号或文档已就绪。

| 包 | 主要内容 | 使用边界 |
|---|---|---|
| `core` | 核心调度/MCP、技能、原生桥接、嵌入式 Python 与标准库、RBZ 附件 | 基础宿主建模需要用户已安装兼容软件并完成握手/文档读取；依赖几何/IFC/工程库的路线需要相应包 |
| `full` | core 加下列四组内容 | 仍不包含商业宿主、许可证、账号、模拟器或模型权重 |
| `optional-interop` | `runtime/site-packages`、`runtime/interop-site` 及对应锁文件 | DXF/IFC、几何和 PDF 依赖，包括固定 PDFium/Pillow 的真实 PDF 页面转 PNG；导入通过不证明全部模型转换通过或纸面比例正确 |
| `optional-engineering` | `runtime/backends-site`、`runtime/backend-licenses` 及锁文件 | 依赖同版 interop；工程库可导入不等于已安装 EnergyPlus/Radiance 或完成远程认证 |
| `optional-scene` | `runtime/node`、`runtime/pascal`、`tools/npm`、`providers/presentation` | Node/Pascal 与本地 PPTX 汇报；PPTX 需该组或 full，core 的 Python 入口会明确报告缺依赖；预检不会打开连接器、重置场景或上传数据 |
| `optional-render` | `runtime/provider-artifacts`、固定 ComfyUI 源码、项目 pip 工具 | 属于源/组件准备；不自动启用插件、安装模型、启动服务或证明已渲染 |

精确目录及单文件边界由 `scripts/package_layout.py` 和发布契约共同约束。包中的 metadata、许可和 SBOM 不授权覆盖额外目录。不要把不同版本或不同 ABI 的包拼在一起。

## 按需安装

希望以后单独增减依赖时，先完整解压并初始化 core。可选包使用其原始 ZIP 和已经审阅的 ZIP SHA-256，由工具提取、校验和登记；不要手工覆盖文件，不使用全局 pip。

```powershell
runtime/python/python.exe -B scripts/optional_packs.py status
runtime/python/python.exe -B scripts/optional_packs.py install --package D:\ArchJIA-releases\ArchJIA-optional-interop-0.4.9-preview.zip --sha256 REVIEWED_ZIP_SHA256 --confirmed
runtime/python/python.exe -B scripts/optional_packs.py preflight --group interop
```

安装 engineering 前先安装 interop。安装器检查基础版本、ABI、已有核心代码、固定依赖、路径碰撞及现有文件；进行中的工作流会阻止运行时改动。事务记录、来源清单和 SBOM 留在项目本地，不改其他 Python 环境，也不启动建模软件。

可选组预检分别检查导入、随包 Node 或组件可用性。render 的源文件可用不等于服务/模型可用；scene 预检不建立可能重置场景的 Pascal 连接。本地 PPTX 后端使用固定版本 PptxGenJS；安装内容与 package-lock、source-lock 中的模块版本和文件散列同时核对，不需要全局 npm 安装。进一步操作仍遵循对应技能中的真实授权与能力检查。

## 移除已登记的可选组

```powershell
runtime/python/python.exe -B scripts/optional_packs.py plan-remove --group engineering
runtime/python/python.exe -B scripts/optional_packs.py remove --plan REVIEWED_PLAN_PATH --sha256 REVIEWED_PLAN_SHA256 --confirmed
```

依赖者要先移除，再移除被依赖的 interop。预览绑定登记状态和每个文件哈希；后续手改或冲突会阻止移除。失败恢复保留事务收据；`recovery_required` 不是成功，不自动重放。

full 中的随包依赖属于基础清单，不能假装是后来安装的 overlay 而单组删除；需要这种方式时选择 core。托管模式的版本槽也禁止就地叠加可选包，应切换经过完整健康检查的 core/full 槽，详见 [维护与发行](maintenance-release.md)。

## 构建与证据

统一入口 `scripts/release.py --output NEW_EXTERNAL_DIRECTORY --regression PASSED_REGRESSION_RECEIPT` 默认构建六种包，各做两次独立封装比较。每个包保留自己的精确清单、SHA-256、SBOM 和发布契约；依赖锁和安装包记录不一致会阻断。发布者和接收者应保留各自的回执，不能用“full 文件更多”推断所有外部服务或宿主已通过。

签名更新源、正式证书和第二台干净 Windows 的状态见 [发行契约与签名](release-contract-signing.md) 及当前发布报告。分包本身不提供网络账号、商业许可或 AI 模型权重。
