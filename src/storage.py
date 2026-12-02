"""Persistence for weekly editions, deduplication history, and ZIP exports."""

from __future__ import annotations

import json
import re
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.news_fetcher import _tokenize_for_dedup

WIB = timezone(timedelta(hours=7))


def get_edition_id(dt: datetime | None = None) -> str:
    now = (dt or datetime.now(WIB)).astimezone(WIB)
    iso_year, iso_week, _ = now.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def get_output_dir(cfg: dict[str, Any]) -> Path:
    p = Path(cfg["_paths"]["output_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_data_dir(cfg: dict[str, Any]) -> Path:
    p = Path(cfg["_paths"]["data_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_history(cfg: dict[str, Any]) -> dict[str, Any]:
    hist_path = get_data_dir(cfg) / "history.json"
    if not hist_path.exists():
        return {"published_urls": [], "published_titles": [], "editions": []}
    try:
        return json.loads(hist_path.read_text(encoding="utf-8"))
    except Exception:
        return {"published_urls": [], "published_titles": [], "editions": []}


def get_seen_sets(cfg: dict[str, Any], exclude_edition: str | None = None) -> tuple[set[str], list[set[str]]]:
    hist = load_history(cfg)
    urls: set[str] = set()
    title_tokens: list[set[str]] = []
    for entry in hist.get("editions", []):
        if exclude_edition and entry.get("edition_id") == exclude_edition:
            continue
        for src in entry.get("articles", []):
            if src.get("url"):
                urls.add(src["url"])
            if src.get("clean_title"):
                title_tokens.append(_tokenize_for_dedup(src["clean_title"]))
    return urls, title_tokens


def record_edition_history(cfg: dict[str, Any], edition_id: str, articles: list[dict[str, Any]]) -> None:
    hist = load_history(cfg)
    editions = [e for e in hist.get("editions", []) if e.get("edition_id") != edition_id]
    editions.append(
        {
            "edition_id": edition_id,
            "generated_at": datetime.now(WIB).isoformat(),
            "articles": [
                {"url": a.get("url", ""), "clean_title": a.get("clean_title", "")}
                for a in articles
            ],
        }
    )
    # Keep last 26 weeks of history (~6 months)
    editions = editions[-26:]
    hist["editions"] = editions
    hist["published_urls"] = [a["url"] for e in editions for a in e.get("articles", []) if a.get("url")]
    hist["published_titles"] = [a["clean_title"] for e in editions for a in e.get("articles", []) if a.get("clean_title")]
    hist_path = get_data_dir(cfg) / "history.json"
    hist_path.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")


def get_edition_dir(cfg: dict[str, Any], edition_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", edition_id)
    ed_dir = get_output_dir(cfg) / safe_id
    (ed_dir / "slides").mkdir(parents=True, exist_ok=True)
    return ed_dir


def resolve_edition_dir_for_read(cfg: dict[str, Any], edition_id: str) -> Path | None:
    """Resolve an edition directory from writable output_dir first, then bundled_output_dir."""
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", edition_id)
    writable = get_output_dir(cfg) / safe_id
    if (writable / "post_plan.json").exists():
        return writable
    bundled_root = cfg["_paths"].get("bundled_output_dir")
    if bundled_root:
        bundled = Path(bundled_root) / safe_id
        if (bundled / "post_plan.json").exists():
            return bundled
    return None


def resolve_output_asset_for_read(cfg: dict[str, Any], rel_path: str) -> Path | None:
    """Safely resolve a file inside /output/ across writable output_dir and bundled_output_dir."""
    clean_rel = rel_path.lstrip("/")
    roots = [Path(cfg["_paths"]["output_dir"])]
    bundled = cfg["_paths"].get("bundled_output_dir")
    if bundled and bundled != cfg["_paths"]["output_dir"]:
        roots.append(Path(bundled))

    for root in roots:
        root_resolved = root.resolve()
        target = (root / clean_rel).resolve()
        if (root_resolved in target.parents or target == root_resolved) and target.exists() and target.is_file():
            return target
    return None


def save_edition_artifacts(
    cfg: dict[str, Any],
    edition_id: str,
    raw_articles: list[dict[str, Any]],
    post_plan: dict[str, Any],
) -> Path:
    ed_dir = get_edition_dir(cfg, edition_id)
    (ed_dir / "news_raw.json").write_text(
        json.dumps(raw_articles, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (ed_dir / "post_plan.json").write_text(
        json.dumps(post_plan, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (ed_dir / "caption.txt").write_text(
        post_plan.get("caption", ""),
        encoding="utf-8",
    )
    return ed_dir


def load_edition(cfg: dict[str, Any], edition_id: str) -> dict[str, Any] | None:
    ed_dir = resolve_edition_dir_for_read(cfg, edition_id)
    if not ed_dir:
        return None
    plan = json.loads((ed_dir / "post_plan.json").read_text(encoding="utf-8"))
    slides_dir = ed_dir / "slides"
    slide_files = sorted(slides_dir.glob("slide_*.png"))
    plan["rendered_slides"] = [f"slides/{p.name}" for p in slide_files]
    if (slides_dir / "story.png").exists():
        plan["rendered_story"] = "slides/story.png"
    return plan


def list_editions(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    roots = [get_output_dir(cfg)]
    bundled = cfg["_paths"].get("bundled_output_dir")
    if bundled and bundled != cfg["_paths"]["output_dir"] and Path(bundled).exists():
        roots.append(Path(bundled))

    by_id: dict[str, dict[str, Any]] = {}
    for out_dir in roots:
        for p in out_dir.iterdir():
            if not p.is_dir() or p.name in by_id:
                continue
            plan_file = p / "post_plan.json"
            if not plan_file.exists():
                continue
            try:
                plan = json.loads(plan_file.read_text(encoding="utf-8"))
                slides = sorted((p / "slides").glob("slide_*.png"))
                by_id[p.name] = {
                    "edition_id": p.name,
                    "date_range_label": plan.get("date_range_label", ""),
                    "headline": plan.get("slides", [{}])[0].get("headline", p.name),
                    "theme": plan.get("theme", "editorial_luxury"),
                    "slide_count": len(slides),
                    "generated_at": plan.get("generated_at", ""),
                    "writer_mode": plan.get("writer_mode", "editorial"),
                }
            except Exception:
                continue
    return [by_id[k] for k in sorted(by_id.keys(), reverse=True)]


def build_edition_zip(cfg: dict[str, Any], edition_id: str) -> Path:
    src_dir = resolve_edition_dir_for_read(cfg, edition_id) or get_edition_dir(cfg, edition_id)
    dest_dir = get_edition_dir(cfg, edition_id)
    zip_path = dest_dir / f"{edition_id}_instagram_bundle.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for png in sorted((src_dir / "slides").glob("*.png")):
            zf.write(png, arcname=f"slides/{png.name}")
        for fname in ("caption.txt", "post_plan.json"):
            fpath = src_dir / fname
            if fpath.exists():
                zf.write(fpath, arcname=fname)
    return zip_path
