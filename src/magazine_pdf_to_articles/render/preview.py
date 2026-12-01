"""Zero-dependency static HTML preview generator (`index.html`)."""

from __future__ import annotations

import json
from pathlib import Path

from magazine_pdf_to_articles.ir.toc import TocIR
from magazine_pdf_to_articles.preflight.route import RouteProbe
from magazine_pdf_to_articles.validate.checks import ValidationReport

_HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>magazine-pdf-to-articles — Preview</title>
  <style>
    :root {
      --bg: #f6f5f1;
      --panel: #ffffff;
      --border: #e3dfd6;
      --text: #1c1b18;
      --muted: #66615a;
      --accent: #1d4ed8;
      --ok-bg: #ecfdf5;
      --ok-fg: #065f46;
      --warn-bg: #fffbeb;
      --warn-fg: #92400e;
      --err-bg: #fef2f2;
      --err-fg: #991b1b;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      display: grid;
      grid-template-columns: 320px 1fr;
      height: 100vh;
    }
    aside {
      border-right: 1px solid var(--border);
      background: var(--panel);
      overflow-y: auto;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .brand {
      font-size: 13px;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--muted);
    }
    .status-pill {
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 600;
    }
    .status-ok { background: var(--ok-bg); color: var(--ok-fg); }
    .status-err { background: var(--err-bg); color: var(--err-fg); }
    .nav-item {
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 10px 12px;
      cursor: pointer;
      background: #fff;
      text-align: left;
      transition: border-color 0.15s, background 0.15s;
    }
    .nav-item:hover { border-color: var(--accent); }
    .nav-item.active {
      border-color: var(--accent);
      background: #eff6ff;
    }
    .nav-meta {
      font-size: 11px;
      color: var(--muted);
      margin-bottom: 4px;
      display: flex;
      justify-content: space-between;
      gap: 6px;
    }
    .nav-title {
      font-size: 14px;
      font-weight: 600;
      line-height: 1.35;
    }
    main {
      overflow-y: auto;
      padding: 32px 44px;
    }
    .card {
      max-width: 820px;
      margin: 0 auto;
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 36px 42px;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.03);
    }
    .article-body h1 { margin-top: 0; font-size: 28px; line-height: 1.25; }
    .article-body h2 { margin-top: 28px; font-size: 20px; }
    .article-body p { line-height: 1.72; font-size: 16px; margin: 14px 0; }
    .article-body img {
      max-width: 100%;
      border-radius: 8px;
      border: 1px solid var(--border);
      margin: 12px 0;
      display: block;
    }
    .kv-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 12px;
      margin: 16px 0 24px;
    }
    .kv {
      background: var(--bg);
      border-radius: 10px;
      padding: 12px 14px;
    }
    .kv .k { font-size: 12px; color: var(--muted); }
    .kv .v { font-size: 20px; font-weight: 700; margin-top: 4px; }
    .banner {
      padding: 10px 14px;
      border-radius: 8px;
      margin: 8px 0;
      font-size: 13px;
    }
    .banner.warn { background: var(--warn-bg); color: var(--warn-fg); }
    .banner.err { background: var(--err-bg); color: var(--err-fg); }
    table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 12px; }
    th, td { border-bottom: 1px solid var(--border); padding: 8px 10px; text-align: left; }
    th { color: var(--muted); font-weight: 600; }
    @media (max-width: 820px) {
      body { grid-template-columns: 1fr; height: auto; }
      aside { border-right: none; border-bottom: 1px solid var(--border); }
      main { padding: 16px; }
      .card { padding: 20px; }
    }
  </style>
</head>
<body>
  <aside>
    <div class="brand">magazine-pdf-to-articles</div>
    <div id="status-badge"></div>
    <button class="nav-item active" data-view="overview" id="nav-overview">
      <div class="nav-meta"><span>PIPELINE &amp; VALIDATION</span></div>
      <div class="nav-title">Overview &amp; TOC Reconciliation</div>
    </button>
    <div id="article-list"></div>
  </aside>
  <main>
    <div class="card" id="content"></div>
  </main>
  <script id="preview-data" type="application/json">__PREVIEW_JSON__</script>
  <script>
    const DATA = JSON.parse(document.getElementById("preview-data").textContent);

    function esc(s) {
      return String(s ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function renderInline(text) {
      let s = esc(text);
      s = s.replace(/\\*([^*]+)\\*/g, "<em>$1</em>");
      return s;
    }

    function renderMarkdown(md) {
      const blocks = String(md || "").split(/\\n\\n+/);
      return blocks.map((raw) => {
        const block = raw.trim();
        if (!block) return "";
        if (block.startsWith("# ")) return "<h1>" + renderInline(block.slice(2)) + "</h1>";
        if (block.startsWith("## ")) return "<h2>" + renderInline(block.slice(3)) + "</h2>";
        const img = block.match(/^!\\[([^\\]]*)\\]\\(([^)]+)\\)$/);
        if (img) return `<img src="${esc(img[2])}" alt="${esc(img[1])}" />`;
        const lines = block.split("\\n").map((ln) => renderInline(ln.replace(/  $/, ""))).join("<br/>");
        return `<p>${lines}</p>`;
      }).join("\\n");
    }

    const badge = document.getElementById("status-badge");
    badge.innerHTML = DATA.validation.ok
      ? '<span class="status-pill status-ok">Validation Passed</span>'
      : '<span class="status-pill status-err">Validation Failed</span>';

    const listEl = document.getElementById("article-list");
    DATA.articles.forEach((a, idx) => {
      const btn = document.createElement("button");
      btn.className = "nav-item";
      btn.dataset.idx = String(idx);
      btn.innerHTML = `
        <div class="nav-meta">
          <span>#${String(a.seq).padStart(2, "0")} · ${esc(a.column || "Article")}</span>
          <span>p.${esc(a.ppage ?? "-")} (PDF ${a.start_gpage + 1}-${a.end_gpage + 1})</span>
        </div>
        <div class="nav-title">${esc(a.title)}</div>
      `;
      btn.addEventListener("click", () => showArticle(idx, btn));
      listEl.appendChild(btn);
    });

    function clearActive() {
      document.querySelectorAll(".nav-item").forEach((el) => el.classList.remove("active"));
    }

    function showOverview() {
      clearActive();
      document.getElementById("nav-overview").classList.add("active");
      const v = DATA.validation;
      const r = DATA.route_probe;
      const errs = (v.errors || []).map((e) => `<div class="banner err">${esc(e)}</div>`).join("");
      const warns = (v.warnings || []).map((w) => `<div class="banner warn">${esc(w)}</div>`).join("");
      const rows = (DATA.articles || []).map((a) => `
        <tr>
          <td>#${String(a.seq).padStart(2, "0")}</td>
          <td>${esc(a.column)}</td>
          <td>${esc(a.title)}</td>
          <td>${esc(a.ppage ?? "-")}</td>
          <td>${a.start_gpage + 1}–${a.end_gpage + 1}</td>
          <td><code>${esc(a.anchor_method)}</code></td>
          <td>${a.image_count}</td>
        </tr>
      `).join("");

      document.getElementById("content").innerHTML = `
        <div class="article-body">
          <h1>Pipeline &amp; Validation Overview</h1>
          <div class="kv-grid">
            <div class="kv"><div class="k">Effective Route</div><div class="v">${esc(r.effective_route)}</div></div>
            <div class="kv"><div class="k">TOC Entries</div><div class="v">${DATA.toc.entries.length}</div></div>
            <div class="kv"><div class="k">Split Articles</div><div class="v">${DATA.articles.length}</div></div>
            <div class="kv"><div class="k">Errors / Warnings</div><div class="v">${v.errors.length} / ${v.warnings.length}</div></div>
          </div>
          <p><strong>Route decision:</strong> ${esc(r.decision)} — ${esc(r.reason)}<br/>
          <strong>TOC source:</strong> <code>${esc(DATA.toc.extractor)}</code> (PDF page(s): ${DATA.toc.toc_gpages.map((p) => p + 1).join(", ") || "none"})</p>
          ${errs}${warns}
          <h2>Articles Mapped from TOC</h2>
          <table>
            <thead><tr><th>#</th><th>Column</th><th>Title</th><th>Printed p.</th><th>PDF Pages</th><th>Anchor</th><th>Images</th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      `;
    }

    function showArticle(idx, btn) {
      clearActive();
      btn.classList.add("active");
      const a = DATA.articles[idx];
      const warns = (a.warnings || []).map((w) => `<div class="banner warn">${esc(w)}</div>`).join("");
      document.getElementById("content").innerHTML = `
        <div class="nav-meta" style="margin-bottom: 14px;">
          <span>File: <code>${esc(a.filename)}</code> · Anchor: <code>${esc(a.anchor_method)}</code></span>
          <span>Printed p.${esc(a.ppage ?? "-")} · PDF p.${a.start_gpage + 1}–${a.end_gpage + 1}</span>
        </div>
        ${warns}
        <div class="article-body">${renderMarkdown(a.markdown)}</div>
      `;
    }

    document.getElementById("nav-overview").addEventListener("click", showOverview);
    showOverview();
  </script>
</body>
</html>
"""


def render_preview_html(
    out_dir: Path,
    articles_meta: list[dict],
    validation_report: ValidationReport,
    route_probe: RouteProbe,
    toc_ir: TocIR,
) -> Path:
    """Generate a self-contained static HTML viewer (`index.html`) for rendered articles."""
    payload = {
        "articles": articles_meta,
        "validation": validation_report.model_dump(),
        "route_probe": route_probe.model_dump(),
        "toc": toc_ir.model_dump(),
    }
    raw_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = _HTML_TEMPLATE.replace("__PREVIEW_JSON__", raw_json)
    out_path = out_dir / "index.html"
    out_path.write_text(html, encoding="utf-8")
    return out_path
