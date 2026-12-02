"""Fetch, filter, deduplicate, and rank weekly real estate news from RSS feeds."""

from __future__ import annotations

import email.utils
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

WIB = timezone(timedelta(hours=7))

BLOCKLIST_PHRASES = (
    "developer academy",
    "apple developer",
    "software developer",
    "game developer",
    "berita terkini harian",
    "polsek",
    "polres",
    "bhabinkamtibmas",
    "kamtibmas",
    "sambangi",
    "pencurian",
    "begal",
    "narkoba",
    "tilang",
    "tawuran",
    "pembunuhan",
    "hukuman mati",
    "korupsi",
    "data pju",
    "penerangan jalan",
    "penganiayaan",
    "bullying",
    "digeruduk",
    "tindak pidana",
    "kekerasan",
    "tewas",
)

TIER1_SOURCES = {
    "kontan",
    "kompas",
    "kompas.com",
    "cnbc indonesia",
    "cnbcindonesia",
    "detik",
    "detikcom",
    "detik finance",
    "bisnis",
    "bisnis.com",
    "katadata",
    "rumah123",
    "infobanknews",
    "investor.id",
    "reuters",
    "bloomberg",
    "cnbc",
    "wall street journal",
    "wsj",
    "housingwire",
    "inman",
    "redfin",
    "zillow",
}

SIGNAL_WEIGHTS_ID: dict[str, float] = {
    "pasar properti": 2.4,
    "harga rumah": 2.3,
    "kpr": 2.4,
    "suku bunga": 2.2,
    "flpp": 2.3,
    "ppn dtp": 2.4,
    "kur perumahan": 2.2,
    "rumah subsidi": 2.1,
    "apartemen": 1.8,
    "hunian": 1.6,
    "perumahan": 1.5,
    "properti": 1.7,
    "pengembang": 1.7,
    "developer properti": 2.0,
    "investasi properti": 2.2,
    "kawasan industri": 1.8,
    "tod": 1.5,
    "ikn": 1.4,
    "tapera": 1.9,
    "btn": 1.6,
    "bsi": 1.4,
    "rei": 1.7,
    "sewa": 1.4,
    "cicilan": 1.7,
}

SIGNAL_WEIGHTS_EN: dict[str, float] = {
    "housing market": 2.5,
    "mortgage rate": 2.5,
    "mortgage": 2.2,
    "home price": 2.3,
    "real estate": 1.9,
    "property investment": 2.2,
    "commercial real estate": 2.1,
    "housing supply": 2.0,
    "homebuyer": 2.0,
    "rent": 1.5,
    "fed": 1.6,
    "zillow": 1.5,
    "redfin": 1.5,
    "reit": 1.8,
}

STOPWORDS = {
    "dan", "di", "ke", "dari", "yang", "untuk", "pada", "ini", "itu", "dengan",
    "jadi", "akan", "dalam", "atau", "juga", "agar", "saat", "tahun", "depan",
    "the", "and", "for", "with", "that", "this", "from", "into", "over", "amid",
    "foto", "video", "ri", "rp", "miliar", "juta", "persen",
}


@dataclass
class NewsArticle:
    title: str
    clean_title: str
    source: str
    url: str
    published_at: str
    summary: str
    category: str
    score: float
    feed_name: str
    is_media_only: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _clean_html_text(raw: str) -> str:
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    soup = BeautifulSoup(unescaped, "html.parser")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def _parse_pub_date(raw_date: str | None) -> datetime | None:
    if not raw_date:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(raw_date.strip())
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _split_title_and_source(raw_title: str, explicit_source: str) -> tuple[str, str, bool]:
    title = re.sub(r"\s+", " ", html.unescape(raw_title or "")).strip()
    source = (explicit_source or "").strip()

    is_media_only = bool(re.match(r"^(foto|video)\s*:", title, flags=re.IGNORECASE)) or title.lower().endswith(" - foto")
    title = re.sub(r"^(foto|video)\s*:\s*", "", title, flags=re.IGNORECASE).strip()
    title = re.sub(r"\s+-\s+Foto$", "", title, flags=re.IGNORECASE).strip()

    if " - " in title:
        head, tail = title.rsplit(" - ", 1)
        tail_clean = tail.strip(" -|:")
        if not source or tail_clean.lower() in source.lower() or len(tail_clean) <= 45:
            if not source and tail_clean:
                source = tail_clean
            title = head.strip(" -|:")

    source = source.strip(" -|:")
    if not source:
        source = "Media Properti"
    return title, source, is_media_only


def _classify_article(title: str, summary: str, language: str) -> str:
    text = f"{title} {summary}".lower()
    if language == "en":
        if any(k in text for k in ("mortgage", "rate", "fed", "loan", "refinanc")):
            return "MORTGAGE & RATES"
        if any(k in text for k in ("policy", "tax", "zoning", "subsidy", "government")):
            return "POLICY & REGULATION"
        if any(k in text for k in ("commercial", "reit", "invest", "office", "industrial")):
            return "INVESTMENT & CRE"
        return "HOUSING MARKET"

    if any(k in text for k in ("kpr", "suku bunga", "cicilan", "kredit", "kur ", "flpp", "tapera", "bank ", "bsi", "btn")):
        return "KPR & PEMBIAYAAN"
    if any(k in text for k in ("ppn", "pajak", "regulasi", "menteri", "pkp", "kebijakan", "aturan", "subsidi", "kuota", "izin")):
        return "KEBIJAKAN & REGULASI"
    if any(k in text for k in ("investasi", "komersial", "kawasan industri", "perkantoran", "retail", "ekspansi", "emiten", "asuransi")):
        return "INVESTASI & KOMERSIAL"
    if any(k in text for k in ("tol", "tod", "lrt", "mrt", "kereta", "ikn", "infrastruktur", "kai")):
        return "INFRASTRUKTUR & KAWASAN"
    return "PASAR HUNIAN"


def _tokenize_for_dedup(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    tokens = {tok for tok in cleaned.split() if len(tok) > 2 and tok not in STOPWORDS}
    return tokens


def _is_duplicate(cand_tokens: set[str], existing_token_sets: list[set[str]]) -> bool:
    if not cand_tokens:
        return False
    for prev in existing_token_sets:
        if not prev:
            continue
        inter = len(cand_tokens & prev)
        union = len(cand_tokens | prev)
        jaccard = inter / union if union else 0.0
        overlap_small = inter / min(len(cand_tokens), len(prev))
        if jaccard >= 0.42 or overlap_small >= 0.60:
            return True
    return False


def _score_article(
    clean_title: str,
    summary: str,
    source: str,
    pub_dt: datetime,
    now_utc: datetime,
    feed_weight: float,
    language: str,
    is_media_only: bool,
) -> float:
    text = f"{clean_title} {summary}".lower()
    for bad in BLOCKLIST_PHRASES:
        if bad in text:
            return -100.0

    weights = SIGNAL_WEIGHTS_EN if language == "en" else SIGNAL_WEIGHTS_ID
    score = 1.0 * feed_weight

    matches = 0
    for kw, w in weights.items():
        if kw in text:
            score += w
            matches += 1

    if matches == 0:
        return -50.0

    src_lower = source.lower()
    if any(t1 in src_lower for t1 in TIER1_SOURCES):
        score += 1.6

    age_hours = max(0.0, (now_utc - pub_dt).total_seconds() / 3600.0)
    recency_bonus = max(0.0, 2.0 - (age_hours / 84.0))  # up to +2.0 for brand-new news
    score += recency_bonus

    if is_media_only:
        score -= 1.25

    if len(clean_title) < 28:
        score -= 0.5

    return round(score, 3)


def _extract_summary_from_rss(raw_desc: str, clean_title: str, source: str) -> str:
    text = _clean_html_text(raw_desc)
    if not text:
        return ""
    # Google News RSS often puts only "<title> <source>" inside description
    normalized_text = re.sub(r"\s+", " ", text).strip()
    if clean_title.lower() in normalized_text.lower() and len(normalized_text) <= len(clean_title) + len(source) + 20:
        return ""
    return normalized_text[:320]


def fetch_weekly_news(
    cfg: dict[str, Any],
    seen_urls: set[str] | None = None,
    seen_title_tokens: list[set[str]] | None = None,
    now_utc: datetime | None = None,
    timeout: int = 12,
) -> list[NewsArticle]:
    """Fetch, filter to lookback window, deduplicate, and rank weekly property news."""
    content_cfg = cfg.get("content", {})
    language = content_cfg.get("language", "id")
    lookback_days = int(content_cfg.get("lookback_days", 7))
    max_stories = int(content_cfg.get("max_stories", 4))

    feeds = cfg.get("news_sources", {}).get(language, [])
    if not feeds:
        feeds = cfg.get("news_sources", {}).get("id", [])

    now_ref = now_utc or datetime.now(timezone.utc)
    cutoff = now_ref - timedelta(days=lookback_days)
    seen_url_set = seen_urls or set()
    candidates: list[NewsArticle] = []

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WeeklyPropertyBot/1.0"}

    for feed in feeds:
        feed_url = feed.get("url", "").strip()
        feed_name = feed.get("name", urlparse(feed_url).netloc)
        feed_weight = float(feed.get("weight", 1.0))
        if not feed_url:
            continue

        try:
            resp = requests.get(feed_url, headers=headers, timeout=timeout)
            resp.raise_for_status()
            root = ET.fromstring(resp.content)
        except Exception:
            continue

        for item in root.findall(".//item"):
            raw_title = item.findtext("title") or ""
            link = (item.findtext("link") or "").strip()
            pub_raw = item.findtext("pubDate")
            explicit_src = item.findtext("source") or ""
            raw_desc = item.findtext("description") or ""

            if not raw_title or not link:
                continue
            if link in seen_url_set:
                continue

            pub_dt = _parse_pub_date(pub_raw)
            if not pub_dt or pub_dt < cutoff or pub_dt > now_ref + timedelta(hours=2):
                continue

            clean_title, source, is_media_only = _split_title_and_source(raw_title, explicit_src)
            summary = _extract_summary_from_rss(raw_desc, clean_title, source)

            score = _score_article(
                clean_title=clean_title,
                summary=summary,
                source=source,
                pub_dt=pub_dt,
                now_utc=now_ref,
                feed_weight=feed_weight,
                language=language,
                is_media_only=is_media_only,
            )
            if score <= 0:
                continue

            category = _classify_article(clean_title, summary, language)
            local_dt = pub_dt.astimezone(WIB)
            candidates.append(
                NewsArticle(
                    title=raw_title.strip(),
                    clean_title=clean_title,
                    source=source,
                    url=link,
                    published_at=local_dt.strftime("%Y-%m-%d %H:%M WIB"),
                    summary=summary,
                    category=category,
                    score=score,
                    feed_name=feed_name,
                    is_media_only=is_media_only,
                )
            )

    # Sort best score first, then newest
    candidates.sort(key=lambda a: (a.score, a.published_at), reverse=True)

    deduped: list[NewsArticle] = []
    token_sets: list[set[str]] = list(seen_title_tokens or [])

    # Encourage category diversity while keeping top-ranked news
    category_counts: dict[str, int] = {}
    deferred: list[NewsArticle] = []

    for art in candidates:
        toks = _tokenize_for_dedup(art.clean_title)
        if _is_duplicate(toks, token_sets):
            continue
        token_sets.append(toks)
        if category_counts.get(art.category, 0) >= 2:
            deferred.append(art)
            continue
        category_counts[art.category] = category_counts.get(art.category, 0) + 1
        deduped.append(art)

    deduped.extend(deferred)
    return deduped[: max(max_stories * 3, 12)]
