"""Report coverage, expanded website coverage and shared headline tagging."""
import re
from functools import lru_cache

REPORT_SYMBOLS = ["QQQ", "TSLA", "MU", "GOOG", "NVDA", "MSTR", "SMCI", "ANT"]
SITE_SYMBOLS = REPORT_SYMBOLS + [
    "LAC", "AAPL", "MSFT", "AMZN", "META", "AVGO", "LLY", "JPM",
    "NFLX", "PLTR", "TSM", "WMT", "COST",
]

# Names that identify each watchlist stock in a headline or summary. Whole words only;
# names are matched case-insensitively, tickers only in upper case ("MU", not "mu").
# Keep names distinctive: "Strategy" or "Musk" alone would tag unrelated stories.
COMPANY_NAMES = {
    "QQQ": ["Nasdaq 100", "Nasdaq-100", "Invesco QQQ"],
    "TSLA": ["Tesla"],
    "MU": ["Micron"],
    "LAC": ["Lithium Americas"],
    "AAPL": ["Apple", "Tim Cook"],
    "MSFT": ["Microsoft", "Satya Nadella"],
    "AMZN": ["Amazon", "Andy Jassy"],
    "META": ["Meta", "Facebook", "Mark Zuckerberg"],
    "AVGO": ["Broadcom"],
    "LLY": ["Eli Lilly"],
    "JPM": ["JPMorgan", "JP Morgan", "J.P. Morgan"],
    "NFLX": ["Netflix"],
    "PLTR": ["Palantir"],
    "TSM": ["TSMC", "Taiwan Semiconductor"],
    "WMT": ["Walmart"],
    "COST": ["Costco"],
    "GOOG": ["Alphabet", "Google", "Waymo", "Sundar Pichai"],
    "NVDA": ["Nvidia", "Jensen Huang"],
    "MSTR": ["MicroStrategy", "Michael Saylor", "Strategy Inc"],
    "SMCI": ["Super Micro", "Supermicro"],
    "ANT": ["Anthropic", "Dario Amodei"],
}
_TICKER_ONLY = {"QQQ", "ANT", "COST"}  # also common words / too short to match bare: need $ or ( )


@lru_cache(maxsize=32)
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


def tag_symbols(text: str, symbols=REPORT_SYMBOLS) -> list:
    """Watchlist tickers a story is about, from company names and tickers in its text."""
    return sorted(sym for sym, pat in _symbol_patterns(tuple(symbols)).items() if pat.search(text or ""))
