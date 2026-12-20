"""/exhibitions/: the Boston page shell around exhibitions (shared with nyc_events)."""
import os
from datetime import datetime

import exhibitions as ex
import hub_theme
from highlights_page import PAGE_CSS
from newsletter import newsletter_signup_html
from template import EASTERN, _main_hub_nav, build_seo_meta_tags, get_site_url

TITLE = "Art Exhibitions in Boston: Museum & Gallery Shows On View Now"


def render(site_url=None, dated=None, today=None, shows=None):
    site_url = (site_url or get_site_url()).rstrip("/")
    today = today or datetime.now(EASTERN).date()
    shows = shows if shows is not None else ex.build(dated, today)
    c = ex.counts(shows, today)
    description = (f"{c['on']} art exhibitions on view in Boston, Cambridge and Somerville now: the MFA, ICA, Gardner, "
                   "Harvard and MIT museums and every SoWa and Newbury Street gallery we can read, with what's "
                   "closing soon, what just opened, opening receptions and free shows.")
    meta = build_seo_meta_tags(site_url=site_url, title=f"{TITLE} · Wicked Boston Events", description=description,
                               path=f"{ex.SLUG}/", image_url=f"{site_url}/og-image.jpg?v=2")
    more = ('More art: <a href="../art/">gallery openings, talks and museum nights</a> by date, and '
            '<a href="../free-museum-days/">free museum days</a>.')
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
{ex.json_ld(shows, site_url)}
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{ex.CSS}{hub_theme.TOGGLE_CSS}
</style>
</head>
<body>
<header>
  <a class="logo" href="../"><span>Wicked</span> Boston Events</a>
{hub_theme.with_toggle(_main_hub_nav(ex.SLUG))}
</header>
<main class="ex-main">
  {ex.body_html(shows, today, "Boston", more)}
</main>
{newsletter_signup_html("../")}
<footer>Gathered from 300+ local calendars. Spot something we missed? Tell us on Instagram at @wickedbostonevents.</footer>
{ex.JS}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def write(base_dir, site_url=None, dated=None, today=None):
    ex.refresh()
    out = os.path.join(base_dir, ex.SLUG)
    os.makedirs(out, exist_ok=True)
    html = render(site_url, dated, today)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {ex.SLUG}/index.html: {len(html):,} bytes")
    return html
