"""Tier 3 OCR backend: page-by-page VLM OCR paired with low-res page preflight."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from magazine_pdf_to_articles.config.models import Profile
from magazine_pdf_to_articles.extract.ocr_base import (
    merge_content_lists,
    pdf_page_count,
    register_backend,
    write_synthetic_content_list,
)
from magazine_pdf_to_articles.ir.document import DocumentIR
from magazine_pdf_to_articles.preflight.page_classify import PageClassification

log = logging.getLogger("magazine_pdf_to_articles")


class VlmOcrBackend:
    """Page-level VLM OCR backend (e.g., local 4-bit MLX worker or external worker CLI).

    Designed for drop-cap-heavy magazine layouts where lightweight OCR drops opening lines.
    Integrates directly with low-res page preflight so advertisements are skipped and
    covers/illustrations/puzzles are preserved as images without touching the VLM worker.
    """

    name = "vlm_ocr"

    def extract_to_document_ir(
        self,
        pdf: Path,
        work_dir: Path,
        prof: Profile,
        classifications: dict[int, PageClassification] | None = None,
    ) -> DocumentIR:
        ocr_root = work_dir / "ocr_vlm"
        total = pdf_page_count(pdf)
        cls_map = classifications or {}

        for page_idx in range(total):
            cdir = ocr_root / f"c{page_idx}"
            if next(cdir.glob("*/auto/*_content_list.json"), None):
                continue

            cls = cls_map.get(page_idx)
            if cls is not None and not cls.requires_ocr(prof.preflight.confidence_threshold):
                write_synthetic_content_list(pdf, ocr_root, page_idx, cls, prof)
                continue

            if not prof.ocr.vlm_worker_cmd:
                raise RuntimeError(
                    "VLM OCR backend requires `ocr.vlm_worker_cmd` in your profile YAML "
                    "(e.g. a local dots.ocr / MLX worker script accepting --pdf, --page, --out)."
                )

            cdir.mkdir(parents=True, exist_ok=True)
            auto = cdir / "vlm" / "auto"
            auto.mkdir(parents=True, exist_ok=True)
            cmd = [
                *prof.ocr.vlm_worker_cmd,
                "--pdf",
                str(pdf),
                "--page",
                str(page_idx),
                "--out",
                str(auto),
            ]
            log.info("VLM OCR page %d/%d", page_idx + 1, total)
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(
                    f"VLM OCR worker failed on page {page_idx} (exit={proc.returncode}): "
                    f"{proc.stderr[-400:]}"
                )
            cl_file = next(auto.glob("*_content_list.json"), None)
            if not cl_file:
                raise RuntimeError(
                    f"VLM OCR worker exited 0 on page {page_idx} without *_content_list.json"
                )
            # Ensure list JSON parses cleanly before proceeding.
            json.loads(cl_file.read_text(encoding="utf-8"))

        return merge_content_lists(
            ocr_root=ocr_root,
            profile_name=prof.name,
            source_pdf=pdf,
            producer="vlm_ocr",
            total_pages=total,
        )


register_backend(VlmOcrBackend())
