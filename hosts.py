"""Who puts an event on: a Meetup group, a Posh or Eventbrite organizer, a Luma calendar, a Pokémon GO community.
A venue is where; a host is who, and can be followed the same way on /following/ ("g:<slug>" in follow_pages.py).

Readers that know the organizer put its name in event["host"] (and its page in event["host_url"]). For the rest it's read
off the listing or its source. Copies of one event from several sources keep all their hosts (template._merge_duplicates).
Hosts that are the venue itself are left out: the venue is what people follow then.

A group with nothing coming up can be found and followed too (with_quiet). We know of it because we had events of it in the
last year (PATH, which the scrape keeps between runs), because its page is one of our sources, or from known_groups.json,
kept by hand: {slug: {"name", "url", "line", "campfire"}}. "campfire" is a word in the name of its club on Niantic Campfire,
so its events are found even if the club is spelled another way there.
"""
import json
import os
import re
import unicodedata

_MEETUP = re.compile(r"(?i)//(?:www\.)?meetup\.com/([\w-]{3,80})/events/")
_EVENTBRITE = re.compile(r"(?i)eventbrite\.com/(?:api/v3/organizers|o)/(?:[\w-]*?-)?(\d{6,})(?:[/?#]|$)")
_CAMPFIRE = re.compile(r"^Hosted by (.{2,80}?) on Niantic Campfire")
_NOT_A_HOST = {"personal", "events", "event", "boston", "greater-boston", "cambridge", "somerville", "brookline", "massachusetts", "private",
               "organizer", "host", "tba", "n-a", "none", "eventbrite", "meetup", "luma", "posh"}
_CAPS = {"ma", "mit", "bu", "bpl", "jp", "lgbtq", "lgbt", "bipoc", "dj", "ai", "usa", "rpg", "ux"}
_NO_NAME = re.compile(r"meetup-group-[a-z]{8}$")   # a Meetup group that never picked an address: its name isn't in it
MAX_HOSTS = 3
_HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(_HERE, ".cache", "venues", "_known_groups.json")
BY_HAND = os.path.join(_HERE, "known_groups.json")
FORGET_DAYS = 365
_CALENDAR = re.compile(r"(?i)//(?:www\.)?meetup\.com/")   # sources that are a group's own page. An Eventbrite organizer is often the venue.


def slug_of(name):
    t = "".join(c for c in unicodedata.normalize("NFKD", str(name or "")) if not unicodedata.combining(c)).lower()
    t = re.sub(r"['’]", "", t.replace("&", " and "))
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:80].strip("-")


def _words_of(slug):
    return " ".join(w.upper() if w in _CAPS else w[:1].upper() + w[1:] for w in slug.replace("_", "-").split("-") if w)


def _add(out, slug, name, url=""):
    name = " ".join(str(name or "").split())[:80].strip()
    if len(slug) >= 3 and name and slug not in _NOT_A_HOST and slug not in out and len(out) < MAX_HOSTS:
        out[slug] = (name, url or "")


def _load(path):
    """{slug: {...}} from a file of groups, {} when there's none or it's broken."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {s: r for s, r in data.items() if isinstance(r, dict) and r.get("name")}
    except (OSError, ValueError, AttributeError):
        return {}


def _club_slug(club, path=None):
    """A Campfire club's slug: its own name, unless known_groups.json has it under another."""
    words = set(slug_of(club).split("-"))
    return next((s for s, r in _load(path or BY_HAND).items() if r.get("campfire") in words), slug_of(club))


def hosts_of(e, source=None):
    """{slug: (name, link)} for one listing of a source ({"venue", "url"}). A Meetup group goes by its address on Meetup,
    which stays when the group renames itself."""
    out, source = {}, source or {}
    name, url = e.get("host"), str(e.get("url") or "")
    for group, link in e.get("host_groups") or ():   # a reader that names more than one (Volo: the sport, and Volo)
        _add(out, slug_of(group), group, link)
    if out:
        return out
    m = _MEETUP.search(url)
    if m:
        slug = m.group(1).lower()
        _add(out, slug_of(slug.replace("_", "-")), name or ("" if _NO_NAME.match(slug) else _words_of(slug)), f"https://www.meetup.com/{m.group(1)}/")
    elif name:
        _add(out, _club_slug(name) if "campfire" in url else slug_of(name), name, e.get("host_url"))
    elif _CAMPFIRE.match(str(e.get("description") or "")):
        club = _CAMPFIRE.match(e["description"]).group(1)
        _add(out, _club_slug(club), club)
    else:
        m = _EVENTBRITE.search(str(source.get("url") or ""))
        if m:
            club = re.sub(r"\s*\([^()]*\)\s*$", "", str(source.get("venue") or ""))
            _add(out, slug_of(club), club, f"https://www.eventbrite.com/o/{m.group(1)}")
    return out


def merge(match, e):
    """Another copy of the same event: its hosts too."""
    for slug, (name, url) in (e.get("_hosts") or {}).items():
        _add(match.setdefault("_hosts", {}), slug, name, url)


def group_index(dated, venues):
    """{slug: {"slug", "name", "url", "events", "also"}} of hosts with events coming up, and e["_groups"] = [(slug, name)] on each event.
    One name for a group: the one most of its events have. "bostonfrisbee" on Meetup and "Boston Frisbee" on
    Eventbrite are one group: "also" has the slugs that lost out, which keep working for whoever follows them."""
    from collections import Counter

    import auto_venues
    import seo

    out, names = {}, {}
    for e in seo._upcoming(dated, live=True):
        e.pop("_groups", None)
        if e.get("film_only") or not e.get("_hosts") or e.get("sold_out"):
            continue
        for slug, (name, url) in e["_hosts"].items():
            at = venues.get(e.get("_venue_slug")) or {}
            if slug in venues or f"the-{slug}" in venues or auto_venues._key_words(name) in (auto_venues._key_words(at.get("name")), auto_venues._key_words(e.get("venue"))):
                continue   # the venue itself
            g = out.setdefault(slug, {"slug": slug, "name": name, "url": url, "events": []})
            g["events"].append(e)
            g["url"] = g["url"] or url
            names.setdefault(slug, Counter())[name] += 1
    same = {}
    for slug in out:
        same.setdefault(slug.replace("-", ""), []).append(slug)
    for slugs in same.values():
        first, *rest = sorted(slugs, key=lambda s: (-len(out[s]["events"]), s))
        out[first]["also"] = rest
        for s in rest:
            have = {id(e) for e in out[first]["events"]}
            out[first]["events"] = sorted(out[first]["events"] + [e for e in out[s]["events"] if id(e) not in have], key=lambda e: e["_time"])
            names[first].update(names[s])
            del out[s]
    for slug, g in out.items():
        g["name"] = max(names[slug], key=lambda n: (" " in n, names[slug][n]))
        for e in g["events"]:
            e.setdefault("_groups", []).append((slug, g["name"]))
    return out


def _from_source(r):
    """{slug: {"name", "url"}} for a source that is a group's own page and has nothing listed now."""
    if r.get("events") or r.get("error") or not _CALENDAR.search(str(r.get("url") or "")):
        return {}
    label = re.sub(r"\s*\([^()]*\)\s*$", "", re.sub(r"^Meetup:\s*", "", str(r.get("venue") or "")))
    label = "" if label.startswith("Meetup group:") else label   # only its address: hosts_of makes a name of that
    return {s: {"name": name, "url": url} for s, (name, url) in hosts_of({"url": r["url"], "host": label}).items()}


def with_quiet(groups, venues, sources, today, path=None, by_hand=None):
    """group_index's groups and the ones we know that have nothing coming up ("events": []), and remembers the former for
    next time. `sources` are the scraped sources ({"venue", "url", "events"}), `today` an ISO date."""
    from datetime import date

    import follow_pages

    path = path or PATH
    limit = date.fromisoformat(today).toordinal() - FORGET_DAYS
    seen = {s: r for s, r in _load(path).items() if date.fromisoformat(r.get("seen") or today).toordinal() >= limit}
    for slug, g in groups.items():
        for s in [slug, *g.get("also", ())]:   # an address that lost out keeps working too
            seen[s] = {"name": g["name"], "url": g["url"], "line": follow_pages.group_line(g), "seen": today}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(path + ".tmp", path)

    known = {}
    for r in sources or ():
        known.update(_from_source(r))
    known = {**known, **_load(by_hand or BY_HAND), **seen}
    out = {s: dict(g, also=list(g.get("also", ()))) for s, g in groups.items()}
    places = follow_pages.known_slugs() | set(venues)
    same = {s.replace("-", ""): s for s in out}
    for slug, r in sorted(known.items(), key=lambda x: (x[1].get("seen") or "", x[0]), reverse=True):
        if slug in out or slug in places or f"the-{slug}" in places:
            continue
        first = same.setdefault(slug.replace("-", ""), slug)
        if first != slug:   # the same group under another address
            if slug not in out[first]["also"]:
                out[first]["also"].append(slug)
            continue
        out[slug] = {"slug": slug, "name": r["name"], "url": r.get("url") or "", "line": r.get("line") or "", "events": [], "also": []}
    return out
