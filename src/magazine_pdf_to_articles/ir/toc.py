"""TocIR: structured table-of-contents contract produced by LLM or heuristics."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class TocEntry(BaseModel):
    """Single entry extracted from a magazine table of contents."""

    model_config = ConfigDict(extra="forbid")

    ppage: int
    column: str = ""
    title: str
    author: str = ""


class TocIR(BaseModel):
    """Table of contents IR plus the PDF pages where the TOC appeared."""

    model_config = ConfigDict(extra="forbid")

    profile: str
    toc_gpages: list[int] = Field(default_factory=list)
    entries: list[TocEntry] = Field(default_factory=list)
    extractor: str = ""

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> TocIR:
        return cls(**json.loads(path.read_text(encoding="utf-8")))
