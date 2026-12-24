"""Listings that contradict themselves, whichever source they came from.

broken_title()  a title that is a line of a schedule or a ticket list ("doors at 7pm / ends at 1am"): a reader cut one
                event's text in two. Such a listing is dropped.
called_off()    a description that opens by saying the event is cancelled or postponed. Dropped too.
problems()      listings whose own text argues with the card: "Free" beside ticket prices, a night its text calls off, a
                roundup's name where the venue goes. The crawl reports new ones (source_health.py) so someone looks.

The same file is used by the NYC and Boston sites: change both copies.
"""
import re

_BROKEN_TITLE_RE = re.compile(
    r"^\W*(?:doors?\s*(?:open\w*|at|@|:)?\s*:?\s*\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\b|/|$)"
    r"|\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?\s*(?:(?:[-–—]|to|until)\s*(?:\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?|late|close|midnight))?\W*$"
    r"|\$\s?\d+(?:\.\d{2})?\s*(?:[-–—]\s*)?(?:general admission|at the door|advance(?: tickets?)?|door)\W*$"
    r"|(?:get )?tickets?(?: here| on sale now)?\W*$|all ages\W*$|(?:18|21)\s*\+\W*$)", re.I)
_TICKET_RE = re.compile(r"\$\s?[1-9]\d*(?:\.\d{2})?\s*(?:[-–—]\s*)?(?:general admission|advance tickets?|tickets?\b|admission|at the door|cover)"
                        r"|\b(?:general admission|admission|tickets?|cover|door)\s*(?:is|are|price)?\s*[:–—-]?\s*\$\s?[1-9]\d*", re.I)
_FREE_OPTION_RE = re.compile(r"\bfree\s+(?:admission|entry|entrance|tickets?|with|before|for|until|rsvp|event|show)\b|suggested|donat|optional|pay what", re.I)
_OFF_RE = re.compile(r"^\W*(?:cancell?ed|postponed)\b|\b(?:event|show|dance|class|performance|tonight|night) (?:is|has been) (?:cancell?ed|postponed)\b", re.I)
_CALLED_OFF_RE = re.compile(
    r"^\W*(?:cancell?ed|postponed)\b(?! (?:flights?|plans|culture))|^\W*(?:this|tonight'?s|the)\s+(?:[\w-]+\s+){0,4}?"
    r"(?:event|show|concert|dance|class|session|performance|program|meetup|talk|workshop)\s+(?:is|has been|was)\s+(?:now\s+)?(?:cancell?ed|postponed)\b", re.I)
_ROUNDUP_RE = re.compile(r"^(?:this week in\b|things to do\b|donyc\b|do617\b|allevents\b|resident advisor\b)", re.I)


def broken_title(name):
    """True for "doors at 7pm / ends at 1am", "7:00pm - 9:00pm", "$20 at the door", "Tickets"."""
    return bool(_BROKEN_TITLE_RE.match(name or ""))


def called_off(description):
    """True for "THIS EVENT HAS BEEN POSTPONED. A new date will be ..." at the start of an event's text."""
    return bool(_CALLED_OFF_RE.match(description or ""))


def problems(sources):
    """[{"source", "title", "date", "url", "problem"}] over crawl results ({"venue", "events"})."""
    found = []
    for source in sources:
        for e in source.get("events") or []:
            if e.get("_cancelled"):
                continue
            about = " ".join(str(e.get("description") or "").split())
            if broken_title(e.get("name")):
                what = "the title is a line of a schedule"
            elif _ROUNDUP_RE.match(str(e.get("venue") or "")):
                what = f"the venue is the roundup's own name ({e['venue']})"
            elif str(e.get("price") or "").strip().lower() == "free" and _TICKET_RE.search(about) and not _FREE_OPTION_RE.search(about):
                what = "marked free, but its text gives ticket prices"
            elif _OFF_RE.search(about):
                what = "its text says it is cancelled"
            else:
                continue
            found.append({"source": source.get("venue"), "title": e.get("name"), "date": e.get("date"), "url": e.get("url"), "problem": what})
    return found
