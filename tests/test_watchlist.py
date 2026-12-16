import time
import unittest
from unittest.mock import patch

from engine import build_news_site as site
from engine import news_fetcher
from engine.watchlist import REPORT_SYMBOLS, SITE_SYMBOLS, tag_symbols
from finnhub_scripts import fetch_and_store as report


class WatchlistTests(unittest.TestCase):
    def test_market_relevance_requires_whole_words(self):
        story = {
            "headline": "My late mother promised me her $20,000 jewelry collection 10 years ago. "
                        "Now my sister wants proof it’s mine.",
            "summary": "‘I left the jewelry box at my father’s house for personal reasons’",
        }
        self.assertFalse(news_fetcher.is_relevant_market_news(story, SITE_SYMBOLS))
        for headline in ["She said it was second place", "A music teacher wants a vacation"]:
            self.assertFalse(news_fetcher.is_relevant_market_news({"headline": headline}, SITE_SYMBOLS))
        for headline in ["Fed holds rates steady", "AI chips rally", "SEC opens probe", "Dow falls"]:
            self.assertTrue(news_fetcher.is_relevant_market_news({"headline": headline}, SITE_SYMBOLS))

    def test_site_tags(self):
        self.assertEqual(tag_symbols("Lithium Americas and Micron", SITE_SYMBOLS), ["LAC", "MU"])
        self.assertEqual(tag_symbols("Microsoft and Apple", SITE_SYMBOLS), ["AAPL", "MSFT"])
        self.assertEqual(tag_symbols("AMD and Advanced Micro Devices", SITE_SYMBOLS), [])
        self.assertEqual(tag_symbols("THE COST OF MUSIC", SITE_SYMBOLS), [])

    def test_general_news_gets_company_tags(self):
        with patch.object(news_fetcher, "get_client") as client, patch.object(news_fetcher, "throttle"):
            client.return_value.general_news.return_value = [
                {"headline": "Micron expands", "related": "NVDA,AMD", "datetime": int(time.time())}
            ]
            items = news_fetcher.fetch_market_news(symbols=SITE_SYMBOLS)
        self.assertEqual(items[0]["symbols"], ["MU", "NVDA"])

    def test_site_uses_expanded_watchlist(self):
        with patch.object(site, "fetch_company_news", return_value=[]) as company, \
             patch.object(site, "fetch_market_news", return_value=[]) as market, \
             patch.object(site, "fetch_rss_news", return_value=[]) as rss, patch("builtins.print"):
            payload = site.build_payload(site.collect_live_news())
        self.assertEqual([c.args[0] for c in company.call_args_list], payload["symbols"])
        self.assertIn("LAC", SITE_SYMBOLS)
        self.assertNotIn("AMD", SITE_SYMBOLS)
        self.assertGreaterEqual(len(set(SITE_SYMBOLS) - set(REPORT_SYMBOLS) - {"LAC"}), 10)
        self.assertEqual(len(SITE_SYMBOLS), len(set(SITE_SYMBOLS)))
        for fetch in (market, rss):
            self.assertEqual(fetch.call_args.kwargs["symbols"], SITE_SYMBOLS)

    def test_snapshot_skips_site_only_stories_but_keeps_macro_and_shared_news(self):
        expected = ["QQQ", "TSLA", "MU", "GOOG", "NVDA", "MSTR", "SMCI", "ANT"]
        macro = {"headline": "Fed holds rates"}
        shared = {"headline": "Micron and Apple sign deal"}
        with patch.object(report, "fetch_stocks", return_value=({}, [])) as stocks, \
             patch.object(report, "fetch_company_news", return_value=[]) as company, \
             patch.object(report, "fetch_market_news", return_value=[{"headline": "New deal", "symbols": ["LAC"]}]), \
             patch.object(report, "fetch_rss_news", return_value=[macro, shared, {"headline": "Apple earnings"}]), \
             patch.object(report, "fetch_market_overview", return_value={}), patch("builtins.print"):
            snapshot = report.build_snapshot()
        stocks.assert_called_once_with(expected)
        self.assertEqual([c.args[0] for c in company.call_args_list], expected)
        self.assertEqual(snapshot["market_news"], [])
        self.assertEqual(snapshot["rss_news"], [macro, shared])
