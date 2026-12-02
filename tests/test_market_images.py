"""Tests for market_images.py og:image extraction and caching."""
import unittest
from unittest.mock import patch

import market_images as mi


class MarketImagesTests(unittest.TestCase):
    def test_extract_meta_image_og_and_twitter(self):
        html = '<head><meta property="og:image" content="https://example.com/photo.jpg?a=1&amp;b=2"></head>'
        self.assertEqual(mi.extract_meta_image(html), "https://example.com/photo.jpg?a=1&b=2")

        tw = '<head><meta content="/img/banner.png" name="twitter:image"></head>'
        self.assertEqual(mi.extract_meta_image(tw, base_url="https://example.com/ev"), "https://example.com/img/banner.png")

    def test_extract_meta_image_skips_logos_and_svgs(self):
        svg = '<meta property="og:image" content="https://example.com/icon.svg">'
        self.assertEqual(mi.extract_meta_image(svg), "")
        logo = '<meta property="og:image" content="https://example.com/logo-main.png">'
        self.assertEqual(mi.extract_meta_image(logo), "")

    def test_fill_featured_images_uses_cache_and_saves(self):
        cards = [
            {"title": "Has Image", "image": "https://cdn.example/already.jpg", "times": [("Sat", "https://example.com/1")]},
            {"title": "Needs Image", "image": "", "times": [("Sat", "https://example.com/2")]},
        ]
        cache = {}
        with patch.object(mi, "_load_cache", return_value=cache), \
             patch.object(mi, "_save_cache") as mock_save, \
             patch.object(mi, "_fetch_og_image", return_value="https://cdn.example/fetched.jpg") as mock_fetch:
            mi.fill_featured_images(cards)
            self.assertEqual(cards[0]["image"], "https://cdn.example/already.jpg")
            self.assertEqual(cards[1]["image"], "https://cdn.example/fetched.jpg")
            mock_fetch.assert_called_once_with("https://example.com/2")
            mock_save.assert_called_once()
            self.assertEqual(cache["https://example.com/2"]["image"], "https://cdn.example/fetched.jpg")


if __name__ == "__main__":
    unittest.main()
