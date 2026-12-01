"""End-to-end regression test on the bundled synthetic multi-column magazine PDF."""

import json
from pathlib import Path

from magazine_pdf_to_articles import ConvertOptions, convert_pdf

REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PDF = REPO_ROOT / "examples" / "sample_magazine.pdf"


def test_e2e_sample_magazine_zero_config_no_llm(tmp_path: Path) -> None:
    assert SAMPLE_PDF.is_file(), f"Missing sample PDF: {SAMPLE_PDF}"
    out_dir = tmp_path / "demo_out"

    result = convert_pdf(
        pdf=SAMPLE_PDF,
        out_dir=out_dir,
        options=ConvertOptions(
            profile="newspaper",
            no_llm=True,
            fail_on_validation_error=True,
        ),
    )

    assert result.route_probe.effective_route == "text_anchor"
    assert result.validation_report.ok is True
    assert result.validation_report.errors == []

    # Exactly 4 articles from the TOC; dense numeric table (gpage 5) was skipped.
    assert len(result.article_set.articles) == 4
    assert len(result.markdown_files) == 4
    assert not any(b.gpage == 5 for b in result.document_ir.blocks)

    # Article #1 drop-cap 'M' + hyphenated word restoration + embedded architecture figure
    a1_text = result.markdown_files[0].read_text(encoding="utf-8")
    assert "Modern document pipelines" in a1_text
    assert "compounding" in a1_text
    assert "![01](assets/01/01.png)" in a1_text
    assert (out_dir / "assets" / "01" / "01.png").is_file()

    # Article #2 masthead rescue + body-title promotion + chart extraction
    a2 = result.article_set.articles[1]
    assert a2.title == "SYSTEMS DESK"
    assert a2.body_title == "Why Single-Node Serialization Beats OOM"
    a2_text = result.markdown_files[1].read_text(encoding="utf-8")
    assert "# SYSTEMS DESK: Why Single-Node Serialization Beats OOM" in a2_text
    assert (out_dir / "assets" / "02" / "01.png").is_file()

    # IR & static preview checks
    report_json = json.loads(
        (out_dir / "_ir" / "validation_report.json").read_text(encoding="utf-8")
    )
    assert report_json["ok"] is True
    assert result.preview_html.is_file()
    assert result.preview_html.stat().st_size > 1000
