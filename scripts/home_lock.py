"""The shared one-run-per-site lock for scripts that crawl from the Mac, loaded from nyc_events.

nyc_events/scripts/home_lock.py is the only copy of the lock code. NYC's and Boston's home scripts
(Posh snapshots, Eventbrite discovery, OpenStreetMap lookups) go out over the same home IP, so they
share lock files: a Boston run waits while an NYC run against the same site finishes, and the
other way round. See that file for how the lock works.

This file finds it, in order:
  * $NYC_EVENTS_HOME_LOCK (a path to home_lock.py)
  * the NYC Posh job's clone in ~/Library/Application Support (readable by launchd jobs, which
    macOS keeps out of ~/Documents)
  * ~/Documents/nyc_events
When none is there, nothing on this Mac runs NYC's scripts, so there is nothing to wait for:
site_lock() then holds no lock and says so once.
"""
import contextlib
import importlib.util
import os
import sys

CANDIDATES = [
    os.environ.get("NYC_EVENTS_HOME_LOCK") or "",
    os.path.expanduser("~/Library/Application Support/nycfunevents/posh-repo/scripts/home_lock.py"),
    os.path.expanduser("~/Documents/nyc_events/scripts/home_lock.py"),
]


def _load():
    for path in CANDIDATES:
        if path and os.path.isfile(path):
            spec = importlib.util.spec_from_file_location("nyc_home_lock", path)
            mod = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(mod)
            except Exception as exc:  # a broken checkout must not stop Boston's own jobs
                print(f"home_lock: could not load {path}: {exc}", file=sys.stderr)
                continue
            if hasattr(mod, "site_lock"):
                return mod
    return None


_shared = _load()
SOURCE = getattr(_shared, "__file__", None)
LockTimeout = getattr(_shared, "LockTimeout", RuntimeError)


def site_lock(site, **kwargs):
    if _shared is not None:
        return _shared.site_lock(site, **kwargs)
    print(f"home_lock: no nyc_events clone found, running {site} without the shared lock", file=sys.stderr)
    return contextlib.nullcontext()


# --- OpenStreetMap Overpass: the only way Boston's scripts query it --------------------------------
# nyc_events/scripts/overpass_client.py (next to the shared home_lock.py) is the one polite client:
# a stop switch after a ban notice, one query at a time, spaced out, status-checked, backing off,
# capped per day. Without it, Boston's scripts send no Overpass queries at all.

def _overpass_client():
    if not SOURCE:
        return None
    path = os.path.join(os.path.dirname(SOURCE), "overpass_client.py")
    if not os.path.isfile(path):
        return None
    sys.path.insert(0, os.path.dirname(SOURCE))   # it imports the shared home_lock beside it
    spec = importlib.util.spec_from_file_location("nyc_overpass_client", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as exc:  # noqa: BLE001
        print(f"home_lock: could not load {path}: {exc}", file=sys.stderr)
        return None
    return mod


def overpass_query(ql):
    """The Overpass answer as text, or None (always None without nyc_events' overpass_client.py)."""
    client = _overpass_client()
    if client is None:
        print("overpass: nyc_events/scripts/overpass_client.py not found; not querying Overpass", file=sys.stderr)
        return None
    return client.query(ql)


def overpass_query_tiled(build, bbox):
    client = _overpass_client()
    if client is None:
        print("overpass: nyc_events/scripts/overpass_client.py not found; not querying Overpass", file=sys.stderr)
        return None
    return client.query_tiled(build, bbox)
