#!/usr/bin/env python3
"""Find museums and galleries that exhibition guides list and exhibition_venues.json does not.

    python scripts/exhibition_leads.py

The guides are leads only: nothing they say is published. Open each venue's own site, confirm its address and
dates, then add it to exhibition_venues.json. Worth a run at the start of each month, when the guides are renewed."""
import os
import re
import sys
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import exhibitions as ex  # noqa: E402

_GENERIC = re.compile(r"\b(?:the|gallery|galleries|fine|arts?|new york|nyc|inc|llc|museum|of|and|at|center|foundation|"
                      r"projects?|contemporary)\b|[^a-z0-9]")
_SOCIAL = re.compile(r"instagram|facebook|twitter|bsky|threads\.|substack|spotify|youtube|wikipedia|list-manage|mailto")


def key(name):
    """A venue's name without the words every gallery shares, so "Petzel" matches "Petzel Gallery"."""
    return _GENERIC.sub("", re.sub(r"\(.*?\)", "", name.lower())) or re.sub(r"\W", "", name.lower())


def _host(url):
    return urlparse(url or "").netloc.lower().removeprefix("www.")


def missing(found, venues):
    """[(name, site)] from a guide that match no venue of ours by name or website, each once."""
    names = {key(v["name"]) for v in venues}
    hosts = {_host(v.get(k)) for v in venues for k in ("page", "site")} - {""}
    out, seen = [], set()
    for name, site in found:
        k = key(name)
        if k in names or k in seen or _host(site) in hosts:
            continue
        seen.add(k)
        out.append((name, site))
    return out


def two_coats(fetch):
    """Two Coats of Paint's monthly NYC gallery guide: every gallery, linked to its own site."""
    home = BeautifulSoup(fetch("https://twocoatsofpaint.com/"), "html.parser")
    page = next(a["href"] for a in home.find_all("a", href=re.compile(r"nyc-selected-gallery-guide")))
    soup = BeautifulSoup(fetch(page), "html.parser")
    body = soup.find(class_=re.compile(r"entry-content|post-content")) or soup
    return [(a.get_text(" ", strip=True), a["href"]) for a in body.find_all("a", href=True)
            if a.get_text(strip=True) and _host(a["href"]) and "twocoats" not in a["href"]
            and not _SOCIAL.search(a["href"])]


def galleries_now(fetch):
    soup = BeautifulSoup(fetch("https://www.galleriesnow.net/exhibitions/new-york/"), "html.parser")
    return [(a.get_text(" ", strip=True), "") for a in soup.find_all("a", href=re.compile(r"/gallery/"))
            if a.get_text(strip=True)]


def art_dealers(fetch):
    """The Art Dealers Association's members with a New York address."""
    soup = BeautifulSoup(fetch("https://www.artdealers.org/member-galleries"), "html.parser")
    text = soup.get_text(" | ", strip=True)
    names = [a.get_text(" ", strip=True) for a in soup.find_all("a", href=re.compile(r"/gallery/"))]
    return [(n, "") for n in names if n and re.search(re.escape(n) + r" \| [^|]{5,80} \| New York, NY", text)]


def art_radar(fetch):
    """Boston Art Radar's calendar (by Boston Art Review)."""
    base = "https://artradar.org/"
    soup = BeautifulSoup(fetch(base + "calendar"), "html.parser")
    out = []
    for a in soup.find_all("a", href=re.compile(r"^/exhibition/")):
        parts = [p.strip() for p in a.get_text("|", strip=True).split("|") if p.strip()]
        if len(parts) > 2:
            out.append((parts[-1], urljoin(base, a["href"])))
    return out


GUIDES = {"NYC": [two_coats, galleries_now, art_dealers], "Boston": [art_radar]}
CITY = "Boston"


def main():
    venues = ex.load_venues()["venues"]
    for guide in GUIDES[CITY]:
        try:
            found = guide(ex._fetch_html)
        except Exception as e:  # one guide down must not hide the others
            print(f"{guide.__name__}: could not be read ({str(e)[:80]})")
            continue
        new = missing(found, venues)
        print(f"\n{guide.__name__}: {len(found)} listed, {len(new)} not in our list")
        for name, site in new:
            print(f"  {name}  {site}")


if __name__ == "__main__":
    main()
