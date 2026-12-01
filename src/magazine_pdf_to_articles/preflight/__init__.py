"""Preflight probing (route selection) and low-resolution VLM page classification."""

from magazine_pdf_to_articles.preflight.page_classify import (
    IMAGE_PRESERVE_TYPES,
    OCR_TYPES,
    PAGE_TYPES,
    PageClassification,
    classify_pages,
    filter_toc_pages,
)
from magazine_pdf_to_articles.preflight.route import (
    RouteProbe,
    probe_text_layer,
    resolve_effective_route,
    source_fingerprint,
)

__all__ = [
    "IMAGE_PRESERVE_TYPES",
    "OCR_TYPES",
    "PAGE_TYPES",
    "PageClassification",
    "RouteProbe",
    "classify_pages",
    "filter_toc_pages",
    "probe_text_layer",
    "resolve_effective_route",
    "source_fingerprint",
]
