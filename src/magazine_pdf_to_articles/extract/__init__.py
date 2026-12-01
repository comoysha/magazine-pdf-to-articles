"""Frontend extraction modules: zero-dependency text layer + pluggable OCR backends."""

from magazine_pdf_to_articles.extract.ocr_base import (
    OcrBackend,
    get_backend,
    list_backends,
    merge_content_lists,
    register_backend,
)
from magazine_pdf_to_articles.extract.ocr_mineru import MineruBackend
from magazine_pdf_to_articles.extract.ocr_vlm import VlmOcrBackend
from magazine_pdf_to_articles.extract.textlayer import extract_text_layer

__all__ = [
    "MineruBackend",
    "OcrBackend",
    "VlmOcrBackend",
    "extract_text_layer",
    "get_backend",
    "list_backends",
    "merge_content_lists",
    "register_backend",
]
