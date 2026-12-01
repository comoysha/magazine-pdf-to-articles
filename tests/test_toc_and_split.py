"""Tests for TOC locator, offset calibration, anchor registry, and article splitting."""

from magazine_pdf_to_articles.config import Profile, TocCfg, load_profile
from magazine_pdf_to_articles.ir import Block, DocumentIR, PageLabel, TocEntry, TocIR
from magazine_pdf_to_articles.split import calibrate_offset, split_articles
from magazine_pdf_to_articles.toc import exclude_pseudo_pages, locate_toc_pages


def test_toc_locate_suppresses_phones_pseudo_tocs_and_bridges_blanks() -> None:
    doc = DocumentIR(
        profile="magazine",
        source_pdf="/tmp/x.pdf",
        total_pages=10,
        producer="text_layer",
        blocks=[
            Block(kind="heading", level=1, gpage=0, order=0, text="Cover Story"),
            Block(
                kind="text",
                gpage=1,
                order=1,
                text="CONTENTS\n02 Alpha Feature\n04 Beta Essay\n06 Gamma Notes",
            ),
            # gpage 2 is blank/ad (no blocks)
            Block(
                kind="text",
                gpage=3,
                order=2,
                text="08 Delta Dispatch\n10 Epsilon Review",
            ),
            Block(
                kind="text",
                gpage=4,
                order=3,
                text="Index of Companies\nAcme 12\nBeta 13\nGamma 14\nDelta 15\nZeta 16",
            ),
            Block(
                kind="text",
                gpage=5,
                order=4,
                text="Office Tel.: 555-019-2834\n1250 Main Street 400\nCall 555-014-9901",
            ),
        ],
    )
    cfg = TocCfg(max_toc_pages=2, pseudo_toc_patterns=[r"index of companies"])
    picked = locate_toc_pages(doc, cfg)
    assert picked == [1, 3]
    assert exclude_pseudo_pages(doc, [1, 4], cfg) == [1]


def test_split_rescue_collision_and_body_title_promotion() -> None:
    # Build synthetic DocumentIR testing:
    # 1) Page labels yielding offset +2
    # 2) Column masthead ('SYSTEMS DESK') + distinct lv1 body title promotion
    # 3) Long-range rescue across skipped numeric pages
    # 4) Same-page collision resolved to late heading
    doc = DocumentIR(
        profile="newspaper",
        source_pdf="/tmp/x.pdf",
        total_pages=12,
        producer="text_layer",
        page_labels=[
            PageLabel(gpage=3, printed=2),
            PageLabel(gpage=8, printed=7),
        ],
        blocks=[
            Block(kind="text", gpage=1, order=0, text="CONTENTS\n02 SYSTEMS DESK\n07 Late Feature"),
            # gpage 3 (printed 2): column masthead + true headline + body
            Block(kind="heading", level=1, gpage=3, order=1, text="SYSTEMS DESK"),
            Block(kind="heading", level=1, gpage=3, order=2, text="Why Serialization Beats OOM"),
            Block(kind="text", gpage=3, order=3, text="Body prose for systems desk."),
            # gpage 4-6 skipped data pages (no blocks); gpage 8..9 far jump rescued via title_lv1
            Block(kind="heading", level=1, gpage=9, order=4, text="Late Feature"),
            Block(kind="text", gpage=9, order=5, text="Rescued feature prose."),
            # Same-page collision on gpage 10: two entries both pointing to printed 9
            Block(kind="heading", level=1, gpage=10, order=6, text="First Short Item"),
            Block(kind="text", gpage=10, order=7, text="First item text."),
            Block(kind="heading", level=1, gpage=10, order=8, text="Second Short Item"),
            Block(kind="text", gpage=10, order=9, text="Second item text."),
        ],
    )
    toc = TocIR(
        profile="newspaper",
        toc_gpages=[1],
        entries=[
            TocEntry(ppage=2, column="Columns", title="SYSTEMS DESK"),
            TocEntry(ppage=7, column="Features", title="Late Feature"),
            TocEntry(ppage=9, column="Briefs", title="First Short Item"),
            TocEntry(ppage=9, column="Briefs", title="Unmatched Sidebar"),
        ],
        extractor="heuristic",
    )
    prof: Profile = load_profile("newspaper")
    calib = calibrate_offset(doc, fallback=0)
    assert calib.offset == 2

    arts = split_articles(doc, toc, prof, calib.offset)
    assert len(arts.articles) == 4
    assert arts.articles[0].body_title == "Why Serialization Beats OOM"
    assert arts.articles[1].start_gpage == 9
    assert arts.articles[2].start_block == 6
    assert arts.articles[3].start_block == 8
