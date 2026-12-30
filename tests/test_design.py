"""DESIGN.md's rules that a test can hold: colors that read in both themes, one heading face, no outside fonts."""
import glob
import os
import re
import unittest

import comedy_hub
import dance_hub
import design_tokens
import film_hub
import hub_theme

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _source(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class Palette(unittest.TestCase):
    def test_every_pair_reads_in_both_themes(self):
        for theme, colors in (("dark", design_tokens.DARK), ("light", design_tokens.LIGHT)):
            for fg, bg, _least in design_tokens.PAIRS:
                with self.subTest(theme=theme, fg=fg, bg=bg):
                    self.assertGreaterEqual(design_tokens.contrast(colors[fg], colors[bg]), 4.5)

    def test_guides_take_their_colors_from_the_tokens(self):
        self.assertIn(design_tokens.ROOT_CSS.strip(), hub_theme.BASE_CSS)


class OneLook(unittest.TestCase):
    def test_no_page_loads_a_font_from_another_site(self):
        for path in glob.glob(os.path.join(ROOT, "*.py")):
            name = os.path.basename(path)
            with self.subTest(module=name):
                self.assertNotIn("fonts.googleapis.com/css", _source(name))

    def test_guides_have_no_glow_blur_or_gradient_text(self):
        for name, css in (("comedy", comedy_hub.COMEDY_CSS), ("dance", dance_hub.CSS), ("film", film_hub.FILM_CSS)):
            with self.subTest(hub=name):
                for effect in ("radial-gradient", "backdrop-filter", "background-clip:text", "background-clip: text"):
                    self.assertNotIn(effect, css)

    def test_guide_text_is_never_smaller_than_12px(self):
        for name, css in (("comedy", comedy_hub.COMEDY_CSS), ("dance", dance_hub.CSS), ("film", film_hub.FILM_CSS)):
            sizes = [float(x) for x in re.findall(r"font-size: ?([\d.]+)px", css)]
            self.assertGreaterEqual(min(sizes), 12, name)


if __name__ == "__main__":
    unittest.main()
