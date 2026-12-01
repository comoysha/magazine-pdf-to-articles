"""Text normalization utilities for anchor matching and safe output filenames."""

from __future__ import annotations

import re
import unicodedata

_ILLEGAL_FILENAME = re.compile(r'[/\\:*?"<>\x00-\x1f]')


def normalize_text(text: str) -> str:
    """Collapse whitespace and strip zero-width / non-breaking spaces."""
    cleaned = (text or "").replace("\u200b", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def norm(text: str) -> str:
    """Aggressive normalization (NFKC + strip control chars/spaces + lower) for anchor matching."""
    cleaned = unicodedata.normalize("NFKC", text or "")
    cleaned = "".join(ch for ch in cleaned if unicodedata.category(ch)[0] != "C")
    return re.sub(r"\s+", "", cleaned).lower()


def safe_filename(text: str) -> str:
    """Replace filesystem-unsafe characters with hyphens."""
    return _ILLEGAL_FILENAME.sub("-", text).strip()


def headline(title: str) -> str:
    """Extract primary title before '|' when TOC encodes 'Main Title | Subtitle'."""
    return title.split("|", 1)[0].strip()
