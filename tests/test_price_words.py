"""Prices that aren't prices: words a listing put in the price field, and "$31.5"."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scrapers  # noqa: E402


class PriceWords(unittest.TestCase):
    def test_words_are_dropped_and_cents_filled_in(self):
        rows = [{"name": n, "price": p} for n, p in (("a", "Check link"), ("b", "Class / Workshop"), ("c", "$31.5"), ("d", "$20"), ("e", "Free"))]
        scrapers.drop_foreign_prices([{"venue": "V", "events": rows}])
        self.assertEqual([r.get("price") for r in rows], [None, None, "$31.50", "$20", "Free"])


if __name__ == "__main__":
    unittest.main()
