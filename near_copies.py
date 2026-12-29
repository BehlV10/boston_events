"""Hide the second listing of one event when its title is only nearly the same.

template._merge_duplicates matches listings by link, title and shared rare words. Two kinds still got through:
  - a resale site's own wording: City Winery sells "Mamma Mia! ABBA Fabulous Brunch" and SeatGeek, which only relists
    what someone else sells, calls it "Mama Mia Sing~Along";
  - two calendars spelling one title differently ("Bailamos Brunch" / "Bailemos Brunch", "R&B Saturdays" / "RnB Saturdays",
    "Kids New Years Eve Party" / "Kids NYE Party").
Both need the same room and nearly the same start. The better source's listing stays: a resale listing always gives way,
and otherwise the organizer's or venue's own page beats a guide's copy, then the one with a price, then a photo. The same file runs in boston_events and
nyc_events; template.py passes in what differs (venue matching, source order)."""
import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from html import unescape

import hosts

RESALE_MINUTES = 60  # resale sites often give doors, or a rounded hour, for the start
SAME_MINUTES = 30

# Words that say what kind of event it is, when, or how it's sold. Two titles sharing only these are two events:
# "Unity Jazz Festival" and "Seabreeze Jazz Festival", "Stand Up Showcase" and "Detention: Standup Comedy Show".
_KIND = set("""show shows live music concert concerts comedy comedian comedians standup stand up open mic showcase special
    festival fest tour party parties bash ball gala celebration event events night nights nightlife evening day days
    matinee brunch dinner lunch happy hour hours series session sessions class classes workshop lesson lessons club
    social mixer meetup meet game games trivia karaoke bingo dance dancing dancers dj djs band jazz blues rock pop latin
    salsa bachata reggaeton hiphop rnb disco house techno edm rooftop lounge bar cruise yacht boat market fair tasting
    screening movie film musical play opera ballet orchestra symphony philharmonic trio quartet quintet ensemble talk lecture reading
    book books author conversation discussion speed dating singles family kids children free entry ticket tickets package
    pass access vip general admission early late weekly monthly annual every first last grand opening closing edition
    holiday christmas xmas newyearseve newyear halloween thanksgiving winter summer spring fall season story time storytime
    women woman men man gay beginner beginners intermediate advanced adult adults ages age years year old
    championship tournament vs one two three four five new best biggest largest ultimate official hosted host presents
    present presented featuring feat ft guest guests from this that your you all our out sold more most top only
    room stage floor main second secret pop""".split())
_FILLER = set("""the a an and or of at in on by to for with w x s is it its i my we us be are
    boston cambridge somerville ma nyc ny new york city brooklyn queens manhattan bronx astoria harlem williamsburg
    bushwick sf san francisco oakland berkeley bay area usa""".split())
_DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_DAY_RE = re.compile(r"^(mon|tue|tues|wed|wednes|thu|thur|thurs|fri|sat|satur|sun)(?:days?)?$")
_COUNT = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10"}
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_NOT_NAMING = [  # dates, years, door ages, start times: "Dec 31", "12/31", "(1/08-1/10)", "21+", "7:30PM"
    re.compile(rf"\b{_MONTH}\s*\d{{1,2}}(?:st|nd|rd|th)?\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}(?![a-z])"),
    re.compile(r"\b\d{1,2}[/.]\d{1,2}(?:[/.]\d{2,4})?\b"),
    re.compile(r"\b(?:18|19|20|21)\s*(?:\+|and (?:over|up)|& (?:over|up))"),
    re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm)\b|\b\d{1,2}:\d{2}\b"),
    re.compile(r"\b(?:19|20)\d\d\b"),
]
# Parts of one building with shows of their own at the same hour: "Stage 4" and "Stage 5", "Main Stage" and "The Loft"
_ROOM_RE = re.compile(r"\b(?:stage|room|theater|theatre|studio|screen|hall|level|floor)\s*#?\s*(\d+)\b")


def fold(text):
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", unescape(text or "")).replace("\u2019", "'")
    text = "".join(" " if unicodedata.category(c) == "So" else c for c in text)  # an emoji between two words is a space
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\br\s*(?:&|'?n'?|and)\s*b\b", "rnb", text)
    text = re.sub(r"\b(?:new\s?years?'?s?'?\s+eve|nye)(?:\s*'?\d\d\b)?", " newyearseve ", text)
    text = re.sub(r"\busq\b", "union square", text)
    text = re.sub(r"\bgreen\s?market\b", "farmers market", text)
    return re.sub(r"\bxmas\b", "christmas", text.replace("'", ""))


def _tokens(title, venue_words):
    text = fold(title)
    for rx in _NOT_NAMING:
        text = rx.sub(" ", text)
    # "A V D R E Y" is a name spaced out
    text = re.sub(r"\b(?:[a-z] ){3,}[a-z]\b", lambda m: m.group(0).replace(" ", ""), text)
    text = re.sub(r"\bstand[\s-]*up\b", "standup", text)
    text = re.sub(r"\b(\d+)s\b", r"\1", text)  # "40s & Over"
    return [t for t in re.findall(r"[a-z0-9]+", text) if t not in _FILLER and t not in venue_words]


def _bare(title):
    """The title less its asides: a band called "@" is '@ ("At")' on SeatGeek."""
    return re.sub(r"[\(\[].*?[\)\]]|\s+", "", fold(title))


def _days(tokens):
    return {_DAYS[t[:3]] for t in tokens if _DAY_RE.match(t)}


def _numbers(tokens):
    return {_COUNT.get(t, t) for t in tokens if t.isdigit() or t in _COUNT}


def _close(a, b):
    """One word, allowing a plural or a typo: "mama"/"mamma", "party"/"parrty"."""
    if a == b or a + "s" == b or b + "s" == a:
        return True
    if min(len(a), len(b)) < 4 or a[0] != b[0] or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 and len(a) >= 6 or len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    s, l = (a, b) if len(a) < len(b) else (b, a)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


def _matched(few, many):
    return [w for w in few if any(_close(w, m) for m in many)]


def _names(tokens):
    """The words that name this event: no kind, weekday or number."""
    return {t for t in tokens if t not in _KIND and not t.isdigit() and not _DAY_RE.match(t) and len(t) >= 3}


# A group's own table or night: "BIPOC Dungeons & Dragons" is not the "Adult Beginner's Dungeons & Dragons" beside it
_FOR_WHOM = {"bipoc", "lgbtq", "queer", "lesbian", "sapphic", "trans", "toddler", "toddlers", "teen", "teens", "senior", "seniors", "kids", "women", "womens",
             "spanish", "french", "italian", "german", "portuguese", "russian", "japanese", "korean", "mandarin", "chinese", "arabic",  # one school, two classes
             "crawl",  # a crawl that stops at the bar isn't the bar's party
             "boots"}  # "Boots & Bubbly" sells its own New Year's tickets at Off The Rails, beside the bar crawl's party there


def _conflict(t1, t2):
    """The titles say outright that they're different: another weekday, round, or team."""
    d1, d2, n1, n2 = _days(t1), _days(t2), _numbers(t1), _numbers(t2)
    if d1 and d2 and not d1 & d2 or n1 and n2 and not (n1 <= n2 or n2 <= n1):
        return True
    side = lambda t: ({"w"} if {"women", "womens", "woman", "ladies"} & set(t) else set()) | ({"m"} if {"men", "mens"} & set(t) else set())
    if side(t1) and side(t2) and side(t1) != side(t2):
        return True
    return bool(_FOR_WHOM & (set(t1) ^ set(t2)))


def similarity(name1, name2):
    """0 to 1, letter by letter."""
    a, b = ("".join(re.findall(r"[a-z0-9]+", fold(n))) for n in (name1, name2))
    return SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def same_act(resale_name, name, venue_words=()):
    """A resale title and a seller's title for one show: they share a word that names it."""
    t1, t2 = _tokens(resale_name, venue_words), _tokens(name, venue_words)
    if _conflict(t1, t2):
        return False
    if _bare(resale_name) == _bare(name) != "":
        return True
    n1, n2 = [t for t in t1 if t in _names(t1)], _names(t2)
    shared = _matched(n1, n2)
    # "PBR - Professional Bull Riders" is "PBR: Unleash the Beast"; a word at the end of a longer name isn't enough
    return bool(shared) and (len(shared) >= 2 or 2 * len(shared) >= len(n1) or shared[0] == n1[0])


def near_identical(name1, name2, venue_words=()):
    """Two sellers' titles for one event at one place and time: nothing in the shorter one is missing from the other."""
    t1, t2 = _tokens(name1, venue_words), _tokens(name2, venue_words)
    if _conflict(t1, t2):
        return False
    if _bare(name1) == _bare(name2) != "":
        return True
    if not t1 or not t2:
        return False
    s1, s2 = set(t1), set(t2)
    if s1 == s2 or (len("".join(t1)) >= 8 and SequenceMatcher(None, "".join(t1), "".join(t2), autojunk=False).ratio() >= 0.93):
        return True
    if "newyearseve" in s1 & s2 and _PARTS & (s1 ^ s2):
        return False
    if {"speed", "dating"} <= s1 & s2:
        return False  # two companies each sell their own round at one bar, same night and ages, so the title has to match
    n1, n2 = _names(t1), _names(t2)
    if len(_matched(n1, n2)) >= 4 and len(_matched(n1, n2)) >= 0.7 * min(len(n1), len(n2)):
        return True  # one lineup, a name swapped or added
    if (len(n1), len(s1)) > (len(n2), len(s2)):
        n1, n2, s1, s2 = n2, n1, s2, s1
    if len(_matched(n1, n2)) < len(n1):
        return False
    if not n1:
        # The shorter title only names the occasion or the game, and the place: "New Year's Eve Celebration" next to
        # "Toast & Jams NYE Party!", "Trivia Night" next to "Nerd Alert! Trivia"
        same_night = any(k in s1 and k in s2 for k in _ONE_A_NIGHT)
        return same_night and not {w for w in s1 - s2 - _LOOSE if not _DAY_RE.match(w)} or len(s1) >= 3 and len(_matched(s1, s2)) == len(s1)
    # Every naming word of the shorter title (one is enough when its other words are there too), and most of its other words
    return len(n1) >= 2 and len(_matched(s1, s2)) >= 0.5 * len(s1) or len(_matched(s1, s2)) == len(s1) and (len(s1) >= 2 or not s2 - s1 - _LOOSE)


def _headline(title, venue_words):
    """The title up to its first aside (not a colon: "Speed Dating at Planted Cafe: Gamers" is one of a series): "SUPREME ISLAND - MTP EVENTS" and "Supreme Island(Elite Affairs)" are one party."""
    return _tokens(re.split(r"\s[-|@~]\s|[(\[|]", fold(title).strip(), maxsplit=1)[0], venue_words)


def same_headline(name1, name2, venue_words=()):
    """The part before the aside is word for word the same, and has two words that name the event."""
    if _conflict(_tokens(name1, venue_words), _tokens(name2, venue_words)):
        return False
    h1, h2 = _headline(name1, venue_words), _headline(name2, venue_words)
    return set(h1) == set(h2) and len(_names(h1)) >= 2


def free_and_paid(a, b):
    """One says Free and the other names a price: hiding either would mislead."""
    free = lambda e: (e.get("price") or "").strip().lower().startswith("free")  # noqa: E731
    paid = lambda e: "$" in (e.get("price") or "") and not free(e)  # noqa: E731
    return free(a) and paid(b) or free(b) and paid(a)


# One organizer's titles that differ by these are two events: a class before the party, a beginner and an intermediate one
_APART = {"class", "classes", "lesson", "lessons", "workshop", "workshops", "beginner", "beginners", "intermediate", "advanced", "rooftop", "terrace", "ballroom",
          "loft", "penthouse", "basement", "cellar", "upstairs", "downstairs"}
_ONCE = {"trivia", "karaoke", "bingo", "salsa"}  # not New Year's Eve: a bar can sell a second party elsewhere


def one_calendar_twice(a, b, venue_words=()):
    """Two listings on one calendar, at one minute, for one event. A venue's own calendar means what it says (two classes at
    once), but for a trivia or karaoke night; a guide's or Meetup's has the same night from two organizers. Stricter than
    near_identical: "vs Colgate" and "vs Fairfield" are two meets, however long the rest of the title."""
    t1, t2 = _tokens(a["name"], venue_words), _tokens(b["name"], venue_words)
    if own_listing(a) or own_listing(b):
        if not _ONCE & set(t1) & set(t2):
            return False
    if _APART & (set(t1) ^ set(t2)):
        return False
    heads = [n.split(":")[0] for n in (fold(a["name"]), fold(b["name"])) if re.search(r"\D:\s", n)]
    if len(heads) == 2 and _tokens(heads[0], ()) != _tokens(heads[1], ()):
        return False  # "New York, New York: The Hirschfeld Collection" and "Art of the Street: Selections from the Hirschfeld Collection"
    n1, n2 = sorted((_names(t1), _names(t2)), key=len)
    return near_identical(a["name"], b["name"], venue_words) and len(_matched(n1, n2)) == len(n1) \
        or same_headline(a["name"], b["name"], venue_words)


# A bar holds one of these at a time, whoever lists it
_ONE_A_NIGHT = ("newyearseve", "trivia", "karaoke", "bingo", "salsa")  # not reggaeton: one pier has two companies' boats at a time
_PARTS = {"loft", "penthouse", "ballroom", "basement", "cellar", "terrace"}  # a hotel can have a party in each
_LOOSE = {"party", "night", "nights", "celebration", "event", "show", "live", "music", "weekly", "all", "free", "entry", "dj", "ball", "bash", "gala"}
_PASS_RE = re.compile(r"\b(?:\d+|two|three|four|five|all)[\s-]*(?:days?|nights?)\b|\b(?:day|night|weekend|festival)[\s-]*(?:pass|package)\b|\bpackage\b")

# Words of a venue's name that don't tell it from the place next door: "Blend Astoria" is not "Q.E.D. Astoria"
_PLACE_TYPE = set("""the and at of in a bar bars lounge club nightclub night cafe restaurant kitchen pub grill own calendar via presented
    powered by verizon downstairs upstairs hotel llc inc ave avenue st street rd road square""".split())
_CITY = set("ny nyc new york boston cambridge somerville ma queens brooklyn manhattan bronx jersey city sf san francisco oakland berkeley ca nj".split())
_AREA = set("""astoria harlem williamsburg bushwick greenpoint midtown times soho tribeca chelsea dumbo gowanus ridgewood flushing hudson
    village union bryant herald lic allston brighton fenway seaport dorchester southie roxbury charlestown downtown uptown
    east west north south mission castro soma""".split())


_NUMERAL_RE = re.compile(r"^(?:\d+|ii|iii|iv|v|vi)$")


def _places(venue):
    """What a venue's name could be, each as (naming words, areas): "Kiss Lounge (Queens, NY)" -> [({"kiss"}, set())],
    "New York Philharmonic (David Geffen Hall)" -> the orchestra and its hall."""
    text = fold(venue)
    out = []
    for part in [re.sub(r"\(.*?(?:\)|$)", " ", text)] + re.findall(r"\((.*?)(?:\)|$)", text):
        for piece in part.split(","):  # "Main Stage, City Winery Boston"
            words = set(re.findall(r"[a-z0-9]+", piece)) - _PLACE_TYPE - _CITY
            if words - _AREA and not words <= {"main", "stage"}:
                out.append((words - _AREA, words & _AREA))
                break
    return out


def own_listing(e):
    """The listing comes from the venue's own calendar or organizer page."""
    return any(a & b for a, _ in _places(e.get("_source_venue")) for b, _ in _places(e.get("venue")))


def same_room(a, b, pin, alike=0.0):
    """One room, not a shared word: the same map pin, or one venue's name inside the other's. `alike`: how alike the titles are."""
    pa, pb = pin(a), pin(b)
    if pa and pb:
        gap = max(abs(pa["lat"] - pb["lat"]), abs(pa["lng"] - pb["lng"]))
        if gap > 0.003 or gap < 0.0007:  # two branches; one spot
            return gap < 0.0007
    one, two = _places(a.get("venue")), _places(b.get("venue"))
    for wa, where_a in one:
        for wb, where_b in two:
            if where_a and where_b and not where_a & where_b or (where_a ^ where_b) & {"east", "west", "north", "south"}:
                return False  # "Arlo SoHo" and "Arlo Hotel Midtown", "The Stand" and "The Stand West"
            few, more = sorted((wa, wb), key=len)
            where_few, where_more = (where_a, where_b) if few is wa else (where_b, where_a)
            if few == more or few <= more and (not where_few or where_few & where_more) and (len(few) >= 2 or len(min(few)) >= 4) and not any(_NUMERAL_RE.match(w) for w in more - few):
                return True  # "Nisi" / "Nisi Estiatorio", but not "Suite" / "Suite 36", the boats Cloud 9 and Cloud 9 IV, or
                             # "American Flatbread Brighton" / "American Flatbread Worcester"
            if alike >= 0.97 and any(len(w) >= 4 for w in few & more):
                return True  # word for word the same title: "Kiss Entertainment" and "The RnB room at Kiss Lounge"
    return False


def pairs(cards, venue_words, pin, is_resale, rank, elsewhere=None):
    """[(hidden, kept, why)] for one day's cards. why is "resale" or "same". elsewhere(a, b) is True for two listings
    in different places, which are never one event."""
    listed = [e for e in cards if e.get("name") and isinstance(e.get("_time"), datetime) and not e.get("film_only") and not e.get("_venue_unknown")]
    # 3:30 AM is SeatGeek's "time to be announced"
    no_time = [bool(e.get("_time_unknown")) or (e["_time"].hour, e["_time"].minute) in ((0, 0), (3, 30)) for e in listed]
    resale = [is_resale(e) for e in listed]
    words = [venue_words(e) for e in listed]
    by_word = {}
    for i, ws in enumerate(words):
        for w in ws:
            by_word.setdefault(w, []).append(i)
    apart = lambda i, j: abs((listed[i]["_time"] - listed[j]["_time"]).total_seconds()) / 60
    stage = [set(_ROOM_RE.findall(fold(e.get("venue")))) for e in listed]
    # Who posted it is no part of the title: "THE FINAL LAP - FR34ST FGXzotix", posted by FGXzotix
    title_skip = [(ws | set(re.findall(r"[a-z0-9]+", fold(e.get("venue"))))) - _KIND - _FOR_WHOM for ws, e in zip(words, listed)]
    skip = [ws | set(re.findall(r"[a-z]{4,}", fold(e.get("_source_venue")))) - _KIND - _FOR_WHOM for ws, e in zip(title_skip, listed)]

    one_source = lambda i, j: (listed[i].get("_source_venue") or "") == (listed[j].get("_source_venue") or "")  # noqa: E731

    def near(i):
        for j in sorted({j for w in words[i] for j in by_word[w]} - {i}):
            if not (stage[i] and stage[j] and stage[i] != stage[j]) and not (elsewhere and elsewhere(listed[i], listed[j])):
                yield j

    gone, out = set(), []
    for i, e in enumerate(listed):
        if not resale[i]:
            continue
        fits = [j for j in near(i) if not resale[j] and not one_source(i, j) and (no_time[i] or no_time[j] or apart(i, j) <= RESALE_MINUTES)
                and same_act(e["name"], listed[j]["name"], title_skip[i] | title_skip[j]) and same_room(e, listed[j], pin)
                and not (_PASS_RE.search(fold(listed[j]["name"])) and not _PASS_RE.search(fold(e["name"])))]
        if fits:
            # A pass goes with the pass and a night with the night; then the start it's nearest (an early and a late show)
            count = lambda k: _numbers(_tokens(listed[k]["name"], words[k]))
            j = min(fits, key=lambda j: (count(i) != count(j), 0 if no_time[i] or no_time[j] else apart(i, j),
                                         -similarity(e["name"], listed[j]["name"])))
            gone.add(i)
            out.append((e, listed[j], "resale"))
    for i, e in enumerate(listed):
        for j in near(i):
            if j < i or i in gone or j in gone or resale[i] or resale[j] or no_time[i] or no_time[j] or apart(i, j) > SAME_MINUTES:
                continue
            c = listed[j]
            if apart(i, j) and all("meetup" in (x.get("_source_venue") or "").lower() for x in (e, c)):
                continue  # two Meetup groups' games, half an hour apart on one field
            if one_source(i, j):
                same = not apart(i, j) and not free_and_paid(e, c) and one_calendar_twice(e, c, title_skip[i] | title_skip[j])
            else:
                same = near_identical(e["name"], c["name"], skip[i] | skip[j]) or not apart(i, j) and not free_and_paid(e, c) and same_headline(e["name"], c["name"], skip[i] | skip[j])
            if same and same_room(e, c, pin, similarity(e["name"], c["name"])):
                lose, keep = (i, j) if rank(c) > rank(e) else (j, i)
                gone.add(lose)
                out.append((listed[lose], listed[keep], "same"))
    return out


_FILL = ("image", "description", "about", "page_image", "address", "ends_at", "genre", "age", "min_age", "onsale", "presale", "presale_count",
         "music_tags", "promoter")
_SOLD = ("sold_out", "waitlist", "rsvp_full")


def merge(cards, venue_words, pin, is_resale, rank, as_link, after=None, elsewhere=None):
    """The day's cards without the second listings. as_link(e) is a listing as an "also on" link of the card that stays;
    after(hidden, kept) is the site's own last word on that card."""
    found = pairs(cards, venue_words, pin, is_resale, rank, elsewhere)
    into = {id(g): c for g, c, _ in found}
    for g, c, why in found:
        while id(c) in into:  # its card was itself a copy of a third one
            c = into[id(c)]
        links = c.setdefault("_alt_sources", [])
        for a in [as_link(g)] + list(g.get("_alt_sources") or []):
            if a.get("url") and a["url"] != c.get("url") and not any(x.get("url") == a["url"] for x in links):
                links.append(a)
        if why == "same" and not c.get("price") and g.get("price"):  # a resale site's price is its own markup, not the ticket's
            c["price"] = g["price"]
            c.update({k: True for k in _SOLD if g.get(k)})
        for k in _FILL:
            if not c.get(k) and g.get(k):
                c[k] = g[k]
        hosts.merge(c, g)
        if after:
            after(g, c)
    return [e for e in cards if id(e) not in into]
