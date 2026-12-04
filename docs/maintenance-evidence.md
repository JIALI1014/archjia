# ArchJIA 维护与来源证据

`scripts/maintenance.py --action status` 查询自己的维护状态。`repair` 修复本项目入口和技能。

更新采用可审阅的本地 ZIP，内含 `archjia-update.json`：`schema_version` 为 `archjia-update/1`、`version`、`files` 为相对路径到 SHA-256 的映射。更新仅包含受管理代码，不覆盖持久配置、模型、运行环境或凭据。`--action inspect-update --package ZIP --sha256 HASH` 检查，审阅后用 `--action update --package ZIP --sha256 HASH --confirmed` 应用。先在独立 staging 检查 Python/JSON/TOML 与 broker 导入，再快照、切换及检查；切换后失败恢复原文件并撤销本次未改动的新文件。

可用 `configure-source --feed-url HTTPS_URL --public-key JSON --artifact-host HOST --confirmed` 配置自己控制的签名更新源；动作均放在 `--action` 后。公钥 JSON 需提供 RSA modulus_base64/exponent_base64，feed 采用 RSA-SHA256 签名，检查版本、精确包大小、SHA-256 与允许的 HTTPS 主机。之后 `check-remote`、`download-remote`、`update-remote` 分别检查、下载、应用。没有预置远程发布服务或凭据，不会自行沿用其它服务。签名算法与内容篡改拒绝已有 .NET 交叉验证；真实远端发布与签名密钥仍由项目拥有者提供。

`rollback-update --confirmed` 恢复最近本次更新，用户后来修改的文件保留并报告。持久配置使用单独 `migrate-config --migration JSON --confirmed` 的声明式新增迁移，核对 from_schema/to_schema，保存快照并保留已有用户值；配置不通过普通 ZIP 偷换。

双击 `Update ArchJIA.cmd` 显示状态，拖入 ZIP 仅检查。双击 `Uninstall ArchJIA.cmd` 仅预览；追加 `--confirmed` 才恢复已追踪组件的首次基线、移存未追踪但经旧部署回执验证的自有入口，并禁用项目入口。组件基线包含自有加载器、配置和明确登记的 Blender 偏好；首次追踪之前的环境无法追溯。普通代码回滚保留应用偏好；显式 `--restore-components --confirmed` 才同时恢复已记录组件版本。不结束软件进程，不删除模型、运行环境、技能源或私有令牌。其它插件保持原状。详细命令见[组件恢复与清理](owned-components.md)。

清理采用单独的 `purge-plan` 与 `purge`，仅能选择自有缓存和代码快照。执行须绑定计划 SHA-256 和明确确认，文件清单变化会使计划失效；模型、来源归档、运行环境和组件首次基线不属于清理范围。

来源证据使用 `scripts/evidence_workflow.py init --bundle DIR --jurisdiction REGION --effective-date YYYY-MM-DD` 建包，再以 `attach` 归档本地来源，或 `fetch` 下载明确指定的 HTTPS 来源。保存 URL、机关、标题、版本、发布日期、生效日期、精确条文位置、最终 URL、MIME、检索时间和内容哈希；下载需指定允许主机。`verify --bundle DIR` 同时检查元数据、日期、重复条目、主机、路径与哈希，区分 INVALID/UNVERIFIED/VALID；缺元数据不能只靠哈希通过。

来源包只能证明归档内容和引用位置可追溯；适用地区、条文版本、规则解释及设计审查仍需核实，不能由文件哈希推出建筑合规结论。
