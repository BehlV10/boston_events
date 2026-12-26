"""Who puts an event on: a Meetup group, a Posh or Eventbrite organizer, a Luma calendar, a Pokémon GO community.
A venue is where; a host is who, and can be followed the same way on /my-venues/ ("g:<slug>" in follow_pages.py).

Readers that know the organizer put its name in event["host"] (and its page in event["host_url"]). For the rest it's read
off the listing or its source. Copies of one event from several sources keep all their hosts (template._merge_duplicates).
Hosts that are the venue itself are left out: the venue is what people follow then.
"""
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


def hosts_of(e, source=None):
    """{slug: (name, link)} for one listing of a source ({"venue", "url"}). A Meetup group goes by its address on Meetup,
    which stays when the group renames itself."""
    out, source = {}, source or {}
    name, url = e.get("host"), str(e.get("url") or "")
    m = _MEETUP.search(url)
    if m:
        slug = m.group(1).lower()
        _add(out, slug_of(slug.replace("_", "-")), name or ("" if _NO_NAME.match(slug) else _words_of(slug)), f"https://www.meetup.com/{m.group(1)}/")
    elif name:
        _add(out, slug_of(name), name, e.get("host_url"))
    elif _CAMPFIRE.match(str(e.get("description") or "")):
        club = _CAMPFIRE.match(e["description"]).group(1)
        _add(out, slug_of(club), club)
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
