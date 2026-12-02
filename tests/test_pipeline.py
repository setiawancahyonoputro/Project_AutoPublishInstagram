"""Unit and integration tests for Weekly Real Estate Instagram Post Generator."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import requests
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_config
from src.news_fetcher import NewsArticle, fetch_weekly_news
from src.post_writer import generate_post_plan
from src.storage import build_edition_zip, get_seen_sets, record_edition_history, save_edition_artifacts
from src.visual_renderer import render_edition_visuals
from src.web_app import StudioHandler


SAMPLE_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Properti RSS</title>
    <item>
      <title>Suku Bunga KPR Turun, Penjualan Rumah Tapak Naik 15% - KONTAN</title>
      <link>https://example.com/news/1</link>
      <pubDate>Tue, 01 Dec 2026 08:00:00 GMT</pubDate>
      <source>KONTAN</source>
      <description>Penurunan bunga KPR memicu kenaikan minat beli rumah pertama.</description>
    </item>
    <item>
      <title>Foto : Suku Bunga KPR Turun, Penjualan Rumah Tapak Naik 15% - Bisnis.com - Foto</title>
      <link>https://example.com/news/1-dup</link>
      <pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate>
      <source>Bisnis.com</source>
      <description>Galeri foto.</description>
    </item>
    <item>
      <title>Menperin Ingin Apple Developer Academy Semakin Banyak - Detik</title>
      <link>https://example.com/news/noise</link>
      <pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
      <source>Detik</source>
      <description>Apple Developer Academy.</description>
    </item>
    <item>
      <title>Pemerintah Siapkan Insentif PPN DTP Properti Hingga Akhir Tahun - Kompas.com</title>
      <link>https://example.com/news/2</link>
      <pubDate>Mon, 30 Nov 2026 07:00:00 GMT</pubDate>
      <source>Kompas.com</source>
      <description>Insentif PPN DTP diperpanjang untuk mendorong serapan rumah siap huni.</description>
    </item>
    <item>
      <title>Berita Lama Properti Tahun Lalu - Media</title>
      <link>https://example.com/news/old</link>
      <pubDate>Wed, 11 Jun 2025 10:00:00 GMT</pubDate>
      <source>Media</source>
      <description>Harga rumah tahun lalu.</description>
    </item>
  </channel>
</rss>"""


class FakeResp:
    def __init__(self, content: bytes, status_code: int = 200) -> None:
        self.content = content
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError("HTTP error")


class PipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = load_config()
        self.cfg["_paths"]["output_dir"] = str(Path(self.tmp.name) / "output")
        self.cfg["_paths"]["data_dir"] = str(Path(self.tmp.name) / "data")
        self.cfg["llm"]["provider"] = "offline"
        self.cfg["news_sources"]["id"] = [{"name": "MockFeed", "url": "https://mock.local/rss", "weight": 1.0}]

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_fetch_filters_noise_stale_and_duplicates(self) -> None:
        now = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)
        with patch("src.news_fetcher.requests.get", return_value=FakeResp(SAMPLE_RSS_XML)):
            articles = fetch_weekly_news(self.cfg, now_utc=now)

        titles = [a.clean_title for a in articles]
        self.assertEqual(len(articles), 2)
        self.assertTrue(any("KPR" in t for t in titles))
        self.assertTrue(any("PPN DTP" in t for t in titles))
        self.assertFalse(any("Apple Developer Academy" in t for t in titles))
        self.assertFalse(any("Tahun Lalu" in t for t in titles))

    def test_generate_render_and_zip(self) -> None:
        arts = [
            NewsArticle(
                title="Suku Bunga KPR Turun, Penjualan Rumah Tapak Naik 15% - KONTAN",
                clean_title="Suku Bunga KPR Turun, Penjualan Rumah Tapak Naik 15%",
                source="KONTAN",
                url="https://example.com/1",
                published_at="2026-12-01 15:00 WIB",
                summary="Penurunan bunga KPR memicu kenaikan minat beli rumah pertama di Jabodetabek.",
                category="KPR & PEMBIAYAAN",
                score=6.5,
                feed_name="Mock",
            ),
            NewsArticle(
                title="Insentif PPN DTP Properti Dorong Penjualan Rumah Siap Huni - Kompas.com",
                clean_title="Insentif PPN DTP Properti Dorong Penjualan Rumah Siap Huni",
                source="Kompas.com",
                url="https://example.com/2",
                published_at="2026-11-30 14:00 WIB",
                summary="Pengembang melaporkan lonjakan akad rumah siap huni berkat insentif PPN DTP.",
                category="KEBIJAKAN & REGULASI",
                score=6.1,
                feed_name="Mock",
            ),
        ]
        plan = generate_post_plan(arts, self.cfg, edition_id="2026-W49")
        self.assertEqual(len(plan["slides"]), 5)  # cover + 2 stories + insight + cta
        self.assertLessEqual(len(plan["caption"]), 2200)

        save_edition_artifacts(self.cfg, "2026-W49", [a.to_dict() for a in arts], plan)
        render_info = render_edition_visuals(self.cfg, plan)

        self.assertEqual(len(render_info["slides"]), 5)
        ed_dir = Path(render_info["edition_dir"])
        with Image.open(ed_dir / render_info["slides"][0]) as im:
            self.assertEqual(im.size, (1080, 1350))
        with Image.open(ed_dir / render_info["story"]) as im_story:
            self.assertEqual(im_story.size, (1080, 1920))

        zip_path = build_edition_zip(self.cfg, "2026-W49")
        self.assertTrue(zip_path.exists())
        self.assertGreater(zip_path.stat().st_size, 10_000)

        record_edition_history(self.cfg, "2026-W49", [a.to_dict() for a in arts])
        urls, tokens = get_seen_sets(self.cfg)
        self.assertIn("https://example.com/1", urls)
        self.assertTrue(len(tokens) >= 2)

    def test_n8n_and_flowise_json_valid(self) -> None:
        n8n_path = ROOT / "integrations" / "n8n" / "weekly_property_ig_workflow.json"
        flowise_writer_path = ROOT / "integrations" / "flowise" / "property_ig_writer_chatflow.json"
        flowise_agent_path = ROOT / "integrations" / "flowise" / "property_ig_autonomous_agentflow.json"

        n8n_data = json.loads(n8n_path.read_text(encoding="utf-8"))
        writer_data = json.loads(flowise_writer_path.read_text(encoding="utf-8"))
        agent_data = json.loads(flowise_agent_path.read_text(encoding="utf-8"))

        self.assertGreaterEqual(len(n8n_data["nodes"]), 12)
        self.assertIn("Filter 7d, Dedup & Rank Top 4", n8n_data["connections"])
        self.assertIn("Auto-Publish to IG?", n8n_data["connections"])

        self.assertEqual(len(writer_data["nodes"]), 5)
        self.assertEqual(len(writer_data["edges"]), 3)

        self.assertEqual(len(agent_data["nodes"]), 6)
        self.assertEqual(len(agent_data["edges"]), 4)

    def test_web_api_health_and_integrations(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), StudioHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            r = requests.get(f"http://127.0.0.1:{port}/api/health", timeout=5)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.json()["ok"])

            r_cfg = requests.get(f"http://127.0.0.1:{port}/api/config", timeout=5)
            self.assertEqual(r_cfg.status_code, 200)
            self.assertIn("brand", r_cfg.json())

            r_int = requests.get(f"http://127.0.0.1:{port}/api/integrations", timeout=5)
            self.assertEqual(r_int.status_code, 200)
            data = r_int.json()
            self.assertIn("n8n", data)
            self.assertIn("flowise_chatflow", data)
            self.assertIn("flowise_agentflow", data)
            self.assertGreaterEqual(len(data["n8n"]["nodes"]), 10)
        finally:
            server.shutdown()
            server.server_close()

    def test_vercel_handler_and_serverless_storage(self) -> None:
        from api.index import handler as VercelHandler

        with patch.dict("os.environ", {"VERCEL": "1"}):
            vcfg = load_config()
            self.assertTrue(vcfg["_paths"]["readonly"])
            self.assertNotEqual(vcfg["_paths"]["output_dir"], vcfg["_paths"]["bundled_output_dir"])

            server = ThreadingHTTPServer(("127.0.0.1", 0), VercelHandler)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                r = requests.get(f"http://127.0.0.1:{port}/api/editions", timeout=5)
                self.assertEqual(r.status_code, 200)
                eds = r.json()["editions"]
                self.assertTrue(any(e["edition_id"] == "2026-W49" for e in eds))

                r_zip = requests.get(f"http://127.0.0.1:{port}/api/editions/2026-W49/download", timeout=5)
                self.assertEqual(r_zip.status_code, 200)
                self.assertGreater(len(r_zip.content), 10_000)

                r_pub = requests.post(
                    f"http://127.0.0.1:{port}/api/editions/2026-W49/publish",
                    json={"dry_run": True},
                    timeout=5,
                )
                self.assertEqual(r_pub.status_code, 200)
                self.assertTrue(r_pub.json()["ok"])
            finally:
                server.shutdown()
                server.server_close()

    def test_pillow_cloud_fallback_renderer(self) -> None:
        self.cfg["visual"]["renderer"] = "pillow"
        self.cfg["visual"]["theme"] = "modern_dark"
        arts = [
            NewsArticle(
                title="Harga Rumah Tapak Naik - KONTAN",
                clean_title="Harga Rumah Tapak Naik",
                source="KONTAN",
                url="https://example.com/p1",
                published_at="2026-12-01 10:00 WIB",
                summary="Permintaan hunian menengah tetap solid.",
                category="PASAR HUNIAN",
                score=5.0,
                feed_name="Mock",
            )
        ]
        plan = generate_post_plan(arts, self.cfg, edition_id="2026-W49-pil")
        save_edition_artifacts(self.cfg, "2026-W49-pil", [a.to_dict() for a in arts], plan)
        info = render_edition_visuals(self.cfg, plan)
        self.assertEqual(info["engine"], "pillow")
        ed_dir = Path(info["edition_dir"])
        with Image.open(ed_dir / info["slides"][1]) as im:
            self.assertEqual(im.size, (1080, 1350))


if __name__ == "__main__":
    unittest.main(verbosity=2)
