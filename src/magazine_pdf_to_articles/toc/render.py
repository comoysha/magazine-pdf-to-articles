"""Render TOC pages to PNG images for Vision LLM extraction."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz


def render_toc_pages(
    pdf: Path, toc_gpages: list[int], out_dir: Path, dpi: int = 180
) -> list[Path]:
    """Render 0-based TOC gpages into PNGs and return their paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    with fitz.open(pdf) as doc:
        scale = dpi / 72.0
        matrix = fitz.Matrix(scale, scale)
        for gp in toc_gpages:
            out = out_dir / f"toc_p{gp:04d}.png"
            if not out.exists():
                pix = doc[gp].get_pixmap(matrix=matrix, alpha=False)
                pix.save(out)
            paths.append(out)
    return paths
