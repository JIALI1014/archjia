# ArchJIA 软件部署与连接

双击 `Install ArchJIA.cmd` 或 `Repair ArchJIA.cmd` 会配置本项目 MCP、技能，并自动选择实际发现的软件部署自有入口；自动发现范围包括 SketchUp、Rhino、Blender、Revit、CAD。显式 `Targets` 保持严格选择，`Exclude` 可排除软件。Python 底层命令未指定目标时仍以原四个目标为默认；新手入口先生成自动计划再选择。安装不关闭软件，不替换其它插件，也不等于当前文档已连接。

```powershell
runtime/python/python.exe -B scripts/connect_hosts.py discover --hosts sketchup blender cad
runtime/python/python.exe -B scripts/connect_hosts.py plan --auto-targets --exclude revit
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./ArchJIA.AutoConfigure.ps1 -Plan -Exclude revit
runtime/python/python.exe -B scripts/connect_hosts.py deploy --hosts sketchup blender cad --dry-run --cad-backend file
runtime/python/python.exe -B scripts/connect_hosts.py deploy --hosts sketchup blender cad --enable-blender --confirmed --cad-backend file
runtime/python/python.exe -B scripts/connect_hosts.py connect --hosts sketchup
runtime/python/python.exe -B scripts/archjia.py --check --hosts cad --cad-backend file --cad-executable "F:/AutoCAD 2023/accoreconsole.exe"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ./ArchJIA.Setup.ps1 -Action Check -Targets cad -CadBackend file
```

`--hosts/--targets` 只选择本次目标，`--exclude` 在连接、检查与部署前排除指定软件。PowerShell 入口对应 `-Targets`、`-Exclude`、`-CadBackend`、`-CadExecutable`。未选中的 Revit 不启动、不探测、不部署。`-StartHosts` 或 Python 的 `--start --confirmed` 记录明确的新开会话意图；已有软件进程时仍不创建替代会话。

退出码 `0` 表示本次选定路线检查完成，`2` 表示环境条件未齐，`1` 表示参数或程序错误。部署缺少目标软件或无法核实 Blender 版本会返回 `2`，不把跳过当成部署完成。检查结果中 `requested_workflows_ready` 按所选路线汇总；`modeling_ready` 只汇总原生交互文档是否可以编辑。CAD 文件引擎预检通过时可以是 `requested_workflows_ready=true`、`modeling_ready=false`；真正 DWG/DXF/PDF 生成还须验收单次任务回执。

可用 `config/host-paths.json` 的 `executables` 对象明确指定 `sketchup/rhino/blender/revit/cad` 可执行文件路径。发现结果同时读取运行进程、安装注册信息与常见目录；残留快捷方式不等于软件可运行。

CAD 已有四厂商进程/安装/现有 COM 会话适配与操作能力预检，选择参数和真实验收边界见 [CAD 厂商适配](cad-vendors.md)。自有只读诊断入口为 `scripts/cad_interactive_diagnostic.py`；它不替用户修改注册、兼容性或许可。

- SketchUp：自有 `archjia_bridge.rb` 和完整桥接目录，一并部署、记录文件哈希。正在运行的软件需在安全时机加载，不能为了安装而丢弃未保存文档。

SketchUp 的自有 `archjia_startup.rb` 仅在默认扫描器没有注册 ArchJIA 时，通过软件返回的正确用户目录加载标准 `archjia_bridge.rb`；标准扩展注册仍处理启用/禁用选择。已注册扩展，包括明确禁用的注册，都不直接加载 main，不改变全局加载策略。该入口用于本机中文 profile junction 导致的重复扫描/路径编码问题，有独立组件备份和恢复记录。启动诊断写到本机 `ArchJIA/diagnostics`，不含凭据。

本机 SketchUp 25.0.571 的第二阶段默认启动验收，在默认插件目录和实际默认机器配对下完成 10 项检查：两次正常启动、认证文档读回、实际建体、保存正常退出、新 PID 重开、源 ID 保留和无关插件散列不变。没有 RubyStartup、RUBYLIB/RUBYOPT 或配对环境覆盖。证据为 `jobs/phase2-default-startup/d4a472ef1d3941bf9057367ac08b6339/acceptance.json`；不代表任意版本或干净第二台 Windows 已通过。
- Rhino：在对应用户 profile 的 scripts 中部署 `ArchJIA-start.py`。Rhino 8 默认入口声明 `#! python 3` 并采用 `_-ScriptEditor _Run`，Rhino 6/7 采用 `_-RunPythonScript`；启动根据可执行文件真实版本选择，无法核实时停止。项目可明确指定 Rhino 8 的 IronPython 入口及单次进程 `/netfx`，不改变全局运行时。SDK 请求通过有界队列及 `RhinoApp.InvokeOnUiThread` 在主线程执行，后台只通知，不运行 SDK。网络监听避免反复抛出空闲超时异常；本机旧版的真实崩溃记录已定位到 IronPython/DLR 的该调用栈。连接、建模、保存重开和稳定性分别验收，精确版本及本轮结论见第一阶段报告和 [适配器说明](../bridges/rhino/README.md)。
- Blender：自有 `archjia_native_bridge` 插件，`--enable-blender --confirmed` 单独启用。每个 profile 匹配实际二进制版本，不用第一个 Blender 代替其它版本。已有进程只通过已验证桥接在原会话执行；无法连接时保留场景并报告 `EXISTING_HOST_REQUIRES_UI`。没有进程时使用独立后台进程读取现有偏好，备份原文件后仅启用本插件，重新启动只读进程核实持久化。不会用工厂默认偏好覆盖用户配置。自定义配置路径不在对应用户 profile 内时先停止供检查。新场景也可直接使用独立后台 job。
- Revit：按实际可执行文件、API 元数据与 runtimeconfig 选择年份/runtime；无 runtimeconfig 时用产品版本区分 2025.5/2026.5 的 .NET10 切换，冲突或未知版本停止。自有 DLL 从包内相对路径定位，再为当前根目录和本机令牌生成不可变部署槽及 manifest；不沿用开发机旧路径或附带 Autodesk SDK。2018 及现代六种参考配置已编译；开发验收未操作 Revit 实机，收件电脑重新检查。
- CAD：`cad_backend: "file"` 与 `cad_file_engine` 可写入 `config/archjia.json`，或用本次 CLI 参数覆盖。文件路线检查指定 Core Console 的签名和路径，不需要可用的桌面 CAD 主程序，也不创建 COM 实例。实时路线 `interactive` 仍只连接已打开的 COM 会话。独立 [文件任务](cad-file-jobs.md) 和交互连接分别验收。

确需新开软件时，`connect --hosts HOST --start --confirmed --executable ABSOLUTE_EXE --wait-seconds 30` 才启动新会话。发现已有未连接的软件进程会停止自动启动，交由当前环境的 Computer Use 工具在原会话完成加载。CAD 不自动创建 COM 实例。登录、许可和未保存文档需要保留并说明具体情况。

SketchUp 的上述显式新会话路线会通过官方 `-RubyStartup` 参数执行项目自有 `bridges/sketchup/start.rb`，再读取外部本机配对配置。参数采用 [SketchUp 官方示例项目](https://github.com/SketchUp/sketchup-extension-vscode-project/blob/main/README.md) 中的启动入口方式；不会重写其它插件或整个 Plugins 路径。缺少自有入口文件时拒绝启动。已有软件进程仍交由原会话加载，不为了绕过连接问题而再开替代进程；入口也不重置已启动的桥接或当前模型。

本机默认 profile 曾出现重复加载与路径编码问题；新增自有启动入口后，指定 SketchUp 25.0.571 的默认正常启动已完成上述10项实测。旧失败记录保留，不再把显式 RubyStartup 的通过结果代替默认启动证据；其他用户配置和版本仍须重新验收。

维护功能不会把测试中的程序崩溃归为“已连接”。实时结果以 `scripts/discover.py status HOST` 的新握手与文档读取为准。

## 已打开窗口的原位连接

用户要求在现有窗口/当前文档操作时，不调用新进程启动、文档新建或后台文件路线代替。先记录当前PID和文档标识；已连接的目标直接读取并绑定，未连接的目标只加载当前进程内的自有入口。

Rhino 8 标准非交互启动宏是 `_-ScriptEditor _R "<项目根>/bridges/rhino/start.py"`；`_R`表示运行而非打开编辑器。明确选用 IronPython 的现有会话可使用 `_-RunPythonScript "<项目根>/bridges/rhino/start_ironpython.py"`。先用相应 `probe.py` / `probe_ironpython.py` 读取引擎和当前文档，再启动桥接；不要因一次失败便更改全局运行时、重开Rhino或重置Python引擎。

桌面工具应对实际Rhino命令提示栏使用正常文本输入。仅以UI Automation设置RichEdit文本值，可能只让命令出现在历史里而没有触发脚本执行。Rhino会将粘贴的宏解析执行；输入后先观察命令栏、当前PID的 `rhino-engine-<PID>.json` / `rhino-start-<PID>.json` 和认证文档读取，不要在已回到空提示时再按Enter重复上一宏。没有回执不能直接归咎桥接代码或推断引擎损坏。

2026-11-26的当前会话排查通过真实输入，在同一Rhino 8.0进程中完成IronPython 2.7.12 / .NET7的引擎探测、桥接启动和文档读回；对象数为0、文档modified=false，没有创建模型或切换运行时。这只补充原位连接证据，不代替此前.NET Framework路线的几何/保存重开验收，也不表示所有.NET7建模操作已验收。未保存的Rhino文档允许基础对象工具；受审 `run_script` 仍单独返回 `SAVED_DOCUMENT_REQUIRED`，需要先保存当前文档。

CAD现有会话能力检查应把ModelSpace等COM集合本身传入 `Get-Member -InputObject`；使用管道会枚举其中实体，使空白图纸误报不存在AddLine等方法。当前文档可写、接口发现和实际绘图验收仍分开。毫米 `draw_plan` 要求现有图纸 `INSUNITS=4`；不自动修改英寸图纸或新建另一张图绕过单位检查。

需要 SketchUp 的 RBZ 包时，使用 `scripts/build_sketchup_rbz.py --version 2025 --output ABSOLUTE_NEW_RBZ`。包内包含完整 Ruby 桥接及说明文件，不写入固定安装路径或私有 token。初次配对使用 `--pair ABSOLUTE_PROJECT_ROOT`，省略 `--confirmed` 可先检查计划；已有配置必须属于该根。移动目录必须走统一的 [目录迁移](directory-relocation.md) plan/apply/verify 路线；旧 `--migrate-from` 参数会零写拒绝，不能绕过门禁。移动后不能仅改配对就称为可建模，仍需新根运行配置证明及文档读取。

自有入口和启用偏好通过 [组件维护记录](owned-components.md) 保存修改前状态和每次修改后的哈希。恢复会拒绝覆盖手工改动，并保留用户模型；恢复文件不等于恢复已经打开的软件内存状态。首次纳入跟踪之前的历史环境无法凭空重建。

macOS 源码路线为 `scripts/setup_macos.py`：默认仅计划，实际原生 macOS Python 3.11+ 上 `--apply --confirmed` 才写项目 MCP、技能链接和检测到的 SketchUp profile。CAD 仅走文件 DXF，Windows COM/Core Console 不适用。此 Windows 包内的嵌入式 Python 与二进制依赖不能直接用于 macOS，本轮没有 macOS 实机通过结论。
