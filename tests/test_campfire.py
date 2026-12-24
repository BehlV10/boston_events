"""Unit tests for the Niantic Campfire (Pokémon GO Greater Boston) scraper."""

from datetime import datetime, timezone
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import campfire as C  # noqa: E402
import scrapers as S  # noqa: E402


NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def _make_obj(
    eid,
    name,
    start,
    lat,
    lng,
    *,
    end=None,
    address="",
    club_name="BOSTON Pokemon GO",
    game="PGO",
    going=10,
    mtype="CA_EVENT",
    is_ca=True,
    details="",
):
    return {
        "id": f"mo-{eid}",
        "mapObjectType": mtype,
        "event": {
            "id": eid,
            "name": name,
            "eventTime": start,
            "eventEndTime": end,
            "address": address,
            "details": details,
            "coverPhotoUrl": "https://example.com/cover.jpg",
            "createdByCommunityAmbassador": is_ca,
            "club": {"id": f"club-{club_name}", "name": club_name, "game": game},
            "members": {"totalCount": going},
            "mapObjectLocation": {"latitude": lat, "longitude": lng},
        },
    }


class CampfireBostonTests(unittest.TestCase):
    def test_parses_boston_harvard_salem_and_filters_outside_and_low_rsvp(self):
        objs = [
            # Harvard/Central PoGO meetup at Harvard Square
            _make_obj(
                "harvard-1",
                "Treecko Community Day Classic",
                "2027-01-02T19:00:00Z",
                42.3736,
                -71.1190,
                end="2027-01-02T22:00:00Z",
                address="Harvard Yard, Cambridge, MA, USA",
                club_name="Harvard/Central PoGO",
                going=85,
            ),
            # BOSTON Pokemon GO with raw coordinate address + double post (keep higher RSVP)
            _make_obj(
                "moakley-dup-low",
                "Reshiram Raid Hour @ Moakley",
                "2027-01-27T23:00:00Z",
                42.3247,
                -71.0512,
                address="42.324677, -71.051153",
                club_name="BOSTON Pokemon GO",
                going=11,
            ),
            _make_obj(
                "moakley-dup-high",
                "Reshiram Raid Hour @ Moakley",
                "2027-01-27T23:00:00Z",
                42.3247,
                -71.0512,
                address="42.324677, -71.051153",
                club_name="BOSTON Pokemon GO",
                going=15,
            ),
            # Salem meetup with leading emoji on address
            _make_obj(
                "salem-1",
                "Pokémon GO Charcadet Community Day",
                "2027-01-16T19:00:00Z",
                42.5212,
                -70.8958,
                address="🧙‍♀️Bewitched Sculpture, Salem Massachusetts, USA",
                club_name="Salem Pokémon Go",
                going=4,
            ),
            # Non-CA club with >= 2 going (stays)
            _make_obj(
                "revere-1",
                "Therian Trio Raid Hour",
                "2026-12-30T23:00:00Z",
                42.4079,
                -71.0132,
                address="Revere City Hall",
                club_name="Revere/Chelsea PoGO",
                going=3,
                mtype="EVENT",
                is_ca=False,
            ),
            # Non-CA club with 1 going (dropped)
            _make_obj(
                "solo-1",
                "Solo Walk",
                "2026-12-30T20:00:00Z",
                42.3554,
                -71.0638,
                address="Boston Common, Boston, MA",
                club_name="Solo Trainer",
                going=1,
                mtype="EVENT",
                is_ca=False,
            ),
            # Outside Greater Boston (Providence RI — dropped)
            _make_obj(
                "providence-1",
                "Providence Raid Hour",
                "2026-12-30T23:00:00Z",
                41.8240,
                -71.4128,
                address="Waterplace Park, Providence, RI",
                club_name="PVD PoGO",
                going=40,
            ),
            # Beyond 45-day horizon (dropped)
            _make_obj(
                "far-future",
                "Spring Hangout",
                "2027-04-20T12:00:00Z",
                42.2429,
                -70.8916,
                address="Lincoln Street, Hingham, MA, USA",
                club_name="Hingham Homies",
                going=5,
                mtype="EVENT",
                is_ca=False,
            ),
        ]

        events = C.parse_campfire_map_objects(objs, now=NOW)
        self.assertEqual(len(events), 4)

        by_url = {e["url"]: e for e in events}

        # Harvard/Central PoGO meetup
        hv = by_url["https://campfire.scopely.com/discover/meetup/harvard-1"]
        self.assertEqual(hv["name"], "Pokémon GO: Treecko Community Day Classic")
        self.assertEqual(hv["venue"], "Harvard Yard")
        self.assertEqual(hv["address"], "Harvard Yard, Cambridge, MA")
        self.assertEqual(hv["neighborhood"], "Harvard Square")
        self.assertEqual(hv["category"], "gaming")
        self.assertEqual(hv["price"], "Free")
        self.assertEqual(hv["end"], "2027-01-02T22:00:00+00:00")
        self.assertIn("Harvard/Central PoGO", hv["description"])

        # Raw coordinate address cleaned to @ Moakley (Boston), and duplicate collapsed to going=15
        mk = by_url["https://campfire.scopely.com/discover/meetup/moakley-dup-high"]
        self.assertNotIn("https://campfire.scopely.com/discover/meetup/moakley-dup-low", by_url)
        self.assertEqual(mk["venue"], "Moakley (Boston)")
        self.assertEqual(mk["neighborhood"], "Boston")
        self.assertNotIn("address", mk)
        self.assertIn("15 going", mk["description"])

        # Leading emoji stripped; title already mentions Pokémon GO so not double-prefixed
        sl = by_url["https://campfire.scopely.com/discover/meetup/salem-1"]
        self.assertEqual(sl["name"], "Pokémon GO Charcadet Community Day")
        self.assertEqual(sl["venue"], "Bewitched Sculpture")
        self.assertEqual(sl["address"], "Bewitched Sculpture, Salem Massachusetts")
        self.assertEqual(sl["neighborhood"], "Salem")

        # Non-CA club with 3 going kept
        rv = by_url["https://campfire.scopely.com/discover/meetup/revere-1"]
        self.assertEqual(rv["venue"], "Revere City Hall")
        self.assertEqual(rv["neighborhood"], "Revere")

    def test_fetch_combines_tile_grid_and_live_event_meetups(self):
        calls = []

        def fake_post(url, payload):
            calls.append(payload["query"])
            q = payload["query"]
            if "realityChannelMapObjectsInLatLngBounds" in q:
                sw = payload["variables"]["input"]["bounds"]["sw"]
                # Return a Moakley meetup in one tile
                if abs(sw["lat"] - 42.29) < 0.01 and abs(sw["lng"] - (-71.08)) < 0.01:
                    return {
                        "data": {
                            "realityChannelMapObjectsInLatLngBounds": [
                                _make_obj(
                                    "boston-1",
                                    "Tornadus Raid Hour",
                                    "2026-12-30T23:00:00Z",
                                    42.3245,
                                    -71.0514,
                                    address="450 Old Colony Avenue, Boston, MA, USA",
                                    going=28,
                                )
                            ]
                        }
                    }
                return {"data": {"realityChannelMapObjectsInLatLngBounds": []}}
            if "marketableCampfireLiveEvents" in q:
                return {
                    "data": {
                        "marketableCampfireLiveEvents": [
                            {
                                "id": "le-soon",
                                "eventName": "Tornadus Raid Hour",
                                "localStartTime": "2026/12/30 18:00:00",
                                "localEndTime": "2026/12/30 20:00:00",
                            },
                            {
                                "id": "le-too-far",
                                "eventName": "Way Future Event",
                                "localStartTime": "2027/06/01 18:00:00",
                                "localEndTime": "2027/06/01 20:00:00",
                            },
                        ]
                    }
                }
            if "meetupMapObjectsByLiveEventIdInLatLngBounds" in q:
                self.assertEqual(payload["variables"]["input"]["liveEventId"], "le-soon")
                return {
                    "data": {
                        "meetupMapObjectsByLiveEventIdInLatLngBounds": {
                            "mapObjects": [
                                _make_obj(
                                    "revere-live",
                                    "Therian Trio Raid Hour",
                                    "2026-12-30T23:00:00Z",
                                    42.4079,
                                    -71.0132,
                                    address="Revere City Hall",
                                    club_name="Revere/Chelsea PoGO",
                                    going=3,
                                    mtype="EVENT",
                                    is_ca=False,
                                )
                            ]
                        }
                    }
                }
            raise AssertionError(f"Unexpected query: {q}")

        events = C.fetch_campfire_boston(fake_post, now=NOW)
        # 16 grid tiles + 1 live-events list + 1 in-window live event = 18 calls
        self.assertEqual(len(calls), 18)
        urls = {e["url"] for e in events}
        self.assertEqual(
            urls,
            {
                "https://campfire.scopely.com/discover/meetup/boston-1",
                "https://campfire.scopely.com/discover/meetup/revere-live",
            },
        )

    def test_registered_in_discovered_sources_and_venues(self):
        self.assertIn("campfire", S.GENERIC_SCRAPERS)
        hits = [v for v in S.VENUES if v["name"] == "Niantic Campfire (Pokémon GO Greater Boston)"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["default_category"], "gaming")


if __name__ == "__main__":
    unittest.main()
