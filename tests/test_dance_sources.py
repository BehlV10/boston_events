"""Dance-party sources: 19hz Massachusetts, Scorpion Bar's own page, RA's age, sound and promoter."""
import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import dance_sources as D
import scrapers as S
import template
from scrapers import EASTERN
from venues_geo import resolve_event_geo

NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)


def _tr(when, title, href, place, tags="", price="", org="", links="", day="2026/12/26"):
    return (f'<tr><td>{when}</td><td><a href="{href}">{title}</a> @ {place}</td><td>{tags}</td><td>{price}</td>'
            f'<td>{org}</td><td>{links}</td><td><div class="shrink">{day}</div></td></tr>')


def _rows(*trs):
    return D.parse_19hz(f"<table><tr><th>Date/Time</th></tr>{''.join(trs)}</table>", now=NOW)


class NineteenHz(unittest.TestCase):
    def test_row(self):
        [e] = _rows(_tr("Sat: Jan 9<br />(9pm-2am)", "Heat 7 Year Anniversary", "https://posh.vip/e/heat-7?a=x&t=y",
                        "Bijou (Boston)", "house, techno", "$15+ | 21+", "Heat Records", day="2027/01/09"))
        self.assertEqual(e["date"], "2027-01-10T02:00:00+00:00")
        self.assertEqual(e["end"], "2027-01-10T07:00:00+00:00")
        self.assertEqual((e["name"], e["venue"], e["price"], e["age"], e["promoter"], e["music_tags"], e["category"]),
                         ("Heat 7 Year Anniversary", "Bijou Nightclub", "$15+", "21+", "Heat Records", ["house", "techno"], "clubbing"))
        self.assertEqual(e["url"], "https://posh.vip/e/heat-7")

    def test_open_cells_as_19hz_writes_them(self):
        rows = [_tr("Sat: Dec 26 (10pm-2am)", n, f"https://ra.co/events/{i}", "Memoire (Boston)", "house", "$20 | 21+", "Crew") for i, n in enumerate(("One", "Two"))]
        got = _rows(*(re.sub("</t[dr]>", "", r) for r in rows))
        self.assertEqual([(e["name"], e["venue"], e["price"], e["promoter"]) for e in got],
                         [("One", "Mémoire Boston", "$20", "Crew"), ("Two", "Mémoire Boston", "$20", "Crew")])

    def test_only_the_boston_area_and_only_nights_out(self):
        self.assertEqual(_rows(
            _tr("Sat: Dec 26 (9pm)", "Santo Perreo", "https://tixr.com/e/1", "Worcester Palladium (Worcester)"),
            _tr("Sat: Dec 26 (9pm-2am)", "NYE", "https://x.com/e", "Empire (Houston)"),
            _tr("Sat: Dec 26 (11am)", "Rock &amp; Roll Playhouse For Kids", "https://axs.com/e", "Paradise Rock Club (Boston)"),
            _tr("Thu: Dec 31 (9am-2am)", "New Years Eve", "https://dice.fm/event/a", "Royale (Boston)", day="2026/12/31"),
            _tr("Thu: Jan 14-Sun: Jan 17 (Fri 11am-Sun 1pm)", "Weekender", "https://e.co/a", "Hotel (Boston)", day="2027/01/14"),
        ), [])

    def test_links_go_to_the_ticket_page(self):
        aff = "https://ticketmaster.evyy.net/c/253158/264167/4272?u=https%3A%2F%2Fwww.ticketmaster.com%2Fevent%2F0100%3Fx%3D1"
        fb = '<a href="https://www.facebook.com/events/1/">Facebook Page</a>'
        [e] = _rows(_tr("Sat: Dec 26 (10pm)", "Costa", aff, "Memoire (Boston)", links=fb))
        self.assertEqual(e["url"], "https://www.ticketmaster.com/event/0100")
        # an affiliate link that names no page is no use: the listing keeps the event's own page
        [e] = _rows(_tr("Sat: Dec 26 (10pm)", "Costa", "https://ticketmaster.evyy.net/c/1/2/3", "Memoire (Boston)", links=fb))
        self.assertEqual(e["url"], "https://www.facebook.com/events/1/")

    def test_prices(self):
        for text, want in (("$15-20 | 21+", ("$15–20", "21+")), ("free | 21+", ("Free", "21+")), ("$10 | 19+", ("$10", "19+")),
                           ("free w/rsvp / $25 | 21+", ("Up to $25", "21+")), ("$28 b4 11 / $22-34", ("$22–34", None)),
                           ("$23-2,528.75 | 21+", ("$23–2529", "21+")), ("All ages", (None, "All ages")), ("", (None, None))):
            self.assertEqual(D.parse_price(text), want, text)

    def test_unlisted_rooms(self):
        a, b = _rows(_tr("Sat: Dec 26 (6:30pm-11pm)", "Winter Rave", "https://ra.co/events/1", "TBA - Warehouse Xi (Somerville)"),
                     _tr("Sat: Dec 26 (11pm-4am)", "Sojourn", "https://ra.co/events/2", "TBA (Boston)"))
        self.assertEqual((a["venue"], b["venue"]), ("Warehouse Xi", "Location TBA"))

    def test_an_empty_page_keeps_the_last_list(self):
        r = mock.Mock(text="<html></html>", encoding="utf-8")
        with mock.patch.object(S, "_SESSION") as session, self.assertRaisesRegex(RuntimeError, "19hz"):
            session.get.return_value = r
            D.scrape_19hz("https://19hz.info/x", "ua")

    def test_on_and_ranked_below_every_other_source(self):
        self.assertIn(D.LEADS_SOURCE, [v["name"] for v in S._ALL_VENUES])
        self.assertLess(template._source_priority(D.LEADS_SOURCE), template._source_priority("SeatGeek"))


def _night(name, venue, hour=22, minute=0, days=4, **kw):
    t = (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return {"name": name, "venue": venue, "date": t.astimezone(timezone.utc).isoformat(), "category": "clubbing",
            "price": None, **{"url": f"https://example.com/{abs(hash((name, venue)))}", **kw}}


def _shown(ours, leads, source="Royale Boston"):
    dated, _tba, _on = template.group_by_date([
        {"venue": source, "url": "https://r.co", "events": ours},
        {"venue": D.LEADS_SOURCE, "url": "https://19hz.info/", "events": leads}])
    return [e for _d, evs in dated for e in evs]


class Folding(unittest.TestCase):
    def test_a_mistyped_time_is_still_the_same_night(self):
        t = datetime(2026, 12, 31, 21, tzinfo=EASTERN)
        mk = lambda name, venue, when, src: {"name": name, "venue": venue, "_time": when, "date": when.isoformat(), "category": "clubbing",
                                             "_source_venue": src, "url": f"https://e.co/{src[:3]}"}
        ours = mk("Mourning Night NYE - Y2K27", "Middle East - Downstairs", t, "Middle East")
        got = template.fold_leads([ours, mk("Mourning Night - Y2k27 - New Year's Eve!", "Middle East", t.replace(hour=11), D.LEADS_SOURCE)])
        self.assertEqual(got, [ours])

    def test_same_room_same_night_is_one_listing_with_19hz_details(self):
        [e] = _shown([_night("New Year's Eve 2027 with HIZZY & DJRM", "Royale", 21)],
                     [_night("Royale", "Royale", 21, age="21+", music_tags=["house"], promoter="Joonbug", price="$23")])
        self.assertEqual(e["name"], "New Year's Eve 2027 with HIZZY & DJRM")
        self.assertEqual((e["age"], e["music_tags"], e["promoter"], e["price"]), ("21+", ["house"], "Joonbug", "$23"))

    def test_a_night_nothing_else_has_stays(self):
        names = {e["name"] for e in _shown([_night("Barely Alive", "Royale")], [_night("Sirocco Sessions", "Caveau")])}
        self.assertEqual(names, {"Barely Alive", "Sirocco Sessions"})

    def test_a_wrong_date_for_a_page_we_have_goes(self):
        """19hz had Sirocco Sessions on Jan 22 and Arcane's Redux on Jan 16; their own pages say Mar 26 and Feb 12."""
        for page, source in (("https://posh.vip/e/sirocco-sessions-1", "Posh Boston"), ("https://ra.co/events/2574977", "Resident Advisor Boston")):
            real, wrong = _night("Sirocco Sessions", "Caveau", days=30, url=page), _night("Sirocco Sessions", "Caveau", days=9, url=page)
            with self.subTest(page):
                self.assertEqual([e["date"] for e in _shown([dict(real)], [dict(wrong)], source)], [real["date"]])
                self.assertEqual(len(_shown([dict(real)], [dict(wrong, url=page + "0")], source)), 2)   # another page is another night

    def test_two_unlisted_parties_stay_two(self):
        ours = [_night("Infra & Fender Bender present: Temudo, PHIL TY", "Location TBA")]
        names = {e["name"] for e in _shown(ours, [_night("Temudo & Profiler", "Location TBA"), _night("Sojourn", "Location TBA", 23)],
                                           "Resident Advisor Boston")}
        self.assertEqual(names, {ours[0]["name"], "Sojourn"})

    def test_another_room_or_an_earlier_show_is_another_night_out(self):
        ours = [_night("DUUNES, The Broken View", "Middle East - Upstairs", 19), _night("Friday Night Vibes", "The Phoenix Landing")]
        self.assertEqual(len(_shown(ours, [_night("Xmortis Future Past", "Middle East Downstairs", 21)], "Middle East Cambridge")), 3)

    def test_19hz_is_never_shown_as_a_place_to_buy(self):
        [e] = _shown([_night("James Hype", "Royale")], [_night("James Hype", "Royale", age="21+")])
        self.assertEqual(e["age"], "21+")
        self.assertFalse(e.get("_alt_sources"))


SCORPION = '''<div role="list"><div role="listitem" class="w-dyn-item">
<a href="https://posh.vip/f/1046f3">BUY TICKETS</a><a href="https://speakeasygo.com/Scorpion-Boston/LaFlamme?eid=1">VIP RESERVATION</a>
<img alt="LaFlamme" src="x.jpg"><p><time>December 26, 2026 10:00 PM</time></p><p>LaFlamme</p></div>
<div role="listitem" class="w-dyn-item"><a href="https://speakeasygo.com/x">VIP RESERVATION</a>
<img alt="" src="y.jpg"><p><time>December 31, 2026 9:00 PM</time></p><p>New Year's Eve w/ Carlucci</p></div>
<div role="listitem"><a href="/faq">FAQ</a></div></div>'''


class Scorpion(unittest.TestCase):
    def test_own_events_page(self):
        a, b = D.parse_scorpion(SCORPION, "https://www.scorpionboston.com/events", now=NOW)
        self.assertEqual((a["name"], a["date"], a["url"]), ("LaFlamme", "2026-12-27T03:00:00+00:00", "https://posh.vip/f/1046f3"))
        self.assertEqual((b["name"], b["url"]), ("New Year's Eve w/ Carlucci", "https://www.scorpionboston.com/events"))
        self.assertEqual(a["venue"], "Scorpion Bar Boston")


class AddedPromotersAndVenues(unittest.TestCase):
    def test_squarespace_month_layout_lists_old_nights_too(self):
        line = lambda days: (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%A, %B %d, %Y, 9:00 PM – 9:00 PM")
        nights = "".join(f'<li><h1><a href="/new-events/{slug}">{title}</a></h1><div></div><div>{line(days)}</div></li>'
                         for title, slug, days in ((" R&amp;B REMIX ", "rb", 3), ("Last month", "old", -30)))
        with mock.patch.object(S, "_SESSION") as session:
            session.get.return_value.content = f"<noscript><ul>{nights}</ul></noscript>"
            got = S.scrape_squarespace_events("https://www.mixx360.com/new-events", "ua")
            self.assertEqual([(e["name"], e["url"]) for e in got], [("R&B REMIX", "https://www.mixx360.com/new-events/rb")])
            session.get.return_value.content = '''<article class="eventlist-event eventlist-event--past">
                <a class="eventlist-title-link" href="/new-events/old">Last month</a></article>'''
            self.assertEqual(S.scrape_squarespace_events("https://www.mixx360.com/new-events", "ua"), [])

    def test_mixx_360_and_balkan_nights_are_read(self):
        urls = {v["name"]: v["url"] for v in S._ALL_VENUES}
        self.assertEqual(urls["MIXX 360 Nightlife (own calendar)"], "https://www.mixx360.com/new-events")
        self.assertEqual(resolve_event_geo({"venue": "MIXX 360 Nightlife", "name": "R&B Remix"})["neighborhood"], "Malden")
        self.assertEqual(urls["Urban Elevation & A-List Events (via Eventbrite)"], "https://www.eventbrite.com/o/75940285793")
        self.assertEqual(urls["Boston Balkan Nights (via Eventbrite)"], "https://www.eventbrite.com/o/111478638991")


if __name__ == "__main__":
    unittest.main()
