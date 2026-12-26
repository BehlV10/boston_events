"""One event, two titles: a resale site's wording, or two calendars' spelling of it (near_copies.py), and look-alikes that are two events."""
import os
import sys
import unittest
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
import near_copies as N  # noqa: E402
import template  # noqa: E402
from scrapers import EASTERN  # noqa: E402

DAY = datetime(2026, 12, 26, tzinfo=EASTERN)


def ev(name, venue, source, hour=20.0, price=None, url=None, **more):
    when = DAY + timedelta(hours=hour)
    host = "seatgeek.com" if "SeatGeek" in source else "example.com"
    slug = "".join(c for c in (name + source).lower() if c.isalnum())
    return {"name": name, "venue": venue, "_source_venue": source, "_time": when, "date": when.isoformat(), "category": "music",
            "url": url or f"https://{host}/{slug}/{int(hour * 60)}", "price": price, **more}


def titles(*events):
    return sorted(e["name"] for e in template._merge_duplicates(list(events), template.title_word_freq(events)))


class ResaleTests(unittest.TestCase):
    def test_mamma_mia_brunch_shows_once_from_the_seller(self):
        own = ev("Mamma Mia! ABBA Fabulous Brunch - Holiday Edition!", "Main Stage, City Winery Boston", "City Winery Boston", 12,
                 "From $36", image="https://x/abba.jpg")
        resale = ev("Mama Mia Sing~Along", "City Winery - Boston", "SeatGeek", 12)
        for order in ((own, resale), (resale, own)):
            out = template._merge_duplicates([dict(e) for e in order], {})
            self.assertEqual([(e["name"], e["price"], e.get("image"), e["url"]) for e in out], [(own["name"], "From $36", "https://x/abba.jpg", own["url"])])

    def test_the_act_inside_the_sellers_title(self):
        for theirs, ours in (("Costa (21+)", "New Year\u2019s Eve with Costa"), ("A V D R E Y (21+)", "New Years Eve w/ Avdrey"),
                             ("Pigeons Playing Ping Pong (18+)", "Pigeons Playing Ping Pong: NYE 2026 (21+)")):
            self.assertTrue(N.same_act(theirs, ours), theirs)

    def test_only_the_kind_of_night_in_common_is_two_events(self):
        for theirs, ours in (("Stand Up Showcase", "Detention: Standup Comedy Show"), ("Seabreeze Jazz Festival", "Unity Jazz Festival"),
                             ("Saturday Night", "Saturday Speakeasy Comedy Club"), ("Party Pupils", "Yacht House")):
            self.assertFalse(N.same_act(theirs, ours), theirs)

    def test_a_later_set_or_another_stage_stays(self):
        self.assertEqual(len(titles(ev("Quintet feat. Chris Potter", "Jazzcultural", "Smalls Jazz Club", 19.5), ev("Chris Potter Duo Night", "Jazzcultural", "SeatGeek", 21))), 2)
        stages = [ev("Aladdin Junior Matinee", "New World Stages - Stage 2", "Ticketmaster", 12), ev("The Aladdin Panto", "New World Stages - Stage 5", "SeatGeek", 12)]
        self.assertEqual(N.pairs(stages, lambda e: {"world"}, lambda e: None, lambda e: "SeatGeek" in e["_source_venue"], lambda e: 0), [])

    def test_one_night_never_hides_behind_a_pass(self):
        cards = [ev("PBR TWO DAY Package - Sat/Sun", "Madison Square Garden", "Ticketmaster", 19), ev("PBR: Unleash the Beast", "Madison Square Garden", "SeatGeek", 19)]
        words = lambda e: {"madison", "garden"}  # noqa: E731
        found = lambda cs: N.pairs(cs, words, lambda e: None, lambda e: "SeatGeek" in e["_source_venue"], lambda e: 0)  # noqa: E731
        self.assertEqual(found(cards), [])
        single = ev("PBR: Unleash the Beast", "Madison Square Garden", "Ticketmaster", 19.5)
        self.assertIs(found(cards + [single])[0][1], single)


class SameTitleTests(unittest.TestCase):
    def test_spelling_dates_and_occasions(self):
        for a, b in (("Bailamos Brunch (FREE ENTRY)", "Bailemos Brunch (FREE ENTRY)"),
                     ("Kids New Years Eve Party @ Partake NYC", "Kids NYE Party @ Partake NYC"),
                     ("R&B Saturdays (The Sexiest R&B Party in Queens )", "RnB Saturdays (The Sexiest R&B Party in Queens )"),
                     ("arcana skyline series // 1.08.26", "The Highlight Room Rooftop Party: Arcana Skyline Series \u2014 Jan 8th"),
                     ("CHAMPAGNE DREAMS NEW YEAR\u2019S EVE BALL \u2728", "CHAMPAGNE DREAMS \u201cTHE NYE BALL\u201d"),
                     ("Levels 'N' Stuff [Golden Era EDM Rave]", "LEVELS 'N' STUFF"), ("@", "@"),
                     ("DIONYSUS NYE: CAPITALE", "Capitale NYE 27 NYC"),
                     ("T\u00d6RSO, Warboy, 100% Happiness, Get A Gun", "T\u00f8rs\u00f8, Warboy, 100% Happiness, Get a Gun, Dog Breath")):
            self.assertTrue(N.near_identical(a, b), (a, b))
            self.assertTrue(N.near_identical(b, a), (b, a))

    def test_look_alikes_that_are_two_events(self):
        for a, b in (("El Rey de la Bachata Bottomless Brunch", "Verano en Enero Bottomless Brunch"),
                     ("Adult Beginner\u2019s Dungeons & Dragons", "BIPOC Dungeons & Dragons"),
                     ("Fridays at Jouvay", "Saturdays @ Jouvay"), ("Figure Drawing Round 3", "Figure Drawing Round 5"),
                     ("Speed Dating in NYC: Ages 20s & 30s", "Speed Dating with Icebreakers: Ages 40s & 50s"),
                     ("Men's Squash vs Cornell", "Women's Squash vs Cornell"), ("Sunday Jazz Brunch", "Sunday Drag Brunch"),
                     ("The Loft at The Virgin Hotel NYE27", "Virgin Hotel NYE 27"),
                     ("20s & 30s Speed Dating @ Pianos", "Speed Dating for NYC Singles 20s/30s / Men Sold Out"),
                     ("Speed Dating (35 to 50) @ Bourbon Street", "Rooftop Speed Dating @ Bourbon Street | 5 Spots Left I (Ages 35 to 50)"),
                     ("New Year\u2019s Eve at Off the Rails", "Boots & Bubbly - Country New Year's Eve at Off the Rails"),
                     ("New Year's Eve 2027 Annual Bar Crawl", "New Year's Eve at West End Johnnie's"),
                     ("BiG Room Saturdays (The Sexiest Caribbean Dance Party)", "RnB Saturdays (The Sexiest R&B Party in Queens )")):
            self.assertFalse(N.near_identical(a, b, {"jouvay", "virgin", "west", "end", "johnnies", "pianos", "bourbon", "off", "rails"}), (a, b))

    def test_one_calendar_listing_an_event_twice(self):
        """A guide, Posh or Meetup has one night from two organizers; a venue's own calendar can hold two classes at once."""
        found = lambda a, b, venue, source: bool(N.pairs(  # noqa: E731
            [ev(a, venue, source, 19), ev(b, venue, source, 19)], lambda e: set(venue.lower().split()), lambda e: None, lambda e: False, lambda e: 0))
        for a, b, venue, source in (
                ("PBR: Unleash the Beast - Boston, MA", "Ram PBR Boston (PBR Unleash The Beast)", "TD Garden", "The Boston Calendar"),
                ("Holiday Jazz \u2013 Mike Mele & Joe McMahon Duo", "MONDAY dinner JAZZ \u2013 Mike Mele & Joe McMahon DUO", "Lou's", "Harvard Square (HSBA)"),
                ("SUPREME ISLAND - MTP EVENTS", "Supreme Island(Elite Affairs)", "Hava Boston", "Posh Boston"),
                ("No Cover Karaoke", "No Cover Karaoke w/ Miss Jade Rock", "Dani's Queer Bar", "Dani's Queer Bar"),
                ("\U0001F451\U0001F384SUPREME\U0001F385\U0001F3FFISLAND\U0001F384\U0001F451 @ HAVA - FR\U0001F976ST FGXzotix", "Supreme Island(Elite Affairs)", "Hava Nightclub", "Posh Boston"),
                ("Karaoke All Night", "Karaoke Saturday Night", "Seventh Heaven", "Seventh Heaven"),
                ("Karaoke All Night", "Karaoke Christmas Afterparty", "Seventh Heaven", "Seventh Heaven")):
            self.assertTrue(found(a, b, venue, source), (a, b))
            self.assertTrue(found(b, a, venue, source), (b, a))
        for a, b, venue, source in (
                ("Boston University Men's Swimming & Diving vs Colgate", "Boston University Men's Swimming & Diving vs Fairfield", "FitRec", "BU Terriers Athletics"),
                ("Affordable Spanish Classes in Boston (online courses)", "Register: Affordable Russian Classes in Boston (online courses)", "Boston Area Spanish Exchange", "Downtown Boston BID"),
                ("Trivia", "Trivia Night: Movies Edition Upstairs", "Some Club", "Some Club (own calendar)"),
                ("Argentine Tango Beginner Class", "Argentine Tango Intermediate Class", "Dance Fever Studios", "DanceUS"),
                ("Intro to Lindy Hop: Beginner Class at Midtown Swings", "Midtown Swings \u2013 Weekly Swing Dance Party", "Danznik Studios", "NYC Swings"),
                ("Speed Dating at Planted Cafe: Cougars & Cubs", "Speed Dating at Planted Cafe: Gamers and Geeks", "Smith Hall", "Lo"),
                ("City Lights: The Elie and Sarah Hirschfeld Collection", "Art of the Street: Selections from the Elie and Sarah Hirschfeld Collection", "The Historical", "Lincoln Square BID"),
                ("Off-Site: New Year's Eve @ Brooklyn Roots Collective", "New Year's Eve At Cafe Erzulie", "Cafe Erzulie", "Cafe Erzulie (own calendar)"),
                ("3 Mile Run Starting From Davis Square", "5-6 Mile Run Starting From Davis Square", "Seven Hills Park", "Meetup Boston (by topic)"),
                ("Craft Workshop: Longarm Studio Time - Sew by the Hour", "Craft Workshop: Sew by the Hour Studio Time", "Gather Here", "Gather Here")):
            self.assertFalse(found(a, b, venue, source), (a, b))

    def test_a_free_and_a_paid_listing_both_stay(self):
        a, b = ({**ev(n, "M\u00e9moire", src, 22), "price": p} for n, src, p in (("THE FINAL LAP @ M\u00c9MOIRE - FR\u2744\ufe0fST FGXzotix", "Eventbrite", "Free"),
                                                                          ("The Final Lap - Monaco F1 themed New Year's Eve", "Resident Advisor", "$45")))
        words = lambda e: {"memoire"}  # noqa: E731
        self.assertFalse(N.pairs([a, b], words, lambda e: None, lambda e: False, lambda e: 0))
        self.assertTrue(N.pairs([a, {**b, "price": ""}], words, lambda e: None, lambda e: False, lambda e: 0))

    def test_one_headline_with_different_asides(self):
        self.assertTrue(N.same_headline("THE FINAL LAP @ M\u00c9MOIRE - FR\u2744\ufe0fST FGXzotix", "The Final Lap - Monaco F1 themed New Year's Eve", {"memoire"}))
        self.assertFalse(N.same_headline("Craft Workshop: Crochet Basics", "Craft Workshop: Quilting Basics"))
        self.assertFalse(N.same_headline("Live Music - The Blue Band", "Live Music - The Red Band"))

    def test_two_meetup_groups_half_an_hour_apart_stay(self):
        field = "Fallon Sports Park"
        a, b = ev("Sunday Morning Soccer", field, "Meetup group: east", 7.5), ev("Sunday Morning Soccer Game", field, "Meetup group: dublin", 8)
        found = lambda x, y: N.pairs([x, y], lambda e: {"fallon"}, lambda e: None, lambda e: False, lambda e: 0)  # noqa: E731
        self.assertEqual(found(a, b), [])
        self.assertEqual(len(found(a, dict(b, _time=a["_time"]))), 1)

    def test_rooms(self):
        room = lambda a, b: N.same_room({"venue": a}, {"venue": b}, lambda e: None)  # noqa: E731
        for a, b in (("The Grand Boston", "The Grand - Boston"), ("Nisi", "Nisi Estiatorio (Queens, NY)"),
                     ("New York Philharmonic (David Geffen Hall)", "David Geffen Hall (New York, NY)")):
            self.assertTrue(room(a, b), (a, b))
        for a, b in (("The Stand", "The Stand West"), ("Q.E.D. Astoria", "Blend Astoria"), ("Suite", "Suite 36 Astoria"),
                     ("Arlo SoHo", "Arlo Hotel Midtown"), ("Cloud 9 Yacht", "Cloud 9 IV Yacht"), ("M Social Hotel", "NOLA SOCIAL"),
                     ("Black Forest \u2014 Smith Street", "Black Forest \u2014 Fulton Street"),
                     ("American Flatbread Brighton", "American Flatbread Worcester")):
            self.assertFalse(room(a, b), (a, b))
        far = {"Other Half A": {"lat": 40.67, "lng": -73.99}, "Other Half B": {"lat": 40.72, "lng": -73.96}}
        self.assertFalse(N.same_room({"venue": "Other Half A"}, {"venue": "Other Half B"}, lambda e: far[e["venue"]], 1.0))

    def test_the_kept_listing_takes_what_only_the_other_had(self):
        a = ev("Lantern Lullabies Workshop Series", "Zinnia Parlor", "Zinnia Parlor", 20)
        b = ev("Lantern Lullabyes Workshop Series", "Zinnia Parlor", "Some Promoter", 20, "$15", description="Bring a lantern.")
        out = [c for c in N.merge([a, b], lambda e: {"zinnia"}, lambda e: None, lambda e: False, N.own_listing,
                                  lambda e: {"venue": e["_source_venue"], "url": e["url"]})]
        self.assertEqual([(c["_source_venue"], c["price"], c["description"]) for c in out], [("Zinnia Parlor", "$15", "Bring a lantern.")])
        self.assertEqual([x["url"] for x in out[0]["_alt_sources"]], [b["url"]])


if __name__ == "__main__":
    unittest.main()
