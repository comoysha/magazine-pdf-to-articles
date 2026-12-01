"""Table-of-contents localization, rendering, and LLM/heuristic extraction."""

from magazine_pdf_to_articles.toc.extract import (
    extract_toc_heuristic,
    extract_toc_llm,
    load_toc_json,
)
from magazine_pdf_to_articles.toc.locate import exclude_pseudo_pages, locate_toc_pages
from magazine_pdf_to_articles.toc.render import render_toc_pages

__all__ = [
    "exclude_pseudo_pages",
    "extract_toc_heuristic",
    "extract_toc_llm",
    "load_toc_json",
    "locate_toc_pages",
    "render_toc_pages",
]
