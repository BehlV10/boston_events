"""Chain cinema showtimes (AMC, Regal, Showcase, Landmark, ...) from Google's showtimes box, read
through SerpApi (serpapi.com/showtimes-results). AMC and Regal block scripted requests to their own
sites, and SerpApi has a self-serve key with a free monthly allowance.

One SerpApi search per cinema per refresh. Refreshes run twice a week (Monday and Thursday, or
whenever the snapshot is more than five days old), and the result goes to a committed snapshot that
every other build reuses, so daily builds never spend searches. Two guards keep the account inside
its plan, which the Boston and NYC sites share: a per-site monthly cap kept in the snapshot, and
SerpApi's free account endpoint, checked first, which reports the searches left across both sites.

The module is city-agnostic: the caller passes its cinema list, snapshot path and timezone.
Run `python serpapi_showtimes.py probe "AMC Boston Common 19"` to spend one search and print what
Google returns for that cinema (how many days, how many films and times).
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

import requests

SEARCH_URL = "https://serpapi.com/search.json"
ACCOUNT_URL = "https://serpapi.com/account.json"
REFRESH_WEEKDAYS = (0, 3)          # Monday, Thursday
MIN_HOURS_BETWEEN = 60             # a manual re-run the same day doesn't search again
FORCE_AFTER_DAYS = 5               # a missed Monday/Thursday run is made up the next day
STALE_AFTER_DAYS = 9               # older than this, the snapshot is reported as failing
DEFAULT_MONTHLY_CAP = 120          # per site; the free plan is 250 across both sites
ACCOUNT_RESERVE = 10               # leave a few searches for probes

_WEEKDAYS = {d: i for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))}
_TIME_RE = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?\s*$", re.I)


def _key():
    return (os.environ.get("SERPAPI_KEY") or "").strip()


def load_snapshot(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _taken(snap):
    try:
        return datetime.fromisoformat(str(snap.get("fetched_at")).replace("Z", "+00:00"))
    except ValueError:
        return None


def refresh_due(snap, now, tz):
    """True on a Monday or Thursday (local time) at least 60 hours after the last refresh, or any
    day once the snapshot is more than five days old (or missing)."""
    taken = _taken(snap)
    if taken is None:
        return True
    age = now - taken
    if age >= timedelta(days=FORCE_AFTER_DAYS):
        return True
    return now.astimezone(tz).weekday() in REFRESH_WEEKDAYS and age >= timedelta(hours=MIN_HOURS_BETWEEN)


def _day_date(day, index, today):
    """A showtimes-box day ('Today', 'Tomorrow', 'Sat', or with 'date': 'Nov 29') -> a date."""
    label = str(day.get("day") or "").strip().lower()
    raw = str(day.get("date") or "").strip()
    if raw:
        for fmt in ("%b %d", "%B %d", "%a, %b %d", "%A, %B %d"):
            try:
                d = datetime.strptime(raw, fmt).date().replace(year=today.year)
            except ValueError:
                continue
            if d < today - timedelta(days=30):   # 'Jan 2' read in late December
                d = d.replace(year=today.year + 1)
            return d
    if label.startswith("today"):
        return today
    if label.startswith("tomorrow"):
        return today + timedelta(days=1)
    wd = _WEEKDAYS.get(label[:3])
    if wd is not None:
        return today + timedelta(days=(wd - today.weekday()) % 7 or 7)
    return today + timedelta(days=index)


def _parse_time(text):
    m = _TIME_RE.match(text or "")
    if not m:
        return None
    hour, minute = int(m.group(1)) % 12, int(m.group(2) or 0)
    if m.group(3).lower() == "p":
        hour += 12
    return hour, minute


def rows_from_result(result, cinema, today, tz):
    """One SerpApi theater-search result -> [{title, start (ISO), format}] for that cinema."""
    rows = []
    for i, day in enumerate(result.get("showtimes") or []):
        d = _day_date(day, i, today)
        for movie in day.get("movies") or []:
            title = " ".join(str(movie.get("name") or "").split())
            if not title:
                continue
            for showing in movie.get("showing") or []:
                fmt = str(showing.get("type") or "").strip()
                times = showing.get("time") or []
                for t in times if isinstance(times, list) else [times]:
                    hm = _parse_time(str(t))
                    if hm is None:
                        continue
                    start = datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=tz)
                    rows.append({"title": title, "start": start.isoformat(), "format": fmt})
    return rows


def _searches_left(key):
    """Searches left on the SerpApi account this month (the account call itself is free)."""
    r = requests.get(ACCOUNT_URL, params={"api_key": key}, timeout=20)
    r.raise_for_status()
    data = r.json() or {}
    left = data.get("total_searches_left", data.get("plan_searches_left"))
    return int(left) if left is not None else None


def _search(key, cinema, location):
    params = {"engine": "google", "q": cinema.get("query") or f"{cinema['name']} showtimes",
              "location": location, "hl": "en", "gl": "us", "api_key": key}
    r = requests.get(SEARCH_URL, params=params, timeout=60)
    r.raise_for_status()
    data = r.json() or {}
    if data.get("error"):
        raise RuntimeError(f"SerpApi: {data['error']}")
    return data


def refresh(cinemas, path, location, tz, now=None, force=False, log=print):
    """Search each cinema and rewrite the snapshot when a refresh is due and the budget allows.
    Returns the snapshot in use (the old one when nothing was fetched)."""
    key = _key()
    snap = load_snapshot(path)
    now = now or datetime.now(timezone.utc)
    if not key or not cinemas or not (force or refresh_due(snap, now, tz)):
        return snap
    month = now.astimezone(tz).strftime("%Y-%m")
    used = snap.get("searches", {}).get(month, 0) if isinstance(snap.get("searches"), dict) else 0
    cap = int(os.environ.get("SERPAPI_MONTHLY_CAP") or DEFAULT_MONTHLY_CAP)
    if used + len(cinemas) > cap:
        log(f"SerpApi showtimes: monthly cap reached ({used}/{cap}); keeping the last snapshot")
        return snap
    left = _searches_left(key)
    if left is not None and left < len(cinemas) + ACCOUNT_RESERVE:
        log(f"SerpApi showtimes: only {left} searches left on the account; keeping the last snapshot")
        return snap
    today = now.astimezone(tz).date()
    theatres, errors, spent = {}, {}, 0
    for c in cinemas:
        try:
            spent += 1
            theatres[c["name"]] = rows_from_result(_search(key, c, location), c, today, tz)
            if not theatres[c["name"]]:
                errors[c["name"]] = "no showtimes box in Google's results"
        except Exception as err:  # one cinema failing keeps the others
            errors[c["name"]] = str(err)[:200]
            old = (snap.get("theatres") or {}).get(c["name"])
            if old:
                theatres[c["name"]] = old
    searches = {m: n for m, n in (snap.get("searches") or {}).items() if m >= month[:4]}
    searches[month] = used + spent
    new = {"fetched_at": now.astimezone(timezone.utc).isoformat(), "searches": searches,
           "theatres": theatres, "errors": errors}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(new, fh, indent=1, sort_keys=True)
        fh.write("\n")
    log(f"SerpApi showtimes: {spent} searches, {sum(len(v) for v in theatres.values())} showtimes, "
        f"{len(errors)} failed")
    return new


def snapshot_rows(snap, cinemas, now=None):
    """The snapshot as rows for _fold_chain_showtimes: {title, dt, theatre, address, url}."""
    if not snap:
        return []
    taken = _taken(snap)
    now = now or datetime.now(timezone.utc)
    if taken and now - taken > timedelta(days=STALE_AFTER_DAYS) and _key():
        raise RuntimeError(f"SerpApi showtimes snapshot is {(now - taken).days} days old")
    by_name = {c["name"]: c for c in cinemas}
    rows = []
    for name, shows in (snap.get("theatres") or {}).items():
        c = by_name.get(name)
        if not c:
            continue
        for s in shows:
            try:
                dt = datetime.fromisoformat(s["start"])
            except (KeyError, ValueError):
                continue
            rows.append({"title": s.get("title"), "dt": dt, "theatre": name,
                         "address": c.get("address"), "url": c.get("url") or ""})
    return rows


def _probe(query):
    key = _key()
    if not key:
        sys.exit("Set SERPAPI_KEY first")
    location = os.environ.get("SERPAPI_LOCATION", "Boston, Massachusetts, United States")
    data = _search(key, {"name": query, "query": f"{query} showtimes"}, location)
    days = data.get("showtimes") or []
    print(f"{len(days)} day(s) in Google's showtimes box for {query!r}")
    for day in days:
        movies = day.get("movies") or []
        n = sum(len(s.get("time") or []) for m in movies for s in m.get("showing") or [])
        fmts = sorted({s.get("type") or "?" for m in movies for s in m.get("showing") or []})
        print(f"  {day.get('day')} {day.get('date') or ''}: {len(movies)} films, {n} showtimes ({', '.join(fmts)})")
    if not days:
        print("  keys returned:", ", ".join(sorted(data)))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "probe":
        _probe(sys.argv[2])
    else:
        sys.exit('usage: python serpapi_showtimes.py probe "AMC Boston Common 19"')
