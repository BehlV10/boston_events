"""The email version of a Reddit roundup keeps the post's own words, links and notes."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "scripts"))
import reddit_to_email as r2e  # noqa: E402

POST = """<!-- Title: Things to do this week (Nov 30–Dec 6): concerts, comedy & more -->

Hi there! Here's what's on **Monday Nov 30 through Sunday Dec 6**. Please add anything I missed below!

**MONDAY, NOV 30**

* **[Jazz <Night>](https://example.com/jazz?a=1&b=2)** @ Club @ 7PM · Free · Downtown
  A hand-written note about the show.
* **[Second Show](https://example.com/two)** @ Hall @ 8PM

**🆓 FREE THIS WEEK**

* Tue · **[Free Thing](https://example.com/free)** @ Library @ 6PM · Free

---

That's 3 of the 900 events on this week.
"""


class RedditToEmail(unittest.TestCase):
    def setUp(self):
        self.title, self.body = r2e.split_post(POST)
        self.html = r2e.body_to_html(self.body)

    def test_keeps_every_pick_link_and_note_word_for_word(self):
        self.assertEqual(self.html.count("<li>"), 3)
        self.assertIn('href="https://example.com/jazz?a=1&amp;b=2"', self.html)
        self.assertIn("Jazz &lt;Night&gt;", self.html)
        self.assertIn("A hand-written note about the show.", self.html)
        self.assertIn("@ Club @ 7PM · Free · Downtown", self.html)
        self.assertIn("That's 3 of the 900 events on this week.", self.html)

    def test_day_and_section_lines_become_headings(self):
        self.assertIn(">MONDAY, NOV 30</h2>", self.html)
        self.assertIn(">🆓 FREE THIS WEEK</h2>", self.html)

    def test_reddit_ask_becomes_reply_ask(self):
        self.assertNotIn("below", self.html)
        self.assertIn("Just hit reply", self.html)
        self.assertIn("Here's what's on <strong>Monday Nov 30 through Sunday Dec 6</strong>.", self.html)

    def test_header_links_to_highlights_once_and_no_signup_footer(self):
        self.assertNotIn("newsletter/", self.html)
        for kw in ({}, {"is_weekend": True}, {"is_weekdays": True}):
            html = r2e.body_to_html(self.body, **kw)
            self.assertEqual(html.count(f'href="{r2e.HIGHLIGHTS_URL}"'), 1)

    def test_weather_dates_fall_back_to_the_title_range(self):
        nov27_29 = ["2026-11-27", "2026-11-28", "2026-11-29"]
        self.assertEqual(r2e._dates_from_title("NYC weekend roundup: Nov 27–29", ref_year=2026), nov27_29)
        self.assertEqual(r2e._dates_from_title(
            "Best things to do in NYC this weekend (Fri Nov 27 – Sun Nov 29), borough by borough", ref_year=2026), nov27_29)
        self.assertEqual(r2e._dates_from_title("NYC weeknight roundup: Nov 30–Dec 3", ref_year=2026),
                         ["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03"])
        self.assertEqual(r2e._dates_from_title("Weekend (Dec 31–Jan 2)", ref_year=2026)[-1], "2027-01-02")
        self.assertEqual(r2e._dates_from_title("Shows on Nov 1–30", ref_year=2026), [])  # not a week
        self.assertEqual(r2e._dates_from_title("No dates here"), [])

    def test_subject_and_preview_come_from_the_post(self):
        subject, preview = r2e.subject_and_preview(self.title, self.body)
        self.assertEqual(subject, "Things to do this week (Nov 30–Dec 6)")
        self.assertEqual(preview, "Here's what's on Monday Nov 30 through Sunday Dec 6.")

    def test_heading_title_posts(self):
        title, body = r2e.split_post("# 🎟️ Weekend Guide (Nov 6 – 8)\n\nHey everyone!\n")
        self.assertEqual(title, "🎟️ Weekend Guide (Nov 6 – 8)")
        self.assertEqual(r2e.subject_and_preview("NYC weekend roundup: Nov 27–29", "")[0],
                         "NYC weekend roundup: Nov 27–29")
        self.assertNotIn("Weekend Guide", r2e.body_to_html(body))

    def test_write_email_files(self):
        with tempfile.TemporaryDirectory() as d:
            md = os.path.join(d, "week-of-2026-11-30.md")
            with open(md, "w", encoding="utf-8") as f:
                f.write(POST)
            days = ["2026-11-30"] + [f"2026-12-0{n}" for n in range(1, 7)]
            forecast = json.dumps({"daily": {"time": days, "weather_code": [0, 3, 61, 71, 0, 1, 2],
                                             "temperature_2m_max": [44, 46, 41, 35, 38, 40, 43],
                                             "temperature_2m_min": [31, 33, 34, 25, 24, 29, 32]}}).encode()
            with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(forecast)) as asked:
                html_path, subject, _, size, kept, total = r2e.write_email(md, out_dir=os.path.join(d, "email"))
            asked.assert_called_once()
            self.assertIn("start_date=2026-11-30&end_date=2026-12-06", asked.call_args.args[0])
            with open(html_path, encoding="utf-8") as f:
                self.assertIn("44&deg;", f.read())
            self.assertTrue(html_path.endswith("email/week-of-2026-11-30.html"))
            self.assertLess(size, r2e.SIZE_WARN_BYTES)
            self.assertEqual((kept, total), (3, 3))
            with open(os.path.join(d, "email", "week-of-2026-11-30.txt"), encoding="utf-8") as f:
                self.assertIn(f"Subject: {subject}", f.read())


    def test_each_email_goes_to_its_own_hubspot_audience(self):
        # A copied HubSpot email keeps the old one's audience, so a weekday email must never pick
        # up the weekend list (or the reverse). These IDs are what the newsletter-email skill sets.
        self.assertEqual(r2e.email_mode("reddit/weekday-roundup-2026-11-30.md"), "weekday")
        self.assertEqual(r2e.email_mode("reddit/weekend-roundup-2026-12-04.md"), "weekend")
        self.assertEqual(r2e.email_mode("post.md", "Things to do this weekend (Dec 4–6)"), "weekend")
        self.assertIsNone(r2e.email_mode("post.md", "Holiday markets"))
        wd, we = r2e.AUDIENCES["weekday"], r2e.AUDIENCES["weekend"]
        self.assertEqual((wd["subscription_type_id"], wd["list_id"]), (4222755005, 11))
        self.assertEqual((we["subscription_type_id"], we["list_id"]), (4222755227, 12))
        self.assertIn("Weekday", wd["name"])
        self.assertIn("Weekend", we["name"])
        self.assertIn("subscription type 4222755005, list 11", r2e.audience_line("weekday"))
        self.assertIn("UNKNOWN", r2e.audience_line(None))
        with tempfile.TemporaryDirectory() as d:
            md = os.path.join(d, "weekend-roundup-2026-12-04.md")
            with open(md, "w", encoding="utf-8") as f:
                f.write(POST)
            r2e.write_email(md, out_dir=d, include_weather=False)
            with open(md[:-3] + ".txt", encoding="utf-8") as f:
                self.assertIn("subscription type 4222755227, list 12", f.read())

class TrimForEmail(unittest.TestCase):
    def _post(self, n_mon, n_free):
        mon = [f"* **[Mon {i}](https://example.com/m{i})** @ Hall @ 7PM" + ("\n  Note." if i == 0 else "")
               for i in range(n_mon)]
        free = [f"* Tue · **[Free {i}](https://example.com/f{i})** @ Library" for i in range(n_free)]
        return "\n".join(["Intro.", "", "**MONDAY**", ""] + mon + ["", "**FREE**", ""] + free +
                          ["", "---", "", f"That's {n_mon + n_free} of the 900 events on this week."])

    def test_short_post_is_untouched(self):
        body = self._post(3, 2)
        self.assertEqual(r2e.trim_for_email(body), (body, 5, 5))

    def test_trims_biggest_section_and_keeps_noted_picks(self):
        body = self._post(10, 4)
        budget = len(r2e.body_to_html(self._post(5, 4)).encode("utf-8")) + 5
        trimmed, kept, total = r2e.trim_for_email(body, budget)
        self.assertEqual((kept, total), (9, 14))
        self.assertIn("[Mon 0]", trimmed)          # the pick with a note stays
        self.assertIn("  Note.", trimmed)
        self.assertNotIn("[Mon 9]", trimmed)       # the biggest section's last picks go first
        self.assertIn("[Free 3]", trimmed)
        self.assertIn("That's 9 of the 900 events", trimmed)
        self.assertLessEqual(len(r2e.body_to_html(trimmed).encode("utf-8")), budget)

    def test_week_long_section_keeps_later_days(self):
        days = ["Mon"] * 4 + ["Tue"] * 3 + ["Wed", "Thu", "Fri"]
        free = [f"* {d} · **[Free {i}](https://example.com/f{i})** @ Library" for i, d in enumerate(days)]
        body = "\n".join(["**🆓 FREE**", ""] + free)
        keep5 = "\n".join(["**🆓 FREE**", ""] + free[:5])
        trimmed, kept, _ = r2e.trim_for_email(body, len(r2e.body_to_html(keep5).encode("utf-8")) + 5)
        self.assertEqual(kept, 5)
        for d in ("Mon", "Tue", "Wed", "Thu", "Fri"):
            self.assertIn(f"* {d} · ", trimmed)

    def test_day_headings_with_city_subheadings_survive(self):
        def city(day, name, n):
            return [f"### {name}", ""] + [f"* **[{day} {name} {i}](https://example.com/{day}{name}{i})** @ Hall"
                                         for i in range(n)] + [""]
        body = "\n".join(["Intro.", "", "## FRIDAY", ""] + city("Fri", "BOSTON", 4) + city("Fri", "CAMBRIDGE", 1)
                         + ["## SATURDAY", ""] + city("Sat", "BOSTON", 4) + city("Sat", "SOMERVILLE", 1))
        trimmed, kept, _ = r2e.trim_for_email(body, len(r2e.body_to_html(body).encode("utf-8")) - 200)
        self.assertLess(kept, 10)
        for h in ("## FRIDAY", "## SATURDAY", "### CAMBRIDGE", "### SOMERVILLE"):
            self.assertIn(h, trimmed)

    def test_parent_heading_goes_when_all_its_subsections_do(self):
        body = "## FRIDAY\n\n### BOSTON\n\n* [a](https://e.com/a)\n\n## SATURDAY\n\n### BOSTON\n\n* [b](https://e.com/b)"
        items = r2e._items(body.split("\n"))
        out = r2e._without(body.split("\n"), items, {0})
        self.assertNotIn("FRIDAY", out)
        self.assertIn("## SATURDAY", out)

    def test_empty_section_loses_its_heading(self):
        body = self._post(1, 6)
        trimmed, _, _ = r2e.trim_for_email(body, budget=len(r2e.body_to_html(self._post(1, 0)).encode("utf-8")) + 5)
        self.assertNotIn("**FREE**", trimmed)
        self.assertIn("**MONDAY**", trimmed)


if __name__ == "__main__":
    unittest.main()
