# ArchJIA 目录迁移与连接待验

`scripts/relocate.py` 处理一个项目移动后仍指向旧目录的当前有效引用。它不复制/删除整个项目，不关闭软件，不改用户模型。迁移计划、私有 payload、逐项前后哈希、提交收据和回退数据保存在新根的 `state/relocations/`。

先保留独立备份，将整个目录移动到新位置，再使用新位置中的 Python 和脚本。应用和回退前，声明的旧路径必须不可用；旧路径仍存在时会零写拒绝，避免两个活动副本共用凭据。需要两个独立项目时应分别解压干净分发包并初始化。直接从复制件调用原生客户端也会拒绝读取另一个根的凭据。例如：

```powershell
F:\我的项目\ArchJIA\runtime\python\python.exe -B F:\我的项目\ArchJIA\scripts\relocate.py plan --root "F:\我的项目\ArchJIA" --from-root "F:\旧目录\ArchJIA"
```

审阅返回的 `plan.json`：它应只包含当前 ArchJIA native/MCP 配置、指向旧根的自有技能链接、登记在 owned-components 中的自有加载器/配对，以及当前部署指针。外部或被人工改动的加载器会停止迁移；其它项目的 MCP 和技能链接保留。Revit 使用新的不可变部署槽，旧槽及其字节保留。需要指定私有配对文件时可加 `--pair-file`；不会默认替其它用户迁移。

```powershell
F:\我的项目\ArchJIA\runtime\python\python.exe -B F:\我的项目\ArchJIA\scripts\relocate.py apply --artifact "返回的plan.json绝对路径" --sha256 返回的SHA256 --confirmed
```

应用前再次核对全部目标和 payload 哈希。中途失败只恢复已知原样的自有目标；出现未知状态会保留证据并停止，不覆盖后来的人工作业。迁移保持 token 内容和端口，不会用新凭据掩盖旧内存会话。

迁移计划的第一项是写入有效门禁：首次为 `state/native/relocation-gate.json`，存在恢复门禁时为优先级更高的 `state/native/relocation-recovery.json`。在逐宿主证明新根配置已实际生效前，原生写请求返回 `RELOCATION_VERIFICATION_REQUIRED`。读取仍可诊断原进程和文档，但 `mutation_ready`、`script_execution_ready` 和 `modeling_ready` 被置为 false；`connect/check` 也不能用一个普通握手绕过该门禁。旧的 `build_sketchup_rbz.py pair --migrate-from` 参数仅保留明确错误提示，不能绕开统一计划迁移。

在目标软件中按正常方式加载新根的自有桥接后验证。重复执行启动入口会保留已运行的 listener，不能把它当作切换成功；可在安全保存后重开软件，或明确停止仅属于该项目的桥接再载入新根。Python 宿主还须确保共享 transport 来自新目录，旧模块缓存会被证明探针拒绝，项目不会擅自替换其它插件或关闭用户文档。

```powershell
F:\我的项目\ArchJIA\runtime\python\python.exe -B F:\我的项目\ArchJIA\scripts\relocate.py verify --root "F:\我的项目\ArchJIA" --host blender --confirmed
```

当前支持 SketchUp、Rhino、Blender 的原生配置证明。`--confirmed` 仅授权这段固定字节的只读配置探针，不是人工清除门禁的开关。探针绑定 fresh PID/文档、随机 nonce、脚本哈希及一次提交回执；不能换成任意建模脚本。SketchUp 核对实际配置路径、内存凭据和已安装桥接源码；Rhino/Blender 核对实际模块及 transport 来源、新根凭据路径和内存配置。旧内存桥接拒绝来自新根的脚本或证明不匹配时，门禁继续保留。宿主的正常传输任务可能记录一次写任务 claim；探针不修改几何、历史模型或历史任务。

证明成功只解除该宿主、该进程的门禁。新 PID、配置更改、证明回执或源脚本被改动都会要求重新验证或重新迁移。CAD 交互和 Revit 当前没有可靠的本命令证明通道，保持待验并明确返回 `RELOCATION_PROOF_UNSUPPORTED`；独立 CAD 文件任务从新根启动自己的进程，仍按各任务的签名和产物回执验收。不可将 Revit 的源码/编译检查称为实机连接通过。

历史 jobs、绑定、模型、快照、已生成脚本及 SHA 保持原样。旧路径下准备的任务要重新审阅/准备，并明确重新绑定工作文档；不得修改旧脚本后沿用旧 SHA，或通过换 task_id 重放未知写结果。失败的配置证明不自动重试，先检查 attempt/宿主证据。

需要回退时，使用应用返回的 `receipt.json` 及其 SHA：

```powershell
F:\我的项目\ArchJIA\runtime\python\python.exe -B F:\我的项目\ArchJIA\scripts\relocate.py rollback --artifact "返回的receipt.json绝对路径" --sha256 返回的SHA256 --confirmed
```

回退拒绝覆盖迁移后的人工改动，但允许经过完整证明的门禁状态正常回退。回退不会恢复宿主内存、搬回整个目录或覆盖模型。它先建立恢复屏障，恢复并核对全部非门禁引用后，留下绑定原目录的新 `pending` 屏障；把目录实际移回原地址，再从该根加载桥接并执行 `verify`。仍加载新目录的进程不能证明原目录已恢复。旧门禁字节保留在备份中，活动门禁不会恢复成曾经已验证的状态。

自动失败恢复也遵循这个顺序。有任意引用恢复失败时，`recovery_required:true` 屏障继续阻止原生写入和证明探针，不能用 `--confirmed` 清除。先审阅迁移/回退收据、备份和实际引用，解除文件锁或人工冲突并恢复一致状态；不删除屏障来继续建模。没有发生写入的预检失败不会改变配置。MCP 的 JSON 和标准 TOML 环境表仅迁移 `ARCHJIA_PROJECT_ROOT`、`ARCHJIA_BRIDGE_CONFIG` 两个自有路径项，未知环境值和其它服务保留。

最终本机真实隔离演练：`jobs/phase2-relocation/bccdf10939814c0c8a5bdd16c47a276f/acceptance.json`。独立 Blender 5.0 后台进程通过21项检查：中文空格目录正向重命名、旧内存拒绝、新根证明、单宿主解禁、凭据/历史字节保全、证明后回退屏障、物理搬回、仍加载新根的内存拒绝、实际载入原根后再次证明及正常退出。历史14项演练保留，不与本轮相加。27项迁移单元测试覆盖恢复失败和配置边界；旧SU迁移入口另有5项API/CLI零写记录。它们不是第二台干净 Windows 的验收，也不是其他宿主版本的实机认证。
