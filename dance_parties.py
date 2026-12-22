"""What the dance page (/edm/) lists and says about each night: DJ parties of every sound, with the
age limit, dress code, hours and promoter where a source gives them. dance_hub.py draws the page.

Broader than template._is_edm_event, which it starts from: goth and industrial nights, Latin, konpa
and Afro nights, disco, hip-hop and R&B parties count too. Partner-dance classes and socials without
a DJ night stay on /dance/, live bands on /music/.
"""
import re
from datetime import datetime, timedelta

# Rooms that run DJ nights late whatever the feed calls them (Ticketmaster files ZuZu's under rock)
_DJ_ROOMS = re.compile(r"(?i)\b(?:zuzu|corner/bakery|corner bar @ middle east|bsmnt|bijou|spy bar|the grand\b|big night live|scorpion (?:bar|boston)|m[eé]moire|venu nightclub|"
                       r"icon nightclub|mixx 360|descent|caveau|legacy boston|play boston|middlesex lounge|manray)\b")
_PARTY_WORDS = re.compile(r"(?i)\b(?:dance party|dj(?:s| set| night)?|night ?club|party|perreo|rumba|fiesta|rave|soir[eé]e|(?:konpa|kizomba|bachata|salsa|merengue|latin|reggaeton|afrobeats?|"
                          r"balkan|goth|industrial|disco|techno|house|soca|dancehall|r&b|rnb|throwback|80'?s|90'?s|2000'?s) (?:night|nights|party|social|vs\.?|edition|remix|saturdays?|fridays?))\b")
_LESSON = re.compile(r"(?i)\b(?:class(?:es)?|lessons?|workshop|bootcamp|level \d|beginners?|technique|styling|choreo\w*|rehearsal|zero to|footwork lab|tango|milonga|"
                     r"contra|square dance|lindy|swing|westie|two[- ]?step|line danc\w+|ballroom|folk danc\w+|yoga|karaoke|trivia|open mic|open jam|comedy)\b")
_LIVE_BAND = re.compile(r"(?i)\b(?:trio|quartet|quintet|band\b|unplugged|acoustic|album release|tour)\b")


# Filed under nightlife by a feed, but not a night out dancing
_NOT_A_PARTY = re.compile(
    r"(?i)\b(?:closed|cancell?ed|postponed|who got space|watch party|premiere|dating show|speed dating|burlesque|dragmaster|drag (?:show|brunch|bingo)|"
    r"listening party|release (?:party|bash)|supper club|dinner|ages 2|toddler|kids?|family|families|all-ages celebration|noon year|wiggle party|senior'?s?|"
    r"rooftop apr[eè]s|appy hour|happy hour|reps & reset|yoga|pilates|run club|staying organized|taco tuesday|season pass|"
    r"unlimited play|all you can play|holiday buffet|showcase series|spotlight concert|powder day|language|easy english)\b")
_NOT_A_ROOM = re.compile(r"(?i)^(?:(?:my |our )?(?:home|crib|house|place|apartment)|from usa)$|\b(?:boston metro area|librar(?:y|ies)|dog bar|books? ?(?:&|and|store|shop)|seattle|miraflores|petals|city winery|everybodyfights)\b")
_DAY_PARTY = re.compile(r"(?i)\b(?:djs?|dance|teadance|day party|day rave|rave|techno|house|disco|bass|konpa|kizomba|latin|salsa|bachata|reggaeton|afro\w*|soca|"
                        r"goth|after brunch|new year\S*|nye\d*|lounge|club|decades|[6-9]0'?s|y2k|fest)\b")
_BRUNCH = re.compile(r"(?i)\bbrunch\b")
_BRUNCH_PARTY = re.compile(r"(?i)\b(?:after brunch|day party|brunch club|last dance|dance party)\b")


def is_dance_party(e):
    from template import _GOTH_CATS, _GOTH_NIGHTS_RE, _GOTH_RE, _is_edm_event
    title = e.get("name") or e.get("title") or ""
    cat = (e.get("category") or "").lower()
    if _NOT_A_PARTY.search(title) or _NOT_A_ROOM.search((e.get("venue") or "").strip()):
        return False
    if _BRUNCH.search(title) and not _BRUNCH_PARTY.search(title):
        return False   # an all-you-can-eat brunch with a DJ is a meal
    if e.get("film_only") or cat in ("comedy", "theater", "family", "kids", "sports", "film", "services", "talks", "books", "tech", "markets",
                                      "literature", "learning", "art", "outdoors"):
        return False
    t = e.get("_time")
    hour = t.hour if isinstance(t, datetime) else None
    late = hour is not None and (hour >= 20 or hour < 4)
    lesson = bool(_LESSON.search(title))
    if _BRUNCH_PARTY.search(title) and cat == "clubbing":
        return True
    if hour is not None and 4 <= hour < 21 and "royale" in (e.get("venue") or "").lower() and not e.get("music_tags") \
            and not re.search(r"(?i)\b(?:gala|ball|party|rave)\b", title) and not _DAY_PARTY.search(title):
        return False   # Royale is a concert hall until its club nights open at 9 or 10; its calendar tags both electronic
    if hour is not None and 4 <= hour < 19 and not e.get("music_tags") and not _DAY_PARTY.search(title):
        return False   # an afternoon "Annual Xmas party" is a get-together, not a dance floor
    if _is_edm_event(e):
        return not lesson or bool(e.get("music_tags"))
    if lesson:
        return False
    if e.get("music_tags") and cat == "clubbing":
        return True
    if _DJ_ROOMS.search(e.get("venue") or "") and late and hour not in (20,) and not _LIVE_BAND.search(title):
        return True
    if cat in ("clubbing", "party", "dance", "music", "community", "other", "food") and late and _PARTY_WORDS.search(title):
        return cat in ("clubbing", "party", "dance") or bool(re.search(r"(?i)\b(?:dj|dance|party|night|rave|perreo)\b", title)) and not _LIVE_BAND.search(title)
    return late and cat in _GOTH_CATS and bool(_GOTH_NIGHTS_RE.match(title) or _GOTH_RE.search(title)) and not _LIVE_BAND.search(title)


# What each room says about every night there, from the room's own site (read Dec 21-22, 2026).
# An event's own age or dress code wins over these.
ROOMS = (
    (re.compile(r"(?i)\bmanray\b"), {
        "name": "ManRay", "age": 19, "url": "https://manrayclub.com/", "rule": "19+ unless the night says otherwise. Creative attire is encouraged; Crypt asks for all black at least."}),
    (re.compile(r"(?i)\bm[eé]moire\b"), {
        "name": "Mémoire", "age": 21, "dress": "resort elegant", "url": "https://www.encorebostonharbor.com/dining-and-nightlife/bars-and-lounges/memoire",
        "rule": "21+. Resort elegant attire."}),
    (re.compile(r"(?i)\bscorpion (?:bar|boston)\b"), {
        "name": "Scorpion Bar", "age": 21, "dress": "no athletic wear, shorts, sandals or hats", "url": "https://www.scorpionboston.com/faq",
        "rule": "21+. No athletic wear, jerseys, shorts, sandals, tank tops, work boots or hats."}),
    (re.compile(r"(?i)^the grand\b(?! (?:hotel|ballroom))"), {
        "name": "The Grand", "age": 21, "dress": "no athletic wear, shorts or sandals", "url": "https://www.thegrandboston.com/faq",
        "rule": "21+ unless the night says otherwise. No athletic wear, shorts, sandals, jerseys or tank tops for men."}),
    (re.compile(r"(?i)\bbig night live\b"), {
        "name": "Big Night Live", "dress": "none", "url": "https://www.bignightlive.com/faq", "rule": "No dress code. The age limit changes by night; tables are 21+."}),
)
_ALL_AGES = re.compile(r"(?i)\ball[- ]ages\b")
_AGE = re.compile(r"(?i)\b(18|19|21)\s*(?:\+|plus\b|and (?:over|up|older)\b|& (?:over|up)\b)|\bages? (18|19|21)\b(?!\s*[-–])|\bmust be (18|19|21)\b")
_DRESS = re.compile(r"(?i)\bdress code\s*[:\-–]\s*(.{4,90}?)(?=[.!?;|\n]|\s{2}|https?:|\s(?:doors|cover|tickets?|ages?|minimum|21\+|18\+)\b|$)")
_NO_DRESS = re.compile(r"(?i)\bno dress code\b")


def room_facts(e):
    venue = (e.get("venue") or "").strip()
    return next((facts for rx, facts in ROOMS if rx.search(venue)), {})


def room_rule(venue):
    """Index into ROOMS for a venue name, or None."""
    return next((i for i, (rx, _r) in enumerate(ROOMS) if rx.search((venue or "").strip())), None)


def age_of(e):
    """21, 19 or 18, 0 for all ages, None when nobody says. A listing that names two ages
    ("18+ | 21+ to drink") admits the younger."""
    text = f"{e.get('name') or e.get('title') or ''} {e.get('description') or ''}"
    for t in (str(e.get("age") or ""), text):
        if _ALL_AGES.search(t):
            return 0
        found = [int(next(g for g in m.groups() if g)) for m in _AGE.finditer(t)]
        if found:
            return min(found)
    return room_facts(e).get("age")


def age_label(age):
    return "" if age is None else "All ages" if age == 0 else f"{age}+"


def dress_of(e):
    text = re.sub(r"[ \t]+", " ", e.get("dress") or e.get("description") or "")
    if _NO_DRESS.search(text):
        return "none"
    m = _DRESS.search(text)
    if m:
        said = m.group(1).strip(" ,*-–")
        return said[:1].lower() + said[1:]
    return room_facts(e).get("dress", "")


def promoter_of(e):
    """Who runs the night, unless that is just the room or already in the title."""
    p = re.sub(r"\s+", " ", e.get("promoter") or "").strip()
    known = f"{e.get('name') or e.get('title') or ''} {e.get('venue') or ''}".lower()
    return "" if not p or len(p) > 60 or p.lower() in known else p


def end_of(e):
    """The night's believed end, or None. A run of several days has no closing time."""
    from template import trusted_end
    end, t = trusted_end(e), e.get("_time")
    if not end or not isinstance(t, datetime) or e.get("_time_unknown"):
        return None
    return end if timedelta(hours=2) <= end - t <= timedelta(hours=12) else None   # an hour-long club night is a placeholder


def is_late(e):
    """Late night: doors at 11 PM or later, or music past the 2 AM closing time."""
    t = e.get("_time")
    if not isinstance(t, datetime) or (t.hour, t.minute) == (0, 0):
        return False
    end = end_of(e)
    return t.hour >= 23 or t.hour < 4 or bool(end and end.date() > t.date() and (2, 0) < (end.hour, end.minute) and end.hour < 12)
