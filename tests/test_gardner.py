"""The Gardner Museum's events come from its ticket site (saved December 22 2026), never a typed-in schedule."""
import contextlib
import io
import unittest
from datetime import datetime
from unittest import mock

import scrapers
from saved_pages import saved_pages


def _read():
    v = next(v for v in scrapers._ALL_VENUES if v["name"] == "Gardner Museum")
    out = io.StringIO()
    with mock.patch.dict(scrapers.HOST_POLICY, {"gardnermuseum.org": (1, 0)}), contextlib.redirect_stdout(out):
        return {e["name"]: e for e in v["scraper"](v["url"], v["ua"])}, out.getvalue()


def _local(iso):
    return datetime.fromisoformat(iso).astimezone(scrapers.EASTERN).strftime("%Y-%m-%d %H:%M")


class Gardner(unittest.TestCase):
    @saved_pages(clock="saved")
    def test_lists_public_events_only(self):
        evs, _ = _read()
        self.assertEqual(set(evs), {
            "Free Thursday Nights", "Morning at the Museum", "The Velvet Party: A Winter Soirée",
            "Dreamers to Builders: Dr. Martin Luther King, Jr. Day of Service 2027",
            "Ava Pakiam, violin with Cole Anderson, piano", "Claremont Trio",
            "Aaron Diehl & Timo Andres, piano duo", "Sphinx Virtuosi"})  # no admission, members-only or online

    @saved_pages(clock="saved")
    def test_times(self):
        evs, _ = _read()
        self.assertEqual(_local(evs["Claremont Trio"]["date"]), "2027-01-31 13:30")
        # The ticket list only has the closing time; the visit page says 5 to 9 pm
        night = evs["Free Thursday Nights"]
        self.assertEqual((_local(night["date"]), _local(night["end"])), ("2027-01-07 17:00", "2027-01-07 21:00"))
        # Closing time again, and no page gives a start: the day alone, shown as "Time TBA"
        day = evs["Dreamers to Builders: Dr. Martin Luther King, Jr. Day of Service 2027"]
        self.assertEqual(day["date"], "2027-01-18")

    @saved_pages(clock="saved")
    def test_prices_and_links(self):
        evs, said = _read()
        self.assertEqual(evs["Free Thursday Nights"]["price"], "Free")
        self.assertEqual(evs["Claremont Trio"]["price"], "Sold out")
        self.assertEqual(evs["Morning at the Museum"]["price"], "$30")
        self.assertEqual(evs["Ava Pakiam, violin with Cole Anderson, piano"]["price"], "$70–$99")
        self.assertIsNone(evs["Sphinx Virtuosi"]["price"])  # its page shows no tickets
        self.assertIn("not asking for more", said)
        self.assertEqual(evs["Sphinx Virtuosi"]["url"], "https://tnew.gardnermuseum.org/38630/38634")

    def test_ticket_pages_are_asked_for_sparingly(self):
        page = scrapers.BeautifulSoup('<i data-tn-price-amount="50.0" data-tn-pricetype-description="Adult"></i>', "html.parser")
        events = [{"date": f"2027-01-{d:02d}", "url": str(d), "price": None} for d in range(1, 11)]
        with mock.patch.object(scrapers, "fetch_soup", return_value=page) as fetch:
            scrapers._gardner_fill_prices(events)
        self.assertEqual(fetch.call_count, scrapers._GARDNER_TICKET_PAGES)
        self.assertEqual([e["price"] for e in events], ["$50"] * 4 + [None] * 6)
        with mock.patch.object(scrapers, "fetch_soup", side_effect=ValueError("blocked")) as fetch, \
                contextlib.redirect_stdout(io.StringIO()):
            scrapers._gardner_fill_prices(events)
        self.assertEqual(fetch.call_count, 1)


if __name__ == "__main__":
    unittest.main()
