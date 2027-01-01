"""How strong a listing is as a pick, 0-100, for anything that has to choose a few events out of many:
the homepage's picks, the API day files' "rank" (which the connector reads) and the Reddit post tools.

The Boston copy of nyc_events/event_rank.py, with the same reasoning as the weekly roundups' own order
(event_roundups generate_roundup._rank_key): an editor's or roundup pick first, then a venue past roundups
keep choosing (roundup_venues.json, from scripts/roundup_venues.py), something that's on once over
something that's on every week, a venue's own page over a listing site, and no category better than
another apart from the few that sink (tours, cruises, tech). It knows nothing about how good a band is:
it sorts the pile, a person still makes the list.

    import event_rank
    event_rank.tag(dated)          # dated = [(day, events)], as template.group_by_date returns
    sorted(events, key=lambda e: -e.get("_rank", 0))
"""
import json
import math
import os
import re
from collections import defaultdict

BASE = 50
_CATEGORY = {"film": -7, "experiences": -8, "cruises": -8, "tech": -8, "dance class": -15}
_REPEAT = {"one-off": 0, "repeats": -6, "weekly": -15, "run": -20}

_CITY_RE = re.compile(r"(?i)\b(?:first night|fireworks|parade|procession|marathon)\b")


def venue_key(name):
    """"The Sinclair, Cambridge" and "Sinclair (Harvard Square)" as one place."""
    s = re.sub(r"\(.*?\)", " ", (name or "").lower()).split(",")[0]
    return re.sub(r"^the ", "", " ".join(re.findall(r"[^\W_]+", s)))


def _venue_posts():
    """{venue_key: roundup posts that picked something there} (scripts/roundup_venues.py)."""
    if not hasattr(_venue_posts, "_cache"):
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "roundup_venues.json"), encoding="utf-8") as f:
                _venue_posts._cache = json.load(f)
        except (OSError, ValueError):
            _venue_posts._cache = {}
    return _venue_posts._cache


def is_listing_site(source):
    """True for a listings site, ticket seller or keyword search rather than the venue's or organizer's own
    calendar (template._source_priority ranks those below 10)."""
    import template

    return template._source_priority(source) < 10


def _repeats(dated, weekly, runs):
    """{run_key: how often the listing comes round}, for those on more than one date."""
    import template

    dates = defaultdict(set)
    for _, events in dated:
        for e in events:
            if e.get("_time"):
                dates[template.run_key(e)].add(e["_time"].date())
    return {k: "run" if k in runs else "weekly" if k in weekly else "repeats" for k, ds in dates.items() if len(ds) > 1}


def new_venue(e):
    """True for a named place that no roundup has picked from yet. A list of picks keeps one spot for these."""
    key = venue_key(e.get("venue"))
    return bool(key) and key not in _venue_posts()


def score(e, repeat, highlight):
    s = BASE + _REPEAT[repeat] + _CATEGORY.get((e.get("category") or "").lower(), 0)
    if highlight:
        s += 30 if highlight.get("spotlight") else 25
        if repeat == "one-off" and _CITY_RE.search(e.get("name") or ""):
            s += 8   # the whole city is out for it, so it goes before a good night at one bar
    if not is_listing_site(e.get("_source_venue")):
        s += 5   # from the venue's or organizer's own calendar
    posts = _venue_posts().get(venue_key(e.get("venue")), 0)
    s += min(10, round(4 * math.log2(1 + posts)))   # 1 post: 4, 3: 8, 5 or more: 10. It was twice that: old favorites kept winning
    t = e["_time"]
    if e.get("_time_unknown") or not 11 <= t.hour <= 22:
        s -= 6
    return max(0, min(100, s))


def tag(dated):
    """Set e["_rank"] on every event of `dated` ([(day, events)]) that has a start time."""
    import template

    flat = [e for _, events in dated for e in events]
    runs = template.compute_runs(flat)
    # compute_recurring files events under (name, source, venue); here one key per (name, venue) is enough
    weekly = {(name, venue) for name, _source, venue in template.compute_recurring(dated)}
    repeats = _repeats(dated, weekly, runs)
    highlights = template._load_highlights()
    for e in flat:
        if e.get("_time"):
            e["_repeat"] = repeats.get(template.run_key(e), "one-off")
            e["_rank"] = score(e, e["_repeat"], template._get_event_highlight(e, highlights))


def rank_lookup(dated):
    """{(lowercased title, start minute): rank} for events tagged by tag(), so a list built from the raw
    feeds (the API day files) can carry the same rank."""
    out = {}
    for _, events in dated:
        for e in events:
            if e.get("_rank") is not None and e.get("_time"):
                k = _lookup_key(e)
                out[k] = max(out.get(k, 0), e["_rank"])
    return out


def _lookup_key(e):
    import export_api
    from scrapers import EASTERN

    t = export_api._start(e)
    if not t:
        return None
    return ((e.get("name") or "").strip().lower(), t.astimezone(EASTERN).strftime("%Y-%m-%dT%H:%M"))


def apply_ranks(events, lookup):
    """Set e["_rank"] on raw feed events from rank_lookup(); events that the pages dropped keep none."""
    for e in events:
        k = _lookup_key(e)
        if k in lookup:
            e["_rank"] = lookup[k]
