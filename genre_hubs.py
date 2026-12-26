"""Which shows belong on /rock/ and /folk/, and their style. guide_hubs.py has the pages' settings (SPECS) and comedy_hub.py draws
them, like /jazz/ and /metal/. The Music page's genre filter goes by the same rules (comedy_hub._music_style), so its numbers agree.

A show's genre comes from its source, or is worked out in scrapers.infer_music_genre. Two things there need a second look:
- An Irish pub's whole calendar used to count as folk. A cover band in The Burren's back room isn't: at a pub, the listing has to say so (folk_said).
- Whatever else a rock club does (karaoke, a pub quiz, a drag show) counted as rock.
"""
import re

_CATS = ("music", "clubbing", "dance")

# Rooms that book folk, or Irish music, and little else
_FOLK_ROOMS = re.compile(r"(?i)\bpassim\b|\bdruid\b|\bblack rose\b|mr\.? dooley|canadian[- ]american club")
# Pubs with sessions on some nights and cover bands on others
_PUBS = re.compile(r"(?i)\bburren\b|mccarthy|sally o|\bemmet|brendan behan|plough and stars|banter bar|saint brigid")
_BIG_ROOMS = re.compile(r"(?i)td garden|mgm music hall|house of blues|roadrunner|royale|paradise rock|brighton music hall|xfinity|leader bank")
_FOLK = re.compile(
    r"(?i)\b(?:folk(?! art)\w*|bluegrass|newgrass|americana|celtic|irish (?:trad\w*|music|sessions?|session|tunes|songs?|folk)|(?:trad|irish|scottish|cape breton|old[- ]time) (?:\w+ ){0,2}sessions?|"
    r"traditional (?:(?:irish|celtic|scottish|american|appalachian|folk)\b|musicianship)|seisi[uú]n|c[eé]il[ií]d?h?|fiddl(?:e|es|ing)|banjos?|mandolin|old[- ]time(?:y| music)?|string ?band|sea shant\w+|ch?ant(?:e?y|ies) sing|appalachian?|"
    r"roots (?:music|band|rock|jam)|honky[- ]?tonk\w*|country (?:artist|singer|music|songwriter|band|star|night|rock|duo|trio|legend)|outlaw country|alt[- ]country|singer[-/ ]+song ?wri?ter\w*|song ?writers?(?:'|’)? (?:in the round|night|circle|showcase)|songwriters|"
    r"woody guthrie|john prine|townes van zandt|doc watson|hank williams)\b")
# Said of a pop singer as often as a folk one
_WEAK = re.compile(r"(?i)^(?:singer|songwriter|folk(?:s|lore))")
_NOT_FOLK = re.compile(r"(?i)\b(?:karaoke|trivia|pub quiz|bingo|comedy|candlelight|cover band|school of rock)\b")

_NOT_ROCK = re.compile(
    r"(?i)karaoke|karovation|\bpoetry\b|\bqueeraoke\b|\bquiz\b|\btrivia\b|\bbingo\b|\bopen mic\b|\bcomedy\b|\bdrag\b|lesque\b|\bcabaret\b|watch party|\bcareer summit\b|\(\d{4}\)\s*$|vinyl night|listening party|"
    r"\bcandlelight\b|with the stars\b|\bsoca\b|\breggae\b|\bwailer|\bdance party\b|\bspeed dating\b|\bhip[- ]?hop\b|\bhonors mlk\b|\bshoot your shot\b|\bhot in herre\b|singer[- /]songwriter night")

_STYLES = {
    "folk": (("irish", "Irish & Celtic", "music"), ("bluegrass", "Bluegrass & old-time", "music"), ("country", "Country & Americana", "music"),
             ("songwriter", "Singer-songwriters", "mic"), ("other", "Folk & acoustic", "music")),
    "rock": (("punk", "Punk, emo & metal", "music"), ("tribute", "Tributes & cover bands", "music"), ("jam", "Jam bands", "music"), ("other", "Rock & indie", "music")),
}
_READS = {
    "folk": tuple((k, re.compile(rx, re.I)) for k, rx in (
        ("irish", r"\birish|celtic|\bireland|seisi[uú]n|c[eé]il[ií]|scottish|cape breton|\btrad\b|traditional session|druid|black rose|dooley|mccarthy family"),
        ("bluegrass", r"bluegrass|newgrass|old[- ]time|string ?band|banjo|fiddle|appalach"),
        ("country", r"\bcountry\b|americana|honky|\broots\b|hank williams"),
        ("songwriter", r"song ?writ"))),
    "rock": tuple((k, re.compile(rx, re.I)) for k, rx in (
        ("jam", r"\bjam ?bands?\b|\bhippie hour|\bgrateful dead\b|\bphish\b|\bare dead\b"),
        ("tribute", r"\btribute\b(?! to (?:the )?(?:victims|life))|\bcover(?:s| band)\b|\bthe music of\b|\brecreating\b"),
        ("punk", r"\bpunk\b|\bhardcore\b|\bemo\b|\bscreamo\b|\bska\b|\bmetal\b|metalcore|deathcore|\bdoom\b|\bthrash|\bsludge|grindcore|\bstoner"))),
}


def styles(page):
    return _STYLES[page]


def _title(e):
    return e.get("name") or e.get("title") or ""


def _about(e):
    return f"{e.get('description') or ''} {e.get('about') or ''}"


def folk_said(title, about=""):
    """Does the listing say it's folk, Irish, bluegrass or country? A long write-up names many things, so one word deep in it isn't enough."""
    if _FOLK.search(title or ""):
        return True
    said = {m.group(0).lower(): m.start() for m in reversed(list(_FOLK.finditer(about or "")))}
    strong = [at for w, at in said.items() if not _WEAK.search(w)]
    return bool(strong and (len(said) > 1 or min(strong) < 300))


def genre(e):
    """The show's genre id, or None when nothing says."""
    from scrapers import infer_music_genre
    if "_genre_read" in e:
        return e["_genre_read"]
    title, about, venue = _title(e), _about(e), e.get("venue") or ""
    g = e.get("genre") or infer_music_genre(title, venue, description=e.get("description"), category=e.get("category"))
    if g == "folk_trad" and (_NOT_FOLK.search(title) or _PUBS.search(venue) and (_NOT_FOLK.search(about) or not folk_said(title, about))):
        g = infer_music_genre(title, "", description=e.get("description"))   # by its own words: "Cover Band" is rock
        g = None if g == "folk_trad" else g
    if g == "rock_indie" and _NOT_ROCK.search(title):
        g = None
    e["_genre_read"] = g
    return g


def belongs(page, e):
    """page: "rock" or "folk"."""
    return (e.get("category") or "") in _CATS and genre(e) == {"rock": "rock_indie", "folk": "folk_trad"}[page]


def style_of(page):
    def style(e):
        text = f"{_title(e)} {_about(e)[:300]}" + (f" {e.get('venue') or ''}" if page == "folk" else "")
        k = next((k for k, rx in _READS[page] if rx.search(text)), "")
        if not k and page == "folk" and _BIG_ROOMS.search(e.get("venue") or "") and not _FOLK.search(text):
            return "country"   # a ticket site's word alone: at the big rooms that's nearly always a country act
        return k or "other"
    return style
