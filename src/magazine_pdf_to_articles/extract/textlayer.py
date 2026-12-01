"""Tier 1 extraction: PyMuPDF text-layer -> DocumentIR.

Produces a unified block stream equivalent to OCR backends, handling:
- Character-weighted body font estimation (immune to small-print classifieds)
- Masthead span rescue + horizontal clustering for side-by-side column headers
- Multi-column reading order sorting + dehyphenation + drop-cap reattachment
- Declarative dense-table page skipping (markers + digit_ratio)
- Preflight ad-skipping and high-DPI artwork/illustration page preservation
"""

from __future__ import annotations

import logging
import re
import statistics
from collections import Counter
from pathlib import Path

import pymupdf as fitz

from magazine_pdf_to_articles.config.models import Profile
from magazine_pdf_to_articles.ir.document import Block, DocumentIR, ImageRef, PageLabel
from magazine_pdf_to_articles.preflight.page_classify import render_preserved_page_image

fitz.TOOLS.mupdf_display_errors(False)
log = logging.getLogger("magazine_pdf_to_articles")

TEXTLAYER_VERSION = "textlayer-v3"
HEADING_RATIO = 1.4
CAPTION_RATIO = 0.8
DROPCAP_RATIO = 1.8
HEADING_MAXLEN = 220
MIN_IMG_W, MIN_IMG_H, MIN_IMG_AREA = 55, 55, 5000

_LEGAL_FOOTER = re.compile(
    r"^(for personal non-commercial|to reprint|.*reprints department)", re.I
)


def _body_font_size(page: fitz.Page) -> float:
    """Estimate dominant body font size weighted by character count."""
    counts: Counter[float] = Counter()
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for sp in line.get("spans", []):
                text = sp["text"].strip()
                if len(text) >= 3:
                    counts[round(sp["size"], 1)] += len(text)
    if not counts:
        return 10.0
    dominant_size, dominant_chars = counts.most_common(1)[0]
    if dominant_size >= 7.0:
        return dominant_size
    regular = [
        (size, chars)
        for size, chars in counts.items()
        if 7.0 <= size <= 12.5 and chars >= max(80, dominant_chars * 0.25)
    ]
    return max(regular, key=lambda item: (item[1], item[0]))[0] if regular else dominant_size


_ENGLISH_STOPWORDS = re.compile(
    r"\b(?:the|and|of|to|in|a|is|it|for|with|on|as|by|that|this|from|"
    r"are|was|were|or|be|at|an|not|we|you|can|have|has|will|when|if|but)\b"
)


def _is_scrambled(text: str) -> bool:
    """Detect substitution-ciphered display fonts that extract as garbled ASCII."""
    if re.search(r"[\u4e00-\u9fff]", text):
        return False
    ascii_letters = [c for c in text if c.isascii() and c.isalpha()]
    if len(ascii_letters) < 80:
        return False
    return _ENGLISH_STOPWORDS.search(text.lower()) is None


def _join_spans(spans: list[dict]) -> str:
    """Join spans in reading order, inserting spaces on horizontal gaps or y-jumps."""
    parts: list[str] = []
    prev_x1: float | None = None
    prev_y0: float | None = None
    for sp in spans:
        t = sp["text"]
        if not t:
            continue
        x0, y0, x1 = sp["bbox"][0], sp["bbox"][1], sp["bbox"][2]
        if prev_x1 is not None and parts and not parts[-1].endswith(" ") and not t.startswith(" "):
            newline = prev_y0 is not None and abs(y0 - prev_y0) > sp["size"] * 0.5
            if newline or x0 - prev_x1 > sp["size"] * 0.25:
                parts.append(" ")
        parts.append(t)
        prev_x1, prev_y0 = x1, y0
    return "".join(parts)


def _dehyphenate(lines: list[str]) -> str:
    """Merge end-of-line hyphenated words and normalize intra-paragraph spaces."""
    out = ""
    for i, ln in enumerate(lines):
        ln = ln.rstrip()
        if not ln:
            continue
        if ln.endswith("-") and i + 1 < len(lines) and ln[-2:-1].isalpha():
            out += ln[:-1]
        else:
            out += ln + " "
    return re.sub(r"\s+", " ", out).strip()


def _find_dropcaps(page: fitz.Page, body: float) -> list[tuple]:
    """Scan for oversized single-letter uppercase glyphs serving as drop-caps."""
    caps = []
    for bi, block in enumerate(page.get_text("dict").get("blocks", [])):
        for li, line in enumerate(block.get("lines", [])):
            for si, sp in enumerate(line.get("spans", [])):
                t = sp["text"].strip()
                if sp["size"] >= body * DROPCAP_RATIO and len(t) == 1 and t.isalpha() and t.isupper():
                    x0, y0, x1, y1 = sp["bbox"]
                    caps.append((t, x0, y0, x1, y1, (bi, li, si)))
    return caps


def _detect_columns(boxes: list[tuple], page_w: float) -> list[float]:
    """Cluster left edges (x0) into column bands separated by > 10% of page width."""
    xs = sorted(bx[0] for bx in boxes)
    bands: list[float] = []
    for x in xs:
        if not bands or x - bands[-1] > page_w * 0.10:
            bands.append(x)
    return bands


def _col_index(bbox: tuple, bands: list[float]) -> int:
    if not bands:
        return 0
    return min(range(len(bands)), key=lambda k: abs(bbox[0] - bands[k]))


def _dedupe_overlay_spans(spans: list[dict], tolerance: float = 3.0) -> list[dict]:
    out: list[dict] = []
    for sp in spans:
        if any(
            sp["text"] == prev["text"]
            and all(abs(a - b) <= tolerance for a, b in zip(sp["bbox"], prev["bbox"]))
            for prev in out
        ):
            continue
        out.append(sp)
    return out


def _cluster_spans_x(spans: list[dict], page_w: float, gap: float = 0.12) -> list[list[dict]]:
    """Split horizontally separated spans (e.g., side-by-side column mastheads)."""
    ordered = sorted(_dedupe_overlay_spans(spans), key=lambda s: s["bbox"][0])
    clusters: list[list[dict]] = []
    cur: list[dict] = []
    for sp in ordered:
        if cur and sp["bbox"][0] - cur[-1]["bbox"][2] > page_w * gap:
            clusters.append(cur)
            cur = []
        cur.append(sp)
    if cur:
        clusters.append(cur)
    return clusters


def _is_skip_page(page: fitz.Page, prof: Profile) -> bool:
    """Return True if a page matches neutral skip_pages markers or digit_ratio rules."""
    txt = page.get_text()
    if not txt.strip():
        return False
    for marker in prof.skip_pages.markers:
        if marker in txt:
            return True
    ratio = prof.skip_pages.digit_ratio
    if ratio > 0 and len(txt) >= prof.skip_pages.min_chars:
        digits = sum(c.isdigit() for c in txt)
        if digits / len(txt) >= ratio:
            return True
    return False


class _Item:
    __slots__ = ("bbox", "kind", "level", "text", "image", "ext")

    def __init__(self, bbox, kind, level=None, text="", image=None, ext=""):
        self.bbox = bbox
        self.kind = kind
        self.level = level
        self.text = text
        self.image = image
        self.ext = ext


def _drop_contained_heading_overlays(
    items: list[_Item], tolerance: float = 3.0
) -> list[_Item]:
    drop: set[int] = set()
    headings = [(i, it) for i, it in enumerate(items) if it.kind == "heading"]
    for i, item in headings:
        key = re.sub(r"\s+", "", item.text).casefold()
        if not key:
            continue
        x0, y0, x1, y1 = item.bbox
        for j, other in headings:
            if i == j:
                continue
            other_key = re.sub(r"\s+", "", other.text).casefold()
            if len(other_key) <= len(key) or key not in other_key:
                continue
            ox0, oy0, ox1, oy1 = other.bbox
            if (
                ox0 - tolerance <= x0
                and oy0 - tolerance <= y0
                and ox1 + tolerance >= x1
                and oy1 + tolerance >= y1
            ):
                drop.add(i)
                break
    return [item for i, item in enumerate(items) if i not in drop]


def _page_level_images(page: fitz.Page, doc: fitz.Document) -> list[_Item]:
    """Recover full-page or xref-referenced raster images missed by dict type==1."""
    out: list[_Item] = []
    for img in page.get_images(full=True):
        xref = img[0]
        try:
            bbox = page.get_image_bbox(img)
        except (ValueError, RuntimeError):
            continue
        w, h = bbox.width, bbox.height
        if w >= MIN_IMG_W and h >= MIN_IMG_H and w * h >= MIN_IMG_AREA:
            extracted = doc.extract_image(xref)
            if extracted and extracted.get("image"):
                out.append(
                    _Item(
                        tuple(bbox),
                        "image",
                        image=extracted["image"],
                        ext=(extracted.get("ext") or "jpg").lower(),
                    )
                )
    return out


def _extract_page(
    page: fitz.Page, doc: fitz.Document, body: float, total_pages: int
) -> tuple[list[_Item], list[int]]:
    width, height = page.rect.width, page.rect.height
    top_m, bot_m = height * 0.06, height * 0.94
    caps = _find_dropcaps(page, body)
    cap_spans = {c[5] for c in caps}
    heading_thr = body * HEADING_RATIO

    items: list[_Item] = []
    printed: list[int] = []

    for bi, block in enumerate(page.get_text("dict").get("blocks", [])):
        if block.get("type") == 1:
            x0, y0, x1, y1 = block["bbox"]
            w, h = x1 - x0, y1 - y0
            if w >= MIN_IMG_W and h >= MIN_IMG_H and w * h >= MIN_IMG_AREA and block.get("image"):
                items.append(
                    _Item(
                        block["bbox"],
                        "image",
                        image=block["image"],
                        ext=(block.get("ext") or "jpg").lower(),
                    )
                )
            continue
        if "lines" not in block:
            continue

        y0 = block["bbox"][1]
        # Use top edge y0 so tall header mastheads mixed with small page numbers
        # still enter the header-rescue path instead of being swallowed by body median.
        geo_furniture = y0 < top_m or y0 > bot_m

        all_spans = [
            (li, si, sp)
            for li, line in enumerate(block["lines"])
            for si, sp in enumerate(line.get("spans", []))
            if (bi, li, si) not in cap_spans
        ]
        big = [sp for _, _, sp in all_spans if sp["size"] >= heading_thr]
        small = [sp for _, _, sp in all_spans if sp["size"] < heading_thr]
        big_chars = sum(len(sp["text"].strip()) for sp in big)
        tot_chars = sum(len(sp["text"].strip()) for _, _, sp in all_spans) or 1

        def _collect_page_num(sp: dict) -> None:
            s = sp["text"].strip()
            if s.isdigit() and 1 <= int(s) <= total_pages + 30:
                printed.append(int(s))

        if big and (geo_furniture or big_chars / tot_chars > 0.5):
            for cluster in _cluster_spans_x(big, width):
                ordered = sorted(cluster, key=lambda sp: (round(sp["bbox"][1], 1), sp["bbox"][0]))
                htxt = re.sub(r"\s+", " ", _join_spans(ordered)).strip()
                if 3 <= len(htxt) <= HEADING_MAXLEN and not htxt.isdigit():
                    boxes = [sp["bbox"] for sp in cluster]
                    bbox = (
                        min(x[0] for x in boxes),
                        min(x[1] for x in boxes),
                        max(x[2] for x in boxes),
                        max(x[3] for x in boxes),
                    )
                    items.append(_Item(bbox, "heading", level=1, text=htxt))
            if geo_furniture:
                for sp in small:
                    _collect_page_num(sp)
            continue

        if geo_furniture:
            for sp in small:
                _collect_page_num(sp)
            continue

        lines = [
            _join_spans(
                [sp for si, sp in enumerate(line.get("spans", [])) if (bi, li, si) not in cap_spans]
            )
            for li, line in enumerate(block["lines"])
        ]
        txt = _dehyphenate(lines)
        if not txt:
            continue
        sizes = [sp["size"] for _, _, sp in all_spans if sp["text"].strip()]
        if not sizes:
            continue
        medsz = statistics.median(sizes)
        if _is_scrambled(txt):
            continue
        if _LEGAL_FOOTER.match(txt):
            continue
        if medsz <= body * CAPTION_RATIO and len(txt) < 400:
            continue
        items.append(_Item(block["bbox"], "text", text=txt))

    items = _drop_contained_heading_overlays(items)
    if not any(it.kind == "image" for it in items):
        items.extend(_page_level_images(page, doc))

    bands = _detect_columns([it.bbox for it in items if it.kind in ("text", "heading")], width)
    items.sort(key=lambda it: (_col_index(it.bbox, bands), round(it.bbox[1], 1)))

    body_items = [it for it in items if it.kind == "text"]
    for letter, cx0, cy0, cx1, cy1, _ in caps:
        best: _Item | None = None
        bestd = 1e9
        for it in body_items:
            bx0, by0, _, _ = it.bbox
            if bx0 < cx0 - 2 or bx0 > cx1 + (cx1 - cx0) * 1.4:
                continue
            if abs(by0 - cy0) > (cy1 - cy0) * 0.9:
                continue
            first = it.text.lstrip()[:1]
            if first and not first.islower():
                continue
            dist = abs(by0 - cy0) + abs(bx0 - cx1)
            if dist < bestd:
                best, bestd = it, dist
        if best is not None:
            sep = " " if (best.bbox[0] - cx1) > body * 0.45 else ""
            best.text = letter + sep + best.text.lstrip()

    return items, printed


def extract_text_layer(
    pdf: Path,
    prof: Profile,
    images_dir: Path,
    skip_gpages: set[int] | None = None,
    preserve_image_gpages: set[int] | None = None,
) -> DocumentIR:
    """Extract PDF text layer and embedded images into a unified DocumentIR."""
    skip_set = set(skip_gpages or ())
    preserve_set = set(preserve_image_gpages or ())

    doc = fitz.open(pdf)
    try:
        blocks: list[Block] = []
        labels: list[PageLabel] = []
        order = 0
        img_seq = 0
        skipped_pages: list[int] = []
        images_dir.mkdir(parents=True, exist_ok=True)

        for gp in range(doc.page_count):
            if gp in skip_set:
                skipped_pages.append(gp)
                continue
            if gp in preserve_set:
                preserved_path = render_preserved_page_image(
                    pdf, gp, images_dir, pdf.stem, dpi=prof.preflight.preserve_image_dpi
                )
                blocks.append(
                    Block(
                        kind="image",
                        gpage=gp,
                        order=order,
                        image=ImageRef(path=str(preserved_path.resolve())),
                    )
                )
                order += 1
                img_seq += 1
                continue

            page = doc[gp]
            if _is_skip_page(page, prof):
                skipped_pages.append(gp)
                continue

            body = _body_font_size(page)
            items, printed = _extract_page(page, doc, body, doc.page_count)
            for pr in printed:
                labels.append(PageLabel(gpage=gp, printed=pr))
            for it in items:
                if it.kind == "image":
                    img_seq += 1
                    ext = "jpg" if it.ext in ("jpeg", "jpe") else (it.ext or "jpg")
                    ip = images_dir / f"i{img_seq:04d}.{ext}"
                    ip.write_bytes(it.image)
                    blocks.append(
                        Block(
                            kind="image",
                            gpage=gp,
                            order=order,
                            image=ImageRef(path=str(ip.resolve())),
                        )
                    )
                else:
                    txt = it.text.strip()
                    if not txt:
                        continue
                    blocks.append(
                        Block(kind=it.kind, level=it.level, gpage=gp, order=order, text=txt)
                    )
                order += 1

        docir = DocumentIR(
            profile=prof.name,
            source_pdf=str(pdf.resolve()),
            total_pages=doc.page_count,
            producer="text_layer",
            page_labels=labels,
            blocks=blocks,
        )
        log.info(
            "text_layer: blocks=%d (heading=%d text=%d images=%d) page_labels=%d skipped=%d",
            len(blocks),
            sum(1 for b in blocks if b.kind == "heading"),
            sum(1 for b in blocks if b.kind == "text"),
            img_seq,
            len(labels),
            len(skipped_pages),
        )
        return docir
    finally:
        doc.close()
