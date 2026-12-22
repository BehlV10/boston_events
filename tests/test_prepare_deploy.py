"""scripts/prepare_deploy.py: canary listings planted in the built pages, bulk data and source lists kept out
(same policy as nyc_events #386)."""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util


def _script(name):
    """Load scripts/<name>.py by path: putting scripts/ on sys.path would let scripts/test_scrapers.py shadow
    tests/test_scrapers.py during discovery."""
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "scripts", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


prepare_deploy = _script("prepare_deploy")

CANARY = {"token": "zz1", "title": "Test Canary Night", "venue": "Nowhere Hall", "city": "cambridge",
          "weekday": 3, "time": "20:00", "price": "Free"}


def _day(d, city="cambridge"):
    # Boston cards carry data-id before data-cat.
    return (f'<section class="day out-of-week" data-date="{d}"><div class="cities">'
            f'<div class="city-section" data-city="{city}"><div class="bucket"><ul>'
            f'<li class="event" data-id="ev_1" data-cat="music" data-bucket="Music &amp; nightlife" data-genre="jazz">'
            f'<div class="when">7 PM</div></li></ul></div></div></div></section>')


class PlantCanariesTest(unittest.TestCase):
    def test_planted_only_on_its_weekday_and_city(self):
        page = _day("2026-12-16") + _day("2026-12-17") + _day("2026-12-24", city="somerville")
        out, n = prepare_deploy.plant_canaries(page, [CANARY])
        self.assertEqual(n, 1)  # Thu Dec 17 in Cambridge; Dec 24 is Somerville only
        thu = out[out.index('data-date="2026-12-17"'):]
        self.assertTrue(thu.split("</section>")[0].count("Test Canary Night"))
        self.assertNotIn("Test Canary Night", out[:out.index('data-date="2026-12-17"')])

    def test_card_is_inert_template_with_unique_link(self):
        out, _ = prepare_deploy.plant_canaries(_day("2026-12-17"), [CANARY])
        self.assertIn('<template><li class="event" data-cat="music" data-bucket="Music &amp; nightlife"', out)
        self.assertIn('href="https://www.wickedbostonevents.com/go/zz1/" rel="nofollow', out)
        self.assertIn('<div class="when">8:00 PM</div>', out)
        self.assertIn('<span class="price free">Free</span>', out)
        self.assertNotIn("data-lat", out.split("<template>")[1])

    def test_day_files_and_deferred_page_get_canaries(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "days"))
            for rel in ["index.html", "deferred_days.html", "days/2026-12-24.html"]:
                with open(os.path.join(d, rel), "w") as f:
                    f.write(_day("2026-12-24"))
            self.assertEqual(prepare_deploy.plant(d, [CANARY]), 3)

    def test_the_trial_layouts_get_canaries_too(self):
        with tempfile.TemporaryDirectory() as d:
            for rel in ["index.html", "redesign/index.html", "redesign/days/2026-12-24.html", "redesign/today/index.html"]:
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                with open(os.path.join(d, rel), "w") as f:
                    f.write(_day("2026-12-24"))
            self.assertEqual(prepare_deploy.plant(d, [CANARY]), 4)

    def test_repo_canaries_are_well_formed(self):
        canaries = prepare_deploy.load_canaries()
        self.assertGreaterEqual(len(canaries), 2)
        self.assertEqual(len({c["token"] for c in canaries}), len(canaries))
        for c in canaries:
            self.assertIn(c["weekday"], range(7))
            self.assertIn(c["city"], {"boston", "cambridge", "somerville", "other"})


class PruneTest(unittest.TestCase):
    def test_private_files_and_api_removed_page_data_kept(self):
        with tempfile.TemporaryDirectory() as d:
            for rel in ["events.json", "discovered_sources.json", "eventbrite_organizers.json", "meetup_groups.json",
                        "local_sources.json", "canary_events.json", "api/v1/index.json",
                        "highlights.json", "index.html", "comedy/shows.json"]:
                os.makedirs(os.path.dirname(os.path.join(d, rel)) or d, exist_ok=True)
                with open(os.path.join(d, rel), "w") as f:
                    json.dump({}, f)
            prepare_deploy.prune(d)
            left = sorted(os.path.relpath(os.path.join(r, f), d) for r, _, fs in os.walk(d) for f in fs)
            self.assertEqual(left, ["comedy/shows.json", "highlights.json", "index.html"])


class PolicyTextTest(unittest.TestCase):
    def test_no_public_bulk_export_advertised(self):
        with open(os.path.join(ROOT, "llms.txt"), encoding="utf-8") as f:
            llms = f.read()
        self.assertNotIn("events.json", llms)
        self.assertIn("mcp.nycfunevents.com", llms)
        with open(os.path.join(ROOT, ".github/workflows/scrape.yml"), encoding="utf-8") as f:
            self.assertIn("scripts/prepare_deploy.py", f.read())

    def test_terms_forbid_scraping(self):
        import policy_pages
        terms = policy_pages._terms_main()
        self.assertIn("may not scrape, crawl or bulk-download", terms)


if __name__ == "__main__":
    unittest.main()
