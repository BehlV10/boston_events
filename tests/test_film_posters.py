import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import film_posters as fp  # noqa: E402


def page(title, desc, img="https://upload.wikimedia.org/x.jpg", asked=None, disambig=False):
    p = {"title": title, "description": desc, "_asked": asked or title, "thumbnail": {"source": img + "?utm=1"}}
    if disambig:
        p["pageprops"] = {"disambiguation": ""}
    return p


class WantedTitles(unittest.TestCase):
    def test_year_and_format_tags(self):
        self.assertEqual(fp._wanted("Tales from the Crypt (1972)"),
                         ["Tales from the Crypt (1972 film)", "Tales from the Crypt (film)", "Tales from the Crypt"])
        self.assertEqual(fp._wanted("The Lord of the Rings: The Fellowship of the Ring (35mm)")[-1],
                         "The Lord of the Rings: The Fellowship of the Ring")

    def test_series_label_and_current_release(self):
        asked = fp._wanted("Movie Monday: Pygmalion")
        self.assertIn("Pygmalion (film)", asked)
        self.assertNotIn("The Return (film)", fp._wanted("Twin Peaks: The Return (Part 1 & 2)"))
        self.assertIn("Hexed (2026 film)", fp._wanted("Hexed", current=True, this_year=2026))
        self.assertNotIn("Hexed (2026 film)", fp._wanted("Hexed"))


class PickPoster(unittest.TestCase):
    def test_first_film_page_wins_and_query_is_stripped(self):
        pages = [page("Chinatown", "Neighborhood in a city"), page("Elf (film)", "2003 film by Jon Favreau")]
        self.assertEqual(fp.pick_poster(pages, ["Elf (film)", "Elf"]), "https://upload.wikimedia.org/x.jpg")

    def test_ambiguous_and_non_films_get_nothing(self):
        pages = [page("Dune (film)", "Topics referred to by the same term", disambig=True),
                 page("Dune", "1965 novel by Frank Herbert"),
                 page("Twin Peaks", "American television series")]
        self.assertEqual(fp.pick_poster(pages, ["Dune (film)", "Dune"]), "")
        self.assertEqual(fp.pick_poster(pages, ["Twin Peaks"]), "")

    def test_commons_cast_photo_is_not_a_poster(self):
        actor = page("Bhogi (film)", "2026 Telugu film", img="https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Actor.jpg/500px-Actor.jpg")
        old = page("Eraserhead", "1977 film by David Lynch", img="https://upload.wikimedia.org/wikipedia/commons/4/4f/Eraserhead_poster.jpg")
        self.assertEqual(fp.pick_poster([actor], ["Bhogi (film)"]), "")
        self.assertTrue(fp.pick_poster([old], ["Eraserhead"]))

    def test_redirected_title_counts_as_asked(self):
        pages = [page("The Polar Express (film)", "2004 film by Robert Zemeckis", asked="Polar Express (film)")]
        self.assertTrue(fp.pick_poster(pages, ["Polar Express (film)"]))


class CacheAndFill(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        self.tmp.write("{}")
        self.tmp.close()
        self.patches = [mock.patch.object(fp, "CACHE_PATH", self.tmp.name), mock.patch.object(fp, "_cache", None),
                        mock.patch.object(fp.time, "sleep", lambda s: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        os.unlink(self.tmp.name)

    def test_refresh_caches_hits_and_misses_then_fill_uses_them(self):
        evs = [{"name": "Eraserhead (35mm)"}, {"name": "Holiday Wreath Making Workshop"}]
        with mock.patch.object(fp, "_lookup_batch",
                               return_value={"Eraserhead (35mm)": "https://img/e.jpg",
                                             "Holiday Wreath Making Workshop": ""}) as look:
            self.assertEqual(fp.refresh(evs, today=date(2026, 11, 29)), 1)
            fp.refresh(evs, today=date(2026, 12, 1))   # nothing new: no second request
        self.assertEqual(look.call_count, 1)
        fp.fill(evs)
        self.assertEqual(evs[0]["image"], "https://img/e.jpg")
        self.assertNotIn("image", evs[1])

    def test_own_picture_beats_wikipedia(self):
        fp._load()["vertigo"] = {"url": "https://img/wiki.jpg", "checked": "2026-11-29"}
        evs = [{"name": "Vertigo", "image": "https://cinema/own.jpg"}, {"name": "VERTIGO (70mm)"}]
        fp.fill(evs)
        self.assertNotIn("image", evs[1])   # film_hub shares the cinema's own picture instead

    def test_rate_limit_stops_and_keeps_rest_for_later(self):
        evs = [{"name": f"Film {i}"} for i in range(20)]
        with mock.patch.object(fp, "_lookup_batch", side_effect=fp.RateLimited()):
            self.assertEqual(fp.refresh(evs), 0)
        self.assertEqual(fp._load(), {})


if __name__ == "__main__":
    unittest.main()
