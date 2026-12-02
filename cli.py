"""CLI entry point for Weekly Real Estate Instagram Post Generator."""

from __future__ import annotations

import argparse
import json
import sys
import time
import webbrowser

import schedule

from src.config import load_config
from src.instagram_publisher import publish_carousel_to_instagram
from src.pipeline import run_weekly_pipeline
from src.storage import load_edition
from src.web_app import start_server


def cmd_generate(args: argparse.Namespace) -> int:
    cfg = load_config()
    result = run_weekly_pipeline(
        cfg=cfg,
        edition_id=args.edition,
        theme=args.theme,
        language=args.lang,
        max_stories=args.stories,
        ignore_history=args.ignore_history,
        publish=args.publish,
        dry_run_publish=args.dry_run_publish,
    )
    summary = {
        "edition_id": result["edition_id"],
        "edition_dir": result["edition_dir"],
        "articles_fetched": result["articles_fetched"],
        "stories_selected": result["stories_selected"],
        "writer_mode": result["writer_mode"],
        "theme": result["theme"],
        "slides": result["render"]["slides"],
        "story": result["render"]["story"],
        "render_engine": result["render"]["engine"],
        "publish": result["publish"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_studio(args: argparse.Namespace) -> int:
    cfg = load_config()
    host = args.host or cfg["dashboard"]["host"]
    port = args.port or int(cfg["dashboard"]["port"])
    if args.open:
        webbrowser.open(f"http://{host}:{port}")
    start_server(host=host, port=port)
    return 0


def cmd_publish(args: argparse.Namespace) -> int:
    cfg = load_config()
    plan = load_edition(cfg, args.edition_id)
    if not plan:
        print(f"Edisi {args.edition_id} tidak ditemukan.", file=sys.stderr)
        return 1
    slides = plan.get("rendered_slides", [])
    res = publish_carousel_to_instagram(cfg, args.edition_id, plan, slides, dry_run=not args.live)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    cfg = load_config()
    sched_cfg = cfg.get("schedule", {})
    day = (args.day or sched_cfg.get("day_of_week", "monday")).lower()
    at_time = args.time or sched_cfg.get("time", "08:00")

    valid_days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    if day not in valid_days:
        print(f"Hari tidak valid: {day}. Pilih salah satu dari {valid_days}", file=sys.stderr)
        return 1

    def _job() -> None:
        print(f"[Daemon] Menjalankan generator mingguan ({day} {at_time})...")
        try:
            res = run_weekly_pipeline(cfg=load_config())
            print(f"[Daemon] Selesai: {res['edition_id']} -> {res['edition_dir']}")
        except Exception as exc:
            print(f"[Daemon] Error: {exc}", file=sys.stderr)

    getattr(schedule.every(), day).at(at_time).do(_job)
    print(f"Scheduler mingguan aktif: setiap {day.upper()} pukul {at_time}. Tekan Ctrl+C untuk berhenti.")

    if args.run_now:
        _job()

    try:
        while True:
            schedule.run_pending()
            time.sleep(20)
    except KeyboardInterrupt:
        print("\nScheduler dihentikan.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Pembuat Postingan Instagram Properti Mingguan")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Ambil berita properti terbaru & buat carousel IG")
    p_gen.add_argument("--edition", help="ID edisi custom, mis. 2026-W49")
    p_gen.add_argument("--theme", choices=["editorial_luxury", "modern_dark", "clean_minimal"])
    p_gen.add_argument("--lang", choices=["id", "en"])
    p_gen.add_argument("--stories", type=int, help="Jumlah berita utama (default 4)")
    p_gen.add_argument("--ignore-history", action="store_true", help="Abaikan riwayat berita sebelumnya")
    p_gen.add_argument("--publish", action="store_true", help="Langsung publish ke Instagram Graph API")
    p_gen.add_argument("--dry-run-publish", action="store_true", help="Simulasi publish tanpa upload ke IG")
    p_gen.set_defaults(func=cmd_generate)

    p_studio = sub.add_parser("studio", help="Jalankan dashboard web preview & editor")
    p_studio.add_argument("--host")
    p_studio.add_argument("--port", type=int)
    p_studio.add_argument("--open", action="store_true", help="Buka browser otomatis")
    p_studio.set_defaults(func=cmd_studio)

    p_pub = sub.add_parser("publish", help="Publish edisi tersimpan ke Instagram")
    p_pub.add_argument("edition_id", help="ID edisi, mis. 2026-W49")
    p_pub.add_argument("--live", action="store_true", help="Publish sungguhan (tanpa flag ini = dry run)")
    p_pub.set_defaults(func=cmd_publish)

    p_dae = sub.add_parser("daemon", help="Jalankan penjadwal mingguan di latar belakang")
    p_dae.add_argument("--day", help="monday..sunday")
    p_dae.add_argument("--time", help="HH:MM")
    p_dae.add_argument("--run-now", action="store_true", help="Langsung jalankan 1x saat start")
    p_dae.set_defaults(func=cmd_daemon)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
