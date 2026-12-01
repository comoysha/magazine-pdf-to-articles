"""Tests for Tier 1 text-layer extraction primitives."""

from pathlib import Path

import pymupdf as fitz

from magazine_pdf_to_articles.config import load_profile
from magazine_pdf_to_articles.extract.textlayer import extract_text_layer


def test_textlayer_dropcap_masthead_dehyphenation_and_skip_pages(tmp_path: Path) -> None:
    pdf_path = tmp_path / "layout.pdf"
    doc = fitz.open()

    # Page 0: masthead rescue + side-by-side headers + drop-cap + hyphenation
    p0 = doc.new_page(width=612, height=792)
    p0.insert_text((48, 30), "RETIREMENT", fontsize=17)
    p0.insert_text((340, 30), "MAILBAG", fontsize=17)
    p0.insert_text((555, 28), "4", fontsize=9.5)
    p0.insert_text((48, 120), "T", fontsize=34)
    p0.insert_textbox(
        fitz.Rect(71, 92, 290, 260),
        "he pipeline handles com-\npounding complexity across columns.",
        fontsize=10.0,
    )

    # Page 1: dense numeric table matching digit_ratio >= 0.30
    p1 = doc.new_page(width=612, height=792)
    rows = "\n".join(
        f"10{i:02d}  {200+i}.{i%9}  +{1+i%3}.{i%8}%  {5000+i*17}  0.{80+i%15:02d}"
        for i in range(25)
    )
    p1.insert_textbox(fitz.Rect(48, 80, 560, 700), rows, fontname="cour", fontsize=10)

    doc.save(pdf_path)
    doc.close()

    prof = load_profile("newspaper")
    doc_ir = extract_text_layer(pdf_path, prof, tmp_path / "imgs")

    headings = [b.text for b in doc_ir.blocks if b.kind == "heading" and b.gpage == 0]
    assert "RETIREMENT" in headings
    assert "MAILBAG" in headings
    assert any(pl.gpage == 0 and pl.printed == 4 for pl in doc_ir.page_labels)

    texts = " ".join(b.text for b in doc_ir.blocks if b.kind == "text" and b.gpage == 0)
    assert "The pipeline handles compounding complexity across columns." in texts
    # Page 1 dense numeric table must be completely skipped.
    assert not any(b.gpage == 1 for b in doc_ir.blocks)
