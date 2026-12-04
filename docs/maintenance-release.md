# ArchJIA 维护与发行

本版保留默认便携模式，另提供可选托管安装。新入口 `Managed ArchJIA.cmd`、`Optional Packs ArchJIA.cmd`、`Remove Installation ArchJIA.cmd` 无参数双击只显示帮助；不会自动安装、更新或删除内容。

| 任务 | 入口与范围 |
|---|---|
| 初始化便携项目 | `Install ArchJIA.cmd`；MCP/技能、选定宿主的自有加载器和当前连接分别检查 |
| 普通代码维护 | `scripts/maintenance.py`；受审代码更新及快照，不覆盖 Python/Node/native 运行时 |
| 完整应用及运行时切换 | `scripts/managed_install.py`；完整 core/full 版本槽，保留稳定私有数据 |
| 增减可选依赖 | `scripts/optional_packs.py`；仅便携 core 的固定命名空间，不改全局环境 |
| 自有组件恢复 | 既有卸载/回退与 owned-components 记录；不恢复模型、许可证或软件内存 |
| 移除安装载荷 | `scripts/remove_installation.py`；独立预览、外置备份、逐文件移除 |
| 发布及验证 | `scripts/release.py`；统一构建六种范围、两次构建比较及最终契约检查 |

详细依赖分组见 [分包说明](package-flavors.md)，签名与远程运营边界见 [发行契约与签名](release-contract-signing.md)。

## 可选托管模式

托管默认目录为 `%LOCALAPPDATA%\ArchJIA\Managed`，也可明确指定独立根。`versions` 保存完整代码和随包运行时；`data` 保存配置、凭据、作业与组件记录；`active.json` 指向活动槽。槽通过内容哈希保护，不宣称已设置只读 ACL。便携目录不会被自动搬走或改成托管目录。

先对已校验的完整 core/full ZIP 生成计划，检查包哈希、安装根和已有活动槽，再应用其确切计划哈希：

```powershell
runtime/python/python.exe -B scripts/managed_install.py plan --package D:\ArchJIA-releases\ArchJIA-full-0.4.9-preview.zip --installation D:\ArchJIA-Managed
runtime/python/python.exe -B scripts/managed_install.py apply --plan REVIEWED_PLAN_PATH --sha256 REVIEWED_PLAN_SHA256 --confirmed
runtime/python/python.exe -B scripts/managed_install.py status --installation D:\ArchJIA-Managed
```

健康检查使用候选槽自己的 Python、Python DLL、代码和随包 Node；full 还检查指定的隔离原生/工程库导入。导入或依赖失败不能被旧环境的库掩盖。失败恢复、活动指针及事务收据均留在安装目录，出现 `recovery_required` 或未知状态时先审阅，不重放旧计划。

```powershell
runtime/python/python.exe -B scripts/managed_install.py rollback --installation D:\ArchJIA-Managed --confirmed
```

回退联合选择旧代码和旧运行时，并保留私有数据；不会把已经打开的软件内存、外部加载器或模型自动还原。每次激活/回退都产生新的原生待验状态。插件部署与只读来源证明要单独执行：

```powershell
runtime/python/python.exe -B scripts/managed_install.py deploy --installation D:\ArchJIA-Managed --hosts sketchup
runtime/python/python.exe -B scripts/managed_install.py deploy --installation D:\ArchJIA-Managed --hosts sketchup --confirmed
runtime/python/python.exe -B scripts/managed_install.py verify-native --installation D:\ArchJIA-Managed --host sketchup --confirmed
```

第一条 deploy 是预览。证明会检查实际运行来源、凭据及进程/文档，普通握手不能解除门禁。SketchUp、Rhino、Blender 有对应证明通道；交互 CAD/Revit 暂无该证明通道，保持待验。加载桥接与安全重开软件应保留未保存文档；本工具不擅自关闭软件。

需要在独立设计目录配置托管 MCP 时，可显式注册项目，或只生成供使用者自行导入的用户配置附件：

```powershell
runtime/python/python.exe -B scripts/managed_install.py register --installation D:\ArchJIA-Managed --project D:\我的设计 --confirmed
runtime/python/python.exe -B scripts/managed_install.py register --installation D:\ArchJIA-Managed --user-artifact D:\ArchJIA-配置附件.json --confirmed
```

两种选择互斥。生成附件不等于已写用户全局配置；项目注册也不改变全局信任。客户端实际加载与宿主可建模仍需另验。注册/恢复记录保留原有内容，遇后续人工编辑停止覆盖。

## 卸载与完整移除预览

原 `Uninstall ArchJIA.cmd` 仍是自有入口恢复与项目禁用；原 cache/snapshot purge 不扩大为整根删除。新的完整移除针对清单中未改动的自有安装载荷，同时保护模型、未知/改动文件、配置、作业和恢复记录。

计划和备份都必须是安装根之外的明确路径；备份目录必须全新。预览不会执行组件卸载或载荷删除：

```powershell
runtime/python/python.exe -B scripts/remove_installation.py preview --root D:\ArchJIA-Managed --backup-dir E:\ArchJIA-备份\removal-001 --output E:\ArchJIA-备份\removal-plan-001.json
runtime/python/python.exe -B scripts/remove_installation.py apply --plan E:\ArchJIA-备份\removal-plan-001.json --sha256 REVIEWED_PLAN_SHA256 --confirmed
```

执行重新检查根、清单、目标内容和自有组件状态，先验证外置备份，再恢复登记的宿主组件/停用登记入口。恢复失败不继续删除载荷；文件锁或后续变动会留下未完成回执，不能当作整体移除成功。未知目录不递归删除，根目录和稳定数据可继续存在。

若明确选择预览参数 `--revoke-credential`，计划可列入磁盘凭据文件；**删除磁盘凭据不能撤销运行中 listener 的内存凭据**。软件仍需在安全保存后正常退出或重新载入桥接。不会为了移除而杀进程、丢失文档或修改许可。

Windows 无法删除正在使用的本包 Python/DLL 时，会排队启动经过来源及目标哈希核对的外部助手，等待调用进程退出。返回“已排队”不等于已经移除；以外置备份中的移除回执和助手结果为准。

## 统一发行

从源码根使用完整回归产生的成功回执；输出必须是全新外部目录：

```powershell
runtime/python/python.exe -B scripts/release.py --output D:\ArchJIA-releases\0.4.9-preview --regression D:\ArchJIA-发行记录\passed-regression.json
```

默认对六种包分别做两次独立构建并比较 ZIP 字节，统一生成版本/工具/技能口径、RBZ 附件、清单、SBOM 和依赖锁检查，并在封存后检查最终制品。源码、测试冻结记录、文档或运行时不一致时阻断发行。维护的 JS/MJS/CJS 后端与依赖 pin/lock 也纳入冻结；node_modules 第三方树不当作自有源码反复冻结，而通过 providers/presentation/source-lock.json 逐文件验证，再绑定最终清单。不能用构建中途修改包内文件后手工补一个哈希代替统一构建。

同机测试、失败注入、第二台 Windows、原生宿主和正式签名各自记录。当前没有生产 HTTPS 运营或发行证书证据，预览发行不因此变成 stable。必要第三方许可和来源说明继续保留。

## 历史恢复档案外置

`scripts/checkpoint_archive.py` 可把已登记的完整组件恢复 checkpoint 放到独立历史目录，原始字节与哈希保留。先用 `plan-archive --root PROJECT --checkpoints ID ... --destination NEW_EXTERNAL_DIRECTORY --output NEW_PLAN_JSON` 生成计划，再用 `apply --plan PLAN --sha256 REVIEWED_PLAN_SHA256 --confirmed` 执行。它不改变软件界面、模型、当前连接配置或凭据。

存在外置索引时，当前恢复、卸载和快照引用仍验证对应档案。回退到不认识该存储格式的旧代码/旧托管槽，或迁移便携根目录前，须先 `plan-materialize --root PROJECT --checkpoints ID ... --output NEW_PLAN_JSON`，审阅并应用回填计划；不会自动重放旧文件。外置档案与索引绑定原工程根，不能手工移动索引或修改历史快照来跳过检查。新解压配置包没有这些历史记录，无须此步骤。历史目录可能含私有恢复信息，不属于公开配置包。

## 交付更新规则

修改可发行代码、技能、配置模板或入门说明后，重新生成对应版本的完整目录与 ZIP，完成冻结回归、依赖/私有材料扫描及最终字节验证后再标记为最新版。保留旧版封存，不把开发机 state、令牌、宿主路径、当前文档和连接状态带给收件人。验证初始化只在独立副本执行；给用户分发的原始目录保持未初始化。
