"""After copies of an event are merged, each card must still be at its own venue.

Two listings of one event can name different branches, or one can carry a venue's old address: on Dec 28, 2026 a Bay Ridge
party took a comedy club's Upper East Side pin, and on Jan 1, 2027 a show at New York Comedy Club's Upper West Side room
was listed at the 24th Street one. Same file in nyc_events and boston_events."""

import re
import unicodedata

NEAR_KM = 0.3
_FILLER = frozenset("the at and of in on ny nyc ma usa us united states new york city".split())
_KEEP = ("venue", "address", "lat", "lng", "neighborhood", "locality", "postal_code")


def _words(venue):
    text = unicodedata.normalize("NFKD", venue or "").encode("ascii", "ignore").decode().lower().replace("'", "")
    return frozenset(w for w in re.findall(r"[a-z0-9]+", text) if w not in _FILLER)


def _key(e):
    return (e.get("url") or "").split("#")[0].rstrip("/")


def _km(a, b):
    return (((a[0] - b[0]) * 111.2) ** 2 + ((a[1] - b[1]) * 84.0) ** 2) ** 0.5


def _point(e, locate):
    g = locate(e)
    try:
        return (float(g["lat"]), float(g["lng"])) if g else None
    except (KeyError, TypeError, ValueError):
        return None


def places_before(listings, locate):
    """What each listing says about its place. Take this before merging: merging changes the listings."""
    return [(_key(e), _words(e.get("venue")), _point(e, locate), {k: e[k] for k in _KEEP if e.get(k)})
            for e in listings if e.get("venue") and not e.get("_venue_unknown")]


def keep_own_places(cards, before, locate, forget=()):
    """Put back the place of a card that a merge moved away from its own venue. Returns [(name, venue)] put back.

    A card stays where it is when a listing that names the venue more exactly ("Book Club Bar - Bushwick" for "Book Club Bar")
    is there too: a shop's calendar gives its main address for every branch."""
    by_url = {}
    for key, words, point, place in before:
        if key and words and point:
            by_url.setdefault(key, []).append((words, point, place))
    moved = []
    for card in cards:
        words = _words(card.get("venue"))
        own = [(p, place) for w, p, place in by_url.get(_key(card), ()) if w == words]
        here = _point(card, locate) if own else None
        if not here or any(_km(here, p) <= NEAR_KM for p, _ in own):
            continue
        if any(words < w and p and _km(here, p) <= NEAR_KM for _, w, p, _ in before):
            continue
        for k in _KEEP:
            card.pop(k, None)
        card.update(own[0][1])
        for k in forget:
            card.pop(k, None)
        moved.append((card.get("name"), card.get("venue")))
    return moved
