# ArchJIA 带注释的正投影出图

`archjia_link_prepare_drawing` 和 `archjia_link_run_workflow` 新增可选参数 `drawing_mode`。默认 `basic` 保持原有线稿及相对基准高度约定；明确选择 `annotated` 后，生成真实原生几何派生的线稿、端点绑定尺寸、来源表、注释和标题栏。

```json
{
  "snapshot_path": "D:/Projects/House/snapshot.json",
  "drawing_mode": "annotated",
  "view": "plan",
  "cut_height_mm": 1200,
  "base_elevation_mm": 0,
  "project_title": "住宅方案",
  "output_scale": 50
}
```

准备工具只写新的本地审阅作业，不启动或连接 CAD。`link_run_workflow`、`link_draw_prepared` 等原生写入仍需 `confirmed:true`、当前文档身份及成功的真实连接；不会为兼容补充授权或重放未知结果。

本地 SVG 和 R12 DXF 是审阅草图。原生尺寸对象、字体和线型仍需实际 CAD 绘制及读回验证，不能由准备成功直接认定已完成原生出图。

`annotated` 的平面包含精确剖切线，以及基准面到剖切面高度带内的非墙、非柱边；立面同时投影显式边和面的边界。剖面、立面保留世界绝对 Z，`base_elevation_mm` 不会从它们的竖向坐标扣除。立面没有遮挡消隐，也不据此认定 BIM 语义或施工合规。

尺寸引用实际派生线的端点，并保存数值来源，不用包围盒宽度伪装测量。只有斜边时会明确标记为实际斜边尺寸。带孔面的真实开口参与剖切；源 ID、派生关系、尺寸范围、来源表及绘图配置各有独立文件和 SHA-256，任一已审阅文件被修改都会阻止原生执行。

当前 `archjia-snapshot/1` 提供图元来源 ID，没有原对象名称、标签和完整语义树；本模式不从 ID 猜测语义。需要分类时用 `role_overrides` 明确将实际导出的 `source_id` 指定为 `wall`、`column`、`furniture` 等受支持角色。相同来源 ID 的多个图元会保持独立派生映射。

`output_scale` 控制文字、箭头等纸面样式对应的模型尺寸。它不证明最终 PDF 的物理比例。固定纸张与真实比例须使用独立 [CAD 文件任务](cad-file-jobs.md) 的打印窗口、纸张、固定比例和 PDF 标尺量测结果。

`core/orthographic.py` 的纯几何、来源尺寸及表格算法改编自 Apache-2.0 授权组件；作者 SPDX、原始许可/NOTICE 和源文件哈希保留在 `core/orthographic-notices/`。ArchJIA 的品牌与独立原生协议不改变该算法的来源归属。

# A/B 验收的范围

`scripts/acceptance_ab_matrix.py --baseline ABSOLUTE_BASELINE_DIRECTORY` 在新的独立作业目录复制并执行经过 AST 检查且与许可记录哈希一致的纯编译器。它不导入原包的安装器、MCP broker 或软件桥接，也不修改原始包。

已定义的 23 个成对案例覆盖平/剖/四向立面、孔洞、斜边、平面高度带与角色过滤、非零基准高度、不同样式比例、无效单位/参数/几何。比较实际线段、端点尺寸、注释位置、表格单元格及经当前转换器得到的可编辑图元。元数据品牌、样式名称及标题约定的差异会明确保留，不用原始文件哈希冒充几何行为相同。

该证据属于离线编译器 A/B。原生 SketchUp、Rhino、Core Console 的真实回执另列；没有进行原版与新版 CAD 同一厂商/版本/安装方式的完整原生 A/B。三家未安装 CAD、用户排除的 Revit 和暂缺的第二台干净 Windows 仍是未验或排除状态，不能由离线矩阵推出全功能 100% 等价。

候选包构建后可生成独立绑定收据，保留原矩阵不变：

```text
runtime/python/python.exe -B scripts/acceptance_ab_matrix.py --bind-report MATRIX_REPORT --candidate-manifest CANDIDATE_PACKAGE_MANIFEST --manifest-sha256 REVIEWED_MANIFEST_SHA256
```

绑定同时检查清单声明和候选目录中五个冻结源码成员的实际字节。它不代替整个包的完整性检查、发布者真实性或所有宿主的实机验收。
