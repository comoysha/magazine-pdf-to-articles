# 01 — 架构设计、统一 IR 契约与声明式配置

## 为什么必须用统一 IR 切断前后端耦合？

早期的杂志转换脚本往往把“PDF 解析”和“切文章写 Markdown”混在同一个大循环里：文字层 PDF 写一套切分器，MinerU OCR JSON 写另一套切分器，换一个新的 VLM OCR 后端又要重写一遍。结果是修好了一本期刊的页眉去噪，另外两条路线完全享受不到。

`magazine-pdf-to-articles` 用**三个严格落盘的中间表示（IR）**把流水线硬切为四个可独立替换、可审计的阶段：

```text
PDF ──► [Frontend Extract] ──► DocumentIR ──┐
                                            ├──► [Split & Calibrate] ──► ArticleSet ──► [Validate & Render]
PDF ──► [TOC Locate/Extract] ──► TocIR ─────┘
```

### 三份契约各自解决什么问题

1. **`DocumentIR`**（[document.py](../src/magazine_pdf_to_articles/ir/document.py)）：
   - 无论上游是 PyMuPDF 文字层（`producer="text_layer"`）、分块 MinerU（`producer="mineru"`）还是逐页 VLM OCR（`producer="vlm_ocr"`），都必须归一化成同一条按阅读序排列的 `blocks` 流（`text | heading | image | aside`）和 `page_labels` 列表（PDF 物理页索引 `gpage` ↔ 印刷页码 `printed`）。
   - 版面家具（页眉/页脚）在前端消化，只把可信印刷页码提取进 `page_labels`；`aside` 保留用于渲染但不允许充当文章起点锚点，防止杂志把文内展示语或侧栏引用误当成新文章开头。
2. **`TocIR`**（[toc.py](../src/magazine_pdf_to_articles/ir/toc.py)）：
   - 显式保存 `toc_gpages`（支持跨多页目录）与有序 `entries(ppage, column, title, author)`。
   - **设计决策（ADR-01）**：为什么放弃纯规则解析目录、也不用“OCR 后再用标题像素二次裁剪”？
     - 纯代码正则解析商业杂志目录会静默漏篇（例如视觉排版不规则的短栏或封面故事）；
     - 曾原型验证过“先识别目录再拿着标题回原 PDF 做像素坐标二次定位”的方案，实测在 22 篇文章里丢了 7 篇正文。
     - **最终定案**：目录页用代码定位 + 视觉 LLM 抽取结构化 `TocIR`；文字层与 OCR 前端都统一输出等价 `DocumentIR`，后段切分、校验、渲染一字不改全量复用。
3. **`ArticleSet`**（[articles.py](../src/magazine_pdf_to_articles/ir/articles.py)）：
   - 记录每篇文章的目录原始标题 `title`、从正文提升的真实标题 `body_title`、区间 `[start_block, end_block)`、`anchor_method` 与 `warnings`。
   - **关键不变量**：`body_title` 永远不覆盖 `title`——因为 `validate` 必须拿 `title` 与 `TocIR` 逐条对拍，覆盖会导致校验基准漂移。

---

## 零刊名分支铁律：差异的三层消化方式

随着接入期刊从 1 本增加到 12 本（涵盖中文财经周刊、英文财经报纸型周报、美式长文月刊、多栏科技评论、文艺刊物），最容易把主干代码写烂的就是 `if magazine == "..."`。

本架构定下硬约束——**主干代码里 grep 不到任何具体刊名**，所有版式差异由三层机制消化：

1. **第一层：严格校验的声明式 Profile（`extra="forbid"`）**
   - [models.py](../src/magazine_pdf_to_articles/config/models.py) 对所有字段开启 Pydantic `ConfigDict(extra="forbid")`，任何拼写错误的 YAML 配置在加载阶段直接报错，绝不静默回退默认值。
   - 例如密集行情表的过滤完全表达为中立条件 `skip_pages.markers` + `skip_pages.digit_ratio >= 0.30`，两条提取路线共享读取。
2. **第二层：具名策略注册表**
   - 锚点匹配策略（`title_lv1`、`author`、`title_any`、`page_lv1`）注册在 [anchors.py](../src/magazine_pdf_to_articles/split/anchors.py) 中，不同版式只需在 YAML 的 `split.anchors_priority` 里声明顺序（例如报纸专栏把 `author` 提到 `title_any` 之前），新增行为只做加法注册。
3. **第三层：通用预设 + 零配置默认**
   - 工具内置 `default`、`magazine`、`newspaper` 三个按版式分类的预设，不给配置文件也能直接转换常见排版。

---

## 便携输出设计

生产实践中最容易忽略的细节是资源路径：早期版本在 Markdown 里写入绝对图片路径导致迁移目录或跨设备打开即碎图。新设计强制在 `render_markdown` 中输出相对路径 `![01](assets/01/01.png)`，并将全量文章文本与校验报告内联生成零依赖 `index.html`，双击文件即可在本地离线审阅。
