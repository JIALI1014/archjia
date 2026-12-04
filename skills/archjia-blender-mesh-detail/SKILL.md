---
name: archjia-blender-mesh-detail
description: 为 Blender 建筑模型设计可复用的门窗、栏板、饰面接缝与倒角；用实际求值网格检查零面积面、边界和法向连续性。适用于构件深化及多视图交付。
license: MIT
---

# 建筑构件深化与网格检查

先从包根运行 `runtime/python/python.exe -B scripts/discover.py status blender`。读取当前文档、Blender 版本、场景长度单位和已选对象。当前窗口建模走原 ArchJIA 原生工具。命令行检查已保存副本时可使用本技能的独立文件检查。

1. 从 CAD 或任务书取得一个主模数与一处控制截面。由外至内建立主轮廓、框料截面、洞口退深、压顶及显缝。先验证一个窗跨或一段阳台轮廓与门槛标高，再实例化重复单元。角部、收头和跨度变化单独命名。
2. 将切口布尔运算放在可见边缘倒角之前。倒角宽度用模型单位表达并约束在最薄实体厚度内。低掠射角检查饰面接缝、倒角亮边和斜面阴影。预留布尔切刀或未应用修改器供下次回改；静帧资产使用实例，共享材质和原始网格。
3. 从平视、四分之三与一个剖切近景，核对玻璃是否插进框料、梁端是否越过外墙、楼板与阳台拼缝是否重叠。以实际宽度和离建筑最近的交付镜头决定细分，不为小于输出像素的划缝创建大量实体。
4. 对最终修改器求值结果做拓扑检查。墙、梁、框料需要闭实体时加 `--closed`；幕墙单片、分析面及碰撞代理按构件意图单独检查。对负行列式的镜像实例检查法向与材质正反面。实体的整体内翻、自相交、构件间硬碰撞仍需独立检查。

从包根执行以下命令。`blender` 使用本机实际可执行文件路径。已打开且尚未保存的修改只能在绑定当前场景的原生流程内读取。

```text
blender --background --factory-startup --disable-autoexec "方案副本.blend" --python-exit-code 2 --python "skills/archjia-blender-mesh-detail/scripts/mesh_review.py" -- --object "窗框-样板" --closed
```

命令打印包含对象名、修改器、面数与缺陷计数的 JSON。缺少目标、无网格及不符合要求的网格均返回非零。按对象名逐次检查，避免把未选中的用户对象纳入修整。记录源文档、计数及修复前后两张同机位视图。

建筑深化流程改编自 [archviz](https://github.com/arjun988/blender-skills/blob/904f095d8f36a6e72adaebb08d07f884a074743d/.claude/skills/archviz/SKILL.md) 与 [hard-surface](https://github.com/arjun988/blender-skills/blob/904f095d8f36a6e72adaebb08d07f884a074743d/.claude/skills/hard-surface/SKILL.md)。保留[许可证](LICENSE)。
