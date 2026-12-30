import datetime as _dt
import unittest
from scrapers import EASTERN as _EST
import edm_hub
import template

def night(name, venue="Somewhere Bar", cat="clubbing", hour=22, **more):
    t = _dt.datetime.now(_EST).replace(hour=hour, minute=0, second=0, microsecond=0) + _dt.timedelta(days=3)
    return {"name": name, "venue": venue, "category": cat, "genre": "electronic", "_time": t, "date": t.isoformat(), "url": "https://example.com/e/x", **more}


class ElectronicOnly(unittest.TestCase):
    def in_(self, *events):
        for e in events:
            self.assertTrue(edm_hub.is_edm_event(e), e["name"])

    def out(self, *events):
        for e in events:
            self.assertFalse(edm_hub.is_edm_event(e), e["name"])

    def test_something_has_to_say_which_music(self):
        self.in_(night("Kate Seo", music_tags=["Techno"]), night("Snakehips", "The Grand Boston", music_tags=["funky house/r&b/pop"]),
                 night("elements: Boston Drum & Bass"), night("Morgan Seatree", "The Grand Boston"), night("HILLS (21+)", "The Grand Boston"),
                 night("Saturday Night House Party", "Club Café", about="A journey through high-energy house music and vocal remixes."),
                 night("Macdizzy", "bsmnt"), night("Sojourn presents", "Location TBA", _source_venue="Resident Advisor Boston"),
                 night("Jersey", "The Sinclair", "music", 20, description="French electronic duo Jersey have been on a rapid rise"),
                 night("VNV Nation", "Paradise Rock Club", "music", 20, music_tags=["synthpop/trance/EBM"]))

    def test_general_club_nights_are_the_dance_parties_pages(self):
        self.out(night("Icon Fridays", "Icon Nightclub"), night("LaFlamme", "Scorpion Bar Boston"), night("Queer Dance Party", "Dani's Queer Bar"),
                 night("RNB me Pajama Party"), night("Bachata/Salsa Saturdays", "Havana Club", "dance"), night("Broadway Rave", cat="music"),
                 night("The Grand Saturdays – Top 40, EDM & Hip Hop", "The Grand"), night("2010s NYE House Party", "Lamplighter Brewing"),
                 night("Friday Vibes", description="Hip hop, reggaeton and Top 40"), night("NYE Middlesex", music_tags=["hip-hop/pop/EDM"]),
                 night("City Tap NYE", music_tags=["Pop", "EBM"]), night("Hills of Boston Tour"), night("Haiden Henderson", "Big Night Live", "music"),
                 night("Promiscuous", "Play Boston", _source_venue="Resident Advisor Boston", url="https://example.com/events/promiscuous-a-2000s-throwbacks-party"))

    def test_goth_nights_and_classes_have_their_own_pages(self):
        self.out(night("Crypt - ManRay's Weekly Goth/Industrial Night", "ManRay"), night("Xmortis", music_tags=["goth/industrial/EBM"]),
                 night("Beginner House Class", "Dance Studio"), night("Yoga and House Party", music_tags=["House"]))

    def test_new_years_at_a_bar_tagged_house(self):
        self.out(night("New Year's Eve 2027 at Blondie's", "Blondie's", music_tags=["House", "Deep House"]))
        self.in_(night("New Year's Eve w/ Carlucci", "Scorpion Bar Boston", music_tags=["House"]), night("SPY BAR NYE 2027", "Spy Bar", music_tags=["House", "Disco"]),
                 night("NYE + Lars Huismann", "Location TBA", music_tags=["Techno"]))

    def test_named_acts_and_raves_no_seller_tags(self):
        self.in_(night("CHVRCHES - LIVE 2027", "Citizens House of Blues Boston", "music", 19), night("Know Good", "Royale", music_tags=["trap", "downtempo"]),
                 night("DJ Shadow Celebrates 30 Years of Endtroducing", "Citizens House of Blues Boston", "music", 19),
                 night("Black Christmas: The Winter Rave & Night Market", "Warehouse Xi", _source_venue="19hz Massachusetts"))
        self.out(night("Know Good Trivia", "Some Bar"), night("New Year's Eve at Swingers", "Swingers", music_tags=["Tech House"]))
        self.assertEqual(edm_hub.style_of(night("elements: Boston Drum & Bass")), "dnb")

    def test_style_is_the_main_one(self):
        for tags, want in ((["Tech House"], "techhouse"), (["House", "Tech House"], "house"), (["Drum & Bass", "Jungle"], "dnb"), (["UK garage", "uk bass"], "dnb"),
                           (["synthpop", "indie dance"], "synth"), (["indie rock", "indie dance"], "synth"), (["big room techno/tech house"], "techno"), (["dubstep/future bass"], "bass"),
                           (["pop EDM/big room"], "edm"), (["Hardcore", "Gabber"], "techno"), (["House/UK garage"], "house")):
            self.assertEqual(edm_hub.style_of(night("Someone", music_tags=tags)), want, tags)
        self.assertLessEqual({edm_hub.style_of(night("Someone", music_tags=[t])) for t in ("Techno", "x")}, {k for k, _l, _i in edm_hub.STYLES})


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
        self.assertEqual(lbl, "Techno")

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
        """The shared guide layout, as on /comedy/ and /music/."""
        now = _dt.datetime.now(_EST) + _dt.timedelta(days=1)
        events = [{"name": "Infra Techno Resident Night", "venue": "The Phoenix Landing", "date": now.isoformat(), "_time": now,
                   "price": "Free", "category": "clubbing", "url": "https://phoenixlandingboston.com", "description": "Weekly underground techno in Central Square."},
                  dict(name="Icon Fridays", venue="Icon Nightclub", date=now.isoformat(), _time=now, category="clubbing", genre="electronic", url="https://example.com/icon")]
        extra = {}
        html = template.render_hub_page("edm", events, extra_files=extra)
        self.assertIn('class="comedy-hub ch-edm look"', html)
        self.assertIn("<h1>EDM, House &amp; Techno</h1>", html)
        for part in ('class="ch-page"', 'class="ch-sidebar"', 'id="ch-list"'):
            self.assertIn(part, html)
            self.assertIn(part, template.render_hub_page("comedy", [dict(events[0], category="comedy", name="Stand-Up")], extra_files={}))
        self.assertNotIn("dp-list", html)
        self.assertIn("Infra Techno Resident Night", html)
        self.assertNotIn("Icon Fridays", html)
        self.assertIn("shows.json", extra)
        self.assertIn('href="../edm/" class="active" aria-current="page">EDM</a>', html)
        self.assertIn('href="../dance-parties/"', html)
        self.assertIn("location.replace('../dance-parties/' + location.hash)", html)   # filtered links from when that page was here

    def test_server_exports_shows_json(self):
        import os
        with open(os.path.join(os.path.dirname(__file__), "..", "server.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"shows.json"', src)


if __name__ == "__main__":
    unittest.main()
