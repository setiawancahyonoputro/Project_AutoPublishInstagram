"""Generate structured Instagram Carousel slides, Story teaser, and Caption from news."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from src.news_fetcher import NewsArticle

WIB = timezone(timedelta(hours=7))

ID_MONTHS = {
    1: "JAN", 2: "FEB", 3: "MAR", 4: "APR", 5: "MEI", 6: "JUN",
    7: "JUL", 8: "AGU", 9: "SEP", 10: "OKT", 11: "NOV", 12: "DES",
}

CATEGORY_INSIGHTS_ID: dict[str, tuple[str, list[str], str]] = {
    "KPR & PEMBIAYAAN": (
        "Cermati arah suku bunga & program pembiayaan agar cicilan tetap aman di rasio maks. 30% penghasilan.",
        [
            "Bandingkan skema bunga fixed awal dan floating sebelum akad KPR.",
            "Cek kuota FLPP/KUR perumahan serta syarat penghasilan bagi pembeli rumah pertama.",
        ],
        "Simulasi ulang cicilan KPR sebelum booking unit.",
    ),
    "KEBIJAKAN & REGULASI": (
        "Perubahan insentif dan aturan pemerintah langsung memengaruhi biaya akuisisi dan suplai rumah.",
        [
            "Manfaatkan jendela insentif pajak/subsidi resmi sebelum kuota atau masa berlaku habis.",
            "Pastikan legalitas pengembang & kepatuhan izin (PBG/SLF) sebelum tanda jadi.",
        ],
        "Pantau aturan insentif aktif yang bisa menekan DP & pajak.",
    ),
    "INVESTASI & KOMERSIAL": (
        "Sektor komersial dan kawasan produktif menunjukkan fokus selektif investor pada aset berimbal hasil stabil.",
        [
            "Prioritaskan properti di koridor pertumbuhan industri, logistik, atau kawasan transit.",
            "Hitung net yield sewa dan likuiditas keluar sebelum mengambil posisi investasi.",
        ],
        "Fokus ke lokasi berpermintaan riil & arus kas sewa sehat.",
    ),
    "INFRASTRUKTUR & KAWASAN": (
        "Konektivitas dan optimalisasi lahan strategis menjadi pendorong utama kenaikan nilai kawasan.",
        [
            "Aset dekat simpul transportasi (TOD/tol) cenderung lebih tahan terhadap fluktuasi pasar.",
            "Verifikasi progres fisik infrastruktur vs rencana di atas kertas.",
        ],
        "Cek jarak riil ke akses transportasi sebelum beli lahan/hunian.",
    ),
    "PASAR HUNIAN": (
        "Dinamika pasokan dan daya beli minggu ini memberi petunjuk segmen hunian mana yang paling likuid.",
        [
            "Segmen rumah tapak menengah-bawah dan proyek siap huni masih mendominasi serapan pasar.",
            "Negosiasikan promo pengembang (free biaya akad/BPHTB) untuk menekan uang muka riil.",
        ],
        "Bandingkan harga per m2 antar-proyek sekitar sebelum menawar.",
    ),
}


def format_date_range(lookback_days: int, language: str, now_dt: datetime | None = None) -> str:
    end_dt = (now_dt or datetime.now(WIB)).astimezone(WIB)
    start_dt = end_dt - timedelta(days=max(1, lookback_days - 1))
    if language == "en":
        return f"{start_dt.strftime('%d %b').upper()} – {end_dt.strftime('%d %b %Y').upper()}"
    return (
        f"{start_dt.day:02d} {ID_MONTHS[start_dt.month]} – "
        f"{end_dt.day:02d} {ID_MONTHS[end_dt.month]} {end_dt.year}"
    )


def _truncate_clean(text: str, max_chars: int) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= max_chars:
        return text
    cut = text[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    return f"{cut}…"


def _detect_llm_provider(cfg: dict[str, Any]) -> tuple[str, str, str]:
    llm_cfg = cfg.get("llm", {})
    env = cfg.get("_env", {})
    pref = (llm_cfg.get("provider") or "auto").lower()
    custom_model = (llm_cfg.get("model") or "").strip()

    if pref == "offline":
        return "offline", "", ""

    if pref in ("auto", "openai") and env.get("openai_api_key"):
        return "openai", env["openai_api_key"], custom_model or "gpt-4o-mini"
    if pref in ("auto", "gemini") and env.get("gemini_api_key"):
        return "gemini", env["gemini_api_key"], custom_model or "gemini-2.5-flash"
    if pref in ("auto", "openrouter") and env.get("openrouter_api_key"):
        return "openrouter", env["openrouter_api_key"], custom_model or "openai/gpt-4o-mini"
    if pref == "ollama" and env.get("ollama_base_url"):
        return "ollama", env["ollama_base_url"], custom_model or env.get("ollama_model", "llama3.1")
    if pref == "auto" and env.get("ollama_base_url"):
        # Only use Ollama in auto mode if reachable quickly
        try:
            r = requests.get(f"{env['ollama_base_url'].rstrip('/')}/api/tags", timeout=1.5)
            if r.status_code == 200:
                return "ollama", env["ollama_base_url"], custom_model or env.get("ollama_model", "llama3.1")
        except Exception:
            pass

    return "offline", "", ""


def _build_llm_prompt(articles: list[NewsArticle], cfg: dict[str, Any], date_range: str) -> str:
    language = cfg.get("content", {}).get("language", "id")
    tone = cfg.get("content", {}).get("tone", "informatif-editorial")
    brand = cfg.get("brand", {})
    lang_label = "Bahasa Indonesia" if language == "id" else "English"

    articles_text = "\n".join(
        f"{idx+1}. [{a.category}] {a.clean_title} (Sumber: {a.source}, Tanggal: {a.published_at})"
        + (f"\n   Ringkasan: {a.summary}" if a.summary else "")
        for idx, a in enumerate(articles)
    )

    return f"""Kamu adalah Editor Konten Instagram Properti profesional untuk akun {brand.get('handle', '@radarproperti.id')}.
Buat konten Carousel Instagram Mingguan dalam {lang_label} dengan gaya {tone} berdasarkan {len(articles)} berita properti terbaru periode {date_range}:

{articles_text}

ATURAN KETAT:
- Kembalikan HANYA JSON valid (tanpa markdown fence).
- Fakta HARUS mengacu pada berita di atas; jangan mengarang angka/fakta baru.
- Buat headline tajam, padat, maksimal 11 kata per slide agar muat sempurna di desain 1080x1350.
- Struktur JSON yang wajib diikuti:
{{
  "cover_kicker": "EDISI MINGGUAN • {date_range}",
  "cover_headline": "Judul utama merangkum tren properti minggu ini (maks 10 kata)",
  "cover_subheadline": "1 kalimat pengantar padat (maks 18 kata)",
  "cover_tags": ["Tag 1", "Tag 2", "Tag 3"],
  "story_cards": [
    {{
      "category": "KATEGORI BERITA",
      "headline": "Headline ringkas & menarik (maks 12 kata)",
      "bullets": [
        "Poin fakta utama dari berita (maks 18 kata)",
        "Implikasi praktis untuk pembeli atau investor (maks 18 kata)"
      ],
      "takeaway": "1 kalimat inti singkat (maks 12 kata)",
      "source_label": "Nama Media • Tanggal"
    }}
  ],
  "insight_title": "Apa Artinya Buat Kamu Minggu Ini?",
  "insight_points": [
    {{"label": "Untuk Pembeli Rumah Pertama", "detail": "Saran praktis 1 kalimat (maks 18 kata)"}},
    {{"label": "Untuk Investor Properti", "detail": "Saran praktis 1 kalimat (maks 18 kata)"}},
    {{"label": "Yang Perlu Dipantau", "detail": "Sinyal pasar minggu depan 1 kalimat (maks 18 kata)"}}
  ],
  "cta_headline": "Kalimat ajakan diskusi singkat (maks 10 kata)",
  "cta_question": "1 pertanyaan pemicu komentar untuk audiens properti",
  "caption_hook": "1 kalimat pembuka Instagram yang kuat dengan 1-2 emoji",
  "caption_body": "Rekap 4 berita dalam format bullet rapi (maks 900 karakter)",
  "caption_cta": "Ajakan simpan/share + pertanyaan diskusi",
  "hashtags": ["#BeritaProperti", "#InfoKPR", "#InvestasiProperti", "#PropertiIndonesia", "#PasarProperti", "#RumahImpian"]
}}"""


def _parse_json_response(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        cleaned = match.group(0)
    return json.loads(cleaned)


def _call_llm(provider: str, secret_or_url: str, model: str, prompt: str, temperature: float) -> dict[str, Any]:
    if provider in ("openai", "openrouter"):
        url = (
            "https://api.openai.com/v1/chat/completions"
            if provider == "openai"
            else "https://openrouter.ai/api/v1/chat/completions"
        )
        headers = {
            "Authorization": f"Bearer {secret_or_url}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": "Output valid JSON only."},
                {"role": "user", "content": prompt},
            ],
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=45)
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        return _parse_json_response(content)

    if provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={secret_or_url}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"},
        }
        resp = requests.post(url, json=payload, timeout=45)
        resp.raise_for_status()
        content = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
        return _parse_json_response(content)

    if provider == "ollama":
        url = f"{secret_or_url.rstrip('/')}/api/chat"
        payload = {
            "model": model,
            "stream": False,
            "format": "json",
            "options": {"temperature": temperature},
            "messages": [{"role": "user", "content": prompt}],
        }
        resp = requests.post(url, json=payload, timeout=60)
        resp.raise_for_status()
        content = resp.json()["message"]["content"]
        return _parse_json_response(content)

    raise ValueError(f"Unsupported LLM provider: {provider}")


def _extract_short_date(published_at: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", published_at or "")
    if not m:
        return published_at
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{day:02d} {ID_MONTHS.get(month, str(month))} {year}"


def _synthesize_story_bullets_id(art: NewsArticle, idx: int) -> tuple[list[str], str]:
    """Generate distinct, headline-aware Indonesian bullets and takeaway without an LLM."""
    title_l = art.clean_title.lower()
    summary_lead, fallback_bullets, default_takeaway = CATEGORY_INSIGHTS_ID.get(
        art.category,
        CATEGORY_INSIGHTS_ID["PASAR HUNIAN"],
    )

    if art.summary and len(art.summary) > 35:
        bullet_1 = _truncate_clean(art.summary, 130)
    elif any(k in title_l for k in ("flpp", "rumah subsidi", "tapera", "kur perumahan")):
        bullet_1 = f"{art.source} menyoroti perkembangan program rumah subsidi/FLPP dan akselerasi akad bagi masyarakat berpenghasilan rendah."
    elif any(k in title_l for k in ("suku bunga", "kpr", "cicilan", "bsi", "btn")):
        bullet_1 = f"Laporan {art.source} menyoroti dinamika pembiayaan KPR dan penyesuaian strategi perbankan menjaga keterjangkauan cicilan."
    elif any(k in title_l for k in ("proyeksi", "tahun depan", "diprediksi", "tumbuh", "tren", "peta pasar", "2026", "2027")):
        bullet_1 = f"{art.source} mengulas prospek pertumbuhan pasar properti, pergeseran minat ke pembeli langsung (end-user), serta segmen paling tahan banting."
    elif any(k in title_l for k in ("tod", "tol", "kereta", "ikn", "kawasan industri", "komersial", "retail")):
        bullet_1 = f"Sorotan {art.source} menekankan pergeseran nilai properti menuju kawasan berakses transportasi dan pusat aktivitas produktif."
    else:
        bullet_1 = _truncate_clean(summary_lead, 130)

    # Rotate secondary insight & tailor to topic keywords so consecutive slides never look identical
    if any(k in title_l for k in ("aturan", "sinkronisasi", "regulasi", "ppn", "pajak", "penyesuaian harga")):
        bullet_2 = "Pembeli dan pengembang perlu mencermati penyesuaian harga patokan serta aturan insentif agar kalkulasi DP & cicilan tetap tepat."
        takeaway = "Cek penyesuaian harga & aturan subsidi terbaru sebelum akad."
    elif any(k in title_l for k in ("flpp", "akad massal", "serapan")):
        bullet_2 = "Tingginya serapan menandakan permintaan riil tetap kuat—segera lengkapi dokumen SLIK & slip gaji agar kuota subsidi tidak terlewat."
        takeaway = "Siapkan dokumen pengajuan KPR subsidi sejak awal kuartal."
    elif any(k in title_l for k in ("tahun depan", "diprediksi", "tumbuh", "tren")):
        bullet_2 = "Memasuki siklus tahun mendatang, hunian siap huni di kota penyangga dan proyek berkonsep campuran diprediksi paling dicari."
        takeaway = "Fokus pada proyek siap huni dengan permintaan end-user kuat."
    else:
        bullet_2 = _truncate_clean(fallback_bullets[idx % len(fallback_bullets)], 130)
        takeaway = default_takeaway

    return [_truncate_clean(bullet_1, 135), _truncate_clean(bullet_2, 135)], takeaway


def _build_offline_content(
    articles: list[NewsArticle],
    cfg: dict[str, Any],
    date_range: str,
) -> dict[str, Any]:
    """Deterministic editorial synthesizer so the pipeline runs offline with zero API keys."""
    language = cfg.get("content", {}).get("language", "id")
    default_tags = cfg.get("content", {}).get("default_hashtags", [])

    categories = []
    for a in articles:
        if a.category not in categories:
            categories.append(a.category)

    if language == "en":
        cover_headline = _truncate_clean(articles[0].clean_title, 78) if articles else "Weekly Real Estate Market Digest"
        cover_sub = f"Top {len(articles)} property, mortgage, and housing headlines shaping the market this week."
        story_cards = []
        for a in articles:
            story_cards.append(
                {
                    "category": a.category,
                    "headline": _truncate_clean(a.clean_title, 92),
                    "bullets": [
                        _truncate_clean(a.summary or f"Reported by {a.source} covering key developments in {a.category.lower()}.", 125),
                        "Monitor financing rates, local supply, and policy updates before making property decisions.",
                    ],
                    "takeaway": "Key signal for buyers & real estate investors this week.",
                    "source_label": f"{a.source} • {_extract_short_date(a.published_at)}",
                }
            )
        return {
            "cover_kicker": f"WEEKLY BRIEF • {date_range}",
            "cover_headline": cover_headline,
            "cover_subheadline": cover_sub,
            "cover_tags": categories[:3] or ["HOUSING MARKET", "MORTGAGES", "INVESTMENT"],
            "story_cards": story_cards,
            "insight_title": "What This Means For You This Week",
            "insight_points": [
                {"label": "Homebuyers", "detail": "Lock in pre-approvals early and stress-test monthly payments against rate swings."},
                {"label": "Investors", "detail": "Track rental demand pockets and infrastructure-backed corridors for steady cashflow."},
                {"label": "Watchlist", "detail": "Follow central bank guidance and regional inventory trends heading into next week."},
            ],
            "cta_headline": "Which headline impacts your property plan most?",
            "cta_question": "Are you buying, holding, or investing this quarter? Drop your thoughts below!",
            "caption_hook": f"🏠 Weekly Real Estate Pulse ({date_range}): {len(articles)} must-know property updates!",
            "caption_body": "\n".join(
                f"{i+1}️⃣ [{a.category}] {a.clean_title} ({a.source})" for i, a in enumerate(articles)
            ),
            "caption_cta": "Save this carousel for reference & share with someone house-hunting!",
            "hashtags": default_tags or ["#RealEstateNews", "#HousingMarket", "#PropertyInvesting", "#MortgageRates"],
        }

    # Indonesian editorial mode
    top_cat = articles[0].category if articles else "PASAR HUNIAN"
    if any(a.category == "KPR & PEMBIAYAAN" for a in articles):
        cover_headline = "Update Properti Minggu Ini: KPR, Subsidi & Arah Pasar Hunian"
    elif any(a.category == "KEBIJAKAN & REGULASI" for a in articles):
        cover_headline = "Sorotan Properti Sepekan: Regulasi Baru & Peta Pasar Terkini"
    else:
        cover_headline = f"Rangkuman Properti Mingguan: Dinamika {top_cat.title()} & Investasi"

    cover_sub = (
        f"{len(articles)} berita properti pilihan minggu ini seputar KPR, pembiayaan, "
        "dan proyeksi pasar hunian Indonesia."
    )

    story_cards = []
    for idx, a in enumerate(articles):
        bullets, takeaway = _synthesize_story_bullets_id(a, idx)
        story_cards.append(
            {
                "category": a.category,
                "headline": _truncate_clean(a.clean_title, 96),
                "bullets": bullets,
                "takeaway": takeaway,
                "source_label": f"{a.source} • {_extract_short_date(a.published_at)}",
            }
        )

    recap_lines = "\n".join(
        f"{i+1}️⃣ {a.clean_title}\n   — {a.source} ({_extract_short_date(a.published_at)})"
        for i, a in enumerate(articles)
    )

    return {
        "cover_kicker": f"EDISI MINGGUAN • {date_range}",
        "cover_headline": cover_headline,
        "cover_subheadline": cover_sub,
        "cover_tags": categories[:3] or ["KPR & PEMBIAYAAN", "PASAR HUNIAN", "INVESTASI"],
        "story_cards": story_cards,
        "insight_title": "Apa Artinya Buat Kamu Minggu Ini?",
        "insight_points": [
            {
                "label": "Untuk Pembeli Rumah Pertama",
                "detail": "Bandingkan promo bunga fixed KPR & cek kelayakan skema subsidi/KUR perumahan sebelum booking.",
            },
            {
                "label": "Untuk Investor Properti",
                "detail": "Fokus ke kawasan berpermintaan sewa nyata, akses transportasi, serta pengembang bereputasi kuat.",
            },
            {
                "label": "Agenda Pantau Minggu Depan",
                "detail": "Cermati suku bunga acuan, insentif pajak hunian, dan serapan proyek baru di kota penyangga.",
            },
        ],
        "cta_headline": "Simpan Rangkuman Ini Biar Nggak Ketinggalan!",
        "cta_question": "Menurutmu, berita nomor berapa yang paling berdampak buat rencana propertimu tahun ini? Tulis di komentar!",
        "caption_hook": f"🏘️ Rangkuman Berita Properti Mingguan ({date_range})",
        "caption_body": (
            "Pasar properti terus bergerak! Ini intisari berita properti paling penting minggu ini "
            "yang wajib diketahui calon pembeli rumah & investor:\n\n"
            f"{recap_lines}"
        ),
        "caption_cta": (
            "💬 Berita nomor berapa yang paling relevan buat kamu? Tulis di kolom komentar!\n"
            "🔖 Simpan postingan ini & bagikan ke pasangan atau teman yang lagi berburu properti."
        ),
        "hashtags": default_tags
        or [
            "#BeritaProperti",
            "#InvestasiProperti",
            "#InfoKPR",
            "#PropertiIndonesia",
            "#RumahImpian",
            "#PasarProperti",
        ],
    }


def generate_post_plan(
    articles: list[NewsArticle],
    cfg: dict[str, Any],
    edition_id: str,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Build complete multi-slide Instagram post plan + caption from selected articles."""
    content_cfg = cfg.get("content", {})
    brand = cfg.get("brand", {})
    visual = cfg.get("visual", {})
    language = content_cfg.get("language", "id")
    lookback_days = int(content_cfg.get("lookback_days", 7))
    max_stories = int(content_cfg.get("max_stories", 4))

    selected = articles[:max_stories]
    if not selected:
        raise ValueError("Tidak ada berita properti terbaru yang memenuhi kriteria untuk dibuatkan postingan.")

    date_range = format_date_range(lookback_days, language, now_dt=now_dt)
    provider, secret, model = _detect_llm_provider(cfg)

    writer_mode = "offline-editorial"
    raw_content: dict[str, Any] | None = None
    if provider != "offline":
        try:
            prompt = _build_llm_prompt(selected, cfg, date_range)
            raw_content = _call_llm(provider, secret, model, prompt, float(cfg.get("llm", {}).get("temperature", 0.4)))
            writer_mode = f"llm:{provider}:{model}"
        except Exception:
            raw_content = None

    if not raw_content:
        raw_content = _build_offline_content(selected, cfg, date_range)

    story_cards = raw_content.get("story_cards", [])[: len(selected)]
    # Normalize lengths in case LLM returned slightly fewer cards
    if len(story_cards) < len(selected):
        fallback = _build_offline_content(selected, cfg, date_range)
        story_cards = fallback["story_cards"]

    total_slides = 1 + len(story_cards) + 2  # cover + stories + insight + cta

    slides: list[dict[str, Any]] = [
        {
            "index": 1,
            "total": total_slides,
            "type": "cover",
            "kicker": raw_content.get("cover_kicker", f"EDISI MINGGUAN • {date_range}"),
            "headline": _truncate_clean(raw_content.get("cover_headline", ""), 95),
            "subheadline": _truncate_clean(raw_content.get("cover_subheadline", ""), 160),
            "tags": raw_content.get("cover_tags", [])[:3],
            "swipe_label": "GESER UNTUK INTISARI →" if language == "id" else "SWIPE FOR HIGHLIGHTS →",
        }
    ]

    for idx, (card, art) in enumerate(zip(story_cards, selected), start=2):
        slides.append(
            {
                "index": idx,
                "total": total_slides,
                "type": "story",
                "story_number": f"{idx - 1:02d}",
                "category": card.get("category") or art.category,
                "headline": _truncate_clean(card.get("headline") or art.clean_title, 105),
                "bullets": [_truncate_clean(b, 145) for b in (card.get("bullets") or [])[:3]],
                "takeaway": _truncate_clean(card.get("takeaway") or "", 115),
                "source_label": card.get("source_label") or f"{art.source} • {_extract_short_date(art.published_at)}",
                "source_url": art.url,
            }
        )

    slides.append(
        {
            "index": total_slides - 1,
            "total": total_slides,
            "type": "insight",
            "kicker": "ANALISIS MINGGUAN" if language == "id" else "WEEKLY TAKEAWAYS",
            "headline": raw_content.get("insight_title", "Apa Artinya Buat Kamu Minggu Ini?"),
            "points": (raw_content.get("insight_points") or [])[:3],
        }
    )

    slides.append(
        {
            "index": total_slides,
            "total": total_slides,
            "type": "cta",
            "kicker": brand.get("handle", "@radarproperti.id"),
            "headline": raw_content.get("cta_headline", "Simpan Rangkuman Ini!"),
            "question": raw_content.get("cta_question", ""),
            "footer_cta": brand.get("footer_cta", "Simpan & bagikan ke teman yang lagi cari rumah!"),
            "website": brand.get("website", ""),
        }
    )

    hashtags = raw_content.get("hashtags") or content_cfg.get("default_hashtags", [])
    hashtag_str = " ".join(h if str(h).startswith("#") else f"#{h}" for h in hashtags[:15])
    caption = (
        f"{raw_content.get('caption_hook', '')}\n\n"
        f"{raw_content.get('caption_body', '')}\n\n"
        f"{raw_content.get('caption_cta', '')}\n\n"
        f"{hashtag_str}"
    ).strip()

    # Instagram caption hard limit is 2200 characters
    if len(caption) > 2180:
        caption = caption[:2177].rstrip() + "…"

    story_highlights = [
        f"0{i+1}. {_truncate_clean(c['headline'], 62)}"
        for i, c in enumerate(story_cards[:3])
    ]

    return {
        "edition_id": edition_id,
        "generated_at": (now_dt or datetime.now(WIB)).astimezone(WIB).isoformat(),
        "date_range_label": date_range,
        "language": language,
        "theme": visual.get("theme", "editorial_luxury"),
        "writer_mode": writer_mode,
        "brand": brand,
        "slides": slides,
        "story_slide": {
            "kicker": f"EDISI BARU • {date_range}",
            "headline": _truncate_clean(slides[0]["headline"], 78),
            "highlights": story_highlights,
            "cta": "Cek Carousel Terbaru di Feed ↑" if language == "id" else "Check Our Latest Feed Carousel ↑",
        },
        "caption": caption,
        "hashtags": hashtags,
        "sources": [a.to_dict() for a in selected],
    }
