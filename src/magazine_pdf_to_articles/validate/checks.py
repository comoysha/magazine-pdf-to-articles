"""Hard validation gates: detect unlanded TOC items, empty spans, collisions, and tail swallowing."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, computed_field

from magazine_pdf_to_articles.ir.articles import ArticleSet
from magazine_pdf_to_articles.ir.document import DocumentIR
from magazine_pdf_to_articles.ir.toc import TocIR

log = logging.getLogger("magazine_pdf_to_articles")


class ValidationReport(BaseModel):
    """Structured TOC-to-body reconciliation report."""

    model_config = ConfigDict(extra="forbid")

    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    no_body_text: list[int] = Field(default_factory=list)
    summary: dict[str, int | bool | str] = Field(default_factory=dict)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ok(self) -> bool:
        return not self.errors

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> ValidationReport:
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("ok", None)
        return cls(**data)


def validate_articles(
    doc: DocumentIR,
    toc: TocIR | None,
    arts: ArticleSet,
    span_warn: int = 12,
    max_no_body_articles: int = 0,
) -> ValidationReport:
    """Verify TOC entries against split article spans without silent drops."""
    errors: list[str] = []
    warnings: list[str] = []

    if toc is not None:
        landed = {(a.title, a.ppage) for a in arts.articles}
        for e in toc.entries:
            if (e.title, e.ppage) not in landed:
                errors.append(f"Unlanded TOC entry: p{e.ppage} [{e.column}] {e.title}")

    prev_end: int | None = None
    sorted_articles = sorted(arts.articles, key=lambda a: a.seq)
    empty_articles = 0
    no_body_text: list[int] = []
    start_block_counts: dict[int, int] = {}
    max_span = 0

    for a in sorted_articles:
        if a.start_gpage > a.end_gpage:
            errors.append(f"#{a.seq:02d} inverted page range p{a.start_gpage}-{a.end_gpage}")
        if prev_end is not None and a.start_gpage > prev_end + 1:
            warnings.append(
                f"#{a.seq:02d} page gap after previous article (p{prev_end} -> p{a.start_gpage})"
            )
        prev_end = max(prev_end or 0, a.end_gpage)
        span = a.end_gpage - a.start_gpage + 1
        max_span = max(max_span, span)
        if span >= span_warn:
            warnings.append(
                f"#{a.seq:02d} [{a.column}] {a.title[:30]} spans {span} pages; may include unlisted content"
            )

        if a.start_block is not None and a.end_block is not None:
            if a.start_block >= a.end_block:
                empty_articles += 1
            start_block_counts[a.start_block] = start_block_counts.get(a.start_block, 0) + 1
            article_blocks = doc.blocks[max(0, a.start_block) : max(0, a.end_block)]
        else:
            article_blocks = [
                block for block in doc.blocks if a.start_gpage <= block.gpage <= a.end_gpage
            ]

        if not any(block.kind in ("text", "aside") and block.text.strip() for block in article_blocks):
            no_body_text.append(a.seq)

        warnings.extend(f"#{a.seq:02d} {w}" for w in a.warnings)

    if no_body_text:
        seqs = ", ".join(f"#{s:02d}" for s in no_body_text[:12])
        suffix = "..." if len(no_body_text) > 12 else ""
        if len(no_body_text) <= max_no_body_articles:
            warnings.append(
                f"Body quality degraded: {len(no_body_text)} article(s) have no body text ({seqs}{suffix})"
            )
        else:
            errors.append(
                f"Body quality failed: {len(no_body_text)} article(s) have no body text ({seqs}{suffix}), "
                f"exceeding allowed threshold {max_no_body_articles}"
            )

    repeated_start = max(start_block_counts.values(), default=0)
    if len(sorted_articles) >= 3 and repeated_start >= 3:
        errors.append(
            f"Structural split failure: {repeated_start} articles share the same start block "
            "(likely TOC page or TOC entry mismatch)"
        )
    if empty_articles >= 2 and max_span >= max(span_warn * 3, 30):
        errors.append(
            f"Structural split failure: {empty_articles} empty articles and max span {max_span} pages "
            "(likely tail-swallowing from wrong TOC anchors)"
        )

    covered = [
        (a.start_block, a.end_block)
        for a in arts.articles
        if a.start_block is not None and a.end_block is not None
    ]
    if covered:
        lo = min(s for s, _ in covered)
        for i, b in enumerate(doc.blocks):
            if (
                b.kind == "heading"
                and b.level == 1
                and i >= lo
                and not any(s <= i < e for s, e in covered)
            ):
                warnings.append(
                    f"Orphan lv1 heading outside all articles: p{b.gpage} {b.text[:40]}"
                )

    summary: dict[str, int | bool | str] = {
        "ok": not errors,
        "toc_entries": len(toc.entries) if toc else 0,
        "articles": len(sorted_articles),
        "errors": len(errors),
        "warnings": len(warnings),
        "no_body_articles": len(no_body_text),
        "max_page_span": max_span,
    }
    report = ValidationReport(
        errors=errors,
        warnings=warnings,
        no_body_text=no_body_text,
        summary=summary,
    )
    for err in errors:
        log.error("Validation error: %s", err)
    for warn in warnings:
        log.warning("Validation warning: %s", warn)
    if report.ok:
        log.info("Validation passed (%d warning(s))", len(warnings))
    return report
