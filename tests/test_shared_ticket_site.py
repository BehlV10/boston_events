"""Two clubs round the corner from each other sell on posh.vip: one site and one hour don't make their nights one event."""
import unittest
from datetime import datetime, timedelta, timezone

import template


class SharedTicketSite(unittest.TestCase):
    def test_two_clubs_on_posh_stay_two_events(self):
        when = (datetime.now(timezone.utc) + timedelta(days=5)).replace(hour=3, minute=0, second=0, microsecond=0).isoformat()
        rows = lambda *es: [{"name": n, "date": when, "venue": v, "url": u} for n, v, u in es]  # noqa: E731
        dated, _, _ = template.group_by_date([
            {"venue": "bsmnt", "url": "https://posh.vip/g/bsmnt", "events": rows(("Em Donovan", "bsmnt", "https://posh.vip/e/em-donovan-3"))},
            {"venue": "Posh Boston", "url": "https://posh.vip/c/boston", "events": rows(("Supreme Island", "Hava Nightclub", "https://posh.vip/e/supreme-island-1"),
                                                    ("SUPREME ISLAND", "Hava", "https://posh.vip/e/supreme-island-2"))}])
        days = dated.values() if isinstance(dated, dict) else [d[1] for d in dated]
        self.assertEqual(sorted(e["name"].lower() for day in days for e in day), ["em donovan", "supreme island"])


if __name__ == "__main__":
    unittest.main()
