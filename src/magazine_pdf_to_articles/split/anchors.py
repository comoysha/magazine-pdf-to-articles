"""Named anchor strategy registry for locating article start blocks."""

from __future__ import annotations

import re
from typing import Callable, NamedTuple

from magazine_pdf_to_articles.ir.document import Block
from magazine_pdf_to_articles.util.textnorm import norm


class AnchorHit(NamedTuple):
    block_index: int
    block: Block
    method: str


class _Ctx(NamedTuple):
    head_norm: str
    author_norm: str
    center: int


AnchorFn = Callable[[_Ctx, Block, str], bool]
ANCHOR_REGISTRY: dict[str, AnchorFn] = {}


def register(name: str):
    def deco(fn: AnchorFn) -> AnchorFn:
        ANCHOR_REGISTRY[name] = fn
        return fn

    return deco


_DECOR = re.compile(r"^[^0-9a-z\u4e00-\u9fff]+")
_LEADING_ARTICLES = ("the",)


def _title_keys(value: str) -> tuple[tuple[str, bool], ...]:
    keys = [(value, False)]
    for article in _LEADING_ARTICLES:
        if value.startswith(article) and len(value) - len(article) >= 3:
            keys.append((value[len(article) :], True))
            break
    return tuple(dict.fromkeys(keys))


def _prefix_hit(left: str, right: str) -> bool:
    k = min(len(left), len(right), 12)
    return len(left) >= 3 and k >= 3 and (
        left[:k] == right[:k] or left in right or right.startswith(left)
    )


def _article_prefix_hit(left: str, right: str) -> bool:
    k = min(len(left), len(right), 12)
    return len(left) >= 3 and k >= 3 and (left[:k] == right[:k] or right.startswith(left))


def _title_hit(ctx: _Ctx, bn: str) -> bool:
    hn = ctx.head_norm
    bn = _DECOR.sub("", bn)
    for h, h_art in _title_keys(hn):
        for b, b_art in _title_keys(bn):
            if h_art or b_art:
                if _article_prefix_hit(h, b):
                    return True
            elif _prefix_hit(h, b):
                return True
    return False


@register("title_lv1")
def _title_lv1(ctx: _Ctx, b: Block, bn: str) -> bool:
    return b.kind == "heading" and b.level == 1 and _title_hit(ctx, bn)


@register("author")
def _author(ctx: _Ctx, b: Block, bn: str) -> bool:
    return bool(ctx.author_norm) and b.gpage >= ctx.center - 1 and (
        ctx.author_norm in bn or bn.startswith(ctx.author_norm)
    )


@register("title_any")
def _title_any(ctx: _Ctx, b: Block, bn: str) -> bool:
    return _title_hit(ctx, bn)


@register("page_lv1")
def _page_lv1(ctx: _Ctx, b: Block, bn: str) -> bool:
    return b.kind == "heading" and b.level == 1 and b.gpage >= ctx.center


HIGH_CONFIDENCE = frozenset({"title_lv1", "author"})


def find_anchor(
    blocks: list[Block],
    head: str,
    author: str,
    center: int,
    priority: list[str],
    exclude_gpages: set[int],
    window_lo: int = 2,
    window_hi: int = 4,
) -> AnchorHit | None:
    """Find the highest-priority anchor inside [center - window_lo, center + window_hi]."""
    ctx = _Ctx(norm(head), norm("by" + author) if author else "", center)
    lo, hi = center - window_lo, center + window_hi
    hits: dict[str, AnchorHit] = {}
    for i, b in enumerate(blocks):
        if b.gpage < lo or b.gpage > hi or b.gpage in exclude_gpages:
            continue
        if b.kind not in ("text", "heading"):
            continue
        bn = norm(b.text)
        if len(bn) < 3:
            continue
        for name in priority:
            if name in hits:
                continue
            if ANCHOR_REGISTRY[name](ctx, b, bn):
                hits[name] = AnchorHit(i, b, name)
        if priority and priority[0] in hits:
            break
    for name in priority:
        if name in hits:
            return hits[name]
    return None


def first_block_on_page(blocks: list[Block], gpage: int) -> AnchorHit | None:
    """Fallback anchor: first block appearing on a predicted PDF page."""
    for i, b in enumerate(blocks):
        if b.gpage == gpage:
            return AnchorHit(i, b, "page-first")
    return None
