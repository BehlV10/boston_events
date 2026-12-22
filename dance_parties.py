"""What the dance page (/edm/) lists and says about each night: DJ parties of every sound, with the
age limit, dress code, hours and promoter where a source gives them.

Broader than template._is_edm_event, which it starts from: goth and industrial nights, Latin, konpa
and Afro nights, disco, hip-hop and R&B parties count too. Partner-dance classes and socials without
a DJ night stay on /dance/, live bands on /music/.
"""
import re
from datetime import datetime, timedelta
from html import escape

SOUNDS = (
    ("house", "House & techno", "🎛️"), ("bass", "Bass, dubstep & D&B", "🔊"), ("latin", "Latin, Afro & Caribbean", "🪇"),
    ("hiphop", "Hip-hop & R&B", "🎤"), ("goth", "Goth, industrial & new wave", "🦇"), ("disco", "Disco & throwbacks", "🪩"),
    ("pop", "Pop & hyperpop", "✨"), ("club", "Open format & DJ sets", "🎧"),
)
_SOUND_RES = tuple((k, re.compile(rx, re.I)) for k, rx in (
    ("goth", r"\b(?:goth(?:ic)?|industrial|ebm|darkwave|coldwave|new wave|post[- ]?punk|dark electro|synthwave|fetish|vampire|xmortis|"
             r"fantasy factory|crypt|chamber|darq|psychosomatic|elysium|heroes)\b"),
    ("latin", r"\b(?:latin[ao]?|rumba|noche|fiesta|salsa|bachata|merengue|reggaet[oó]n|perreo|dembow|cumbia|konpa|kompa|kizomba|zouk|soca|dancehall|"
              r"reggae|afro\s?beats?|amapiano|afro (?:house|latin|fusion|night)|caribbean|brazil(?:ian)?|baile funk|balkan|bhangra|bollywood|arab|habibi|desi|vybz)\b"),
    ("bass", r"\b(?:drum\s*(?:&|and|n|'n'|’n’)\s*bass|dnb|d&b|dubstep|riddim|jungle|breakbeats?|breaks|bass(?: music| house| face)?|trap|uk garage|ukg|midtempo|wobbl\w+|hardstyle|footwork)\b"),
    ("disco", r"\b(?:disco|boogie|funk|throwbacks?|[6-9]0['’]?s|(?:19|20)[0-9]0['’]?s|y2k|motown|soul|tea dance|classics|decades?)\b"),
    ("house", r"\b(?:house(?! of | party| band)|techno|trance|minimal|rominimal|tech house|electro|rave|acid|edm|progressive|electronic)\b"),
    ("hiphop", r"\b(?:hip[- ]?hop|r&b|r&amp;b|rnb|rap|trap soul)\b"),
    ("pop", r"\b(?:pop|hyperpop|top 40|k-?pop|taylor|gaga|charli|brat|girly|emo night|shrek|broadway rave)\b"),
))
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


def sound_of(e):
    """One key of SOUNDS. The title and the source's own tags decide before the description does,
    and the feeds' "electronic" (stamped on every club listing) never does."""
    for text in (" ".join(e.get("music_tags") or []), e.get("name") or e.get("title") or "", (e.get("description") or "")[:300]):
        for k, rx in _SOUND_RES:
            if text and rx.search(text):
                return k
    return "club"


# What each room says about every night there, from the room's own site (read Dec 21-22, 2026).
# An event's own age or dress code wins over these.
ROOMS = (
    (re.compile(r"(?i)\bmanray\b"), {"age": 19}),
    (re.compile(r"(?i)\bm[eé]moire\b"), {"age": 21, "dress": "resort elegant"}),
    (re.compile(r"(?i)\bscorpion (?:bar|boston)\b"), {"age": 21, "dress": "no athletic wear, shorts, sandals or hats"}),
    (re.compile(r"(?i)^the grand\b(?! (?:hotel|ballroom))"), {"age": 21, "dress": "no athletic wear, shorts or sandals"}),
)
_ALL_AGES = re.compile(r"(?i)\ball[- ]ages\b")
_AGE = re.compile(r"(?i)\b(18|19|21)\s*(?:\+|plus\b|and (?:over|up|older)\b|& (?:over|up)\b)|\bages? (18|19|21)\b(?!\s*[-–])|\bmust be (18|19|21)\b")
_DRESS = re.compile(r"(?i)\bdress code\s*[:\-–]\s*(.{4,90}?)(?=[.!?;|\n]|\s{2}|https?:|\s(?:doors|cover|tickets?|ages?|minimum|21\+|18\+)\b|$)")
_NO_DRESS = re.compile(r"(?i)\bno dress code\b")


def room_facts(e):
    venue = (e.get("venue") or "").strip()
    return next((facts for rx, facts in ROOMS if rx.search(venue)), {})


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


def month_html(days, today, weeks=5):
    """The month at a glance: a calendar of `weeks` weeks from this one, each day a button that
    filters the list and the map. days: {iso: [(title, venue), ...]} in listing order."""
    start = today - timedelta(days=(today.weekday() + 1) % 7)
    head = "".join(f'<span class="ch-mo-dow" aria-hidden="true">{d}</span>' for d in ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"))
    cells = []
    for i in range(weeks * 7):
        d = start + timedelta(days=i)
        nights = days.get(d.isoformat()) or []
        num = f"{d:%b} {d.day}" if i == 0 or d.day == 1 else str(d.day)
        if d < today or not nights:
            cells.append(f'<span class="ch-mo-day off"><b>{num}</b></span>')
            continue
        n = len(nights)
        label = f"{d:%A, %B} {d.day}: {n} {'party' if n == 1 else 'parties'}"
        names = "".join(f'<span class="ch-mo-ev">{escape(t)}</span>' for t, _v in nights[:2])
        cells.append(f'<button type="button" class="ch-mo-day{" we" if d.weekday() in (4, 5) else ""}" data-day="{d.isoformat()}" aria-pressed="false" '
                     f'aria-label="{label}"><b>{num}</b><i>{n}</i>{names}</button>')
    return f'<div class="ch-month" role="group" aria-label="Pick a night">{head}{"".join(cells)}</div>'
