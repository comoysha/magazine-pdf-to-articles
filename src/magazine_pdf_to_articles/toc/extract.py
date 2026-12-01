"""TOC extraction via Vision LLM or built-in --no-llm heuristic parser."""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path

from magazine_pdf_to_articles.config.models import Profile, TocCfg
from magazine_pdf_to_articles.ir.document import DocumentIR
from magazine_pdf_to_articles.ir.toc import TocEntry, TocIR
from magazine_pdf_to_articles.llm.client import VisionLLMClient, load_prompt_json, load_prompt_text
from magazine_pdf_to_articles.toc.locate import _ADDRESSISH, _PHONEISH

log = logging.getLogger("magazine_pdf_to_articles")

_LEAD_NUM = re.compile(r"^\s*(\d{1,3})\s*(?:[|:：.]\s*)?([A-Za-z\u4e00-\u9fff].+)$")
_TRAIL_NUM = re.compile(r"^\s*([A-Za-z\u4e00-\u9fff].{2,}?)\s*(?:\.{2,}|\s{2,}|\s+)\s*(\d{1,3})\s*$")
_PURE_NUM = re.compile(r"^\s*(\d{1,3})\s*$")
_AUTHOR_SUFFIX = re.compile(
    r"^(?P<title>.+?)\s*(?:[—–·|/\-]+\s*|\(\s*)(?:by\s+|By\s+|BY\s+)(?P<author>[^)]+?)\s*\)?$"
)
_TOC_HEADERS = frozenset({"contents", "table of contents", "in this issue", "目录"})


def _title_key(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip().casefold()


def _exclude_entries(entries: list[TocEntry], cfg: TocCfg) -> list[TocEntry]:
    excluded = {_title_key(t) for t in cfg.exclude_titles}
    if not excluded:
        return entries
    kept = [e for e in entries if _title_key(e.title) not in excluded]
    removed = len(entries) - len(kept)
    if removed:
        log.info("Excluded %d non-article TOC entries", removed)
    return kept


def _split_author(raw_title: str) -> tuple[str, str]:
    m = _AUTHOR_SUFFIX.match(raw_title.strip())
    if not m:
        return raw_title.strip(), ""
    return m.group("title").strip(" -–—|"), m.group("author").strip()


def extract_toc_llm(
    pngs: list[Path],
    toc_gpages: list[int],
    prof: Profile,
    client: VisionLLMClient,
) -> TocIR:
    """Extract structured TOC entries from rendered TOC page images via Vision LLM."""
    instructions = load_prompt_text("toc_extract.instructions.txt")
    prompt = load_prompt_text("toc_extract.prompt.txt")
    if prof.toc.column_hint:
        prompt += "\nCommon section names for this layout: " + ", ".join(prof.toc.column_hint)
    schema = load_prompt_json("toc_schema.json")

    content = client.run_json_task(
        task_name="toc_extract",
        instructions=instructions,
        prompt=prompt,
        schema_name="magazine_toc",
        schema=schema,
        images=pngs,
        image_detail="high",
    )
    entries = sorted((TocEntry(**e) for e in content["entries"]), key=lambda e: e.ppage)
    entries = _exclude_entries(entries, prof.toc)
    toc = TocIR(
        profile=prof.name,
        toc_gpages=toc_gpages,
        entries=entries,
        extractor=f"llm:{client.model}",
    )
    log.info("TOC extracted %d entries (%s)", len(toc.entries), toc.extractor)
    return toc


def extract_toc_heuristic(
    doc: DocumentIR, toc_gpages: list[int], prof: Profile
) -> TocIR:
    """Extract TOC entries directly from DocumentIR blocks on toc_gpages (--no-llm fallback)."""
    hints_norm = {_title_key(h): h for h in prof.toc.column_hint}
    toc_set = set(toc_gpages)
    page_blocks = [b for b in doc.blocks if b.gpage in toc_set and b.kind in ("heading", "text")]

    entries: list[TocEntry] = []
    seen: set[tuple[int, str]] = set()
    current_col = "Features"
    pending_ppage: int | None = None

    for b in page_blocks:
        lines = [ln.strip() for ln in (b.text or "").splitlines() if ln.strip()]
        if not lines:
            continue

        # Detect section headers cleanly
        if (
            b.kind == "heading"
            and len(lines) == 1
            and not any(ch.isdigit() for ch in lines[0])
            and len(lines[0]) <= 40
        ):
            key = _title_key(lines[0])
            if key not in _TOC_HEADERS:
                current_col = hints_norm.get(key, lines[0].title() if lines[0].isupper() else lines[0])
            pending_ppage = None
            continue

        for ln in lines:
            low_key = _title_key(ln)
            if low_key in _TOC_HEADERS:
                pending_ppage = None
                continue
            if low_key in hints_norm or (
                ln.isupper() and 3 <= len(ln) <= 32 and not any(c.isdigit() for c in ln)
            ):
                current_col = hints_norm.get(low_key, ln.title())
                pending_ppage = None
                continue

            m_pure = _PURE_NUM.match(ln)
            if m_pure:
                num = int(m_pure.group(1))
                if 1 <= num <= doc.total_pages + 30:
                    pending_ppage = num
                continue

            ppage: int | None = None
            raw_rest = ""
            m_lead = _LEAD_NUM.match(ln)
            if m_lead:
                ppage = int(m_lead.group(1))
                raw_rest = m_lead.group(2)
            else:
                m_trail = _TRAIL_NUM.match(ln)
                if m_trail and not (_PHONEISH.search(ln) or _ADDRESSISH.search(ln)):
                    prefix = m_trail.group(1).rstrip()
                    if not prefix.endswith(("-", "–", "—", ":", "：")):
                        ppage = int(m_trail.group(2))
                        raw_rest = prefix
                elif pending_ppage is not None and len(ln) >= 3:
                    ppage = pending_ppage
                    raw_rest = ln

            pending_ppage = None
            if ppage is None or ppage <= 0 or ppage > doc.total_pages + 30:
                continue

            title, author = _split_author(raw_rest)
            if len(title) < 2:
                continue
            dedup_key = (ppage, _title_key(title))
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            entries.append(
                TocEntry(
                    ppage=ppage,
                    column=current_col,
                    title=title,
                    author=author,
                )
            )

    entries.sort(key=lambda e: e.ppage)
    entries = _exclude_entries(entries, prof.toc)
    toc = TocIR(
        profile=prof.name,
        toc_gpages=toc_gpages,
        entries=entries,
        extractor="heuristic",
    )
    log.info("TOC heuristic extracted %d entries", len(toc.entries))
    return toc


def load_toc_json(
    path: Path, prof: Profile, toc_gpages: list[int] | None = None
) -> TocIR:
    """Load an externally supplied TOC JSON file and normalize profile fields."""
    toc = TocIR.load(path)
    toc.profile = prof.name
    if toc_gpages:
        toc.toc_gpages = toc_gpages
    toc.entries = sorted(_exclude_entries(toc.entries, prof.toc), key=lambda e: e.ppage)
    toc.extractor = toc.extractor or "manual"
    return toc
