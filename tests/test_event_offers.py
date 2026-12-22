"""Price markup: Google wants price and priceCurrency together, and a price we don't know is left out."""
import json
import re
import unittest
from datetime import datetime, timedelta

import event_pages
import seo
import template
from scrapers import EASTERN

SITE = "https://www.example.org"


def _ev(**kw):
    when = (datetime.now(EASTERN) + timedelta(days=2)).replace(hour=20, minute=0, second=0, microsecond=0)
    return {"name": "Boy Harsher", "title": "Boy Harsher", "venue": "The Sinclair", "_source_venue": "The Sinclair",
            "category": "music", "date": when.isoformat(), "_time": when, "url": "https://tickets.example/e/1", **kw}


class PriceText(unittest.TestCase):
    def test_cheapest_ticket(self):
        cases = {
            "$35": ("35", "USD"), "$12.50": ("12.50", "USD"), "From $20": ("20", "USD"), "From $54.5": ("54.5", "USD"),
            "$25+": ("25", "USD"), "$10-15": ("10", "USD"), "$10–$15": ("10", "USD"), "$40 - $30": ("30", "USD"),
            "$1,250": ("1250", "USD"), "$950-$3,000": ("950", "USD"), "$55-$191+": ("55", "USD"), "EUR 71.26": ("71.26", "EUR"),
            "$7 before 10 PM, $10 after": ("7", "USD"), "$25 with HYPE Pass ($25+)": ("25", "USD"),
            "$75 paid at registration; $60 for current members": ("75", "USD"), "$12.55 (sold out)": ("12.55", "USD"),
        }
        for text, want in cases.items():
            self.assertEqual(seo.price_and_currency(text), want, text)

    def test_nothing_is_guessed(self):
        for text in (None, "", "Check link", "Class / Workshop", "Sold out", "$", "$5 suggested", "Suggested donation $10",
                     "pay-what-you-can $10–$30", "$5–$20 sliding scale", "$20 minimum", "$5 off", "Free / $10",
                     "Free – $25", "$15 after 10 pm", "doors 8, 21+"):
            self.assertIsNone(seo.price_and_currency(text), text)


class Offers(unittest.TestCase):
    def _offers(self, **kw):
        """The offer for one event as each kind of page writes it."""
        e = _ev(**kw)
        page = event_pages._ld_events({"slug": "x", "events": [e]}, SITE, "e/x/")[0]["offers"]
        blocks = re.findall(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', template.build_json_ld([e], site_url=SITE), re.S)
        home = next(d for d in map(json.loads, blocks) if d["@type"] == "ItemList")["itemListElement"][0]["item"]["offers"]
        listed = seo.event_schema(e, SITE).get("offers")
        return [o for o in (page, home, listed) if o is not None]

    def test_known_price(self):
        got = self._offers(price="$25")
        self.assertEqual(len(got), 3)
        for o in got:
            self.assertEqual((o["price"], o["priceCurrency"], o["url"]), ("25", "USD", "https://tickets.example/e/1"))

    def test_free(self):
        for price in ("Free", "Free / RSVP", "No Cover", "Free admission"):
            got = self._offers(price=price)
            self.assertEqual(len(got), 3)
            for o in got:
                self.assertEqual((o["price"], o["priceCurrency"]), ("0", "USD"), price)

    def test_unknown_price_has_neither_field(self):
        for price in (None, "Check link", "$5 suggested", "Free / $10"):
            for o in self._offers(price=price):
                self.assertNotIn("price", o, price)
                self.assertNotIn("priceCurrency", o, price)

    def test_sold_out(self):
        for kw in ({"price": "$12.55 (sold out)"}, {"price": "$40", "name": "Yo La Tengo [SOLD OUT]"}, {"price": "$40", "sold_out": True}):
            for o in self._offers(**kw):
                self.assertTrue(o["availability"].endswith("/SoldOut"), kw)
        for name in ("Boy Harsher", "Boy Harsher (almost sold out)", "The Sold Out Tour"):
            for o in self._offers(price="$40", name=name):
                self.assertTrue(o["availability"].endswith("/InStock"), name)


if __name__ == "__main__":
    unittest.main()
