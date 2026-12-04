# ArchJIA 按需加载与省 token

这些功能通过减少发送到模型的工具说明和无关上下文来节省 token。它们不压缩几何精度、不截断现场诊断，也不调用远程压缩服务。

## 四个 MCP 入口

项目配置使用 `ARCHJIA_TOOL_PROFILE=discovery` 时，`tools/list` 只返回四个入口。完整工具注册表保留，既有客户端不设置该环境变量时仍看到完整目录。

| 入口 | 用途 |
|---|---|
| `archjia_discover_tools` | 按软件与中英文任务词搜索，只返回名称和短说明 |
| `archjia_describe_tools` | 取得所选工具的完整参数与约束；预算不足会报错，绝不裁剪 schema |
| `archjia_inspect_host` | 仅对一个软件执行实时握手和文档身份读取；不探测其它软件或提供者 |
| `archjia_execute_tool` | 调用已经发现的工具；目标 schema、授权、锁和文档绑定仍正常验证 |

例如搜索“SketchUp 截图”会限定 SketchUp，保留原生截图和恢复相机的扩展截图。同时提到多个软件时不会暗中替用户选择一个。搜索是本地词汇索引与同义词路由，不是外部嵌入服务，也不证明工具的后端已连接。

## 直接使用

```powershell
.\runtime\python\python.exe -B .\scripts\discover.py search "SketchUp 截图"
.\runtime\python\python.exe -B .\scripts\discover.py describe archjia_capture_view
.\runtime\python\python.exe -B .\scripts\discover.py status sketchup
.\runtime\python\python.exe -B .\scripts\discover.py context "SketchUp 截图" --context-chars 4000
.\runtime\python\python.exe -B .\scripts\discover.py measure "SketchUp 截图"
```

完整 `--list-tools` 和 `--check` 仍适合全量验收。正常任务先搜索、只读必要 schema、检查目标软件，再执行用户要求的操作。CLI 的单次目标调用仍可用。

## 上下文预算与缓存边界

`context` 只选择维护中的白名单文档，返回绝对路径、SHA-256、明确标记的节选和必要执行约束。预算为 1,024–32,000 个 JSON 字符。普通节选会让位于文件指针和错误；若完整错误诊断本身超出预算，会明确标记并保留错误。不会读取状态令牌、凭据、完整 jobs 或任意用户给出的路径，也不会跟随引用文件的链接/junction。

只缓存静态工具索引和文档内容，缓存键包含内容 SHA-256；源文件变化后立即失效。现场连接、许可、当前 PID/文档、selection、模型修改、写入成功和错误均不作为静态缓存。`inspect_host` 每次都重新读取，并保留原生结果里的对象 ID、警告、冲突和不确定状态。命名为 token/password 等凭据字段会脱敏，文档哈希和对象 ID 不会被统一抹除。

完整收据应保存在项目 jobs 中。跨轮次使用时携带路径、哈希、成功/失败状态和未解决的问题，按需读取具体变化。原生 SDK 的确定性计算和批量 undo/transaction 可以避免让模型反复推导几何；执行前后的真实读取仍然必需。

## 如何解释测量

`measure` 比较完整目录 JSON、精简搜索结果、所选完整 schema 的真实 UTF-8 字节数，并提供 `ceil(UTF-8字节数/4)` 的粗略 token 估算。如果目录内已注册四个入口，还会单列四个入口自身的 schema 开销，以及“入口 + 一次搜索 + 所选 schema”的合计，避免把入口成本漏算。这不是实际模型分词结果或账单节省承诺。模型调用的往返封装、目标参数和原生结果不计入这项静态测量；需要全部工具、长参数或完整诊断时，节省幅度会改变。

当前项目的复现实测记录在 `_audit/token-efficiency-measurements.json`。只比较静态发现与说明开销；没有缩减原生操作结果。
