"""tally.js (what counts as a click) and the page tag scripts/prepare_deploy.py adds for it."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import event_panel  # noqa: E402
import prepare_deploy  # noqa: E402

# A link in a page, just enough of it for tally.js. "in" lists the selectors its closest() finds.
RUN = r"""
const fs = require('fs'), vm = require('vm');
const { path, steps, referrer, ua } = JSON.parse(process.argv[2]), sent = [], on = {};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), {
  location: { pathname: path, hostname: 'www.example.org' }, setTimeout: f => f(), URL,
  navigator: { sendBeacon: (url, body) => sent.push([url, JSON.parse(body)]), userAgent: ua || '' },
  document: { addEventListener: (type, f) => { on[type] = f; }, referrer: referrer || '' },
});
for (const s of steps) {
  if (s.open) { on['ev-open']({ detail: s.open }); continue; }
  const around = s.in || {}, el = k => ({ getAttribute: () => around[k], querySelector: q => around[k] !== null && q.includes('title') === !(s.bold && k === 'li') ? { textContent: around[k] } : null }), a = { hostname: new URL(s.href).hostname, textContent: s.text || '', closest(sel) {
    if (sel === 'a[href^="http"]') return a;
    for (const one of sel.split(', ')) if (one in around) return el(one);
    return null;
  } };
  on[s.type || 'click']({ type: s.type || 'click', button: s.button || 0, defaultPrevented: !!s.handled, target: a });
}
console.log(JSON.stringify(sent));
"""


@unittest.skipUnless(shutil.which("node"), "node is needed to run tally.js")
class TallyScriptTest(unittest.TestCase):
    def sent(self, path, *steps, referrer="", ua=""):
        out = subprocess.run(["node", "-e", RUN, os.path.join(ROOT, "tally.js"),
                              json.dumps({"path": path, "steps": steps, "referrer": referrer, "ua": ua})],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        sent = json.loads(out.stdout)
        self.assertTrue(all(url == "/api/tally" for url, _ in sent))
        return [b for _, b in sent]

    def run_steps(self, path, *steps):   # the clicks, leaving out the page view every load sends
        return [tuple(b[k] for k in "keph") for b in self.sent(path, *steps) if b["k"] != "view"]

    def test_each_page_load_sends_one_view_with_its_source(self):
        iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"
        cases = [("https://www.reddit.com/r/nyc/comments/x", iphone, "reddit", "phone"), ("android-app://com.reddit.frontpage/", "Android", "reddit", "phone"),
                 ("https://www.google.co.uk/", "Windows", "google", "desktop"), ("", "", "direct", "desktop"),
                 ("https://example.org/comedy/", iphone, "internal", "phone"), ("https://news.ycombinator.com/", "", "other", "desktop"),
                 ("https://chatgpt.com/", "", "chatgpt", "desktop"), ("not a url", "", "direct", "desktop")]
        for referrer, ua, source, device in cases:
            views = [b for b in self.sent("/neighborhoods/astoria/", referrer=referrer, ua=ua) if b["k"] == "view"]
            self.assertEqual(views, [{"k": "view", "e": source, "p": "neighborhoods/astoria", "d": device}], referrer)

    def test_open_then_ticket_link(self):
        self.assertEqual(self.run_steps(
            "/", {"open": {"slug": "jazz-smalls-abc123", "title": "Jazz"}},
            {"href": "https://www.eventbrite.com/e/1", "text": "Get tickets", "in": {".ev-panel": ""}},
            {"href": "https://www.eventbrite.com/e/1", "text": "Get tickets", "in": {".ev-panel": ""}}),   # once per page view
            [("open", "jazz-smalls-abc123", "home", ""), ("link", "jazz-smalls-abc123", "home", "eventbrite.com")])

    def test_panel_without_an_event_page_uses_the_title(self):
        self.assertEqual(self.run_steps("/film/", {"open": {"slug": "", "title": "Amélie (35mm)"}}), [("open", "amelie-35mm", "film", "")])

    def test_links_on_event_pages_cards_and_lists(self):
        self.assertEqual(self.run_steps("/e/trivia-night-pub-0a1b2c/", {"href": "https://pub.example/x", "text": "See event"}),
                         [("link", "trivia-night-pub-0a1b2c", "event-page", "pub.example")])
        self.assertEqual(self.run_steps("/neighborhoods/astoria/index.html",
                                        {"href": "https://a.example/", "text": "Show", "in": {"[data-e]": "show-hall-ffffff"}, "type": "auxclick", "button": 1},
                                        {"href": "https://b.example/", "text": "Open Mic!", "in": {"li": "Row"}, "bold": True},
                                        {"href": "https://d.example/", "text": "Tue, Dec 22 · 7:00 PM →", "in": {"li": "Late Show"}, "bold": True},
                                        {"href": "https://c.example/", "text": "Thu, Dec 24 $35+", "in": {"article": "Night Market"}}),
                         [("link", "show-hall-ffffff", "neighborhoods/astoria", "a.example"), ("link", "open-mic", "neighborhoods/astoria", "b.example"),
                          ("link", "late-show", "neighborhoods/astoria", "d.example"),
                          ("link", "night-market", "neighborhoods/astoria", "c.example")])

    def test_showtimes_count_for_the_film(self):
        self.assertEqual(self.run_steps("/film/", {"href": "https://drafthouse.com/x", "text": "9:15am", "in": {"li": None, "article": "Avengers Doomsday"}},
                                        {"href": "https://drafthouse.com/x", "text": "7pm", "in": {"li": None, "article": "Elf"}}),
                         [("link", "avengers-doomsday", "film", "drafthouse.com"), ("link", "elf", "film", "drafthouse.com")])
        self.assertEqual(self.run_steps("/newsletter/", {"href": "https://share.hsforms.com/x", "text": "Sign up here"}), [])

    def test_what_does_not_count(self):
        self.assertEqual(self.run_steps(
            "/", {"href": "https://a.example/", "text": "Show", "handled": True},   # the page opened the panel instead
            {"href": "https://a.example/", "text": "Show", "type": "auxclick", "button": 2},
            {"href": "https://example.org/comedy/", "text": "Comedy"},
            {"href": "https://a.example/", "text": "About", "in": {"footer": ""}},
            {"href": "https://www.google.com/maps/dir/?api=1", "text": "Directions"},
            {"href": "https://calendar.google.com/calendar/render", "text": "Google Calendar"}), [])


class PageTagTest(unittest.TestCase):
    def test_every_full_page_gets_the_script_once(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "comedy"))
            pages = {"index.html": "<body><script>var x='</body>';</script></body></html>", "comedy/index.html": "<body>hi</body>",
                     "deferred_days_1.html": "<section></section>", "robots.txt": "</body>", "tally.js": "count()"}
            for name, text in pages.items():
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
            self.assertEqual(prepare_deploy.add_tally(d), 2)
            self.assertEqual(prepare_deploy.add_tally(d), 0)
            # The version is the script's own fingerprint, so browsers fetch a changed script instead of an old copy.
            version = hashlib.sha256(b"count()").hexdigest()[:10]
            with open(os.path.join(d, "index.html")) as f:
                self.assertEqual(f.read(), "<body><script>var x='</body>';</script>"
                                           f"<script defer src=\"/tally.js?v={version}\"></script>\n</body></html>")
            with open(os.path.join(d, "deferred_days_1.html")) as f:
                self.assertEqual(f.read(), "<section></section>")

    def test_panel_tells_tally_what_was_opened(self):
        self.assertIn("new CustomEvent('ev-open', { detail: { slug: ev.slug, title: ev.title } })", event_panel.script())


if __name__ == "__main__":
    unittest.main()
