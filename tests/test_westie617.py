"""Westie 617: parses the weekly Wednesday schedule from westie617.com/classes."""
import html as _html
import json
import unittest
from datetime import datetime, timedelta
from unittest import mock

import scrapers


def _classes_html(weeks, year=None, dropin_time="8:15 PM", price="$12", student="$10"):
    yr = str(year or datetime.now(scrapers.EASTERN).year)
    sched = {"id": f"{yr}-12", "year": yr, "weeks": weeks}
    attr = _html.escape(json.dumps(sched), quote=True)
    return (
        f'<section id="classes">'
        f'<div>{dropin_time} · Drop-in {price} /night</div>'
        f'<p>Students with a valid ID pay {student} for drop-in and $40 for the series.</p>'
        f'<add-to-calendar data-type="dropin" data-schedule="{attr}"></add-to-calendar>'
        f'</section>'
    )


def _scrape(body):
    reply = mock.Mock()
    reply.text = body
    reply.raise_for_status = lambda: None
    with mock.patch.object(scrapers, "_SESSION") as session:
        session.get.return_value = reply
        return scrapers.scrape_westie617("https://westie617.com/classes", "ua")


class Westie617(unittest.TestCase):
    def setUp(self):
        self.next_week = datetime.now(scrapers.EASTERN).date() + timedelta(days=7)

    def test_schedule_week_becomes_event_with_teachers_and_djs(self):
        week = {
            "date": self.next_week.strftime("%b %-d"),
            "basics": "Elizabeth & Leah",
            "beyond": "Lindsey & Marcus",
            "beyondTopic": "Whips",
            "djs": "Maria & Danielle",
        }
        [e] = _scrape(_classes_html([week], year=self.next_week.year))
        start = datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)
        end = datetime.fromisoformat(e["end"]).astimezone(scrapers.EASTERN)
        self.assertEqual((start.date(), start.hour, start.minute), (self.next_week, 20, 15))
        self.assertEqual((end.hour, end.minute), (23, 45))
        self.assertEqual((e["venue"], e["price"], e["category"]), ("Westie 617", "$10 - $12", "dance"))
        self.assertEqual(e["url"], "https://westie617.com/classes")
        self.assertIn("Elizabeth & Leah", e["description"])
        self.assertIn("Whips", e["description"])
        self.assertIn("Maria & Danielle", e["description"])

    def test_includes_special_social_and_custom_time(self):
        week = {"date": self.next_week.strftime("%b %-d"), "social": "Birthday Jam"}
        [e] = _scrape(_classes_html([week], year=self.next_week.year, dropin_time="7:30 PM"))
        start = datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual((start.hour, start.minute), (19, 30))
        self.assertIn("Birthday Jam", e["name"])

    def test_skips_past_weeks_and_dedupes(self):
        past = self.next_week - timedelta(days=21)
        weeks = [
            {"date": past.strftime("%b %-d")},
            {"date": self.next_week.strftime("%b %-d")},
            {"date": self.next_week.strftime("%b %-d")},
        ]
        evs = _scrape(_classes_html(weeks, year=self.next_week.year))
        self.assertEqual(len(evs), 1)

    def test_falls_back_to_weekly_schedule_cards(self):
        label = self.next_week.strftime("%b %-d")
        body = (
            f'<section id="classes"><div aria-label="Weekly schedule">'
            f'<article><span>{label}</span><span>Next up</span></article>'
            f'</div></section>'
        )
        [e] = _scrape(body)
        start = datetime.fromisoformat(e["date"]).astimezone(scrapers.EASTERN)
        self.assertEqual(start.date(), self.next_week)


if __name__ == "__main__":
    unittest.main()
