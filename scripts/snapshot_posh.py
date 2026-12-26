#!/usr/bin/env python3
"""Keep posh_snapshot.json (Posh's Boston-area party listings) up to date from a home connection.

Posh answers GitHub Actions with 403 (seen on nyc_events, Nov 2026), so the scrape reads this committed
snapshot (scrapers.scrape_posh_snapshot) and never calls Posh itself. Run daily on the Mac by launchd
(scripts/launchd/com.wickedbostonevents.posh-snapshot.plist):

    python3 scripts/snapshot_posh.py            # update posh_snapshot.json
    python3 scripts/snapshot_posh.py --commit   # ...and commit + push it to main with [skip ci]
    python3 scripts/snapshot_posh.py --full     # page the whole month now

Only rescrapes what can have changed. Posh's explore API has no "updated since" filter, so:
  * most runs page only "This Week" (a handful of pages): times, prices and cancellations for the
    next few days, which is where changes happen. Listings further out are kept from the last run.
  * every FULL_EVERY_DAYS the run pages "This Month" to pick up newly posted listings.
  * every run also reads the pages of ORGANIZERS (posh.vip/g/<name>), whose nights the explore list only
    shows a few weeks ahead. They are kept apart, under "organizers"; a page that fails keeps its last list.
  * event pages (posh.vip/e/<name>) are read once each, PLACES_PER_RUN a run, for the address the lists leave out.
Listings are merged by Posh id; one missing from a sweep is dropped only if it falls inside the range
that sweep covered. The file is rewritten (and committed) only when a listing was added, changed or
removed, or the last commit is older than HEARTBEAT_DAYS (so the scrape's stale alarm stays quiet).

Politeness: one request at a time, GAP seconds apart; it stops at the first error or non-200 answer
without touching the existing snapshot. Standard library only.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://posh.vip/api/bff/v1/explore/events"
PARAMS = {"lat": "42.3601", "lng": "-71.0589", "timezone": "America/New_York"}
FIELDS = ("id", "url", "title", "venueName", "startDate", "endDate", "timezone", "groupName", "minTicketPrice", "imageUrl")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
GAP = 5.0
MAX_PAGES = 150
FULL_EVERY_DAYS = 3
HEARTBEAT_DAYS = 3
PLACES_PER_RUN = 40   # event pages read for their address
# Boston dance organizers, read whole: {Posh name: which of their venues to keep, for the ones that also tour}
ORGANIZERS = {"bsmntboston": None, "bijou": None, "province-44": None, "ramenhousecollective": None,
              "kheavens-events": None, "treblemonsters": r"\bcaveau\b"}
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(REPO, "posh_snapshot.json")


def _when(e):
    try:
        return datetime.fromisoformat(str(e.get("startDate")).replace("Z", "+00:00"))
    except ValueError:
        return None


def _key(e):
    return e.get("id") or e.get("url")


def fetch_all(when, gap=GAP, max_pages=MAX_PAGES, get_json=None):
    """All pages of one explore window, or raise on the first failure (nothing partial is kept)."""
    def _get(params):
        req = urllib.request.Request(f"{API}?{urllib.parse.urlencode(params)}",
                                     headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:  # HTTPError (403/429/5xx) propagates
            return json.load(resp)

    get_json = get_json or _get
    events, cursor = [], None
    for page in range(max_pages):
        if page and gap:
            time.sleep(gap)
        params = dict(PARAMS, when=when, **({"cursor": str(cursor)} if cursor is not None else {}))
        data = get_json(params)
        events.extend({k: e.get(k) for k in FIELDS if k != "imageUrl" or e.get(k)} for e in data.get("events") or [])
        cursor = data.get("nextCursor")
        if cursor is None:
            return events, page + 1
    raise RuntimeError(f"still paging after {max_pages} pages; not saving a cut-off list")


def merge(old_events, fresh, now):
    """New listing list plus (added, changed, removed) counts.

    Old listings that started before the latest start in `fresh` but weren't returned are gone
    (cancelled, unlisted, sold through); later ones are outside this sweep's range and are kept.
    Finished listings are dropped either way."""
    fresh_by_key = {}
    for e in fresh:
        if _key(e) and _when(e):
            fresh_by_key.setdefault(_key(e), e)
    covered_until = max((_when(e) for e in fresh_by_key.values()), default=None)
    old_by_key = {_key(e): e for e in old_events if _key(e)}

    def finished(e):
        end = None
        try:
            end = datetime.fromisoformat(str(e.get("endDate")).replace("Z", "+00:00"))
        except ValueError:
            pass
        return (end or (_when(e) or now) + timedelta(hours=6)) < now

    out, removed = [], 0
    for k, e in old_by_key.items():
        if k in fresh_by_key or finished(e):
            continue
        start = _when(e)
        if start is None or (covered_until is not None and start <= covered_until):
            removed += 1
            continue
        out.append(e)
    added = changed = 0
    for k, e in fresh_by_key.items():
        if finished(e):
            continue
        if k not in old_by_key:
            added += 1
        elif old_by_key[k] != e:
            changed += 1
        out.append(e)
    out.sort(key=lambda e: (str(e.get("startDate")), str(_key(e))))
    return out, (added, changed, removed)


def parse_organizer(page, only=None):
    """Upcoming nights on a posh.vip/g/<name> page, with the explore list's field names."""
    data = "".join(json.loads(f'"{raw}"') for raw in
                   re.findall(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)', page))
    at = data.find('"events":{"upcoming":[')
    if at < 0:
        raise ValueError("no event list in the organizer page")
    group = re.search(r"<title>([^<]*)</title>", page)
    out = []
    for e in json.JSONDecoder().raw_decode(data, data.index("[", at))[0]:
        if not e.get("startUtc") or only and not re.search(only, e.get("venueName") or "", re.I):
            continue
        row = {"id": e.get("id"), "url": e.get("url"), "title": e.get("title"), "venueName": e.get("venueName"),
               "startDate": e["startUtc"], "timezone": e.get("timezone"),
               "groupName": group.group(1).strip() if group else None}
        if e.get("imageUrl"):
            row["imageUrl"] = e["imageUrl"]
        out.append(row)
    return out


def _get_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch_organizers(old, gap=GAP, get_text=None):
    """{name: nights} for ORGANIZERS. A page that fails keeps its last list, and ends the round."""
    out = {k: v for k, v in (old or {}).items() if k in ORGANIZERS}
    for name, only in ORGANIZERS.items():
        if gap:
            time.sleep(gap)
        try:
            out[name] = parse_organizer((get_text or _get_text)(f"https://posh.vip/g/{name}"), only)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            print(f"Posh organizer {name}: {exc}; keeping the last lists", file=sys.stderr)
            break
    return out


_PLACE_RE = re.compile(r'"venueName":"(?:[^"\\]|\\.)*","venueAddress":"((?:[^"\\]|\\.)*)","location":\{"lat":(-?[\d.]+),"lng":(-?[\d.]+)')


def place_in_page(page):
    """[address, lat, lng] from an event's page, or None: the lists only name the venue."""
    m = _PLACE_RE.search((page or "").replace('\\"', '"'))
    if not m or not re.search(r"\d", m.group(1)):
        return None
    return [m.group(1).strip(), float(m.group(2)), float(m.group(3))]


def fetch_places(old, events, now, gap=GAP, limit=PLACES_PER_RUN, get_text=None):
    """{event id: [address, lat, lng] or None}, asking each event's page once, soonest first, a few per run. The first
    refusal ends the round. Finished events are forgotten."""
    ids = {_key(e): e for e in events if _key(e) and e.get("url") and _when(e)}
    out = {k: v for k, v in (old or {}).items() if k in ids}
    todo = sorted((e for k, e in ids.items() if k not in out and _when(e) < now + timedelta(days=60)), key=_when)
    for e in todo[:limit]:
        if gap:
            time.sleep(gap)
        try:
            out[_key(e)] = place_in_page((get_text or _get_text)(f"https://posh.vip/e/{urllib.parse.quote(e['url'])}"))
        except (urllib.error.URLError, OSError, ValueError) as exc:
            if getattr(exc, "code", None) in (404, 410):
                out[_key(e)] = None
                continue
            print(f"Posh event pages: {exc}; the rest wait for the next run", file=sys.stderr)
            break
    return out


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True, text=True).stdout


def commit_and_push(message, name="posh_snapshot.json"):
    git("add", name)
    if not git("status", "--porcelain", "--", name).strip():
        print("snapshot unchanged; nothing to commit")
        return
    git("commit", "-q", "-m", f"{message} [skip ci]", "--", name)
    for attempt in range(3):
        try:
            git("push", "-q", "origin", "HEAD:main")
            print("pushed")
            return
        except subprocess.CalledProcessError:
            if attempt == 2:
                raise
            time.sleep(10)
            git("pull", "--rebase", "-q", "origin", "main")


def load(path=OUT):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _age(snap, field, now):
    try:
        return now - datetime.fromisoformat(str(snap.get(field)).replace("Z", "+00:00"))
    except ValueError:
        return timedelta(days=999)


def run(snap, now, full=False, gap=GAP, get_json=None, get_text=None):
    """One update. Returns (new snapshot or None if nothing worth writing, summary line)."""
    full = full or not snap.get("events") or _age(snap, "full_at", now) >= timedelta(days=FULL_EVERY_DAYS)
    when = "This Month" if full else "This Week"
    fresh, pages = fetch_all(when, gap=gap, get_json=get_json)
    if not fresh:
        raise RuntimeError(f"Posh returned no listings for {when!r}")
    events, (added, changed, removed) = merge(snap.get("events") or [], fresh, now)
    organizers = fetch_organizers(snap.get("organizers"), gap=gap, get_text=get_text)
    places = fetch_places(snap.get("places"), [*events, *(e for nights in organizers.values() for e in nights)], now,
                          gap=gap, get_text=get_text)
    stamp = now.isoformat(timespec="seconds")
    summary = (f"Posh {when.lower()}: {pages} pages, {added} new, {changed} changed, {removed} gone; "
               f"{len(events)} listings")
    heartbeat_due = _age(snap, "fetched_at", now) >= timedelta(days=HEARTBEAT_DAYS)
    if not (added or changed or removed or organizers != (snap.get("organizers") or {})
            or places != (snap.get("places") or {}) or heartbeat_due or full and not snap.get("full_at")):
        return None, summary + " (no changes, not writing)"
    new = {"fetched_at": stamp, "full_at": stamp if full else snap.get("full_at"), "events": events,
           "organizers": organizers, "places": places}
    return new, summary


def _site_lock(site):
    """The shared one-run-per-site lock (scripts/home_lock.py), so two home crawls of one site never overlap."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from home_lock import site_lock
    return site_lock(site)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit", action="store_true", help="commit and push posh_snapshot.json to main")
    ap.add_argument("--full", action="store_true", help="page the whole month even if a full sweep is recent")
    ap.add_argument("--gap", type=float, default=GAP, help="seconds between requests (default %(default)s)")
    args = ap.parse_args()
    if args.commit:
        git("pull", "--rebase", "--autostash", "-q", "origin", "main")
    try:
        with _site_lock("posh"):  # NYC's and Boston's jobs share one home IP
            now = datetime.now(timezone.utc)
            started = time.time()
            new, summary = run(load(), now, full=args.full, gap=max(args.gap, 3.0))
    except (urllib.error.URLError, OSError, ValueError, RuntimeError) as exc:
        print(f"Posh snapshot failed, keeping the old one: {exc}", file=sys.stderr)
        return 1
    print(f"{summary} in {time.time() - started:.0f}s")
    if new is None:
        return 0
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(new, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")
    if args.commit:
        commit_and_push(f"Update {summary}")
    return 0


def also_dances():
    """The dance organizers' calendars, on the same daily job. Its own process, and not -I: it needs bs4 from the user's site-packages."""
    try:
        subprocess.run([sys.executable, os.path.join(REPO, "scripts", "snapshot_dances.py"), "--commit"], timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Dance snapshot: {exc}", file=sys.stderr)


if __name__ == "__main__":
    try:
        code = main()
    finally:
        if "--commit" in sys.argv:
            also_dances()
    sys.exit(code)
