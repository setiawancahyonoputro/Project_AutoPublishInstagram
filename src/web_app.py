"""Lightweight HTTP web dashboard & REST API for previewing, editing, and automating weekly IG posts."""

from __future__ import annotations

import json
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from src.config import BASE_DIR, load_config, save_config
from src.pipeline import run_weekly_pipeline
from src.post_writer import generate_post_plan
from src.storage import (
    build_edition_zip,
    get_edition_dir,
    get_edition_id,
    list_editions,
    load_edition,
    resolve_edition_dir_for_read,
    resolve_output_asset_for_read,
    save_edition_artifacts,
)
from src.visual_renderer import render_edition_visuals
from src.instagram_publisher import publish_carousel_to_instagram

WEB_DIR = BASE_DIR / "web"


class StudioHandler(BaseHTTPRequestHandler):
    server_version = "WeeklyIGStudio/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy per-asset access logs unless debugging
        if os.getenv("STUDIO_DEBUG"):
            super().log_message(format, *args)

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, download_name: str | None = None) -> None:
        if not path.exists() or not path.is_file():
            self._send_json({"error": "File not found"}, HTTPStatus.NOT_FOUND)
            return
        data = path.read_bytes()
        mime, _ = mimetypes.guess_type(str(path))
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        cfg = load_config()

        if path == "/" or path == "/index.html":
            return self._send_file(WEB_DIR / "index.html")

        if path == "/api/health":
            return self._send_json({"ok": True, "current_edition": get_edition_id()})

        if path == "/api/config":
            safe_cfg = {k: v for k, v in cfg.items() if not k.startswith("_")}
            safe_cfg["capabilities"] = {
                "has_llm_key": any(
                    bool(cfg["_env"].get(k))
                    for k in ("openai_api_key", "gemini_api_key", "openrouter_api_key")
                ),
                "has_ig_credentials": bool(cfg["_env"].get("ig_user_id") and cfg["_env"].get("ig_access_token")),
                "has_public_image_host": bool(
                    cfg["_env"].get("public_image_base_url")
                    or (cfg["_env"].get("cloudinary_cloud_name") and cfg["_env"].get("cloudinary_upload_preset"))
                ),
            }
            return self._send_json(safe_cfg)

        if path == "/api/editions":
            return self._send_json({"editions": list_editions(cfg)})

        if path == "/api/integrations":
            integ_dir = BASE_DIR / "integrations"
            files = {
                "n8n": integ_dir / "n8n" / "weekly_property_ig_workflow.json",
                "flowise_chatflow": integ_dir / "flowise" / "property_ig_writer_chatflow.json",
                "flowise_agentflow": integ_dir / "flowise" / "property_ig_autonomous_agentflow.json",
            }
            payload: dict[str, Any] = {}
            for key, fpath in files.items():
                if fpath.exists():
                    raw_str = fpath.read_text(encoding="utf-8")
                    parsed_json = json.loads(raw_str)
                    nodes = parsed_json.get("nodes", [])
                    node_summaries = []
                    for n in nodes:
                        ntype = n.get("type") or n.get("data", {}).get("name") or ""
                        if "stickyNote" in ntype:
                            continue
                        node_summaries.append(
                            {
                                "id": n.get("id", ""),
                                "name": n.get("name") or n.get("data", {}).get("label") or n.get("id", ""),
                                "type": ntype,
                            }
                        )
                    payload[key] = {
                        "filename": fpath.name,
                        "rel_path": str(fpath.relative_to(BASE_DIR)).replace("\\", "/"),
                        "nodes": node_summaries,
                        "json": parsed_json,
                        "raw": raw_str,
                    }
            return self._send_json(payload)

        if path.startswith("/api/editions/"):
            parts = [p for p in path.split("/") if p]
            # /api/editions/<id> or /api/editions/<id>/download or /api/editions/<id>/news
            if len(parts) >= 3:
                ed_id = parts[2]
                if ed_id == "latest":
                    eds = list_editions(cfg)
                    if not eds:
                        return self._send_json({"error": "Belum ada edisi"}, HTTPStatus.NOT_FOUND)
                    ed_id = eds[0]["edition_id"]

                if len(parts) == 3:
                    plan = load_edition(cfg, ed_id)
                    if not plan:
                        return self._send_json({"error": "Edisi tidak ditemukan"}, HTTPStatus.NOT_FOUND)
                    return self._send_json(plan)

                if len(parts) == 4 and parts[3] == "download":
                    zip_path = build_edition_zip(cfg, ed_id)
                    return self._send_file(zip_path, download_name=zip_path.name)

                if len(parts) == 4 and parts[3] == "news":
                    ed_read_dir = resolve_edition_dir_for_read(cfg, ed_id)
                    raw_path = (ed_read_dir / "news_raw.json") if ed_read_dir else None
                    if not raw_path or not raw_path.exists():
                        return self._send_json({"articles": []})
                    return self._send_json({"articles": json.loads(raw_path.read_text(encoding="utf-8"))})

        if path.startswith("/output/"):
            rel = path[len("/output/"):].lstrip("/")
            target = resolve_output_asset_for_read(cfg, rel)
            if not target:
                return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            return self._send_file(target)

        return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        cfg = load_config()

        try:
            body = self._read_json_body()
        except Exception as exc:
            return self._send_json({"error": f"Invalid JSON: {exc}"}, HTTPStatus.BAD_REQUEST)

        if path == "/api/config":
            for section in ("brand", "content", "visual", "llm", "schedule"):
                if isinstance(body.get(section), dict):
                    cfg[section].update(body[section])
            new_cfg = save_config(cfg)
            return self._send_json({"ok": True, "config": {k: v for k, v in new_cfg.items() if not k.startswith("_")}})

        if path == "/api/generate":
            try:
                res = run_weekly_pipeline(
                    cfg=cfg,
                    edition_id=body.get("edition_id") or None,
                    theme=body.get("theme") or None,
                    language=body.get("language") or None,
                    max_stories=body.get("max_stories") or None,
                    ignore_history=bool(body.get("ignore_history", False)),
                    publish=False,
                )
                return self._send_json({"ok": True, "edition_id": res["edition_id"], "render": res["render"], "writer_mode": res["writer_mode"]})
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

        if path == "/api/render-external":
            # Endpoint for n8n / Flowise / external workflows to turn structured plan JSON into PNG slides
            try:
                ed_id = body.get("edition_id") or get_edition_id()
                plan = body.get("post_plan")
                if not plan:
                    return self._send_json({"error": "post_plan is required"}, HTTPStatus.BAD_REQUEST)
                plan["edition_id"] = ed_id
                plan.setdefault("brand", cfg["brand"])
                plan.setdefault("theme", cfg["visual"]["theme"])
                plan.setdefault("language", cfg["content"]["language"])
                save_edition_artifacts(cfg, ed_id, plan.get("sources", []), plan)
                render_info = render_edition_visuals(cfg, plan)
                return self._send_json({"ok": True, "edition_id": ed_id, "render": render_info})
            except Exception as exc:
                return self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

        if path.startswith("/api/editions/"):
            parts = [p for p in path.split("/") if p]
            if len(parts) == 4:
                ed_id, action = parts[2], parts[3]
                plan = load_edition(cfg, ed_id)
                if not plan:
                    return self._send_json({"error": "Edisi tidak ditemukan"}, HTTPStatus.NOT_FOUND)

                if action == "save":
                    try:
                        for k in ("theme", "slides", "caption", "story_slide", "brand"):
                            if k in body:
                                plan[k] = body[k]
                        src_read_dir = resolve_edition_dir_for_read(cfg, ed_id)
                        raw_path = (src_read_dir / "news_raw.json") if src_read_dir else None
                        raw_articles = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path and raw_path.exists() else []
                        save_edition_artifacts(cfg, ed_id, raw_articles, plan)
                        render_info = render_edition_visuals(cfg, plan)
                        return self._send_json({"ok": True, "render": render_info})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

                if action == "publish":
                    try:
                        dry_run = bool(body.get("dry_run", True))
                        slide_rels = plan.get("rendered_slides", [])
                        pub_res = publish_carousel_to_instagram(cfg, ed_id, plan, slide_rels, dry_run=dry_run)
                        return self._send_json({"ok": True, "publish": pub_res})
                    except Exception as exc:
                        return self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

        return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)


def start_server(host: str | None = None, port: int | None = None) -> None:
    cfg = load_config()
    env_port = os.getenv("PORT")
    h = host or ("0.0.0.0" if env_port else cfg["dashboard"].get("host", "127.0.0.1"))
    p = int(port or env_port or cfg["dashboard"].get("port", 8787))
    server = ThreadingHTTPServer((h, p), StudioHandler)
    print(f"Studio Instagram Mingguan berjalan di http://{h}:{p}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()
