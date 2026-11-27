"""The /holiday/ hub: Christmas, Hanukkah, Kwanzaa and New Year's events around Greater Boston.

It's the markets page's layout (an "Open every day" strip for things like Snowport and Zoo Lights,
day sections split by town, a kind filter, Near Me and a map), with kinds for the whole season
rather than just markets: holiday markets, lights and tree lightings, shows and concerts, Santa and
family events, Hanukkah/Kwanzaa and other traditions, and New Year's Eve.

Holiday markets also stay on /markets-festivals-boston/: they're markets too. This page is the one
place for everything holiday, so NYC's split (a markets page plus a Christmas-markets page that's
a subset of it) doesn't happen here.
"""

import re
from datetime import date, datetime, timedelta

# A title has to name the holiday; a venue or a description saying "holiday" doesn't count.
_HOLIDAY_RE = re.compile(
    r"(?i)\b(?:christmas|x-?mas|holidays?|hanukk?ah|chanukk?ah|menorah|latkes?|kwanzaa|santa(?:'?s)?|"
    r"nutcracker|christmas\s+carol|scrooge|messiah|jingle|yule(?:tide)?|winter\s+solstice|solstice|noel|"
    r"advent|gingerbread|elf|elves|mistletoe|ugly\s+sweater|tree\s+lightings?|first\s+night|"
    r"new\s+year'?s?\s+(?:eve|day|bash|party|celebration|countdown)|nye|reindeer|winter\s+wonderland|festive|"
    r"carol(?:s|ing|ers)?|grinch|polar\s+express|sleigh|stockings?|ornaments?|wreaths?|eggnog|krampus|"
    r"navidad|posadas|revels|snowport|zoo\s*lights|holiday\s+pops|season'?s\s+greetings|winterfest|"
    r"festival\s+of\s+lights|candlelight\s+(?:carol|christmas)|blue\s+christmas|lights?\s+(?:display|stroll|walk|show))\b"
)

# Not holiday events, or not something to go to: closures, hours notices, a jazz singer's name.
_NOT_HOLIDAY_RE = re.compile(
    r"(?i)\b(?:billie\s+holiday|holiday\s+inn|lady\s+day|closed|closure|closing\s+early|no\s+(?:class|classes|events?)|"
    r"holiday\s+(?:hours|schedule|break)|thanksgiving|friendsgiving|black\s+friday|cyber\s+monday|"
    r"volunteer\s+(?:sign|orientation)|toy\s+drive\s+drop|donation\s+drop|registration|application|rental)\b"
)

# The season this page covers: everything up to and including New Year's Day weekend.
def season_end(today=None):
    today = today or date.today()
    year = today.year + 1 if today.month >= 7 else today.year
    return date(year, 1, 4)


def is_holiday_event(e):
    name = e.get("name") or e.get("title") or ""
    return bool(_HOLIDAY_RE.search(name)) and not _NOT_HOLIDAY_RE.search(name)


# First match wins. Markets are decided by the markets classifier (passed in), so a "Holiday Craft
# Fair" is a market; a band playing at the SoWa Christmas Market, a "Holiday Pops" concert or an
# "Elf" screening is a show, by category.
_NYE_RE = re.compile(r"(?i)\b(?:new\s+year'?s?|nye|first\s+night|countdown|ball\s+drop)\b")
_SHOW_CATS = ("music", "classical", "theater", "stage", "dance", "comedy", "film")
_PARTY_RE = re.compile(
    r"(?i)\b(?:bars?|pub\s+crawl|crawl|miracle|sips?|cocktails?|happy\s+hour|party|parties|soir[eé]e|"
    r"ugly\s+sweater|santacon|mingle|socials?|gala|ball|mixer|networking|gathering|reception|"
    r"dinner|brunch|wine|cheese|pairing|potluck|feast|supper|cake|bakehouse|cocoa\s+(?:bar|party))\b")
_TOURS_RE = re.compile(
    r"(?i)\b(?:cruises?|tours?|walks?|walking|strolls?|rides?|parades?|caravan|trolley|hop|crawl|sail|scavenger\s+hunt)\b")
_TRADITIONS_RE = re.compile(
    r"(?i)\b(?:hanukk?ah|chanukk?ah|menorah|latkes?|sufganiy\w*|kwanzaa|solstice|yule|krampus|posadas|"
    r"navidad|three\s+kings|epiphany|revels|(?:christmas|midnight|holiday)\s+mass|christmas\s+eve\s+\w*\s*service|"
    r"vespers|lessons\s+(?:and|&)\s+carols|advent|julbord|lucia|st\.?\s+nicholas)\b")
_LIGHTS_RE = re.compile(
    r"(?i)\b(?:tree\s+lightings?|lighting|lights?|illuminat\w*|lanterns?|luminar\w*|zoo\s*lights|"
    r"enchant|glow\s+wild|lights?\s+spectacular)\b")
_KIDS_RE = re.compile(
    r"(?i)\b(?:santa|elf|elves|kids?|children|family|families|storytime|story\s+time|ages?\s+\d|toddlers?|"
    r"teens?|tweens?|reindeer|polar\s+express|grinch|letters?\s+to|photos?\s+with|pictures?\s+with|"
    r"breakfast\s+with|brunch\s+with|gingerbread)\b")
_WORKSHOP_RE = re.compile(
    r"(?i)\b(?:workshops?|class(?:es)?|making|make\s+(?:your|a|an|two|three|\d)|paint(?:ing)?|diy|"
    r"crafts?|ornaments?|wreaths?|knit\w*|crochet|pottery|candle)\b")
_SHOWS_RE = re.compile(
    r"(?i)\b(?:nutcracker|christmas\s+carol|scrooge|messiah|pops|concerts?|unplugged|choir|chorale|chorus|symphony|"
    r"orchestra|sing[- ]?along|carol\s+sing|caroling|ballet|musical|theat(?:er|re)|show|cabaret|"
    r"burlesque|drag|recital|movies?|films?|screenings?|spectacular|cirque|shows)\b")

HOLIDAY_KINDS = (
    ("hmarket", "🛍️ Holiday markets"),
    ("lights", "✨ Lights & tree lightings"),
    ("shows", "🎭 Shows, concerts & movies"),
    ("family", "🎅 Santa & family"),
    ("workshops", "🎨 Holiday workshops"),
    ("traditions", "🕎 Hanukkah, Kwanzaa & traditions"),
    ("parties", "🍸 Parties, pop-up bars & dinners"),
    ("tours", "🚶 Tours, walks & parades"),
    ("nye", "🥂 New Year's Eve"),
    ("hother", "🎄 More holiday fun"),
)
_KIND_LABELS = dict(HOLIDAY_KINDS)


def holiday_kind(e, is_market_like):
    name = e.get("name") or e.get("title") or ""
    cat = (e.get("category") or "").lower()
    if _NYE_RE.search(name):
        return "nye"
    if cat in _SHOW_CATS:
        return "shows"
    if cat == "clubbing":
        return "parties"
    if _TRADITIONS_RE.search(name):
        return "traditions"
    if _LIGHTS_RE.search(name):
        return "lights"
    if re.search(r"(?i)\b(?:miracle|bar)\b", name):  # "Miracle Holiday Pop-Up", "Tiki Bar" pop-ups
        return "parties"
    if is_market_like(e):
        return "hmarket"
    if _TOURS_RE.search(name):
        return "tours"
    if _PARTY_RE.search(name):
        return "parties"
    if _SHOWS_RE.search(name):
        return "shows"
    if _KIDS_RE.search(name) or cat in ("family", "kids"):
        return "family"
    if _WORKSHOP_RE.search(name):
        return "workshops"
    return "hother"


def collapse_runs(dated, series_key, show_dates=3):
    """One card per run (a nightly Christmas Carol, a weekend-only holiday market) at its first date,
    later dates in "_also": "Also Fri, Dec 4 · Sat, Dec 5 and 9 more dates." Keeps the page short;
    `dated` must be date-sorted. Series open (nearly) every day are the markets split's, not this."""
    groups = {}
    for e in dated:
        groups.setdefault(series_key(e), []).append(e)
    out = []
    for first, *rest in groups.values():
        t0 = first.get("_time")
        days = []
        for r in rest:
            t = r.get("_time")
            if not isinstance(t, datetime) or (isinstance(t0, datetime) and t.date() == t0.date()):
                continue
            label = t.strftime("%a, %b %-d")
            if label not in days:
                days.append(label)
        if days:
            more = f" and {len(days) - show_dates} more dates" if len(days) > show_dates else ""
            first = {**first, "_also": f"Also {' · '.join(days[:show_dates])}{more}."}
        out.append(first)
    return out


def holiday_kind_label(kind):
    return _KIND_LABELS.get(kind, "")


def filter_holiday(events, today=None):
    """Holiday events from any category, up to the season's end (New Year's weekend)."""
    from template import _parse_event_eastern_date
    last = season_end(today)
    out = []
    for e in events:
        if not is_holiday_event(e):
            continue
        d = _parse_event_eastern_date(e)
        if d and d > last:
            continue
        out.append(e)
    return out


HOLIDAY_CSS = """
  .mk-k-hmarket { background:#fbe6e2; color:#a8321f; }
  .mk-k-lights { background:#fff4d6; color:#8a5a00; }
  .mk-k-shows { background:#ece6fb; color:#5b3aa8; }
  .mk-k-family { background:#e6f3ea; color:#2f6f4f; }
  .mk-k-traditions { background:#e3ecfb; color:#2b4f91; }
  .mk-k-nye { background:#f3f0e6; color:#6b5a1f; }
  .mk-k-workshops { background:#fdeef6; color:#9a2f6a; }
  .mk-k-parties { background:#e6f6f6; color:#1f6b6b; }
  .mk-k-tours { background:#eef3e0; color:#4d6319; }
  .mk-k-hother { background:#f1f1f1; color:#555; }
  [data-theme="dark"] .mk-k-hmarket { background:#3d1c16; color:#ffb4a3; }
  [data-theme="dark"] .mk-k-lights { background:#3a2e10; color:#ffd98a; }
  [data-theme="dark"] .mk-k-shows { background:#2a2140; color:#cdb8ff; }
  [data-theme="dark"] .mk-k-family { background:#1b3326; color:#a6e3bf; }
  [data-theme="dark"] .mk-k-traditions { background:#1a2840; color:#a9c4ff; }
  [data-theme="dark"] .mk-k-nye { background:#332d18; color:#eedc9a; }
  [data-theme="dark"] .mk-k-workshops { background:#3a1a2c; color:#ffb3da; }
  [data-theme="dark"] .mk-k-parties { background:#143434; color:#9fe0e0; }
  [data-theme="dark"] .mk-k-tours { background:#26301a; color:#cfe39a; }
  [data-theme="dark"] .mk-k-hother { background:#2a2a2a; color:#ccc; }
"""
