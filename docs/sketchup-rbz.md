# ArchJIA SketchUp RBZ 附件

core/full 包附带 `assets/plugins/archjia_bridge.rbz`，供需要在 SketchUp 扩展管理器手工导入时使用。自动部署与附件从同一份九成员清单生成；不把开发机 token、固定项目路径或本机“已连接”状态写入 RBZ。

同目录还包含 `archjia_bridge.rbz.sha256` 和 `archjia_bridge.json`。后者记录附件哈希、九个成员的哈希、未嵌入凭据、未固定根及签名/手工验收状态。文件哈希只证明字节一致，**本版没有 SketchUp 官方签名**。

## 手工导入及本机配对

1. 将整个 ArchJIA core/full 包解压到固定位置，并完成本项目初始化。
2. 在已安装且许可可用的 SketchUp 中，打开扩展管理器，选择附件 `archjia_bridge.rbz`。保留已有扩展和文档，不为了导入修改全局加载/安全策略。
3. 用本项目生成的私有配置建立外部配对。先审阅，再提交：

```powershell
runtime/python/python.exe -B scripts/build_sketchup_rbz.py --pair D:\ArchJIA
runtime/python/python.exe -B scripts/build_sketchup_rbz.py --pair D:\ArchJIA --confirmed
```

默认配对文件在本机 LocalAppData 的 `ArchJIA/sketchup-pairing.json`，不是压缩包的一部分。它指向本项目配置，私有 token 仍保存在项目的 `state/native` 中。可以用 `--pair-file` 明确选择自己的配对文件；不要把另一个人的配对/凭据复制过来。

4. 在安全时机正常重开 SketchUp，使用本项目 fresh 检查认证握手和当前文档，再明确提出要执行的建模任务：

```powershell
runtime/python/python.exe -B scripts/connect_hosts.py connect --hosts sketchup
```

导入成功、扩展启用、配对成功与“指定文档可建模”是不同状态。未保存内容、版本、扩展信任策略或现有未连接进程需要按实际情况处理，不自动丢弃文档或另开替代会话。

自有默认启动入口只在未注册 ArchJIA 时加载标准扩展入口；已经注册但明确禁用的扩展不会被绕过启用。部署和默认正常启动的版本范围见 [软件部署与连接](host-setup.md)。现成附件的字节验证不等于在每种版本的干净用户配置中已完成手工导入、保存重开和原生验收。

## 自行生成和迁移

需要独立附件时，输出目录应已存在，目标 RBZ 文件必须全新：

```powershell
runtime/python/python.exe -B scripts/build_sketchup_rbz.py --version 2025 --output D:\ArchJIA-releases\archjia_bridge.rbz
```

`--version` 校验目标 profile 年份参数，不能据此宣称所有这些年份已实机适配。相同源码的附件内容不随年份参数改变；统一发行使用相同确定性字节，并在每次独立构建中比较。

移动已初始化目录必须使用 [统一目录迁移](directory-relocation.md) 的 plan/apply/verify，不能只改外部配对。旧 `--migrate-from` 参数会零写拒绝。托管安装则从活动槽通过受审部署、来源证明连接；完整槽切换后的待验门禁不能由一次普通握手清除，见 [维护与发行](maintenance-release.md)。

附件没有包含 SketchUp 本体或许可证，也没有改变其他插件的所有权。第三方许可与必要来源说明随附件保留。
