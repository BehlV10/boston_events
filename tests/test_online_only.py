"""Online-only events stay off the site: cases from the 2026-12-21 audit of every listing."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from online_only import drop_online_only, online_only, online_only_page  # noqa: E402


def ev(name, venue="", description="", **more):
    return {"name": name, "venue": venue, "description": description, **more}


ONLINE = [
    ev("Drawing from a Distance", "Noguchi Museum"),
    ev("*Virtual* Rose's Book Club", "San Jose Public Library"),
    ev("Mindfulness Meditation (Online)", "Palo Alto Public Library"),
    ev("Morning Prayer (Zoom)", "Grace Cathedral"),
    ev("Online Beginner ELL Class", "Somerville Public Library"),
    ev("The Cornwall Writers' Circle", "Online Zoom Event (See Description Box, for, New York, ny)"),
    ev("NY Shamanic Open Circle", "Zoom (4 Great Jones, New York, NY)"),
    ev("South Bay Singles Mixer", "Bay Area Online Events"),
    ev("INTRO TO ASL", "Virtual Event with The People's Forum"),
    ev("Job Club", "Ethical Culture Society", "This event will be held via Zoom. Please email the host for the Zoom link."),
    ev("Night Owls Storytime", "Milton Public Library", "Miss Sara will offer this storytime live on Zoom."),
    ev("Le palais", "Le French Book Club", "Online French Book Club: Le Palais. Read French literature."),
    # 2026-12-28 audit: online, under a real place's name or address
    ev("Food Forest Coalition Meeting", "NYC Park (Virtual/Online Events)"),
    ev("Ready to Settle Down?", "4 2nd Street, Jersey City", "Zoom Speed Dating for Jersey City Locals. Speed dating from home."),
    ev("Long-Term Love", "223 Montgomery Street", "Meet singles nearby. Event Details Format: Virtual on Zoom. Location: From home"),
    ev("Belmont Story Swap", "Town Hall", "Go to our site for how to join the Story Swap on Zoom."),
    ev("Planning Board Meeting", "Somerville City Hall", "This meeting will be conducted via remote participation."),
    ev("King Lear Discussion", "Polonsky Shakespeare Center", "All sessions will be held via Zoom."),
]
IN_PERSON = [
    ev("JCW Writing Prompts (In-Person & Online)", "157B"),
    ev("Boudreau Branch Book Group (Boudreau/Virtual)", "Cambridge Public Library"),
    ev("Midnight Mass (In-person and Livestream)", "Grace Cathedral"),
    ev("Artificial (Livestream Q&A)", "Alamo Drafthouse Seaport"),
    ev("Best Practices for Teaching Artistry in Online and International Contexts", "Jordan Hall"),
    ev("Virtual Reality Arcade Night", "Wonderville"),
    ev("Crashed", "Scott's House & Zoom (College Ave, Berkeley, CA)"),
    ev("ESL Conversation Club", "93rd St & 34th Ave or Zoom, Queens"),
    ev("Alumni Panel", "NEC (SB 311 and Virtual)"),
    ev("Healing Meditation", "79 Franklin St", "We are at 79 Franklin St. Also via Zoom: zoom.us/j/1"),
    ev("Tuesday Yoga", "Unity Palo Alto", "Location: in person at Unity Palo Alto or on Zoom"),
    ev("Noon Zazen", "Kannon Do", "*NOTE: This event does not occur online.*"),
    ev("Tech singing", "Planet Rose", "Bring your songs that are hard to sing over Zoom, like duets."),
    ev("Author Talk", "City Lights", "This event will also be broadcast live on zoom."),
    ev("Intro to Birding", "Central Park", "Click here to register online Event Registration is closed."),
    ev("NYE Party", "Bar", "Buy tickets online. Register online for a discount."),
]


class OnlineOnlyTests(unittest.TestCase):
    def test_online_listings(self):
        for e in ONLINE:
            self.assertTrue(online_only(e), e)

    def test_events_with_a_room_stay(self):
        for e in IN_PERSON:
            self.assertEqual(online_only(e), "", e)

    def test_page_text(self):
        page = "<html><nav>Virtual events</nav><main><h1>{}</h1><p>{}</p></main></html>"
        self.assertTrue(online_only_page(page.format("Morning Meditation", "Register here: <a>Meeting Registration - Zoom</a>")))
        self.assertTrue(online_only_page(page.format("Drawing", "Registrants will be sent a link to participate through Zoom.")))
        self.assertEqual(online_only_page(page.format("Gallery Kit", "Make art in the galleries.")), "")
        self.assertEqual(online_only_page(page.format("Book Group", "In person at the library. This class is held on Zoom too.")), "")

    def test_page_wording_from_the_december_28_audit(self):
        page = "<main><h1>{}</h1><p>{}</p></main>"
        for text in ("Led by Siewli Stark. Register: Meeting Registration – Zoom", "When January 28 Where Online - Zoom",
                     "Join the DCC virtually for our space.", "Virtual Trainings: the first Thursday of the month.",
                     "Join us for a virtual panel discussion on Monday."):
            self.assertTrue(online_only_page(page.format("Event", text)), text)

    def test_other_events_on_the_page_do_not_count(self):
        about = "Watch birds among the monuments with an expert guide. Meet at the main gate at 8am and bring binoculars. " * 3
        for more in ("Event Navigation « Pathways Virtual Open House", "Previous Previous January 10 Free Online Member Event",
                     "Related Events Virtual Event: Haunted Stroll"):
            self.assertEqual(online_only_page(f"<main><h1>Birding</h1><p>{about}</p><p>{more}</p></main>"), "", more)

    def test_an_event_soon_is_read_again(self):
        pages = {"page": "<main>Screening at the center.</main>"}
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "pages.json")

            def run(days, at):
                day = time.strftime("%Y-%m-%d", time.gmtime(at + days * 86400))
                rs = [{"venue": "Center", "url": "https://c.org", "events": [ev("Film Screening", "Center", url="https://c.org/film", date=day)]}]
                with mock.patch("online_only.time.time", return_value=at):
                    return drop_online_only(rs, lambda url: pages["page"], cache)

            now = time.time()
            self.assertEqual(run(4, now), 0)
            pages["page"] = "<main>Location: online</main>"
            self.assertEqual(run(3, now + 86400), 0)  # not soon yet: the first answer stands
            self.assertEqual(run(1, now + 3 * 86400), 1)

    def test_answers_from_older_rules_are_asked_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "pages.json")
            url = "https://c.org/talk"
            with open(cache, "w", encoding="utf-8") as f:
                json.dump({url: {"ts": time.time(), "why": ""}}, f)
            day = time.strftime("%Y-%m-%d", time.gmtime(time.time() + 20 * 86400))
            rs = [{"venue": "Center", "url": "https://c.org", "events": [ev("Book Talk", "Center", url=url, date=day)]}]
            self.assertEqual(drop_online_only(rs, lambda u: "<main>Where Online - Zoom</main>", cache), 1)

    def test_luma_online_events_are_not_put_at_the_organizer(self):
        from datetime import datetime, timedelta, timezone

        from scrapers import _luma_entry_to_event
        now = datetime.now(timezone.utc)
        entry = {"event": {"name": "Support Group", "url": "x", "start_at": (now + timedelta(days=2)).isoformat(), "location_type": "zoom"},
                 "calendar": {"name": "Brooklyn Community Pride Center"}}
        self.assertIsNone(_luma_entry_to_event(entry, now))
        entry["event"]["location_type"] = "offline"
        self.assertIsNotNone(_luma_entry_to_event(entry, now))

    def test_structured_data(self):
        online = '<script>{"startDate": "x", "startDate": "x", "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode"}</script>'
        self.assertTrue(online_only_page(online))
        self.assertEqual(online_only_page(online + '"OfflineEventAttendanceMode"'), "")
        self.assertEqual(online_only_page(online + '"MixedEventAttendanceMode"'), "")

    def test_page_confirmed_by_hand(self):
        url = "https://www.lincolnsquarebid.org/event/morning-meditation-5/"
        self.assertTrue(online_only(ev("Morning Meditation", "Lincoln Square BID", url=url)))
        self.assertEqual(online_only(ev("Morning Meditation", "Lincoln Square BID", url=url.replace("-5", "-6"))), "")

    def test_pages_confirmed_on_december_30(self):
        for url in ("https://tfana.org/events/king-lear-discussion-group-with-tanya-pollard-2027-01-28-700-pm",
                    "https://njpac.org/event/a-roof-over-every-head/#register",
                    "https://intrepidmuseum.org/inspiration-academy-new-year-kick"):
            self.assertTrue(online_only(ev("Event", "Venue", url=url)), url)

    def test_series_confirmed_by_hand(self):
        base = "https://www.lgbtbrooklyn.org/event-details/"
        for n in (8, 9):
            url = f"{base}gender-affirming-surgery-support-letters-counseling-4-appointments-available-{n}"
            self.assertTrue(online_only(ev("Support Letters & Counseling", "Brooklyn Community Pride Center", url=url)))
        self.assertEqual(online_only(ev("TGNC Basketball", "Brooklyn Community Pride Center", url=base + "tgnc-basketball-7")), "")

    def test_pages_are_read_once_and_a_refusal_ends_that_site(self):
        asked = []

        def fetch(url):
            asked.append(url)
            if "shut.org" in url:
                raise OSError("403")
            return "<main>This class is held on Zoom.</main>"

        def results():
            return [{"venue": "BID", "url": "https://bid.org/events", "events": [
                ev("Chair Yoga", "Atrium", url="https://bid.org/yoga", date="2027-01-01"),
                ev("Holiday Market", "Plaza", url="https://bid.org/market", date="2027-01-01"),
                ev("Talk A", "Hall", url="https://shut.org/a", date="2027-01-01"),
                ev("Talk B", "Hall", url="https://shut.org/b", date="2027-01-02")]}]

        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, "pages.json")
            for _ in range(2):
                rs = results()
                self.assertEqual(drop_online_only(rs, fetch, cache), 1)
                self.assertEqual([e["name"] for e in rs[0]["events"]], ["Holiday Market", "Talk A", "Talk B"])
        self.assertEqual(asked.count("https://bid.org/yoga"), 1)
        self.assertNotIn("https://shut.org/b", asked)


if __name__ == "__main__":
    unittest.main()
