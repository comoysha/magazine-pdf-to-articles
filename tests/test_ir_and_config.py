"""Tests for IR contracts and declarative profile loading."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from magazine_pdf_to_articles.config import Profile, default_profile, load_profile
from magazine_pdf_to_articles.ir import (
    Article,
    ArticleSet,
    Block,
    DocumentIR,
    ImageRef,
    PageLabel,
    TocEntry,
    TocIR,
)


def test_ir_strict_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        Block(kind="text", gpage=0, order=0, text="hi", unknown_field=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        TocEntry(ppage=1, column="Features", title="Test", extra_key="nope")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Profile(typo_field=True)  # type: ignore[call-arg]


def test_ir_round_trip(tmp_path: Path) -> None:
    doc = DocumentIR(
        profile="magazine",
        source_pdf="/tmp/sample.pdf",
        total_pages=5,
        producer="text_layer",
        page_labels=[PageLabel(gpage=2, printed=1)],
        blocks=[
            Block(kind="heading", level=1, gpage=2, order=0, text="Lead Story"),
            Block(kind="text", gpage=2, order=1, text="Body paragraph."),
            Block(
                kind="image",
                gpage=3,
                order=2,
                image=ImageRef(path="/tmp/fig1.png", caption="Figure 1"),
            ),
        ],
    )
    doc_path = tmp_path / "document_ir.json"
    doc.save(doc_path)
    assert DocumentIR.load(doc_path) == doc

    toc = TocIR(
        profile="magazine",
        toc_gpages=[1],
        entries=[TocEntry(ppage=1, column="Features", title="Lead Story", author="A. Writer")],
        extractor="heuristic",
    )
    toc_path = tmp_path / "toc_ir.json"
    toc.save(toc_path)
    assert TocIR.load(toc_path) == toc

    arts = ArticleSet(
        profile="magazine",
        articles=[
            Article(
                seq=1,
                column="Features",
                title="Lead Story",
                author="A. Writer",
                ppage=1,
                start_gpage=2,
                end_gpage=3,
                start_block=0,
                end_block=3,
                anchor_method="title_lv1",
                offset_used=2,
            )
        ],
    )
    arts_path = tmp_path / "articles.json"
    arts.save(arts_path)
    assert ArticleSet.load(arts_path) == arts


def test_zero_config_and_presets(tmp_path: Path) -> None:
    prof = default_profile()
    assert prof.route_policy == "auto"
    assert prof.name == "default"

    mag = load_profile("magazine")
    assert mag.toc.max_toc_pages == 2
    assert mag.ocr.backend == "vlm_ocr"

    news = load_profile("newspaper")
    assert news.split.promote_body_title is True
    assert news.skip_pages.digit_ratio >= 0.30

    custom = tmp_path / "custom.yaml"
    custom.write_text("name: custom\nroute_policy: force_ocr\n", encoding="utf-8")
    loaded = load_profile(custom)
    assert loaded.name == "custom"
    assert loaded.route_policy == "force_ocr"

    with pytest.raises(FileNotFoundError):
        load_profile("nonexistent_preset_xyz")
