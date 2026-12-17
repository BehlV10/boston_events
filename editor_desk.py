"""The editor's desk: hand fixes and additions applied on every scrape, kept in editor_desk.json.

editor_desk.json (repo root, not deployed) has three lists, with the same fields the old Notion
databases had:

- overrides: Hide a listing, Fix its start/name/link/price/venue, or Add note in front of its
  description. A rule matches on any of "Match name" / "Match URL" / "Match venue" (all that are
  filled in must match, case-insensitively) and optionally "On date". Only "Active" rules before
  "Expires" apply. Each scrape prints how many listings every rule hit, so a rule that no longer
  matches anything shows up in the log.
- displays: hand-kept runs (holiday displays and the like) for venues whose sites block scripts:
  listed on opening day, then in "On view now" until they close.
- suggestions: reader-suggested events; rows with "Status": "Approved" are listed.

Dates are "YYYY-MM-DD" or ISO date-times. A missing or broken file never breaks the scrape: the desk is
then empty.
"""
import json
import os
import re
from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
DESK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "editor_desk.json")
ACTIONS = ("Hide", "Fix", "Add note")


def load(path=DESK_PATH):
    """The desk for this scrape.

    Returns {"source": "file" | "none", "overrides": [...], "displays": [...], "suggestions": [...]}.
    Every row gets an "id" (its "Rule" / "Display" / "Event" name, else its position). Only approved
    suggestions are kept. "none" means the file is missing or unreadable, so the desk adds nothing."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {"source": "none", "overrides": [], "displays": [], "suggestions": []}
    except (OSError, ValueError) as e:
        print(f"editor desk: could not read {os.path.basename(path)}: {e}")
        return {"source": "none", "overrides": [], "displays": [], "suggestions": []}
    desk = {"source": "file"}
    for key, title in (("overrides", "Rule"), ("displays", "Display"), ("suggestions", "Event")):
        rows = [dict(r) for r in raw.get(key) or [] if isinstance(r, dict)]
        seen = set()
        for i, r in enumerate(rows):
            rid = str(r.get("id") or r.get(title) or f"{key}-{i + 1}")
            if rid in seen:
                rid = f"{rid} #{i + 1}"
            seen.add(rid)
            r["id"] = rid
        desk[key] = rows
    desk["suggestions"] = [r for r in desk["suggestions"] if r.get("Status") == "Approved"]
    return desk


# --- dates -----------------------------------------------------------------------------------------

def _parse_when(raw):
    """(aware datetime in Eastern, has_time) from a desk date or an event date, or (None, False)."""
    if not raw:
        return None, False
    raw = str(raw)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        d = date.fromisoformat(raw)
        return datetime.combine(d, dtime(0, 0), tzinfo=EASTERN), False
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None, False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=EASTERN)
    return dt.astimezone(EASTERN), True


def _today():
    return datetime.now(EASTERN).date()


# --- overrides -------------------------------------------------------------------------------------

def active_rules(desk, today=None):
    """Rules that apply now: Active, a known Action, at least one Match field, not past Expires."""
    today = today or _today()
    out = []
    for r in desk.get("overrides") or []:
        if not r.get("Active") or r.get("Action") not in ACTIONS:
            continue
        if not (r.get("Match name") or r.get("Match URL") or r.get("Match venue")):
            continue
        expires, _ = _parse_when(r.get("Expires"))
        if expires and expires.date() < today:
            continue
        out.append(r)
    return out


def _matches(rule, e, venue_name):
    checks = (("Match name", e.get("name")), ("Match URL", e.get("url")),
              ("Match venue", f"{e.get('venue') or ''} | {venue_name or ''}"))
    for field, value in checks:
        needle = (rule.get(field) or "").casefold()
        if needle and needle not in (value or "").casefold():
            return False
    on_date, _ = _parse_when(rule.get("On date"))
    if on_date:
        when, _ = _parse_when(e.get("date"))
        if not when or when.date() != on_date.date():
            return False
    return True


def _fix(rule, e):
    if rule.get("New name"):
        e["name"] = rule["New name"]
    if rule.get("New URL"):
        e["url"] = rule["New URL"]
    if rule.get("New price"):
        e["price"] = rule["New price"]
    if rule.get("New venue"):
        e["venue"] = rule["New venue"]
    new, has_time = _parse_when(rule.get("New start"))
    if new:
        if not has_time:  # a date alone moves the listing to that day and keeps its time
            old, old_has_time = _parse_when(e.get("date"))
            if old and old_has_time:
                new = datetime.combine(new.date(), old.timetz())
            else:
                e["date"] = new.date().isoformat()   # this site's "Time TBA" form
                e.pop("end", None)
                return
        e["date"] = new.astimezone(timezone.utc).isoformat()
        e.pop("end", None)  # the old end belongs to the old start


def apply_overrides(results, desk, today=None):
    """Apply the desk's active rules to scrape results in place. Returns {rule id: listings matched}."""
    rules = active_rules(desk, today)
    counts = {r["id"]: 0 for r in rules}
    if not rules:
        return counts
    for res in results:
        events = res.get("events")
        if not events:
            continue
        kept = []
        for e in events:
            hidden = False
            for rule in rules:
                if not _matches(rule, e, res.get("venue")):
                    continue
                counts[rule["id"]] += 1
                if rule["Action"] == "Hide":
                    hidden = True
                    break
                if rule["Action"] == "Fix":
                    _fix(rule, e)
                elif rule["Action"] == "Add note" and rule.get("Note"):
                    desc = e.get("description") or ""
                    if rule["Note"] not in desc:
                        e["description"] = f"{rule['Note']} {desc}".strip()
            if not hidden:
                kept.append(e)
        res["events"] = kept
    return counts


def report_matches(counts, desk):
    """Print each active rule's hits, so a rule that no longer matches anything shows in the scrape log."""
    names = {r["id"]: r.get("Rule") or r["id"] for r in desk.get("overrides") or []}
    for rule_id, hits in sorted(counts.items(), key=lambda kv: kv[1]):
        note = "  <- matched nothing; fix or retire it" if not hits else ""
        print(f"editor desk: {names.get(rule_id, rule_id)}: {hits} listings{note}")
    return len(counts)


# --- displays and suggestions ----------------------------------------------------------------------

def display_kwargs(desk):
    """Fields for each active, complete Seasonal Displays row (see display_events)."""
    out = []
    for r in desk.get("displays") or []:
        opens, _ = _parse_when(r.get("Opens"))
        closes, _ = _parse_when(r.get("Closes"))
        if not (r.get("Active") and r.get("Display") and r.get("Venue") and opens and closes and opens <= closes):
            continue
        out.append({"url": r.get("Link") or "", "name": r["Display"], "venue": r["Venue"],
                    "address": r.get("Address") or "", "start": opens.date().isoformat(),
                    "end": closes.date().isoformat(), "description": r.get("Description") or "",
                    "price": r.get("Price") or None, "category": r.get("Category") or "art"})
    return out


def suggestion_events(desk, today=None):
    """Approved reader suggestions that haven't happened yet, as scraped-event dicts."""
    today = today or _today()
    out = []
    for r in desk.get("suggestions") or []:
        when, has_time = _parse_when(r.get("Starts"))
        if not (r.get("Event") and r.get("Venue") and when) or when.date() < today:
            continue
        e = {"name": r["Event"], "url": r.get("Link") or "",
             "date": when.astimezone(timezone.utc).isoformat() if has_time else when.date().isoformat(),
             "venue": r["Venue"], "address": r.get("Address") or "", "price": r.get("Price") or None,
             "description": r.get("Details") or None, "category": r.get("Category") or None,
             "_is_community": True, "_source_venue": "Reader suggestion"}
        out.append(e)
    return out


def display_events(kw, today=None):
    """One display as listings: on opening day before it opens, "On view now" while it runs, nothing after."""
    today = today or _today()
    start, end = date.fromisoformat(kw["start"]), date.fromisoformat(kw["end"])
    if end < today:
        return []
    e = {"name": kw["name"], "url": kw["url"], "venue": kw["venue"], "address": kw["address"],
         "category": kw["category"], "price": kw["price"], "description": kw["description"]}
    if start > today:
        e["date"] = start.isoformat()
    else:
        e.update({"date": None, "ends": end.isoformat(), "_exhibition": True})
    return [e]
