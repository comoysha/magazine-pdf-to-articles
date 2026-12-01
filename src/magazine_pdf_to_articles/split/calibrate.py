"""Automatic printed-page to PDF-page offset calibration."""

from __future__ import annotations

from collections import Counter
from typing import NamedTuple

from magazine_pdf_to_articles.ir.document import DocumentIR

FRONT_SAMPLES = 15


class Calibration(NamedTuple):
    offset: int
    confidence: float
    samples: int
    used_fallback: bool


def calibrate_offset(
    doc: DocumentIR, fallback: int = 0, min_confidence: float = 0.5
) -> Calibration:
    """Estimate initial offset = mode(gpage - (printed - 1)) over front page labels."""
    labels = sorted(doc.page_labels, key=lambda pl: pl.gpage)[:FRONT_SAMPLES]
    offsets = [
        pl.gpage - (pl.printed - 1)
        for pl in labels
        if 0 < pl.printed <= doc.total_pages + 50
    ]
    if not offsets:
        return Calibration(fallback, 0.0, 0, True)
    counts = Counter(offsets)
    offset, count = counts.most_common(1)[0]
    conf = count / len(offsets)
    if conf < min_confidence:
        return Calibration(fallback, conf, len(offsets), True)
    return Calibration(offset, conf, len(offsets), False)
