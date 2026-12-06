"""Log a scrape run and its failing sources to Notion, so failures become follow-up to-dos.

Reads the per-source status file the scraper already writes (.cache/source_status.json, see
source_health.write_report) and:

1. adds one row to the "Scrape Runs" database (counts, where it ran, whether it deployed);
2. for each failing source, creates or updates its row in "Scrape Failures":
   - new failure       -> new row, Follow-up "To do", Times failed 1
   - still failing     -> Times failed +1, Last seen, latest error, run linked
   - was "Fixed", fails again -> Follow-up back to "To do" (a regression)
3. marks rows whose source works again as Status "Recovered" (Follow-up is left for you).

A failing source is one that errored, returned nothing in the next two weeks ("empty"), or was
refused with no events at all. Eventbrite sources that were refused only for the extra price
lookups but still returned events are not failures.

This never fails the scrape: any Notion problem is printed and the script exits 0, so the site
still deploys. It does nothing when NOTION_TOKEN is unset.

Environment:
  NOTION_TOKEN         internal integration secret (Notion: Settings -> Connections -> Develop)
  NOTION_RUNS_DB       Scrape Runs database ID
  NOTION_FAILURES_DB   Scrape Failures database ID

Usage:
  python scripts/notion_failure_log.py --site "NYC Fun Events" --where "GitHub Actions" --deployed
  python scripts/notion_failure_log.py --site "NYC Fun Events" --dry-run   # print, don't write
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests

API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"
DEFAULT_RUNS_DB = "42656156924f81bfb892fafd133811be"
DEFAULT_FAILURES_DB = "42656156924f8169a41ac865ab8cb966"

STATUS_LABEL = {"error": "Error", "refused": "Refused (403)", "empty": "Empty"}

# Platform -> policy note, matching the options in the Scrape Failures database.
POLICY = {
    "meetup.com": "Robots OK (group page); ToS bans scrapers",
    "eventbrite.com": "v3 API used without own key; ToS bans scraping",
    "ra.co": "Private GraphQL API; ToS bans automated access",
    "lu.ma": "Private API; ToS bans automated access",
    "api.lu.ma": "Private API; ToS bans automated access",
    "posh.vip": "Private API; ToS bans automated access",
    "feverup.com": "Robots OK; ToS bans scraping",
    "dice.fm": "Robots OK; ToS bans scraping",
    "partiful.com": "Robots OK; ToS bans scraping",
    "allevents.in": "Robots OK; ToS bans scraping",
    "songkick.com": "Robots OK; ToS bans scraping",
    "app.ticketmaster.com": "Official API (OK)",
    "api.seatgeek.com": "Official API (OK)",
}


def platform_of(url):
    host = urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def policy_of(url):
    host = platform_of(url)
    if host == "meetup.com" and "/find/" in (url or ""):
        return "Robots.txt disallows /find/; ToS bans scrapers"
    return POLICY.get(host, "Venue/own site (likely OK)")


def is_failure(row):
    status = row.get("status")
    if status in ("error", "empty"):
        return True
    return status == "refused" and not row.get("events")


def _text(value, limit=1900):
    return [{"type": "text", "text": {"content": str(value)[:limit]}}] if value else []


class Notion:
    """Tiny Notion REST client with polite pacing and retry on 429/5xx."""

    def __init__(self, token, session=None, pause=0.35):
        self.s = session or requests.Session()
        self.s.headers.update({
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        })
        self.pause = pause

    def call(self, method, path, body=None):
        for attempt in range(5):
            r = self.s.request(method, API + path, data=json.dumps(body) if body is not None else None, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(float(r.headers.get("Retry-After") or 2 ** attempt))
                continue
            if self.pause:
                time.sleep(self.pause)
            if r.status_code >= 400:
                raise RuntimeError(f"Notion {method} {path} -> {r.status_code}: {r.text[:300]}")
            return r.json()
        raise RuntimeError(f"Notion {method} {path} kept failing (rate limited or down)")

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


def _title(page, prop):
    return "".join(t.get("plain_text", "") for t in page["properties"].get(prop, {}).get("title", []))


def _status_name(page, prop):
    p = page["properties"].get(prop) or {}
    v = p.get("status") or p.get("select") or {}
    return v.get("name")


def run(status_path, site, where, deployed, token, runs_db, failures_db, dry_run=False, session=None, now=None):
    with open(status_path, encoding="utf-8") as f:
        report = json.load(f)
    rows = report.get("sources") or []
    now = now or datetime.now(timezone.utc)
    ran_at = report.get("generated_at") or now.isoformat()
    today = ran_at[:10]
    counts = {k: sum(1 for r in rows if r.get("status") == k) for k in ("ok", "empty", "refused", "error")}
    failing = {r["source"]: r for r in rows if r.get("source") and is_failure(r)}
    summary = (f"{site}: {len(rows)} sources, {counts['ok']} ok, {counts['empty']} empty, "
               f"{counts['refused']} refused, {counts['error']} errors; {len(failing)} failing")
    print(summary)
    if dry_run:
        for name, r in sorted(failing.items()):
            print(f"  {STATUS_LABEL[r['status']]:14} {name}  {r.get('error') or ''}"[:160])
        return {"failing": len(failing), "created": 0, "updated": 0, "recovered": 0}

    n = Notion(token, session=session)
    stamp = datetime.fromisoformat(ran_at.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")
    run_title = f"{site.split()[0]} — {stamp}"
    # A deploy-only run (no fresh scrape) still finds the last scrape's status file: log each scrape once.
    if n.query_all(runs_db, {"and": [{"property": "Site", "select": {"equals": site}},
                                     {"property": "Run", "title": {"equals": run_title}}]}):
        print(f"Notion: {run_title} is already logged; nothing to add")
        return {"failing": len(failing), "created": 0, "updated": 0, "recovered": 0, "already_logged": True}
    run_page = n.call("POST", "/pages", {
        "parent": {"database_id": runs_db},
        "properties": {
            "Run": {"title": _text(run_title)},
            "Site": {"select": {"name": site}},
            "Ran at": {"date": {"start": ran_at}},
            "Sources": {"number": len(rows)},
            "OK": {"number": counts["ok"]},
            "Empty": {"number": counts["empty"]},
            "Refused": {"number": counts["refused"]},
            "Errors": {"number": counts["error"]},
            "Events": {"number": sum(r.get("events") or 0 for r in rows)},
            "Deployed": {"checkbox": bool(deployed)},
            "Where": {"select": {"name": where}},
            "Reviewed": {"checkbox": False},
        },
    })
    run_id = run_page["id"]

    existing = {}
    for page in n.query_all(failures_db, {"property": "Site", "select": {"equals": site}}):
        existing.setdefault(_title(page, "Source"), page)

    created = updated = recovered = 0
    for name, r in failing.items():
        props = {
            "Status": {"select": {"name": STATUS_LABEL[r["status"]]}},
            "Events found": {"number": r.get("events") or 0},
            "Error detail": {"rich_text": _text(r.get("error"))},
            "Last seen": {"date": {"start": today}},
        }
        if r.get("next_event"):
            props["Next event"] = {"date": {"start": r["next_event"]}}
        page = existing.get(name)
        if page:
            p = page["properties"]
            runs = [{"id": x["id"]} for x in (p.get("Runs") or {}).get("relation", [])] + [{"id": run_id}]
            props["Times failed"] = {"number": ((p.get("Times failed") or {}).get("number") or 0) + 1}
            props["Runs"] = {"relation": runs}
            if _status_name(page, "Follow-up") == "Fixed":
                props["Follow-up"] = {"status": {"name": "To do"}}
            n.call("PATCH", f"/pages/{page['id']}", {"properties": props})
            updated += 1
        else:
            props.update({
                "Source": {"title": _text(name, 200)},
                "Site": {"select": {"name": site}},
                "Platform": {"rich_text": _text(platform_of(r.get("url")))},
                "Policy note": {"select": {"name": policy_of(r.get("url"))}},
                "First seen": {"date": {"start": today}},
                "Times failed": {"number": 1},
                "Follow-up": {"status": {"name": "To do"}},
                "Runs": {"relation": [{"id": run_id}]},
            })
            if r.get("url"):
                props["Link"] = {"url": r["url"]}
            n.call("POST", "/pages", {"parent": {"database_id": failures_db}, "properties": props})
            created += 1

    working = {r["source"] for r in rows if r.get("source") and not is_failure(r)}
    for name, page in existing.items():
        if name in working and _status_name(page, "Status") != "Recovered":
            n.call("PATCH", f"/pages/{page['id']}", {"properties": {
                "Status": {"select": {"name": "Recovered"}},
                "Notes": {"rich_text": _text(f"Working again on {today}.")},
            }})
            recovered += 1

    print(f"Notion: run logged; {created} new failures, {updated} still failing, {recovered} recovered")
    return {"failing": len(failing), "created": created, "updated": updated, "recovered": recovered}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--site", required=True, help='e.g. "NYC Fun Events" or "Wicked Boston Events"')
    ap.add_argument("--status", default=os.path.join(".cache", "source_status.json"))
    ap.add_argument("--where", default="GitHub Actions", choices=["GitHub Actions", "Claude cloud session", "Local Mac"])
    ap.add_argument("--deployed", action="store_true", help="the site was deployed after this scrape")
    ap.add_argument("--dry-run", action="store_true", help="print the failures; write nothing")
    a = ap.parse_args(argv)
    token = os.environ.get("NOTION_TOKEN")
    if not token and not a.dry_run:
        print("NOTION_TOKEN not set; skipping Notion failure log.")
        return 0
    if not os.path.exists(a.status):
        print(f"{a.status} not found; skipping Notion failure log.")
        return 0
    try:
        run(a.status, a.site, a.where, a.deployed, token,
            os.environ.get("NOTION_RUNS_DB") or DEFAULT_RUNS_DB,
            os.environ.get("NOTION_FAILURES_DB") or DEFAULT_FAILURES_DB, dry_run=a.dry_run)
    except Exception as e:  # never block the deploy
        print(f"Notion failure log skipped: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
