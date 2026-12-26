"""North Cambridge has its own page and homepage filter; its places used to be on Porter Square's or on none."""
import unittest

import neighborhood_pages as N
import studio_list as L
import template as T


class NorthCambridge(unittest.TestCase):
    def test_page_ends_at_the_city_line(self):
        for place, lat, lng, want in (("CorePower Yoga, Fresh Pond", 42.39095, -71.13948, ["north-cambridge"]), ("2400 Mass Ave", 42.39703, -71.13002, ["north-cambridge"]),
                                      ("Cambridgepark Drive", 42.3952, -71.1447, ["north-cambridge"]), ("Toad", 42.3892, -71.1195, ["porter-square"]),
                                      ("Davis Square", 42.3967, -71.1223, ["davis-square"]), ("Teele Square", 42.4027, -71.1272, []), ("East Arlington", 42.4085, -71.1410, [])):
            self.assertEqual(N.areas_at(lat, lng), want, place)

    def test_studio_says_north_cambridge(self):
        _place, _address, _city, (lat, lng), *_rest = next(c for c in L.COREPOWER if c[0] == "Fresh Pond")
        self.assertEqual(L.hood_of(lat, lng), "North Cambridge")

    def test_homepage_filter(self):
        for venue, address, want in (("Tilde Cafe & Wine Bar", "2376 Massachusetts Ave, Cambridge", "north_cambridge"), ("Mix Bar & Kitchen", "50 Cambridgepark Drive, Cambridge", "north_cambridge"),
                                     ("Cambridge Public Library (O'Neill Branch)", "", "north_cambridge"), ("Toad", "1912 Massachusetts Ave, Cambridge", "porter_sq")):
            self.assertEqual(T.resolve_subarea("cambridge", {"name": "x", "venue": venue, "address": address}, {"address": address})[1], want, venue)
        self.assertEqual(N.areas_of({"name": "x", "venue": "Lizard Lounge"}), ["porter-square"])
        self.assertIn("north_cambridge", [slug for slug, _name, _icon in T.SUBAREAS_BY_CITY["cambridge"]])


if __name__ == "__main__":
    unittest.main()
