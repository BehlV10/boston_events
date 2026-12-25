"""A small week of listings for the neighborhood tests: four events in Davis Square, one in Porter Square, one in Jamaica Plain."""
from datetime import datetime, timedelta

from scrapers import EASTERN

SITE = "https://www.wickedbostonevents.com"


def _day_at(days, hour):
    return (datetime.now(EASTERN) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


def _sample():
    by = {}
    for name, when, venue, category in (
            *((f"Webster Show {i}", _day_at(i + 1, 20), "The Burren", "music") for i in range(3)),
            ("Tompkins Market", _day_at(2, 11), "Somerville Theatre", "markets"),
            ("Screening Talk", _day_at(2, 19), "Midway Cafe", "film"),
            ("Bowery Show", _day_at(1, 20), "Lizard Lounge", "music"),
            ("Next Month", _day_at(20, 20), "The Burren", "music")):
        by.setdefault(when.date(), []).append({"name": name, "_time": when, "date": when.isoformat(), "venue": venue, "category": category,
                                               "url": "https://x.example/" + name.lower().replace(" ", "-")})
    return sorted(by.items())
