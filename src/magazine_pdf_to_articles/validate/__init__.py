"""Hard validation gates reconciling TocIR against extracted ArticleSet."""

from magazine_pdf_to_articles.validate.checks import ValidationReport, validate_articles

__all__ = ["ValidationReport", "validate_articles"]
