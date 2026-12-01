"""Declarative profile schemas (Pydantic extra='forbid' prevents silent typos)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OcrCfg(StrictModel):
    """Optional Tier 2 / Tier 3 OCR backend configuration."""

    backend: str = "mineru"
    lang: str | None = None
    extra_args: list[str] = Field(default_factory=list)
    max_chunk_pages: int = Field(default=16, ge=1)
    binary: str = "mineru"
    vlm_worker_cmd: list[str] = Field(default_factory=list)


class PreflightCfg(StrictModel):
    """Low-resolution VLM page preflight configuration."""

    enabled: bool = True
    thumbnail_max_px: int = Field(default=320, ge=64)
    jpeg_quality: int = Field(default=72, ge=10, le=100)
    batch_size: int = Field(default=6, ge=1)
    confidence_threshold: float = Field(default=0.8, ge=0.0, le=1.0)
    preserve_image_dpi: int = Field(default=150, ge=72)


class SkipPagesCfg(StrictModel):
    """Neutral page-skip rules (e.g., dense market quotation / stock tables)."""

    markers: list[str] = Field(default_factory=list)
    digit_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    min_chars: int = Field(default=500, ge=0)


class TocCfg(StrictModel):
    """Table-of-contents localization and extraction settings."""

    keywords: list[str] = Field(
        default_factory=lambda: ["contents", "table of contents", "in this issue", "目录"]
    )
    max_toc_pages: int = Field(default=1, ge=1)
    search_max_gpage: int = Field(default=20, ge=1)
    pseudo_toc_patterns: list[str] = Field(default_factory=list)
    exclude_titles: list[str] = Field(default_factory=list)
    column_hint: list[str] = Field(default_factory=list)
    use_preflight_toc: bool = True
    llm_locate_pages: int = Field(default=5, ge=1)


class SplitCfg(StrictModel):
    """Offset calibration, anchor matching, and boundary-repair settings."""

    offset_fallback: int = 0
    calibrate_min_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    anchors_priority: list[str] = Field(
        default_factory=lambda: ["title_lv1", "title_any", "author", "page_lv1"]
    )
    drift: int = Field(default=2, ge=0)
    window_lo: int = Field(default=2, ge=0)
    window_hi: int = Field(default=4, ge=0)
    span_warn: int = Field(default=12, ge=1)
    promote_body_title: bool = False
    repair_postposed_title_body: bool = False


class Profile(StrictModel):
    """Layout-oriented declarative profile with zero publication brand coupling."""

    name: str = "default"
    route_policy: Literal["auto", "force_text_anchor", "force_ocr"] = "auto"
    ocr: OcrCfg = Field(default_factory=OcrCfg)
    preflight: PreflightCfg = Field(default_factory=PreflightCfg)
    skip_pages: SkipPagesCfg = Field(default_factory=SkipPagesCfg)
    skip_blank_pages: bool = False
    toc: TocCfg = Field(default_factory=TocCfg)
    split: SplitCfg = Field(default_factory=SplitCfg)
    noise_patterns: list[str] = Field(default_factory=list)
    max_no_body_articles: int = Field(default=0, ge=0)
