"""ArticleSet: article boundaries split from DocumentIR using TocIR."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Article(BaseModel):
    """Resolved article span inside DocumentIR."""

    model_config = ConfigDict(extra="forbid")

    seq: int
    column: str = ""
    title: str
    body_title: str = ""
    author: str = ""
    ppage: int | None = None
    start_gpage: int
    end_gpage: int
    start_block: int | None = None
    end_block: int | None = None
    anchor_method: str = ""
    offset_used: int | None = None
    warnings: list[str] = Field(default_factory=list)


class ArticleSet(BaseModel):
    """Collection of articles ready for validation and Markdown rendering."""

    model_config = ConfigDict(extra="forbid")

    profile: str
    articles: list[Article] = Field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> ArticleSet:
        return cls(**json.loads(path.read_text(encoding="utf-8")))
