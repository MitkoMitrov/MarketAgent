"""
Data curation module - prepares market data for AI analysis.
Selects the most valuable insights to send to ChatGPT.

The prompt has fixed caps (stories per stock, market stories, summary length), so its size
(and the OpenAI cost) stays about the same no matter how many raw articles were collected.
"""
from engine.news_grouping import group_news

# Distinct stories per stock sent to the AI.
NEWS_PER_STOCK = 5
# Distinct general market stories (macro, sectors, other companies) sent to the AI.
MARKET_NEWS_COUNT = 10
SUMMARY_CHARS = 150
MAX_SOURCES_SHOWN = 4


def curate_for_ai(snapshot):
    """
    Extract and format the most valuable data for AI analysis.
    Returns a clean, structured summary optimized for LLM consumption.
    """
    stocks = snapshot.get("stocks", {})

    stock_list = []
    for symbol, data in stocks.items():
        stock_list.append({
            "symbol": symbol,
            "name": data.get("name", symbol),
            "price": data.get("price", 0),
            "change_percent": data.get("change_percent", 0),
            "industry": data.get("industry", "N/A"),
            "market_cap": data.get("market_cap", 0),
            "pe_ratio": data.get("pe_ratio"),
            "52_week_high": data.get("52_week_high"),
            "52_week_low": data.get("52_week_low"),
            "beta": data.get("beta"),
        })

    groups = rank_groups(group_news(collect_news(snapshot)))
    news_by_stock = select_news_by_stock(groups, list(stocks), NEWS_PER_STOCK)
    used = {e["headline"] for items in news_by_stock.values() for e in items}
    market_news = select_market_news(groups, MARKET_NEWS_COUNT, exclude=used)

    return {
        "market_session": snapshot.get("market_session", "unknown"),
        "snapshot_time": snapshot.get("snapshot_time"),
        "total_stocks": len(stock_list),
        "stocks": stock_list,
        "news_by_stock": news_by_stock,
        "market_news": market_news,
        "overview": snapshot.get("overview") or {},
    }


def collect_news(snapshot) -> list:
    """All news in one list: Finnhub company + market news, plus the RSS outlets."""
    items = [dict(n, symbols=[n["symbol"]] if n.get("symbol") else n.get("symbols", []), category="company")
             for n in snapshot.get("news", [])]
    items += [dict(n, symbols=n.get("symbols", []), category="market") for n in snapshot.get("market_news", [])]
    items += [dict(n) for n in snapshot.get("rss_news", [])]
    return items


def rank_groups(groups: list) -> list:
    """Most important first: covered by more outlets, then by more articles, then newest.

    A story reported by CNBC, MarketWatch and Seeking Alpha outranks one Yahoo repost."""
    return sorted(groups, key=lambda g: (len(g["sources"]), g["size"], g["latest_ts"]), reverse=True)


def _entry(group) -> dict:
    p = group["primary"]
    return {
        "headline": p["headline"],
        "summary": p["summary"],
        "source": p["source"],
        "sources": group["sources"],
        # Identical headlines from several outlets are merged into one item, so count at
        # least one article per outlet.
        "articles": max(group["size"], len(group["sources"])),
    }


def select_news_by_stock(groups, symbols, per_stock=NEWS_PER_STOCK):
    """Pick the top `per_stock` distinct stories per symbol from ranked groups.

    Returns {symbol: [{"headline", "summary", "source", "sources", "articles"}]}."""
    selected = {sym: [] for sym in symbols}
    for g in groups:
        for sym in g["symbols"]:
            if sym in selected and len(selected[sym]) < per_stock:
                selected[sym].append(_entry(g))
    return {sym: items for sym, items in selected.items() if items}


def select_market_news(groups, count=MARKET_NEWS_COUNT, exclude=()):
    """Top general market stories not already listed under a stock."""
    out = []
    for g in groups:
        if "market" in g["categories"] and g["primary"]["headline"] not in exclude:
            out.append(_entry(g))
            if len(out) >= count:
                break
    return out


def _coverage(item) -> str:
    sources = item.get("sources") or [item["source"]]
    articles = item.get("articles", 1)
    if len(sources) > 1:
        shown = ", ".join(sources[:MAX_SOURCES_SHOWN]) + (", …" if len(sources) > MAX_SOURCES_SHOWN else "")
        return f"{len(sources)} outlets: {shown}; {articles} articles"
    return f"{sources[0]}, {articles} articles" if articles > 1 else sources[0]


def _news_lines(items, indent="    "):
    lines = []
    for item in items:
        lines.append(f"{indent}• {item['headline']} ({_coverage(item)})")
        if item["summary"]:
            lines.append(f"{indent}  {item['summary'][:SUMMARY_CHARS]}...")
    return lines


def _num(value, fmt):
    return format(value, fmt) if isinstance(value, (int, float)) and value else None


def _stock_details(stock) -> str:
    parts = []
    price, lo, hi = stock.get("price"), stock.get("52_week_low"), stock.get("52_week_high")
    if all(isinstance(v, (int, float)) and v for v in (price, lo, hi)) and hi > lo:
        pos = (price - lo) / (hi - lo) * 100
        parts.append(f"52w range ${lo:.2f}–${hi:.2f} (at {pos:.0f}% of range, {(price / hi - 1) * 100:+.1f}% vs high)")
    pe = _num(stock.get("pe_ratio"), ".1f")
    if pe:
        parts.append(f"P/E {pe}")
    beta = _num(stock.get("beta"), ".2f")
    if beta:
        parts.append(f"beta {beta}")
    industry = stock.get("industry")
    if industry and industry != "N/A":
        parts.append(industry)
    return " | ".join(parts)


def _tile_line(t) -> str:
    pct = t.get("change_percent")
    pct = f"{pct:+.2f}%" if isinstance(pct, (int, float)) else "n/a"
    return f"{t.get('name', t.get('symbol'))} ({t.get('symbol')}) {pct}"


def _overview_lines(overview) -> list:
    if not overview:
        return []
    lines = ["\n🌎 MARKET OVERVIEW (ETF proxies):"]
    if overview.get("indices"):
        lines.append("  Indices: " + "; ".join(_tile_line(t) for t in overview["indices"]))
    sectors = [t for t in overview.get("sectors", []) if isinstance(t.get("change_percent"), (int, float))]
    if sectors:
        sectors.sort(key=lambda t: t["change_percent"], reverse=True)
        lines.append("  Sectors, best to worst: " + "; ".join(_tile_line(t) for t in sectors))
    for group in overview.get("economy", []):
        if group.get("tiles") and group.get("id") != "volatility":  # VIXY is already under indices
            lines.append(f"  {group['title']}: " + "; ".join(_tile_line(t) for t in group["tiles"]))
    return lines


def format_for_prompt(curated_data):
    """
    Format curated data into a readable text format for the AI prompt.
    """
    lines = []
    lines.append(f"📊 Market Session: {curated_data['market_session']}")
    lines.append(f"⏰ Snapshot Time: {curated_data['snapshot_time']}")
    lines += _overview_lines(curated_data.get("overview"))

    lines.append("\n📈 STOCK BRIEFING:")
    for stock in curated_data["stocks"]:
        symbol = stock["symbol"]
        lines.append(f"\n{symbol} - {stock['name']}")
        lines.append(f"  💰 Price: ${stock['price']:.2f} | Change: {stock['change_percent']:+.2f}%")
        details = _stock_details(stock)
        if details:
            lines.append(f"  📐 {details}")

        news_items = curated_data.get("news_by_stock", {}).get(symbol, [])
        if news_items:
            lines.append("  📰 Recent News:")
            lines += _news_lines(news_items[:NEWS_PER_STOCK])
        else:
            lines.append("  📰 No recent news")

    market_news = curated_data.get("market_news") or []
    if market_news:
        lines.append("\n📰 MARKET NEWS (most widely covered first):")
        lines += _news_lines(market_news, indent="  ")

    return "\n".join(lines)
