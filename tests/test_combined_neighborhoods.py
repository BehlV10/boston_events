"""Any neighborhoods together: /neighborhoods/davis+union/ (neighborhood_v2.render_mix_page and _redirects)."""
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import neighborhood_pages as N  # noqa: E402
from test_hub_filters import _chrome, _free_port  # noqa: E402
from neighborhood_sample import SITE, _sample  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Names(unittest.TestCase):
    def test_what_people_type(self):
        aliases = N.area_aliases()
        for typed, slug in (("davis", "davis-square"), ("jp", "jamaica-plain"), ("southie", "south-boston"), ("eastie", "east-boston"),
                            ("chinatown", "theater-district"), ("mit", "kendall-square"), ("fort-point", "seaport"),
                            ("coolidge-corner", "brookline"), ("financial-district", "downtown"), ("west-end", "beacon-hill")):
            self.assertEqual(aliases[typed], [slug], typed)

    def test_aliases_name_real_areas_and_never_hide_a_page(self):
        for alias, slugs in N.area_aliases().items():
            self.assertTrue(slugs, alias)
            self.assertIsNone(N.area_info(alias), alias)
            self.assertRegex(alias, r"^[a-z0-9]+(-[a-z0-9]+)*$")
            for s in slugs:
                self.assertTrue(N.area_info(s), f"{alias}: {s}")

    def test_every_short_name_leads_back_to_its_area(self):
        for slug in [*N.NEIGHBORHOODS, *N.city_areas()]:
            token = N.area_token(slug)
            self.assertEqual([token] if N.area_info(token) else N.area_aliases()[token], [slug], token)


class Page(unittest.TestCase):
    def test_written_and_out_of_search(self):
        with tempfile.TemporaryDirectory() as d:
            for _ in range(2):   # a second build clears leftover folders, not this one
                _written, sitemap = N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)
            with open(os.path.join(d, "neighborhoods", "mix", "index.html"), encoding="utf-8") as f:
                page = f.read()
            with open(os.path.join(d, "neighborhoods", "davis-square", "index.html"), encoding="utf-8") as f:
                hood = f.read()
            with open(os.path.join(d, "neighborhoods", "index.html"), encoding="utf-8") as f:
                self.assertIn('href="mix/"', f.read())
        self.assertIn('content="noindex, follow"', page)
        self.assertNotIn("mix", " ".join(row[0] for row in sitemap))
        data = json.loads(re.search(r'id="mix-areas">(.*?)</script>', page, re.S).group(1))
        self.assertEqual(data["areas"]["davis-square"], ["Davis Square", "davis", 4])
        self.assertEqual(data["areas"]["charlestown"][1:], ["charlestown", 0], "a quiet area still has a name")
        self.assertEqual(data["alias"]["southie"], ["south-boston"])
        self.assertIn('href="../mix/?with=davis-square"', hood)


class Addresses(unittest.TestCase):
    def test_redirect_rules(self):
        with open(os.path.join(ROOT, "_redirects"), encoding="utf-8") as f:
            rules = [line.split() for line in f if line.startswith("/")]
        self.assertIn(["/neighborhoods/:a+:b/", "/neighborhoods/mix/", "200"], rules)
        self.assertIn(["/neighborhoods/:a+:b", "/neighborhoods/:a+:b/", "301"], rules)
        first = next(i for i, r in enumerate(rules) if "*" in r[0] or ":" in r[0])
        self.assertLessEqual(len(rules) - first, 100, "Cloudflare's limit on rules from the first * or :name on")


class InBrowser(unittest.TestCase):
    def test_typed_address_adding_and_removing(self):
        chrome, node = _chrome(), shutil.which("node")
        if not (chrome and node):
            self.skipTest("needs node and Chrome")
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(N, "_listed", return_value=True):   # one show is enough for a "nearby" chip here
                N.write_neighborhood_pages(d, N.neighborhood_index(_sample()), SITE)

            class Site(http.server.SimpleHTTPRequestHandler):
                def __init__(self, *a, **k):
                    super().__init__(*a, directory=d, **k)

                def translate_path(self, path):   # the rule in _redirects
                    return super().translate_path(re.sub(r"^/neighborhoods/[^/]+\+[^/]+/", "/neighborhoods/mix/", path))

                def log_message(self, *a):
                    pass

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                proc = subprocess.run(
                    [node, os.path.join(ROOT, "tests", "browser", "combined_neighborhoods.mjs"), chrome,
                     f"http://127.0.0.1:{httpd.server_address[1]}/", str(_free_port())],
                    capture_output=True, text=True, timeout=90)
            finally:
                httpd.shutdown()
                httpd.server_close()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(res["pageErrors"], [])
        village = ["Tompkins Market", "Webster Show 0", "Webster Show 1", "Webster Show 2"]
        typed = res["typed"]
        self.assertEqual(typed["chips"], ["davis-square", "jamaica-plain"], "two names for one area are one area")
        self.assertEqual(typed["titles"], sorted(village + ["Screening Talk"]))
        self.assertEqual(typed["path"], "/neighborhoods/davis+Jamaica-Plain+davis-square+nowhere/", "left as typed")
        self.assertIn("nowhere", typed["note"])
        self.assertIn("Bowery Show", res["added"]["titles"])
        self.assertEqual(res["added"]["path"], "/neighborhoods/davis+jamaica-plain+porter/")
        self.assertEqual(res["removed"]["path"], "/neighborhoods/jamaica-plain+porter/")
        self.assertNotIn("Webster Show 1", res["removed"]["titles"])
        self.assertEqual(res["withQuery"]["name"], "Jamaica Plain and South Boston")
        self.assertRegex(res["nearby"]["path"], r"^/neighborhoods/davis-square\+[a-z-]+/$")


if __name__ == "__main__":
    unittest.main()
