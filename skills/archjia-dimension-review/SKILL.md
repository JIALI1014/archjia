---
name: archjia-dimension-review
description: 按楼层、构件编号和测量项，离线复核 CAD 与 SketchUp、Rhino 或其他软件导出的关键尺寸。用于检查单位、缺测、超差和过期证据。
license: Apache-2.0
---

# 跨软件关键尺寸复核

以 CAD 为比较基准，先确定修订号、必测清单和项目约定的毫米容差。为每个软件独立导出当版证据，从实际对象或文件读取测量值。member_id 使用稳定的项目构件编号，floor 区分同编号的不同楼层。dimension 表达同一测量口径，如洞口净宽、轴线间距。测量基点应一致。CAD 标注的手工覆盖文字不能代替几何读数。

在本地证据目录保存 JSON 清单，示例结构如下。将两个摘要占位值替换为对应导出文件的完整 SHA-256，数值和容差按实际项目填写。

~~~json
{
  "schema_version": "archjia-dimension-review/1",
  "revision": "R02",
  "required_hosts": ["CAD", "SU"],
  "tolerance_mm": 1,
  "checks": [{"member_id": "W01", "floor": "3F", "dimension": "洞口净宽", "target_mm": 1270}],
  "sources": [
    {"host": "CAD", "revision": "R02", "path": "cad.json", "sha256": "CAD文件摘要", "unit": "mm"},
    {"host": "SU", "revision": "R02", "path": "su.json", "sha256": "SU文件摘要", "unit": "in"}
  ]
}
~~~

推荐采用独立 JSON 观测表。清单中省略 measurements 时，检查器从经过 SHA-256 校验的同一份文件字节读取数值，报告中 mode 为 verified_json。观测表采用 UTF-8，每份至多 8 MiB。根对象只含下列四个字段，host、revision、unit 必须与该来源记录逐字相同，各级键名不得重复。

cad.json

~~~json
{"host":"CAD","revision":"R02","unit":"mm","measurements":[{"member_id":"W01","floor":"3F","dimension":"洞口净宽","value":1270}]}
~~~

su.json

~~~json
{"host":"SU","revision":"R02","unit":"in","measurements":[{"member_id":"W01","floor":"3F","dimension":"洞口净宽","value":50}]}
~~~

保留手工录入方式。直接在清单的某个来源中填入 measurements 时，该项采用 inline 模式，按填报值计算。此时摘要只核对对应来源文件，文件中的数值不参与计算。

required_hosts 首项为 CAD，其后列本次需参与的软件。每个软件各有一份来源，放在清单目录或其子目录，避免共享路径和链接。unit 可用 mm、m、in，value 保留原单位。每项可设置单独的 tolerance_mm。提供 target_mm 时，所有软件还要分别与设计目标比较。容差边界值计为通过。

调用 archjia_dimension_review({"manifest_path":"清单的绝对路径"})。也可从解压根目录运行以下命令。

~~~powershell
.\runtime\python\python.exe -B .\scripts\delivery_review.py "D:\项目\复核\dimensions.json"
~~~

先处理 blocks 和 corrective_actions 中的缺失、过期来源，再按 comparisons 核对差值。差值方向为观测值减 CAD 或目标值，单位为毫米。修正前确认主设计值及原文档，改后重新导出、测量和登记摘要。

检查器不会自动从 DWG、SKP、3DM 或 CSV 提取数值，也不会连接或修改宿主。文件摘要不能证明采集过程。报告仅涵盖已列测量项。原生几何、坐标、图纸排版与法规符合性需单独复核。
