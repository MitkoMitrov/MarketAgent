"""
Comprehensive Finnhub data fetcher for market analysis.
Collects: quotes, all company news of the last 24h, market news, company profile and
basic financials, news from the free RSS outlets (CNBC, MarketWatch, ...) and index /
sector / macro ETF quotes, and saves a snapshot JSON. (Duplicates are removed later, in
curation, which also caps how much of this reaches the AI prompt.)

Run from the project root:  python -m finnhub_scripts.fetch_and_store
"""
import os
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from engine.watchlist import REPORT_SYMBOLS, SITE_SYMBOLS, tag_symbols
from engine.market_data import fetch_stocks
from engine.market_overview import ECONOMY, INDICES, SECTORS, _tiles
from engine.news_fetcher import fetch_company_news, fetch_market_news
from engine.rss_fetcher import fetch_rss_news

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT_ROOT, "data", "snapshots")


def determine_market_session():
    """Determine current US market session from New York time."""
    hour = datetime.now(ZoneInfo("America/New_York")).hour
    if 4 <= hour < 9:
        return "pre-market"
    elif 9 <= hour < 16:
        return "regular-hours"
    elif 16 <= hour < 20:
        return "after-hours"
    return "closed"


def _report_story(item):
    # A site-only stock can also arrive via a general market feed.
    tags = set(item.get("symbols", []))
    tags.update(tag_symbols(f"{item['headline']} {item.get('summary', '')}", SITE_SYMBOLS))
    return not tags or bool(tags.intersection(REPORT_SYMBOLS))


def build_snapshot():
    """Build comprehensive market snapshot."""
    print("📥 Fetching market data from Finnhub...")

    snapshot = {
        "snapshot_time": datetime.now(timezone.utc).isoformat(),
        "market_session": determine_market_session(),
        "stocks": {},
        "news": [],
        "market_news": []
    }

    snapshot["stocks"], _ = fetch_stocks(REPORT_SYMBOLS)

    for symbol in REPORT_SYMBOLS:
        for item in fetch_company_news(symbol):
            snapshot["news"].append({
                "symbol": symbol,
                "headline": item["headline"],
                "source": item["source"],
                "summary": item["summary"],
                "url": item["url"],
                "image": item["image"],
                "timestamp": item["timestamp"],
            })

    for item in fetch_market_news(hours=24, symbols=SITE_SYMBOLS):
        if not _report_story(item):
            continue
        snapshot["market_news"].append({
            "headline": item["headline"],
            "source": item["source"],
            "summary": item["summary"],
            "url": item["url"],
            "image": item["image"],
            "timestamp": item["timestamp"],
        })

    # Extra context for the AI report only (Telegram messages keep using the keys above).
    print("📥 Fetching RSS news...")
    snapshot["rss_news"] = [item for item in fetch_rss_news(hours=24, symbols=REPORT_SYMBOLS) if _report_story(item)]
    print("📥 Fetching index, sector and macro ETF quotes...")
    snapshot["overview"] = fetch_market_overview(snapshot["stocks"])

    return snapshot


def fetch_market_overview(stocks: dict) -> dict:
    """Index, sector and macro ETF moves (same tiles as the news site's US market tab)."""
    known = {s: {"price": i["price"], "change": i["change"], "change_percent": i["change_percent"]}
             for s, i in stocks.items() if i.get("price")}
    try:
        return {
            "indices": _tiles(INDICES, known),
            "sectors": _tiles(SECTORS, known),
            "economy": [{"id": gid, "title": title, "tiles": _tiles(pairs, known)}
                        for gid, title, _hint, pairs in ECONOMY],
        }
    except Exception as e:  # the report still works without it
        print(f"⚠️ Market overview unavailable: {e}")
        return {}


def main():
    """Main execution."""
    snapshot = build_snapshot()

    os.makedirs(DATA_DIR, exist_ok=True)
    data_file = os.path.join(DATA_DIR, f"market_snapshot-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
    with open(data_file, "w", encoding="utf-8") as f:
        json.dump(snapshot, indent=2, fp=f)

    print(f"\n✅ Market snapshot saved to {data_file}")
    print(f"   Stocks: {len(snapshot['stocks'])}")
    print(f"   News items: {len(snapshot['news'])}")
    print(f"   Market news items (24h): {len(snapshot['market_news'])}")
    print(f"   RSS news items (24h): {len(snapshot.get('rss_news', []))}")


if __name__ == "__main__":
    main()
