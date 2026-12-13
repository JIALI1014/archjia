---
name: archjia-circulation-diagrams
description: Create editable WPS and PowerPoint circulation and adjacency diagrams from reviewed architectural routes, with matching Mermaid source. Use to show access, movement and separation of routes in a design review.
---

# 建筑流线与可编辑汇报图

先明确设计问题，例如「观众如何到达主展厅，布展人员如何运送展品，两条路线在哪里相交？」从同版平面图读出空间名称、楼层、出入口和连接关系。把未经图纸证实的路径写入待核问题。每页讲一个问题。

把 [参观与布展流线示例](example.json) 复制到项目任务目录，修改标题、图纸出处、节点及连线。每列表示一个阶段，同列按自上而下排列。最多五列、每列四个节点。把长名称缩成能在投影中读清的一行。跨层部分单独注明电梯或楼梯。消防疏散应另行审查。

在**完整包根目录**运行下面的命令，最后一个参数用新的项目输出目录。

```powershell
.\runtime\node\node.exe skills/archjia-circulation-diagrams/build.cjs skills/archjia-circulation-diagrams/example.json jobs/first-circulation
```

打开生成的 `diagram.pptx`，可单独编辑标题、空间名称、节点与箭头。将该页复制至 WPS 方案汇报，在放映视图核对路线顺序、交叉点和出处。相邻列间的连线用于表达通行逻辑。距离、轮椅通行宽度和疏散参数仍以平面及专业校核为准。`diagram.mmd` 保存相同的拓扑，可供支持 Mermaid 的文档使用。示例是教学数据，交付前换成当前项目图纸编号与修订号。
