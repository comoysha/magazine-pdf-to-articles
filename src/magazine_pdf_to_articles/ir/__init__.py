"""Intermediate representations (IR) shared across pipeline stages."""

from magazine_pdf_to_articles.ir.articles import Article, ArticleSet
from magazine_pdf_to_articles.ir.document import Block, DocumentIR, ImageRef, PageLabel
from magazine_pdf_to_articles.ir.toc import TocEntry, TocIR

__all__ = [
    "Article",
    "ArticleSet",
    "Block",
    "DocumentIR",
    "ImageRef",
    "PageLabel",
    "TocEntry",
    "TocIR",
]
