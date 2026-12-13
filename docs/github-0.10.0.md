# GitHub 调研与取舍 · 0.10.0-preview

2026-12-13 按 12 组检索词初筛，结果去重后 154 个仓库，进一步查阅 24 份仓库说明及其中 9 份技能文件。结果受检索词、排序和可见范围限制，不代表 GitHub 全量。按建筑任务相关性、可编辑性、可复验性、许可和安装代价取舍。星标仅作发现线索。

本版新增的六项工作流为 ArchJIA 自编，覆盖任务书、流线、节点样板、成套图纸、DXF 与 OBJ 检查。下表区分参考资料和实际依赖。没有将这些仓库整包加入自动安装，也没有把代码库或规范当成可直接启用的技能。清单中为 GitHub 返回的文件内容标识前 12 位，在线链接可能随分支更新。

| 仓库 | 核查文件 | 本轮取舍 |
|---|---|---|
| [constructelligence-lab/construction-agent-skills](https://github.com/constructelligence-lab/construction-agent-skills) | README `1ff5e707f876` | 施工阶段与资料任务分工，暂不引入整套提示库 |
| [Nice3point/revit-skills](https://github.com/Nice3point/revit-skills) | README `999cbeb61292` | Revit 版本和接口适配，在原生环境验证后选用 |
| [ADN-DevTech/acad-api-skill](https://github.com/ADN-DevTech/acad-api-skill) | README `402c59c7896e` | AutoCAD 接口开发，供原生标注与布局扩展评估 |
| [Mentat-Uran/sketchup-architect-skill](https://github.com/Mentat-Uran/sketchup-architect-skill) | README `bfedf36b5e23` · [SKILL.md](https://github.com/Mentat-Uran/sketchup-architect-skill/blob/main/SKILL.md) `7f074d0d63fe` | 结合建筑依据决定样板粒度，检查可编辑构件 |
| [victorgukovsky/rhino-arch](https://github.com/victorgukovsky/rhino-arch) | README `1dc6314bc783` | Rhino 建筑表达与工具适配参考 |
| [DukeYau11135/rhino-modeling-skill](https://github.com/DukeYau11135/rhino-modeling-skill) | README `d2f3d32856b9` · [SKILL.md](https://github.com/DukeYau11135/rhino-modeling-skill/blob/main/SKILL.md) `f6bfe8add089` | Rhino 分层、公差与 Grasshopper 参数化的复核思路 |
| [murmurlab-lee/cad-detail-to-rhino-gh](https://github.com/murmurlab-lee/cad-detail-to-rhino-gh) | README `7ad082e55996` · [SKILL.md](https://github.com/murmurlab-lee/cad-detail-to-rhino-gh/blob/main/SKILL.md) `fcbccef1d3a6` | 详图解读和节点建模，区分给定尺寸与推断尺寸 |
| [ProfRino/bonsai-bim-skills](https://github.com/ProfRino/bonsai-bim-skills) | README `d53354d11e06` · [SKILL.md](https://github.com/ProfRino/bonsai-bim-skills/blob/main/skills/bonsai-walls/SKILL.md) `cad16d3cf0a1` | Bonsai 墙体与房间，用于 IFC 语义核对的候选 |
| [FreekHeijting/Blender-Bonsai-ifcOpenshell-Sverchok-Claude-Skill-Package](https://github.com/FreekHeijting/Blender-Bonsai-ifcOpenshell-Sverchok-Claude-Skill-Package) | README `7d80af2df25b` | 按 Blender 与 IFC 任务选择能力，避免重复安装 |
| [EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills) | README `cc90f580f53c` · [SKILL.md](https://github.com/EL4CTEO/blender-skills/blob/main/skills/blender-camera-framing/SKILL.md) `150e32499f41` | 模型取景与局部证据，避免只看远景 |
| [FreekHeijting/Cross-Tech-AEC-Claude-Skill-Package](https://github.com/FreekHeijting/Cross-Tech-AEC-Claude-Skill-Package) | README `1918b4737029` | 多软件数据交换的参考，避免额外依赖 |
| [mozman/ezdxf](https://github.com/mozman/ezdxf) | README `bddd26af7d92` | 实际使用包内 ezdxf 读取 DXF，不在测试者电脑联网安装 |
| [mikedh/trimesh](https://github.com/mikedh/trimesh) | README `f337cf00e936` | 参考网格检查思路，新增 OBJ 检查不依赖此库 |
| [buildingSMART/IDS](https://github.com/buildingSMART/IDS) | README `976c97b69bed` | 后续可用项目级信息要求检查 IFC 属性，需按用途约定 |
| [specklesystems/speckle-sharp-connectors](https://github.com/specklesystems/speckle-sharp-connectors) | README `1855884887a0` | 跨软件传递的候选，需验证连接器版本与授权 |
| [laowang-wy/adai-sketchup-skill-mcp](https://github.com/laowang-wy/adai-sketchup-skill-mcp) | README `52a662f2e693` | 已有 SketchUp 桥接，避免再开第二个监听程序 |
| [alchaincyf/huashu-cad](https://github.com/alchaincyf/huashu-cad) | README `80a801b88494` · [SKILL.md](https://github.com/alchaincyf/huashu-cad/blob/main/SKILL.md) `af9041a48869` | 参考可编辑标注和批量出图思路，不沿用固定户型 |
| [nbharathik/ifc-skills](https://github.com/nbharathik/ifc-skills) | README `ac90ba99b2c6` · [SKILL.md](https://github.com/nbharathik/ifc-skills/blob/main/skills/ifc/SKILL.md) `84eb9e73c225` | 参考 IFC 查询与信息检查，保留现有交换能力 |
| [inbld/revit-agent-skills](https://github.com/inbld/revit-agent-skills) | README `cf8f39a91fa1` | Revit 助手任务的候选，需使用副本和原生事务测试 |
| [andyluu98/vn-autocad-skill](https://github.com/andyluu98/vn-autocad-skill) | README `e78a8fc071a0` | 区域化 AutoCAD 工作流候选，不直接套用地区制图标准 |
| [Mhrnqaruni/ai-agent-skill-architectural-concept-design](https://github.com/Mhrnqaruni/ai-agent-skill-architectural-concept-design) | README `1aa38de3ccf8` · [SKILL.md](https://github.com/Mhrnqaruni/ai-agent-skill-architectural-concept-design/blob/main/skills/architectural-concept-design/SKILL.md) `783ef75634a7` | 将空间需求转化为每个项目自己的约束与检查 |
| [felixkarevo/construction-skills](https://github.com/felixkarevo/construction-skills) | README `4310d6de649b` | 工程管理参考，与当前建筑方案测试分开 |
| [specklesystems/speckle-sketchup](https://github.com/specklesystems/speckle-sketchup) | README `71a5413f48c6` | SketchUp 数据交换候选，需要实测接收与回写范围 |
| [wzhoudargon/sketchup-design-studio](https://github.com/wzhoudargon/sketchup-design-studio) | README `4e5fc0fb9a27` · [SKILL.md](https://github.com/wzhoudargon/sketchup-design-studio/blob/main/SKILL.md) `154fa0d601dc` | 分步组织 SketchUp 构件并复核实例修改影响 |

检索词为 `architecture BIM SKILL.md`、`revit agent skills`、`sketchup skills`、`rhino grasshopper skills`、`blender skills agent`、`ezdxf skill`、`autocad skills`、`IFC skills BIM`、`architecture design floor plan mcp`、`BIM quality checks`、`architectural design skills CAD`、`Speckle connectors`。

## 下轮应依据试用证据决定的扩展

- 收集不同单位的匿名样张与输出 PDF，再增加布局视口、打印样式、标注碰撞和图签检查。模型空间检查目前无法替代实际试印。
- 分别收集幕墙节点、自由曲面、改造建筑与机电穿插的最小原生案例，再评估族参数、碰撞、构件身份和几何往返。OBJ 检查无法替代原生 BIM 核对。
- 需要专用连接器时先核查发布来源、许可证、版本、数据去向和撤回方式，单独试装，避免给所有测试者默认增加依赖。
