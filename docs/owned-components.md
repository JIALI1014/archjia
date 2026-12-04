# ArchJIA 组件基线、恢复与清理

## 安装与升级

`scripts/owned_components.py` 在软件内安装动作之前归档明确指定的自有入口文件和偏好文件。每个组件独立编号，首次基线一直保留；后续升级另建检查点，分别保存修改前、修改后字节、SHA-256 和恢复依据。它不会根据“文件在某个目录里”就认定整个软件目录归 ArchJIA 所有。

部署方依次调用 `capture(root, component, paths, allowed_roots)`、执行已授权的安装动作、`record_after(root, checkpoint_id)`。`paths` 可为路径列表，或 `{path, kind}` 对象列表；`kind` 为 `loader`、`preferences` 或 `config`。软件模型不可登记为组件文件；Blender 的 `userpref.blend` 仅在明确标为偏好时允许登记。

允许根目录须精确指定。未解析的 symlink、junction 或 reparse point 会拒绝。对已核实的用户存储迁移，部署方先解析并核对“显示目录→物理目录”的对应关系，再以物理路径完成捕获、写入和记录；不会在写入时重新沿可变链接寻找目标。未知的嵌套跳转仍拒绝。

首次建立追踪之前的环境无法追溯：已有安装的首次检查点，只证明开始追踪时的状态，不能据此声称保存了更早的原始文件。检查点本身不代表软件已经加载入口、登录或取得许可证。

## 恢复、回滚与卸载

先用 `scripts/maintenance.py --action component-status` 查看状态。恢复预览：

```powershell
.\runtime\python\python.exe -B scripts/maintenance.py --action component-restore --component sketchup-2025
```

追加 `--confirmed` 才写入。默认恢复该组件首次基线；`--checkpoint ID --phase before|after` 可选择一个已记录的版本状态。当前文件必须仍匹配最后确认的哈希。手工改动、损坏的备份、未完成的安装事务、链接或路径变化都会阻止覆盖。

恢复前另外保存当前字节与收据。中途写入失败时，只在目标仍匹配本次刚写入的哈希时撤回已完成部分；发生并发改动则保留冲突与恢复材料供审阅。不会结束软件进程，也不会宣称内存中的插件已经退出。

代码快照同时记录已确认的组件版本引用。普通 `lifecycle.py --action rollback --snapshot ID` 继续只恢复项目代码；需要一起恢复外部组件时，明确添加 `--restore-components --confirmed`。全体组件在写入前先做一致性检查。处于待确认状态的组件事务，不能被计入“健康快照”。

`maintenance.py --action uninstall` 默认预览。明确执行时，已登记的组件恢复到其首次基线，未登记的旧自有入口按原部署回执核对后移存；项目入口随后禁用。Blender 偏好按原字节恢复，运行中软件的内存状态仍需用户在合适时机重新载入。模型、项目源码、运行环境与其他插件均保留。

## 显式清理

清理与卸载分开，默认不删除任何文件。生成审阅计划：

```powershell
.\runtime\python\python.exe -B scripts/maintenance.py --action purge-plan --purge-scope cache
```

仅支持 `cache` 和 `snapshots`，可重复 `--purge-scope` 同时选择。`cache` 限定 `state/cache`、`state/discovery-cache` 和 `state/provider-cache`；不会扩展到整个 `state`，也不会删除 npm、插件或已安装库。`snapshots` 仅指 `state/snapshots`，其中是可明确选择清理的代码备份副本。

计划列出每个文件路径、字节数、SHA-256 和所属范围，并保存于 `_audit/purge-plans`。审阅后才能以 `--action purge --purge-plan PLAN --sha256 HASH --confirmed` 执行。清理前重新核对完整清单；新文件、内容变化、模型、可执行源码缓存或链接会使计划失效。删除逐文件进行，随后只移除空目录；复核计划与执行收据保留在 `_audit`。清理过的快照不能再用作回滚来源，组件首次基线不属于清理范围。

本实现已使用真实临时文件、二进制偏好、故障注入及 Windows junction 进行验证；没有对当前使用中的项目执行卸载或清理。
