"""Pluggable OCR backend protocol, registry, and content_list merger."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Literal, Protocol

import pymupdf as fitz

from magazine_pdf_to_articles.config.models import Profile
from magazine_pdf_to_articles.ir.document import Block, DocumentIR, ImageRef, PageLabel
from magazine_pdf_to_articles.preflight.page_classify import (
    IMAGE_PRESERVE_TYPES,
    PageClassification,
    render_preserved_page_image,
)

log = logging.getLogger("magazine_pdf_to_articles")

_DROP_TYPES = frozenset({"header", "footer", "page_footnote", "table", "chart"})
_NUM_RE = re.compile(r"\d{1,4}")


class OcrBackend(Protocol):
    name: str

    def extract_to_document_ir(
        self,
        pdf: Path,
        work_dir: Path,
        prof: Profile,
        classifications: dict[int, PageClassification] | None = None,
    ) -> DocumentIR:
        ...


_BACKENDS: dict[str, OcrBackend] = {}


def register_backend(backend: OcrBackend) -> OcrBackend:
    _BACKENDS[backend.name] = backend
    return backend


def get_backend(name: str) -> OcrBackend:
    if name not in _BACKENDS:
        raise KeyError(f"Unknown OCR backend: {name!r} (available: {sorted(_BACKENDS)})")
    return _BACKENDS[name]


def list_backends() -> list[str]:
    return sorted(_BACKENDS)


def pdf_page_count(pdf: Path) -> int:
    with fitz.open(pdf) as doc:
        return doc.page_count


def write_synthetic_content_list(
    pdf: Path,
    ocr_root: Path,
    page: int,
    cls: PageClassification,
    prof: Profile,
) -> Path:
    """Create a synthetic chunk content_list.json for skipped/image-preserved pages."""
    stem = pdf.stem
    auto = ocr_root / f"c{page}" / "preflight" / "auto"
    product = auto / f"{stem}_content_list.json"
    if product.exists():
        return product
    auto.mkdir(parents=True, exist_ok=True)
    blocks: list[dict] = []
    if cls.type in IMAGE_PRESERVE_TYPES:
        image_path = render_preserved_page_image(
            pdf,
            page,
            auto / "images",
            stem,
            dpi=prof.preflight.preserve_image_dpi,
        )
        blocks.append(
            {
                "type": "image",
                "img_path": str(image_path.relative_to(auto)),
                "image_caption": [],
                "page_idx": 0,
            }
        )
    product.write_text(json.dumps(blocks, ensure_ascii=False), encoding="utf-8")
    (auto / f"{stem}_page_preflight.json").write_text(
        json.dumps(cls.model_dump(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return product


def merge_content_lists(
    ocr_root: Path,
    profile_name: str,
    source_pdf: Path,
    producer: Literal["mineru", "vlm_ocr"] = "mineru",
    total_pages: int | None = None,
) -> DocumentIR:
    """Merge chunked `c<N>/*/auto/*_content_list.json` outputs into DocumentIR."""
    chunks = sorted(
        ((d, int(d.name[1:])) for d in ocr_root.glob("c*") if re.fullmatch(r"c\d+", d.name)),
        key=lambda item: item[1],
    )
    if not chunks:
        raise FileNotFoundError(f"No c<N> chunk directories found under {ocr_root}")

    blocks: list[Block] = []
    labels: list[PageLabel] = []
    order = 0
    max_gpage = 0

    for cdir, start in chunks:
        cl_path = next(cdir.glob("*/auto/*_content_list.json"), None)
        if not cl_path:
            raise FileNotFoundError(f"Missing *_content_list.json inside {cdir}")
        auto_dir = cl_path.parent
        raw_blocks = json.loads(cl_path.read_text(encoding="utf-8"))
        for b in raw_blocks:
            gpage = int(b.get("page_idx", 0)) + start
            max_gpage = max(max_gpage, gpage)
            btype = b.get("type")
            if btype == "page_number":
                m = _NUM_RE.search(b.get("text") or "")
                if m:
                    labels.append(PageLabel(gpage=gpage, printed=int(m.group(0))))
                continue
            if btype in _DROP_TYPES:
                continue
            if btype == "image":
                src = auto_dir / (b.get("img_path") or "")
                if not src.is_file():
                    continue
                cap = " ".join(b.get("image_caption") or []).strip()
                blocks.append(
                    Block(
                        kind="image",
                        gpage=gpage,
                        order=order,
                        image=ImageRef(path=str(src.resolve()), caption=cap),
                    )
                )
            elif btype in ("text", "aside_text"):
                txt = (b.get("text") or "").strip()
                if not txt:
                    continue
                lv = b.get("text_level")
                if lv in (1, 2) and btype == "text":
                    blocks.append(
                        Block(kind="heading", level=lv, gpage=gpage, order=order, text=txt)
                    )
                else:
                    kind: Literal["aside", "text"] = "aside" if btype == "aside_text" else "text"
                    blocks.append(Block(kind=kind, gpage=gpage, order=order, text=txt))
            else:
                continue
            order += 1

    resolved_total = total_pages if total_pages is not None else max(max_gpage + 1, 1)
    doc = DocumentIR(
        profile=profile_name,
        source_pdf=str(source_pdf.resolve()),
        total_pages=resolved_total,
        producer=producer,
        page_labels=labels,
        blocks=blocks,
    )
    log.info(
        "merged %d chunks -> blocks=%d pages=%d images=%d labels=%d",
        len(chunks),
        len(blocks),
        resolved_total,
        sum(1 for b in blocks if b.kind == "image"),
        len(labels),
    )
    return doc
