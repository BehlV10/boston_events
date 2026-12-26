"""Volo Sports, read from part of a saved copy of https://www.volosports.com/discover/boston?category=daily-sports (2026-12-26)."""
import os
import tempfile
import unittest
from unittest.mock import patch

import hosts
from scrapers import UA_CHROME, scrape_volo_daily

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "volo_boston.html")
URL = "https://www.volosports.com/discover/boston?category=daily-sports"


class TestVolo(unittest.TestCase):
    def test_pickup_and_drop_ins(self):
        with open(FIXTURE) as f:
            page = f.read()
        with patch("scrapers._SESSION.get") as get:
            get.return_value.text = page
            events = scrape_volo_daily(URL, UA_CHROME)
        self.assertEqual([e["name"] for e in events], [
            "Soccer Pickup with Volo Sports (East Boston)",
            "Cornhole Drop-In with Volo Sports (South Boston)",
            "Dodgeball Drop-In with Volo Sports (Cambridge)",
        ])
        soccer, cornhole, dodgeball = events
        # The feed's times are UTC: 01:30 on the 8th is 8:30 PM on the 7th.
        self.assertEqual(cornhole["date"], "2027-01-07T20:30:00-05:00")
        self.assertEqual((soccer["venue"], soccer["price"]), ("East Boston YMCA", "$16"))
        self.assertEqual(soccer["url"], "https://www.volosports.com/d/c1efbe39-6f58-4586-a05c-53a6e28c44a0")
        self.assertIn("/game/70554678-", cornhole["url"])
        self.assertEqual(dodgeball["city"], "cambridge")

    def test_followable_by_sport(self):
        with open(FIXTURE) as f:
            page = f.read()
        with patch("scrapers._SESSION.get") as get:
            get.return_value.text = page
            soccer = scrape_volo_daily(URL, UA_CHROME)[0]
        self.assertEqual(list(hosts.hosts_of(soccer)), ["volo-soccer", "volo-sports"])
        # Pickleball can be followed before Volo lists any.
        by_hand = hosts._load(hosts.BY_HAND)
        self.assertEqual(by_hand["volo-pickleball"]["name"], "Volo Pickleball")
        with tempfile.TemporaryDirectory() as tmp:
            groups = hosts.with_quiet({}, {}, [], "2026-12-26", path=os.path.join(tmp, "g.json"))
        self.assertEqual(groups["volo-pickleball"]["events"], [])

    def test_changed_page_is_an_error(self):
        with patch("scrapers._SESSION.get") as get:
            get.return_value.text = "<html></html>"
            with self.assertRaises(ValueError):
                scrape_volo_daily(URL, UA_CHROME)


if __name__ == "__main__":
    unittest.main()
