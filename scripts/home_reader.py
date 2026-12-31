"""Read calendars that refuse GitHub's servers from the Mac, politely, into a committed copy.

Used by snapshot_sf_home.py (nyc_events) and snapshot_home.py (boston_events). This file is the same in both
repos: keep them in step.

- One request at a time per site, GAP seconds apart, or longer when the site's robots.txt asks (Crawl-delay).
- Different sites take turns: up to WORKERS are read side by side, so nobody waits out another site's pauses.
- A page robots.txt closes is not read. A site that refuses the Mac too (403, or 429 twice) is left alone until
  the next run, and its last good copy stays.
- Each source is saved as soon as it is read, so sleep or one bad site doesn't lose the others.
"""
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import requests

GAP = 5.0
MAX_CRAWL_DELAY = 60.0
WORKERS = 4
EVERY = timedelta(days=2, hours=18)   # "every 3 days", with room for a run that starts a little early


# ---- politeness -------------------------------------------------------------------------------

def slow_down(scrapers, gap=GAP):
    """Every site: one request at a time, at least `gap` seconds apart (a slower pace already set stays)."""
    scrapers.HOST_POLICY_DEFAULT = (1, max(gap, scrapers.HOST_POLICY_DEFAULT[1]))
    for host, (_, own) in list(scrapers.HOST_POLICY.items()):
        scrapers.HOST_POLICY[host] = (1, max(gap, own))


def robots_rules(text):
    """([(allow, pattern)], crawl delay) from the groups for every robot ("User-agent: *")."""
    rules, delay, agents, in_rules = [], 0.0, [], False
    for line in text.splitlines():
        key, sep, value = line.split("#", 1)[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if not sep:
            continue
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(value)
        elif key in ("allow", "disallow", "crawl-delay"):
            in_rules = True
            if "*" not in agents:
                continue
            if key == "crawl-delay":
                try:
                    delay = max(delay, float(value))
                except ValueError:
                    pass
            elif value:
                rules.append((key == "allow", value))
    return rules, delay


def robots_allow(rules, url):
    """The longest matching rule wins, and Allow wins a tie (RFC 9309). Knows * and $, unlike urllib's parser."""
    u = urlparse(url)
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    best = (0, True)
    for allow, pattern in rules:
        end = pattern.endswith("$")
        rx = ".*".join(re.escape(p) for p in pattern.rstrip("$").split("*")) + ("$" if end else "")
        if re.match(rx, path):
            best = max(best, (len(pattern), allow))
    return best[1]


def ask_robots(scrapers, url, ua, get=requests.get):
    """Raise when robots.txt closes this page; slow down when it asks. No robots.txt (4xx) means no rules."""
    host = scrapers._host_of(url)
    scrapers.HOST_GATE.acquire(host)
    try:
        resp = get(f"{urlparse(url).scheme}://{urlparse(url).netloc}/robots.txt", headers={"User-Agent": ua}, timeout=20)
    finally:
        scrapers.HOST_GATE.release(host)
    if resp.status_code >= 500:
        raise RuntimeError(f"robots.txt answered {resp.status_code}")
    if resp.status_code != 200:
        return
    rules, delay = robots_rules(resp.text)
    if not robots_allow(rules, url):
        raise RuntimeError("robots.txt closes this page")
    if delay:
        in_flight, gap = scrapers._host_policy(host)
        # Swapped in whole, since other threads are reading it; first, so it wins over a rule for the whole domain
        rest = {h: p for h, p in scrapers.HOST_POLICY.items() if h != host}
        scrapers.HOST_POLICY = {host: (in_flight, max(gap, min(delay, MAX_CRAWL_DELAY))), **rest}


# ---- reading ----------------------------------------------------------------------------------

def _time(text):
    t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def usable(event, now, last):
    """Dated events a scrape could still use, and undated ones that are still running."""
    if event.get("date"):
        return now - timedelta(days=1) <= _time(event["date"]) <= last
    ends = event.get("ends") or event.get("end")
    return bool(ends) and _time(ends) >= now - timedelta(days=1)


def is_due(copy, now, every=EVERY):
    try:
        return now - _time(copy["fetched_at"]) >= every
    except (KeyError, TypeError, ValueError):
        return True


def take(old, sources, now=None, keep_days=42, due_only=False, scrapers=None, ua=None, save=None, workers=WORKERS):
    """(new copy, names that failed). sources: name -> (page, reader). A source that fails, is refused or reads
    empty keeps its old copy, and nothing is asked twice. With `scrapers`, robots.txt is asked first."""
    now = now or datetime.now(timezone.utc)
    last = now + timedelta(days=keep_days)
    snap = {n: old[n] for n in sources if n in old}
    failed, lock = [], threading.Lock()

    def read(name):
        url, reader = sources[name]
        try:
            if scrapers:
                ask_robots(scrapers, url, ua)
            events = [e for e in reader(url, ua) if usable(e, now, last)]
            why = scrapers and scrapers.HOST_GATE.refused.get(scrapers._host_of(url))
            if why:   # many readers swallow a refusal and return part of the list
                raise RuntimeError(f"the site refused us ({why})")
            if not events:
                raise RuntimeError("no upcoming events")
        except Exception as exc:
            with lock:
                print(f"{name}: kept the old copy ({exc})", file=sys.stderr, flush=True)
                failed.append(name)
            return
        with lock:
            snap[name] = {"fetched_at": now.isoformat(timespec="seconds"), "events": events}
            print(f"{name}: {len(events)} events", flush=True)
            if save:
                save(snap)

    todo = [n for n in sources if not due_only or is_due(old.get(n), now)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(read, todo))
    order = list(sources)
    return {n: snap[n] for n in order if n in snap}, sorted(failed, key=order.index)


# ---- the committed file -----------------------------------------------------------------------

def load(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def write(path, snap):
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(snap, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    os.replace(tmp, path)


def commit_and_push(repo, name, tries=3, pause=10):
    def git(*args):
        return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout

    if not os.path.exists(os.path.join(repo, name)):
        return
    git("add", name)
    if not git("status", "--porcelain", "--", name).strip():
        print("copy unchanged; nothing to commit")
        return
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    git("commit", "-q", "-m", f"Update home snapshot, {stamp} [skip ci]", "--", name)
    for attempt in range(tries):
        try:
            git("pull", "--rebase", "--autostash", "-q", "origin", "main")
            git("push", "-q", "origin", "HEAD:main")
            print("pushed")
            return
        except subprocess.CalledProcessError:
            if attempt == tries - 1:
                raise
            time.sleep(pause)


def run(path, sources, scrapers, site_lock, keep_days, due_only=False, commit=False):
    """The whole job for one repo; its exit code."""
    slow_down(scrapers)
    # One of these at a time per copy on this Mac: the older job and this one must not read the same sites together
    with site_lock(os.path.basename(path).split(".")[0]):
        old = load(path)
        new, failed = take(old, sources, keep_days=keep_days, due_only=due_only, scrapers=scrapers,
                           ua=scrapers.UA_CHROME, save=lambda snap: write(path, snap))
        if new != old:
            write(path, new)
    if commit:   # also sends what a run cut off by sleep had saved
        commit_and_push(os.path.dirname(path), os.path.basename(path))
    return 1 if failed else 0
