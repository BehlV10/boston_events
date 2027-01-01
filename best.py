"""The day's best: a few dozen events out of the hundreds, for the home page's picks (picks_strip.py).

event_rank says how strong a listing is, but below our own picks hundreds of listings tie, and a library's Lego club stood
beside a touring band. score() tells those apart, from what the picks in past roundups had in common (measured Dec 31, 2026,
on both sites):
- several places list it: picked about four times as often,
- it has a photo, or a price: about twice as often,
- it's a one-time thing in its own words (a premiere, a release show, an anniversary, a festival),
- and it isn't routine: story times, drop-ins, office hours, weekly trivia, classes, ads for a club night.
A show in the middle of its run loses less than event_rank takes off, since plays and dance run for weeks.

choose() then spreads them out: one per place, one per show, one for all of a library's branches, a few from one festival,
and each further event of a kind has to be that much better. Our own picks always come first. A quiet day gets a shorter list:
below LEAST nothing is good enough, or a little lower while there are fewer than QUIET. The order is the order of choosing, so any first part of the list is a good list too.

Nothing here needs a person or an AI: every build (GitHub Actions) scores the listings again. Our own picks come from highlights.json;
when those run out, every day still has its list, from the listings alone. So that the same strong rooms don't fill it for a month,
a place chosen on either of the two days before has to be a bit better (AGAIN), and thin() names the days that came out short.
The same file is used in nyc_events and boston_events.
"""
import re

import event_rank

DAY = 36                # on the page at once
MARK = 60               # chosen per day, so that ones that have started can be replaced
LEAST = 56
QUIET, LOWER = 24, 10    # a quiet day goes this much lower, until it has this many
SAME_KIND = 2.5         # off for each event of its kind already chosen
KIND_MAX = 9
AGAIN = 4               # off for a place chosen on the two days before, for each
THIN = 12               # a day of the coming week with fewer is worth a look
PICK = 40               # our own picks

# What a visitor would call the same kind of thing
KINDS = {"music": "Music", "classical": "Music", "clubbing": "DJs & parties", "party": "DJs & parties", "nightlife": "DJs & parties",
         "comedy": "Comedy", "theater": "Theater & dance", "dance": "Theater & dance", "film": "Film", "art": "Art, books & talks",
         "books": "Art, books & talks", "talks": "Art, books & talks", "gaming": "Games & sports", "sports": "Games & sports",
         "fitness": "Out & about", "food": "Out & about", "markets": "Out & about", "outdoors": "Out & about", "community": "Out & about",
         "family": "Kids & family"}
OTHER = "Out & about"
ORDER = ("Music", "DJs & parties", "Comedy", "Theater & dance", "Film", "Art, books & talks", "Games & sports", "Out & about", "Kids & family")

_ROUTINE_RE = re.compile(
    r"(?i)\b(?:story ?times?|storytime|drop-?ins?|open (?:hours|house|studio|shop|play|gym|swim|skate|crafting)|office hours|notary|support group|council on aging|"
    r"training|orientation|info(?:rmation)? session|webinar|esol|esl|english (?:class|conversation|circle)|conversation (?:group|circle|hour)|homework|tutor\w*|tech help|"
    r"computer|résumé|resume|citizenship|financial|literacy|book (?:club|group|discussion)|knit\w*|crochet|stitch|lego|playgroup|play ?group|baby|babies|toddlers?|"
    r"pre-?school|lap ?sit|ages? \d+ ?(?:-|to|–|&|and|\+)|grades? \d|craft(?:ernoon|s|ing)?|coloring|puzzles?|bingo|chess|yoga|pilates|zumba|tai chi|meditation|bootcamp|"
    r"class|classes|lessons?|course|workshop|intro to|beginners?|brunch|happy hour|taco tuesday|open!|closed|weekly|rehears\w+|practice|meeting|volunteer\w*|"
    r"blood drive|flu shots?|clinic|memory cafe|networking|mixer|speed dating|singles|make friends|meet ?up|vision board|armory|commander|"
    r"friday night magic|draft|league|pok[eé]mon|yu-gi-oh|warhammer|play by|storage|parking|gift cards?|season pass|private|rental|101|scavenger|date night|incubator|language exchange|figure drawing|invitational|level \d|technique|immersion|tantric|ceramics|pottery|handbuilding|lab|indoor|play date|make your own|sip (?:and|&) paint|paint (?:and|&) sip|bottomless|tickets? only|add-?on|vip upgrade)\b")
_WEAK_RE = re.compile(r"(?i)\b(?:trivia|karaoke|open mic|jam session|open jam|tour|tours|crawl|cruise|dj night|ladies|guest ?list|free entry|rsvp|bottle service|afterparty|after party|watch party)\b")
_ONCE_RE = re.compile(
    r"(?i)\b(?:festival|fest|anniversary|annual|premiere|(?:album|record|ep|book|single|zine) (?:release|launch)|release (?:show|party)|opening (?:night|reception|day)|"
    r"closing (?:night|day|reception)|final (?:night|show|day|performance)|farewell|reunion|masquerade|parade|procession|fireworks|countdown|"
    r"live score|35 ?mm|70 ?mm|q ?& ?a|in person|in conversation|special guests?|guest selects|tribute|marathon|all[- ]star|championship|showcase|benefit|orchestra|"
    r"symphony|quartet|trio|ballet|opera|first night|lunar new year|solstice|one night only|flea|pop-?up)\b")
_LIBRARY_RE = re.compile(r"(?i)\blibrar(?:y|ies)\b|\bbpl\b|\bnypl\b")
_EVENT_OF_RE = re.compile(r"(?i)\bfirst night\b|\bwinter ?jazz ?fest\b|\bpublic theater'?s? under the radar\b|\bunder the radar\b|\b[\w']+ (?:film |music |jazz |comedy |arts? )?festival\b")
# How often past roundups took one-time events of each kind, as points: 30% of plays and special screenings, 15% of concerts,
# 13% of comedy, 3% of club nights, 2% of classes and food
_KIND_BONUS = {"Theater & dance": 6, "Film": 2, "Music": 4, "Comedy": 4, "DJs & parties": -7, "Games & sports": -2, "Out & about": -3, "Kids & family": -7}
_CLUB_AD_RE = re.compile(r"(?i)\bposh\b")
_REPEAT = {"one-off": 0, "repeats": -5, "weekly": -14, "run": -10}


def kind(e):
    return KINDS.get((e.get("category") or "").lower(), OTHER)


def is_library(e):
    return bool(_LIBRARY_RE.search(f'{e.get("venue")} {e.get("_source_venue")}'))


def score(e, picked=False):
    """`e` has "_rank" (event_rank.tag) and "_repeat" (how often it comes round)."""
    import picks_strip

    name, rep = e.get("name") or "", e.get("_repeat", "one-off")
    s = e.get("_rank", 0) - event_rank._REPEAT[rep] + _REPEAT[rep] + (PICK - 25 if picked else 0)
    s += min(9, 5 * len(e.get("_alt_sources") or []))
    s += 3 * bool(e.get("image") or e.get("page_image")) + 3 * bool(e.get("price"))
    s += 5 * bool(_ONCE_RE.search(name))
    if not picked:
        s -= 22 * bool(_ROUTINE_RE.search(name)) + 14 * bool(_WEAK_RE.search(name))
        s -= 10 * is_library(e) + 6 * bool(_CLUB_AD_RE.search(e.get("_source_venue") or "") or picks_strip._WEEKLY_RE.search(name))
        s += _KIND_BONUS.get(kind(e), 0) + (4 if (e.get("category") or "").lower() in ("books", "talks") else 0)
        s -= 8 * bool(e.get("_venue_unknown") or e.get("venue_unknown"))
        letters = [c for c in name if c.isalpha()]
        s -= 3 * (len(letters) > 12 and sum(c.isupper() for c in letters) > .8 * len(letters))
        if e["_time"].hour < 17 and e["_time"].weekday() < 5:
            s -= 4   # most people are at work
    return s


_CITY_END_RE = re.compile(r" (?:ny|nyc|new york|brooklyn|boston)$")   # "Carnegie Hall - NY" is Carnegie Hall


def _place(e):
    if is_library(e):
        return "library"
    return _CITY_END_RE.sub("", event_rank.venue_key(e.get("venue") or e.get("_source_venue")))


def choose(events, is_pick, limit=MARK, before=()):
    """The best of one day's events, best first. `before`: the places chosen on each of the days before."""
    import picks
    from picks_strip import is_game

    pool = []
    for e in events:
        picked = bool(is_pick(e))
        if picks._eligible(e) and not (is_game(e) and not picked):
            s = score(e, picked) - (0 if picked else AGAIN * sum(_place(e) in day for day in before))
            if picked or s >= LEAST - LOWER:
                pool.append((s, picked, e))
    out, places, titles, kinds, parts = [], set(), set(), {}, {}
    while pool and len(out) < limit:
        def worth(x):
            return (x[0] - SAME_KIND * kinds.get(kind(x[2]), 0), bool(x[2].get("image")), -x[2]["_time"].timestamp())
        best = max(pool, key=worth)
        pool.remove(best)
        s, picked, e = best
        if not picked and (worth(best)[0] < LEAST - 8 - LOWER or (len(out) >= QUIET and (s < LEAST or worth(best)[0] < LEAST - 8))):
            break
        k, place, title = kind(e), _place(e), picks._norm_title(e)
        of = _EVENT_OF_RE.search(e.get("name") or "")
        of = of and of.group(0).lower()
        # KIND_MAX counts for each part of the list that shows at once
        if place in places or title in titles or (of and parts.get(of, 0) >= 3) or kinds.get(k, 0) >= KIND_MAX * (1 + len(out) // DAY):
            continue
        places.add(place)
        titles.add(title)
        kinds[k] = kinds.get(k, 0) + 1
        if of:
            parts[of] = parts.get(of, 0) + 1
        out.append(e)
    return out


def choose_days(dated, is_pick):
    """[(day, the day's best)] for `dated` ([(day, events)], days in order)."""
    out, before = [], []
    for day, events in dated:
        got = choose([e for e in events if "_rank" in e and e.get("_time")], is_pick, before=before)
        before = (before + [{_place(e) for e in got[:DAY]}])[-2:]
        out.append((day, got))
    return out


def thin(days):
    """The days of the coming week whose list is short, for the build's log: a broken reader shows up here first."""
    return [(day, len(got)) for day, got in days[:7] if len(got) < THIN]
