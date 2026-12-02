"""Configuration loading and path helpers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.yaml"
ENV_PATH = BASE_DIR / ".env"

DEFAULT_CONFIG: dict[str, Any] = {
    "brand": {
        "name": "Radar Properti",
        "handle": "@radarproperti.id",
        "tagline": "Intisari Berita Properti & KPR Mingguan",
        "website": "radarproperti.id",
        "footer_cta": "Simpan & bagikan ke teman yang lagi cari rumah!",
    },
    "content": {
        "language": "id",
        "market": "ID",
        "lookback_days": 7,
        "max_stories": 4,
        "include_story_slide": True,
        "tone": "informatif-editorial",
        "default_hashtags": [
            "#BeritaProperti",
            "#InvestasiProperti",
            "#InfoKPR",
            "#PropertiIndonesia",
            "#RumahImpian",
            "#PasarProperti",
            "#TipsProperti",
            "#UpdatePropertiMingguan",
        ],
    },
    "news_sources": {"id": [], "en": []},
    "visual": {
        "theme": "editorial_luxury",
        "slide_width": 1080,
        "slide_height": 1350,
        "story_width": 1080,
        "story_height": 1920,
        "renderer": "auto",
        "browser_path": "",
    },
    "llm": {
        "provider": "auto",
        "model": "",
        "temperature": 0.4,
    },
    "instagram": {
        "auto_publish": False,
        "graph_api_version": "v21.0",
    },
    "schedule": {
        "day_of_week": "monday",
        "time": "08:00",
    },
    "dashboard": {
        "host": "127.0.0.1",
        "port": 8787,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _is_serverless_or_readonly() -> bool:
    if os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"):
        return True
    try:
        probe = BASE_DIR / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return False
    except OSError:
        return True


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Load YAML configuration merged with defaults and environment variables."""
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=False)

    readonly = _is_serverless_or_readonly()
    runtime_root = Path(tempfile.gettempdir()) / "ig_studio" if readonly else BASE_DIR
    override_cfg_path = runtime_root / "config.override.yaml" if readonly else None

    target = config_path or CONFIG_PATH
    user_cfg: dict[str, Any] = {}
    if target.exists():
        with target.open("r", encoding="utf-8") as fh:
            user_cfg = yaml.safe_load(fh) or {}
    if override_cfg_path and override_cfg_path.exists():
        with override_cfg_path.open("r", encoding="utf-8") as fh:
            user_cfg = _deep_merge(user_cfg, yaml.safe_load(fh) or {})

    cfg = _deep_merge(DEFAULT_CONFIG, user_cfg)
    cfg["_paths"] = {
        "base_dir": str(BASE_DIR),
        "bundled_output_dir": str(BASE_DIR / "output"),
        "output_dir": str(runtime_root / "output"),
        "data_dir": str(runtime_root / "data"),
        "templates_dir": str(BASE_DIR / "templates"),
        "readonly": readonly,
        "override_config_path": str(override_cfg_path) if override_cfg_path else "",
    }
    cfg["_env"] = {
        "openai_api_key": os.getenv("OPENAI_API_KEY", "").strip(),
        "gemini_api_key": os.getenv("GEMINI_API_KEY", "").strip(),
        "openrouter_api_key": os.getenv("OPENROUTER_API_KEY", "").strip(),
        "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "").strip(),
        "ollama_model": os.getenv("OLLAMA_MODEL", "llama3.1").strip(),
        "ig_user_id": os.getenv("IG_USER_ID", "").strip(),
        "ig_access_token": os.getenv("IG_ACCESS_TOKEN", "").strip(),
        "public_image_base_url": os.getenv("PUBLIC_IMAGE_BASE_URL", "").strip(),
        "cloudinary_cloud_name": os.getenv("CLOUDINARY_CLOUD_NAME", "").strip(),
        "cloudinary_upload_preset": os.getenv("CLOUDINARY_UPLOAD_PRESET", "").strip(),
        "notify_webhook_url": os.getenv("NOTIFY_WEBHOOK_URL", "").strip(),
    }
    return cfg


def save_config(updated: dict[str, Any], config_path: Path | None = None) -> dict[str, Any]:
    """Persist editable config sections back to config.yaml (or /tmp override on read-only hosts)."""
    readonly = updated.get("_paths", {}).get("readonly", False) or _is_serverless_or_readonly()
    if readonly and not config_path:
        target = Path(tempfile.gettempdir()) / "ig_studio" / "config.override.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
    else:
        target = config_path or CONFIG_PATH

    clean = {k: v for k, v in updated.items() if not k.startswith("_")}
    with target.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(clean, fh, allow_unicode=True, sort_keys=False)
    return load_config(config_path)
