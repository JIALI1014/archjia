# ArchJIA 建筑任务与标准案例

当前路线以本地计算和独立文件交付为主：**多边形约束户型 → 真实门洞墙壳 → 本地概念图**，再按任务选择家具、IFC 信息检查和本地版本交接。无需训练数据、GPU 或云账号。先运行目标后端的 preflight，再运行对应案例；结果以作业回执和实际文件为准。

已有矩形户型、墙板、原生桥接与 CAD 文件路线继续保留。生成文件不会自动写入当前 Rhino、SketchUp、Revit、Blender 或 CAD 文档；需要原生建模时，另行读取目标文档、预览差异并应用用户授权的变化。

## 一个入口检查一个任务

在完整解压目录打开终端，使用包内 Python：

```powershell
runtime/python/python.exe -B scripts/architecture_tasks.py preflight --backend layout
runtime/python/python.exe -B scripts/architecture_tasks.py standard-case --backend layout --confirmed
```

将 `layout` 换成需要的后端。`standard-case` 创建独立的本地测试作业，回执位于 `jobs/task-acceptance/<唯一编号>/acceptance.json`；具体模型、报告和图像路径由回执给出。不要把已有模型放进测试作业冒充标准输入。

| 后端 | 独立检查和标准例 | 可得结论 | 未覆盖的内容 |
| --- | --- | --- | --- |
| `layout` | simple 多边形、硬邻接、净尺寸、入口通达；独立复核候选并重建墙壳 | 本地概念方案满足所列几何约束，门洞为空，墙体几何体积去重 | 一般全局最优/无解证明、楼梯、消防或地方规范认证 |
| `furniture` | 真实旋转矩形足迹、障碍碰撞；同一门洞的通过/不通过及所需间距 | 指定朝向下的二维摆放和连续平移路径 | 搬运中旋转/倾倒、楼梯/电梯、门扇弧线、实测净高、承重 |
| `render` | 实际 Blender Cycles CPU 探针，再渲染已验证户型；核对 PNG、进程及输入/输出散列 | 本地生成的概念三维图，实际状态为 `IMAGE_READY` | AI 生成图、施工图、物理仿真、日照/照度合规 |
| `ifc` | 真实 IfcOpenShell/IfcTester；项目属性、类型及长度/面积单位的正反例 | 明确的 IFC/IDS 信息要求通过或失败，原文件不变 | 几何碰撞检测、商业审图或通用规范认证 |
| `handoff` | 真实本地 Speckle SDK 序列化、读回、内容 ID 和一项属性变化 | 本地交接对象及可核对的清单/散列；单位标签明确 | 云端交付、拓扑合并和 bundle-only 云传输 |
| `honeybee` | 真实 HBJSON 模型、面积/体积、构造/UA 及太阳位置；IDF/RAD 输入导出 | 工程前处理及输入文件；报告保留真实范围 | 全年能耗、遮挡日照时数、室内照度 |
| `annual-energy` | EnergyPlus 引擎、输入/天气及版本条件 | 满足条件后才能执行年度标准例 | 本机缺引擎时为未执行，不能用 HBJSON/IDF 导出代替 |
| `radiance` | Radiance 程序及天空/材料/传感器输入条件 | 满足条件后才能执行真实照度例 | 缺引擎/数据时未执行；太阳位置不等于照度 |
| `tokens` | 真实模型 API、显式模型和环境密钥配置检查 | 配置是否齐备；当前没有真实 usage 结果 | 静态字节数、估算 token 或 mock 不能作为真实节省证据 |
| `platform` | 当前平台、架构、运行时和支持范围 | 当前 Windows 路线的检查结果 | macOS/Linux 制品和实机验收；不能直接复用 Windows ZIP |

`preflight` 不等于功能通过。特别是 `render` 会建立独立、短时的后台 Blender 探针并真实渲染小图，才判断 CPU 出图是否可用；它不使用当前用户的 Blender 文档。其他后端只报告其各自执行过的检查。运行库存在、工具列出和完整案例通过要分别读取。

## 自定义户型

让 AI 先读取 `examples/task-layout-request.json` 和本页，再按你的尺寸创建新的请求 JSON。示例的小房间仅用于算法验收，不是卧室面积或合法居住配置的建议。使用 `archjia_task_layout_generate` 生成候选，选定候选后使用 `archjia_task_layout_build_shell`；工具的完整参数以当前发现目录为准。

- `boundary_mm` 是无孔洞的 simple 多边形，可为凹多边形。初版房间为轴对齐矩形；固定走道和障碍也使用矩形。边角可以留空，报告不把边界包围盒当成已分配场地。
- 房间的 `min_clear_width_mm`、`min_clear_depth_mm`、`min_clear_area_m2` 始终指墙内净尺寸。`size_options_mm` 也使用净宽、净深；数值不得混用米与毫米。
- `dimension_mode` 仅定义边界的参考面：`outer` 为墙外包边、`centerline` 为墙中心线、`clear` 为墙内净面。走道和输出房间坐标仍是墙中心线格。报告同时给出真实墙壳界限和净尺寸，避免把外包 10m 当成中心线 10m。
- `adjacency` 检查实际共享边长度；入口通达还要由足够净门宽的开口组成连接图。共享边存在不自动表示通行、私密性或规范已经合格。
- `max_search_nodes` 和 `max_placement_checks_per_room` 限制搜索量。`NO_SOLUTION_IN_SEARCH_FAMILY` 只表示当前尺寸族、网格或预算内没找到方案，不是数学无解结论。

新户型墙壳是可编辑的独立墙段和真实门洞。交汇处的 `union_mm3` 是几何去重体积，不是材料清单或造价。此路线不推断楼板、玻璃、门扇、结构过梁或 MEP；原矩形 `layout_shell` 路线仍保留原有楼板和窗洞能力。

## 本地出图与家具

`render` 标准例将生成的多边形户型重新验证并重建为墙壳，再使用独立后台 Blender、固定相机和有界 CPU 设置生成 PNG。它不接受用户 `.blend`、任意脚本、URL 或贴图作为该路线的输入。没有 `IMAGE_READY` 和实际图像验证时，不称为已出图。

遇到超时或 `UNKNOWN`，使用已有作业编号通过 `archjia_local_render_inspect_job` 查看原进程、回执和图像；不要重新提交同一任务。新户型墙壳没有建筑楼板，图中用于展示的环境不能被当成已建模楼板。

家具请求中的 `x_mm/y_mm` 为家具矩形的局部原点，`rotation_deg` 绕此点旋转。移动路径 `start_mm/end_mm` 使用同一个原点；90°、180°、270°时，它与包围盒左下角不同。`clearance_mm` 是移动足迹四周所需间距。当前放置检查与请求路径是两项结果：路径找到不会消除初始摆放的越界或碰撞。

## IFC 与本地交接

`ifc` 标准例使用同一 GlobalId，分别检查毫米项目、米项目、属性显式单位、缺失单位、错误阈值及缺失字段。示例阈值只是演示项目信息要求，不是地方设计规范。报告区分属性原始单位、项目单位和规范化数值；缺少必要单位时失败，不默认猜成米。

`handoff` 使用本地 SDK 往返并输出原数据、SDK 对象、内容 ID 和单独散列。`units: mm` 或 `m` 是必需元数据，不会自动改变模型数值。交接包不得包含账号密钥；本地成功不代表已经上传云端。

## 当前尚未配置或未执行

当前用户没有云账号、模型 API 或第二平台环境；年度仿真引擎也未齐。按真实状态保留：

| 项目 | 当前结论 | 后续条件 |
| --- | --- | --- |
| C20 EnergyPlus/Radiance 真实模拟 | 引擎或输入未齐；`NOT_EXECUTED` | 合法可用引擎、固定版本、天气/天空、模型条件和可比较参考例 |
| C21 云端交接 | `MISSING_CONFIG`；云往返 `NOT_EXECUTED` | 自有服务器、授权测试项目/模型和环境凭据；再单独验收发送、版本及读回 |
| C24 真实模型 usage | `MISSING_CONFIG`；真实基准未运行 | 显式模型及 API 环境密钥，再有意识地执行会产生用量的基准 |
| C35 macOS/Linux | 尚未构建和实机验收 | 对应平台运行时、插件与独立安装/桥接/维护矩阵 |

真实 usage 的单独入口为：

```powershell
runtime/python/python.exe -B scripts/token_benchmark.py preflight
# 将 EXPLICIT_MODEL 替换成实际模型；确认 API 配置后才执行下一行，会产生用量。
runtime/python/python.exe -B scripts/token_benchmark.py run --model EXPLICIT_MODEL --confirmed
```

基准使用合成的离线户型任务，记录模型实际响应的 usage、时延、轮次和任务结果；只有相同模型、相同输入、候选独立验证及双路线几何一致时才作该样本比较。当前没有 API 配置，不发布节省 token 或费用的比例。mock 测试只验证采集、错误和不重放逻辑。

## 读取验收结论

查看 `acceptance.json` 中的 `backend`、`preflight`、`state`、逐项 `checks` 和文件路径。`LOCAL_STANDARD_PASSED` 只代表这一个本地标准例；`NOT_EXECUTED_PREFLIGHT_BLOCKED` 表示尚未执行。保留完整错误和输入/输出散列，不能用安装完成或技能文案覆盖失败项。

原生连接仍以认证握手和目标工作文档读取为依据。Revit 实机按用户要求排除；交互 AutoCAD 暂缓，继续独立文件路线。本页不会把第二台干净 Windows 或全部软件版本标成已验证。
