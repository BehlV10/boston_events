"""/new-years-eve/: the Boston page shell around new_years (shared with nyc_events)."""
import os
import re
from datetime import datetime

import comedy_hub
import event_panel
import hub_theme
import new_years as ny
from highlights_page import PAGE_CSS
from newsletter import newsletter_signup_html
from template import (EASTERN, _event_city, _event_stable_id, _get_event_highlight, _is_event_free, _load_highlights, _main_hub_nav,
                      build_seo_meta_tags, get_site_url)


def data_for(dated, today=None):
    picks = _load_highlights()
    return ny.build(dated, "boston", today or datetime.now(EASTERN).date(), highlight_of=lambda e: _get_event_highlight(e, picks),
                    is_free=_is_event_free, area_of=lambda e: _event_city(e.get("venue"), e.get("_source_venue"), e), sold_out=_sold_out, star=_star)


def _star(e):
    epoch = 0 if ny.clock(e["_time"]) == "Time TBA" else int(e["_time"].timestamp())
    return comedy_hub.star_html(e.get("name") or "Event", epoch, e.get("venue"), e.get("url"), e["_time"].date().isoformat(), _event_stable_id(e))


def _sold_out(e):
    return bool(e.get("sold_out") or e.get("waitlist") or re.search(r"(?i)\bsold[- ]?out\b", f"{e.get('name') or ''} {e.get('price') or ''}"))


def render(data, site_url=None):
    site_url = (site_url or get_site_url()).rstrip("/")
    meta = build_seo_meta_tags(site_url=site_url, title=f"{ny.title('boston', data['eve'])} · Wicked Boston Events",
                               description=ny.description(data), path=f"{ny.SLUG}/", image_url=f"{site_url}/static/holidays/newyearseve.jpg")
    if ny.thin(data):
        meta = re.sub(r'(<meta name="robots" content=")[^"]*', r"\1noindex, follow", meta)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{ny.json_ld(data, f"{site_url}/{ny.SLUG}/")}
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{event_panel.CSS}{hub_theme.TOGGLE_CSS}{ny.CSS}
</style>
</head>
<body>
<header>
  <a class="logo" href="../"><span>Wicked</span> Boston Events</a>
{hub_theme.with_toggle(_main_hub_nav(ny.SLUG))}
</header>
<main class="ny-main">
{ny.body_html(data, newsletter_signup_html("../"))}
</main>
<footer>Gathered from 300+ local calendars. Spot something we missed? Tell us on Instagram at @wickedbostonevents.</footer>
{ny.script_tags()}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def write(base_dir, site_url=None, dated=(), today=None, links=lambda page: page):
    """Writes the page, or out of season one that sends visitors home; True when it belongs in the sitemap."""
    today = today or datetime.now(EASTERN).date()
    out = os.path.join(base_dir, ny.SLUG)
    os.makedirs(out, exist_ok=True)
    if not ny.in_season(today):
        with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
            f.write(ny.away_html(site_url or get_site_url()))
        return False
    data = data_for(dated, today)
    if comedy_hub.FETCH_FEATURED_IMAGES:   # real builds only (tests never fetch)
        ny.fill_pictures(data)
    html = links(render(data, site_url))
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {ny.SLUG}/index.html: {len(html):,} bytes, {data['total']} listings")
    return not ny.thin(data)
