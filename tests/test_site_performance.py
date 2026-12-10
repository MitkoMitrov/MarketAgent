import json
import unittest
from urllib.parse import parse_qs, urlsplit

from engine.site_performance import add_image_variants, embed_initial_data, responsive_variants


class SitePerformanceTests(unittest.TestCase):
    def test_benzinga_sizes_preserve_aspect_and_other_parameters(self):
        original = "https://cdn.benzinga.com/files/images/story/news.jpg?width=2048&height=1536&v=1"
        variants = responsive_variants(original)
        self.assertEqual(set(variants), {"480", "800"})
        for width, url in variants.items():
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["width"], [width])
            self.assertEqual(params["height"], [str(int(width) * 3 // 4)])
            self.assertEqual(params["v"], ["1"])

    def test_fool_preserves_nested_source(self):
        original = "https://g.foolcdn.com/image/?url=https%3A%2F%2Fexample.com%2Ffoo.jpg%3Fx%3D1&w=1200&op=resize"
        resized = responsive_variants(original)["480"]
        self.assertEqual(parse_qs(urlsplit(resized).query)["url"], ["https://example.com/foo.jpg?x=1"])
        self.assertEqual(parse_qs(urlsplit(resized).query)["w"], ["480"])

    def test_cnbc_and_seekingalpha_supported_presets(self):
        cnbc = "https://image.cnbcfm.com/api/v1/image/example.jpeg?v=1&w=1920&h=1080"
        self.assertEqual(parse_qs(urlsplit(responsive_variants(cnbc)["800"]).query)["h"], ["450"])
        sa = "https://static.seekingalpha.com/cdn/s3/uploads/getty_images/1/image_1.jpg?io=getty-c-og"
        self.assertEqual(set(responsive_variants(sa)), {"480", "750"})

    def test_unknown_signed_or_small_image_not_rewritten(self):
        for url in ("https://s.yimg.com/lo/mysterio/api/signed/resizefill_w1200",
                    "https://evil.example/image/?w=1200", "https://cdn.benzinga.com/files/images/story/a?width=300&height=225",
                    "https://image.cnbcfm.com/api/v1/image/a?w=x&h=2", "http://g.foolcdn.com/image/?w=1200&op=resize"):
            self.assertEqual(responsive_variants(url), {})

    def test_original_kept_and_bootstrap_safe(self):
        image = "https://cdn.benzinga.com/files/images/story/a.jpg?width=2048&height=1536"
        headline = '</script><script>alert("unsafe")</script>'
        groups = [{"image": image, "size": 1, "symbols": [], "latest_ts": 1,
                   "primary": {"source": "News", "headline": headline}}]
        add_image_variants(groups)
        self.assertEqual(groups[0]["image"], image)
        template = '<!-- INITIAL_IMAGE_PRELOAD --><script type="application/json" id="initial-data">{}</script>'
        html = embed_initial_data(template, {"groups": groups}, {"stocks": []}, {"reports": []})
        self.assertIn('rel="preload" as="image"', html)
        self.assertIn('imagesrcset=', html)
        self.assertNotIn(headline, html)
        raw = html.split('id="initial-data">')[1].split("</script>")[0]
        self.assertEqual(json.loads(raw)["news"]["groups"][0]["primary"]["headline"], headline)

    def test_preload_matches_rank_and_outlet_diversity(self):
        def group(source, count, image):
            return {"image": image, "size": count, "symbols": [], "latest_ts": 1, "primary": {"source": source}}
        ranked = [group("A", 3, ""), group("A", 2, "https://example.com/a"), group("B", 1, "https://example.com/b")]
        template = '<!-- INITIAL_IMAGE_PRELOAD --><script type="application/json" id="initial-data">{}</script>'
        html = embed_initial_data(template, {"groups": ranked}, {})
        self.assertIn('href="https://example.com/b"', html)
        self.assertIn('media="(min-width: 641px)"', html)
