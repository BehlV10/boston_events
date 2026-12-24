import unittest

import comedy_hub
import scrapers as S


class StatedCharges(unittest.TestCase):
    def test_free_range_with_a_named_charge(self):
        ev = [{"price": "Free - $251.81", "description": "Show until 12:30 am | $15 Music Charge & 2 Item Minimum"},
              {"price": "Free - $482.02", "description": "Rooftop party"},
              {"price": "Free - $30", "description": "Free before 11PM, $20 cover after"}]
        self.assertEqual(S.use_stated_charges([{"events": ev}]), 1)
        self.assertEqual([e["price"] for e in ev], ["$15", "Free - $482.02", "Free - $30"])

    def test_free_range_is_not_a_starting_price(self):
        self.assertEqual(comedy_hub._cta_label("Free - $251.81", False, False), "Get Tickets →")


if __name__ == "__main__":
    unittest.main()
