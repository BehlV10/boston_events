"""Second daily-listing pass (port of nyc_events#264): Santa visits, vendor classes, tour-operator
trips, gallery shows listed every day, webinars and charter/open-call ads."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scrapers as S  # noqa: E402
import template as T  # noqa: E402


def _iso(days=1, hour=20):
    when = (datetime.now(S.EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return when.astimezone(timezone.utc).isoformat()


def _group(venues):
    dated, tba, _ = T.group_by_date(venues)
    return [e for _d, evs in dated for e in evs], tba


def _feed(src, rows, url="https://www.thebostoncalendar.com/events"):
    return {"venue": src, "url": url, "events": [
        {"name": n, "venue": v, "date": _iso(days=d), "category": c, "url": f"{url}/{i}"}
        for i, (n, v, c, d) in enumerate(rows)]}


class SantaVisits(unittest.TestCase):
    def test_visits_go_to_family(self):
        for name in ("Breakfast with Santa on the Charles", "Brunch with Santa at High Street Place!",
                     "Santa Brunch at Legal Sea Foods Hingham", "Selfies with Strolling Santa",
                     "Dog-Friendly Pictures with Santa", "Santa Claus Meet & Greet", "Sweets & Santa!",
                     "Post 1917 Steakhouse in Lexington Hosts Breakfast with Santa"):
            self.assertTrue(S.is_santa_visit(name), name)
            self.assertEqual(T._effective_category({"name": name, "category": "food"}), "family", name)

    def test_runs_crawls_tournaments_and_parties_stay(self):
        for name in ("2026 Santa Speedo Run", "4th annual Santa Crawl", "Mass Parties Presents: Naughty Santa",
                     "Kickin' It With Santa Kickball Tournament", "Horny for Santa",
                     "Pawliday christmas party! Get Pet Photos with Santa and the Grinch",
                     "Massive Holiday Market: 100+ Vendors, Two Beer Gardens, Santa Story-Time",
                     "SantaCon Fenway All Access: Boston's Biggest Holiday Bar Crawl"):
            self.assertFalse(S.is_santa_visit(name), name)


class PaidClasses(unittest.TestCase):
    def test_vendor_classes_and_info_sessions(self):
        for name in ("Shaking It Up For The Holidays Cocktail Class", "PAGU: Sushi & Hand-Roll Class",
                     "Disney Christmas Cake Class", "Pottery Workshop | Nightlight | Wheel Throwing Experience",
                     "Information Session for Adult English Learners", "Galante Engineering Business Certificate | Info Session"):
            self.assertTrue(S.is_paid_class(name), name)
            self.assertEqual(T._effective_category({"name": name, "category": "food"}), "services", name)

    def test_one_off_workshops_stay(self):
        for name in ("Holiday Wreath Making Workshop", "Pottery Sale & Open Studio", "Cocktail Party at the Lenox"):
            self.assertFalse(S.is_paid_class(name), name)


class Trips(unittest.TestCase):
    def test_tour_operator_trips_drop(self):
        cards, _ = _group([_feed("The Boston Calendar", [
            ("Christmas at Castle Hill on the Crane Estate: Day Trip from Boston", "Crane Estate", "other", 2),
            ("Holiday Lights Trip From Boston: Night Lights at New England Botanic Garden", "NEBG", "outdoors", 3),
            ("Mr. EyesLee's Playground Presents: Field Trip", "Middle East - Zuzu", "music", 2)])])
        self.assertEqual([c["name"] for c in cards], ["Mr. EyesLee's Playground Presents: Field Trip"])

    def test_group_trips_stay(self):
        self.assertFalse(S.is_commercial_trip("Ski Day Trip from Boston to Wachusett", "Meetup Boston (by topic)"))
        self.assertFalse(S.is_commercial_trip("Day trip from Boston to Salem", "Partiful Boston"))

    def test_trip_shows_on_the_day_it_leaves(self):
        feed = {"venue": "Meetup Boston (by topic)", "url": "https://www.meetup.com/x/", "events": [{
            "name": "Ski Weekend Trip to Stowe", "venue": "Stowe", "date": _iso(days=2, hour=8),
            "end": _iso(days=4, hour=18), "category": "outdoors", "url": "https://www.meetup.com/x/events/1/"}]}
        cards, _ = _group([feed])
        self.assertEqual(len(cards), 1)


class GalleryRuns(unittest.TestCase):
    def test_daily_listed_show_is_one_on_view_entry(self):
        rows = [("The Art of Everyday Things: Student Exhibit", "Boston Public Library (Hyde Park)", "art", d) for d in range(1, 6)]
        rows.append(("Exhibition Tour: On Location: Drawing the Outdoors", "Harvard Art Museums", "art", 2))
        cards, tba = _group([_feed("Boston Public Library", rows)])
        self.assertEqual([c["name"] for c in cards], ["Exhibition Tour: On Location: Drawing the Outdoors"])
        on_view = [e for e in tba if e.get("_exhibition")]
        self.assertEqual([e["name"] for e in on_view], ["The Art of Everyday Things: Student Exhibit"])

    def test_dated_gallery_events_stay(self):
        for name in ("90 YEARS Exhibition Tour", '"Feeling Right" Exhibition Opening and Performance',
                     "Water Lines: Architecture at the Edge Exhibition Opens",
                     "Boston University Men's Ice Hockey vs McGill - Exhibition",
                     "Art + Science: Exhibition Preparation"):
            self.assertFalse(S.is_gallery_run(name), name)
        self.assertFalse(S.is_gallery_run("Places Known and Remembered: An Art Exhibition", "Meetup Boston (by topic)"))


class WebinarsAndAds(unittest.TestCase):
    def test_webinars_and_livestreams_drop(self):
        cards, _ = _group([_feed("Eventbrite Boston", [
            ("HBR Press Webinar: The Scientific Mindset", "Eventbrite Boston", "other", 2),
            ("Film History Livestream", "Eventbrite Boston", "film", 2),
            ("Sparkle When You Speak (In Person + Livestream)", "Cambridge Police Department", "community", 2)])])
        self.assertEqual([c["name"] for c in cards], ["Sparkle When You Speak (In Person + Livestream)"])

    def test_charter_rental_and_open_call_ads(self):
        for name in ("Private Charter on Boston Harbor", "Boat & Yacht Rentals", "Open Call for Artists: Winter Show",
                     "Vendor Application - Spring Market"):
            self.assertTrue(S.is_service_ad(name), name)
        self.assertFalse(S.is_service_ad("Open Mic Night"))


if __name__ == "__main__":
    unittest.main()
