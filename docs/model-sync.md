# ArchJIA 语义盒体与 SketchUp 增量同步 v1

此模块把有稳定 `source_id` 的毫米制盒体源，映射到 **SketchUp 顶层原生 Group**。同一构件更新保留实际 `persistent_id`，可回读原生盒体的尺寸、位置、Z 旋转和正向轴向缩放。0.3 通过独立 `archjia.bridge/1` 的 `run_script` 执行带收据的原生 Ruby；加载方式见 [迁移说明](native-migration.md)。

这不是任意 BIM、网格或复杂建筑模型的无损双向同步。此版本不处理嵌套组、弯曲面、剪切、倾斜、反射、任意变形、子面材质/标签编辑或多个软件之间的通用变更合并。无法表示的原生变化会报告 `unsupported`；不会把它们静默重建成盒子。

## 源格式

保存为 UTF-8 JSON，传入绝对路径：

```json
{
  "schema_version": "archjia-boxes/1",
  "model_id": "house-option-1",
  "units": "mm",
  "elements": [
    {
      "source_id": "bedroom-1",
      "kind": "box",
      "name": "卧室体块",
      "origin_mm": [0, 0, 0],
      "size_mm": [3600, 4200, 2800],
      "rotation_z_deg": 0
    }
  ]
}
```

`origin_mm` 是盒体局部最小角变换后的世界位置；`size_mm` 为三个正尺寸，`rotation_z_deg` 围绕世界 Z 轴。ID 采用 ASCII 字母/数字开头，后续允许字母、数字、下划线、点、连字符，最长 96 字符；名称可用中文。每份源最多 500 个盒体。空 `elements` 可表达删除已绑定的全部自有盒体，仍需单独删除授权。

## 先预览，再按操作授权

公开接口需由 ArchJIA broker 接入，以 `--list-tools` 的实时目录为准：

| 工具 | 参数 | 作用 |
| --- | --- | --- |
| `archjia_model_sync_preview` | `source_path` | 在目标 SU 文档读取自有组，返回 create/update/delete/unchanged/conflicts，不修改几何。 |
| `archjia_model_sync_apply` | `preview_id`、`job_id`、`confirmed`；按需 `allow_create/allow_update/allow_delete` | 对绑定文档应用已预览差异。每种实际发生的操作都要单独授权。 |
| `archjia_model_sync_pull` | `model_id`、新的 `output_path`；可选 `adopt`、`confirmed`、`allow_path_change` | 读取原生盒体形成新语义源；默认保留原基线，明确 adopt 后才接纳原生编辑。 |
| `archjia_model_sync_rebind` | `model_id`、`expected_process_id`、`expected_document_path`、`confirmed:true`；可选 `allow_path_change` | 重开已保存文档后，经全部自有对象身份/指纹严格比对，仅更新本地会话绑定，不接纳几何变化。 |

例如预览参数：

```json
{"source_path":"F:/ArchJIA/jobs/house-boxes.json"}
```

检查返回的差异与冲突后，仅允许本次请求实际需要的操作。例如新增：

```json
{"preview_id":"返回的预览ID","job_id":"house-create-001","confirmed":true,"allow_create":true}
```

对相同 ID 改尺寸/位置后重新预览，更新需 `allow_update=true`。从源中移除构件会形成 delete 差异，需 `allow_delete=true`；创建授权不能替代更新或删除授权。没有变化时只复核原生状态并记录 UNCHANGED，不打开原生写事务。

预览和回读通过 ArchJIA 原生桥接执行只读审计 Ruby，因此会写本地任务脚本/收据，但不创建或删除模型几何。脚本也接受 SHA-256、头标记与 PID/文档绑定检查。原生写入使用一个可撤销 operation；出现原生异常时 abort。其他客户端仍不可同时写同一模型。

## 映射、绑定与冲突

每个自有 Group 保存属性字典 `ArchJIA` 的 `model_id`、`source_id`、`schema_version`、`source_json`。本地 `state/model-sync/<model_id>.json` 保存语义源、真实 `persistent_id`、原生指纹、PID、运行期文档对象 ID 和文档路径。非 ArchJIA 几何以及其他 model_id 的组不在管理范围。

预览对照最近已验证基线，应用前在原生线程再次核对完整自有组签名。以下情况会拒绝：源或 manifest 已变化；PID/文档绑定变化；自有组丢失、被重新分组、被替换、ID 重复；已有未登记的同 model_id 自有组；用户手工改过原生几何、变换、名称、材质或相关显示属性。

绑定针对当前进程和文档实例。关闭重开软件、重新打开文档或另存为新路径后，不自动把旧绑定当作新文档继续写。先读取实际 PID 与已保存文档路径，明确选择目标后可调用：

```json
{"model_id":"house-option-1","expected_process_id":12345,"expected_document_path":"F:/Projects/house.skp","confirmed":true}
```

PID 是示例，必须替换为实时读取值。rebind 要求全部 `source_id`、实际 `persistent_id`、受支持形状和 v2 原生指纹与基线完全一致；增删、替换或手工变化会返回 `REBIND_CONFLICT`，不能借此接纳变化。路径改变还需明确 `allow_path_change:true`；未保存文档不可 rebind。成功只记录本地 manifest 的新旧 binding 历史，不修改宿主几何。

## 指纹 v2 与旧基线升级

原生指纹版本为 `archjia-native-box/2`，语义源仍是 `archjia-boxes/1`。v2 对顶点、面和边排序；闭合面环仅归一化起点、保留绕向；边显示属性与对应边绑定排序。坐标使用 `1e-6 inch` 网格，变换/材质透明度使用 `1e-9` 网格，并以整数序列在 Ruby/Python 两端独立计算 SHA-256。等价的原生枚举重排不再产生手工编辑冲突；超过该精度的几何、绕向或相关样式变化仍改变指纹。

缺少 v2 标记的旧开发验收 manifest 不会自动转成新基线。preview/apply/rebind 返回 `BASELINE_UPGRADE_REQUIRED`。先用默认只读 pull 检查，返回 `baseline_upgrade_required:true`、实际 binding 和 `source_shape_changes`；旧/新指纹不直接比较，不能据此把版本差异称为用户修改。该审阅不改 manifest，也允许在重开后的会话中检查旧基线。

确认当前源、对象身份、形状和视图后，使用新的输出路径并明确 `adopt:true, confirmed:true` 才升级；若旧基线路径改变，另需 `allow_path_change:true`。升级仍拒绝不支持的变形、缺失/重复/替换对象，并记录指纹版本与绑定历史。adopt 会把审阅后的当前原生状态作为基线，不能为了消除报错自动调用。

## 回读与接纳原生编辑

```json
{"model_id":"house-option-1","output_path":"F:/ArchJIA/jobs/house-native-pull.json"}
```

回读文件必须是新的路径，避免覆盖原语义源。结果给出原生变化 ID；正常矩形盒体可输出位置、尺寸、Z 旋转及正向缩放。默认 pull 不清除手工变化冲突。

确实要以原生编辑为新基线时，使用新的输出路径并设置 `adopt=true, confirmed=true`。它只更新本地源/映射，不写模型几何。之后以回读的新源重新 preview，再按需要 apply。无法表示的变形、缺失或重复对象不能 adopt；先处理原因。

## 收据与 job 幂等

新桥接通过直接执行返回脚本语法或运行错误，但脚本返回仍不代表同步业务完成。本模块要求原生收据的 nonce、阶段、model_id、job_id、PID、文档绑定均匹配，再检查真实组 ID、形状、指纹和数量。收据缺失、伪造或事后形状不符时，不更新 manifest，也不报告 APPLIED。

`job_id` 只用于一个预览请求。成功 job 再次调用返回已保存结果，不重复执行。写入可能完成但收据尚未出现时返回 UNKNOWN，禁止自动重放。迟到的有效收据可以在只读复核原生状态后恢复本地记录，不再次执行写操作；期间又有手工变化则报告恢复冲突。

任务记录在 `jobs/model-sync/`。这些收据是过程与绑定证据，不是独立安全沙箱或工程认证。0.3 新协议已在专用测试副本完成 sync preview → apply → pull，取得原生执行和回读结果；记录见 开发验收记录（不随干净包分发），原始模型未改动。该次实测没有重新覆盖所有手动冲突、adopt、重开 rebind 分支，也不外推为任意变形、嵌套构件或 BIM 的无损往返。

迁移前 0.2 曾完成 create/update、手动冲突、pull adopt 及 39 组 canonical v2 的 Ruby/Python 哈希和枚举重排核验。完整历史记录位于 开发者单独归档，不作为新协议已重测所有分支的证明。旧开发验收基线仍须按上述流程显式审阅升级。


## 分发包说明

本文中的 `_audit/`、开发者作业和早期验收数字是开发过程记录，不随干净包分发，也不是收件电脑已连接的证据。收件电脑需重新运行安装与当前文档检查。版本与范围以[发布审查摘要](../reports/ArchJIA-发布审查摘要.html)为准。
