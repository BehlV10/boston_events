"""What a dance's own words say: when it starts, what it costs, whether it is off. Written for swing and contra
organizers' posts, which are free text.

The same file is used by the NYC and Boston sites: change both copies.
"""
import re

_CLOCK_LINE_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(?:([ap])\.?m\b|(?:[-\u2013\u2014]|to\b)\s*\d{1,2}(?::\d{2})?\s*([ap])\.?m\b)", re.I)
_DOORS_RE = re.compile(r"\bdoors?(?:\s+open)?(?:\s+at)?\s*:?\s*(\d{1,2}(?::\d{2})?\s*[ap]\.?m\b)", re.I)

_OFF_RE = re.compile(
    r"^\W*(?:this (?:event|dance|week)|tonight)?\s*(?:is |has been )?(?:cancel+ed|postponed|on hiatus)\b"
    r"|\b(?:is|are|has been|have been|been) (?:cancel+ed|postponed)\b"
    r"|\b(?:break|closed)\W{1,5}(?:returns?|back|see you)\b|\bon (?:winter|summer|holiday|christmas) break\b", re.I)


def swing_clock(text):
    """(19, 30) from "7:30-9:30 pm", (21, 30) from "9:30-12:00 midnight", (20, 30) from "8:30 to 12:30am": the
    first time in a dance's listing, the start of its range. A start left without am/pm is in the evening."""
    text = re.sub(r"(\d)\s*(?:midnight)\b", r"\1am", text or "", flags=re.I)
    m = _CLOCK_LINE_RE.search(text)
    if not m or not 1 <= int(m.group(1)) <= 12 or int(m.group(2) or 0) > 59:
        return None
    half = (m.group(3) or "p").lower()
    return int(m.group(1)) % 12 + (12 if half == "p" else 0), int(m.group(2) or 0)


def start_clock(text):
    """When people can come: the doors if the text gives them, else the first time in it."""
    doors = _DOORS_RE.search(text or "")
    return swing_clock(doors.group(1)) if doors else swing_clock(text)


# Prices that aren't what someone buying a ticket now pays to get in
_OTHER_PRICE_RE = re.compile(r"early.?bird|\bthru\b|student|senior|\bmembers?\b|\blate.?night\b|after \d|workshop|\bclass(?:es)?\b|\blessons?(?: only)?\b|"
                             r"\bvip\b|open bar|upgrade|drink|\bfood\b|donat|raffle|prize|children|under \d|group of", re.I)
_TIER_RE = re.compile(r"\bvip\b|workshop|open bar", re.I)
_FREE_RE = re.compile(r"\bfree (?:admission|entry|entrance|event|dance party|show|to (?:attend|enter|the public))\b|\b(?:admission|entry|entrance|event) is free\b"
                      r"|\badmission\s*:\s*free\b|^\W*free\W*$", re.I)


def door_price(lines):
    """'$30–$35' from a dance's ticket lines: general admission, in advance and at the door. Early-bird, student, member,
    workshop and VIP prices are left out, and so is a bare door price right under a workshop's. "Free" or "No Cover" only
    when the text says that of admission."""
    amounts, tier = set(), False
    for line in lines:
        # "$30 Dance only, $35 with Lesson, $15 Late Night": one price to a clause. In "$15 ($10 w/ student ID)" the
        # bracket is another price; in "$25 – Late Night (door only)" or "$49 (thru Dec 14)" it says what the price is.
        for clause in re.split(r",(?=\s*\$)|;", line):
            clause = re.sub(r"\([^)]*\$[^)]*\)", " ", clause)
            found = [float(x) for x in re.findall(r"\$\s?(\d{1,3}(?:\.\d{2})?)(?![\d,])", clause)]
            if _TIER_RE.search(clause) and (found or len(clause.split()) <= 4):   # "VIP TICKETS", not a sentence about the VIP room
                tier = True
                continue
            if not found:
                if re.search(r"general admission", clause, re.I):
                    tier = False
                continue
            if re.search(r"\bgeneral\b", clause, re.I):
                tier = False
            with_lesson = re.search(r"\bwith (?:the )?lesson\b", clause, re.I)
            if tier or (_OTHER_PRICE_RE.search(clause) and not with_lesson):
                continue
            amounts |= {a for a in found if a}
    if amounts:
        lo, hi = min(amounts), max(amounts)
        fmt = lambda v: f"${v:g}" if v == int(v) else f"${v:.2f}"
        return fmt(lo) if lo == hi else f"{fmt(lo)}–{fmt(hi)}"
    if any("$" in line for line in lines):
        return None   # it costs something we can't tell: never call it free
    if any(re.search(r"\bno cover\b", line, re.I) for line in lines):
        return "No Cover"
    return "Free" if any(_FREE_RE.search(line) for line in lines) else None


def is_off(title, lines):
    """True when a dance's own text says it isn't happening: "Cancelled", "No Fram, see you in 2027!", "Break – Returns January 5th"."""
    words = {w for w in re.findall(r"[a-z]{4,}", title.lower())} - {"night", "dance", "jam", "swing", "with", "weekly"}
    for line in [title] + lines:
        if _OFF_RE.search(line):
            return True
        m = re.match(r"^\W*no\s+(.{1,60})", line, re.I)
        if m and (words & set(re.findall(r"[a-z]{4,}", m.group(1).lower())) or re.match(r"(?:swing )?(?:dance|dancing|social|class)\b(?! experience| partner)", m.group(1), re.I)):
            return True
    return False
