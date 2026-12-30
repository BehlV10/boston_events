import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import eventbrite_check as c  # noqa: E402
import scrapers as S  # noqa: E402

DAY = datetime.now(S.EASTERN).replace(hour=20, minute=0, second=0, microsecond=0) + timedelta(days=3)


def eb(i, start=DAY, lo=None, hi=None, code=None, sale="on_sale", left=True, out=False, series=None):
    money = lambda x: {"major_value": f"{x:.2f}"}  # noqa: E731
    ta = {"has_available_tickets": left, "is_sold_out": out, "is_free": lo == 0 and not hi}
    if lo is not None:
        ta.update(minimum_ticket_price=money(lo), maximum_ticket_price=money(hi if hi is not None else lo))
    return {"id": i, "start_date": f"{start:%Y-%m-%d}", "start_time": f"{start:%H:%M}", "series_id": series,
            "event_sales_status": {"sales_status": sale, "message_code": code}, "ticket_availability": ta}


def ours(i, when=DAY, **kw):
    return {"name": "Show", "url": f"https://www.eventbrite.com/e/show-tickets-{i}?aff=x", "date": when.isoformat(), **kw}


def run(events, answers, source="Do617", editions=None):
    r = [{"venue": source, "events": events}]
    if editions is None:   # looked up: the organizer has nothing that day
        editions = {f"{a['id']}|{c._when(e['date']).astimezone(S.EASTERN).date()}": "" for a in answers for e in events}
    n = c.apply(r, {a["id"]: c.facts(a) for a in answers}, editions)
    return r[0]["events"], n


class Apply(unittest.TestCase):
    def test_cancelled_and_postponed_go(self):
        kept, n = run([ours("100000001"), ours("100000002", price="Sold out"), ours("100000003")],
                      [eb("100000001", code="event_cancelled", sale="sales_ended"), eb("100000002", code="event_postponed", sale="sales_ended"),
                       eb("100000003", lo=10)])
        self.assertEqual(([e["url"][-15:-6] for e in kept], n["off"]), (["100000003"], 2))

    def test_time_and_price_are_eventbrites(self):
        (e,), _ = run([ours("100000001", DAY - timedelta(hours=11), price="$10", end="x")], [eb("100000001", lo=12.51, hi=20)])
        self.assertEqual((c._when(e["date"]), e["price"], "end" in e), (DAY, "$12.51 - $20", False))

    def test_a_named_door_charge_beats_a_free_reservation(self):
        (a, b), _ = run([ours("100000001", price="$15"), ours("100000002")], [eb("100000001", lo=0, hi=251.81), eb("100000002", lo=0, hi=251.81)])
        self.assertEqual((a["price"], b["price"]), ("$15", "Free - $251.81"))

    def test_other_day(self):
        later, past = DAY + timedelta(days=7), DAY - timedelta(days=40)
        kept, n = run([ours("100000001"), ours("100000002")], [eb("100000001", later), eb("100000002", past)], "The Boston Calendar")
        self.assertEqual(([c._when(e["date"]) for e in kept], n["moved"], n["over"]), ([later], 1, 1))
        kept, _ = run([ours("100000001"), ours("100000001", later)], [eb("100000001", later)])
        self.assertEqual(len(kept), 1)   # its real day is listed already

    def test_the_right_edition_of_a_weekly_night(self):
        old, new, key = eb("100000001", DAY - timedelta(days=28)), eb("100000009", DAY + timedelta(hours=1), lo=10), f"100000001|{DAY.date()}"
        (e,), n = run([ours("100000001")], [old, new], "The Boston Calendar", {key: "100000009"})
        self.assertEqual((e["url"], e["price"], c._when(e["date"]), n["relinked"]), ("https://www.eventbrite.com/e/100000009", "$10", DAY + timedelta(hours=1), 1))
        off = eb("100000009", DAY, code="event_cancelled", sale="sales_ended")
        self.assertEqual(run([ours("100000001")], [old, off], "The Boston Calendar", {key: "100000009"})[0], [])
        (e,), _ = run([ours("100000001")], [old], "The Boston Calendar", {})   # not looked up: untouched
        self.assertEqual((c._when(e["date"]), "100000001" in e["url"]), (DAY, True))

    def test_pick_edition(self):
        def ev(i, text, day):
            return {"id": i, "name": {"text": text}, "start": {"local": f"{day:%Y-%m-%d}T20:00:00"}}
        evs = [ev("1", "Trivia Night", DAY), ev("2", "Karaoke Tremendous", DAY + timedelta(days=7)), ev("3", "KARAOKE TREMENDOUS", DAY)]
        self.assertEqual((c.pick_edition(evs, "Karaoke Tremendous", DAY.date()), c.pick_edition(evs[:2], "Karaoke Tremendous", DAY.date())), ("3", ""))

    def test_a_series_link_says_nothing_about_one_date(self):
        (e,), _ = run([ours("100000001", price="$5")], [eb("100000001", DAY - timedelta(days=200), lo=9, series="100000001")])
        self.assertEqual((e["price"], c._when(e["date"])), ("$5", DAY))

    def test_sold_out_follows_the_tickets_not_the_sales_status(self):
        evs = [ours("100000001", price="$5"), ours("100000002", price="Sold out"), ours("100000003", price="Sold out"), ours("100000004", price="$5")]
        kept, _ = run(evs, [eb("100000001", code="tickets_sold_out", sale="sold_out", left=False), eb("100000002", lo=5, left=False, out=True),
                            eb("100000003", lo=5), eb("100000004", code="tickets_with_sales_ended", sale="sales_ended", left=False, out=True)])
        self.assertEqual([e["price"] for e in kept], ["Sold out", "Sold out", "$5", "$5"])

    def test_a_donation_ticket_is_not_free(self):
        gift = eb("100000001", lo=0)
        gift["ticket_availability"]["is_free"] = False
        (e,), _ = run([ours("100000001")], [gift])
        self.assertIsNone(e["price"])


class Check(unittest.TestCase):
    def test_asks_in_batches_once_and_survives_a_refusal(self):
        evs, asked = [ours(str(100000000 + i)) for i in range(60)], []

        def fetch(ids):
            asked.append(len(ids))
            return [eb(i, lo=10) for i in ids]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "c.json")
            for _ in range(2):
                c.check([{"venue": "x", "events": evs}], path=path, fetch=fetch, sleep=lambda s: None)
            self.assertEqual((asked, {e["price"] for e in evs}), ([50, 10], {"$10"}))
            c.check([{"venue": "x", "events": [ours("200000000", price="$1")]}], path=path, sleep=lambda s: None,
                    fetch=mock.Mock(side_effect=S.SiteRefused("no")))


class Luma(unittest.TestCase):
    def test_full_and_price_range(self):
        def price(**info):
            return S._luma_entry_to_event({"event": {"name": "Reading Rave", "start_at": DAY.isoformat(), "url": "x"}, "ticket_info": info},
                                          datetime.now(S.EASTERN))["price"]
        self.assertEqual((price(price={"cents": 2000}, max_price={"cents": 2500}), price(price={"cents": 2080}), price(price={"cents": 2000}, spots_remaining=0),
                          price(is_free=True, spots_remaining=None)), ("$20–25", "$20.80", "Sold out", "Free"))


if __name__ == "__main__":
    unittest.main()
