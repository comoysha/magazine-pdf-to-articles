"""Unified Markdown renderer: DocumentIR + ArticleSet -> NN_Column | Title.md + relative assets/."""

from __future__ import annotations

import json
import logging
import re
import shutil
from pathlib import Path

from magazine_pdf_to_articles.ir.articles import Article, ArticleSet
from magazine_pdf_to_articles.ir.document import Block, DocumentIR
from magazine_pdf_to_articles.util.textnorm import headline, norm, safe_filename

log = logging.getLogger("magazine_pdf_to_articles")


def _article_blocks(doc: DocumentIR, a: Article) -> list[Block]:
    if a.start_block is not None and a.end_block is not None:
        return doc.blocks[a.start_block : a.end_block]
    return [b for b in doc.blocks if a.start_gpage <= b.gpage <= a.end_gpage]


def _block_md(
    b: Block,
    assets_dir: Path,
    out_dir: Path,
    counter: list[int],
    noise_res: list[re.Pattern],
) -> str | None:
    if b.kind == "image" and b.image is not None:
        src = Path(b.image.path)
        if not src.exists():
            return None
        counter[0] += 1
        ext = src.suffix.lstrip(".").lower() or "jpg"
        ext = "jpg" if ext in ("jpeg", "jpe") else ext
        assets_dir.mkdir(parents=True, exist_ok=True)
        dst = assets_dir / f"{counter[0]:02d}.{ext}"
        shutil.copyfile(src, dst)
        rel_path = dst.relative_to(out_dir).as_posix()
        line = f"![{counter[0]:02d}]({rel_path})"
        cap = b.image.caption
        return line + (f"\n\n*{cap}*" if cap else "")

    txt = (b.text or "").strip()
    if not txt or any(p.search(txt) for p in noise_res):
        return None
    if b.kind == "heading" and b.level == 2:
        return f"## {txt}"
    return txt.replace("\n", "  \n")


def render_markdown(
    doc: DocumentIR,
    arts: ArticleSet,
    out_dir: Path,
    noise_patterns: list[str] | None = None,
) -> tuple[Path, list[dict]]:
    """Render each split article into a clean Markdown file with portable relative image paths."""
    noise_res = [re.compile(p, re.I) for p in (noise_patterns or [])]
    out_dir.mkdir(parents=True, exist_ok=True)

    # Clean stale rendered markdown & assets while preserving _ir/ metadata if inside out_dir.
    for old_md in out_dir.glob("*.md"):
        old_md.unlink()
    old_assets = out_dir / "assets"
    if old_assets.exists():
        shutil.rmtree(old_assets)

    metadata: list[dict] = []
    for a in arts.articles:
        assets_dir = out_dir / "assets" / f"{a.seq:02d}"
        counter = [0]
        head = headline(a.title)
        h1_base = f"{a.title}: {a.body_title}" if a.body_title else a.title
        file_head = f"{head} - {a.body_title}" if a.body_title else head
        h1 = h1_base.replace("|", "—") if a.column else h1_base

        parts = [f"# {h1}"]
        if a.author:
            parts.append(f"*By {a.author}*")

        first_title_skipped = not a.column
        body_title_key = norm(a.body_title)[:10] if a.body_title else ""
        author_key = norm("by" + a.author) if a.author else ""
        author_skipped = False

        for b in _article_blocks(doc, a):
            if (
                not first_title_skipped
                and b.kind in ("text", "heading")
                and norm(b.text).startswith(norm(head)[:8])
            ):
                first_title_skipped = True
                continue
            if (
                body_title_key
                and b.kind == "heading"
                and b.level == 1
                and norm(b.text).startswith(body_title_key)
            ):
                continue
            if (
                not author_skipped
                and author_key
                and b.kind in ("text", "aside")
                and norm(b.text) == author_key
            ):
                author_skipped = True
                continue

            md = _block_md(b, assets_dir, out_dir, counter, noise_res)
            if md:
                parts.append(md)

        md_text = "\n\n".join(parts).strip() + "\n"
        fname = (
            f"{a.seq:02d}_{safe_filename(a.column)} | {safe_filename(file_head)}.md"
            if a.column
            else f"{a.seq:02d}_{safe_filename(file_head)}.md"
        )
        (out_dir / fname).write_text(md_text, encoding="utf-8")

        meta_entry = {
            "seq": a.seq,
            "filename": fname,
            "title": h1,
            "toc_title": a.title,
            "body_title": a.body_title,
            "column": a.column,
            "author": a.author,
            "ppage": a.ppage,
            "start_gpage": a.start_gpage,
            "end_gpage": a.end_gpage,
            "anchor_method": a.anchor_method,
            "image_count": counter[0],
            "warnings": a.warnings,
            "markdown": md_text,
        }
        metadata.append(meta_entry)
        log.info(
            "  %-52s p%2d-%-2d images=%2d",
            fname[:52],
            a.start_gpage,
            a.end_gpage,
            counter[0],
        )

    meta_for_disk = [{k: v for k, v in item.items() if k != "markdown"} for item in metadata]
    (out_dir / "article_metadata.json").write_text(
        json.dumps(meta_for_disk, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info("Rendered %d article(s) -> %s", len(arts.articles), out_dir)
    return out_dir, metadata
