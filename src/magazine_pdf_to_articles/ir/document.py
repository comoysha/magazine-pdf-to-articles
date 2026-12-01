"""DocumentIR: unified block stream produced by text-layer or OCR frontends."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PageLabel(StrictModel):
    """Mapping from 0-based PDF page index (gpage) to printed page number."""

    gpage: int
    printed: int


class ImageRef(StrictModel):
    """Reference to an extracted raster image."""

    path: str
    caption: str = ""


class Block(StrictModel):
    """Single reading-order content unit inside DocumentIR."""

    kind: Literal["text", "heading", "image", "aside"]
    gpage: int
    order: int
    text: str = ""
    level: int | None = None
    image: ImageRef | None = None


class DocumentIR(StrictModel):
    """Unified intermediate representation between extraction and splitting."""

    profile: str
    source_pdf: str
    total_pages: int
    producer: Literal["text_layer", "mineru", "vlm_ocr"]
    page_labels: list[PageLabel] = Field(default_factory=list)
    blocks: list[Block] = Field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> DocumentIR:
        return cls(**json.loads(path.read_text(encoding="utf-8")))
