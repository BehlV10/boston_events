import datetime as _dt
import unittest
from scrapers import EASTERN as _EST
import template

class EdmHubTests(unittest.TestCase):
    def test_hub_registered_in_hubs(self):
        self.assertIn("edm", template.HUBS)
        hub = template.HUBS["edm"]
        self.assertEqual(hub["style"], "edm")
        self.assertEqual(hub["og_badge"], "BOSTON EDM & ELECTRONIC")
        self.assertEqual(hub["og_image"], "og-boston-edm.jpg")

    def test_filter_events_for_hub_edm(self):
        hub = template.HUBS["edm"]
        now = _dt.datetime.now(_EST)
        events = [
            {"name": "CamelPhat 3-Hour Set", "venue": "Royale", "date": (now + _dt.timedelta(days=1)).isoformat(), "category": "music", "music_genre": "electronic", "url": "https://example.com/1"},
            {"name": "Infra: Underground Techno", "venue": "The Phoenix Landing", "date": (now + _dt.timedelta(days=2)).isoformat(), "category": "clubbing", "url": "https://example.com/2"},
            {"name": "Elements D&B Night", "venue": "The Phoenix Landing", "date": (now + _dt.timedelta(days=3)).isoformat(), "category": "clubbing", "url": "https://example.com/3"},
            {"name": "Jazz Brunch with Open Jam", "venue": "The Bebop", "date": (now + _dt.timedelta(days=1)).isoformat(), "category": "music", "url": "https://example.com/4"},
            {"name": "Kids Puppet Storytime", "venue": "Puppet Showplace", "date": (now + _dt.timedelta(days=1)).isoformat(), "category": "kids", "url": "https://example.com/5"},
            {"name": "Standup Comedy Showcase", "venue": "Wilbur", "date": (now + _dt.timedelta(days=1)).isoformat(), "category": "comedy", "url": "https://example.com/6"},
        ]
        filtered = template.filter_events_for_hub(hub, events)
        names = [e["name"] for e in filtered]
        self.assertIn("CamelPhat 3-Hour Set", names)
        self.assertIn("Infra: Underground Techno", names)
        self.assertIn("Elements D&B Night", names)
        self.assertNotIn("Jazz Brunch with Open Jam", names)
        self.assertNotIn("Kids Puppet Storytime", names)
        self.assertNotIn("Standup Comedy Showcase", names)

    def test_edm_tags_subgenre_classification(self):
        now = _dt.datetime.now(_EST)
        ev_techno = {"name": "Hard Techno Night", "venue": "bsmnt", "_time": now}
        sub, lbl, emo, neigh, time_tag, is_free = template._edm_tags(ev_techno)
        self.assertEqual(sub, "techno")
        self.assertEqual(lbl, "⚡ Techno")

        ev_house = {"name": "Deep House Sessions", "venue": "Phoenix Landing", "_time": now}
        sub_h, lbl_h, emo_h, neigh_h, _, _ = template._edm_tags(ev_house)
        self.assertEqual(sub_h, "house")
        self.assertEqual(neigh_h, "Central Sq")

        ev_bass = {"name": "Drum & Bass Extravaganza", "venue": "Big Night Live", "_time": now}
        sub_b, lbl_b, _, neigh_b, _, _ = template._edm_tags(ev_bass)
        self.assertEqual(sub_b, "bass")
        self.assertEqual(neigh_b, "Downtown")

        ev_synth = {"name": "Darkwave & Synthwave Night", "venue": "ManRay", "_time": now}
        sub_s, lbl_s, _, _, _, _ = template._edm_tags(ev_synth)
        self.assertEqual(sub_s, "synth")

    def test_render_hub_page_edm(self):
        now = _dt.datetime.now(_EST)
        events = [
            {
                "name": "Infra Techno Resident Night",
                "venue": "The Phoenix Landing",
                "date": now.isoformat(),
                "_time": now,
                "price": "Free",
                "url": "https://phoenixlandingboston.com",
                "description": "Weekly underground techno in Central Square."
            }
        ]
        extra = {}
        html = template.render_hub_page("edm", events, extra_files=extra)
        self.assertIn('class="comedy-hub ch-edm"', html)
        self.assertIn("<h1>Boston Dance Parties &amp; DJ Nights</h1>", html)
        self.assertIn('class="ch-sidebar"', html)
        self.assertIn('class="ch-style-chk" value="house"', html)
        self.assertIn("Infra Techno Resident Night", html)
        self.assertIn("Free · Info", html)
        self.assertIn('id="ch-near"', html)
        self.assertIn("shows.json", extra)
        self.assertIn('href="../edm/" class="active" aria-current="page">EDM</a>', html)

    def test_edm_list_structure_multiple_cities(self):
        now = _dt.datetime.now(_EST)
        events = [
            {
                "name": "House Anthems Boston",
                "venue": "Royale",
                "date": now.isoformat(),
                "_time": now,
                "category": "clubbing",
                "url": "https://example.com/royale",
            },
            {
                "name": "Infra Techno Night",
                "venue": "The Phoenix Landing",
                "date": now.isoformat(),
                "_time": now,
                "category": "clubbing",
                "url": "https://example.com/infra",
            },
        ]
        html = template.render_hub_page("edm", events)
        self.assertIn('<h2 class="ch-day-hdr">', html)
        self.assertIn('class="ch-boro-hdr"', html)
        self.assertIn("House Anthems Boston", html)
        self.assertIn("Infra Techno Night", html)

    def test_server_exports_shows_json(self):
        import os
        with open(os.path.join(os.path.dirname(__file__), "..", "server.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"shows.json"', src)


if __name__ == "__main__":
    unittest.main()
