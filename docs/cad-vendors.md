# CAD 厂商适配与交互诊断

`core/cad-vendors.json` 是 AutoCAD、BricsCAD、ZWCAD、GstarCAD 的统一适配表，驱动进程、安装目录、卸载注册信息和 COM ProgID 识别。GstarCAD 同时识别 `gcad.exe` 与 `GstarCAD.exe`。桥接只通过 `GetActiveObject` 获取已有会话，不创建 COM 实例、不修改注册、不启动 CAD。

`scripts/cad_vendors.py` 与 `bridges/cad/vendors.ps1` 共享该表。实际注册的数字版本 ProgID 会补充通用候选；未列入厂商前缀的 COM 类不参与连接。取得对象后，通过原生 HWND/PID 和进程名核对厂商，按 PID/窗口去重。多份可访问会话不能默选；在项目 `config/archjia.json` 中明确选择，例如：

```json
{"cad_vendor":"bricscad","cad_process_id":12345,"cad_progid":"BricscadApp.AcadApplication.26"}
```

PID 和版本只是示例，需替换为实际值。不设置时 `cad_vendor` 为 `auto`。绑定请求的 PID 与配置冲突时拒绝写入。只读 API 成员探测与每项操作的能力预检，可以在缺少所需方法时先拒绝，而不是已经写一半才静默换软件。成员存在不等于该厂商版本的真实几何、尺寸或打印已经验收。

`mutation_ready` 只表示：当前文档的 `ReadOnly` 已确认是 false，且存在基本 `AddLine`、`GetVariable`、Undo API。它不表示单位已经确认是毫米、不表示全部操作均支持，也不证明宿主空闲、许可证、模板、字体或每个 ActiveX 属性都能成功执行。返回的能力必须从本次目标文档求值，不能把旧活动文档的能力当作新文档的能力。

绘图预检还要求完整读回必需的 `HandleToObject`；填充同时要求 `AddHatch` 与用于边界的 `AddLightWeightPolyline`，并按需要检查图层/文字样式集合的 Item/Add。新建图纸会在 `Documents.Add` 返回实际文档后重做完整预检，再设置该自有文档的单位、样式或几何。无法在创建前取得的新实体返回接口、属性 setter 和运行期状态仍须实际执行及读回验证；这不是“所有错误都能在写入前排除”的承诺。创建新文档本身可能已经发生，但不支持的实际目标不得继续提交单位、样式或几何修改。

```powershell
runtime/python/python.exe -B scripts/connect_hosts.py discover --hosts cad
runtime/python/python.exe -B scripts/cad_interactive_diagnostic.py
```

诊断分别记录当前 COM 文档、主程序签名、64/32 位注册、当前进程权限和修复建议。不自动执行安装器、覆盖 LocalServer32、关闭文档或调整系统权限。30 秒 COM 探测预算包含 Windows PowerShell 启动与实际注册候选检查；只读超时返回 `HOST_UNAVAILABLE`，已经提交的写操作超时仍为 `EXECUTION_UNCERTAIN`，不自动重放。

AutoCAD Core Console 是单独的文件后端，不能从 BricsCAD/ZWCAD/GstarCAD 的安装目录推断出它。文件后端预检、真实文件任务、交互 COM 文档三个状态分别报告。当前项目继续保留 `cad_backend:file`。

第一阶段补齐了四厂商的代码适配、会话选择和能力预检契约测试；当前机器只发现 AutoCAD，其他三厂商未做原生实机验收。AutoCAD 交互验收按用户本轮决定暂缓，保留独立文件路线。当前电脑还存在旧 COM 注册路径、GUI 哈希不匹配与强制管理员兼容标记，均未由本项目覆盖修改。

各厂商拟支持版本须分别完成：发现 → 当前文档读回 → 独立测试图读写 → 原生尺寸 → PDF → 保存重开。只有实际通过的厂商/版本可以列入实测兼容矩阵。
