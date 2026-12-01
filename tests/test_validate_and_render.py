"""Tests for validation hard gates, portable relative links, and static HTML preview."""

from pathlib import Path

from magazine_pdf_to_articles.ir import Article, ArticleSet, Block, DocumentIR, TocEntry, TocIR
from magazine_pdf_to_articles.preflight.route import RouteProbe
from magazine_pdf_to_articles.render import render_markdown, render_preview_html
from magazine_pdf_to_articles.validate import validate_articles


def test_validate_catches_structural_failures(tmp_path: Path) -> None:
    doc = DocumentIR(
        profile="default",
        source_pdf="/tmp/a.pdf",
        total_pages=40,
        producer="text_layer",
        blocks=[
            Block(kind="heading", level=1, gpage=1, order=0, text="Article One"),
            Block(kind="text", gpage=1, order=1, text="Only block with text."),
        ],
    )
    toc = TocIR(
        profile="default",
        toc_gpages=[0],
        entries=[
            TocEntry(ppage=1, column="F", title="A1"),
            TocEntry(ppage=2, column="F", title="A2"),
            TocEntry(ppage=3, column="F", title="A3"),
            TocEntry(ppage=4, column="F", title="Missing From Split"),
        ],
        extractor="heuristic",
    )
    arts = ArticleSet(
        profile="default",
        articles=[
            Article(seq=1, column="F", title="A1", ppage=1, start_gpage=1, end_gpage=1, start_block=0, end_block=0),
            Article(seq=2, column="F", title="A2", ppage=2, start_gpage=1, end_gpage=1, start_block=0, end_block=0),
            Article(seq=3, column="F", title="A3", ppage=3, start_gpage=1, end_gpage=39, start_block=0, end_block=2),
        ],
    )
    rep = validate_articles(doc, toc, arts, span_warn=12, max_no_body_articles=0)
    assert rep.ok is False
    assert any("Unlanded TOC entry" in e for e in rep.errors)
    assert any("share the same start block" in e for e in rep.errors)
    assert any("tail-swallowing" in e for e in rep.errors)
    assert any("Body quality failed" in e for e in rep.errors)


def test_render_relative_images_and_preview_html(tmp_path: Path) -> None:
    img_src = tmp_path / "src_img.png"
    img_src.write_bytes(b"\x89PNG\r\n\x1a\nfake")

    doc = DocumentIR(
        profile="default",
        source_pdf="/tmp/a.pdf",
        total_pages=2,
        producer="text_layer",
        blocks=[
            Block(kind="heading", level=1, gpage=1, order=0, text="Hello World"),
            Block(kind="text", gpage=1, order=1, text="First paragraph."),
            Block(kind="image", gpage=1, order=2, image={"path": str(img_src), "caption": ""}),
        ],
    )
    toc = TocIR(
        profile="default",
        toc_gpages=[0],
        entries=[TocEntry(ppage=1, column="Features", title="Hello World", author="Ada")],
        extractor="heuristic",
    )
    arts = ArticleSet(
        profile="default",
        articles=[
            Article(
                seq=1,
                column="Features",
                title="Hello World",
                author="Ada",
                ppage=1,
                start_gpage=1,
                end_gpage=1,
                start_block=0,
                end_block=3,
                anchor_method="title_lv1",
            )
        ],
    )
    out_dir = tmp_path / "out"
    _, meta = render_markdown(doc, arts, out_dir)
    md_file = out_dir / meta[0]["filename"]
    md_text = md_file.read_text(encoding="utf-8")
    assert "![01](assets/01/01.png)" in md_text
    assert str(tmp_path) not in md_text

    rep = validate_articles(doc, toc, arts)
    probe = RouteProbe("v1", "pass", "text_anchor", "ok", {}, {})
    html = render_preview_html(out_dir, meta, rep, probe, toc)
    html_text = html.read_text(encoding="utf-8")
    assert "Hello World" in html_text
    assert "Validation Passed" in html_text
