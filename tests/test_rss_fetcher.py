import time
import unittest
from email.utils import formatdate
from unittest import mock

from engine import rss_fetcher
from engine.rss_fetcher import fetch_rss_news, parse_feed, tag_symbols

NOW = int(time.time())


def rss(*items):
    body = "".join(
        f"<item><title>{t}</title><link>{link}</link><description>{d}</description>"
        f"<pubDate>{formatdate(ts, usegmt=True)}</pubDate>{extra}</item>"
        for t, link, d, ts, extra in items)
    return (f'<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">'
            f"<channel><title>x</title>{body}</channel></rss>").encode()


class ParseFeedTests(unittest.TestCase):
    def test_rss_item_fields(self):
        xml = rss(("Fed holds rates &amp; signals cuts", "http://example.com/a",
                   "&lt;p&gt;Powell said &lt;b&gt;inflation&lt;/b&gt; is easing.&lt;/p&gt;", NOW,
                   '<media:content url="https://img.example.com/a.jpg" medium="image"/>'))
        [item] = parse_feed(xml, "CNBC")
        self.assertEqual(item["headline"], "Fed holds rates & signals cuts")
        self.assertEqual(item["summary"], "Powell said inflation is easing.")
        self.assertEqual(item["url"], "https://example.com/a")  # upgraded to https
        self.assertEqual(item["image"], "https://img.example.com/a.jpg")
        self.assertEqual(item["timestamp"], NOW)
        self.assertEqual(item["source"], "CNBC")

    def test_atom_entry(self):
        xml = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>Nvidia beats estimates</title>
            <link rel="alternate" href="https://example.com/nvda"/>
            <updated>2026-12-03T13:05:00Z</updated><summary>Revenue up.</summary></entry></feed>"""
        [item] = parse_feed(xml, "Seeking Alpha")
        self.assertEqual(item["url"], "https://example.com/nvda")
        self.assertEqual(item["timestamp"], 1796303100)

    def test_items_without_link_or_title_are_dropped(self):
        xml = rss(("", "https://example.com/a", "", NOW, ""), ("No link", "javascript:alert(1)", "", NOW, ""))
        self.assertEqual(parse_feed(xml, "X"), [])


class TagSymbolsTests(unittest.TestCase):
    def test_company_names_and_tickers(self):
        self.assertEqual(tag_symbols("Nvidia and AMD rally as Jensen Huang touts demand"), ["AMD", "NVDA"])
        self.assertEqual(tag_symbols("Alphabet's Waymo expands; Tesla robotaxi trails"), ["GOOG", "TSLA"])
        self.assertEqual(tag_symbols("Anthropic shares (ANT) jump after Claude launch"), ["ANT"])
        self.assertEqual(tag_symbols("Super Micro and Supermicro servers"), ["SMCI"])

    def test_no_false_positives_on_common_words(self):
        self.assertEqual(tag_symbols("An ant colony; a new strategy; Musk's xAI raises funds"), [])
        self.assertEqual(tag_symbols("The Nasdaq composite fell; amd lowercase is not a ticker"), [])
        self.assertEqual(tag_symbols("Googled it; Teslas abroad"), [])


class FetchRssNewsTests(unittest.TestCase):
    def test_filters_window_relevance_and_survives_broken_feeds(self):
        market = rss(("Stocks rally as Fed signals rate cut", "https://m.com/1", "", NOW - 60, ""),
                     ("10 holiday gifts for kids", "https://m.com/2", "", NOW - 60, ""),          # irrelevant
                     ("Nasdaq slips on chip selloff", "https://m.com/3", "", NOW - 3 * 86400, ""))  # too old
        company = rss(("Tesla deliveries preview", "https://s.com/t", "", NOW - 60, ""))

        def fake_get(url):
            if "broken" in url:
                raise TimeoutError("read timed out")
            return company if "TSLA" in url else market

        with mock.patch.object(rss_fetcher, "MARKET_FEEDS", [("CNBC", "https://m.com/feed"), ("WSJ", "https://broken")]), \
             mock.patch.object(rss_fetcher, "SYMBOL_FEEDS", [("Nasdaq", "https://s.com/{symbol}")]), \
             mock.patch.object(rss_fetcher, "_get", side_effect=fake_get), \
             mock.patch("builtins.print"):
            items = fetch_rss_news(hours=24, symbols=["TSLA"])

        by_url = {i["url"]: i for i in items}
        self.assertEqual(set(by_url), {"https://m.com/1", "https://s.com/t"})
        self.assertEqual((by_url["https://m.com/1"]["category"], by_url["https://m.com/1"]["symbols"]), ("market", []))
        self.assertEqual((by_url["https://s.com/t"]["category"], by_url["https://s.com/t"]["symbols"]), ("company", ["TSLA"]))
        self.assertEqual(by_url["https://s.com/t"]["source"], "Nasdaq")

    def test_market_stories_get_tagged_and_topic_feeds_keep_only_watchlist_stories(self):
        market = rss(("Nvidia unveils new data center chip", "https://m.com/nv", "", NOW - 60, ""))
        tech = rss(("Tesla recalls robotaxis", "https://t.com/1", "", NOW - 60, ""),
                   ("Meta launches a new VR headset", "https://t.com/2", "", NOW - 60, ""))
        with mock.patch.object(rss_fetcher, "MARKET_FEEDS", [("CNBC", "https://m.com/feed")]), \
             mock.patch.object(rss_fetcher, "TOPIC_FEEDS", [("CNBC", "https://t.com/feed")]), \
             mock.patch.object(rss_fetcher, "SYMBOL_FEEDS", []), \
             mock.patch.object(rss_fetcher, "_get", side_effect=lambda u: tech if "t.com" in u else market), \
             mock.patch("builtins.print"):
            items = fetch_rss_news(hours=24, symbols=["NVDA", "TSLA"])
        by_url = {i["url"]: (i["symbols"], i["category"]) for i in items}
        self.assertEqual(by_url, {"https://m.com/nv": (["NVDA"], "market"), "https://t.com/1": (["TSLA"], "market")})


if __name__ == "__main__":
    unittest.main()
