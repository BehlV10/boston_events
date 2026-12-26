"""Readers keep the name of whoever puts an event on (event["host"]), so people can follow a group and not only a venue."""
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import campfire
import scrapers

SOON = datetime.now(timezone.utc) + timedelta(days=3)


class Hosts(unittest.TestCase):
    def group_page(self, **event):
        state = {"Group:1": {"name": "Davis Square Runners"},
                 "Event:1": {"status": "ACTIVE", "eventType": "PHYSICAL", "title": "Tuesday run", "dateTime": SOON.isoformat(),
                             "eventUrl": "https://www.meetup.com/g/events/1/", **event}}
        page = json.dumps({"props": {"pageProps": {"__APOLLO_STATE__": state}}})
        with mock.patch.object(scrapers._SESSION, "get", return_value=mock.Mock(text=f'<script id="__NEXT_DATA__">{page}</script>')):
            return scrapers.scrape_meetup_group("https://www.meetup.com/g/events/", scrapers.UA_CHROME)[0]

    def test_meetup_group_page(self):
        self.assertEqual(self.group_page(group={"__ref": "Group:1"})["host"], "Davis Square Runners")
        self.assertNotIn("host", self.group_page())

    def test_luma_calendar_but_not_a_personal_one(self):
        def read(calendar):
            return scrapers._luma_entry_to_event({"event": {"name": "Supper", "start_at": SOON.isoformat(), "url": "x"}, "calendar": calendar}, datetime.now(timezone.utc))
        e = read({"name": "The Story Circus", "slug": "thestorycircus"})
        self.assertEqual((e["host"], e["host_url"]), ("The Story Circus", "https://lu.ma/thestorycircus"))
        self.assertNotIn("host", read({"name": "Personal"}))

    def test_posh_organizer(self):
        [e] = scrapers._posh_events_from_raw([{"url": "n", "title": "Night", "venueName": "Caveau", "startDate": SOON.isoformat(), "groupName": "Night Crew"}])
        self.assertEqual(e["host"], "Night Crew")

    def test_campfire_community(self):
        [e] = campfire.parse_campfire_map_objects([{"mapObjectType": "CA_EVENT", "event": {
            "id": "1", "name": "Raid hour", "eventTime": SOON.isoformat(), "address": "139 Tremont St, Boston, MA 02111, USA", "members": {"totalCount": 9},
            "mapObjectLocation": {"latitude": 42.3550, "longitude": -71.0656}, "club": {"name": "BOSTON Pokemon GO", "game": "PGO"}}}])
        self.assertEqual(e["host"], "BOSTON Pokemon GO")


if __name__ == "__main__":
    unittest.main()
