"""Tests for route preflight probing and fail-open low-res VLM page classification."""

import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from magazine_pdf_to_articles.config import default_profile
from magazine_pdf_to_articles.preflight import (
    PageClassification,
    filter_toc_pages,
    resolve_effective_route,
)


def test_page_classification_fail_open_semantics() -> None:
    assert PageClassification(0, "advertisement", 0.96, False, "ad").needs_ocr is False
    assert PageClassification(1, "masthead", 0.92, False, "staff").needs_ocr is False
    assert PageClassification(2, "illustration", 0.95, False, "cartoon").needs_ocr is False
    assert PageClassification(3, "puzzle", 0.91, False, "crossword").needs_ocr is False
    # Low confidence or fallback or body text MUST fail open to OCR/extraction.
    assert PageClassification(4, "advertisement", 0.65, False, "blurry").needs_ocr is True
    assert PageClassification(5, "illustration", 0.95, True, "has prose").needs_ocr is True
    assert PageClassification(6, "article", 0.95, True, "prose").needs_ocr is True
    assert PageClassification(7, "other", 0.95, False, "err", source="fallback").needs_ocr is True


def test_filter_toc_pages_caps_and_orders() -> None:
    cls = {
        0: PageClassification(0, "cover", 0.99, False, "cover"),
        1: PageClassification(1, "toc", 0.85, False, "toc 1"),
        2: PageClassification(2, "toc", 0.95, False, "toc 2"),
        3: PageClassification(3, "toc", 0.70, False, "weak"),
    }
    assert filter_toc_pages(cls, max_toc_pages=2) == [1, 2]
    assert filter_toc_pages(cls, max_toc_pages=1) == [2]


def test_route_probe_text_vs_scanned(tmp_path: Path) -> None:
    prof = default_profile()

    # 1) Born-digital PDF -> text_anchor
    text_pdf = tmp_path / "digital.pdf"
    doc = fitz.open()
    for i in range(6):
        page = doc.new_page()
        page.insert_text((48, 80), f"Headline Number {i}", fontsize=20)
        page.insert_textbox(
            fitz.Rect(48, 120, 540, 700),
            ("Reliable document parsing depends on clean structural separation. " * 20),
            fontsize=10.5,
        )
    doc.save(text_pdf)
    doc.close()

    probe_digital = resolve_effective_route(prof, text_pdf, cache_dir=tmp_path / "cache")
    assert probe_digital.decision == "pass"
    assert probe_digital.effective_route == "text_anchor"

    # 2) Image-only scanned PDF -> ocr
    scan_pdf = tmp_path / "scanned.pdf"
    img = Image.new("RGB", (400, 600), (240, 240, 240))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()
    doc2 = fitz.open()
    for _ in range(4):
        page = doc2.new_page(width=400, height=600)
        page.insert_image(fitz.Rect(0, 0, 400, 600), stream=raw)
    doc2.save(scan_pdf)
    doc2.close()

    probe_scan = resolve_effective_route(prof, scan_pdf, cache_dir=tmp_path / "cache")
    assert probe_scan.decision == "fail"
    assert probe_scan.effective_route == "ocr"
