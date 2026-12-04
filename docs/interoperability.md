# DXF、IFC 与 IDS

GitHub 检查日期：2026-11-21。新增选择以当前户型、CAD 交付和 BIM 信息审查为主，避免要求额外 GPU 或训练数据。

| 已接入项目 | 固定版本 | ArchJIA 功能 |
|---|---|---|
| [mozman/ezdxf](https://github.com/mozman/ezdxf) | 1.4.5 | `archjia_dxf_inspect` 真正读取 DXF、单位、图层和实体；`archjia_plan_export_dxf` 导出毫米制线、圆弧、填充、文本和原生尺寸 |
| [IfcOpenShell/IfcTester](https://github.com/IfcOpenShell/IfcOpenShell/tree/v0.9.0/src/ifctester) | 0.9.0 | `archjia_ifc_validate` 执行 IFC EXPRESS 校验及可选 IDS 信息要求校验 |
| [py-pdf/pypdf](https://github.com/py-pdf/pypdf) | 7.1.1 | 读取文本 PDF 的需求候选；需要用户确认，不包含扫描图 OCR |

`archjia_ifc_compare` 读取两份真实 IFC，按 GlobalId 比较类、名称、描述、PredefinedType 和属性集。它是信息差异工具，不是几何碰撞检测器。IDS 用例参考 [buildingSMART/IDS](https://github.com/buildingSMART/IDS)；没有复制其整套测试仓库。

新库安装到 `runtime/interop-site`，只在子进程加载。官方 PyPI wheel URL、SHA-256 和全部安装版本保存在 `runtime/interop-lock.json`。使用 `scripts/install_interop.py` 可重建此隔离环境。IfcTester 的 Web、BCF、ODS 应用及其依赖未安装。

返回值提供完整报告路径与摘要，详细失败项保存在独立的 `jobs/interop` 作业中。报告不以截断错误换取 token。真实依赖测试包含 DXF 写入后读回、真实 IDS 成功与失败、GlobalId 差异和 XML 外部实体拒绝；连接 CAD 软件或商业审图并非这些离线测试的结果。

已有 Pascal、Speckle、Honeybee、ComfyUI 和 IFC 路由继续保留；安装源代码、能导出输入和真实引擎已运行分别报告。暂未接入需要未知许可证、账号、收费服务或大量权重下载的研究项目。

本轮通过 GitHub 连接器复查到 [OpenCalque](https://github.com/laurent512/opencalque)：维护者提供二维建筑编辑器、本地 CLI 和 JSON 文件格式，仓库标注 MIT。它适合作为可选的人工户型编辑界面。可先用本项目 `archjia_plan_export_dxf` 生成真实 DXF，再在编辑器导入；编辑器导回的 DXF 用 `archjia_dxf_inspect` 检查。这里采用文件交换，不替换任何软件内桥接，也不声称已实现双向 BIM 同步。该编辑器本轮没有下载安装或 UI 验收；README 中的产品能力是上游说明，不计入 ArchJIA 的实机通过项。
