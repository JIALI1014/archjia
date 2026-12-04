# ArchJIA 独立 ComfyUI CPU 运行环境

本组件提供本机 ComfyUI 引擎，不训练模型，也不附带扩散模型权重。服务连通与拥有可用绘图模型是两个状态：`CONNECTED` 表示读取到真实 `/system_stats`；`MODEL_REQUIRED` 表示 `models/checkpoints` 没有 checkpoint，不能据此宣称可以生成建筑效果图。已有 checkpoint 也仅报告 `CHECKPOINT_PRESENT_UNVERIFIED`，仍需用对应工作流实际验收。

2026-11-17 本机验收：固定提交的选择性运行源码共 874 个文件已验证；74 个引擎依赖 wheel 中 24 个通过官方 SHA-256 并保留，另有独立 Torch wheel。其余依赖下载在有限重试中出现读取超时、达到时间预算，独立 `comfy-site` 尚未建立；服务为 `UNAVAILABLE`，绘图模型为 `MODEL_REQUIRED`。系统代理请求和仅单次进程的无代理直连均未完成大文件测试。没有下载 checkpoint，也没有执行图像生成。当前不能宣称引擎或建筑出图可用。最新观察保存在 `.archjia\runtime-status.json`，使用 `--status` 可重新读取实际状态。

## 隔离与来源

- 源码：[`Comfy-Org/ComfyUI`](https://github.com/Comfy-Org/ComfyUI/tree/e9afbccc2669677076feb08e52658f129cd8c12b)，固定提交 `e9afbccc2669677076feb08e52658f129cd8c12b`，保留其 `LICENSE`。第三方源码及模型各自的许可证继续适用。
- 源码目录：`F:\ArchJIA\providers\comfyui`；独立解释器与依赖：`runtime\comfy-python`、`runtime\comfy-site`。不会安装到系统 Python 或现有建模环境。
- GitHub codeload ZIP 在当前网络曾被截断，因此使用固定提交的逐文件 raw 下载；每个发布文件都验证 Git blob SHA-1 和字节数。已验证文件可在下一次运行复用，发现本地源码被修改会保留并停止。
- 这是一份选择性运行源码，不是完整仓库。`archjia-source.json` 列出全部包含和排除文件。跳过 CI、测试、蓝图和大于 4 MiB 的可选 tokenizer 数据；使用相关大型语言模型时需另行准备匹配数据。
- 原始 `requirements.txt` 不修改；`.archjia\requirements-engine.txt` 仅排除可选的示例模板媒体包和内嵌文档包，保留真实前端和引擎依赖。依赖的精确版本与来源见 `.archjia\pip-install-report.json`，不是所有未来版本的兼容承诺。
- Windows torch wheel 来源于官方 PyPI，安装前核对官方 SHA-256。其他 wheel 也由官方 PyPI 元数据定位，以有限并发的 HTTP Range 下载，并在完整 SHA-256 通过后发布，再从本地 wheel 安装。

## 命令

在 PowerShell 中执行：

```powershell
& F:\ArchJIA\runtime\python\python.exe -B F:\ArchJIA\scripts\comfy_runtime.py --status
& F:\ArchJIA\runtime\python\python.exe -B F:\ArchJIA\scripts\comfy_runtime.py --install
& F:\ArchJIA\runtime\python\python.exe -B F:\ArchJIA\scripts\comfy_runtime.py --start
```

`--install` 需要网络；源码和 wheel 下载都有时间与重试上限。源码逐文件验证，依赖在本地解析后才安装到独立目录。失败会报告具体错误，不冒称已安装或已启动。

pip 会在下载/实际安装之前写出 report，因此仅有报告不证明安装成功。`DEPENDENCIES_INCOMPLETE` 表示尚无完整安装证据；即使报告与依赖目录都存在，也只显示 `INSTALL_REPORT_PRESENT_UNVERIFIED`，仍须实际导入依赖并启动健康接口。缓存仅复用通过对应 SHA-256 的完整 wheel，未完成的 wheel 不作为已下载包。

启动使用 `--cpu --listen 127.0.0.1 --port 8188 --offline --disable-auto-launch --disable-all-custom-nodes`，通过 Windows 隐藏进程运行。CPU 路径避开当前 NVIDIA 驱动与新版 CUDA 的兼容问题，不修改驱动。服务只监听回环地址，禁用第三方自定义节点和云 API 节点，不自动打开浏览器。

启动等待最多 60 秒。超时返回 PID 与日志目录，需先检查该进程，避免重复启动。已有健康的 8188 服务会直接复用并标明不是新启动的自有进程；未知服务占用端口时停止，不终止或替换它。

日志与进程记录：

- `providers\comfyui\.archjia\stdout.log`
- `providers\comfyui\.archjia\stderr.log`
- `providers\comfyui\.archjia\process.json`
- 健康接口：`http://127.0.0.1:8188/system_stats`

未提供自动强杀进程或驱动修复。需要停止时应先核对 `process.json` 的 PID 与命令行，避免操作其他软件。

## 模型与验证边界

CPU 可以运行支持的工作流，但大型生成模型可能非常慢且占用大量内存。后续应按所选模型的许可证、内存要求与工作流节点，单独配置 checkpoint、VAE、文本编码器等文件。单个 checkpoint 文件存在不能证明整个模型组合可用。

无需 checkpoint 的 `EmptyImage → SaveImage` 小图仅能验收队列、节点执行和文件输出；它是程序生成的纯色测试图，不是扩散模型推理结果，也不是建筑效果图。真实建筑图像工作流需要另行用合法权重验收。

隔离单测：

```powershell
& F:\ArchJIA\runtime\python\python.exe -B -m unittest discover -s F:\ArchJIA\tests -p test_comfy_runtime.py -v
```

单测使用临时目录和假网络/假进程，覆盖源码哈希与恢复、篡改保护、路径校验、wheel 分段完整性、缺模型状态、端口占用和 CPU 启动参数；不下载模型，不启动真实软件。
