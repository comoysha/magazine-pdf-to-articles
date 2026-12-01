# 02 — 低清视觉预检与三级成本梯度路由

## 一、三级成本梯度：把算力花在刀刃上

面对形态迥异的杂志 PDF（纯数字排版、混排扫描件、艺术字体/首字下沉密布的刊物），单一提取策略要么太慢、要么丢字。系统按**成本递增**拆成三级路线：

| 层级 | 实现路线 | 典型单本耗时 | 适用场景 | 核心取舍与防御 |
|---|---|---|---|---|
| **Tier 1** | `text_anchor`（PyMuPDF 文字层） | **秒级（~1000× 提速）** | 具备干净嵌入式字体的数字期刊 | 字符 100% 保真；自动回填 Drop-Cap、还原连字符、分离并排报头；遇到位移密码字体或边界不可靠刊物主动让位 |
| **Tier 2** | `mineru`（轻量 pipeline OCR） | 分钟级 | 常规扫描件或文字层缺失/错乱 PDF | 显存占用低（~1GB）；严格限制 `<=16 页/块` 顺序跑防 16GB OOM；显式捕捉“退出码 0 却无产物”的表格静默崩溃 |
| **Tier 3** | `vlm_ocr`（逐页 VLM 版面识别） | 数十分钟级 | 存在大量 Drop-Cap 导致轻量 OCR 静默吞首行的刊物 | 整页视觉理解不丢首行；必须与低清预检联动，跳过广告并短路高密插画页 |

### 自动预检（Route Probe）+ 经验固化

在 [route.py](../src/magazine_pdf_to_articles/preflight/route.py) 中，默认 `route_policy: auto` 只抽样读取前部与均匀分布页面的文字层字符量、可打印比例、大字号标题候选与整页覆盖图占比（**不跑 OCR、不解码位图**），给出 `pass / fail / ambiguous` 判定：

- `pass` → 走 Tier 1 `text_anchor`；
- `fail` 或 `ambiguous`（宁保守不误判）→ 走 OCR；
- 对在生产中积累了长期确定性经验的特殊版式（例如文字层字号在特写页失效或艺术字误判为标题的刊物），允许在配置中显式声明 `route_policy: force_ocr`。**“默认自动分流 + 声明式经验覆写”兼顾了通用性与生产确定性。**

---

## 二、低清视觉预检（Low-Res VLM Preflight）：一鱼三吃

在重提取之前，用缩略图（`320px`、低质量 JPEG、每批 6 页）调用低成本视觉 LLM 执行 `page_classify`，将每页分入 8 个正交角色：

- `cover` / `illustration` / `puzzle` → **整页高 DPI 截图保留**，不送进文本 OCR；
- `advertisement` / `masthead` → **直接跳过**（不进 OCR 也不进正文流）；
- `toc` → 直接给出精准**目录页候选列表**，并与后续代码伪目录过滤结合；
- `article` / `other` → 正常进入后续提取。

### 关键安全边界：Fail-Open

预检省钱绝不能以丢失正文为代价。[page_classify.py](../src/magazine_pdf_to_articles/preflight/page_classify.py) 强制执行 **Fail-Open 契约**：

- 只要模型返回 `has_body_text=true`；
- 或置信度低于阈值（默认 `< 0.8`）；
- 或页面被批次遗漏 / 上游 API 超时异常；

该页的 `needs_ocr` 自动置为 `True`，强制回落完整提取或重型 OCR 通道。

---

## 三、来自真实生产环境的四类脏页防御

1. **商业广告页混入正文**
   - 商业杂志前部、篇间常插入整页甚至跨页广告。`page_classify` 识别为 `advertisement` 后从提取列表剔除，既避免广告词污染相邻文章结尾，也节省了 VLM/OCR 调用。
2. **密集财务表格导致轻量 OCR 静默崩溃**
   - 周刊中的证券行情表包含数千个紧密数字单元格，实测曾使轻量表格识别子模块在**进程返回退出码 0 的情况下未写出任何 `content_list.json`**。
   - **双层防御**：① `skip_pages` 按中立标记词与 `digit_ratio >= 0.30` 在进入 OCR 前整页丢弃数据表；② 针对表/公式易崩版式通过 `ocr.extra_args: ["-t", "false", "-f", "false"]` 关闭重表格解析；③ [ocr_mineru.py](../src/magazine_pdf_to_articles/extract/ocr_mineru.py) 在子进程退出 0 后强制检查产物存在性，缺失即抛异常拦截，绝不让空块流入下游。
3. **高文字密度漫画 / 填字游戏卡死 VLM OCR**
   - 文艺期刊的单格/多格漫画（`illustration`）或填字游戏（`puzzle`）既包含大量密集手写体小字，又不是连续正文。强行跑逐页 VLM OCR 极易耗尽 token 上限或触发超时。
   - 通过预检归类为 `IMAGE_PRESERVE_TYPES`，直接以 150 DPI 整页渲染为图片块写入合成 chunk，既完好保留读者需要的漫画图像，又把单页耗时从近百秒降到毫秒级。
4. **首字下沉（Drop-Cap）与并排报头（Masthead）丢失**
   - 在 Tier 1 文字层路线中，首字下沉大字母若不处理会与首段脱离或导致 OCR 吞首行，[textlayer.py](../src/magazine_pdf_to_articles/extract/textlayer.py) 通过几何邻近匹配将孤立巨型大写字母精准回填至后续小写首词（自动区分 `A/I` 独立词空格与 `M+odern` 词首连写）；同时对页眉带按顶部坐标 `y0` 抢救大字报头并按横向间隙聚类拆分左右并排的两篇专栏标题。
