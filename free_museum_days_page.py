"""/free-museum-days/: the Boston page shell around free_museum_days (shared with nyc_events)."""
import json
import os
from datetime import datetime
from html import escape

import free_museum_days as fmd
import guide_look
import hub_theme
from highlights_page import PAGE_CSS
from newsletter import newsletter_signup_html
from template import EASTERN, _main_hub_nav, build_seo_meta_tags, get_site_url


def render(site_url=None, today=None):
    site_url = (site_url or get_site_url()).rstrip("/")
    today = today or datetime.now(EASTERN).date()
    data = fmd.load()
    title = f"Free Museum Days in Boston: {fmd.month_title(today)}"
    description = ("Every free museum day in Boston and Cambridge this month and next: free nights and holidays for "
                   "everyone, plus deals for Massachusetts and Cambridge residents, Boston students, kids, college "
                   "students, EBT cardholders, Bank of America cardholders and military.")
    meta = build_seo_meta_tags(site_url=site_url, title=f"{title} · Wicked Boston Events", description=description,
                               path=f"{fmd.SLUG}/", image_url=f"{site_url}/og-image.jpg?v=2")
    start, end = fmd.window(today)
    ld = {"@context": "https://schema.org", "@type": "ItemList", "name": title,
          "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": f'{e["museum"]}: {e["name"]}',
                               "url": e["url"]} for i, e in enumerate(fmd.occurrences(data, start, end)[:50])]}
    ld_json = json.dumps(ld).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{meta}
<script type="application/ld+json">{ld_json}</script>
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/site.webmanifest">
{hub_theme.THEME_HEAD_JS}
<style>
{PAGE_CSS}{fmd.CSS}{hub_theme.TOGGLE_CSS}{guide_look.css(fmd.SLUG, ".fm-hero", ("accent", "on-accent", "muted"))}
</style>
</head>
<body class="look">
<header>
  <a class="logo" href="../"><span>Wicked</span> Boston Events</a>
{hub_theme.with_toggle(_main_hub_nav(fmd.SLUG))}
</header>
<main class="fm-main">
  {fmd.body_html(today, data)}
</main>
{newsletter_signup_html("../")}
<footer>Gathered from 300+ local calendars. Spot something we missed? Tell us on Instagram at @wickedbostonevents.</footer>
{fmd.js()}
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def write(base_dir, site_url=None, today=None):
    out = os.path.join(base_dir, fmd.SLUG)
    os.makedirs(out, exist_ok=True)
    html = render(site_url, today)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {fmd.SLUG}/index.html: {len(html):,} bytes")
    return html
