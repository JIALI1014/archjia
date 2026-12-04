# ArchJIA 工程后端

这些功能由 `extensions/backends.py` 提供，经过实际 Python 库调用验证。依赖位于 `runtime/backends-site`；每次工具调用在独立子 Python 内加载，避免 Honeybee/Speckle 的依赖影响原有 IFC 和宿主桥接。此模块不会运行原有第三方安装器，也不会改它的 token、全局配置或软件内插件。

## 已完成与当前阻塞

| 后端 | 已实现并验证 | 当前边界 |
|---|---|---|
| Honeybee Energy / Radiance | HBJSON 建模、几何及扩展属性检查、Radiance 几何/材质导出、IDF 几何材料片段、面积/体积/围护结构 UA、Ladybug 太阳位置 | 本机未发现 EnergyPlus、`rtrace`、`oconv`。状态明确为 `SIMULATOR_MISSING`；没有计算全年能耗、室内照度或日照遮挡时数 |
| Speckle | 真实 SDK Base 对象序列化/反序列化、内容 ID、JSON 属性版本差异；远端鉴权、对象上传、可选版本创建与对象收取 | 没有个人 token 时返回 `AUTH_REQUIRED`；本次没有连接真实个人/组织服务器。HTTP 测试使用 loopback 假服务端与真实 SDK |
| McNeel RhinoAI | 官方 connector 文件和 MIT 许可已准备；提供 stdio/HTTP MCP 能力发现及调用适配 | RhinoAI需符合其上游版本与许可证要求；在收件电脑独立检查。准备文件不代表插件已安装或已连接 |
| 社区 Grasshopper MCP | `GH_MCP.gha` 与 MIT 许可已准备；通用 stdio/HTTP MCP 握手和工具调用已测试 | 未向 Grasshopper Libraries 复制文件，未放置组件，未启用社区 Python bridge。当前为 `UNPROBED`，需要真实配置后核验 |

所有建筑模型/指标属于 `preliminary`。HBJSON 的几何、构造层参数和默认材料须按实际项目复核。

## 安装、锁定与来源

本次在 CPython **3.13.16 x64** 上实际安装并导入验证：

- `honeybee-energy==1.128.6`、`honeybee-radiance==1.66.308`、`honeybee-core==1.64.87`。
- `specklepy==2026.9.3`。官方元数据要求 Python `>=3.11,<4`。
- 共 43 个解析后的包，未下载神经网络权重或商业宿主软件。

Honeybee 的 PyPI 元数据没有声明 Python 上界；这里的 3.13 兼容性依据是本机导入、模型读写和指标测试，不把它描述成上游对所有场景的认证。

```powershell
# 默认只显示计划。
.\runtime\python\python.exe -B .\scripts\install_backends.py
# 首次安装或检查已经满足的固定版本；仅写本项目 runtime。
.\runtime\python\python.exe -B .\scripts\install_backends.py --apply
# 仅准备可选插件的安装文件，不激活插件。
.\runtime\python\python.exe -B .\scripts\install_backends.py --prepare-providers
```

`runtime/backends-lock.json` 保存实际版本、Python 范围、下载 URL、SHA-256 和许可证文件路径；`runtime/backends-requirements.lock.txt` 是本机 Windows/CPython 3.13 wheel 的固定版本及 hash 清单。完整许可在 `runtime/backend-licenses/`。Honeybee/Ladybug 组件按其各自 AGPL-3.0 等许可保留，Speckle SDK 为 Apache-2.0；不能把整个依赖目录统一改标为 Apache。可选插件的来源与 SHA-256 在 `runtime/provider-artifacts/manifest.json`。

官方来源：[Honeybee Energy](https://github.com/ladybug-tools/honeybee-energy)、[Energy PyPI](https://pypi.org/project/honeybee-energy/1.128.6/)、[Honeybee Radiance](https://github.com/ladybug-tools/honeybee-radiance)、[Radiance PyPI](https://pypi.org/project/honeybee-radiance/1.66.308/)、[Speckle Python SDK](https://github.com/specklesystems/specklepy)、[Speckle PyPI](https://pypi.org/project/specklepy/2026.9.3/)。

## Honeybee：生成模型并读回分析

`archjia_honeybee_create_model` 的参数示例（写入 UTF-8 JSON 后经 CLI 的 `--params` 传入）：

```json
{
  "identifier": "Office_Preliminary",
  "rooms": [{"identifier": "Office", "width": 5, "depth": 4, "height": 3, "origin": [0, 0, 0]}],
  "window_ratio": 0.3,
  "wall_material": {"thickness": 0.2, "conductivity": 0.04, "density": 30, "specific_heat": 1400},
  "confirmed": true
}
```

尺寸和材料厚度使用米，导热率为 W/(m·K)，密度为 kg/m³，比热为 J/(kg·K)。省略 `wall_material` 时使用上述示例值，属于明确的初步假设；窗墙比作用于所有墙面。相邻房间不会自动合并或求解热工邻接关系。

工具输出新任务目录中的 `model.hbjson`、`scene.rad`、`materials.rad`、`model.geometry-materials.idf` 及 `job.json`。IDF 文件是几何/构造/负荷片段，不包含完整天气及模拟参数，不应直接当作已经运行的能耗结果。

接着调用 `archjia_honeybee_analyze`：

```json
{
  "model_path": "F:/ArchJIA/jobs/honeybee/返回的任务ID/model.hbjson",
  "solar": {"latitude": 39.1, "longitude": 117.2, "time_zone": 8, "month": 6, "day": 21, "hours": [9, 12, 15]}
}
```

本机实测 5×4×3 m 的房间返回：地板面积 20 m²、体积 60 m³、外墙面积 54 m²、窗面积 16.2 m²；指定天津经纬度的夏至当地 12 点太阳高度约 74.10°。报告读取实际 Honeybee 构造 U-factor，按不透明面积加权得 UA（W/K）。它没有计入窗/门传热、通风渗透、动态蓄热和 HVAC，不能作为设计热负荷或全年用能。太阳方位/高度没有进行周边遮挡或室内采光模拟。分析只读源 HBJSON，结果写入新的报告目录。

## Speckle：本地对象、差异与远端

- `archjia_speckle_serialize`：`{"input_path":"绝对JSON路径","confirmed":true}`。用户 JSON 放在 SDK Base 的 `data` 字段中，避免用户语义 `id` 被 SDK 的内容 ID 覆盖；实际 SDK 往返检查成功后才返回 `SDK_ROUNDTRIP_VERIFIED`。
- `archjia_speckle_diff`：`{"left_path":"左侧JSON或SDK对象文件","right_path":"右侧文件"}`。比较 `data` 中的属性并保存 JSON Pointer 路径、前后值和源文件 SHA-256；列表按整体值比较，不声称完成 BIM 构件拓扑匹配。
- `archjia_speckle_connect`：`{"server":"https://你的Speckle服务器","token_env":"SPECKLE_TOKEN"}`。token 从启动该 MCP 的进程环境读取，不写进参数、任务文件或日志。连接测试需要可读取当前个人资料的授权；权限不足会返回 `AUTH_SCOPE_REQUIRED`，不会冒称已验证鉴权。
- `archjia_speckle_send`：额外提供 `project_id`、`input_path`、`confirmed:true`。若提供 `model_id`，在对象上传后调用真实版本创建 API；不提供时只返回 `OBJECT_SENT`，不声称已经创建模型版本。
- `archjia_speckle_receive`：提供 `server`、`project_id`、`object_id`、`confirmed:true`，保存新的 `received.speckle.json`。使用内存传输缓存，不向用户的全局 Speckle SQLite 缓存写入对象。

请求只对用户指定的 HTTPS 服务器执行；HTTP 仅允许 loopback 自建服务。远端写操作在 SDK 传输层关闭 POST 重试。失败/超时可能已经产生远端对象或版本，此时返回 `REMOTE_WRITE_OUTCOME_UNKNOWN` 并保留已知对象 ID；必须检查远端项目后再决定是否重发。

当前固定 SDK 的 JSON 对象及 `VersionResource.create` 接口已被上游标为 deprecated，本实现明确使用仍可用的 **legacy JSON rail**，不伪装成新的 bundle/parquet 管道。`bundle.` 开头的 bundle-only 版本返回 `UNSUPPORTED_REMOTE_FORMAT`；没有为此额外下载 pyarrow。未来接入仅支持 bundle 的服务器时，需单独迁移并验证。

## RhinoAI / Grasshopper MCP 适配

复制 `config/backends.example.json` 为 `config/backends.json` 后填入真实命令或 endpoint。适配器支持：

```json
{
  "mcp_providers": {
    "rhinoai": {"transport":"stdio","command":"rhino-mcp-router","args":["--default-version","8"],"requires_rhino_major":8,"timeout":30},
    "custom-gh": {"transport":"http","url":"http://127.0.0.1:你的端口/mcp","requires_rhino_major":7,"timeout":20}
  }
}
```

`archjia_mcp_backend_discover` 接受 `provider` 和可选绝对 `config_path`；实际执行 `initialize`、`notifications/initialized` 和 `tools/list`。只有收到相关响应才返回 `MCP_HANDSHAKE_VERIFIED`。工具目录可读仍不代表 Rhino/GH 文档已经就绪，返回的 `native_document_ready` 保持 false，需再调用该服务真正的文档读取工具确认。

`archjia_mcp_backend_call` 还需 `tool`、`arguments`、`confirmed:true`。它在同一会话发现工具后调用一次，不自动重发未知结果。HTTP 支持 JSON 与 SSE 响应及 session ID，只允许 loopback；stdio 使用参数数组启动，不经过 shell。配置中的 `env_from` 可将子进程环境名映射到当前环境变量名，配置文件无需保存凭证值。

本机不会尝试用 Rhino 7 加载官方 RhinoAI，也不安装商业 Rhino 8/9 或绕过许可。官方依据：[RhinoAI Codex 安装说明（Rhino 8 only）](https://github.com/mcneel/RhinoAI/blob/rhino-9.x/docs/content/docs/getting-started/codex.md)、[官方 connector manifest](https://github.com/mcneel/RhinoAI/blob/rhino-9.x/connector/manifest.json)、[社区 GH MCP 安装说明](https://github.com/alfredatnycu/grasshopper-mcp/blob/master/README.md)。准备的 GH `.gha` 不是正在运行的桥接；启用宿主插件、放置组件和安装对应 Python bridge 仍是独立步骤。

## 测试

```powershell
.\runtime\python\python.exe -B .\tests\test_backends.py
```

测试实际生成、读回并分析 HBJSON，检查 Radiance/IDF 导出；实际执行 Speckle SDK 序列化、loopback 假服务器的鉴权/上传/版本创建/收取，并验证未知写结果不重试；还覆盖真实 stdio 与 streamable HTTP/SSE MCP 会话、原文件不变、无凭证拒绝和 Rhino 7 版本阻塞。测试没有调用商业宿主或真实远端账户。


## 分发包说明

本文中的 `_audit/`、开发者作业和早期验收数字是开发过程记录，不随干净包分发，也不是收件电脑已连接的证据。收件电脑需重新运行安装与当前文档检查。版本与范围以[发布审查摘要](../reports/ArchJIA-发布审查摘要.html)为准。
