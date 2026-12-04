# Local presentation specification

`scripts/presentation_workflow.py template --confirmed` creates a working nine-slide example and image assets. Start there rather than inventing a second schema. `plan` never writes; `build` refuses missing images and existing output directories.

```json
{
  "schema_version": "archjia-presentation/1",
  "project": "滨水社区中心方案",
  "author": "设计者",
  "audience": "方案评审",
  "duration_minutes": 10,
  "theme": "white-paper",
  "language": "zh-CN",
  "assets": [
    {
      "id": "south",
      "path": "images/south.png",
      "kind": "cad-elevation",
      "caption": "南立面 · 方案阶段",
      "source": "项目模型v3；经核验的正投影视图输出",
      "view": "south elevation",
      "scale_note": "屏幕截图，无纸面比例证明",
      "callouts": [{"label": "主要入口", "x": 0.45, "y": 0.76}]
    }
  ],
  "slides": [
    {
      "layout": "hero",
      "title": "南立面与入口层次",
      "assets": ["south"],
      "body": ["说明入口识别、遮阳与立面节奏。"],
      "notes": "先指出主入口，再说明设计依据与仍需验证的构造问题。"
    }
  ]
}
```

Themes: `black-gold`, `white-paper`. Local image paths are relative to the specification or absolute. HTTP URLs, parent traversal, linked paths, unsupported file types and excessive images are refused. PNG/JPEG dimensions and byte limits are checked. Text is editable, pictures remain contained in their source aspect ratio, and callouts use normalized image coordinates `0..1`.

| Layout | Intended use | Image capacity |
|---|---|---|
| `cover` | Project title, stage and one project view | 0–1 |
| `statement` | Brief, site conditions, supported design rationale | 0 |
| `hero` | Key space, elevation or render with short explanation | 0–1 |
| `compare` | Controlled alternatives or source/result pair | 0–2 |
| `process` | Same-view ordered development | 0–3 |
| `drawings` | Coordinated plan/section/elevation | 0–3 |
| `metrics` | Editable native table with units and source | 0 |
| `closing` | Design response, decision and next actions | 0–1 |

Each slide has `layout`, `title`, optional `subtitle`, `body` (up to six short paragraphs), `assets` (image IDs), `labels`, `stage`, and `notes`. `metrics` adds a rectangular `table` of up to eight rows and four columns including header. Text limits reject excessive content; the renderer also refuses estimated text/table overflow rather than shrinking body text. Split crowded slides.

Asset kinds: `site`, `concept`, `cad-plan`, `cad-elevation`, `cad-section`, `model`, `render`, `analysis`, `photo`, `diagram`. Source and caption are required. A view direction or scale note records a supplied claim; it does not independently verify it.

Outputs: `presentation.pptx`, `speaker-notes.txt`, `sources.json`, `spec.json`, `receipt.json`, `preview.html` and exact `media` copies. `render-input.json` is a local generation record. The companion HTML is a content review, not the PPTX render. The receipt keeps PowerPoint rendering false unless a separate real-renderer QA provides its own evidence. The CLI exits 0 for success, 2 for missing dependencies/assets and 1 for program/argument failure.
