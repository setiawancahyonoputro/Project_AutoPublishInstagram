"""Render Instagram Carousel slides (1080x1350) and Story (1080x1920) to PNG."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import textwrap
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image, ImageDraw, ImageFont

from src.storage import get_edition_dir


def find_browser_executable(cfg: dict[str, Any]) -> str | None:
    configured = (cfg.get("visual", {}).get("browser_path") or "").strip()
    if configured and Path(configured).exists():
        return configured

    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    for cmd in ("google-chrome", "chromium", "msedge", "chrome"):
        found = shutil.which(cmd)
        if found:
            return found
    return None


def _render_html_with_browser(
    browser_exe: str,
    html_content: str,
    output_png: Path,
    width: int,
    height: int,
) -> None:
    output_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.mkdtemp(prefix="ig_render_"))
    try:
        html_file = tmp_dir / "slide.html"
        profile_dir = tmp_dir / "profile"
        profile_dir.mkdir(exist_ok=True)
        html_file.write_text(html_content, encoding="utf-8")

        cmd = [
            browser_exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--user-data-dir={profile_dir}",
            f"--window-size={width},{height}",
            f"--screenshot={output_png}",
            html_file.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if res.returncode != 0 or not output_png.exists():
            raise RuntimeError(f"Browser screenshot failed (rc={res.returncode}): {res.stderr[:300]}")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _load_pil_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _theme_palette(theme: str, is_cover_or_cta: bool) -> dict[str, tuple[int, int, int]]:
    if theme == "modern_dark":
        return {
            "bg": (11, 17, 32),
            "surface": (22, 32, 51),
            "surface_alt": (30, 41, 59),
            "fg": (248, 250, 252),
            "muted": (148, 163, 184),
            "accent": (245, 158, 11),
            "pill_bg": (30, 41, 59),
            "pill_fg": (245, 158, 11),
        }
    if theme == "clean_minimal":
        if is_cover_or_cta:
            return {
                "bg": (30, 26, 24),
                "surface": (45, 39, 36),
                "surface_alt": (56, 48, 44),
                "fg": (250, 248, 245),
                "muted": (214, 206, 198),
                "accent": (194, 89, 63),
                "pill_bg": (56, 48, 44),
                "pill_fg": (250, 248, 245),
            }
        return {
            "bg": (250, 248, 245),
            "surface": (255, 255, 255),
            "surface_alt": (243, 237, 229),
            "fg": (24, 24, 27),
            "muted": (82, 82, 91),
            "accent": (194, 89, 63),
            "pill_bg": (239, 230, 220),
            "pill_fg": (154, 62, 40),
        }
    # editorial_luxury
    if is_cover_or_cta:
        return {
            "bg": (13, 40, 32),
            "surface": (24, 58, 47),
            "surface_alt": (20, 49, 40),
            "fg": (248, 245, 238),
            "muted": (196, 210, 202),
            "accent": (200, 162, 83),
            "pill_bg": (29, 69, 56),
            "pill_fg": (200, 162, 83),
        }
    return {
        "bg": (247, 243, 236),
        "surface": (255, 255, 255),
        "surface_alt": (239, 232, 220),
        "fg": (19, 34, 28),
        "muted": (75, 93, 86),
        "accent": (200, 162, 83),
        "pill_bg": (13, 40, 32),
        "pill_fg": (233, 209, 153),
    }


def _render_slide_pillow_fallback(
    slide: dict[str, Any],
    post_plan: dict[str, Any],
    output_png: Path,
    width: int,
    height: int,
) -> None:
    """Styled Pillow fallback renderer used in serverless/cloud environments without Chrome."""
    is_cover_or_cta = slide.get("type") in ("cover", "cta")
    pal = _theme_palette(post_plan.get("theme", "editorial_luxury"), is_cover_or_cta)

    img = Image.new("RGB", (width, height), pal["bg"])
    draw = ImageDraw.Draw(img)
    font_small = _load_pil_font(20, bold=True)
    font_kicker = _load_pil_font(24, bold=True)
    font_title = _load_pil_font(52, bold=True)
    font_body = _load_pil_font(28, bold=False)
    font_bold = _load_pil_font(28, bold=True)

    brand = post_plan.get("brand", {})
    initials = "".join(w[0] for w in (brand.get("name") or "RP").split() if w).upper()[:2] or "RP"
    draw.rounded_rectangle([(72, 58), (122, 108)], radius=12, fill=pal["accent"])
    draw.text((82, 70), initials, fill=(14, 25, 20), font=font_small)
    draw.text((140, 62), brand.get("name", "Radar Properti"), fill=pal["fg"], font=font_kicker)
    draw.text((140, 92), brand.get("handle", "@radarproperti.id"), fill=pal["muted"], font=font_small)

    draw.rounded_rectangle([(width - 190, 62), (width - 72, 108)], radius=22, fill=pal["pill_bg"])
    draw.text((width - 166, 73), f"{slide['index']:02d} / {slide['total']:02d}", fill=pal["pill_fg"], font=font_small)
    draw.line([(72, 134), (width - 72, 134)], fill=pal["surface_alt"], width=2)

    y = 190
    kicker = slide.get("kicker") or slide.get("category") or ""
    if kicker:
        k_txt = str(kicker).upper()
        badge_w = min(width - 144, max(240, len(k_txt) * 15 + 48))
        draw.rounded_rectangle([(72, y), (72 + badge_w, y + 48)], radius=24, fill=pal["surface_alt"], outline=pal["accent"], width=2)
        draw.text((96, y + 11), k_txt, fill=pal["accent"], font=font_small)
        y += 84

    for line in textwrap.wrap(slide.get("headline", ""), width=28):
        draw.text((72, y), line, fill=pal["fg"], font=font_title)
        y += 66
    y += 28

    if slide.get("subheadline"):
        for line in textwrap.wrap(slide["subheadline"], width=44):
            draw.text((72, y), line, fill=pal["muted"], font=font_body)
            y += 42
        y += 26

    bullets = slide.get("bullets", [])
    if bullets:
        card_top = y
        est_lines = sum(max(1, len(textwrap.wrap(b, width=40))) for b in bullets)
        card_h = est_lines * 42 + len(bullets) * 32 + 44
        draw.rounded_rectangle([(72, card_top), (width - 72, card_top + card_h)], radius=24, fill=pal["surface"])
        cy = card_top + 32
        for idx_b, b in enumerate(bullets, start=1):
            draw.rounded_rectangle([(104, cy + 4), (138, cy + 38)], radius=9, fill=pal["surface_alt"])
            draw.text((115, cy + 8), str(idx_b), fill=pal["accent"], font=font_small)
            for line in textwrap.wrap(b, width=38):
                draw.text((156, cy), line, fill=pal["fg"], font=font_body)
                cy += 42
            cy += 22
        y = card_top + card_h + 28

    if slide.get("takeaway"):
        draw.rounded_rectangle([(72, y), (width - 72, y + 122)], radius=18, fill=pal["surface_alt"])
        draw.rectangle([(72, y + 12), (80, y + 110)], fill=pal["accent"])
        draw.text((104, y + 20), "INTI DAMPAK", fill=pal["accent"], font=font_small)
        for line in textwrap.wrap(slide["takeaway"], width=44)[:2]:
            draw.text((104, y + 52), line, fill=pal["fg"], font=font_bold)
            y += 34
        y += 110

    for idx_pt, pt in enumerate(slide.get("points", []), start=1):
        draw.rounded_rectangle([(72, y), (width - 72, y + 150)], radius=22, fill=pal["surface"])
        draw.rounded_rectangle([(100, y + 28), (150, y + 78)], radius=12, fill=pal["pill_bg"])
        draw.text((112, y + 40), f"0{idx_pt}", fill=pal["pill_fg"], font=font_small)
        draw.text((172, y + 24), pt.get("label", ""), fill=pal["accent"], font=font_bold)
        py = y + 64
        for line in textwrap.wrap(pt.get("detail", ""), width=40)[:2]:
            draw.text((172, py), line, fill=pal["fg"], font=font_body)
            py += 38
        y += 172

    if slide.get("question"):
        draw.rounded_rectangle([(72, y), (width - 72, y + 200)], radius=26, fill=pal["surface"])
        qy = y + 36
        for line in textwrap.wrap(slide["question"], width=40)[:3]:
            draw.text((104, qy), line, fill=pal["fg"], font=font_body)
            qy += 44

    if slide.get("source_label"):
        draw.text((72, height - 165), f"Sumber: {slide['source_label']}", fill=pal["muted"], font=font_small)

    # Footer + pagination dots
    draw.line([(72, height - 110), (width - 72, height - 110)], fill=pal["surface_alt"], width=2)
    draw.text((72, height - 80), f"{brand.get('website') or brand.get('handle', '')} • {post_plan.get('date_range_label', '')}", fill=pal["muted"], font=font_small)
    dot_x = width - 72 - (slide["total"] * 22)
    for d in range(1, slide["total"] + 1):
        w_dot = 26 if d == slide["index"] else 10
        color_dot = pal["accent"] if d == slide["index"] else pal["surface_alt"]
        draw.rounded_rectangle([(dot_x, height - 74), (dot_x + w_dot, height - 64)], radius=5, fill=color_dot)
        dot_x += w_dot + 10

    output_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(output_png, format="PNG")


def render_edition_visuals(cfg: dict[str, Any], post_plan: dict[str, Any]) -> dict[str, Any]:
    """Render all Carousel slides + Story graphic + portable preview.html for an edition."""
    edition_id = post_plan["edition_id"]
    ed_dir = get_edition_dir(cfg, edition_id)
    slides_dir = ed_dir / "slides"
    templates_dir = Path(cfg["_paths"]["templates_dir"])

    visual_cfg = cfg.get("visual", {})
    width = int(visual_cfg.get("slide_width", 1080))
    height = int(visual_cfg.get("slide_height", 1350))
    story_w = int(visual_cfg.get("story_width", 1080))
    story_h = int(visual_cfg.get("story_height", 1920))
    pref_renderer = (visual_cfg.get("renderer") or "auto").lower()

    browser_exe = None if pref_renderer == "pillow" else find_browser_executable(cfg)
    engine_used = "browser" if browser_exe else "pillow"

    jinja_env = Environment(
        loader=FileSystemLoader(str(templates_dir)),
        autoescape=select_autoescape(["html"]),
    )
    slide_tpl = jinja_env.get_template("carousel_slide.html")
    story_tpl = jinja_env.get_template("story_slide.html")

    render_jobs: list[tuple[dict[str, Any], str, Path, int, int]] = []
    rendered_slide_paths: list[str] = []

    # Clean old slide PNGs if slide count changed
    for old_png in slides_dir.glob("slide_*.png"):
        old_png.unlink(missing_ok=True)

    for slide in post_plan.get("slides", []):
        out_png = slides_dir / f"slide_{slide['index']:02d}.png"
        rendered_slide_paths.append(f"slides/{out_png.name}")
        html_str = slide_tpl.render(
            slide=slide,
            brand=post_plan.get("brand", {}),
            theme=post_plan.get("theme", "editorial_luxury"),
            language=post_plan.get("language", "id"),
            date_range_label=post_plan.get("date_range_label", ""),
        )
        render_jobs.append((slide, html_str, out_png, width, height))

    include_story = bool(cfg.get("content", {}).get("include_story_slide", True))
    story_rel_path: str | None = None
    if include_story and post_plan.get("story_slide"):
        story_png = slides_dir / "story.png"
        story_rel_path = "slides/story.png"
        story_html = story_tpl.render(
            story_slide=post_plan["story_slide"],
            brand=post_plan.get("brand", {}),
            theme=post_plan.get("theme", "editorial_luxury"),
            language=post_plan.get("language", "id"),
        )
        fake_story_slide = {
            "index": 1,
            "total": 1,
            "type": "cover",
            "kicker": post_plan["story_slide"].get("kicker", ""),
            "headline": post_plan["story_slide"].get("headline", ""),
            "bullets": post_plan["story_slide"].get("highlights", []),
        }
        render_jobs.append((fake_story_slide, story_html, story_png, story_w, story_h))

    if browser_exe:
        def _run_job(job: tuple[dict[str, Any], str, Path, int, int]) -> None:
            _, html_str, out_png, w, h = job
            _render_html_with_browser(browser_exe, html_str, out_png, w, h)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(_run_job, render_jobs))
    else:
        for slide, _, out_png, w, h in render_jobs:
            _render_slide_pillow_fallback(slide, post_plan, out_png, w, h)

    # Write a standalone preview.html for easy viewing in any browser
    imgs_html = "\n".join(
        f'<div class="card"><div class="lbl">Slide {i+1}</div><img src="{p}" alt="Slide {i+1}"/></div>'
        for i, p in enumerate(rendered_slide_paths)
    )
    if story_rel_path:
        imgs_html += f'\n<div class="card"><div class="lbl">IG Story (9:16)</div><img src="{story_rel_path}" alt="IG Story"/></div>'

    preview_html = f"""<!DOCTYPE html>
<html lang="id"><head><meta charset="UTF-8"><title>{edition_id} - Preview</title>
<style>body{{font-family:Segoe UI,sans-serif;background:#111827;color:#f3f4f6;margin:0;padding:32px}}
.grid{{display:flex;gap:20px;overflow-x:auto;padding-bottom:16px}}.card{{flex:0 0 320px;background:#1f2937;padding:12px;border-radius:12px}}
.card img{{width:100%;border-radius:8px;display:block}}.lbl{{font-size:13px;font-weight:700;margin-bottom:8px;color:#fbbf24}}
pre{{background:#1f2937;padding:20px;border-radius:12px;white-space:pre-wrap;line-height:1.5;max-width:860px}}</style></head>
<body><h1>{post_plan.get('brand', {}).get('name', 'Radar Properti')} — {edition_id} ({post_plan.get('date_range_label', '')})</h1>
<div class="grid">{imgs_html}</div><h2>Instagram Caption</h2><pre>{post_plan.get('caption', '')}</pre></body></html>"""
    (ed_dir / "preview.html").write_text(preview_html, encoding="utf-8")

    return {
        "engine": engine_used,
        "slides": rendered_slide_paths,
        "story": story_rel_path,
        "edition_dir": str(ed_dir),
    }
