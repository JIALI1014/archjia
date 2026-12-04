# ArchJIA 按目标部署与验收

本轮默认目标为 SketchUp、Rhino、Blender、CAD。Revit 内容保留，但默认命令不发现、安装、启动或连接它。`--hosts`（或 `--targets`）选择目标，`--exclude` 在任何目标发现或原生连接之前移除排除项。

```powershell
.\runtime\python\python.exe -B scripts/connect_hosts.py discover --hosts sketchup rhino blender cad --exclude revit
.\runtime\python\python.exe -B scripts/connect_hosts.py deploy --hosts sketchup blender --enable-blender --confirmed
.\runtime\python\python.exe -B scripts/archjia.py --check --hosts sketchup blender
powershell -NoProfile -ExecutionPolicy Bypass -File .\ArchJIA.Setup.ps1 -Action Check -Targets sketchup,blender -Exclude revit
```

检查退出码：`0` 表示所有请求目标的所选工作流均就绪；交互软件要求真实认证握手、文档身份读取且可修改。`2` 表示环境、许可、连接或文档状态尚未就绪；`1` 表示参数、配置或程序错误。部分目标成功时，整个检查返回 `2` 并保留各目标的独立结果。部署成功与建模就绪分别记录，未安装的软件不会伪装为已连接。

CAD 独立文件路线可明确设置 `--cad-backend file --cad-executable "F:\AutoCAD 2023\accoreconsole.exe"`，或在 `config/archjia.json` 设置 `cad_backend:"file"` 与 `cad_file_engine`。文件后端仅执行提交前的真实可执行文件/官方签名核验，返回 `file_backend_ready`；每个具体作业再验证许可、执行与 DWG/DXF/PDF 输出。它不会请求交互 COM，结果明确包含 `interactive_com:{requested:false,verified:false}`、`connected:false`、`modeling_ready:false`。聚合依据 `requested_workflows_ready`，不把文件任务等同为当前 CAD 文档已连接。

`-StartHosts` 或连接器的 `connect --start --confirmed` 记录已有的启动授权。已经有进程且桥接未连接时，保留现有会话并提示使用软件界面接入；不结束进程、不替换文档，也不会为 CAD 自动启动另一个会话。Rhino 按真实 EXE 产品主版本选择命令：8 使用声明 CPython3 的 ScriptEditor 入口，6/7 使用 RunPythonScript。

## SketchUp 安装

安装器部署自包含扩展的全部8个成员，包含加载器、桥接、配对逻辑和许可证。扩展不嵌入工程固定路径或令牌。单独的本机 JSON 配对指针指向实际项目配置；移动项目必须明确重新配对，不能猜测令牌来源。

已有文件只在与自有部署回执一致时升级；修改过的文件会保留并报错。每次写入前保存 owned_components 检查点，升级后核对内容哈希。真实用户存储迁移目录先记下显示路径到物理路径的映射，核对所有成员仍在该物理插件根内，再对物理路径写入。未知子路径跳转不会被接受。

本机2025插件已按8成员部署，第二次安装 `changed:false`。原运行中的模型没有被重载；新扩展的加载验收需在适当的新会话中进行，不能把文件部署当成重新加载已验证。

## Blender 启用

安装只写入 `archjia_native_bridge` 自有插件。存在已运行软件时，通过认证桥接执行只读检查；已启用时不保存偏好、不启动第二进程。无法认证现有进程时返回 `EXISTING_HOST_REQUIRES_UI`，保留当前文档和偏好。

需要启用时先保存 userpref.blend 的检查点，仅增加自有 add-on，核对其它 add-on 集合及模型对象身份不变后保存；失败按检查点恢复。没有现有软件进程时，使用隐藏后台任务载入正常用户偏好，执行配置，再用独立后台只读任务核对保存后的启用状态。普通偏好配置不使用 factory-startup 覆盖用户设置。

本机5.0的后台只读核验返回 already_enabled:true、preferences_changed:false、scene_unchanged:true。后台任务退出后不表示还存在可供建模的监听；后续任务仍需真实连接检查。

## 验收证据

- `_audit/acceptance/sketchup-selfcontained-deployment.json`：实际8成员安装与幂等检查。
- `_audit/acceptance/blender-enable-v2.json`：本机真实 Blender 偏好读取。
- `_audit/acceptance/deployment-sketchup-ready.json`：安装后原 SketchUp 会话的真实文档读取。
- `tests/test_deployment_acceptance.py`：目标隔离、就绪聚合、0/2/1退出、变更文档拒绝、所有权升级、完整SU扩展及恢复、Blender现有会话保护、版本选择。

这些结果分别证明部署、配置和指定运行时读取；不会推导为所有软件版本、许可及任意建筑模型已经全部验收。
