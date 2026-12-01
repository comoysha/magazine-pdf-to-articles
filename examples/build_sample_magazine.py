"""Generate a clean, 100% original 10-page multi-column sample magazine PDF.

Run directly:
    python examples/build_sample_magazine.py
"""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw

PAGE_W, PAGE_H = 612.0, 792.0


def _make_cover_art() -> bytes:
    img = Image.new("RGB", (640, 420), (18, 28, 48))
    draw = ImageDraw.Draw(img)
    colors = [(59, 130, 246), (16, 185, 129), (245, 158, 11), (239, 68, 68)]
    for i, color in enumerate(colors):
        x0 = 40 + i * 140
        draw.rounded_rectangle([x0, 60 + i * 18, x0 + 110, 340 - i * 12], radius=18, fill=color)
    draw.ellipse([210, 120, 430, 300], outline=(248, 250, 252), width=6)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_architecture_diagram() -> bytes:
    img = Image.new("RGB", (680, 280), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    boxes = [
        (30, 90, 160, 190, (219, 234, 254), (30, 64, 175), "PDF"),
        (195, 90, 345, 190, (209, 250, 229), (6, 95, 70), "PREFLIGHT"),
        (380, 90, 515, 190, (254, 243, 199), (146, 64, 14), "IR + TOC"),
        (550, 90, 650, 190, (237, 233, 254), (91, 33, 182), "MD"),
    ]
    for x0, y0, x1, y1, fill, stroke, label in boxes:
        draw.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=fill, outline=stroke, width=3)
        draw.text((x0 + 18, y0 + 42), label, fill=stroke)
    for ax in (162, 347, 517):
        draw.line([(ax, 140), (ax + 30, 140)], fill=(71, 85, 105), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_bar_chart() -> bytes:
    img = Image.new("RGB", (600, 320), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.line([(60, 260), (560, 260)], fill=(51, 65, 85), width=3)
    draw.line([(60, 40), (60, 260)], fill=(51, 65, 85), width=3)
    bars = [
        (110, 190, (59, 130, 246)),
        (220, 120, (16, 185, 129)),
        (330, 70, (245, 158, 11)),
        (440, 150, (99, 102, 241)),
    ]
    for x, top, col in bars:
        draw.rectangle([x, top, x + 64, 258], fill=col)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_preflight_chart() -> bytes:
    img = Image.new("RGB", (560, 240), (241, 245, 249))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([30, 40, 240, 200], radius=14, fill=(224, 242, 254), outline=(2, 132, 199), width=3)
    draw.rounded_rectangle([320, 40, 530, 200], radius=14, fill=(220, 252, 231), outline=(22, 163, 74), width=3)
    draw.line([(245, 120), (315, 120)], fill=(30, 41, 59), width=4)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _insert_header(page: fitz.Page, masthead: str | None, printed_page: int) -> None:
    if masthead:
        page.insert_text((48, 32), masthead, fontname="helv", fontsize=17, color=(0.1, 0.1, 0.1))
    page.insert_text((550, 28), str(printed_page), fontname="helv", fontsize=9.5, color=(0.3, 0.3, 0.3))


def _insert_col_paragraphs(
    page: fitz.Page, x: float, y: float, w: float, paragraphs: list[str], fontsize: float = 10.0
) -> float:
    cur_y = y
    for para in paragraphs:
        rect = fitz.Rect(x, cur_y, x + w, cur_y + 220)
        rc = page.insert_textbox(rect, para, fontname="helv", fontsize=fontsize, lineheight=1.35)
        # Estimate consumed height cleanly so consecutive paragraphs stay distinct blocks.
        lines = max(2, int(abs(rc) // (fontsize * 1.2)) + 2) if rc < 0 else 4
        # Better deterministic spacing based on text length and box width:
        approx_chars_per_line = max(20, int(w / (fontsize * 0.52)))
        est_lines = max(2, (len(para) + approx_chars_per_line - 1) // approx_chars_per_line)
        cur_y += est_lines * (fontsize * 1.38) + 18
    return cur_y


def build_sample_pdf(out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()

    # ------------------------------------------------------------------ #
    # Page 1 (gpage 0): Cover
    # ------------------------------------------------------------------ #
    p0 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p0.insert_text((48, 96), "THE SYSTEMS QUARTERLY", fontname="helv", fontsize=28, color=(0.08, 0.14, 0.28))
    p0.insert_text(
        (48, 132),
        "ISSUE 01  |  DOCUMENT PIPELINES & RELIABLE EXTRACTION",
        fontname="helv",
        fontsize=12,
        color=(0.35, 0.4, 0.5),
    )
    p0.insert_image(fitz.Rect(48, 180, 564, 520), stream=_make_cover_art())
    p0.insert_text(
        (48, 575),
        "Inside: Cost-Tiered Extraction, Low-Res Visual Preflight, and Validation Gates",
        fontname="helv",
        fontsize=13,
    )

    # ------------------------------------------------------------------ #
    # Page 2 (gpage 1): Full-page Commercial Advertisement
    # ------------------------------------------------------------------ #
    p1 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p1.insert_text((60, 120), "SPONSORED SHOWCASE", fontname="helv", fontsize=12, color=(0.45, 0.45, 0.45))
    p1.insert_text((60, 168), "BUILD FASTER WITH CLOUD STORAGE", fontname="helv", fontsize=24, color=(0.1, 0.25, 0.6))
    p1.insert_image(fitz.Rect(80, 220, 530, 440), stream=_make_preflight_chart())
    p1.insert_textbox(
        fitz.Rect(60, 480, 540, 620),
        "Advertisement: Zero-egress object storage for archival document processing. "
        "Start your free tier today at example.invalid/storage.",
        fontname="helv",
        fontsize=12,
    )

    # ------------------------------------------------------------------ #
    # Page 3 (gpage 2): Table of Contents (printed offset starts after cover/ad/TOC)
    # ------------------------------------------------------------------ #
    p2 = doc.new_page(width=PAGE_W, height=PAGE_H)
    p2.insert_text((48, 86), "CONTENTS", fontname="helv", fontsize=24)

    toc_items = [
        ("FEATURES", True, 134),
        ("02  The Architecture of Reliability - By Marcus Chen", False, 174),
        ("COLUMNS", True, 232),
        ("05  SYSTEMS DESK - By Elena Vance", False, 272),
        ("DISPATCH", True, 330),
        ("07  Edge Preflight in Practice", False, 370),
        ("08  Hard Validation Gates", False, 412),
    ]
    for text, is_header, y in toc_items:
        p2.insert_text(
            (48, y),
            text,
            fontname="helv",
            fontsize=17 if is_header else 11.5,
            color=(0.15, 0.2, 0.35) if is_header else (0.1, 0.1, 0.1),
        )
    p2.insert_textbox(
        fitz.Rect(48, 500, 550, 640),
        "The Systems Quarterly is a synthetic open-source sample publication engineered "
        "to exercise multi-column layout extraction, drop-cap reattachment, numeric table "
        "skipping, masthead rescue, body-title promotion, and TOC reconciliation.",
        fontname="helv",
        fontsize=10.5,
    )

    # ------------------------------------------------------------------ #
    # Page 4 (gpage 3, printed p. 2): Article #1 opening with drop-cap + multi-column + hyphenation
    # ------------------------------------------------------------------ #
    p3 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p3, None, 2)
    p3.insert_text((48, 92), "The Architecture of Reliability", fontname="helv", fontsize=24)
    p3.insert_text((48, 122), "BY MARCUS CHEN", fontname="helv", fontsize=10.5)

    # Oversized drop-cap 'M' at left column top, adjacent body text starting lowercase 'odern...'
    p3.insert_text((48, 186), "M", fontname="helv", fontsize=34)
    p3.insert_textbox(
        fitz.Rect(78, 158, 286, 300),
        "odern document pipelines often fail silently when confronted with multi-column "
        "magazine layouts. Naive PDF dumpers merge columns horizontally, turn headers into "
        "stray sentences, and lose oversized initial drop-cap letters between spans.",
        fontname="helv",
        fontsize=10.0,
        lineheight=1.35,
    )
    _insert_col_paragraphs(
        p3,
        48,
        308,
        238,
        [
            "Treating every stage contract as an explicit Intermediate Representation fixes "
            "this fragility. Instead of coupling extraction to formatting, a unified DocumentIR "
            "normalizes both text-layer spans and OCR blocks into reading-ordered units.",
            "When line wraps split long technical terms with end-of-line hyphens such as com-\n"
            "pounding or archi-\ntecture, clean dehyphenation restores readable prose for downstream search.",
        ],
    )
    _insert_col_paragraphs(
        p3,
        320,
        158,
        242,
        [
            "Once blocks are ordered column by column, deterministic anchors match TOC entries "
            "against printed page labels. Because magazine advertising inserts cause printed page "
            "offsets to drift mid-issue, front-sample calibration hands over to a bounded rolling "
            "offset tracker that rejects false jumps.",
            "Even better, separating extraction from splitting allows zero-dependency text-layer "
            "processing to run roughly one thousand times faster than full-page vision OCR whenever "
            "clean digital fonts are available inside the source file.",
        ],
    )

    # ------------------------------------------------------------------ #
    # Page 5 (gpage 4, printed p. 3): Article #1 continuation + embedded diagram
    # ------------------------------------------------------------------ #
    p4 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p4, None, 3)
    p4.insert_image(fitz.Rect(48, 80, 564, 270), stream=_make_architecture_diagram())
    _insert_col_paragraphs(
        p4,
        48,
        300,
        238,
        [
            "Figure 1 illustrates the contract flow from raw PDF input through route probing, "
            "intermediate representation, TOC reconciliation, and final Markdown generation.",
            "By decoupling intermediate JSON artifacts from rendering, operators can inspect "
            "every boundary decision without re-running expensive OCR inference passes.",
        ],
    )
    _insert_col_paragraphs(
        p4,
        320,
        300,
        242,
        [
            "Each stage emits strict Pydantic schemas with extra fields forbidden, catching "
            "configuration typos or malformed LLM responses immediately before corrupting outputs.",
            "Every extracted figure is copied into per-article asset folders with portable "
            "relative links so generated Markdown opens cleanly across editors and browsers.",
        ],
    )

    # ------------------------------------------------------------------ #
    # Page 6 (gpage 5, printed p. 4): Dense Numeric Market Table (skipped by skip_pages)
    # ------------------------------------------------------------------ #
    p5 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p5, None, 4)
    p5.insert_text((48, 86), "QUARTERLY MARKET BENCHMARKS", fontname="helv", fontsize=18)
    rows = []
    for i in range(28):
        rows.append(
            f"10{i:02d}  {120 + i * 3}.{i % 9}  {98 + i}.{4 + (i % 5)}  "
            f"+{1 + (i % 4)}.{2 + (i % 7)}%   {4500 + i * 113}  {312 + i * 7}.{i % 10}  "
            f"0.{85 + (i % 12):02d}  {2026}.{1 + (i % 12):02d}"
        )
    p5.insert_textbox(
        fitz.Rect(48, 120, 560, 720),
        "\n".join(rows),
        fontname="cour",
        fontsize=9.5,
        lineheight=1.35,
    )

    # ------------------------------------------------------------------ #
    # Page 7 (gpage 6, printed p. 5): Article #2 — Column Masthead + Distinct Body Title + Byline
    # ------------------------------------------------------------------ #
    p6 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p6, "SYSTEMS DESK", 5)
    p6.insert_text(
        (48, 96),
        "Why Single-Node Serialization Beats OOM",
        fontname="helv",
        fontsize=20,
    )
    p6.insert_text((48, 128), "BY ELENA VANCE", fontname="helv", fontsize=10.5)
    _insert_col_paragraphs(
        p6,
        48,
        162,
        238,
        [
            "In financial newspapers and weekly columns, the table of contents frequently prints "
            "only the recurring department name such as SYSTEMS DESK rather than the specific "
            "headline chosen for that week's commentary.",
            "Rescue logic pulls the oversized masthead out of the top header band as a level-one "
            "heading so anchor matching lands cleanly on the column start, while body-title promotion "
            "elevates the true story headline into the rendered Markdown H1 and filename.",
        ],
    )
    _insert_col_paragraphs(
        p6,
        320,
        162,
        242,
        [
            "On constrained 16GB workstations, loading two local vision-language OCR models "
            "simultaneously triggers immediate memory pressure and swap thrashing.",
            "Replacing complex weighted concurrency schedulers with a simple non-blocking file "
            "lock guarantees deterministic stability and lets lightweight text-layer jobs finish "
            "ahead of multi-hour OCR batches.",
        ],
    )

    # ------------------------------------------------------------------ #
    # Page 8 (gpage 7, printed p. 6): Article #2 continuation + chart
    # ------------------------------------------------------------------ #
    p7 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p7, None, 6)
    p7.insert_image(fitz.Rect(48, 80, 540, 310), stream=_make_bar_chart())
    _insert_col_paragraphs(
        p7,
        48,
        340,
        238,
        [
            "Benchmark measurements confirm that chunking lightweight OCR into sixteen-page "
            "segments avoids silent out-of-memory kills while keeping per-chunk recovery idempotent.",
            "Whenever dense financial tables cause a table parser to exit zero without artifacts, "
            "explicit empty-output guards surface the issue immediately instead of letting empty "
            "sections slip silently downstream.",
        ],
    )
    _insert_col_paragraphs(
        p7,
        320,
        340,
        242,
        [
            "Combining page-label anchoring with drift bounds prevents stray cross-references from "
            "pulling an article boundary ten pages forward or backward.",
            "Operators retain complete visibility through per-stage JSON artifacts and validation "
            "summaries emitted alongside every rendered issue directory.",
        ],
    )

    # ------------------------------------------------------------------ #
    # Page 9 (gpage 8, printed p. 7): Article #3
    # ------------------------------------------------------------------ #
    p8 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p8, None, 7)
    p8.insert_text((48, 92), "Edge Preflight in Practice", fontname="helv", fontsize=22)
    _insert_col_paragraphs(
        p8,
        48,
        138,
        238,
        [
            "Running heavy page-by-page VLM OCR on advertisements, subscription inserts, and "
            "full-page cartoons wastes minutes of compute and risks hallucinated prose or timeouts.",
            "A single low-resolution thumbnail pass classifies every page into eight structural "
            "roles, skipping commercial ads and preserving high-density visual art directly as images.",
        ],
    )
    _insert_col_paragraphs(
        p8,
        320,
        138,
        242,
        [
            "Crucially, low-resolution preflight operates strictly fail-open: whenever confidence "
            "falls below threshold or an upstream vision endpoint times out, the page defaults back "
            "to full extraction so real editorial prose is never silently dropped.",
            "This asymmetric safety posture pairs low average cost with high recall across messy "
            "archival scans and hybrid born-digital magazines.",
        ],
    )
    p8.insert_image(fitz.Rect(90, 430, 520, 620), stream=_make_preflight_chart())

    # ------------------------------------------------------------------ #
    # Page 10 (gpage 9, printed p. 8): Article #4 + Contact Masthead Noise (phone/address)
    # ------------------------------------------------------------------ #
    p9 = doc.new_page(width=PAGE_W, height=PAGE_H)
    _insert_header(p9, None, 8)
    p9.insert_text((48, 92), "Hard Validation Gates", fontname="helv", fontsize=22)
    _insert_col_paragraphs(
        p9,
        48,
        138,
        238,
        [
            "Extraction without verification creates silent failure modes: missing articles, "
            "zero-length spans when two TOC items collide on one page, and tail articles that "
            "accidentally swallow dozens of trailing pages.",
            "Hard validation gates reconcile every TOC entry against the final ArticleSet and block "
            "publication whenever structural invariants break.",
        ],
    )
    _insert_col_paragraphs(
        p9,
        320,
        138,
        242,
        [
            "Separating soft warnings from hard errors allows human operators or automated repair "
            "workflows to triage anomalies accurately without delaying clean issues.",
            "When an unlisted supplement merges into the end of a feature, span warnings highlight "
            "the boundary cleanly for rapid inspection.",
        ],
    )
    # Bottom masthead contact lines with phone & street numbers (should NOT trigger TOC false positive).
    p9.insert_textbox(
        fitz.Rect(48, 610, 550, 710),
        "Editorial Office: 1250 Harbor Boulevard, Suite 400\n"
        "Reader Services (Tel.: 555-019-2834)\n"
        "Subscriptions West Coast 555-014-9901",
        fontname="helv",
        fontsize=9.5,
        lineheight=1.35,
    )

    doc.save(out_path)
    doc.close()
    return out_path


if __name__ == "__main__":
    target = Path(__file__).resolve().parent / "sample_magazine.pdf"
    generated = build_sample_pdf(target)
    print(f"Generated {generated}")
