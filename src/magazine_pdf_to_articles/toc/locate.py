"""Heuristic TOC page localization and pseudo-TOC filtering."""

from __future__ import annotations

import logging
import re

from magazine_pdf_to_articles.config.models import TocCfg
from magazine_pdf_to_articles.ir.document import DocumentIR

log = logging.getLogger("magazine_pdf_to_articles")

_ENTRY = re.compile(r"^\s*(\d{1,3})\s*(?:[|:：.]\s*)?([A-Za-z\u4e00-\u9fff].*)$")
_PGLINE = re.compile(r"^\s*([A-Za-z\u4e00-\u9fff].{2,}?)\s+(\d{1,3})\s*$")
_NUMLINE = re.compile(r"\d{1,3}")
_PHONEISH = re.compile(
    r"(?:\btel\.?\b|电话|[(-]\s*\d{3}\s*[)-]?\s*\d{3}[-–]\d{4}|\d{3}[-–]\d{3}[-–]\d{4})",
    re.I,
)
_ADDRESSISH = re.compile(
    r"\b(?:ave|avenue|st|street|rd|road|blvd|boulevard|dr|drive|east|west|north|south|between)\b",
    re.I,
)


def is_toc_entry_line(line: str) -> bool:
    """Detect candidate 'NN Title' or 'Title NN' lines while suppressing phone/address noise."""
    if _ENTRY.match(line):
        return True
    m = _PGLINE.match(line)
    if not m:
        return False
    if _PHONEISH.search(line) or _ADDRESSISH.search(line):
        return False
    prefix = m.group(1).rstrip()
    if prefix.endswith(("-", "–", "—", ":", "：")):
        return False
    return True


def _score_page(
    lines: list[str], kw_re: re.Pattern | None, pseudo_res: list[re.Pattern]
) -> tuple[float, tuple[int, int, int]]:
    text = "\n".join(lines)
    kw = len(kw_re.findall(text)) if kw_re else 0
    ent = sum(1 for ln in lines if is_toc_entry_line(ln))
    nums = sum(1 for ln in lines if _NUMLINE.fullmatch(ln.strip()))
    if ent + nums < 2:
        return 0.0, (kw, ent, nums)
    score = float(kw * 5 + ent * 2 + nums)
    if any(p.search(text) for p in pseudo_res):
        score /= 20.0
    return score, (kw, ent, nums)


def locate_toc_pages(doc: DocumentIR, cfg: TocCfg) -> list[int]:
    """Locate 0-based TOC gpages sorted ascending (length <= max_toc_pages)."""
    kw_re = (
        re.compile(
            "|".join(rf"(?<!\w){re.escape(k)}(?!\w)" for k in cfg.keywords), re.I
        )
        if cfg.keywords
        else None
    )
    pseudo_res = [re.compile(p, re.I) for p in cfg.pseudo_toc_patterns]
    pages: dict[int, list[str]] = {}
    for b in doc.blocks:
        if b.kind in ("text", "heading") and b.gpage <= cfg.search_max_gpage:
            pages.setdefault(b.gpage, []).extend((b.text or "").splitlines())
    if not pages:
        raise ValueError("No front-matter text blocks found to locate TOC pages")

    scored = {pg: _score_page(lines, kw_re, pseudo_res) for pg, lines in pages.items()}
    ranked = sorted(scored, key=lambda pg: -scored[pg][0])
    top = ranked[0]
    picked = [top]

    if cfg.max_toc_pages > 1:
        def gap(pg: int) -> int:
            lo, hi = sorted((pg, top))
            blanks = sum(1 for p in range(lo + 1, hi) if p not in pages)
            return hi - lo - blanks if hi - lo <= 4 else hi - lo

        neighbors = sorted(
            (pg for pg in scored if pg != top and gap(pg) <= 2 and scored[pg][0] > 0),
            key=lambda pg: -scored[pg][0],
        )
        picked.extend(neighbors[: cfg.max_toc_pages - 1])

    picked.sort()
    for pg in ranked[:5]:
        sc, (kw, ent, nums) = scored[pg]
        log.info(
            "  TOC candidate p%d: score=%.1f (kw=%d ent=%d num=%d)%s",
            pg,
            sc,
            kw,
            ent,
            nums,
            " <- selected" if pg in picked else "",
        )
    return picked


def exclude_pseudo_pages(
    doc: DocumentIR, pages: list[int], cfg: TocCfg
) -> list[int]:
    """Filter out visually selected navigation indexes matching pseudo_toc_patterns."""
    if not cfg.pseudo_toc_patterns:
        return pages
    pseudo_res = [re.compile(p, re.I) for p in cfg.pseudo_toc_patterns]
    texts = {
        page: "\n".join(
            b.text
            for b in doc.blocks
            if b.gpage == page and b.kind in ("text", "heading") and b.text
        )
        for page in pages
    }
    kept = [
        page for page in pages if not any(r.search(texts[page]) for r in pseudo_res)
    ]
    for page in pages:
        if page not in kept:
            log.info("  Excluded pseudo-TOC page p%d", page)
    return kept
