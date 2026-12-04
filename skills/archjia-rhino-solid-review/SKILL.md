---
name: archjia-rhino-solid-review
description: 检查 Rhino 建筑构件的 NURBS 或挤出实体是否有效、闭合、处于正确单位和公差，并区分实体与有意开放的单片。适用于异形檐口、阳台与幕墙节点深化及 3DM 交付前复核。
license: MIT
---

# Rhino 建筑构件样板与实体验收

运行 `runtime/python/python.exe -B scripts/discover.py status rhino`，读当前文档身份与长度单位，再用 `search "rhino geometry"`、`describe` 查工具实际能读取和写入的类型。图层或组中可能混有曲线、实体、块实例，先选定本轮样板对象与预期类型。

1. 用截面与导轨控制檐口。截面把水平顶面、圆弧底面和墙端收口分开，重复段保留标准截面，异形端部单独存为块定义。平面弧形阳台先在曲线级别检验相邻段端点和接线方向，再挤出板、构造玻璃与滴水边缘。先验一个转角和一个直段，再阵列。
2. 记录文档绝对公差与单位。构件尺寸转换成文档单位后再创建。若接缝大于约定公差，先定位脱开的端点/边界；对样板截面重建或修剪，保留可修改的截面与导轨。不要放宽全项目公差掩盖未闭合接缝。
3. 只对指定 GUID 的 Brep/Extrusion 做严格实体检查。须是闭实体的构件标记 `--closed`。单片幕墙面可保留开边；块实例应识别并选取目标定义几何，复核实例变换与阵列数量。检查有效性、闭合、三向包围盒及单位；另行检查接口缝隙、截面偏差和实体间碰撞。
4. 当前文档在 Rhino 8 CPython 与 RhinoCommon 内可调用下方脚本的 `audit_active(doc, ids, closed=True)`，传入已核对的 RhinoDoc 和 GUID 字符串列表。原桥的脚本审核、SHA 与目标文档约束继续适用。这个函数只读取对象；用户模型和公差均不会被修改。旧版 IronPython 环境请使用已有原生读回工具或对另存文件执行下方检查。
5. 已有独立 Python 环境且安装了 McNeel 的 rhino3dm 时，可离线检查保存的文件。示例调用如下，替换路径及 GUID。退出 0 表示所选构件通过，1 表示缺陷或缺失对象，2 表示环境/输入错误。将返回的 GUID、单位、模型公差、尺寸与平立剖相对照，注意包围盒为世界坐标轴对齐尺寸。

```text
python skills/archjia-rhino-solid-review/scripts/solid_review.py "方案副本.3dm" --object "构件GUID" --closed
```

离线路径读取已保存的 3DM；原生窗口中的未保存改动仅通过当前会话检查。rhino3dm 为可选依赖。实现参考 [McNeel Brep 测试](https://github.com/mcneel/rhino3dm/blob/e036ec9281dc25a17affad3e9321ba40835ac196/tests/python/test_Brep.py)。保留[许可证](LICENSE)。
