---
name: archjia-openbim-issues
description: Review IFC coordination issues by real element GUID and compare successive project exports. Use for duplicate IDs, missing placements or spatial relationships, source ID mapping and revision follow-up.
license: Apache-2.0
---

# 构件问题定位与复查

从当前模型的实际 IFC 导出开始。先调用已有 `archjia_ifc_validate`，按项目 IDS 检查适用的信息要求，再用 `archjia_ifc_issue_review` 生成本次问题清单。

提供实际 ifc_path 与 revision。想追踪一组重要构件时传入 required_guids。已约定自有映射配置时，用 require_mapping 检查 Pset_ArchJIA.SourceId 与 Revision；普通 IFC 仍可先检查单位、GUID、放置和空间关系。

问题清单带稳定问题 ID、实际 GUID、STEP 记录号、源文件散列和修订号。回到 Revit、Blender/Bonsai 或其他 IFC 查看器中选择相同 GUID/元素，检查它的类型、宿主、楼层和位置。修改应在选定的主模型完成，重导出新修订后复查。

把前次报告路径传入 previous_report_path，比较新出现、持续存在和本次未再观察到的问题。需要保留的构件继续放在 required_guids 中，避免把构件意外删除当成修复。复查报告中的“未再观察到”交由实际模型审阅确认，再在项目问题表中关闭。

IFC 放置原点按项目单位转换为毫米，地理坐标/MapConversion 另行处理。模型穿插、消防、结构和施工深度按各自专业检查。与 BCF 协作时，采用项目选择的实际 BCF 工具和版本，关联本清单的 GUID、视点与状态。
