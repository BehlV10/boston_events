import re
import unittest

import comedy_hub
import college
import free_museum_days
import guide_hubs
import hub_theme
import line_icons
import tech_hub
import visitor_guide
import visitor_guide_data


class LineIcons(unittest.TestCase):
    def test_every_icon_named_exists(self):
        names = [i for p in (comedy_hub._COMEDY_STYLES, comedy_hub._MUSIC_STYLES, comedy_hub._THEATER_STYLES, comedy_hub._HIGHLIGHTS_STYLES,
                             comedy_hub._markets_styles(), comedy_hub._edm_styles(), comedy_hub._kids_styles()) for _k, _l, i in p]
        names += list(guide_hubs._ICONS.values()) + list(visitor_guide._ICONS.values())
        names += [c[2] for c in tech_hub.CHANNELS] + [c[1] for c in college.COLLEGE_KINDS] + list(free_museum_days.ICONS.values())
        names += [f[0] for f in visitor_guide_data.FOOD] + [i for spec in guide_hubs.SPECS.values() for _k, _l, i in spec.get("styles", ())]
        self.assertEqual({n for n in names if n not in line_icons.ICONS}, set())

    def test_css_draws_them_and_keeps_the_pin_on_places(self):
        self.assertIn(line_icons.CSS, hub_theme.SITE_CSS)
        for k in line_icons.ICONS:
            self.assertRegex(line_icons.CSS, re.escape(f'.li-{k},[data-ph="{k}"]') + r"[^{]*\{--li:url\('data:image/svg\+xml,")
        for place in (".hub-venue-link::before", ".ch-near::before", ".mk-near-btn::before"):
            self.assertIn(place, line_icons.CSS)


if __name__ == "__main__":
    unittest.main()
