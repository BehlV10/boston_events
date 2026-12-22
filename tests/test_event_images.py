import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import comedy_hub
import market_images
import scrapers


class EventImageExtractionTests(unittest.TestCase):
    def test_pick_aeg_image_prefers_real_media_over_defaults(self):
        ev = {
            "media": {
                "81": {"file_name": "https://s.axs.com/axs/bundles/aegaxs/images/defaults/1/1_1770_580.png"},
                "17": {"file_name": "https://images.discovery-prod.axs.com/2026/01/show_17.jpg"},
            }
        }
        self.assertEqual(
            scrapers._pick_aeg_image(ev),
            "https://images.discovery-prod.axs.com/2026/01/show_17.jpg",
        )

    def test_pick_aeg_image_skips_defaults_only(self):
        ev = {
            "media": {
                "81": {"file_name": "https://s.axs.com/axs/bundles/aegaxs/images/defaults/1/1_1770_580.png"},
            }
        }
        self.assertIsNone(scrapers._pick_aeg_image(ev))

    def test_jsonld_event_to_entry_extracts_image(self):
        ev = {
            "name": "Test Show",
            "startDate": "2026-12-25T20:00:00-05:00",
            "url": "/shows/test",
            "image": ["https://example.com/poster.jpg"],
        }
        entry = scrapers._jsonld_event_to_entry(ev, "https://example.com")
        self.assertEqual(entry.get("image"), "https://example.com/poster.jpg")

    def test_luma_entry_to_event_extracts_cover_url(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        entry = {
            "event": {
                "name": "Boston Indie Night",
                "start_at": "2026-12-25T23:00:00Z",
                "url": "boston-indie",
                "cover_url": "https://images.lumacdn.com/uploads/test/cover.jpg",
                "geo_address_info": {"mode": "shown", "address": "123 Boylston St", "city": "Boston"},
                "coordinate": {"latitude": 42.35, "longitude": -71.07},
            },
            "calendar": {"name": "Boston Music"},
        }
        out = scrapers._luma_entry_to_event(entry, now)
        self.assertIsNotNone(out)
        self.assertEqual(out.get("image"), "https://images.lumacdn.com/uploads/test/cover.jpg")

    def test_posh_events_from_raw_extracts_image_url(self):
        now = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        raw = [
            {
                "id": "p1",
                "url": "boston-party",
                "title": "Late Night House",
                "venueName": "Hava Nightclub",
                "startDate": "2026-12-22T03:00:00Z",
                "endDate": "2026-12-22T07:00:00Z",
                "timezone": "America/New_York",
                "groupName": "Night Crew",
                "minTicketPrice": 20,
                "imageUrl": "https://images.posh.vip/originals/abc123",
            }
        ]
        evs = scrapers._posh_events_from_raw(raw, now=now)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].get("image"), "https://images.posh.vip/originals/abc123")

    def test_meetup_find_events_resolves_featured_photo(self):
        state = {
            "PhotoInfo:42": {
                "__typename": "PhotoInfo",
                "highResUrl": "https://secure.meetupstatic.com/photos/event/highres_42.jpeg",
            },
            "Group:1": {"name": "Boston Jam"},
            "Event:99": {
                "title": "Acoustic Jam",
                "eventUrl": "https://www.meetup.com/boston-jam/events/99/",
                "group": {"__ref": "Group:1"},
                "featuredEventPhoto": {"__ref": "PhotoInfo:42"},
            },
        }
        html = f'<script id="__NEXT_DATA__">{json.dumps({"props": {"pageProps": {"__APOLLO_STATE__": state}}})}</script>'
        found = scrapers._meetup_find_events(html)
        self.assertEqual(len(found), 1)
        self.assertEqual(
            found[0][0].get("_resolved_image"),
            "https://secure.meetupstatic.com/photos/event/highres_42.jpeg",
        )


class HubImagePropagationTests(unittest.TestCase):
    def test_all_hub_profiles_prefer_featured_images(self):
        for kind in ("comedy", "music", "edm", "markets", "kids", "theater", "free", "college", "highlights"):
            self.assertTrue(
                comedy_hub.PROFILES[kind].get("feat_prefer_image"),
                f"{kind} profile should set feat_prefer_image=True",
            )

    def test_cached_image_reads_cache_without_network(self):
        fake_cache = {"https://example.com/ev": {"image": "https://cdn.example.com/a.jpg", "checked": "2026-12-21"}}
        with mock.patch.object(market_images, "_load_cache", return_value=fake_cache):
            self.assertEqual(market_images.cached_image("https://example.com/ev"), "https://cdn.example.com/a.jpg")
            self.assertEqual(market_images.cached_image("https://example.com/miss"), "")

    def test_music_hub_propagates_cached_and_title_images_to_list_cards(self):
        t1 = datetime.now(comedy_hub.EASTERN) + timedelta(days=1)
        t2 = t1 + timedelta(days=1)
        events = [
            {
                "name": "The Midnight Quartet",
                "venue": "The Sinclair",
                "url": "https://example.com/show-1",
                "image": "https://cdn.example.com/midnight.jpg",
                "_time": t1,
                "category": "music",
            },
            {
                "name": "The Midnight Quartet | Night 2",
                "venue": "The Sinclair",
                "url": "https://example.com/show-2",
                "_time": t2,
                "category": "music",
            },
            {
                "name": "Cached Photo Band",
                "venue": "Club Passim",
                "url": "https://example.com/cached-show",
                "_time": t2,
                "category": "music",
            },
        ]
        fake_cache = {
            "https://example.com/cached-show": {"image": "https://cdn.example.com/cached.jpg", "checked": "2026-12-21"}
        }
        files_out = {}
        with mock.patch.object(market_images, "_load_cache", return_value=fake_cache):
            comedy_hub.render_body(events, kind="music", files_out=files_out)
        payload = json.loads(files_out[comedy_hub.DATA_FILE])
        by_title = {s["t"]: s.get("i") for s in payload["shows"]}
        self.assertEqual(by_title["The Midnight Quartet"], "https://cdn.example.com/midnight.jpg")
        self.assertEqual(by_title["The Midnight Quartet | Night 2"], "https://cdn.example.com/midnight.jpg")
        self.assertEqual(by_title["Cached Photo Band"], "https://cdn.example.com/cached.jpg")


if __name__ == "__main__":
    unittest.main()
