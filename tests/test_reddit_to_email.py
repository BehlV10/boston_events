"""The email version of a Reddit roundup keeps the post's own words, links and notes."""
import os
import sys
import tempfile
import unittest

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
        self.assertEqual(self.html.count("<li "), 3)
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

    def test_links_to_signup_page(self):
        self.assertIn(f'href="{r2e.SITE_URL}newsletter/"', self.html)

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
            html_path, subject, _, size = r2e.write_email(md, out_dir=os.path.join(d, "email"))
            self.assertTrue(html_path.endswith("email/week-of-2026-11-30.html"))
            self.assertLess(size, r2e.SIZE_WARN_BYTES)
            with open(os.path.join(d, "email", "week-of-2026-11-30.txt"), encoding="utf-8") as f:
                self.assertIn(f"Subject: {subject}", f.read())


if __name__ == "__main__":
    unittest.main()
