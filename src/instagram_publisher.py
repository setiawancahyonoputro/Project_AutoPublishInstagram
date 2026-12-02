"""Instagram Graph API publisher, Cloudinary uploader, and webhook notifier."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests

from src.storage import get_edition_dir


def upload_to_cloudinary(image_path: Path, cloud_name: str, upload_preset: str) -> str:
    url = f"https://api.cloudinary.com/v1_1/{cloud_name}/image/upload"
    with image_path.open("rb") as fh:
        resp = requests.post(
            url,
            data={"upload_preset": upload_preset},
            files={"file": fh},
            timeout=30,
        )
    resp.raise_for_status()
    return resp.json()["secure_url"]


def resolve_public_image_urls(
    cfg: dict[str, Any],
    edition_id: str,
    slide_rel_paths: list[str],
) -> list[str]:
    """Resolve publicly accessible HTTPS URLs required by Instagram Graph API."""
    env = cfg.get("_env", {})
    ed_dir = get_edition_dir(cfg, edition_id)

    cloud_name = env.get("cloudinary_cloud_name", "")
    upload_preset = env.get("cloudinary_upload_preset", "")
    if cloud_name and upload_preset:
        return [
            upload_to_cloudinary(ed_dir / rel, cloud_name, upload_preset)
            for rel in slide_rel_paths
        ]

    base_url = env.get("public_image_base_url", "").rstrip("/")
    if base_url:
        return [f"{base_url}/output/{edition_id}/{rel.lstrip('/')}" for rel in slide_rel_paths]

    raise RuntimeError(
        "Instagram Graph API membutuhkan URL gambar publik. Set PUBLIC_IMAGE_BASE_URL "
        "atau CLOUDINARY_CLOUD_NAME + CLOUDINARY_UPLOAD_PRESET di file .env."
    )


def _wait_container_ready(
    container_id: str,
    access_token: str,
    api_version: str,
    max_wait_sec: int = 60,
) -> None:
    url = f"https://graph.facebook.com/{api_version}/{container_id}"
    deadline = time.time() + max_wait_sec
    while time.time() < deadline:
        resp = requests.get(
            url,
            params={"fields": "status_code,status", "access_token": access_token},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        status = data.get("status_code", "")
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container {container_id} failed: {data}")
        time.sleep(2)
    raise TimeoutError(f"Instagram container {container_id} did not finish within {max_wait_sec}s")


def publish_carousel_to_instagram(
    cfg: dict[str, Any],
    edition_id: str,
    post_plan: dict[str, Any],
    slide_rel_paths: list[str],
    dry_run: bool = False,
) -> dict[str, Any]:
    """Publish rendered carousel PNGs + caption via official Meta Instagram Graph API."""
    env = cfg.get("_env", {})
    ig_user_id = env.get("ig_user_id", "")
    access_token = env.get("ig_access_token", "")
    api_version = cfg.get("instagram", {}).get("graph_api_version", "v21.0")
    caption = post_plan.get("caption", "")

    if not ig_user_id or not access_token:
        return {
            "status": "skipped",
            "reason": "IG_USER_ID dan IG_ACCESS_TOKEN belum diisi di .env",
            "dry_run": dry_run,
        }

    image_urls = resolve_public_image_urls(cfg, edition_id, slide_rel_paths)
    if dry_run:
        return {
            "status": "dry_run_ok",
            "ig_user_id": ig_user_id,
            "image_count": len(image_urls),
            "image_urls": image_urls,
            "caption_length": len(caption),
        }

    base_graph = f"https://graph.facebook.com/{api_version}/{ig_user_id}"

    # 1. Create child item containers
    children_ids: list[str] = []
    for img_url in image_urls:
        resp = requests.post(
            f"{base_graph}/media",
            data={
                "image_url": img_url,
                "is_carousel_item": "true",
                "access_token": access_token,
            },
            timeout=30,
        )
        resp.raise_for_status()
        cid = resp.json()["id"]
        _wait_container_ready(cid, access_token, api_version)
        children_ids.append(cid)

    # 2. Create parent carousel container
    parent_resp = requests.post(
        f"{base_graph}/media",
        data={
            "media_type": "CAROUSEL",
            "children": ",".join(children_ids),
            "caption": caption,
            "access_token": access_token,
        },
        timeout=30,
    )
    parent_resp.raise_for_status()
    parent_id = parent_resp.json()["id"]
    _wait_container_ready(parent_id, access_token, api_version)

    # 3. Publish carousel
    pub_resp = requests.post(
        f"{base_graph}/media_publish",
        data={
            "creation_id": parent_id,
            "access_token": access_token,
        },
        timeout=30,
    )
    pub_resp.raise_for_status()
    media_id = pub_resp.json()["id"]

    return {
        "status": "published",
        "media_id": media_id,
        "children_ids": children_ids,
        "image_urls": image_urls,
    }


def send_webhook_notification(
    cfg: dict[str, Any],
    edition_id: str,
    post_plan: dict[str, Any],
    publish_result: dict[str, Any] | None = None,
) -> bool:
    webhook_url = cfg.get("_env", {}).get("notify_webhook_url", "")
    if not webhook_url:
        return False

    headline = post_plan.get("slides", [{}])[0].get("headline", edition_id)
    payload = {
        "event": "weekly_instagram_edition_ready",
        "edition_id": edition_id,
        "date_range": post_plan.get("date_range_label", ""),
        "headline": headline,
        "slide_count": len(post_plan.get("slides", [])),
        "publish_result": publish_result or {"status": "local_ready"},
        "text": (
            f"Postingan Instagram Properti {edition_id} ({post_plan.get('date_range_label', '')}) "
            f"siap! Judul: {headline}"
        ),
    }
    try:
        resp = requests.post(webhook_url, json=payload, timeout=10)
        return resp.ok
    except Exception:
        return False
