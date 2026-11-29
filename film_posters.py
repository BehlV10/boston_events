"""Posters for /film/ listings that come without a picture (repertory nights, 35mm prints, most
indie-cinema calendars), looked up on Wikipedia by title. Free, no key.

A title gets a poster only from an article Wikipedia names for exactly that film: "X (1972 film)"
when the listing gives the year, else "X (film)" (used only when one film is called X), else "X"
itself when the film is its main meaning. Anything ambiguous ("The Gambler", "Dune") or not a film
("Twin Peaks: The Return (Part 1 & 2)", workshops) keeps the placeholder: no picture beats the
wrong one.

Results, misses included, are kept in film_posters.json so each title is looked up once; misses
are retried after RETRY_DAYS (a new film's article often appears after its listing does).
"""
import json
import os
import re
import time
from datetime import date, timedelta

import film_hub

CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "film_posters.json")
API_URL = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "WickedBostonEvents-film-posters/1.0 (https://www.wickedbostonevents.com/support/)"}
MAX_LOOKUPS = 150     # new titles looked up per build
RETRY_DAYS = 14
THUMB_PX = 400

_YEAR_RE = re.compile(r"\((?:[^)]*?\b)?((?:19|20)\d\d)\)")
_FILM_DESC_RE = re.compile(r"(?i)\b(?:(?:19|20)\d\d\s+)?(?:[\w-]+\s+){0,4}(?:film|movie)\b")
_NOT_FILM_RE = re.compile(r"(?i)\b(?:film series|film festival|film director|filmmaker|soundtrack|novel|"
                          r"television|tv series|episode|album|song|band|video game)\b")

_POSTERISH_RE = re.compile(r"(?i)poster|film|movie|affiche|plakat")

_cache = None


def _norm(t):
    t = re.sub(r"(?i)^the\s+", "", (t or "").strip())
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def _year(name):
    m = _YEAR_RE.search(name or "")
    return m.group(1) if m else ""


def _load():
    global _cache
    if _cache is None:
        try:
            with open(CACHE_PATH, encoding="utf-8") as f:
                _cache = json.load(f)
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _save():
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(_load(), f, indent=1, sort_keys=True, ensure_ascii=False)
        f.write("\n")


def _cache_key(name):
    k = film_hub.film_key(name)
    y = _year(name)
    return f"{k}|{y}" if y else k


def _is_film(page):
    desc = page.get("description") or ""
    return (not page.get("missing") and _FILM_DESC_RE.search(desc) and not _NOT_FILM_RE.search(desc)
            and "disambiguation" not in ((page.get("pageprops") or {}).keys()))


def pick_poster(pages, asked):
    """The poster from the first title in `asked` whose Wikipedia page is a film, else ""."""
    by_title = {}
    for p in pages:
        by_title.setdefault(_norm(p.get("_asked") or p.get("title")), p)
    for t in asked:
        p = by_title.get(_norm(t))
        if p and _is_film(p):
            url = ((p.get("thumbnail") or {}).get("source") or "").split("?")[0]
            # A film's own upload on English Wikipedia is its poster; a shared Commons picture
            # can be a cast photo, so it counts only when its file name says it's a poster.
            if "/wikipedia/commons/" in url and not _POSTERISH_RE.search(url.rsplit("/", 1)[-1]):
                return ""
            return url
    return ""


class RateLimited(Exception):
    pass


_SERIES_RE = re.compile(r"(?i)\b(?:movie|film|screening|cinema|night|day|series|club|matinee|society|"
                        r"presents|storytime|story time|marathon)\b")


def _wanted(name, current=False, this_year=None):
    """The Wikipedia titles to ask for a listing name, best first.

    "X (1972 film)" when the listing gives the year; "X (film)", which Wikipedia uses only when one
    film is called X; for a current release (a chain showtime), "X (2026 film)" and last year's; and
    "X" itself, a film only when that is its main meaning. "Movie Monday: Pygmalion" also tries
    the part after the series label."""
    full = film_hub.display_title(name)
    year = _year(name)
    titles = [re.sub(r"\s*\([^)]*\)", "", full).strip()]   # "(35mm)", "(4K Restoration)", "(1972)"
    head, sep, tail = titles[0].rpartition(": ")
    if sep and _SERIES_RE.search(head) and len(tail) > 1:
        titles.append(tail.strip())
    this_year = this_year or date.today().year
    asked = []
    for t in titles:
        if len(t) < 2:
            continue
        asked += [f"{t} ({year} film)"] if year else []
        asked += [f"{t} (film)"]
        if current and not year:
            asked += [f"{t} ({this_year} film)", f"{t} ({this_year - 1} film)"]
        asked += [t]
    return asked


def _lookup_batch(names):
    """[(name, is_current_release)] -> {name: poster url or ""}, in one request (50 titles max)."""
    import requests
    wanted = {n: _wanted(n, current) for n, current in names}
    asked = sorted({t for ts in wanted.values() for t in ts})
    out = {n: "" for n, _ in names}
    if not asked:
        return out
    params = {"action": "query", "format": "json", "formatversion": 2, "redirects": 1,
              "titles": "|".join(asked), "prop": "pageimages|description|pageprops", "ppprop": "disambiguation",
              "piprop": "thumbnail", "pithumbsize": THUMB_PX, "pilimit": 50, "pilicense": "any"}
    r = requests.get(API_URL, params=params, headers=HEADERS, timeout=20)
    if r.status_code == 429:
        raise RateLimited()
    r.raise_for_status()
    q = r.json().get("query") or {}
    # Each page answers the title we asked for, through Wikipedia's normalization and redirects
    alias = {}
    for m in (q.get("normalized") or []) + (q.get("redirects") or []):
        alias[m["to"]] = alias.get(m["from"], m["from"])
    pages = []
    for p in q.get("pages") or []:
        p = dict(p)
        src = p.get("title")
        seen = set()
        while src in alias and src not in seen:
            seen.add(src)
            src = alias[src]
        p["_asked"] = src
        pages.append(p)
    for n, ts in wanted.items():
        out[n] = pick_poster(pages, ts)
    return out


BATCH = 8     # up to ~6 titles each, under the API's 50-title limit


def refresh(events, today=None, max_lookups=MAX_LOOKUPS):
    """Look up titles without a cached answer (or with a stale miss). Never raises."""
    cache = _load()
    today = today or date.today()
    stale = (today - timedelta(days=RETRY_DAYS)).isoformat()
    todo = {}
    for e in events:
        if str(e.get("image") or "").startswith("http") or not film_hub.film_key(e.get("name")):
            continue
        k = _cache_key(e.get("name"))
        hit = cache.get(k)
        if hit and (hit.get("url") or hit.get("checked", "") >= stale):
            continue
        todo.setdefault(k, (e.get("name"), bool(e.get("film_only"))))
    items = list(todo.items())[:max_lookups]
    if not items:
        return 0
    found = done = 0
    for i in range(0, len(items), BATCH):
        chunk = items[i:i + BATCH]
        try:
            got = _lookup_batch([n for _, n in chunk])
            got = {k: got.get(n[0], "") for k, n in chunk}
        except RateLimited:
            break            # Wikipedia wants us to slow down: the rest wait for the next build
        except Exception:
            continue         # network trouble: try again next build
        for k, _ in chunk:
            cache[k] = {"url": got[k], "checked": today.isoformat()}
            found += bool(got[k])
            done += 1
        time.sleep(1)
    try:
        _save()
    except OSError:
        pass
    print(f"  Film posters: looked up {done} titles, {found} found on Wikipedia")
    return found


def poster_for(name):
    hit = _load().get(_cache_key(name)) or _load().get(film_hub.film_key(name)) or {}
    return hit.get("url") or ""


def fill(events):
    """Give each picture-less film listing its cached poster (in place). A film that has its own
    picture at some cinema keeps that one everywhere (film_hub shares it across cinemas)."""
    own = {film_hub.film_key(e.get("name")) for e in events if str(e.get("image") or "").startswith("http")}
    for e in events:
        if not str(e.get("image") or "").startswith("http") and film_hub.film_key(e.get("name")) not in own:
            url = poster_for(e.get("name"))
            if url:
                e["image"] = url
