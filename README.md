# magazine-pdf-to-articles

**把任意复杂排版的杂志 / 期刊 PDF（文字层或扫描件）自动拆解成一篇篇带图的干净 Markdown 文章**，附带结构化中间表示（IR）、目录-正文双向对拍硬校验、零依赖静态 HTML 预览页，以及一套在 **单台 16GB 主机 7×24 跑通 12 本中英期刊、100+ 期、1,800+ 篇文章与 40+ 次自动修复** 后沉淀下来的生产架构蓝图。

> **为什么普通 PDF 转 Markdown 工具在真实杂志面前会直接崩盘？**
> 论文解析器假设文档是“单篇文章 + 顺排图文”。真实商业杂志恰恰相反：封面插画、跨页商业广告、多栏交错排版、首字下沉（Drop-Cap）、密密麻麻的股票财务表、满屏文字的漫画/填字游戏、被广告插页推偏的印刷页码，以及目录只印专栏名而真标题藏在正文里的周报版式——**没有目录驱动、预检分流与硬校验闸门，任何提取工具都会“静默丢文、跨篇吞页、算力爆炸”。**

---

## 核心工程观点与四大能力支柱

### 1. 低清视觉预检：一鱼三吃（找目录 + 挡广告 + 保住高密图文）

- **痛点**：纯代码启发式定位目录容易被“致谢/广告索引/公司名录/电话地址数字”误导；若把整本扫描件直接送进重型 OCR，30% 以上的算力会浪费在商业广告、版权声明页，甚至在《纽约客》式的满图高密文字漫画/填字游戏上卡死超时。
- **解法**：在昂贵提取之前，先用极低分辨率缩略图（默认最长边 320px）+ 结构化输出视觉模型做一次 `page_classify`（8 类页面角色：`cover / toc / article / masthead / advertisement / illustration / puzzle / other`）。
  1. **目录定位**：直接捕获 `toc` 候选页（兼容跨页目录与带配图延续目录页）。
  2. **广告与报头剔除**：`advertisement` / `masthead` 跳过正文提取与 OCR，省算力且不污染文章。
  3. **高密插画保图短路**：`cover / illustration / puzzle` 直接以高 DPI 整页图片保留，绕过 OCR 文本识别防卡死与乱码幻觉。
- **非对称安全契约（Fail-Open）**：低分辨率看不清或接口异常时，宁可放行回退重提取，绝不静默丢掉任何正文页。
- 深入阅读：[低清预检与成本梯度路由](docs/02-preflight-and-cost-routing.md) ｜ 核心实现：[page_classify.py](src/magazine_pdf_to_articles/preflight/page_classify.py)

### 2. 三级成本梯度路由：能轻则轻，重模型只喂有效正文页

- **痛点**：全量用高精 VLM OCR 单页动辄数十秒到上百秒，在一台 16GB 设备上跑一本 100 页杂志要耗时数小时；但完全用轻量文字抽取遇到扫描版或首字下沉（Drop-Cap）又会直接丢首行。
- **解法**：`route_policy=auto` 在文件级只读文字层元数据进行无 OCR 采样预检，自动分流：
  - **Tier 1（默认零重依赖 / 毫秒级）**：`text_anchor` 基于 PyMuPDF `get_text("dict")` 直接产块，字符 100% 保真，内置分栏聚类、连字符还原、首字下沉回填与页眉报头（Masthead）拯救。**默认安装仅依赖 `pymupdf + pydantic + httpx + pyyaml + Pillow`，无需 GPU 或重型权重即可开箱使用。**
  - **Tier 2（可选轻量 OCR / 秒级）**：MinerU pipeline 分块顺序执行（`<= 16 页/块` 防 16GB OOM），并内置对密集财务表格“退出码 0 却静默无产物”的显式报错防御。
  - **Tier 3（可选重型 VLM OCR / 分钟级）**：本地或远端视觉模型逐页版面识别，专治轻量 OCR 对 Drop-Cap 静默吞首行的问题，与 `page_classify` 预检联动跳过非正文页。
- 深入阅读：[分级路由与真实防御策略](docs/02-preflight-and-cost-routing.md) ｜ 核心实现：[route.py](src/magazine_pdf_to_articles/preflight/route.py) · [textlayer.py](src/magazine_pdf_to_articles/extract/textlayer.py)

### 3. 目录驱动区间切分 + 双向对拍硬校验

- **痛点**：纯正文大标题切分一遇到“小节标题”、“广告标题”或“同页双短栏”就会劈碎或合并文章。
- **解法**：**先立靶子（`TocIR`），再落区间（`ArticleSet`），最后双向对拍（`ValidationReport`）**：
  - **前部众数定标 + 印刷页码居中**：只取前 15 个页码标签定标初始偏移，避开中段广告插页引起的分段漂移；切分主循环优先使用每页识别出的印刷页码定位搜索中心，再由漂移守卫（`drift=2`）拦截误匹配。
  - **具名策略注册表**：`title_lv1 → title_any → author → page_lv1` 按配置优先级匹配，主干代码**零刊名硬编码**；支持跨未列数据区远程重锚、同页双篇撞块自动重解、以及专栏名目录下的正文真标题提升（`promote_body_title`）。
  - **硬校验闸门**：对拍目录条目与实际切分结果，区分软告警（跨多页提示）与硬拦截（目录未落地、空文、多篇同起点块撞车、末篇吞页）。
- 深入阅读：[目录切分、锚点注册表与对拍硬闸](docs/03-toc-splitting-and-validation.md) ｜ 核心实现：[splitter.py](src/magazine_pdf_to_articles/split/splitter.py) · [checks.py](src/magazine_pdf_to_articles/validate/checks.py)

### 4. 真实杂志“灾难现场”与视觉防御图鉴（Battle-Tested Playbook）

下面是这套流水线在真实商业外刊中拦截并处理的典型难题现场：

#### ① 复杂目录定位与跨栏提取
很多期刊目录页**没有显式的 `Contents` 标题**、采用居中窄栏配作者名+页码交错，或与右侧电视预告/公司索引混排。代码打分定位 + 视觉 LLM Schema 强约束输出确保一条不漏、也不被伪目录带偏：

![真实期刊目录定位与抽取难点对照](docs/assets/01-toc-extraction.png)

#### ② 低清视觉预检：挡广告 + 保住高密插画与填字游戏
在进入昂贵 OCR 前，用 320px 低清缩略图做 8 类页面分型：`advertisement` 直接跳过，`illustration` 与 `puzzle` 走高 DPI 保图短路，避免 VLM 耗尽 token 卡死或输出破碎对话：

![低清视觉预检拦截广告与保图短路](docs/assets/02-preflight-ad-and-puzzle.png)

#### ③ 密集财务表防崩、报头锚点抢救与首字下沉（Drop-Cap）
证券行情表曾让轻量 OCR **退出码 0 却静默无产物**；周报目录只给专栏名（如 `STREETWISE`）而真标题在正文；巨型首字下沉 `W` 常导致轻量 OCR 吞掉首行：

![密集表格拦截与报头和首字下沉处理](docs/assets/03-table-and-dropcap.png)

| 真实故障现场 | 症状表现 | 本项目的确定性防御 |
|---|---|---|
| **插页商业广告污染正文** | 促销文案混进前一篇结尾或被拆成空文章 | 低清 `page_classify` 识别为 `advertisement` 后直接跳过 |
| **密集财务报表拖垮 OCR** | 证券报价表导致轻量 OCR **退出码 0 却无输出** | `skip_pages.digit_ratio` + 标记词预丢弃报价页 + `extra_args: ["-t","false","-f","false"]` + 空产物显式报错 |
| **高密文字插画/漫画卡死 VLM** | 单格/多格漫画文字密集导致 VLM OCR 超时或产出破碎对话 | 预检归类为 `illustration` / `puzzle`，高 DPI 整页保图短路绕过 OCR |
| **双栏并排报头撞块** | 同页左右两栏 `RETIREMENT \| MAILBAG` 被当成同一块导致前篇判空 | 页眉块按 `y0` 进入抢救分支并按横向间隙（`>12%` 页宽）聚类拆分 |
| **目录只有栏目名** | 目录只印 `TECH TRADER`，真标题只在正文里 | `promote_body_title: true` 从起始页提取首个非报头 `lv1` 标题拼入 H1 与文件名 |
| **主模型内容审核拒答** | 特定时政/新闻图触发 `finish_reason=content_filter` | `VisionLLMClient` 识别确定性拒答后自动切换 `LLM_FALLBACK_MODEL` 重做 |

---

## 端到端流水线架构

```mermaid
flowchart TD
    PDF["输入杂志 PDF"] --> Probe["Route Probe<br/>(文字层采样预检)"]
    Probe -->|"pass"| Tier1["Tier 1: Text-Layer<br/>(PyMuPDF 分栏/Drop-Cap/去连字符)"]
    Probe -->|"fail / force_ocr"| Preflight["Low-Res VLM Preflight<br/>(8类页面分型 · Fail-Open)"]
    Preflight -->|"ad / masthead"| Skip["跳过非正文页"]
    Preflight -->|"cover / illustration / puzzle"| KeepImg["高 DPI 整页保图短路"]
    Preflight -->|"article / toc"| Tier23["Tier 2/3: Pluggable OCR<br/>(MinerU 分块 / VLM OCR)"]

    Tier1 --> DocIR["DocumentIR (JSON)"]
    KeepImg --> DocIR
    Tier23 --> DocIR

    DocIR --> TocLoc["TOC 定位与提取<br/>(视觉 LLM / 启发式回退)"]
    TocLoc --> TocIR["TocIR (JSON)"]

    DocIR --> Split["偏移定标 + 锚点切分<br/>(防漂移/重锚/撞块重解)"]
    TocIR --> Split
    Split --> ArtSet["ArticleSet (JSON)"]

    DocIR --> Val["Hard Validation Gate<br/>(目录对拍/空篇/吞页拦截)"]
    TocIR --> Val
    ArtSet --> Val

    Val --> Render["渲染输出<br/>(NN_栏目 | 标题.md + assets/ + index.html)"]
```

---

## 30 秒快速开始（Zero-Config）

### 1. 安装（核心仅需轻量依赖）

```bash
git clone https://github.com/comoysha/magazine-pdf-to-articles.git
cd magazine-pdf-to-articles
python -m pip install -e ".[dev]"
```

### 2. 零 API Key 一键跑通内置多栏杂志 Demo

仓库自带一份完全原创的 10 页合成多栏杂志样本 [sample_magazine.pdf](examples/sample_magazine.pdf)（含封面、广告页、目录页、Drop-Cap 与连字符双栏正文、架构图、密集数字表格页、栏目标题+正文真标题提升、电话地址噪声页）：

```bash
magazine-pdf-to-articles demo -o ./demo_out
```

运行后在 `./demo_out/` 可直接查看：
- `01_Features | The Architecture of Reliability.md` 等 4 篇带相对路径图片的 Markdown 文章 + `assets/01/01.png` 等提取配图；
- `index.html`：双击即可在浏览器打开的**零依赖静态阅读与对拍检验预览页**；
- `_ir/`：全套可审查的中间契约（`route_probe.json`、`document_ir.json`、`toc_ir.json`、`articles.json`、`validation_report.json`）。

![静态 HTML 预览界面与目录对拍总览](docs/assets/04-html-preview.png)

### 3. 处理自己的杂志 PDF

**纯本地无密钥模式（适合结构清晰的文字层 PDF）：**

```bash
magazine-pdf-to-articles convert path/to/magazine.pdf -o ./out --no-llm
```

**开启低清视觉预检 + 视觉 LLM 目录抽取（兼容任意 OpenAI 协议多模态模型）：**

```bash
export LLM_API_KEY="your-api-key"
export LLM_BASE_URL="https://api.openai.com/v1"     # 可替换为任意 OpenAI 兼容网关
export LLM_MODEL="gpt-4o-mini"
export LLM_FALLBACK_MODEL="gpt-4o"                 # 可选：主模型触发审核拒答时自动切换

magazine-pdf-to-articles convert path/to/magazine.pdf -o ./out --profile magazine
```

### CLI 子命令速览

| 命令 | 用途 |
|---|---|
| `magazine-pdf-to-articles demo -o ./demo_out` | 零密钥运行内置 10 页多栏杂志完整流水线并生成 `index.html` |
| `magazine-pdf-to-articles convert <pdf> -o ./out` | 转换任意 PDF（支持 `--profile default\|magazine\|newspaper\|custom.yaml`、`--no-llm`、`--toc-json`、`--strict`） |
| `magazine-pdf-to-articles probe <pdf>` | 只跑文件级路线预检（输出将分流到 `text_anchor` 还是 `ocr` 及采样指标） |
| `magazine-pdf-to-articles validate <out_dir>` | 基于已有 `_ir/` 重新执行目录-正文双向硬校验 |

> 提供简短别名命令 `mag2articles`。

---

## 生产实践蓝图（16GB 单机生产与 Agentic 自愈沉淀）

本公开仓库提取了开源可用的核心引擎，同时在 `docs/` 中完整复盘了该架构在个人真实生产环境中持续运转（**12 份中英文期刊 · 100+ 期 · 1,800+ 篇文章 · 单台 16GB M2 主机 7×24 无人值守 · 40+ 次故障自动修复**）的关键工程取舍：

1. [01 — 架构设计、IR 契约与声明式配置](docs/01-architecture-and-ir.md)：为什么用 `DocumentIR / TocIR / ArticleSet` 隔离前后端、为什么严格禁止刊名分支。
2. [02 — 低清视觉预检与三级成本梯度路由](docs/02-preflight-and-cost-routing.md)：1000× 提速路径、8 类视觉预检、Fail-Open 边界与真实脏页防御手册。
3. [03 — 目录驱动切分、防漂移锚点与硬校验](docs/03-toc-splitting-and-validation.md)：偏移定标、跨区重锚、撞块重解以及“目录与正文对不上”的工程解法与未解边界。
4. [04 — 16GB 单机事件驱动生产蓝图](docs/04-production-blueprint-16gb.md)：为什么在 16GB 上放弃并发预算调度改用 `flock` 全局串行、轻量路线优先排空与多模型审核降级。
5. [05 — 生产级 Agentic 自愈闭环蓝图](docs/05-agentic-autorepair-blueprint.md)：巡检重跑 → 隔离 Worktree 修复 → 目录白名单与禁降校验护栏 → 独立只读审查 → SHA 钉死自动合并与看门狗监控。

---

## 目录结构

```text
magazine-pdf-to-articles/
├── src/magazine_pdf_to_articles/
│   ├── ir/            # DocumentIR / TocIR / ArticleSet 契约
│   ├── config/        # 声明式 Profile schema 与零配置加载器
│   ├── llm/           # OpenAI 兼容视觉客户端（含审核拒答降级）与内置 Prompt/Schema
│   ├── preflight/     # 文件级路线预检 + 低清 VLM 8 类页面分型
│   ├── extract/       # Tier 1 文字层提取 + Tier 2/3 OCR 插件接口
│   ├── toc/           # 目录定位（含电话/地址/伪目录降噪）+ LLM/启发式抽取
│   ├── split/         # 偏移定标 + 具名锚点注册表 + 撞块/跨区重解
│   ├── validate/      # 目录对拍与结构性异常硬闸
│   ├── render/        # 便携相对路径 Markdown 渲染 + 静态 index.html 预览
│   ├── pipeline.py    # 端到端编排函数
│   └── cli.py         # CLI 入口
├── profiles/          # default / magazine / newspaper 版式预设（无任何真实刊名）
├── examples/          # 10 页合成多栏测试杂志与生成脚本
├── tests/             # 单元测试 + 端到端回归测试
└── docs/              # 五篇架构决策与生产蓝图文档
```

## License

MIT
