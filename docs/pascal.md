# Pascal 本地建模后端

ArchJIA 使用项目内 `@pascal-app/cli` 1.1.4，采用独立运行环境。源码入口是 `extensions/pascal.py`；实际安装的 Pascal MCP 目录包含 **89 个上游工具**，ArchJIA 对外提供三个入口：

| 入口 | 行为 |
| --- | --- |
| `archjia_pascal_status` | 检查本地安装及托管服务健康；不建立新 MCP 建模连接、不重置场景。服务健康与建模会话已初始化分别报告。 |
| `archjia_pascal_tools` | 通过持久会话读取真实工具目录；第一次建立连接需要下述明确重置授权。 |
| `archjia_pascal_call` | 校验真实目录、授权和网络意图后，只发送一次指定工具调用。 |

## 第一次连接必须获得独立授权

此版 Pascal 的 `createMcpServer()` 在新 MCP 会话初始化时执行 `bridge.loadDefault()` 与 `bridge.clearHistory()`。多个会话共享活动场景运行时，**建立新连接本身可能重置尚未保存的活动场景**。仅安装完成、查询状态或一般“帮我建模”指令，均不构成重置授权。

ArchJIA 因此默认返回 `SESSION_INITIALIZATION_REQUIRED`，不偷偷连接。只有用户明确要求“新建/重置此私有 Pascal 会话”，且已有场景已妥善保存后，AI 才能在首次 `archjia_pascal_tools` 或 `archjia_pascal_call` 参数中同时设置：

```json
{"reset_active_scene": true, "confirmed": true}
```

`archjia_pascal_call` 还需提供 `tool` 和 `arguments`。已缓存的同一会话无需重复设置重置参数；需要写入的每次工具调用仍独立要求 `confirmed:true`。目录入口标注为非只读、可能破坏活动场景，避免客户端误把初始化当作无副作用查询。

首次连接只能在 ArchJIA **持续运行的 MCP broker** 中执行。broker 的 `serve()` 给扩展传入 `persistent_session:true`。短生命周期 CLI 只允许 `archjia_pascal_status`；目录和任何建模调用都返回 `PERSISTENT_SESSION_REQUIRED`，防止每次 CLI 命令新开上游会话而重置场景。没有新增常驻 daemon。

## 连续编辑、互斥与故障

同一个 broker 进程缓存并串行复用同一 Pascal stdio connector/MCP 会话，读写不会每次重新初始化。`state/pascal/archjia-connector.lock` 使用操作系统持有的生命周期锁，另一 ArchJIA CLI/broker 无法再开连接，返回 `SESSION_IN_USE`。锁随进程退出释放，不能通过删除锁文件强占；它不能阻止绕过 ArchJIA 的 Pascal 客户端或编辑器操作。

跨 CLI 命令、跨 broker 重启没有未保存场景连续编辑保证。停止 broker 前先保存场景；再次连接需明确重置授权，再通过 `load_scene` 加载已保存场景。关闭 connector 仅结束 ArchJIA 自己启动的辅助进程，不停止托管 Pascal 服务或其他软件。

超时、断开或坏协议后，已发送调用返回 `CALL_OUTCOME_UNKNOWN`，`automatic_retry:false`；不能据此判断写入失败。缓存会话被标记不确定，之后返回 `SESSION_UNCERTAIN`，不自动重放、不自动新建连接。先通过编辑器检查并保存真实场景，再有意识地重启 broker、重新授权会话；不要直接重复写入。真实工具错误保留 `isError` 并报告 `TOOL_ERROR`，不会伪报成功。

`get_project_status` 在部分条件下会加载项目并切换活动场景，不能当作只读状态检查；它按上游非只读标注要求 `confirmed:true`。

## 文件与环境隔离

运行路径固定在 `runtime/pascal`，存储固定在 `state/pascal`。环境明确设置本项目的 `PASCAL_HOME`、`PASCAL_DATA_DIR`、`PASCAL_DB_PATH`、`PASCAL_MCP_SERVICE_PATH` 和 Node 可执行文件；移除继承的其他 `PASCAL_*` 以及 Node 注入/模块搜索/TLS/日志输出相关覆盖项。脚本编译默认关闭。不会写现有桥接或全局 Pascal 配置。

若记录的服务脚本与本项目捆绑脚本不一致，返回 `SERVICE_IDENTITY_MISMATCH` 并保留现场，不杀进程。已经启动的服务可能继承了启动时环境，现存进程的数据库环境不能仅靠此记录完全证明；发现历史外部覆盖时应先保存，再明确重启正确的私有服务，不能静默“修复”。

`jobs/pascal` 审计仅保存时间、工具名、参数 SHA-256、授权策略和返回状态，不保存原始参数、图片或 stderr。返回数据会屏蔽已知环境密钥和本地服务 token；这不能替代对模型内容本身的保密判断。

## 网络、图片与能力边界

loopback MCP 传输不代表每个工具均离线。上游部分图片、资产目录或项目文件工具可能访问远程资源。工具 `openWorldHint` 未明确为 false、已知图片/资产/文件工具，或参数包含 HTTP(S) URL 时，必须有用户对相应联网/上传行为的明确意图，单独设置 `allow_network:true`；安装或建模授权不能替代。

`photo_to_scene`、`analyze_floorplan_image`、`analyze_room_photo` 需要 MCP host 的 `sampling/createMessage`。本适配器没有实现 sampling，会返回 `SAMPLING_UNSUPPORTED`，即使已授权联网也不转发图片。运行时对反向 sampling 请求明确返回不支持。`view_assets` 虽有只读标注，也可能取得预览图片，仍要求网络意图。此限制不等同于对所有上游实现作“绝无上传”的保证。

Pascal 输出是其自身的建筑场景，不因此成为 Rhino、SketchUp 或合规 BIM 原生构件，也不代表工程校核通过。CLI 版本取自安装包 `package.json`；上游 `serverInfo.version` 当前可能是 `0.0.0`，不会据此伪造 CLI 版本。

## 本机验证与源码证据

运行 `runtime/python/python.exe -B -m unittest discover -s tests -p test_pascal.py -v`。测试覆盖真实 stdio 握手、通知、分页、响应关联、反向请求拒绝、缓存、跨进程互斥、初始化独立授权、CLI 阻止、网络/写入授权、超时不重放、故障会话禁止自动替换。

真实集成用临时 `PASCAL_HOME` 与独立服务执行：89 工具握手 → `create_from_template(empty-studio)` → `get_scene` → `save_scene` → 关闭 connector → 明确重新授权 → `load_scene` → `get_scene`，核对节点一致。测试最终停止并检查临时服务退出，现有 `state/pascal` 场景不参与写入。

可核对的本地上游文件：

- `runtime/pascal/node_modules/@pascal-app/cli/package.json`：版本、Node 要求及官方仓库 [pascalorg/editor](https://github.com/pascalorg/editor)。
- 同目录 `LICENSE`：MIT，Copyright (c) 2026 Pascal Group Inc.；再分发保留其版权与许可。
- `dist/paths.js`、`dist/mcp-service.js`、`dist/mcp-connector.js`：存储路径、服务脚本/Node 覆盖、托管服务与 HTTP/stdio 桥接。
- `dist/services/pascal-mcp.mjs`：`createMcpServer`、`liveSceneRuntime`、`get_project_status`、图片 sampling 和资产工具的实际实现。
- 项目 `_audit/pascal-tools.json`：安装时从真实 MCP 握手取得的 89 工具目录；运行中仍以当前服务实际目录为准。
