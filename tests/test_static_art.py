"""Banner art: every JPEG original has a lighter WebP copy, and pages link it by content hash."""
import os
import re
import sys
import unittest

from PIL import Image, ImageChops, ImageStat

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import holiday_themes  # noqa: E402
import static_art  # noqa: E402
import template as T  # noqa: E402


class StaticArtTest(unittest.TestCase):
    def test_every_banner_has_a_light_copy_of_the_same_picture(self):
        names = static_art.originals()
        self.assertIn("banner.jpg", names)
        self.assertIn("static/holidays/christmas.jpg", names)
        for rel in names:
            copy = static_art.webp_of(rel)
            self.assertTrue(copy.endswith(".webp"), f"no light copy of {rel}: run python3 static_art.py")
            src, out = os.path.join(ROOT, rel), os.path.join(ROOT, copy)
            self.assertLess(os.path.getsize(out), os.path.getsize(src), rel)
            with Image.open(src) as a, Image.open(out) as b:
                self.assertEqual(a.size, b.size, rel)
                small = [im.convert("RGB").resize((64, 36)) for im in (a, b)]
            # a JPEG that was replaced without redoing its copy differs by far more than this
            self.assertLess(max(ImageStat.Stat(ImageChops.difference(*small)).mean), 3, f"{copy} is out of date: run python3 static_art.py")

    def test_address_follows_the_file_not_its_date(self):
        before = static_art.art_url("banner.jpg")
        self.assertRegex(before, r"^banner\.webp\?v=[0-9a-f]{10}$")
        path = os.path.join(ROOT, "banner.webp")
        st = os.stat(path)
        try:
            os.utime(path, (1, 1))
            self.assertEqual(static_art.art_url("banner.jpg"), before)
        finally:
            os.utime(path, (st.st_atime, st.st_mtime))
        self.assertEqual(static_art.art_url("static/holidays/none.svg"), "static/holidays/none.svg")

    def test_pages_and_cache_headers(self):
        css = holiday_themes.holiday_theme_css()
        self.assertRegex(css, r"url\('static/holidays/christmas\.webp\?v=[0-9a-f]{10}'\)")
        self.assertNotRegex(css, r"static/holidays/\w+\.jpg")
        page = T.render_page([])
        self.assertRegex(page, r"url\('banner\.webp\?v=[0-9a-f]{10}'\)")
        self.assertRegex(page, r"url\('banner_halloween\.webp\?v=[0-9a-f]{10}'\)")
        self.assertNotRegex(page, r"url\('[^']*banner[^']*\.jpg")
        with open(os.path.join(ROOT, "_headers"), encoding="utf-8") as f:
            headers = f.read()
        self.assertRegex(page, r"url\('banner_wide\.webp\?v=[0-9a-f]{10}'\)")
        for path in ("/banner.webp", "/banner_wide.webp", "/banner_halloween.webp", "/static/holidays/*.webp"):
            self.assertRegex(headers, re.escape(path) + r"\n  Cache-Control: public, max-age=31536000, immutable")


if __name__ == "__main__":
    unittest.main()
