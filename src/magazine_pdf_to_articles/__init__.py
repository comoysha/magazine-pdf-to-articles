"""magazine-pdf-to-articles: Magazine PDF to article-by-article Markdown pipeline."""

from magazine_pdf_to_articles.pipeline import ConvertOptions, ConvertResult, convert_pdf

__version__ = "0.1.0"
__all__ = ["__version__", "ConvertOptions", "ConvertResult", "convert_pdf"]
