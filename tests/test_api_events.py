"""The API day files (which the event search reads) list each event once, like the pages."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402


class ApiEventsTest(unittest.TestCase):
    def test_one_record_per_event_with_its_rank(self):
        when = (datetime.now(timezone.utc) + timedelta(days=2)).replace(hour=23, minute=0, second=0, microsecond=0).isoformat()

        def feed(source, venue, title, **kw):
            return {"venue": source, "url": f"https://{source.lower()}.example/", "events": [
                {"name": title, "venue": venue, "date": when, "category": "music", "url": f"https://{source.lower()}.example/e/1", **kw}]}
        got = server._api_events([
            feed("Songkick", "The Sinclair", "Ada Lune"),
            feed("Sinclair", "The Sinclair", "Ada Lune: Winter Tour"),
            feed("Brattle", "Brattle Theatre", "The Thin Man", film_only=True)])
        self.assertEqual([e["venue"] for e in got], ["The Sinclair"])
        self.assertIn("_rank", got[0])


if __name__ == "__main__":
    unittest.main()
