"""Every Squarespace reader asks for the venue's public events page, never the ?format=json copy robots.txt closes."""
import unittest
from datetime import datetime, timedelta
from unittest import mock

import scrapers as S

SOURCES = {"Luthier Collective", "Life Drawing Boston", "Remnant Satellite", "Remnant Brewing", "Portico Brewing", "The Bebop",
           "Somerville Museum", "Cafe Zing", "Puppet Showplace Theater", "Lou's Harvard Square", "Bow Market",
           "Idle Hands Craft Ales", "The Substation (Roslindale)", "Coastal Mass Brewing (own calendar)",
           "CouchDog Brewery (own calendar)", "East Regiment Beer Company (own calendar)",
           "Farthest Star Sake (own calendar)", "MIXX 360 Nightlife (own calendar)"}


class PublicPages(unittest.TestCase):
    def test_every_source_reads_its_page(self):
        day = (datetime.now(S.EASTERN) + timedelta(days=3)).date()
        page = f'''<article class="eventlist-event eventlist-event--upcoming"><a class="eventlist-title-link" href="/e/quartet">Quartet</a>
            <time class="event-date" datetime="{day}"></time><time class="event-time-12hr">8:00 PM</time>
            <div class="eventlist-description">An evening of music</div></article>'''
        rows = [v for v in S.VENUES if v["name"] in SOURCES]
        self.assertEqual({v["name"] for v in rows}, SOURCES)
        for v in rows:
            with self.subTest(v["name"]), mock.patch.object(S._SESSION, "get") as get:
                get.return_value = mock.Mock(status_code=200, content=page, text=page)
                events = v["scraper"](v["url"], v["ua"], **(v.get("kwargs") or {}))
                asked = [c.args[0] for c in get.call_args_list]
                self.assertFalse([u for u in asked if "format=json" in u])
                found = [e for e in events if e["name"] == "Quartet"]
                self.assertEqual(len(found), 1)
                start = datetime.fromisoformat(found[0]["date"]).astimezone(S.EASTERN)
                self.assertEqual(start.strftime("%Y-%m-%d %H:%M"), f"{day} 20:00")
                self.assertTrue(found[0]["url"].endswith("/e/quartet"))


if __name__ == "__main__":
    unittest.main()
