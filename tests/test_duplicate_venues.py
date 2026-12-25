"""One venue, one page: names for the same place share a pin (venues_geo.SAME_VENUE) and the old addresses redirect."""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import venue_info  # noqa: E402
import venue_pages as V  # noqa: E402
import venues_geo as G  # noqa: E402
from scrapers import EASTERN  # noqa: E402

# Looks alike and close by, but a different place: a room, a park's corner, a neighbor, a company.
KNOWN_APART = {frozenset(p) for p in (
    ("Brattle Theatre", "One Brattle Square"),
    ("Granoff Music Center, Tufts University", "Tufts University"),
    ("Redbones / Underbones", "Underbones"),
    ("The Middle East", "Middle East - Downstairs"),
    ("The Middle East", "Middle East - Upstairs"),
    ("The Middle East", "Middle East - Corner/Bakery"),
    ("The Middle East", "Middle East - ZuZu"),
    ("Toad", "Toad / McCarthy's"),
    ("Bow Market", "DARK MODE at Bow Market"),
    ("Boston Public Library", "GBH Studio at the Boston Public Library"),
    ("Boston City Hall", "Boston City Hall Plaza"),
)}
_GENERIC = {"the", "at", "of", "and", "a", "in", "boston", "ma", "cambridge", "somerville", "bar", "club", "theater", "theatre", "books", "co"}


def _all_pins():
    return [*G.VENUE_COORDINATES.values(), *(p for _n, p in G.VENUE_RULES)]


def _words(pin):
    """What is distinctive about a venue's name: no generic words, and not its own neighborhood ("City Tap Fort Point")."""
    words = lambda s: set(re.findall(r"[a-z0-9]+", s.lower().replace("&", " and ").replace("'", "")))  # noqa: E731
    name = words(pin[4])
    return name - _GENERIC - words(pin[2]) or name


def _alike(pins):
    """Pairs of differently named venues within 150 m where one name's distinctive words are all in the other's."""
    by_name = {}
    for p in pins:
        by_name.setdefault(p[4], p)
    ps = [(p, _words(p)) for p in by_name.values()]
    return [(a[4], b[4]) for i, (a, wa) in enumerate(ps) for b, wb in ps[i + 1:]
            if (wa <= wb or wb <= wa) and G._meters(a[0], a[1], b[0], b[1]) < 150]


def _rules():
    with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
        return [ln.split() for ln in f if ln.strip() and not ln.startswith("#")]


def _index(*events):
    """venue_index of [(venue, source)], one show each."""
    when = (datetime.now(EASTERN) + timedelta(days=2)).replace(hour=20, minute=0, second=0, microsecond=0)
    evs = [{"name": f"Show {i}", "venue": v, "_source_venue": s, "category": "music", "_time": when, "date": when.isoformat(),
            "url": f"https://x.example/{i}"} for i, (v, s) in enumerate(events)]
    return V.venue_index([(when.date(), evs)])


class OnePagePerPlace(unittest.TestCase):
    def test_reported_pairs_share_a_page(self):
        for slug, spellings in {
            "scorpion-bar": (("Scorpion Bar Boston", "Posh"), ("Scorpion Bar", "Boston Theater / shows")),
            "lamplighter-brewing": (("Lamplighter Brewing Co.", "Meetup"), ("Lamplighter", "Partiful")),
            "middle-east-zuzu": (("ZuZu", "Resident Advisor"), ("Middle East - ZuZu", "Middle East")),
            "new-england-conservatory-nec": (("New England Conservatory", "The Boston Calendar"), ("NEC (Burnes Hall)", "NEC")),
            "city-tap-house": (("City Tap Fort Point", "AllEvents Boston"), ("City Tap House", "The Boston Calendar")),
            "cambridge-public-library-main": (("Cambridge Public Library", "The Boston Calendar"), ("Cambridge Public Library (Main Library)", "CPL")),
        }.items():
            pages = _index(*spellings)
            self.assertEqual(list(pages), [slug])
            self.assertEqual(len(pages[slug]["events"]), len(spellings), slug)

    def test_no_two_pages_for_one_place(self):
        """Every pinned name at once: the most pages a build could write. A failure here names two venues that are
        close together with matching names: add the pair to SAME_VENUE (and _redirects), or to KNOWN_APART."""
        self.assertEqual([p for p in _alike(_all_pins()) if frozenset(p) not in KNOWN_APART], [])
        slugs = {}
        for p in _all_pins():
            self.assertEqual(slugs.setdefault(V.venue_slug(p[4]), p[4]), p[4])

    def test_the_check_finds_the_old_pairs(self):
        pin = next(p for p in _all_pins() if p[4] == "Scorpion Bar")
        self.assertEqual(_alike([pin, (*pin[:4], "Scorpion Bar Boston")]), [("Scorpion Bar", "Scorpion Bar Boston")])
        self.assertEqual(_alike([pin, (pin[0] + 0.05, *pin[1:4], "Scorpion Bar Boston")]), [], "same name elsewhere is another place")

    def test_rooms_and_neighbors_stay_apart(self):
        names = {p[4] for p in _all_pins()}
        self.assertLessEqual({n for pair in KNOWN_APART for n in pair}, names)

    def test_same_venue_table_is_clean(self):
        names = {p[4] for p in _all_pins()}
        for old, kept in G.SAME_VENUE.items():
            self.assertNotIn(kept, G.SAME_VENUE, "no chains")
            self.assertIn(kept, names)
            self.assertNotIn(old, names, "a merged name can't get a page")
            self.assertFalse(venue_info.info_for(V.venue_slug(old)), f"{old}: details belong under {kept}")


class OldAddressesRedirect(unittest.TestCase):
    def test_every_merged_page_redirects_in_one_hop(self):
        rules = {r[0]: r[1:] for r in _rules()}
        pages = {V.venue_slug(p[4]) for p in _all_pins()}
        expected = {}
        for old, kept in G.SAME_VENUE.items():
            o, k = f"/venues/{V.venue_slug(old)}", f"/venues/{V.venue_slug(kept)}/"
            self.assertIn(k.split("/")[2], pages)
            expected.update({o: k, o + "/": k, o + "/feed.xml": k + "feed.xml", o + "/events.ics": k + "events.ics"})
        venue_rules = {a: b for a, b in rules.items() if a.startswith("/venues/")}
        self.assertEqual(venue_rules, {a: [b, "301"] for a, b in expected.items()})
        for a, (to, _code) in venue_rules.items():
            self.assertNotIn(to, rules, "no chains or loops")
            self.assertNotIn(a.split("/")[2], pages, "never redirect a page that is still written")

    def test_redirects_stay_within_cloudflare_limits(self):
        """Cloudflare reads 2,000 plain lines, then counts every line from the first one with a * against 100."""
        sources = [r[0] for r in _rules()]
        self.assertEqual(len(sources), len(set(sources)))
        first = next(i for i, s in enumerate(sources) if "*" in s or ":" in s)
        self.assertLessEqual(first, 2000)
        self.assertLessEqual(len(sources) - first, 100)
        self.assertTrue(all(i < first for i, s in enumerate(sources) if s.startswith("/venues/")))


if __name__ == "__main__":
    unittest.main()
