"""Things you wouldn't have found: a few odd, small or free events for the top of the home page.

picks.py asks which listings are the strongest, which favors names everyone knows. This asks the opposite:
what here would a person who already knows about the big shows be glad to hear about? An event gets in only
when its title (or, for a few exact phrases, its description) says it's something out of the ordinary, and
the card says what that is. Then one-offs, free or cheap nights and a venue's own calendar go first.

Never in: pro sports, arenas and big theaters, resale and big-ticket sites, touring brands, holiday standards,
promoter parties, singles nights, business events, anything dear or sold out. When fewer than MIN_SHOWN are
good enough, the block isn't shown at all. The same file is used in nyc_events and boston_events.
"""
import re
from datetime import datetime, timedelta
from html import escape

import event_rank
import picks

ON = False          # off since the "Our picks" strip took its place (picks_strip.py)
LIMIT = 6
MIN_SHOWN = 3
MAX_PRICE = 40
MAX_PER_KIND = 1
DAYS_AHEAD = 4          # tonight first; the next few days fill what's left

# (what the card says, words in the title). The first that matches names the event, so the rarest come first.
KINDS = [
    ("Look up at the sky", r"supermoon|full moon (?:hike|walk|paddle)|moonrise|star ?gazing|star party|telescopes?\b|meteor|astronomy night|planetarium"),
    ("Hands-on hacking", r"circuit hacking|solder\w*|hack ?night|hacker ?space|open (?:lab|shop) night|synth(?:esizer)? (?:petting|build|meet)|microcontroller|robot(?:s|ics)? (?:night|build|battle|fight)"),
    ("Strange and spooky", r"s[eé]ance|oddities|taxidermy|haunted|ghost (?:stor|hunt|tour)|occult|tarot (?:night|party)|cryptid|macabre|morbid|obscura"),
    ("Puppets", r"puppet\w*|marionette"),
    ("Circus and sideshow", r"circus|sideshow|aerial(?:ist)?s? (?:show|cabaret|arts? show|performance)|fire (?:spinning|dancing)|clowns?\b|juggl\w+"),
    ("Drag with a twist", r"\bdrag\b(?!.*\bbrunch).*\b(?:does|parody|musical|bingo|story|tribute|wrestling|cabaret|on ice|race)\b|\b(?:does|parody|musical)\b.*\bdrag\b(?!.*brunch)"),
    ("Burlesque and variety", r"burlesque|boylesque|slutcracker|vaudeville|variety (?:show|hour|night)|cabaret of|freak show"),
    ("Live magic", r"\bmagic (?:show|night|hour)|magicians?\b|mentalis[mt]|sleight of hand"),
    ("Out loud and unscripted", r"poetry slam|slam poetry|story ?slam|story ?telling|liars|\bthe moth\b|power ?point (?:night|party|karaoke)|read(?:ing)? party|silent book"),
    ("Real film, small room", r"\b(?:8|16|35|70) ?mm\b|super ?8|film fest(?:ival)?|shorts (?:night|program)|experimental film|cult (?:film|movie|classic)|midnight movie|live score|vhs|silent film"),
    ("Anime and sci-fi", r"anim[eé]|sci-?fi|science fiction|cosplay|manga"),
    ("Swap, mend and trade", r"(?:clothing|book|plant|seed|record|zine|puzzle|toy|cookie) swap|repair caf[eé]|fix-?it clinic|mending (?:circle|night)|stoop sale|zine (?:fest|fair|night|making)"),
    ("Night market", r"night market|flea (?:market)?\b.*night|punk (?:flea|rock flea)|makers'? market.*night|oddities (?:market|flea)"),
    ("Everybody sings", r"sing-?a-?long|community sing|shape ?note|sacred harp|sea shant\w+|shanty|wassail|carol(?:ing|ling)|choir! choir"),
    ("Rare sounds", r"theremin|gamelan|hurdy|throat sing\w*|modular synth|noise (?:show|night)|drone (?:night|music)|sound bath.*(?:gong|organ)|organ (?:recital|concert)|carillon|klezmer|balkan|hardanger|polka|raga|qawwali|cumbia sonidera|zydeco|unsilent night"),
    ("Costumes welcome", r"costume (?:party|ball|night)|masquerade|renaissance f|larp|steampunk|krampus"),
    ("Games you don't see much", r"mah-?jongg?|go club|shogi|pinball|killer queen|jigsaw|puzzle (?:race|hunt|competition)|scavenger hunt|spelling bee|murder mystery|megagame|arm wrestling|cornhole championship|crokinole"),
    ("Outside after dark", r"night (?:hike|walk|paddle|ride)|owl (?:prowl|walk)|lantern (?:walk|parade)|bat walk|bonfire|torchlight"),
    ("Wild food and nature", r"forag\w+|mushroom|mycolog\w*|fung(?:i|us)|birding|bird walk|beekeep\w+|ferment\w*"),
    ("Make something odd", r"drink ?(?:&|and|n) ?draw|dr\.? sketchy|figure drawing (?:party|social)|sketch (?:crawl|night)|comics? (?:jam|night)|felt(?:ed|ing) \w+"),
    ("Wheels and blades", r"roller (?:disco|skat\w+|derby)|skate (?:night|jam)|critical mass|bike (?:party|polo)|alleycat"),
    ("Dance like it's another decade", r"contra ?danc\w+|ceilidh|c[eé]ili|swing dance|lindy|silent disco|disco (?:bingo|yoga)|northern soul|soul night|\b(?:70|80|90)s? (?:prom|night)|barn dance|square danc\w+"),
    ("Odd bits of the city", r"secret (?:show|tunnel|garden|history|subway)|hidden (?:history|city)|cemetery (?:tour|walk|concert)|(?:in|from) the crypt|crypt sessions|catacomb\w*|subway (?:history|art|car)|nostalgia train|lighthouse|tugboat|power ?house tour|behind the scenes"),
    ("Comedy with rules", r"roast battle|comedy (?:game show|experiment|bingo)|(?:stoned|drunk|high) .*(?:comedy|philosoph|shakespeare)|improvised (?:musical|shakespeare|opera|d&d)|game show"),
]
# Good, but on somewhere every night of the week, so the rarer kinds go ahead of them
_COMMON = {"Comedy with rules", "Drag with a twist", "Burlesque and variety", "Out loud and unscripted", "Anime and sci-fi"}
_KINDS = [(label, re.compile(pat, re.I)) for label, pat in KINDS]

# Known to everyone already, or an ad dressed as an event
_KNOWN_RE = re.compile(
    r"nutcracker(?<!slutcracker)|rockettes|christmas spectacular|blue man|shen yun|cirque du|disney|harry potter|\belf\b|home alone|polar express|"
    r"die hard|wonderful life|nightmare before christmas|love actually|christmas carol\b|holiday pops|messiah|candlelight|trans-siberian|"
    r"immersive (?:van gogh|experience)|museum of ice cream|\bvs\.? |speed dating|singles|bar crawl|pub crawl|bottle service|guest ?list|"
    r"new year'?s? (?:eve|special|party|countdown)|\bnye\b|ball ?drop|bollywood|desi saturdays|network(?:ing)?\b|real estate|invest(?:or|ing|ment)|crypto|webinar|certification|open house|info session|support group|"
    r"reggaeton|rooftop party|boat party|yacht|cruise|day party|ladies night|paint (?:and|&|n) sip|tour ticket|audio tour|self-guided|cancel", re.I)
_BIG_RE = re.compile(
    r"\bgarden\b(?<=square garden)|td garden|barclays|radio city|ubs arena|prudential center|yankee stadium|citi field|fenway|gillette|metlife|"
    r"broadway|beacon theat|kings theat|terminal 5|brooklyn (?:steel|paramount)|hammerstein|hulu theater|carnegie|lincoln center|metropolitan opera|"
    r"wang theat|shubert|opera house|colonial theat|orpheum|mgm music|leader bank|agganis|roadrunner|house of blues|symphony hall|big night live|"
    r"wilbur|city winery|alamo drafthouse|\bamc\b|regal|showcase cinema|landmark theat|cin[eé]polis|cmx", re.I)
_BIG_SOURCE_RE = re.compile(r"ticketmaster|seatgeek|stubhub|gametime|axs\b|fever\b|posh\b|vivid", re.I)
_SKIP = picks.SKIP_CATEGORIES | {"sports", "fitness", "family", "deals", "tech", "community service"}
# Regular club nights and lessons can show a single date, so "one time only" isn't said of them
_REGULAR_RE = re.compile(r"\b(?:club|weekly|monthly|meeting|meet-?up|class|series|every|beginner|lesson|annual|bingo|league|karaoke|anim[eé]|open (?:mic|set)|game night|sketch night|drink (?:&|and|n) draw|silent disco|(?:mon|tues|wednes|thurs|fri|satur|sun)days?)\b", re.I)
_YOUNG_RE = re.compile(r"\b(?:kids?|teens?|tweens?|toddlers?|bab(?:y|ies)|children|family|grades?|ages? \d+|seniors?|stretch|all levels)\b", re.I)


def kind(e):
    """What makes this one out of the ordinary, or None."""
    title = e.get("name") or ""
    return next((label for label, pat in _KINDS if pat.search(title)), None)


def _low_price(e):
    """The cheapest price in dollars: 0 when free, None when the listing doesn't say."""
    import template

    if template._is_event_free(e):
        return 0
    m = re.search(r"\$\s?(\d+(?:\.\d+)?)", str(e.get("price") or ""))
    return float(m.group(1)) if m else None


def _open(e):
    venue = f'{e.get("venue") or ""} {e.get("_source_venue") or ""}'
    title = e.get("name") or ""
    if (e.get("category") or "").lower() in _SKIP or not picks._eligible(e):
        return False
    if _KNOWN_RE.search(title) or _YOUNG_RE.search(title) or _BIG_RE.search(venue) or _BIG_SOURCE_RE.search(e.get("_source_venue") or ""):
        return False
    price = _low_price(e)
    return price is None or price <= MAX_PRICE


def _score(e, today):
    s = e.get("_rank", 0) * .3   # a little of the general order, to settle ties
    price = _low_price(e)
    s += 14 if price == 0 else 8 if price is not None and price <= 15 else 0 if price is not None else -3
    s -= 9 * (e["_time"].date() - today).days
    if (e.get("description") or e.get("about")):
        s += 6
    if kind(e) in _COMMON:
        s -= 20
    return s


def why(e, repeat=None):
    """The few words on the card: what it is, then why it's easy to say yes."""
    price = _low_price(e)
    bits = [kind(e)]
    if price == 0:
        bits.append("free")
    elif price is not None:
        bits.append(f"${price:g}")
    if repeat == "one-off" and not _REGULAR_RE.search(e.get("name") or "") and not re.search("meetup|library", e.get("_source_venue") or "", re.I):
        bits.append("one time only")
    return ", ".join(b for b in bits if b)


def _same_venue(a, b):
    """"The Tiny Cupboard" and "The Tiny Cupboard Comedy Club & Game Bar" are one place."""
    short, long = sorted((a, b), key=len)
    return a == b or (len(short.split()) > 1 and long.startswith(short + " "))


def _day_groups(dated):
    return picks._dated(dated) if hasattr(picks, "_dated") else dated


def choose(dated, now=None, limit=LIMIT):
    """[(event, why)] in time order, or [] when there aren't MIN_SHOWN good ones."""
    now = now or datetime.now(picks.EASTERN)
    dated = _day_groups(dated)
    picks._ranked(dated)
    today, last = now.date(), now.date() + timedelta(days=DAYS_AHEAD)
    pool, dates = [], {}
    for _day, evs in dated:
        for e in evs:
            if e.get("_time"):
                dates.setdefault(picks._norm_title(e), set()).add(e["_time"].date())
                if today <= e["_time"].date() <= last and e["_time"] >= now - timedelta(minutes=30) and kind(e) and _open(e):
                    pool.append(e)
    repeat = lambda e: "one-off" if len(dates[picks._norm_title(e)]) == 1 else "repeats"
    out, venues, kinds = [], set(), {}
    for e in sorted(pool, key=lambda e: (-_score(e, today) - (10 if repeat(e) == "one-off" else 0), e["_time"])):
        v, k = event_rank.venue_key(e.get("venue") or e.get("_source_venue")), kind(e)
        if any(_same_venue(v, seen) for seen in venues) or kinds.get(k, 0) >= MAX_PER_KIND:
            continue
        venues.add(v)
        kinds[k] = kinds.get(k, 0) + 1
        out.append((e, why(e, repeat(e))))
        if len(out) >= limit:
            break
    return sorted(out, key=lambda x: x[0]["_time"]) if len(out) >= MIN_SHOWN else []


def _when(t, today):
    time = t.strftime("%-I:%M %p").replace(":00 ", " ")
    days = (t.date() - today).days
    return f"{'Tonight' if t.hour >= 17 else 'Today'}, {time}" if days == 0 else f"{t.strftime('%a')}, {time}"


def home_html(dated, now=None, prefix="", slug_of=None):
    """The homepage block, or "" when it's off or there's too little worth showing."""
    if not ON:
        return ""
    from venue_pages import display_venue

    now = now or datetime.now(picks.EASTERN)
    items = []
    for e, reason in choose(dated, now):
        slug = e.get("_page_slug") or (slug_of(e) if slug_of else None)
        href, external = (f"{prefix}e/{slug}/", False) if slug else (e["url"], True)
        target = ' target="_blank" rel="noopener"' if external else ""
        venue = display_venue(e.get("venue") or e.get("_source_venue") or "")
        items.append(
            f'<li class="pk" data-epoch="{int(e["_time"].timestamp())}"><a class="pk-a" href="{escape(href)}"{target}>'
            f'<span class="pk-when">{escape(_when(e["_time"], now.date()))}</span>'
            f'<span class="pk-title">{escape(e["name"].strip())}</span>'
            f'<span class="pk-meta">{escape(venue)}</span><span class="pk-why">{escape(reason)}</span></a></li>')
    if not items:
        return ""
    return (f'<style>{picks.CSS}{CSS}</style><section class="pk-wrap" id="finds" aria-label="Things you wouldn\'t have found">'
            f'<div class="pk-head"><h2>Things you wouldn\'t have found</h2></div><ol class="pk-list">{"".join(items)}</ol></section>{picks.JS}')


CSS = """
.pk-why { font-size:12px; margin-top:auto; padding-top:6px; color:var(--fg); }
#finds { margin-bottom:12px; }
"""
