"""
Extra news sources for the news site: free public RSS/Atom feeds (no accounts or API keys).

Finnhub's company news is mostly Yahoo Finance reposts, so these feeds add other outlets:

  * market feeds (CNBC, MarketWatch, WSJ, Investing.com): general market news, kept only
    when it passes the same relevance filter as Finnhub's general news;
  * topic feeds (CNBC Technology): kept only when the story is about a watchlist company;
  * per-symbol feeds (none at the moment, see SYMBOL_FEEDS): company news tagged with the
    watchlist ticker.

Stories from market and topic feeds are tagged with the watchlist tickers they are about
(COMPANY_NAMES: "Nvidia" -> NVDA), so they also show under that stock's filter and reach
the per-stock part of the AI report.

Every feed is optional: one that times out, blocks automated readers or changes format is
skipped with a warning, and the site is built from whatever else arrived.

Items come back in the same shape as engine.news_fetcher:
    {"headline", "source", "summary", "url", "image", "timestamp", "symbols", "category"}
"""
import html
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from engine.finnhub_client import SYMBOLS
from engine.news_fetcher import clean_image_url, is_relevant_market_news

# (source shown on the site, feed URL)
MARKET_FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),        # Markets
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),       # Top news
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_marketpulse"),
    ("WSJ", "https://feeds.a.dj.com/rss/RSSMarketsMain.xml"),
    ("Investing.com", "https://www.investing.com/rss/news_25.rss"),          # Stock market news
]

# Kept only when a story names a watchlist company (otherwise general tech news would
# fill the Market tab).
TOPIC_FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/19854910/device/rss/rss.html"),        # Technology
]

# Names that identify each watchlist stock in a headline or summary. Whole words only;
# names are matched case-insensitively, tickers only in upper case ("AMD", not "amd").
# Keep names distinctive: "Strategy" or "Musk" alone would tag unrelated stories.
COMPANY_NAMES = {
    "QQQ": ["Nasdaq 100", "Nasdaq-100", "Invesco QQQ"],
    "TSLA": ["Tesla"],
    "AMD": ["Advanced Micro Devices", "Lisa Su"],
    "GOOG": ["Alphabet", "Google", "Waymo", "Sundar Pichai"],
    "NVDA": ["Nvidia", "Jensen Huang"],
    "MSTR": ["MicroStrategy", "Michael Saylor", "Strategy Inc"],
    "SMCI": ["Super Micro", "Supermicro"],
    "ANT": ["Anthropic", "Dario Amodei"],
}
_TICKER_ONLY = {"QQQ", "ANT"}  # also common words / too short to match bare: need $ or ( )

# Left out on purpose:
#   * Seeking Alpha (market_currents.xml, api/sa/combined/<symbol>.xml): items carry only a
#     headline and link (no description, no image), and the feed terms allow personal,
#     non-commercial use only.
# (source, URL template with {symbol})
SYMBOL_FEEDS = [
    # Nasdaq's per-symbol feed (nasdaq.com/feed/rssoutbound) is left out: it never answers
    # requests from GitHub's runners, so every build only waited for its timeouts.
]

TIMEOUT_S = 10
MAX_BYTES = 3_000_000          # ignore anything bigger than a normal feed
MAX_SUMMARY = 600
HEADERS = {
    # Several publishers refuse requests without a browser-like User-Agent.
    "User-Agent": "Mozilla/5.0 (compatible; MarketAgentNews/1.0; +https://github.com/)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, */*;q=0.8",
}

_TAG_RE = re.compile(r"<[^>]+>")
_SPACES_RE = re.compile(r"\s+")


def _local(tag: str) -> str:
    """Tag name without its XML namespace ("{http://...}content" -> "content")."""
    return tag.rsplit("}", 1)[-1].lower()


def _child(el, *names):
    for c in el:
        if _local(c.tag) in names:
            return c
    return None


def _text(el, *names) -> str:
    c = _child(el, *names)
    return (c.text or "").strip() if c is not None else ""


def strip_html(text: str) -> str:
    text = _TAG_RE.sub(" ", html.unescape(text or ""))
    return _SPACES_RE.sub(" ", html.unescape(text)).strip()


def _timestamp(value: str) -> int:
    value = (value or "").strip()
    if not value:
        return 0
    try:  # RSS: "Wed, 03 Dec 2026 13:05:00 GMT"
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        try:  # Atom: "2026-12-03T13:05:00Z"
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return 0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp())


def _link(item) -> str:
    link = _text(item, "link")
    if not link:  # Atom: <link href="..." rel="alternate"/>
        for c in item:
            if _local(c.tag) == "link" and c.get("rel", "alternate") == "alternate" and c.get("href"):
                link = c.get("href")
                break
    if not link:
        guid = _child(item, "guid")
        if guid is not None and guid.get("isPermaLink", "true") != "false":
            link = (guid.text or "").strip()
    if link.lower().startswith("http://"):
        link = "https://" + link[7:]  # the site only opens https links
    return link if link.lower().startswith("https://") else ""


def _image(item) -> str:
    for c in item.iter():
        name = _local(c.tag)
        if name in ("content", "thumbnail") and c.get("url") and (c.get("medium", "image") == "image"):
            return c.get("url")
        if name == "enclosure" and c.get("url") and c.get("type", "").startswith("image/"):
            return c.get("url")
    return ""


def parse_feed(xml_bytes: bytes, source: str) -> list:
    """Parse RSS 2.0 or Atom into raw dicts: headline, summary, url, image, timestamp, source."""
    root = ET.fromstring(xml_bytes)
    entries = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
    out = []
    for e in entries:
        headline = strip_html(_text(e, "title"))
        url = _link(e)
        if not headline or not url:
            continue
        summary = strip_html(_text(e, "description", "summary", "content"))
        if len(summary) > MAX_SUMMARY:
            summary = summary[:MAX_SUMMARY].rsplit(" ", 1)[0] + "…"
        out.append({
            "headline": headline,
            "summary": summary,
            "url": url,
            "image": clean_image_url(_image(e)),
            "timestamp": _timestamp(_text(e, "pubdate", "published", "updated", "date")),
            "source": source,
        })
    return out


def _symbol_patterns(symbols):
    out = {}
    for sym in symbols:
        names = COMPANY_NAMES.get(sym, [])
        parts = [rf"(?i:\b{re.escape(n)}\b)" for n in names]
        if sym in _TICKER_ONLY:  # "$ANT", "(ANT)", "NASDAQ:ANT"
            parts.append(rf"(?:\${sym}\b|\({sym}\)|:{sym}\b)")
        else:
            parts.append(rf"\b{sym}\b")
        out[sym] = re.compile("|".join(parts))
    return out


def tag_symbols(text: str, symbols=SYMBOLS) -> list:
    """Watchlist tickers a story is about, from company names and tickers in its text."""
    return sorted(sym for sym, pat in _symbol_patterns(symbols).items() if pat.search(text or ""))


def _get(url: str) -> bytes:
    with requests.get(url, headers=HEADERS, timeout=TIMEOUT_S, stream=True) as r:
        r.raise_for_status()
        body = r.raw.read(MAX_BYTES + 1, decode_content=True)
    if len(body) > MAX_BYTES:
        raise ValueError("feed too large")
    return body


def _fetch(job):
    source, url, symbol = job
    try:
        return job, parse_feed(_get(url), source), None
    except Exception as e:  # one broken feed must not stop the site build
        return job, [], f"{type(e).__name__}: {e}"[:160]


def fetch_rss_news(hours: int = 24, symbols=SYMBOLS, workers: int = 8) -> list:
    """Fetch all feeds in parallel; return normalized items from the last `hours`."""
    cutoff = int((datetime.now(timezone.utc) - timedelta(hours=hours)).timestamp())
    jobs = [(src, url, None) for src, url in MARKET_FEEDS]
    jobs += [(src, url, "topic") for src, url in TOPIC_FEEDS]
    jobs += [(src, tpl.format(symbol=sym), sym) for sym in symbols for src, tpl in SYMBOL_FEEDS]

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(_fetch, jobs))

    items, seen = [], set()
    for (source, url, kind), raw_items, error in results:
        per_symbol = kind not in (None, "topic")
        label = f"{source}{' ' + kind if per_symbol else ''}"
        if error:
            print(f"  ⚠️ RSS {label}: skipped ({error})")
            continue
        kept = tagged = 0
        for raw in raw_items:
            if raw["timestamp"] < cutoff:  # also drops undated items
                continue
            if per_symbol:
                tags, category = [kind], "company"
            else:
                tags, category = tag_symbols(f"{raw['headline']} {raw['summary']}", symbols), "market"
                if kind == "topic" and not tags:
                    continue
                if not tags and not is_relevant_market_news(raw, symbols):
                    continue
            if raw["url"] in seen:
                continue
            seen.add(raw["url"])
            items.append({**raw, "symbols": tags, "category": category})
            kept += 1
            tagged += bool(tags) and not per_symbol
        note = f", {tagged} tagged to watchlist stocks" if tagged else ""
        print(f"  → RSS {label}: {kept} of {len(raw_items)} items kept{note}")
    return items
