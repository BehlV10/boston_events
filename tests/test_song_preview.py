"""The 30-second song in a music event's details: song_preview.py finds it, event_panel.py shows and plays it."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import event_panel
import neighborhood_pages
import policy_pages
import song_preview
import ux_home
from tests.browser_run import run_page

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CARDS = [("The World Is a Beautiful Place & I Am No Longer Afraid to Die", "music"), ("Stand-Up Hour", "comedy"),
         ("Damn the Torpedoes - Tom Petty Tribute", "music"), ("Yaya Bey", "music"), ("LCD Soundsystem", "music")]
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">
<style>:root { --bg:#0c0e14; --card:#161a24; --fg:#eee; --muted:#99a; --border:#333; --accent:#6cf; } body { font-family:sans-serif; } %s</style></head><body>%s
<script src="panel.js"></script><script>
eventPanel({ card: '.card', root: () => location.href, link: li => li.querySelector('a'), opens: () => true, ready: () => true, key: li => li.id, sameDay: () => [], at: () => ({}),
  info: li => ({ title: li.textContent, url: 'https://x.example/', iso: '2026-12-30', when: '8 PM', whereHTML: 'Somewhere', about: 'About it', cat: li.dataset.cat }), dayWord: () => '', saved: () => false, save: () => {} });
</script></body></html>"""

ACTS = {
    "LCD Soundsystem": ["LCD Soundsystem"],
    "FREE TUESDAY: Yaya Bey": ["Yaya Bey"],
    "Peace, Love & Lights": ["Peace, Love & Lights"],
    "Earth, Wind & Fire": ["Earth, Wind & Fire"],
    "Panic! at the Disco": ["Panic! at the Disco"],
    "Free Nationals": ["Free Nationals"],
    "They Might Be Giants, Jonathan Coulton": ["They Might Be Giants, Jonathan Coulton", "They Might Be Giants", "Jonathan Coulton"],
    "FREE RANGE, JODI & AL MENNE, H. PRUZ, & More!": ["FREE RANGE", "AL MENNE", "H. PRUZ"],
    "Portugal. The Man": ["Portugal. The Man"],
    'Robert Hurst Quartet with Gary Bartz, Orrin Evans and Jeff "Tain" Watts': ["Robert Hurst Quartet", "Robert Hurst", "Gary Bartz"],
    "In the Cafe with Steve Nelson": ["Steve Nelson"],
    "LIVE MUSIC: Zan Harrold | No cover charge": ["Zan Harrold"],
    "Smalls Jazz: Mike Troy Quartet": ["Smalls Jazz", "Mike Troy Quartet"],
    "Mojo & The Mayhem": ["Mojo & The Mayhem"],
    "Song Dongye (18 and Over)": ["Song Dongye"],
    "National Sawdust Presents: Silkroad Up-Close": ["Silkroad Up-Close"],
}
# Tributes, themed nights, classes and plain words
NOBODY = ["Photoshop Essentials, in-person", "FREE Live Jazz Jam  - Every Sunday!  - Jazz by Jorei  Weekly Series", "The Music of Amy Winehouse", "Almost Queen: A Tribute to QUEEN with Jon Smith's Voyages",
          "Laurel Canyon Unplugged: The Music of Joni Mitchell, Neil Young, and More", "The Machine performs Pink Floyd", "Just Like a Woman (Singing Bob Dylan)", "Piano Karaoke with Wendy Ip",
          "Motion Graphics with After Effects, BPL", "ChamberFest 2027 Master Class With Emanuel Ax", "Sunday Sessions: Live Jazz & Blues", "Boston Live Jazz", "New Year's Eve 2026", "Trio", "Free Jazz", "", "???"]


class SongPreviewTest(unittest.TestCase):
    def test_pages_say_which_events_are_music(self):
        self.assertIn("geo.cat === 'music'", ux_home.HOME_JS)
        self.assertIn(".ev-preview", ux_home.HOME_CSS)
        self.assertIn("cat:li.getAttribute('data-cat')||''", neighborhood_pages.INFO_JS)

    def test_the_link_is_filled_in(self):
        for js in (event_panel.JS, ux_home.HOME_JS):
            self.assertIn(song_preview.LINK, js)
            self.assertNotIn("__APPLE__", js)

    def test_apples_badge(self):
        """Its own picture, at least 30 pixels high and not stretched, with the credit line on /terms/."""
        with open(os.path.join(ROOT, song_preview.BADGE), "rb") as f:
            head = f.read(24)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        wide, high = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
        shown = [int(n) for n in re.findall(r'(?:width|height)="(\d+)"', song_preview.LINK)]
        self.assertGreaterEqual(shown[1], 30)
        self.assertAlmostEqual(shown[0] / shown[1], wide / high, delta=0.02)
        self.assertIn("Apple and Apple Music are trademarks of Apple Inc.", policy_pages._terms_main())

    def run_js(self, code, *args):
        node = shutil.which("node")
        if not node:
            self.skipTest("needs node")
        p = subprocess.run([node, "-e", "const A = JSON.parse(process.argv[1]);(async () => {" + song_preview.JS + code + "})();", json.dumps(args)], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_who_is_playing(self):
        """Titles from the live calendar (December 2026), and who should be looked up (Python & JS agree)."""
        titles = list(ACTS) + NOBODY
        expected = {**ACTS, **{t: [] for t in NOBODY}}
        got = self.run_js("console.log(JSON.stringify(A[0].map(evActs)));", titles)
        self.assertEqual(dict(zip(titles, got)), expected)
        self.assertEqual({t: song_preview.extract_acts(t) for t in titles}, expected)

    def test_only_the_very_same_name_counts(self):
        same = [["The Rapture", "Rapture"], ["Nick Cave & the Bad Seeds", "Nick Cave and The Bad Seeds"], ["Mūlghī", "Mulghi"], ["Guns N' Roses", "GUNS N’ ROSES"]]
        other = [["Live Jazz Jam", "LIVE"], ["Photoshop Essentials", "Photoshop"], ["Peace, Love & Lights", "Peace"], ["", ""], ["!!!", "???"]]
        self.assertEqual(self.run_js("console.log(JSON.stringify(A[0].map(x => evSameAct(...x))));", same + other), [True] * len(same) + [False] * len(other))
        self.assertEqual([song_preview.same_act(a, b) for a, b in same + other], [True] * len(same) + [False] * len(other))

    def test_picks_a_song_with_apples_own_addresses(self):
        song = {"artistName": "Yaya Bey", "trackName": "Right", "previewUrl": "https://audio-ssl.itunes.apple.com/a.m4a", "artworkUrl100": "https://is1-ssl.mzstatic.com/a.jpg", "trackViewUrl": "https://music.apple.com/us/album/1"}
        bad = [{**song, "artistName": "Yaya Bey Tribute"}, {**song, "previewUrl": None}, {**song, "previewUrl": "https://evil.example/a.m4a"}, {**song, "trackViewUrl": "javascript:alert(1)"}]
        got = self.run_js("console.log(JSON.stringify([evPickSong(A[0], 'yaya bey'), evPickSong(A[1], 'yaya bey'), evPickSong(undefined, 'x')]));", bad + [song], bad)
        self.assertEqual((got[0]["track"], got[1:]), ("Right", [None, None]))
        self.assertEqual(song_preview.pick_song(bad + [song], "yaya bey")["track"], "Right")
        self.assertIsNone(song_preview.pick_song(bad, "yaya bey"))

    def test_cache_reuses_previous_scrape_and_writes_public_json(self):
        """Artists already in song_previews.json aren't re-fetched on the next scrape; misses retry after RETRY_DAYS."""
        from datetime import date, timedelta
        calls = []
        hit = {"artist": "LCD Soundsystem", "track": "Dance Yrself Clean", "audio": "https://audio-ssl.itunes.apple.com/lcd.m4a",
               "art": "https://is1-ssl.mzstatic.com/lcd.jpg", "link": "https://music.apple.com/us/album/1"}
        orig = song_preview._lookup
        try:
            song_preview._lookup = lambda name: (calls.append(name), hit if name == "LCD Soundsystem" else None)[1]
            events = [{"category": "music", "name": "LCD Soundsystem"}, {"category": "music", "name": "Obscure Local Act"}, {"category": "comedy", "name": "Stand-Up Hour"}]
            d0 = date(2026, 12, 28)
            with tempfile.TemporaryDirectory() as d:
                cache_path = os.path.join(d, "song_previews.json")
                pub_path = os.path.join(d, "static", "song_previews.json")
                song_preview.refresh(events, path=cache_path, today=d0, delay=0)
                self.assertEqual(calls, ["LCD Soundsystem", "Obscure Local Act"])
                # Next scrape: both hit and miss are cached, so zero API calls
                calls.clear()
                song_preview.refresh(events, path=cache_path, today=d0 + timedelta(days=3), delay=0)
                self.assertEqual(calls, [])
                # After RETRY_DAYS, only the miss is retried; the hit is still reused
                song_preview.refresh(events, path=cache_path, today=d0 + timedelta(days=song_preview.RETRY_DAYS), delay=0)
                self.assertEqual(calls, ["Obscure Local Act"])
                # Public file has only hits for current events (no misses, no ts)
                pub = song_preview.write_public(events, out_path=pub_path, cache_path=cache_path)
                self.assertEqual(list(pub.keys()), ["lcd soundsystem"])
                self.assertNotIn("ts", pub["lcd soundsystem"])
                with open(pub_path, encoding="utf-8") as f:
                    self.assertEqual(json.load(f), pub)
                # Rate limit stops without recording a false miss
                calls.clear()
                def _limited(name):
                    calls.append(name)
                    raise song_preview.RateLimited("429")
                song_preview._lookup = _limited
                song_preview.refresh([{"category": "music", "name": "Yaya Bey"}], path=cache_path, today=d0, delay=0)
                self.assertEqual(calls, ["Yaya Bey"])
                self.assertNotIn("yaya bey", song_preview._load(cache_path))
        finally:
            song_preview._lookup = orig

    def test_a_failure_is_not_kept_and_an_answer_is(self):
        got = self.run_js("""
          let n = 0, how = 'throw';
          globalThis.fetch = async () => { n++; if (how === 'throw') throw new TypeError('Load failed'); return new Response(how === 'busy' ? '' : '{"results":[]}', { status: how === 'busy' ? 403 : 200 }); };
          const out = [];
          for (how of ['throw', 'busy', 'none', 'none']) { out.push(await evSong('Vivian Green'), n); }
          console.log(JSON.stringify(out));""")
        self.assertEqual(got, [None, 1, None, 2, None, 3, None, 3])

    def test_privacy_page_names_apple(self):
        self.assertIn("<strong>Apple</strong>", policy_pages._privacy_main())

    def test_in_a_browser(self):
        """tests/browser/song_preview.mjs: fits a phone, plays, uses static cache on iPhone, and retries failed live tries."""
        from test_hub_filters import _chrome, _free_port
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            cards = "".join(f'<p class="card" id="c{i}" data-cat="{cat}"><a href="https://x.example/">{title.replace("&", "&amp;")}</a></p>' for i, (title, cat) in enumerate(CARDS))
            os.makedirs(os.path.join(d, "static"), exist_ok=True)
            saved = {"lcd soundsystem": {"artist": "LCD Soundsystem", "track": "Dance Yrself Clean",
                                         "audio": "https://audio-ssl.itunes.apple.com/lcd.m4a",
                                         "art": "https://is1-ssl.mzstatic.com/lcd.jpg",
                                         "link": "https://music.apple.com/us/album/1"}}
            for name, text in (("index.html", PAGE % (event_panel.CSS, cards)), ("panel.js", event_panel.script()),
                               (song_preview.PUBLIC_PATH, json.dumps(saved))):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            p = run_page([node, os.path.join(ROOT, "tests", "browser", "song_preview.mjs"), chrome, d, str(_free_port()), str(_free_port()),
                                *filter(None, [os.environ.get("SHOTS")])], capture_output=True, text=True, timeout=70)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout.strip().splitlines()[-1])
        self.assertEqual(r["pageErrors"], [], r)
        for width, got in r["widths"].items():
            self.assertEqual(got, {"shown": True, "link": True, "credit": True, "button": True, "name": True, "over": 0, "markup": False}, f"{width} wide")
        self.assertEqual(r["button"], ["▶ Play", "❚❚ Pause", "▶ Play"], "it follows the player, whoever stops it")
        self.assertEqual(r["playing"], [1, 0], "closing the details stops it")
        self.assertEqual((r["other"], r["tribute"], r["iphoneCached"], r["failed"], r["again"]), ("none", True, False, True, False), r)
        self.assertNotIn("LCD Soundsystem", r["asked"], "cached artist didn't call iTunes API")
        self.assertEqual(r["asked"][-2:], ["Yaya Bey", "Yaya Bey"], "asked again after a failure")


if __name__ == "__main__":
    unittest.main()
