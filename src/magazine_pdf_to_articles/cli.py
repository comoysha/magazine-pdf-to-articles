"""Command-line interface for magazine-pdf-to-articles."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from magazine_pdf_to_articles.config.loader import load_profile
from magazine_pdf_to_articles.ir.articles import ArticleSet
from magazine_pdf_to_articles.ir.document import DocumentIR
from magazine_pdf_to_articles.ir.toc import TocIR
from magazine_pdf_to_articles.pipeline import ConvertOptions, convert_pdf
from magazine_pdf_to_articles.preflight.route import resolve_effective_route
from magazine_pdf_to_articles.validate.checks import validate_articles


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def _find_sample_pdf() -> Path:
    candidates = [
        Path.cwd() / "examples" / "sample_magazine.pdf",
        Path(__file__).resolve().parents[2] / "examples" / "sample_magazine.pdf",
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(
        "Bundled sample_magazine.pdf not found. Run from the repository root or generate it via "
        "`python examples/build_sample_magazine.py`."
    )


def _cmd_convert(args: argparse.Namespace) -> int:
    result = convert_pdf(
        pdf=Path(args.pdf),
        out_dir=Path(args.out),
        options=ConvertOptions(
            profile=args.profile,
            no_llm=args.no_llm,
            ocr_backend=args.ocr_backend,
            toc_json=Path(args.toc_json) if args.toc_json else None,
            fail_on_validation_error=args.strict,
        ),
    )
    print(f"Output directory : {result.out_dir}")
    print(f"Articles created : {len(result.markdown_files)}")
    print(f"HTML preview     : {result.preview_html}")
    print(
        f"Validation       : {'PASSED' if result.validation_report.ok else 'FAILED'} "
        f"(errors={len(result.validation_report.errors)}, warnings={len(result.validation_report.warnings)})"
    )
    return 0 if result.validation_report.ok else 1


def _cmd_probe(args: argparse.Namespace) -> int:
    prof = load_profile(args.profile)
    probe = resolve_effective_route(prof, Path(args.pdf))
    if args.json:
        print(json.dumps(probe.model_dump(), ensure_ascii=False, indent=2))
    else:
        print(f"effective_route : {probe.effective_route}")
        print(f"decision        : {probe.decision}")
        print(f"reason          : {probe.reason}")
        if probe.metrics:
            print(f"metrics         : {json.dumps(probe.metrics)}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    ir_dir = out_dir / "_ir" if (out_dir / "_ir").is_dir() else out_dir
    doc = DocumentIR.load(ir_dir / "document_ir.json")
    toc_path = ir_dir / "toc_ir.json"
    toc = TocIR.load(toc_path) if toc_path.exists() else None
    arts = ArticleSet.load(ir_dir / "articles.json")
    report = validate_articles(doc, toc, arts)
    print(report.model_dump_json(indent=2))
    return 0 if report.ok else 1


def _cmd_demo(args: argparse.Namespace) -> int:
    sample_pdf = Path(args.pdf) if args.pdf else _find_sample_pdf()
    result = convert_pdf(
        pdf=sample_pdf,
        out_dir=Path(args.out),
        options=ConvertOptions(
            profile=args.profile,
            no_llm=True,
            fail_on_validation_error=True,
        ),
    )
    print(f"Demo sample      : {sample_pdf}")
    print(f"Output directory : {result.out_dir}")
    print(f"Articles created : {len(result.markdown_files)}")
    for md in result.markdown_files:
        print(f"  - {md.name}")
    print(f"HTML preview     : {result.preview_html}")
    print(f"Validation       : PASSED (warnings={len(result.validation_report.warnings)})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="magazine-pdf-to-articles",
        description="Convert multi-column magazine PDFs into per-article Markdown + assets + validation.",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    p_conv = sub.add_parser("convert", help="Convert a magazine PDF into Markdown articles")
    p_conv.add_argument("pdf", help="Input PDF path")
    p_conv.add_argument("-o", "--out", default="./out", help="Output directory (default: ./out)")
    p_conv.add_argument(
        "-p",
        "--profile",
        default="default",
        help="Layout preset ('default', 'magazine', 'newspaper') or path to YAML",
    )
    p_conv.add_argument(
        "--no-llm",
        action="store_true",
        help="Disable Vision LLM calls and run purely heuristic TOC & text-layer extraction",
    )
    p_conv.add_argument("--ocr-backend", help="Override OCR backend ('mineru' or 'vlm_ocr')")
    p_conv.add_argument("--toc-json", help="Supply pre-extracted TocIR JSON instead of auto TOC")
    p_conv.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero immediately if validation errors occur",
    )
    p_conv.set_defaults(func=_cmd_convert)

    p_probe = sub.add_parser("probe", help="Inspect PDF text-layer quality and resolved route")
    p_probe.add_argument("pdf", help="Input PDF path")
    p_probe.add_argument("-p", "--profile", default="default", help="Preset or YAML profile path")
    p_probe.add_argument("--json", action="store_true", help="Print JSON output")
    p_probe.set_defaults(func=_cmd_probe)

    p_val = sub.add_parser("validate", help="Re-run hard validation gates on an output directory")
    p_val.add_argument("out_dir", help="Output directory containing _ir/")
    p_val.set_defaults(func=_cmd_validate)

    p_demo = sub.add_parser("demo", help="Run zero-API-key end-to-end demo on bundled sample PDF")
    p_demo.add_argument("-o", "--out", default="./demo_out", help="Demo output directory")
    p_demo.add_argument(
        "-p",
        "--profile",
        default="newspaper",
        help="Preset or YAML profile (default: newspaper)",
    )
    p_demo.add_argument("--pdf", help="Optional custom PDF path override")
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
