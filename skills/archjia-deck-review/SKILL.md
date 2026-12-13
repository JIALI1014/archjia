---
name: archjia-deck-review
description: 当用户要求核对 WPS 或 PowerPoint 建筑汇报中的效果图数量、指定空间、插入页码或转码来源时，离线检查已保存的 PPTX 与核准原图。
---

# 汇报效果图与页码核对

从交付要求提取最低不同原图数、必需空间和指定页码。按[交付复核说明](../../docs/delivery-review.md)登记同版汇报及原图。在本地清单目录内使用相对路径，避开网络盘和链接。下例仅要求第 8 页有一张大堂图，实际使用时按任务修改目标并填入核准文件的 64 位 SHA-256。

~~~json
{
  "schema_version": "archjia-deck-review/1",
  "revision": "R02",
  "deck": {"path": "report.pptx", "sha256": "汇报摘要"},
  "min_renders": 1,
  "required_spaces": ["大堂"],
  "renders": [
    {"id": "L01", "space": "大堂", "path": "images/lobby.jpg", "sha256": "原图摘要", "slides": [8]}
  ]
}
~~~

有总页数要求时加顶层 `expected_slide_count`。页码从 1 开始，按编辑器顺序含隐藏页计号。要求某幅图必须在指定页出现时填写 `slides`，未指定的缺图可能仅产生提醒。PPTX 最大 256 MiB、解压后最大 512 MiB、最多 1000 页。最多登记 500 幅 PNG 或 JPEG，单图最大 64 MiB。

调用 `archjia_deck_review({"manifest_path":"D:/项目/复核/deck.json"})`，传入 JSON 绝对路径。也可从解压根目录运行。第一条用于盘点页码与媒体摘要，第二条按清单核对。

~~~powershell
.\runtime\python\python.exe -B .\scripts\delivery_review.py "D:\项目\复核\report.pptx"
.\runtime\python\python.exe -B .\scripts\delivery_review.py "D:\项目\复核\deck.json"
~~~

1. 查看 `blocks` 和 `warnings`，先处理版本错误、原图缺失与指定页漏图。按 `matches` 报告页码，按 `distinct_renders` 和 `unmet_spaces` 报告去重张数和缺少空间。同一原图重复插入只计一次。隐藏页、外链、母版和视频封面不计作可见页直接插图。
2. WPS 重新编码时，结合 `media` 找到对应页的内嵌图片。由复核人逐图对照原图，确认后才在该图的 `reviewed_media` 数组登记内嵌图片的 `sha256` 和真实 `reviewer`，保留原图摘要并重查。分开报告 `exact_slides` 与 `reviewed_slides`，不得凭文件名或相似度代签。
3. `INVENTORY_ONLY` 只表示盘点。仅当 `passed` 为真时报告已满足清单所列图片条件。空间由清单标注，工具不会辨认画面。漏图交给[汇报插版](../archjia-ppt-delivery/SKILL.md)处理。另在目标软件中放映，核实实际可见性、裁剪、遮挡和动画，未实测项写明待验。
