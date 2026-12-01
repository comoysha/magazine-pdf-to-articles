"""Offset calibration, anchor matching registry, and article boundary splitting."""

from magazine_pdf_to_articles.split.anchors import (
    ANCHOR_REGISTRY,
    HIGH_CONFIDENCE,
    AnchorHit,
    find_anchor,
    first_block_on_page,
    register,
)
from magazine_pdf_to_articles.split.calibrate import Calibration, calibrate_offset
from magazine_pdf_to_articles.split.splitter import split_articles

__all__ = [
    "ANCHOR_REGISTRY",
    "AnchorHit",
    "Calibration",
    "HIGH_CONFIDENCE",
    "calibrate_offset",
    "find_anchor",
    "first_block_on_page",
    "register",
    "split_articles",
]
