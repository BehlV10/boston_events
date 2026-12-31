"""Each guide's own look (guide_look.py): words and buttons read on it in both themes, and every guide has one."""
import re
import unittest
import xml.dom.minidom

import comedy_hub
import design_tokens
import guide_hubs
import guide_look


class Looks(unittest.TestCase):
    def test_every_guide_in_the_shared_layout_has_a_look(self):
        renamed = {"kids": "kids-family", "markets": "markets-festivals"}
        for slug in [*guide_hubs.SPECS, *(renamed.get(p, p) for p in comedy_hub.PROFILES), "dance-parties", "film", "free-museum-days",
                     "classes", "neighborhoods", "venues"]:
            self.assertIn(slug, guide_look.LOOKS)

    def test_words_read_on_every_shade_of_a_pattern(self):
        for slug in guide_look.LOOKS:
            for theme in ("light", "dark"):
                ground, second, line, words, quiet = guide_look.shades(slug, theme)
                for at in (ground, second, line):
                    with self.subTest(guide=slug, theme=theme, at=at):
                        self.assertGreaterEqual(design_tokens.contrast(words, at), 4.5)
                        self.assertGreaterEqual(design_tokens.contrast(quiet, at), 4.5)

    def test_a_guides_color_reads_as_text_and_behind_its_button_words(self):
        for slug, (_pattern, light, dark) in guide_look.LOOKS.items():
            for color, tokens in ((light, design_tokens.LIGHT), (dark, design_tokens.DARK)):
                with self.subTest(guide=slug, color=color):
                    for ground in ("bg", "card", "card-hover", "on-accent"):
                        self.assertGreaterEqual(design_tokens.contrast(color, tokens[ground]), 4.5)

    def test_patterns_are_whole_drawings_from_nowhere_else(self):
        for slug in guide_look.LOOKS:
            for theme in ("light", "dark"):
                svg = guide_look.drawing(slug, theme)[3]
                xml.dom.minidom.parseString(svg)
                self.assertNotRegex(svg, r"[{}]|href|NaN")

    def test_css_has_both_themes_and_nothing_for_other_pages(self):
        css = guide_look.css("comedy")
        self.assertIn('[data-theme="light"] body.look .ch-hero', css)
        self.assertEqual(css.count("{"), css.count("}"))
        self.assertEqual(guide_look.css("summer-camps"), "")


class PhoneButton(unittest.TestCase):
    def words(self, **show):
        return re.sub(r"<[^>]+>", "", comedy_hub.button_html(show).split('class="ch-cta-n"')[1])[1:]

    def test_star_follows_the_name(self):
        """In the first page's rows and in the ones the browser adds: name, star, then Our pick."""
        row = comedy_hub.card_html({"t": "Late Show", "u": "https://x.org/1", "d": "2030-01-01", "e": 0, "tm": "8 PM", "v": 0, "s": 0, "pk": 1, "id": "a"}, {"n": "The Room"})
        self.assertRegex(row, r'Late Show</a></h3><button type="button" class="ev-star"[^>]*>☆</button> <span class="ch-tag pick">')
        self.assertEqual(row.count("ev-star"), 1)
        self.assertIn("titleHtml + '</h3>' + starHtml(s, v) + pick +", comedy_hub.COMEDY_JS)

    def test_the_price_is_on_the_button_and_a_lowest_price_says_so(self):
        self.assertEqual(self.words(c="Tickets from $26.50"), "Tickets · $26.50+")
        self.assertEqual(self.words(c="Tickets"), "Tickets")
        self.assertEqual(self.words(c="Free", f=1), "Free")

    def test_a_free_row_says_free_once_and_no_row_has_a_description(self):
        row = comedy_hub.card_html({"t": "Show", "u": "https://x.test", "d": "2030-01-01", "tm": "8 PM", "c": "Free", "f": 1, "x": "What it is"}, {"n": "X"})
        self.assertIn('class="ch-cta free"', row)
        self.assertNotRegex(row, "ch-price|What it is|Details")
        self.assertNotIn("ch-desc", comedy_hub.COMEDY_JS + comedy_hub.COMEDY_CSS)

    def test_the_venues_name_links_to_its_page(self):
        show = {"t": "Show", "u": "https://x.test", "d": "2030-01-01", "tm": "8 PM", "c": "Tickets"}
        self.assertIn('<a class="ch-venue-btn" href="../venues/x/"', comedy_hub.card_html(show, {"n": "X", "p": "../venues/x/"}))
        self.assertIn('<button type="button" class="ch-venue-btn"', comedy_hub.card_html(show, {"n": "X"}))


if __name__ == "__main__":
    unittest.main()
