"""TOC-driven article boundary splitting with drift guard, collision resolution, and rescue."""

from __future__ import annotations

import logging

from magazine_pdf_to_articles.config.models import Profile
from magazine_pdf_to_articles.ir.articles import Article, ArticleSet
from magazine_pdf_to_articles.ir.document import DocumentIR
from magazine_pdf_to_articles.ir.toc import TocIR
from magazine_pdf_to_articles.split.anchors import (
    HIGH_CONFIDENCE,
    AnchorHit,
    find_anchor,
    first_block_on_page,
)
from magazine_pdf_to_articles.util.textnorm import headline, norm

log = logging.getLogger("magazine_pdf_to_articles")


def _is_masthead(text: str) -> bool:
    """Detect letter-spaced mastheads (e.g. 'I N T E R N A T I O N A L')."""
    toks = text.split()
    return len(toks) >= 4 and sum(1 for t in toks if len(t) == 1) / len(toks) > 0.6


def _find_body_title(doc: DocumentIR, a: Article) -> str:
    """Promote the real body headline when the TOC only gives a column name."""
    if a.start_block is None or a.end_block is None:
        return ""
    target_gpage = a.start_gpage
    if "+lead-page" in a.anchor_method:
        pages = sorted(
            {
                b.gpage
                for b in doc.blocks[a.start_block : a.end_block]
                if b.gpage > a.start_gpage
            }
        )
        for gp in pages:
            body_chars = sum(
                len(b.text.strip())
                for b in doc.blocks[a.start_block : a.end_block]
                if b.gpage == gp and b.kind in ("text", "aside")
            )
            if body_chars >= 120:
                target_gpage = gp
                break

    heading_counts: dict[str, int] = {}
    for b in doc.blocks:
        if b.kind == "heading" and b.level == 1 and b.text.strip():
            key = norm(b.text)
            heading_counts[key] = heading_counts.get(key, 0) + 1

    title_key = norm(a.title)[:10]
    for b in doc.blocks[a.start_block : a.end_block]:
        if b.kind != "heading" or b.level != 1 or b.gpage != target_gpage:
            continue
        txt = (b.text or "").strip()
        if not txt or _is_masthead(txt):
            continue
        if heading_counts.get(norm(txt), 0) >= 3:
            continue
        if title_key and norm(txt).startswith(title_key):
            continue
        return txt
    return ""


def _has_body_text(doc: DocumentIR, start: int, end: int) -> bool:
    for b in doc.blocks[max(0, start) : max(0, end)]:
        if b.kind in ("text", "aside") and b.text.strip():
            return True
    return False


def _postposed_title_start(doc: DocumentIR, start: int, floor: int) -> int | None:
    if start <= 0 or start >= len(doc.blocks):
        return None
    gpage = doc.blocks[start].gpage
    first_body: int | None = None
    i = start - 1
    while i >= max(0, floor) and doc.blocks[i].gpage == gpage:
        b = doc.blocks[i]
        if b.kind in ("text", "aside") and b.text.strip():
            first_body = i
        elif first_body is not None and b.kind == "image":
            first_body = i
        i -= 1
    return first_body


def _labeled_center_gpage(doc: DocumentIR, ppage: int, predicted: int) -> tuple[int, bool]:
    printed_by_gpage: dict[int, set[int]] = {}
    for pl in doc.page_labels:
        printed_by_gpage.setdefault(pl.gpage, set()).add(pl.printed)
    candidates = [
        pl.gpage
        for pl in doc.page_labels
        if pl.printed == ppage and len(printed_by_gpage[pl.gpage]) <= 2
    ]
    if not candidates:
        return predicted, False
    return min(candidates, key=lambda g: (abs(g - predicted), g)), True


def _leading_image_page(
    doc: DocumentIR, center: int, anchor: AnchorHit
) -> AnchorHit | None:
    if anchor.block.gpage != center + 1:
        return None
    page = [(i, b) for i, b in enumerate(doc.blocks) if b.gpage == center]
    if not page or not any(b.kind == "image" for _, b in page):
        return None
    furniture_chars = sum(
        len(b.text.strip()) for _, b in page if b.kind in ("text", "heading", "aside")
    )
    if furniture_chars > 120:
        return None
    i, block = page[0]
    return AnchorHit(i, block, "page-first")


def _same_page_collision_reanchors(
    doc: DocumentIR, block_index: int, count: int
) -> list[AnchorHit]:
    gpage = doc.blocks[block_index].gpage
    headings: list[AnchorHit] = []
    for i in range(block_index + 1, len(doc.blocks)):
        b = doc.blocks[i]
        if b.gpage != gpage:
            if b.gpage > gpage:
                break
            continue
        if b.kind != "heading" or b.level != 1:
            continue
        if any(
            nxt.gpage == gpage and nxt.kind in ("text", "aside") and nxt.text.strip()
            for nxt in doc.blocks[i + 1 :]
        ):
            headings.append(AnchorHit(i, b, "page_lv1"))
    return headings[-count:] if len(headings) >= count else []


def _repair_postposed_title_body(doc: DocumentIR, articles: list[Article]) -> None:
    for idx, a in enumerate(articles):
        if a.start_block is None or a.end_block is None:
            continue
        if not a.anchor_method.startswith("title_"):
            continue
        if _has_body_text(doc, a.start_block, a.end_block):
            continue
        floor = (
            articles[idx - 1].start_block
            if idx > 0 and articles[idx - 1].start_block is not None
            else 0
        )
        new_start = _postposed_title_start(doc, a.start_block, floor)
        if new_start is None or new_start >= a.start_block:
            continue
        if idx > 0:
            prev = articles[idx - 1]
            if prev.end_block is not None and prev.end_block >= a.start_block:
                prev.end_block = new_start
        a.warnings.append(
            f"Postposed title layout: moved start back from block {a.start_block} to {new_start}"
        )
        a.start_block = new_start
        a.start_gpage = doc.blocks[new_start].gpage


def split_articles(
    doc: DocumentIR, toc: TocIR, prof: Profile, init_offset: int
) -> ArticleSet:
    """Anchor every TOC entry onto DocumentIR blocks and split clean article spans."""
    cfg = prof.split
    entries = sorted(toc.entries, key=lambda e: e.ppage)
    exclude = set(toc.toc_gpages)
    running_off = init_offset
    located: list[tuple] = []
    unlocated: list[tuple] = []

    for e in entries:
        predicted = e.ppage - 1 + running_off
        center, center_from_label = _labeled_center_gpage(doc, e.ppage, predicted)
        hit = find_anchor(
            doc.blocks,
            headline(e.title),
            e.author,
            center,
            priority=cfg.anchors_priority,
            exclude_gpages=exclude,
            window_lo=cfg.window_lo,
            window_hi=cfg.window_hi,
        )
        chosen, how, warn = None, None, None
        if hit:
            off = hit.block.gpage - (e.ppage - 1)
            if center_from_label or abs(off - running_off) <= cfg.drift:
                chosen, how = hit, hit.method
                if hit.method in HIGH_CONFIDENCE:
                    running_off = off
                lead = _leading_image_page(doc, center, hit)
                if lead:
                    chosen, how = lead, f"{hit.method}+lead-page"
            else:
                warn = (
                    f"Anchor {hit.method} jumped offset {off:+d} vs {running_off:+d}; "
                    "rejected and fell back to prediction"
                )
                how = f"{hit.method}?->predict"

        if chosen is None:
            direct = e.ppage - 1
            fb = (
                first_block_on_page(doc.blocks, center)
                or first_block_on_page(doc.blocks, direct)
                or first_block_on_page(doc.blocks, center + 1)
            )
            if fb:
                chosen, how = fb, how or "page-first"

        if chosen:
            off = chosen.block.gpage - (e.ppage - 1)
            located.append((e, chosen, off, how, warn))
        else:
            log.warning("Unlocated TOC entry p%d [%s] %s", e.ppage, e.column, headline(e.title))
            unlocated.append((e, center))

    if prof.skip_blank_pages and unlocated:
        nonblank = {b.gpage for b in doc.blocks}
        is_blank = lambda g: 0 <= g < doc.total_pages and g not in nonblank
        dropped = [e for e, center in unlocated if is_blank(center) and is_blank(center + 1)]
        if dropped:
            drop_keys = {(e.title, e.ppage) for e in dropped}
            toc.entries[:] = [
                e for e in toc.entries if (e.title, e.ppage) not in drop_keys
            ]

    if unlocated:
        still: list[tuple] = []
        for e, center in sorted(unlocated, key=lambda x: x[0].ppage):
            lb = max((t[1].block.gpage for t in located if t[0].ppage <= e.ppage), default=0)
            hit = find_anchor(
                doc.blocks,
                headline(e.title),
                e.author,
                lb,
                priority=["title_lv1", "author"],
                exclude_gpages=exclude,
                window_lo=0,
                window_hi=doc.total_pages,
            )
            if hit and hit.block.gpage >= lb:
                off = hit.block.gpage - (e.ppage - 1)
                located.append(
                    (e, hit, off, f"{hit.method}@rescue", "Long-range rescue re-anchor")
                )
            else:
                still.append((e, center))
        unlocated = still

    by_block: dict[int, list[int]] = {}
    for idx, t in enumerate(located):
        by_block.setdefault(t[1].block_index, []).append(idx)

    for bi, idxs in by_block.items():
        if len(idxs) < 2:
            continue
        same_ppage = len({located[i][0].ppage for i in idxs}) == 1
        strong = [
            i
            for i in idxs
            if located[i][1].method in HIGH_CONFIDENCE or located[i][1].method == "title_any"
        ]
        weak = [i for i in idxs if i not in strong]
        if same_ppage and len(strong) == 1 and weak:
            replacements = _same_page_collision_reanchors(doc, bi, len(weak))
            if replacements:
                for i, replacement in zip(weak, replacements):
                    e, _hit, _off, how, warn = located[i]
                    located[i] = (
                        e,
                        replacement,
                        replacement.block.gpage - (e.ppage - 1),
                        f"{how}->collision-late-heading",
                        warn,
                    )
                continue

        idxs.sort(key=lambda i: located[i][0].ppage)
        winner = located[idxs[-1]]
        for i in idxs[:-1]:
            e, hit, off, how, warn = located[i]
            center = e.ppage - 1 + (winner[2] if winner[2] is not None else running_off)
            fb = first_block_on_page(doc.blocks, center) or first_block_on_page(
                doc.blocks, center + 1
            )
            if fb and fb.block_index != bi:
                located[i] = (
                    e,
                    fb,
                    fb.block.gpage - (e.ppage - 1),
                    f"{how}->collision-predict",
                    warn,
                )
            else:
                located[i] = (
                    e,
                    hit,
                    off,
                    how,
                    (warn or "") + "; collided with next article and could not back off",
                )

    located.sort(key=lambda t: (t[1].block.gpage, t[1].block_index))
    starts_bi = [t[1].block_index for t in located]

    articles: list[Article] = []
    for i, (e, hit, off, how, warn) in enumerate(located):
        nxt_gpage = located[i + 1][1].block.gpage if i + 1 < len(located) else doc.total_pages
        end_gpage = max(hit.block.gpage, nxt_gpage - 1)
        end_block = starts_bi[i + 1] if i + 1 < len(located) else len(doc.blocks)
        warnings = [warn] if warn else []
        if i + 1 < len(located) and located[i + 1][1].block_index == hit.block_index:
            warnings.append("Shared start block with next article; this entry will be empty")
        span = end_gpage - hit.block.gpage + 1
        if span >= cfg.span_warn:
            warnings.append(
                f"Spans {span} pages (p{hit.block.gpage}-{end_gpage}); may include unlisted section"
            )
        articles.append(
            Article(
                seq=i + 1,
                column=e.column,
                title=e.title,
                author=e.author,
                ppage=e.ppage,
                start_gpage=hit.block.gpage,
                end_gpage=end_gpage,
                start_block=hit.block_index,
                end_block=end_block,
                anchor_method=how or "",
                offset_used=off,
                warnings=warnings,
            )
        )

    if cfg.repair_postposed_title_body:
        _repair_postposed_title_body(doc, articles)
    if cfg.promote_body_title:
        for a in articles:
            bt = _find_body_title(doc, a)
            if bt:
                a.body_title = bt
                log.info("  Promoted body title #%02d: %s -> %s", a.seq, a.title, bt)

    return ArticleSet(profile=doc.profile, articles=articles)
