"""Online-only events stay off the site: cases from the 2026-12-21 audit of every listing."""
import os
import sys
import tempfile
import unittest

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

    def test_structured_data(self):
        online = '<script>{"startDate": "x", "startDate": "x", "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode"}</script>'
        self.assertTrue(online_only_page(online))
        self.assertEqual(online_only_page(online + '"OfflineEventAttendanceMode"'), "")
        self.assertEqual(online_only_page(online + '"MixedEventAttendanceMode"'), "")

    def test_page_confirmed_by_hand(self):
        url = "https://www.lincolnsquarebid.org/event/morning-meditation-5/"
        self.assertTrue(online_only(ev("Morning Meditation", "Lincoln Square BID", url=url)))
        self.assertEqual(online_only(ev("Morning Meditation", "Lincoln Square BID", url=url.replace("-5", "-6"))), "")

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
