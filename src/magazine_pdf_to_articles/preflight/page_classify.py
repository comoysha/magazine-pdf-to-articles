"""Low-resolution Vision LLM page preflight.

One lightweight classification pass accomplishes three jobs:
1. Locate TOC pages (`toc`) cleanly without brittle regex guessing.
2. Skip pure `advertisement` and `masthead` pages before expensive extraction/OCR.
3. Short-circuit `cover`, `illustration`, and `puzzle` pages (e.g., dense cartoons)
   as preserved images so heavy OCR does not stall or hallucinate prose.

The contract is strictly fail-open: unclear or low-confidence pages always fall back
to full extraction/OCR rather than silently dropping article text.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from magazine_pdf_to_articles.config.models import PreflightCfg
from magazine_pdf_to_articles.llm.client import VisionLLMClient, load_prompt_json, load_prompt_text
from magazine_pdf_to_articles.preflight.route import source_fingerprint

log = logging.getLogger("magazine_pdf_to_articles")

VERSION = "page-classify-v2"
PAGE_TYPES = frozenset({
    "cover",
    "toc",
    "article",
    "masthead",
    "advertisement",
    "illustration",
    "puzzle",
    "other",
})
OCR_TYPES = frozenset({"article", "toc"})
IMAGE_PRESERVE_TYPES = frozenset({"cover", "illustration", "puzzle"})


@dataclass(frozen=True)
class PageClassification:
    page_index: int
    type: str
    confidence: float
    has_body_text: bool
    reason: str
    source: str = "llm"

    @property
    def needs_ocr(self) -> bool:
        """Fail-open check: run extraction/OCR unless page is confidently non-article."""
        return (
            self.source != "llm"
            or self.has_body_text
            or self.type in OCR_TYPES
            or self.confidence < 0.8
        )

    def requires_ocr(self, confidence_threshold: float = 0.8) -> bool:
        return (
            self.source != "llm"
            or self.has_body_text
            or self.type in OCR_TYPES
            or self.confidence < confidence_threshold
        )

    def model_dump(self) -> dict:
        return asdict(self)


def _fail_open(page_index: int, reason: str) -> PageClassification:
    return PageClassification(
        page_index=page_index,
        type="article",
        confidence=0.0,
        has_body_text=True,
        reason=reason,
        source="fallback",
    )


def _pixmap_to_rgb(pix: fitz.Pixmap) -> Image.Image:
    if pix.colorspace and pix.colorspace.n not in (1, 3):
        pix = fitz.Pixmap(fitz.csRGB, pix)
    components = pix.n - int(pix.alpha)
    mode = {1: "L", 3: "RGB"}.get(components, "RGBA")
    img = Image.frombytes(mode, (pix.width, pix.height), pix.samples)
    return img.convert("RGB") if img.mode != "RGB" else img


def _render_thumbnail(
    doc: fitz.Document, page_index: int, thumb_dir: Path, cfg: PreflightCfg
) -> Path:
    thumb_dir.mkdir(parents=True, exist_ok=True)
    out = thumb_dir / f"p{page_index:04d}.jpg"
    if out.exists():
        return out
    page = doc[page_index]
    max_side = max(page.rect.width, page.rect.height, 1.0)
    scale = cfg.thumbnail_max_px / max_side
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    img = _pixmap_to_rgb(pix)
    img.save(out, format="JPEG", quality=cfg.jpeg_quality, optimize=True)
    return out


def render_preserved_page_image(
    pdf: Path, page_index: int, images_dir: Path, stem: str, dpi: int = 150
) -> Path:
    images_dir.mkdir(parents=True, exist_ok=True)
    out = images_dir / f"{stem}_p{page_index:04d}.jpg"
    if out.exists():
        return out
    with fitz.open(pdf) as doc:
        pix = doc[page_index].get_pixmap(
            matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False
        )
    img = _pixmap_to_rgb(pix)
    img.save(out, format="JPEG", quality=88, optimize=True)
    return out


def _parse_page(raw: dict, expected: set[int], cfg: PreflightCfg) -> PageClassification | None:
    try:
        page = int(raw.get("page_index"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if page not in expected:
        return None
    typ = str(raw.get("type") or "").strip()
    if typ not in PAGE_TYPES:
        typ = "article"
    try:
        confidence = float(raw.get("confidence"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = min(max(confidence, 0.0), 1.0)
    has_body = bool(raw.get("has_body_text"))
    if has_body or confidence < cfg.confidence_threshold:
        typ = "article"
    return PageClassification(
        page_index=page,
        type=typ,
        confidence=confidence,
        has_body_text=has_body,
        reason=str(raw.get("reason") or "")[:500],
    )


def filter_toc_pages(
    classifications: dict[int, PageClassification], max_toc_pages: int = 2
) -> list[int]:
    """Select the strongest visual TOC candidates, capped by max_toc_pages."""
    candidates = [
        cls
        for cls in classifications.values()
        if cls.source == "llm" and cls.type == "toc"
    ]
    ranked = sorted(candidates, key=lambda cls: (-cls.confidence, cls.page_index))
    return sorted(cls.page_index for cls in ranked[:max_toc_pages])


def _cache_fingerprint(pdf: Path, cfg: PreflightCfg, model: str) -> str:
    fp = source_fingerprint(pdf)
    payload = {
        "version": VERSION,
        "fp": fp,
        "model": model,
        "cfg": cfg.model_dump(),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:24]


def classify_pages(
    pdf: Path,
    client: VisionLLMClient,
    cfg: PreflightCfg,
    pages: list[int] | None = None,
    cache_dir: Path | None = None,
) -> dict[int, PageClassification]:
    """Run batched low-res VLM page classification with fail-open guarantees."""
    with fitz.open(pdf) as doc:
        targets = sorted(set(pages)) if pages is not None else list(range(doc.page_count))
        if not cfg.enabled:
            return {p: _fail_open(p, "page preflight disabled") for p in targets}

        fp_key = _cache_fingerprint(pdf, cfg, client.model)
        cache_file = (cache_dir / f"page_classify_{fp_key}.json") if cache_dir else None
        cached: dict[int, PageClassification] = {}
        if cache_file and cache_file.exists():
            try:
                data = json.loads(cache_file.read_text(encoding="utf-8"))
                cached = {
                    int(p["page_index"]): PageClassification(**p)
                    for p in data.get("pages", [])
                }
                if all(p in cached for p in targets):
                    log.info("Page preflight cache hit: %d pages", len(targets))
                    return {p: cached[p] for p in targets}
            except (OSError, ValueError, TypeError, KeyError):
                cached = {}

        instructions = load_prompt_text("page_classify.instructions.txt")
        base_prompt = load_prompt_text("page_classify.prompt.txt")
        schema = load_prompt_json("page_classify_schema.json")

        results = dict(cached)
        thumb_dir = (cache_dir / "thumbs") if cache_dir else (pdf.parent / ".thumbs")
        missing = [p for p in targets if p not in results]

        for start in range(0, len(missing), cfg.batch_size):
            batch = missing[start : start + cfg.batch_size]
            expected = set(batch)
            images = [_render_thumbnail(doc, p, thumb_dir, cfg) for p in batch]
            prompt = (
                f"{base_prompt}\n\n"
                f"page_index order: {json.dumps(batch)}\n"
                "Return one classification entry per page_index."
            )
            try:
                content = client.run_json_task(
                    task_name="page_classify",
                    instructions=instructions,
                    prompt=prompt,
                    schema_name="page_classify",
                    schema=schema,
                    images=images,
                    image_detail="low",
                )
                parsed = [
                    cls
                    for raw in (content.get("pages") or [])
                    if (cls := _parse_page(raw, expected, cfg)) is not None
                ]
                by_page = {cls.page_index: cls for cls in parsed}
                for p in batch:
                    results[p] = by_page.get(
                        p, _fail_open(p, "page omitted by classifier response")
                    )
            except Exception as exc:
                reason = f"page preflight failed open: {exc}"
                log.warning("Page preflight failed for pages=%s: %s", batch, reason)
                for p in batch:
                    results[p] = _fail_open(p, reason)

        if cache_file:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(
                json.dumps(
                    {
                        "version": VERSION,
                        "pages": [results[p].model_dump() for p in sorted(results)],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

    return {p: results[p] for p in targets}
