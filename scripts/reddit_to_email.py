#!/usr/bin/env python3
"""Turn a Reddit roundup post (reddit/*.md) into the body of the weekly email.

The email carries the post's own words: the same picks, links, times, prices and the
hand-written notes from highlights.json. Only Reddit-only wording changes: the title comment
becomes the subject line and "add anything I missed below" becomes "reply to this email". A
weather row for the post's days and a link to /highlights/ go on top. Nothing is written or summarized by a model.

    python3 scripts/reddit_to_email.py reddit/week-of-2026-11-30.md          # write email/week-of-2026-11-30.html
    python3 scripts/reddit_to_email.py reddit/week-of-2026-11-30.md --copy   # ...and copy the HTML to the clipboard

Long posts are cut down to fit under Gmail's clipping size (see trim_for_email); the picks that
stay are unchanged. The roundup scripts call write_email() themselves, so each new post gets an email version too.
Paste the HTML into the email's rich text module (Advanced > Source code) in HubSpot, set the
subject and preview text it prints, and send yourself a test before sending to the list.
"""
import json
import os
import re
import subprocess
import urllib.request
from collections import Counter
from datetime import date
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- Per-site settings (the NYC copy of this file differs only here) ---
NEWSLETTER = "Wicked Boston Events Weekly"
SITE_URL = "https://www.wickedbostonevents.com/"
HIGHLIGHTS_URL = "https://www.wickedbostonevents.com/highlights/"
WEATHER_COORDS = (42.3601, -71.0589)  # Boston, MA
ACCENT = "#2563eb"

# Who each email goes to in HubSpot (portal 21877722). A cloned email keeps the old email's
# subscription type and list, so the newsletter-email skill sets these on every copy and checks them.
AUDIENCES = {
    "weekday": {"name": "Boston Weekday Picks", "subscription_type_id": 4222755005, "list_id": 11},
    "weekend": {"name": "Boston Weekend Picks", "subscription_type_id": 4222755227, "list_id": 12},
}
# ---

GMAIL_CLIP_BYTES = 102 * 1024   # Gmail hides everything after ~102KB ("[Message clipped]")
# HubSpot's size check counts ~2.9x this HTML (it rewrites every link for click tracking and adds
# its template); its "not at risk" zone ends at 80KB, so the body itself has to stay near 20KB.
EMAIL_BUDGET_BYTES = 20 * 1024
SIZE_WARN_BYTES = EMAIL_BUDGET_BYTES

_REPLY_LINE = "Know something we missed? Just hit reply and tell us."
# Sentences that only make sense on Reddit ("add anything I missed below", "drop it in the comments")
_REDDIT_ASK = re.compile(r"[^.!?]*\b(?:add anything|drop it|in the comments|comment|upvote)\b[^.!?]*[.!?]", re.I)
_REDDIT_BELOW_ASK = re.compile(r"[^.!?]*\bbelow\b[^.!?]*[.!?]", re.I)
_COMMENTS_PAREN = re.compile(r"\s*\([^)]*\bcomments?\b[^)]*\)", re.I)


def _inline(text):
    t = escape(text, quote=False)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}" style="color:{ACCENT};text-decoration:none;">{m.group(1)}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    return t


def _emailify(line):
    """Swap Reddit-only asks for an email one; everything else is kept word for word."""
    cleaned = _COMMENTS_PAREN.sub("", line)
    if _REDDIT_ASK.search(cleaned):
        cleaned = _REDDIT_ASK.sub("", cleaned).rstrip()
        cleaned = re.sub(r"\bbelow\b", "here", cleaned, flags=re.I)
        return (cleaned + " " + _REPLY_LINE).strip()
    if _REDDIT_BELOW_ASK.search(cleaned):
        return (_REDDIT_BELOW_ASK.sub("", cleaned).rstrip() + " " + _REPLY_LINE).strip()
    return cleaned


def split_post(md):
    """(title, body) from a post whose first line is <!-- Title: ... --> or a # heading."""
    m = re.match(r"\s*<!--\s*Title:\s*(.*?)\s*-->\s*", md, re.S) or re.match(r"\s*#\s+(.+?)\n+", md)
    if m:
        return m.group(1).strip(), md[m.end():]
    return "", md


_WMO = {
    0: ("☀️", "Clear"), 1: ("🌤️", "Mostly clear"), 2: ("⛅", "Partly cloudy"), 3: ("☁️", "Overcast"),
    45: ("🌫️", "Fog"), 48: ("🌫️", "Fog"),
    51: ("🌦️", "Light drizzle"), 53: ("🌦️", "Drizzle"), 55: ("🌧️", "Drizzle"),
    61: ("🌦️", "Light rain"), 63: ("🌧️", "Rain"), 65: ("🌧️", "Heavy rain"),
    71: ("🌨️", "Light snow"), 73: ("🌨️", "Snow"), 75: ("❄️", "Heavy snow"),
    80: ("🌦️", "Showers"), 81: ("🌧️", "Showers"), 82: ("🌧️", "Heavy showers"),
    95: ("⛈️", "Thunderstorms"),
}
_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_HEADING_DATE_RE = re.compile(
    r"(?:MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY),?\s+([A-Z]{3})[A-Z]*\.?\s+(\d{1,2})\b"
)


def _post_day(md_path):
    """The day a post is for, from its file name ("weekday-roundup-2026-12-28.md"), or None."""
    m = re.search(r"\d{4}-\d{2}-\d{2}", os.path.basename(md_path or ""))
    try:
        return date.fromisoformat(m.group()) if m else None
    except ValueError:
        return None


def _extract_dates(body, ref_year=None, on=None):
    """Return sorted unique ISO dates found in day headings (e.g. 'FRIDAY, NOV 27'), in the year of `on` (the post's
    day; today if not given): a December post turned into an email in January still asks for December's weather."""
    today = on or date.today()
    year = ref_year or today.year
    found = []
    for mon_s, day_s in _HEADING_DATE_RE.findall(body.upper()):
        m = _MONTHS.get(mon_s.lower())
        if not m:
            continue
        y = year + 1 if (m == 1 and today.month == 12) else year
        try:
            d = date(y, m, int(day_s)).isoformat()
            if d not in found:
                found.append(d)
        except ValueError:
            continue
    return sorted(found)[:5]



# "Nov 27–29", "Nov 30–Dec 3", "Fri Nov 27 – Sun Nov 29"
_TITLE_RANGE_RE = re.compile(
    r"\b([A-Z][a-z]{2})[a-z]*\.?\s+(\d{1,2})\s*[–—-]\s*(?:(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*,?\s+)?(?:([A-Z][a-z]{2})[a-z]*\.?\s+)?(\d{1,2})\b"
)


def _dates_from_title(title, ref_year=None, on=None):
    """ISO dates for the range in a title like 'NYC weekend roundup: Nov 27–29' (at most 7 days)."""
    for mon1, d1, mon2, d2 in _TITLE_RANGE_RE.findall(title or ""):
        m1, m2 = _MONTHS.get(mon1.lower()), _MONTHS.get((mon2 or mon1).lower())
        if not (m1 and m2):
            continue
        today = on or date.today()
        y1 = ref_year or (today.year + 1 if (m1 == 1 and today.month == 12) else today.year)
        y2 = y1 + 1 if m2 < m1 else y1
        try:
            start, end = date(y1, m1, int(d1)), date(y2, m2, int(d2))
        except ValueError:
            continue
        if 0 <= (end - start).days < 7:
            return [date.fromordinal(start.toordinal() + i).isoformat() for i in range((end - start).days + 1)]
    return []


def fetch_weather_strip(body, ref_year=None, title="", on=None):
    """Fetch Boston daily forecast from Open-Meteo for the days in `body` and render a compact email table."""
    dates = _extract_dates(body, ref_year=ref_year, on=on) or _dates_from_title(title, ref_year=ref_year, on=on)
    if not dates:
        return ""
    lat, lon = WEATHER_COORDS
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
           f"&daily=weather_code,temperature_2m_max,temperature_2m_min&temperature_unit=fahrenheit"
           f"&timezone=America/New_York&start_date={dates[0]}&end_date={dates[-1]}")
    try:
        with urllib.request.urlopen(url, timeout=6) as resp:
            daily = json.loads(resp.read().decode("utf-8")).get("daily", {})
        times = daily.get("time") or []
        codes = daily.get("weather_code") or []
        highs = daily.get("temperature_2m_max") or []
        lows = daily.get("temperature_2m_min") or []
    except Exception:
        return ""
    parts = []
    want = set(dates)
    for t, code, hi, lo in zip(times, codes, highs, lows):
        if t not in want:
            continue
        d = date.fromisoformat(t)
        icon, _ = _WMO.get(int(code), ("🌡️", ""))
        day_lbl = d.strftime("%a")
        parts.append(f'<span style="white-space:nowrap;"><strong>{day_lbl}</strong> {icon} {round(hi)}&deg;/{round(lo)}&deg;</span>')
    if not parts:
        return ""
    return (
        '<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 14px;'
        'margin:0 0 16px;font-size:13px;color:#334155;line-height:1.4;text-align:center;">'
        f'{" &nbsp;&middot;&nbsp; ".join(parts)}'
        '</div>'
    )


def _header_html(cta_url=SITE_URL, cta_label="Browse full live calendar &rarr;"):
    return (
        '<div style="background:#0f172a;color:#fff;padding:18px 20px;border-radius:10px;margin:0 0 14px;text-align:center;">'
        f'<div style="font-size:11px;letter-spacing:1.2px;text-transform:uppercase;color:#93c5fd;font-weight:700;">{escape(NEWSLETTER)}</div>'
        '<div style="font-size:22px;font-weight:800;margin:4px 0 10px;line-height:1.2;">Boston, Cambridge &amp; Somerville Picks</div>'
        f'<a href="{cta_url}" style="display:inline-block;background:{ACCENT};color:#fff;text-decoration:none;'
        f'font-size:13px;font-weight:700;padding:8px 14px;border-radius:6px;">{cta_label}</a>'
        '</div>'
    )


H2 = f'style="font-size:17px;margin:24px 0 8px;padding:7px 11px;background:#f1f5f9;border-left:4px solid {ACCENT};border-radius:4px;color:#0f172a;"'
H3 = 'style="font-size:14px;letter-spacing:0.6px;margin:16px 0 6px;color:#1e3a8a;text-transform:uppercase;"'
UL = 'style="margin:0 0 12px;padding-left:18px;line-height:1.5;color:#1e293b;"'
NOTE = 'style="color:#475569;font-size:14px;"'


def _format_item(text):
    """Render a bullet line; if it carries an inline ' — ' description after the last ' · ', style it as a note."""
    last_dot = text.rfind(" · ")
    if last_dot != -1:
        dash = text.find(" — ", last_dot + 3)
        if dash != -1:
            return f'{_inline(text[:dash].strip())}<br><span {NOTE}>{_inline(text[dash + 3:].strip())}</span>'
    return _inline(text)


def body_to_html(body, weather_html="", is_weekend=False, is_weekdays=False, kept=None, total=None):
    """The Markdown the roundup scripts write: bold-only lines and ##/### as headings, * and -
    bullets with an indented note line (or inline ' — ' note), ---, paragraphs, links, bold and italics."""
    if is_weekend:
        cta_label = "See all weekend picks &rarr;"
    elif is_weekdays:
        cta_label = "See all weekday picks &rarr;"
    else:
        cta_label = "See all picks &rarr;"
    cta_url = HIGHLIGHTS_URL
    out, in_list = [_header_html(cta_url, cta_label)], False
    if weather_html:
        out.append(weather_html)
    for raw in body.split("\n"):
        line = raw.rstrip()
        if raw.startswith("  ") and in_list and line.strip():
            out[-1] = out[-1][:-5] + f'<br><span {NOTE}>{_inline(line.strip())}</span></li>'
            continue
        is_item = line.startswith(("* ", "- "))
        if in_list and not is_item:
            out.append("</ul>")
            in_list = False
        stripped = line.strip()
        if is_item:
            if not in_list:
                out.append(f"<ul {UL}>")
                in_list = True
            out.append(f"<li>{_format_item(line[2:].strip())}</li>")
        elif re.fullmatch(r"\*\*[^*]+\*\*", stripped) or line.startswith("## "):
            text = stripped.strip("*") if stripped.startswith("**") else line[3:]
            out.append(f"<h2 {H2}>{_inline(text)}</h2>")
        elif line.startswith("### "):
            out.append(f"<h3 {H3}>{_inline(line[4:])}</h3>")
        elif line.startswith("# "):
            continue  # the post title; the email has its own subject line
        elif stripped == "---":
            out.append('<hr style="border:0;border-top:1px solid #e2e8f0;margin:22px 0;">')
        elif stripped:
            if re.search(r"setup a newsletter|get the free weekly email", stripped, re.I):
                continue
            out.append(f'<p style="margin:0 0 12px;line-height:1.5;color:#1e293b;">{_inline(_emailify(stripped))}</p>')
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def _is_heading(line):
    s = line.strip()
    return bool(re.fullmatch(r"\*\*[^*]+\*\*", s)) or line.startswith("#")


_DAY_PREFIX = re.compile(r"[*-] (Mon|Tue|Wed|Thu|Fri|Sat|Sun) · ")


def _level(heading):
    """# = 1, ## or a bold-only line = 2, ### = 3."""
    m = re.match(r"(#+)\s", heading)
    return len(m.group(1)) if m else 2


def _items(lines):
    """[(first_line, last_line_exclusive, section_no, has_note)] for each bullet in the post."""
    items, section, i = [], 0, 0
    while i < len(lines):
        if _is_heading(lines[i]):
            section += 1
        if lines[i].startswith(("* ", "- ")):
            j = i + 1
            while j < len(lines) and lines[j].startswith("  ") and lines[j].strip():
                j += 1
            items.append((i, j, section, j > i + 1))
            i = j
            continue
        i += 1
    return items


def _without(lines, items, dropped):
    """The post minus the dropped items, and minus any heading left with nothing under it."""
    gone = set()
    for k in dropped:
        gone.update(range(items[k][0], items[k][1]))
    out = [l for n, l in enumerate(lines) if n not in gone]
    while True:  # a sub-heading can empty out its parent, so repeat until nothing changes
        kept = []
        for n, l in enumerate(out):
            if _is_heading(l):
                rest = next((x for x in out[n + 1:] if x.strip()), "")
                if not rest or rest.strip() == "---" or (_is_heading(rest) and _level(rest) <= _level(l)):
                    continue
            kept.append(l)
        if len(kept) == len(out):
            return "\n".join(out)
        out = kept


def trim_for_email(body, budget=EMAIL_BUDGET_BYTES, weather_html="", is_weekend=False, is_weekdays=False):
    """Drop picks until the email fits under Gmail's clipping size. Nothing is reworded: picks
    come off the biggest section first (in week-long sections, from the busiest day), ones without
    a hand-written note before ones with, and the closing "That's N of ..." count is updated.
    Returns (body, kept, total)."""
    lines = body.split("\n")
    items = _items(lines)
    dropped = set()
    trimmed = body
    while len(body_to_html(trimmed, weather_html=weather_html, is_weekend=is_weekend, is_weekdays=is_weekdays).encode("utf-8")) > budget and len(dropped) < len(items):
        sizes = {}
        for k, it in enumerate(items):
            if k not in dropped:
                sizes[it[2]] = sizes.get(it[2], 0) + 1
        biggest = max(sizes, key=lambda sec: (sizes[sec], sec))
        left = [k for k, it in enumerate(items) if k not in dropped and it[2] == biggest]
        day = {k: _DAY_PREFIX.match(lines[items[k][0]]) for k in left}
        per_day = Counter(m.group(1) for m in day.values() if m)
        if per_day:
            busiest = max(per_day.values())
            left = [k for k in left if day[k] and per_day[day[k].group(1)] == busiest]
        plain = [k for k in left if not items[k][3]]
        dropped.add((plain or left)[-1])
        trimmed = _without(lines, items, dropped)
    kept = len(items) - len(dropped)
    if dropped:
        trimmed = re.sub(r"\bThat's [\d,]+ of\b", f"That's {kept} of", trimmed, count=1)
    return trimmed, kept, len(items)


def _plain(md_line):
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", md_line)
    return re.sub(r"[*_]", "", t).strip()


def subject_and_preview(title, body):
    """Subject = the post title minus a trailing list (': concerts, comedy & more'); preview = the intro's first sentence."""
    subject = re.sub(r":\s+[^:·]*,[^:·]*$", "", re.sub(r"\s+·\s+[^·]*$", "", title)) if title else NEWSLETTER
    intro = next((_plain(l) for l in body.split("\n") if l.strip() and not l.startswith(("*", "#", "-"))), "")
    intro = re.sub(r"^Hi [^!]+!\s*", "", intro)
    preview = first_sentence(intro)
    return subject, preview


# "Tito Puente Jr. brings mambo..." and "Matt Quinn (Mt. Joy)" aren't sentence ends.
_ABBREVS = {"jr", "sr", "dr", "mr", "mrs", "ms", "st", "mt", "ft", "vs", "no", "vol", "feat", "co", "inc", "ave", "blvd"}


def first_sentence(text):
    """The text up to the first real sentence end, skipping abbreviations and initials (Jr., Mt., J.)."""
    for m in re.finditer(r"[.!?](?=\s)", text):
        word = re.search(r"([A-Za-z']+)$", text[:m.start()])
        w = word.group(1) if word else ""
        if m.group() == "." and (w.lower() in _ABBREVS or (len(w) == 1 and w.isupper())):
            continue
        return text[:m.end()]
    return text


def email_mode(md_path, title=""):
    """'weekend', 'weekday' or None, from the post's file name and title."""
    slug_and_title = (os.path.basename(md_path) + " " + title).lower()
    if "weekend" in slug_and_title:
        return "weekend"
    if "weekday" in slug_and_title or "week-of" in slug_and_title:
        return "weekday"
    return None


def audience_line(mode):
    aud = AUDIENCES.get(mode)
    if not aud:
        return "HubSpot audience: UNKNOWN (not a weekday or weekend post; pick the subscription and list by hand)"
    return (f"HubSpot audience: {aud['name']} (subscription type {aud['subscription_type_id']}, "
            f"list {aud['list_id']})")


def write_email(md_path, out_dir=None, include_weather=True):
    """Write email/<name>.html next to the reddit/ folder; returns (html_path, subject, preview, size, kept, total)."""
    with open(md_path, encoding="utf-8") as f:
        title, body = split_post(f.read())
    subject, preview = subject_and_preview(title, body)
    mode = email_mode(md_path, title)
    is_weekend, is_weekdays = mode == "weekend", mode == "weekday"
    weather_html = fetch_weather_strip(body, title=title, on=_post_day(md_path)) if include_weather else ""
    body, kept, total = trim_for_email(body, weather_html=weather_html, is_weekend=is_weekend, is_weekdays=is_weekdays)
    html = body_to_html(body, weather_html=weather_html, is_weekend=is_weekend, is_weekdays=is_weekdays, kept=kept, total=total)
    out_dir = out_dir or os.path.join(ROOT, "email")
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.splitext(os.path.basename(md_path))[0]
    html_path = os.path.join(out_dir, f"{name}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)
    with open(os.path.join(out_dir, f"{name}.txt"), "w", encoding="utf-8") as f:
        f.write(f"Subject: {subject}\nPreview text: {preview}\n{audience_line(mode)}\n")
    size = len(html.encode("utf-8"))
    return html_path, subject, preview, size, kept, total


def report(md_path):
    html_path, subject, preview, size, kept, total = write_email(md_path)
    print(f"Email:   {html_path} ({size / 1024:.0f}KB)")
    if kept < total:
        print(f"Picks:   {kept} of the post's {total} (the rest would push the email past Gmail's clipping size)")
    print(f"Subject: {subject}")
    print(f"Preview: {preview}")
    with open(md_path, encoding="utf-8") as f:
        print(audience_line(email_mode(md_path, split_post(f.read())[0])))
    if size > SIZE_WARN_BYTES:
        print(f"WARNING: over {SIZE_WARN_BYTES // 1024}KB even with every pick dropped; check HubSpot's size "
              f"estimate (Gmail clips at {GMAIL_CLIP_BYTES // 1024}KB) before sending.")
    return html_path


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    html_path = report(args[0])
    if "--copy" in sys.argv:
        with open(html_path, encoding="utf-8") as f:
            subprocess.run(["pbcopy"], input=f.read().encode("utf-8"),
                           env={**os.environ, "LC_ALL": "en_US.UTF-8"}, check=True)
        print("Copied the HTML to the clipboard.")


if __name__ == "__main__":
    main()
