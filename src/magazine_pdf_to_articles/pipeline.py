"""End-to-end conversion pipeline orchestrating preflight, extraction, TOC, split, validation, and render."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from magazine_pdf_to_articles.config.loader import load_profile
from magazine_pdf_to_articles.config.models import Profile
from magazine_pdf_to_articles.extract import get_backend
from magazine_pdf_to_articles.extract.textlayer import extract_text_layer
from magazine_pdf_to_articles.ir.articles import ArticleSet
from magazine_pdf_to_articles.ir.document import DocumentIR
from magazine_pdf_to_articles.ir.toc import TocIR
from magazine_pdf_to_articles.llm.client import VisionLLMClient
from magazine_pdf_to_articles.preflight.page_classify import (
    IMAGE_PRESERVE_TYPES,
    PageClassification,
    classify_pages,
    filter_toc_pages,
)
from magazine_pdf_to_articles.preflight.route import RouteProbe, resolve_effective_route
from magazine_pdf_to_articles.render.markdown import render_markdown
from magazine_pdf_to_articles.render.preview import render_preview_html
from magazine_pdf_to_articles.split.calibrate import calibrate_offset
from magazine_pdf_to_articles.split.splitter import split_articles
from magazine_pdf_to_articles.toc.extract import (
    extract_toc_heuristic,
    extract_toc_llm,
    load_toc_json,
)
from magazine_pdf_to_articles.toc.locate import exclude_pseudo_pages, locate_toc_pages
from magazine_pdf_to_articles.toc.render import render_toc_pages
from magazine_pdf_to_articles.validate.checks import ValidationReport, validate_articles

log = logging.getLogger("magazine_pdf_to_articles")


@dataclass
class ConvertOptions:
    profile: str | Path | None = None
    no_llm: bool = False
    ocr_backend: str | None = None
    toc_json: Path | None = None
    work_dir: Path | None = None
    fail_on_validation_error: bool = False


@dataclass
class ConvertResult:
    out_dir: Path
    ir_dir: Path
    route_probe: RouteProbe
    document_ir: DocumentIR
    toc_ir: TocIR
    article_set: ArticleSet
    validation_report: ValidationReport
    preview_html: Path
    markdown_files: list[Path]


def _run_preflight_classification(
    pdf: Path,
    prof: Profile,
    route: str,
    ir_dir: Path,
    client: VisionLLMClient,
) -> dict[int, PageClassification]:
    pages: list[int] | None = None
    if route == "text_anchor":
        pages = list(range(prof.toc.llm_locate_pages))
    classifications = classify_pages(
        pdf=pdf,
        client=client,
        cfg=prof.preflight,
        pages=pages,
        cache_dir=ir_dir / "cache",
    )
    (ir_dir / "page_classifications.json").write_text(
        json.dumps(
            [classifications[p].model_dump() for p in sorted(classifications)],
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return classifications


def convert_pdf(
    pdf: Path, out_dir: Path, options: ConvertOptions | None = None
) -> ConvertResult:
    """Convert a magazine PDF into per-article Markdown files, extracted assets, IR, and HTML preview."""
    opts = options or ConvertOptions()
    pdf = pdf.resolve()
    if not pdf.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf}")

    prof = load_profile(opts.profile)
    out_dir = out_dir.resolve()
    ir_dir = out_dir / "_ir"
    work_dir = (opts.work_dir or (ir_dir / "work")).resolve()
    ir_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1. Route probe
    route_probe = resolve_effective_route(prof, pdf, cache_dir=ir_dir / "cache")
    (ir_dir / "route_probe.json").write_text(
        json.dumps(route_probe.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    log.info(
        "Route probe: decision=%s effective_route=%s (%s)",
        route_probe.decision,
        route_probe.effective_route,
        route_probe.reason,
    )

    # 2. Low-res VLM preflight (optional, fail-open)
    llm_active = (not opts.no_llm) and VisionLLMClient.is_configured()
    if not opts.no_llm and not llm_active:
        log.info(
            "No LLM_API_KEY/OPENAI_API_KEY configured; falling back to heuristic mode "
            "(set LLM_API_KEY to enable Vision LLM page preflight & TOC extraction)."
        )

    client: VisionLLMClient | None = VisionLLMClient() if llm_active else None
    classifications: dict[int, PageClassification] = {}
    if client and prof.preflight.enabled:
        if route_probe.effective_route == "ocr" or prof.toc.use_preflight_toc:
            classifications = _run_preflight_classification(
                pdf, prof, route_probe.effective_route, ir_dir, client
            )

    # 3. Frontend extraction -> DocumentIR
    if route_probe.effective_route == "text_anchor":
        thr = prof.preflight.confidence_threshold
        skip_gpages = {
            p
            for p, cls in classifications.items()
            if cls.source == "llm"
            and cls.type in ("advertisement", "masthead")
            and cls.confidence >= thr
            and not cls.has_body_text
        }
        preserve_gpages = {
            p
            for p, cls in classifications.items()
            if cls.source == "llm"
            and cls.type in IMAGE_PRESERVE_TYPES
            and cls.confidence >= thr
            and not cls.has_body_text
        }
        doc_ir = extract_text_layer(
            pdf,
            prof,
            images_dir=work_dir / "images",
            skip_gpages=skip_gpages,
            preserve_image_gpages=preserve_gpages,
        )
    else:
        backend_name = opts.ocr_backend or prof.ocr.backend
        backend = get_backend(backend_name)
        doc_ir = backend.extract_to_document_ir(
            pdf, work_dir, prof, classifications=classifications or None
        )
    doc_ir.save(ir_dir / "document_ir.json")

    # 4. TOC localization & extraction -> TocIR
    if opts.toc_json is not None:
        toc_ir = load_toc_json(opts.toc_json, prof)
    else:
        toc_gpages: list[int] = []
        if classifications and prof.toc.use_preflight_toc:
            visual_tocs = filter_toc_pages(classifications, prof.toc.max_toc_pages)
            toc_gpages = exclude_pseudo_pages(doc_ir, visual_tocs, prof.toc)
        if not toc_gpages:
            toc_gpages = locate_toc_pages(doc_ir, prof.toc)

        if client is not None:
            pngs = render_toc_pages(pdf, toc_gpages, work_dir / "toc_images")
            toc_ir = extract_toc_llm(pngs, toc_gpages, prof, client)
        else:
            toc_ir = extract_toc_heuristic(doc_ir, toc_gpages, prof)
    toc_ir.save(ir_dir / "toc_ir.json")

    # 5. Calibrate & split -> ArticleSet
    calib = calibrate_offset(
        doc_ir,
        fallback=prof.split.offset_fallback,
        min_confidence=prof.split.calibrate_min_confidence,
    )
    log.info(
        "Offset calibration: offset=%+d confidence=%.2f samples=%d fallback=%s",
        calib.offset,
        calib.confidence,
        calib.samples,
        calib.used_fallback,
    )
    article_set = split_articles(doc_ir, toc_ir, prof, calib.offset)
    article_set.save(ir_dir / "articles.json")

    # 6. Hard validation gate -> ValidationReport
    report = validate_articles(
        doc_ir,
        toc_ir,
        article_set,
        span_warn=prof.split.span_warn,
        max_no_body_articles=prof.max_no_body_articles,
    )
    report.save(ir_dir / "validation_report.json")

    # 7. Render Markdown + static HTML preview
    _, articles_meta = render_markdown(doc_ir, article_set, out_dir, prof.noise_patterns)
    preview_html = render_preview_html(out_dir, articles_meta, report, route_probe, toc_ir)

    if opts.fail_on_validation_error and not report.ok:
        raise RuntimeError(
            f"Validation failed with {len(report.errors)} error(s): {'; '.join(report.errors)}"
        )

    return ConvertResult(
        out_dir=out_dir,
        ir_dir=ir_dir,
        route_probe=route_probe,
        document_ir=doc_ir,
        toc_ir=toc_ir,
        article_set=article_set,
        validation_report=report,
        preview_html=preview_html,
        markdown_files=[out_dir / m["filename"] for m in articles_meta],
    )
