"""End-to-end weekly Instagram generation pipeline."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.config import load_config
from src.instagram_publisher import publish_carousel_to_instagram, send_webhook_notification
from src.news_fetcher import fetch_weekly_news
from src.post_writer import generate_post_plan
from src.storage import (
    get_edition_id,
    get_seen_sets,
    record_edition_history,
    save_edition_artifacts,
)
from src.visual_renderer import render_edition_visuals


def run_weekly_pipeline(
    cfg: dict[str, Any] | None = None,
    edition_id: str | None = None,
    theme: str | None = None,
    language: str | None = None,
    max_stories: int | None = None,
    ignore_history: bool = False,
    publish: bool | None = None,
    dry_run_publish: bool = False,
) -> dict[str, Any]:
    """Fetch weekly property news, synthesize carousel + caption, render PNGs, and optionally publish."""
    working_cfg = deepcopy(cfg or load_config())

    if theme:
        working_cfg["visual"]["theme"] = theme
    if language:
        working_cfg["content"]["language"] = language
    if max_stories:
        working_cfg["content"]["max_stories"] = int(max_stories)

    target_edition = edition_id or get_edition_id()

    if ignore_history:
        seen_urls, seen_tokens = set(), []
    else:
        seen_urls, seen_tokens = get_seen_sets(working_cfg, exclude_edition=target_edition)

    articles = fetch_weekly_news(
        working_cfg,
        seen_urls=seen_urls,
        seen_title_tokens=seen_tokens,
    )
    # If every single article was already seen in prior runs, gracefully allow fallback without history filter
    if not articles and not ignore_history:
        articles = fetch_weekly_news(working_cfg)

    if not articles:
        raise RuntimeError(
            "Tidak menemukan berita properti dalam rentang waktu yang dikonfigurasi. "
            "Coba tambah lookback_days atau cek koneksi internet."
        )

    post_plan = generate_post_plan(articles, working_cfg, edition_id=target_edition)
    raw_dicts = [a.to_dict() for a in articles]

    ed_dir = save_edition_artifacts(working_cfg, target_edition, raw_dicts, post_plan)
    render_info = render_edition_visuals(working_cfg, post_plan)
    record_edition_history(working_cfg, target_edition, post_plan.get("sources", []))

    should_publish = (
        publish
        if publish is not None
        else bool(working_cfg.get("instagram", {}).get("auto_publish", False))
    )

    publish_result: dict[str, Any] = {"status": "not_requested"}
    if should_publish or dry_run_publish:
        publish_result = publish_carousel_to_instagram(
            working_cfg,
            target_edition,
            post_plan,
            render_info["slides"],
            dry_run=dry_run_publish,
        )

    notified = send_webhook_notification(working_cfg, target_edition, post_plan, publish_result)

    return {
        "edition_id": target_edition,
        "edition_dir": str(ed_dir),
        "articles_fetched": len(articles),
        "stories_selected": len(post_plan.get("sources", [])),
        "writer_mode": post_plan.get("writer_mode"),
        "theme": post_plan.get("theme"),
        "render": render_info,
        "publish": publish_result,
        "webhook_notified": notified,
        "post_plan": post_plan,
    }
