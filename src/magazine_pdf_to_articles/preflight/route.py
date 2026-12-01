"""File-level route preflight: inspect PDF text layer & image coverage before extraction."""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import pymupdf as fitz

from magazine_pdf_to_articles.config.models import Profile

fitz.TOOLS.mupdf_display_errors(False)

PROBE_VERSION = "text-layer-probe-v1"
Route = Literal["ocr", "text_anchor"]
ProbeDecision = Literal["pass", "fail", "ambiguous", "fixed"]


@dataclass(frozen=True)
class RouteProbe:
    version: str
    decision: ProbeDecision
    effective_route: Route
    reason: str
    source_fingerprint: dict
    metrics: dict

    def model_dump(self) -> dict:
        return asdict(self)


def source_fingerprint(pdf: Path) -> dict:
    """Compute a fast head+tail file fingerprint without hashing huge PDFs completely."""
    if not pdf.exists():
        return {
            "path": str(pdf.resolve()),
            "name": pdf.name,
            "exists": False,
            "probe_version": PROBE_VERSION,
            "pymupdf": getattr(fitz, "VersionBind", ""),
        }
    st = pdf.stat()
    h = hashlib.sha256()
    with pdf.open("rb") as f:
        head = f.read(65536)
        h.update(head)
        if st.st_size > 65536:
            f.seek(max(0, st.st_size - 65536))
            h.update(f.read(65536))
    return {
        "path": str(pdf.resolve()),
        "name": pdf.name,
        "exists": True,
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "head_tail_sha256": h.hexdigest(),
        "probe_version": PROBE_VERSION,
        "pymupdf": getattr(fitz, "VersionBind", ""),
    }


def _cache_key(fp: dict) -> str:
    return hashlib.sha256(
        json.dumps(fp, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:24]


def _read_cache(cache_dir: Path | None, fp: dict) -> RouteProbe | None:
    if cache_dir is None:
        return None
    path = cache_dir / f"{_cache_key(fp)}.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return RouteProbe(**data)
    except (OSError, ValueError, TypeError):
        return None


def _write_cache(cache_dir: Path | None, fp: dict, probe: RouteProbe) -> None:
    if cache_dir is None:
        return
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / f"{_cache_key(fp)}.json"
    path.write_text(json.dumps(probe.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")


def _sample_pages(page_count: int, front_pages: int) -> list[int]:
    if page_count <= 0:
        return []
    front = list(range(min(page_count, min(front_pages, 20))))
    if page_count == 1:
        spread = [0]
    else:
        spread = [round(i * (page_count - 1) / 8) for i in range(9)]
    return sorted(set(front + spread))


def _wordish_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]", text))


def _printable_ratio(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    printable = sum(c.isprintable() and unicodedata.category(c)[0] != "C" for c in chars)
    return printable / len(chars)


def _body_font_size(spans: list[dict]) -> float:
    weighted: dict[float, int] = {}
    for sp in spans:
        text = sp.get("text", "").strip()
        if len(text) < 3:
            continue
        size = round(float(sp.get("size") or 0), 1)
        if size <= 0:
            continue
        weighted[size] = weighted.get(size, 0) + len(text)
    if not weighted:
        return 10.0
    return max(weighted.items(), key=lambda item: item[1])[0]


def _page_metrics(page: fitz.Page) -> dict:
    width, height = page.rect.width, page.rect.height
    top_m, bot_m = height * 0.06, height * 0.94
    raw = page.get_text("dict")
    spans: list[dict] = []
    body_spans: list[dict] = []
    texts: list[str] = []

    for block in raw.get("blocks", []):
        if "lines" not in block:
            continue
        y0, y1 = block["bbox"][1], block["bbox"][3]
        furniture = y0 < top_m or y1 > bot_m
        for line in block.get("lines", []):
            for sp in line.get("spans", []):
                text = sp.get("text", "")
                if not text.strip():
                    continue
                spans.append(sp)
                if not furniture:
                    body_spans.append(sp)
                    texts.append(text)

    text = re.sub(r"\s+", " ", " ".join(texts)).strip()
    chars = len([c for c in text if not c.isspace()])
    wordish = _wordish_count(text)
    printable = _printable_ratio(text)
    body = _body_font_size(body_spans or spans)
    title_thr = body * 1.4
    title_candidate = False
    for sp in body_spans:
        t = re.sub(r"\s+", " ", sp.get("text", "")).strip()
        if 3 <= len(t) <= 220 and not t.isdigit() and float(sp.get("size") or 0) >= title_thr:
            title_candidate = True
            break

    full_page_images = 0
    try:
        image_infos = page.get_image_info(xrefs=False)
    except Exception:
        image_infos = []
    page_area = max(width * height, 1.0)
    for info in image_infos:
        bbox = info.get("bbox")
        if not bbox:
            continue
        x0, y0, x1, y1 = bbox
        area = max(0.0, x1 - x0) * max(0.0, y1 - y0)
        if area / page_area >= 0.85:
            full_page_images += 1

    usable = chars >= 300 and wordish >= 50 and printable >= 0.85
    return {
        "chars": chars,
        "wordish": wordish,
        "printable_ratio": round(printable, 3),
        "usable": usable,
        "title_candidate": title_candidate,
        "full_page_image": full_page_images > 0,
    }


def probe_text_layer(pdf: Path, prof: Profile) -> tuple[ProbeDecision, str, dict]:
    """Sample front + distributed pages to evaluate whether text_anchor is reliable."""
    with fitz.open(pdf) as doc:
        total_pages = doc.page_count
        pages = _sample_pages(total_pages, prof.toc.search_max_gpage)
        per_page = [_page_metrics(doc[i]) for i in pages]

    sampled = len(per_page)
    usable_pages = sum(1 for p in per_page if p["usable"])
    front_sampled = min(len([p for p in pages if p < min(prof.toc.search_max_gpage, 20)]), sampled)
    front_usable = sum(
        1
        for i, p in enumerate(pages)
        if p < min(prof.toc.search_max_gpage, 20) and per_page[i]["usable"]
    )
    title_pages = sum(1 for p in per_page if p["title_candidate"])
    full_image_pages = sum(1 for p in per_page if p["full_page_image"])
    total_chars = sum(p["chars"] for p in per_page)

    metrics = {
        "total_pages": total_pages,
        "sampled_pages": pages,
        "sample_count": sampled,
        "usable_pages": usable_pages,
        "front_sampled": front_sampled,
        "front_usable": front_usable,
        "title_candidate_pages": title_pages,
        "full_page_image_pages": full_image_pages,
        "total_chars": total_chars,
    }
    if sampled == 0:
        return "fail", "pdf has no pages", metrics

    usable_need = max(3, math.ceil(sampled * 0.25))
    title_need = 2 if sampled >= 8 else 1
    if usable_pages >= usable_need and front_usable >= min(3, front_sampled) and title_pages >= title_need:
        return "pass", "usable text layer with title candidates", metrics
    if usable_pages == 0:
        return "fail", "no usable text pages in probe sample", metrics
    if usable_pages / sampled <= 0.30 and full_image_pages / sampled >= 0.70:
        return "fail", "mostly full-page images with weak text layer", metrics
    return "ambiguous", "text layer quality is not reliable enough for text_anchor", metrics


def resolve_effective_route(
    prof: Profile, pdf: Path, cache_dir: Path | None = None
) -> RouteProbe:
    """Resolve effective extraction route ('text_anchor' or 'ocr') with fingerprint caching."""
    fp = source_fingerprint(pdf)
    if prof.route_policy == "force_ocr":
        return RouteProbe(PROBE_VERSION, "fixed", "ocr", "route_policy=force_ocr", fp, {})
    if prof.route_policy == "force_text_anchor":
        return RouteProbe(
            PROBE_VERSION, "fixed", "text_anchor", "route_policy=force_text_anchor", fp, {}
        )
    if prof.route_policy != "auto":
        raise ValueError(f"Unknown route_policy: {prof.route_policy!r}")

    cached = _read_cache(cache_dir, fp)
    if cached is not None:
        return cached

    decision, reason, metrics = probe_text_layer(pdf, prof)
    route: Route = "text_anchor" if decision == "pass" else "ocr"
    probe = RouteProbe(PROBE_VERSION, decision, route, reason, fp, metrics)
    _write_cache(cache_dir, fp, probe)
    return probe
