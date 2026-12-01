"""Tier 2 OCR backend: chunked MinerU runner with 16GB OOM guard and silent-crash detection."""

from __future__ import annotations

import logging
import os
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

_PROXY_ENV = (
    "ALL_PROXY",
    "all_proxy",
    "HTTP_PROXY",
    "http_proxy",
    "HTTPS_PROXY",
    "https_proxy",
)


def chunk_ranges(total_pages: int, chunk_size: int) -> list[tuple[int, int]]:
    """Return inclusive 0-based [(start, end)] chunk ranges."""
    return [(s, min(s + chunk_size - 1, total_pages - 1)) for s in range(0, total_pages, chunk_size)]


class MineruBackend:
    """Chunked sequential MinerU backend (default Tier 2 light OCR)."""

    name = "mineru"

    def extract_to_document_ir(
        self,
        pdf: Path,
        work_dir: Path,
        prof: Profile,
        classifications: dict[int, PageClassification] | None = None,
    ) -> DocumentIR:
        ocr_root = work_dir / "ocr_mineru"
        total = pdf_page_count(pdf)
        env = dict(os.environ)
        # Strip proxy env vars so MinerU's local HTTP worker does not fail on missing socksio.
        for key in _PROXY_ENV:
            env.pop(key, None)

        if classifications:
            # If preflight classified pages, process only needed pages or skip non-OCR chunks.
            for page_idx, cls in sorted(classifications.items()):
                if not cls.requires_ocr(prof.preflight.confidence_threshold):
                    write_synthetic_content_list(pdf, ocr_root, page_idx, cls, prof)

        skip_set = {
            p
            for p, cls in (classifications or {}).items()
            if not cls.requires_ocr(prof.preflight.confidence_threshold)
        }

        if skip_set:
            # Chunk contiguous runs of OCR-required pages to avoid re-OCRing skipped ads/illustrations.
            run_ranges: list[tuple[int, int]] = []
            cur_start: int | None = None
            for p in range(total):
                if p in skip_set:
                    if cur_start is not None:
                        run_ranges.extend(
                            (s, e)
                            for s, e in _sub_ranges(cur_start, p - 1, prof.ocr.max_chunk_pages)
                        )
                        cur_start = None
                elif cur_start is None:
                    cur_start = p
            if cur_start is not None:
                run_ranges.extend(
                    (s, e)
                    for s, e in _sub_ranges(cur_start, total - 1, prof.ocr.max_chunk_pages)
                )
        else:
            run_ranges = chunk_ranges(total, prof.ocr.max_chunk_pages)

        for start, end in run_ranges:
            cdir = ocr_root / f"c{start}"
            if next(cdir.glob("*/auto/*_content_list.json"), None):
                log.info("MinerU chunk c%d already cached, skipping", start)
                continue
            cdir.mkdir(parents=True, exist_ok=True)
            cmd = [
                prof.ocr.binary,
                "-p",
                str(pdf),
                "-o",
                str(cdir),
                "-b",
                "pipeline",
                "-s",
                str(start),
                "-e",
                str(end),
            ]
            if prof.ocr.lang:
                cmd += ["-l", prof.ocr.lang]
            cmd += prof.ocr.extra_args
            log.info("MinerU chunk c%d-%d: %s", start, end, " ".join(cmd))
            proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(
                    f"MinerU failed on chunk c{start} (exit={proc.returncode}): "
                    f"{proc.stderr[-400:]}"
                )
            # Critical guard: MinerU can exit 0 with no artifacts on dense financial tables.
            if not next(cdir.glob("*/auto/*_content_list.json"), None):
                raise RuntimeError(
                    f"MinerU chunk c{start} exited 0 without producing *_content_list.json "
                    "(possible silent crash on dense tables; try extra_args=['-t','false','-f','false'])"
                )

        return merge_content_lists(
            ocr_root=ocr_root,
            profile_name=prof.name,
            source_pdf=pdf,
            producer="mineru",
            total_pages=total,
        )


def _sub_ranges(start: int, end: int, chunk_size: int) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    cur = start
    while cur <= end:
        nxt = min(cur + chunk_size - 1, end)
        out.append((cur, nxt))
        cur = nxt + 1
    return out


register_backend(MineruBackend())
