"""Which events belong on /edm/ and their music style: electronic nights only (house, techno, trance, bass, drum & bass,
hardstyle...). comedy_hub.py draws the page (profile "edm"), the same layout as /comedy/ and /music/. Every other kind of
dance party is on /dance-parties/ (dance_hub.py), which lists these too.

Feeds call every club night "electronic", so that word alone counts for nothing here. A night is in when something says which
electronic music it plays: the genres its source gives (Resident Advisor, 19hz), its title, a DJ we know (dj_genres.json), its
own description, or a room that books nothing else.
"""
import re
from datetime import datetime

import dance_hub
import dance_parties

CARD_LIMIT = 1500
STYLES = (("house", "House", "music"), ("techhouse", "Tech house", "music"), ("techno", "Techno & hard dance", "music"),
          ("bass", "Dubstep & bass", "music"), ("dnb", "Drum & bass, garage", "music"), ("edm", "EDM & trance", "music"),
          ("synth", "Synthpop & indie dance", "music"), ("electronic", "Other electronic", "music"))

# What a genre field says ("Tech House", "midtempo bass/dubstep"). Read in this order: "tech house" is house, "hard techno" techno.
_TAGS = [(k, re.compile(rx, re.I)) for k, rx in (
    ("techhouse", r"\btech[- ]house\b"),
    ("house", r"\bhouse\b|\bdeep tech\b"),
    ("dnb", r"\bdrum ?(?:&|and|n) ?bass\b|\bd&b\b|\bdnb\b|\bjungle\b|\bgarage\b|\bukg\b|\bbreak(?:s|beats?|core)\b|\bfootwork\b"),
    ("techno", r"\btechno\b|\bhard(?:core|groove| ?dance|style)\b|\bgabber\b|\bacid\b"),
    ("bass", r"\bbass\b|\bdubstep\b|\briddim\b|\bmidtempo\b|\btrap/downtempo\b"),
    ("edm", r"\bedm\b|\btrance\b|\bbig room\b(?! (?:techno|house))|\bpsy\w*\b|\beurodance\b|\bfuture rave\b"),
    ("synth", r"\bsynth[- ]?pop\b|\bindie[- ]dance\b"),
    ("electronic", r"\belectro(?:nic|nica)?\b|\bidm\b|\bminimal\b|\brave\b|\bdowntempo\b|\bleftfield\b"),
)]
# The same said in a sentence, where "house", "garage", "jungle" and "acid" are mostly other things
_HOUSE = (r"\b(?:(?:tech|deep|afro|acid|bass|progressive|melodic|funky|soulful|disco|electro|minimal|organic|vocal|latin|chicago|future|slap)[- ]house|"
          r"house (?:music|beats|classics|grooves|dj)|house (?:&|and|x|/|\+) (?:techno|tech|garage|disco)|(?:techno|garage|trance)(?:,| ?&| ?/| and| x) house)\b")
_WORDS = [(k, re.compile(rx, re.I)) for k, rx in (
    ("techhouse", r"\btech[- ]house\b"),
    ("house", _HOUSE),
    ("dnb", r"\b(?:drum ?(?:&|and|n|'n'?) ?bass|d&b|dnb|breakbeat|breakcore|uk garage|ukg|speed garage)\b"),
    ("techno", r"\b(?:techno|hardgroove|hardstyle|gabber|hard dance)\b"),
    ("bass", r"\b(?:dubstep|riddim|(?:future|heavy|melodic) bass|bass music)\b"),
    ("edm", r"\b(?:edm|psytrance|trance (?:music|night|party|classics|dj)|(?:uplifting|vocal|progressive|goa) trance|future rave|eurodance)\b"),
    ("electronic", r"\b(?:electronic (?:dance )?(?:music|beats|duo|producer|night|artist)|electronica|livecode|chiptune)\b"),
)]
_RAVE = re.compile(r"(?i)\brave\b")
_DJ = re.compile(r"(?i)\bdjs?\b|\bdance ?floor\b|\bb2b\b")
_ELECTRONIC_ACT = re.compile(r"(?i)\belectronic (?:music )?(?:duo|trio|producer|artist|act|project|dj)\b")

# Rooms that book nothing else, by their own calendars: bsmnt ("underground house & tech house") and Bijou's ticketed DJs
_ELECTRONIC_ROOMS = re.compile(r"(?i)^(?:bsmnt|bijou\b)")
# Calendars of electronic music only: a night they list without a genre is still one
_ELECTRONIC_SOURCES = re.compile(r"(?i)^(?:resident advisor|19hz)")
_HOLIDAY_PARTY = re.compile(r"(?i)\bnew year|\bnye\b|\bnoche vieja\b|\bthanksgiving eve\b|\bhalloween\b|\bxmas\b|\bchristmas\b|\bnaughty\b")
_NAMES_AN_ACT = re.compile(r"(?i)\bw/|\bwith\b|\bft\b|\bfeat|\bb2b\b|\bpresents?\b|\s\+\s|\bdj\b")
_CLUBS = re.compile(r"(?i)^(?:bsmnt|bijou|the grand boston|m[eé]moire|big night live|spy bar|studio b\b|royale|descent|caveau|sowa power)|\btba\b|\bsecret\b")
_WEEKLY = re.compile(r"(?i)\b(?:mon|tues|wednes|thurs|fri|satur|sun)days?\b|\bguest ?list\b|\blist\b")
_OTHER_SOUNDS = ("latin", "caribbean", "afro", "hiphop", "bollywood", "kpop", "arabic", "pop", "emo", "goth", "social")
_BRUNCH_OR_CLASS = re.compile(r"(?i)\b(?:brunch|yoga|pilates|class|workshop|lesson)\b")
# A name the genre lists mix up with someone else: the Boston funk band, not the UK bass producer Addison Groove
_NOT_THEM = re.compile(r"(?i)^addison groove project\b")
# Synth bands whose seller names no genre
_SYNTH_ACTS = re.compile(r"(?i)\b(?:ladytron|chvrches)\b")
_CATEGORIES = ("clubbing", "music", "dance", "party", "other", "food", "community", "")


def _reads(patterns, text):
    """Style keys in the order the text names them."""
    found = [(m.start(), i, k) for i, (k, rx) in enumerate(patterns) if (m := rx.search(text))]
    return [k for _at, _i, k in sorted(found)]


def _others(text):
    """Genres named that aren't electronic."""
    text = dance_hub._NOT_GENRE.sub(" ", text)
    return [k for k, _l, rx in dance_hub._GENRES if k in _OTHER_SOUNDS and rx.search(text)]


def styles_of(e):
    """Style keys, the main one first; [] when nothing says the night is electronic."""
    title = re.sub(r"\s+", " ", e.get("name") or e.get("title") or "").strip()
    venue, source = (e.get("venue") or "").strip(), e.get("_source_venue") or ""
    tags = e.get("music_tags") or []
    tags = [t for part in ([tags] if isinstance(tags, str) else tags) for t in [str(part).strip()] if t]
    named = _reads(_WORDS, title)
    if _RAVE.search(title) and not named:
        named = ["electronic"]
    others = _others(title)
    known = [k for k in dance_hub.known_djs(title) if k in dance_hub.ELECTRONIC]
    if _SYNTH_ACTS.search(title):
        return ["synth"]
    if tags:
        # "Pop/EBM", "hip-hop/pop/EDM": a source's first genre is the night's main one (nobody adds "trance" to a pop night)
        parts = [p for t in tags for p in re.split(r"\s*/\s*(?!downtempo)", t) if p.strip()] or [""]
        first = _reads(_TAGS, next((p for p in parts if re.search(r"(?i)\btrance\b|\bindie[- ]dance\b", p)), parts[0]))
        if first:
            return list(dict.fromkeys(first[:1] + [k for p in parts for k in _reads(_TAGS, p)[:1]]))
        return known or ([] if others else named)
    if known:
        return known
    if named:
        return [] if others else named   # "Top 40, EDM & Hip Hop" is a bit of everything
    text = f"{e.get('description') or ''} {e.get('about') or ''}"[:900]
    said = _reads(_WORDS, text)
    if said and not others:
        cat = (e.get("category") or "").lower()
        if cat in ("clubbing", "dance", "party") or _ELECTRONIC_ACT.search(text) or _DJ.search(f"{title} {text}"):
            if len(_others(text)) < len(said) or _ELECTRONIC_ACT.search(text):
                return said
    others += _others(re.sub(r"[^a-z0-9&]+", " ", (e.get("url") or "").lower().split("?")[0].rsplit("/", 1)[-1]))   # ".../promiscuous-a-2000s-throwbacks-party"
    if others or _HOLIDAY_PARTY.search(title) or _WEEKLY.search(title):
        return []
    return ["house"] if _ELECTRONIC_ROOMS.search(venue) else ["electronic"] if _ELECTRONIC_SOURCES.search(source) else []


def is_edm_event(e):
    from template import _EDM_NON_WORDS, _EDM_NOT_CLUB_VENUES, _EDM_TITLE_EXCLUSIONS, _GOTH_NIGHTS_RE
    title, venue = (e.get("name") or e.get("title") or "").strip(), (e.get("venue") or "").strip()
    if e.get("film_only") or (e.get("category") or "").lower() not in _CATEGORIES:
        return False
    if (_EDM_NON_WORDS.search(title) or _EDM_TITLE_EXCLUSIONS.search(title) or _EDM_NOT_CLUB_VENUES.search(venue) or _BRUNCH_OR_CLASS.search(title)
            and not re.search(r"(?i)\bafter brunch\b", title) or _NOT_THEM.search(title)
            or dance_parties._NOT_A_PARTY.search(title) or dance_parties._NOT_A_ROOM.search(venue)):
        return False
    styles = styles_of(e)
    if not styles:
        return False
    if _GOTH_NIGHTS_RE.match(title) or "goth" in dance_hub.genres_of(e) and styles[0] in ("techno", "electronic"):
        return False   # industrial and EBM nights are on /goth/
    # Restaurants, hotels and bars tag their New Year's parties "House": without a DJ named, only a club's counts
    return not (_HOLIDAY_PARTY.search(title) and set(styles) <= {"house", "techhouse", "electronic"} and not _reads(_WORDS, title)
                and not _RAVE.search(title)
                and not _NAMES_AN_ACT.search(title) and not _CLUBS.search(venue))


def style_of(e):
    return (styles_of(e) or ["electronic"])[0]


def edm_events(events):
    """The page's events, one copy of each night."""
    found = [e for e in events if is_edm_event(e)]
    return dance_hub.one_per_party(found) if all(isinstance(e.get("_time"), datetime) for e in found) else found


