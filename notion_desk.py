"""The editor's desk in Notion: fixes and additions an editor makes in Notion, applied on every scrape.

Three Notion databases under "Sites Ops" (shared by the NYC and Boston sites, split by their Site column):

- Site Overrides: Hide a listing, Fix its start/name/link/price/venue, or Add note in front of its
  description. A rule matches on any of Match name / Match URL / Match venue (all that are filled in
  must match, case-insensitively) and optionally On date. Only Active rules before Expires apply.
  After the scrape each rule's Matched count and Last applied date are written back, so the editor
  can see a rule that no longer hits anything.
- Seasonal Displays: hand-kept runs (holiday displays and the like) for venues whose sites block
  scripts: listed on opening day, then in "On view now" until they close.
- Event Suggestions: the public "Suggest an event" form. Rows set to Approved are listed.

Reading needs NOTION_TOKEN (the same integration secret scripts/notion_failure_log.py uses). Every
successful read is saved to .cache/notion_desk.json and reused when the token is missing or Notion is
down, so a Notion outage never changes or breaks the site. Nothing here raises into the scrape.
"""
import json
import os
import re
import time
from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

import requests

EASTERN = ZoneInfo("America/New_York")
SITE = "Wicked Boston Events"
API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
DATABASES = {
    "overrides": "42e56156924f81398fc7f4a7bfafe62b",
    "displays": "42e56156924f811294a2f9cbadc10e04",
    "suggestions": "42e56156924f810187bffce99d8d4644",
}
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "notion_desk.json")
ACTIONS = ("Hide", "Fix", "Add note")


class Notion:
    """Minimal Notion REST client: pacing plus retry on 429/5xx."""

    def __init__(self, token, session=None, pause=0.35):
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION,
                               "Content-Type": "application/json"})
        self.pause = pause

    def call(self, method, path, body=None):
        for attempt in range(4):
            r = self.s.request(method, API + path, data=json.dumps(body) if body is not None else None, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(float(r.headers.get("Retry-After") or 2 ** attempt))
                continue
            if self.pause:
                time.sleep(self.pause)
            if r.status_code >= 400:
                raise RuntimeError(f"Notion {method} {path} -> {r.status_code}: {r.text[:200]}")
            return r.json()
        raise RuntimeError(f"Notion {method} {path} kept failing")

    def query_all(self, database_id, filter_=None):
        body, out = {"page_size": 100}, []
        if filter_:
            body["filter"] = filter_
        while True:
            res = self.call("POST", f"/databases/{database_id}/query", body)
            out += res.get("results", [])
            if not res.get("has_more"):
                return out
            body["start_cursor"] = res["next_cursor"]


# --- reading Notion properties -------------------------------------------------------------------

def _plain(prop):
    prop = prop or {}
    kind = prop.get("type")
    if kind in ("title", "rich_text"):
        return "".join(t.get("plain_text", "") for t in prop.get(kind) or []).strip()
    if kind == "select":
        return ((prop.get("select") or {}).get("name") or "").strip()
    if kind in ("url", "email"):
        return (prop.get(kind) or "").strip()
    if kind == "checkbox":
        return bool(prop.get("checkbox"))
    if kind == "date":
        return ((prop.get("date") or {}).get("start") or "").strip()
    if kind == "number":
        return prop.get("number")
    return ""


def _row(page):
    out = {name: _plain(p) for name, p in (page.get("properties") or {}).items()}
    out["id"] = page.get("id")
    return out


def _site_filter(site):
    return {"property": "Site", "select": {"equals": site}}


def fetch(token, site=SITE, client=None):
    """Read all three databases for one site from Notion (raises on Notion errors)."""
    n = client or Notion(token)
    return {
        "site": site,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "overrides": [_row(p) for p in n.query_all(DATABASES["overrides"], _site_filter(site))],
        "displays": [_row(p) for p in n.query_all(DATABASES["displays"], _site_filter(site))],
        "suggestions": [_row(p) for p in n.query_all(DATABASES["suggestions"], {"and": [
            _site_filter(site), {"property": "Status", "select": {"equals": "Approved"}}]})],
    }


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def load(site=SITE, token=None, cache_path=CACHE_PATH, client=None):
    """The desk for this scrape: fresh from Notion when possible, else the last saved copy.

    Returns {"source": "notion" | "cache" | "none", "overrides": [...], "displays": [...],
    "suggestions": [...]}. "none" means neither Notion nor a cache was available, so callers keep
    their built-in defaults."""
    token = token if token is not None else os.environ.get("NOTION_TOKEN")
    if token or client:
        try:
            desk = fetch(token, site=site, client=client)
            try:
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(desk, f, indent=1)
            except OSError as e:
                print(f"notion desk: could not save cache: {e}")
            desk["source"] = "notion"
            return desk
        except Exception as e:  # never break the scrape
            print(f"notion desk: Notion read failed, using the last copy: {e}")
    cached = _read_cache(cache_path)
    if cached and cached.get("site") == site:
        cached["source"] = "cache"
        return cached
    return {"source": "none", "site": site, "overrides": [], "displays": [], "suggestions": []}


# --- dates -----------------------------------------------------------------------------------------

def _parse_when(raw):
    """(aware datetime in Eastern, has_time) from a Notion date start or an event date, or (None, False)."""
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


def report_matches(counts, token=None, client=None, today=None):
    """Write each rule's Matched count and Last applied date back to Notion. Never raises."""
    token = token if token is not None else os.environ.get("NOTION_TOKEN")
    if not counts or not (token or client):
        return 0
    today = (today or _today()).isoformat()
    written = 0
    try:
        n = client or Notion(token)
        for page_id, hits in counts.items():
            n.call("PATCH", f"/pages/{page_id}", {"properties": {
                "Matched": {"number": hits},
                "Last applied": {"date": {"start": today}},
            }})
            written += 1
    except Exception as e:
        print(f"notion desk: could not write match counts: {e}")
    return written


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
