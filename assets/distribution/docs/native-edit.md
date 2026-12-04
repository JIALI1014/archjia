# SketchUp 受控原生实体工具

本模块通过 ArchJIA 独立桥接的 `run_script` 执行带原生收据的 Ruby。加载器、独立端口与文档绑定见 [迁移说明](native-migration.md)。模型操作只在用户请求且 `confirmed=true` 时进行；不会自动保存模型。工具目录提供以下两个入口。

## 原生布尔

`archjia_sketchup_boolean` 参数：`job_id`、`operation`（`union` / `subtract` / `intersect`）、`target_id`、`other_id`、`confirmed=true`；可选 `name`、`expected_process_id`、`expected_document_key`。`preserve_inputs` 只接受true，默认true。

输入必须是当前模型**顶层、同parent、未锁定、有正体积的manifold群组或组件实例**。组件编辑上下文必须关闭，不支持通过共享的嵌套组件定义执行写入。输入先复制并使副本定义独立；运算仅消耗副本，两个原输入的ID、变换、几何指纹、体积与边界在前后核验。成功新增一个结果群组，单次Undo可撤销。

差集语义是 **target − other**。调用SketchUp API时使用 `other_copy.subtract(target_copy)`；官方文档概述与参数解释存在方向歧义，方向依据固定上游实现，仍需用不对称真实实体验收。空交集或原生API返回nil会中止操作，保留原件。原生布尔需当前SketchUp版本提供对应Solid API，工具不会绕过宿主许可证。

## 参数化倒角/圆角箱体

`archjia_sketchup_create_profile_box` 参数：`job_id`、`name`、`profile`（`chamfer` / `fillet`）、`position_mm`、`dimensions_mm`、`corner_mm`、`confirmed=true`；可选 `segments_per_corner`（2–32，默认8）、PID与文档key。

这是**新建XY截面、沿+Z挤出的实体**，仅处理四条竖向轮廓角，上下口保持锐边；不会编辑已有任意对象或任意edge。圆角由指定数量的弦段近似，保留原生可编辑面和边，不是NURBS圆角。倒角不使用圆角分段参数。

- 尺寸至少1mm；`0 < corner_mm < min(width,depth)/2`。
- 相邻截面点不得退化，每段至少0.1mm；小特征会明确拒绝。
- 校验凸性、正面积、边界；原生生成后再核验manifold、体积=截面面积×高度、毫米包围盒。
- 不接受 `object_id` / `edge_ids` 等伪通用参数；未支持的形体不能以“通用倒角完成”报告。

## 任务记录与不确定结果

同一 `job_id` 只尝试一次，参数变化将冲突；成功记录再次调用只返回历史回执，标记 `cached=true`、`live_verification=false`，不会重建，也不能证明对象在当前模型仍存在。失败/超时/缺失原生回执均不自动重放。先检查 `jobs/native-edit/<job_id>/` 及当前模型，再决定新的请求。

请求绑定新桥接只读返回的真实 PID 与 `document_key`；生成的 Ruby 包含同样绑定检查。每次模型写入用一个原生 operation，失败在未 commit 时 abort。桥接直接执行已校验脚本并返回语法或运行错误；脚本返回本身仍不能代替业务回检。模块必须收到匹配 job/hash/工具的原生 JSON 回执，再读回场景、文档、对象数量与结果几何数据。提交后若验证失败，不自动 Undo 其他用户工作，也不自动重跑。

## 来源与验收边界

已审阅 [zinin/sketchup-mcp2 operations.rb，固定提交6883948](https://github.com/zinin/sketchup-mcp2/blob/688394831271088618126166119bb67f3205ce5f/mcp_for_sketchup/mcp_for_sketchup/handlers/operations.rb)。复制保护和subtract方向参考该实现；MIT版权及许可全文保留于 `assets/native_edit/edit.rb` 和生成脚本。原项目通用倒角/圆角依赖逐边切割、followme和边重匹配，存在曲面、凹边、圆边和失败返回nil等限制，本版本采用独立参数化截面构造，没有复制未经验收的通用edge切割算法。

官方接口：[Group](https://ruby.sketchup.com/Sketchup/Group.html)、[ComponentInstance](https://ruby.sketchup.com/Sketchup/ComponentInstance.html)、[Model operation](https://ruby.sketchup.com/Sketchup/Model.html#start_operation-instance_method)。`ComponentDefinition#manifold?` 在2026.2才加入，因此代码在SU2025回退到Group/ComponentInstance的原有 `manifold?`，不会要求用户升级到2026。单测只使用fake bridge与数学不变式；真实SketchUp建模结果须另行验收后才能声称已在当前宿主运行成功。

## 参数文件示例

以下ID仅示意，必须先从实际模型读回后替换。每次新请求使用新的job_id；同一ID不能用于重试不确定写入。

```json
{
  "job_id": "solid-subtract-20261117-01",
  "confirmed": true,
  "operation": "subtract",
  "target_id": 100,
  "other_id": 200,
  "preserve_inputs": true,
  "name": "墙体开洞结果"
}
```

对应工具为 `archjia_sketchup_boolean`。需要预先锁定文档时另传实际 `expected_process_id` 与 `expected_document_key`；未提供时模块仍会在执行前读取并绑定真实文档，不省略绑定检查。

```json
{
  "job_id": "profile-fillet-20261117-01",
  "confirmed": true,
  "name": "竖角圆角箱体",
  "profile": "fillet",
  "position_mm": [0, 0, 0],
  "dimensions_mm": [1000, 800, 600],
  "corner_mm": 100,
  "segments_per_corner": 8
}
```

对应工具为 `archjia_sketchup_create_profile_box`。把 `profile` 改为 `chamfer` 可新建竖角倒角箱体，非对现有箱体任意边切角。

## 验收协议

1. **无宿主单测**：`runtime/python/python.exe -B -m unittest discover -s tests -p test_native_edit.py -v`；覆盖幂等、未知写入、假成功、原件指纹、PID/文档绑定、参数拒绝、截面凸性/面积/圆角收敛/最小边长。此步骤不生成任何模型。
2. **主代理另行进行真实宿主验收**：只在明确授权的空白或测试副本中创建两个不对称、部分重叠的封闭实体，记录原件ID和体积，分别使用全新job_id测试三种布尔；确认差集方向、结果manifold、体积关系、原件指纹、root实体数量仅+1、场景及相机不变。失败必须核对native receipt中commit/abort状态，禁止直接重放。
3. 测试两种新建截面箱体，回读原生体积、毫米边界和实体ID；验证一次Undo撤销一项操作。最后检查两种不支持输入（非manifold/嵌套编辑上下文）被拒绝且原件不变。
4. 对已完成job再次调用，确认只返回cached历史回执且无新对象；对模拟超时/缺失原生回执调用，确认同ID不再执行。验收日志区分单测通过、源码支持与当前宿主实测，不能相互替代。

## 新协议真实验收

0.3 的独立 `archjia.bridge/1` 已在专用 SketchUp 测试副本通过 union/subtract/intersect，结果体积约为 2.5e9/1e9/1e9 mm³，并取得原件保护与结果回检的原生收据。倒角/分段圆角箱体也通过体积和边界回检。记录见 开发验收记录（不随干净包分发），逐项结果位于该报告 `log` 指向的 `acceptance.json`。报告同时记录原始模型未改动；测试副本保持独立。

迁移前 0.2 的实测记录随完整版本保存在 开发者单独归档。历史通过不能替代新协议或其它软件版本的重新验收。


## 分发包说明

本文中的 `_audit/`、开发者作业和早期验收数字是开发过程记录，不随干净包分发，也不是收件电脑已连接的证据。收件电脑需重新运行安装与当前文档检查。版本与范围以[发布审查摘要](../reports/ArchJIA-发布审查摘要.html)为准。
