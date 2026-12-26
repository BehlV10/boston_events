"""Feeds write "Lou’s", the pin tables "Lou's": both are the same venue page."""
import unittest

import venues_geo


class CurlyApostrophes(unittest.TestCase):
    def test_a_curly_apostrophe_finds_the_venue_page(self):
        for venue, page in (("Lou’s", "Lou's (Harvard Square)"), ("Lou’s Harvard Square", "Lou's (Harvard Square)"), ("Dani’s Queer Bar (Boston)", "Dani's Queer Bar")):
            self.assertEqual(venues_geo._pin_of({"venue": venue})[0], page)
            self.assertEqual(venues_geo._pin_of({"venue": venue.replace("’", "'")})[0], page)


if __name__ == "__main__":
    unittest.main()
