"""Profile discovery and YAML loading with zero-config defaults."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

from magazine_pdf_to_articles.config.models import Profile

BUILTIN_PRESETS = ("default", "magazine", "newspaper")


def default_profile() -> Profile:
    """Return the built-in zero-config default profile."""
    return Profile()


def _builtin_fallback(name: str) -> Profile | None:
    if name == "default":
        return default_profile()
    if name == "magazine":
        return Profile(
            name="magazine",
            ocr={"backend": "vlm_ocr"},
            toc={
                "max_toc_pages": 2,
                "pseudo_toc_patterns": [r"\bindex of companies\b", r"\badvertisers'? index\b"],
                "column_hint": ["Features", "Departments", "Columns", "Dispatch", "Essays", "Reviews"],
                "llm_locate_pages": 6,
            },
            noise_patterns=[r"^for personal non-commercial", r"^to reprint"],
        )
    if name == "newspaper":
        return Profile(
            name="newspaper",
            ocr={"backend": "mineru", "extra_args": ["-t", "false", "-f", "false"]},
            skip_pages={
                "markers": [
                    "QUARTERLY MARKET BENCHMARKS",
                    "NEW YORK STOCK EXCHANGE",
                    "NASDAQ NATIONAL MARKET",
                ],
                "digit_ratio": 0.30,
                "min_chars": 500,
            },
            toc={
                "max_toc_pages": 2,
                "search_max_gpage": 16,
                "pseudo_toc_patterns": [r"\bindex of companies\b", r"\bmarket data\b"],
                "exclude_titles": ["Market Week", "Stock Listings"],
                "column_hint": ["Features", "Columns", "Dispatch", "Commentary", "Analysis"],
            },
            split={
                "anchors_priority": ["title_lv1", "author", "title_any", "page_lv1"],
                "span_warn": 10,
                "promote_body_title": True,
            },
            noise_patterns=[r"^for personal non-commercial", r"^reprints department"],
        )
    return None


def find_profiles_dir() -> Path | None:
    """Locate the repository profiles/ directory if available."""
    env_dir = os.environ.get("MAG2ARTICLES_PROFILES_DIR")
    if env_dir:
        candidate = Path(env_dir)
        if candidate.is_dir():
            return candidate
    cwd_profiles = Path.cwd() / "profiles"
    if cwd_profiles.is_dir():
        return cwd_profiles
    pkg_repo_profiles = Path(__file__).resolve().parents[3] / "profiles"
    if pkg_repo_profiles.is_dir():
        return pkg_repo_profiles
    return None


def load_profile(spec: str | Path | None = None) -> Profile:
    """Load a profile from a preset name ('default', 'magazine', 'newspaper') or YAML path."""
    if spec is None or str(spec).strip() == "":
        profiles_dir = find_profiles_dir()
        if profiles_dir and (profiles_dir / "default.yaml").exists():
            return load_profile(profiles_dir / "default.yaml")
        return default_profile()

    spec_str = str(spec).strip()
    path = Path(spec_str)
    if path.exists() and path.is_file():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"Profile YAML must be a mapping: {path}")
        return Profile(**raw)

    preset = spec_str.removesuffix(".yaml").removesuffix(".yml")
    profiles_dir = find_profiles_dir()
    if profiles_dir:
        for ext in (".yaml", ".yml"):
            candidate = profiles_dir / f"{preset}{ext}"
            if candidate.is_file():
                raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
                if not isinstance(raw, dict):
                    raise ValueError(f"Profile YAML must be a mapping: {candidate}")
                return Profile(**raw)

    fallback = _builtin_fallback(preset)
    if fallback is not None:
        return fallback
    raise FileNotFoundError(
        f"Profile not found: {spec_str!r} (expected a YAML file path or one of {BUILTIN_PRESETS})"
    )
