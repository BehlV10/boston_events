"""Search landing pages for "things to do in Boston":

    /things-to-do/                  this week's best picks plus an evergreen guide to the city
    /things-to-do/<month>/          the best picks for the current month and the next two

Picks come from the Highlights page ranking (highlights_page.build_highlight_days): hand-picked
events first, then the strongest other listings. Month URLs carry no year so they keep their
links from one year to the next; the page title names the year. Month pages that fall out of
the window are deleted on the next build.
"""
import json
import os
import shutil
from datetime import date, datetime, timedelta
from html import escape

from highlights_page import PAGE_CSS, _pick_html, _run_html, build_highlight_days
from newsletter import newsletter_signup_html
import visitor_guide
import hub_theme
from template import EASTERN, _main_hub_nav, build_seo_meta_tags, get_site_url

SLUG = "things-to-do"
OLD_SLUG = "things-to-do-boston"  # the guide's old address; its pages now redirect here
MONTHS_AHEAD = 3          # the current month and the next two
WEEK_PER_DAY = 8          # picks per day on the main guide
MONTH_PER_DAY = 10        # picks per day on a month page
MONTH_SLUGS = ["january", "february", "march", "april", "may", "june", "july", "august",
               "september", "october", "november", "december"]

GUIDE_LINKS = [
    ("../boston-events-today/", "Boston events today & tonight"),
    ("../boston-events-this-weekend/", "Things to do this weekend"),
    ("../free/", "Free events"),
    ("../music/", "Live music"),
    ("../comedy/", "Comedy"),
    ("../markets-festivals-boston/", "Markets & festivals"),
    ("../kids-family-events-boston/", "Kids & family"),
    ("../cambridge/", "Cambridge"),
    ("../somerville/", "Somerville"),
    ("../boston-event-highlights/", "Daily highlights"),
]

EXTRA_CSS = """
  .guide { margin-top: 40px; }
  .guide h2 { font-size: 22px; margin: 0 0 6px; }
  .guide > p { color: var(--muted); margin: 0 0 12px; }
  .guide-list { list-style: none; margin: 0 0 22px; padding: 0; background: var(--card);
    border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }
  .guide-list li { padding: 11px 14px; border-top: 1px solid var(--border); }
  .guide-list li:first-child { border-top: 0; }
  .guide-list strong a { color: var(--fg); }
  .link-grid { display: flex; flex-wrap: wrap; gap: 8px; margin: 10px 0 0; padding: 0; list-style: none; }
  .link-grid a { display: inline-block; background: var(--card); border: 1px solid var(--border);
    border-radius: 999px; padding: 6px 12px; font-size: 13px; text-decoration: none; color: var(--fg); }
  .link-grid a:hover { border-color: var(--accent); color: var(--accent); }
  .more { margin: 10px 0 0; font-size: 14px; }
  .faq dt { font-weight: 650; margin-top: 14px; }
  .faq dd { margin: 4px 0 0; color: var(--muted); }
"""


def _month_starts(today, n=MONTHS_AHEAD):
    out, y, m = [], today.year, today.month
    for _ in range(n):
        out.append(date(y, m, 1))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _month_days(first, today):
    nxt = date(first.year + 1, 1, 1) if first.month == 12 else date(first.year, first.month + 1, 1)
    start = max(first, today)
    return [start + timedelta(days=i) for i in range((nxt - start).days)]


def _trim(picks, n):
    """The day's top n, hand picks first, shown in time order."""
    keep = sorted(picks, key=lambda p: not p["curated"])[:n]
    return sorted(keep, key=lambda p: (p["sort"], p["title"]))


def _day_sections(days, per_day, heading="h3"):
    out = []
    for day in days:
        picks = _trim(day["picks"], per_day)
        if not picks:
            continue
        d = day["date"]
        out.append(f'<section class="day"><{heading}><span class="day-name">{d.strftime("%A")}</span> '
                   f'{d.strftime("%B %-d")}</{heading}><ul class="picks">{"".join(_pick_html(p) for p in picks)}</ul></section>')
    return "".join(out)


def _item_list(days, per_day, limit=30):
    items = []
    for day in days:
        for p in _trim(day["picks"], per_day):
            if p["url"] and len(items) < limit:
                items.append({"@type": "ListItem", "position": len(items) + 1, "name": p["title"], "url": p["url"]})
    return {"@type": "ItemList", "numberOfItems": len(items), "itemListElement": items}


def _page(site_url, path, title, description, h1, lede, body, ld, depth=1):
    meta = build_seo_meta_tags(site_url=site_url, title=f"{title} · Wicked Boston Events", description=description,
                               path=path, image_url=f"{site_url}/og-image.jpg?v=2")
    up = "../" * depth
    nav = hub_theme.with_toggle(_main_hub_nav(SLUG))
    if depth != 1:
        nav = nav.replace('href="../', f'href="{up}')
    ld_json = json.dumps(ld).replace("</", "<\\/")
    built = datetime.now(EASTERN).strftime("%b %-d, %-I:%M %p")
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
{PAGE_CSS}{EXTRA_CSS}{visitor_guide.CSS}{hub_theme.TOGGLE_CSS}
</style>
</head>
<body>
<header>
  <a class="logo" href="{up}"><span>Wicked</span> Boston Events</a>
{nav}
</header>
<main>
  <h1>{escape(h1)}</h1>
  <p class="lede">{lede}</p>
  {body}
</main>
{newsletter_signup_html(up)}
<footer>Updated {escape(built)} from 300+ local calendars. Spot something we missed? Tell us on Instagram at @wickedbostonevents.</footer>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def _links_html(links, prefix=""):
    return '<ul class="link-grid">' + "".join(
        f'<li><a href="{escape(prefix + href)}">{escape(label)}</a></li>' for href, label in links) + "</ul>"


def render_main_page(site_url, today, week_days, runs, months):
    path = f"{SLUG}/"
    title = "Things to Do in Boston: A Visitor's Guide"
    n = sum(len(_trim(d["picks"], WEEK_PER_DAY)) for d in week_days)
    first, last = week_days[0]["date"], week_days[-1]["date"]
    span = f"{first.strftime('%b %-d')}–{last.strftime('%-d') if last.month == first.month else last.strftime('%b %-d')}"
    description = ("A local's guide to Boston, Cambridge & Somerville: neighborhoods, museums, shows, food, cheap tickets "
                   f"and passes, getting around and day trips, plus this week's best events ({span}).")
    lede = ("Everything we'd tell a friend visiting Boston: what to see in each neighborhood, where to eat, which museums "
            "and shows are worth it, how to get cheap tickets and how to get around. "
            f"<a href=\"#this-week\">This week's best events</a> ({escape(span)}) are at the end, updated every few hours.")
    month_links = [(f"{m.strftime('%B').lower()}/", f"{m.strftime('%B %Y')}") for m in months]
    runs_html = ""
    if runs:
        runs_html = f'<section class="runs"><h2>Running this week</h2><ul class="run-list">{"".join(_run_html(x) for x in runs)}</ul></section>'
    body = (
        visitor_guide.toc_html(visitor_guide.GUIDE, [("this-week", "This week's best events"), ("ahead", "Plan further ahead"),
                                                     ("faq", "Common questions")])
        + visitor_guide.sections_html(visitor_guide.GUIDE)
        + f'<section class="vg-section" id="this-week"><h2>This week\'s best events</h2>{_day_sections(week_days, WEEK_PER_DAY)}'
        f'<p class="more">More each day on the <a href="../highlights/">Highlights page</a>, '
        f'and everything on the <a href="../">full calendar</a>.</p>{runs_html}</section>'
        f'<section class="guide vg-section" id="ahead"><h2>Plan further ahead</h2><p>The best picks month by month.</p>{_links_html(month_links)}'
        f'<h2 style="margin-top:22px">Browse by day, place or kind</h2>{_links_html(GUIDE_LINKS)}</section>'
        '<section class="guide faq vg-section" id="faq"><h2>Common questions</h2><dl>'
        '<dt>What is there to do in Boston this weekend?</dt><dd>See <a href="../boston-events-this-weekend/">things to do this weekend</a> '
        'for every listing, or the picks above for the short list.</dd>'
        '<dt>What free things are there to do in Boston?</dt><dd>Walking the Freedom Trail, the Public Garden, the Boston Public Library '
        'and the Arnold Arboretum are always free. Free concerts, museum nights and festivals are on our <a href="../free/">free events page</a>.</dd>'
        '<dt>What is there to do in Boston tonight?</dt><dd><a href="../boston-events-today/">Boston events today &amp; tonight</a> '
        'lists everything still to come today, with times and prices.</dd>'
        '</dl></section>'
        f'<p class="vg-reviewed">Guide last reviewed {visitor_guide.LAST_REVIEWED}. Places and prices change; check before you go.</p>')
    ld = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "CollectionPage", "name": title, "description": description, "url": f"{site_url}/{path}",
             "isPartOf": {"@type": "WebSite", "name": "Wicked Boston Events", "url": f"{site_url}/"},
             "mainEntity": _item_list(week_days, WEEK_PER_DAY)},
            {"@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": "What free things are there to do in Boston?",
                 "acceptedAnswer": {"@type": "Answer", "text": "Walking the Freedom Trail, the Public Garden, the Boston Public Library and the Arnold Arboretum are always free. Free concerts, museum nights and festivals are listed on the Wicked Boston Events free events page."}},
                {"@type": "Question", "name": "What is there to do in Boston this weekend?",
                 "acceptedAnswer": {"@type": "Answer", "text": "Wicked Boston Events lists every concert, comedy show, market and free event in Boston, Cambridge and Somerville this weekend, with a short list of the best picks each day."}},
            ]},
        ],
    }
    return _page(site_url, path, title, description, "Things to Do", lede, body, ld)


def render_month_page(site_url, first, days, runs, months):
    month = first.strftime("%B")
    path = f"{SLUG}/{month.lower()}/"
    title = f"Things to Do in Boston in {month} {first.year}"
    n = sum(len(_trim(d["picks"], MONTH_PER_DAY)) for d in days)
    description = (f"The best things to do in Boston, Cambridge & Somerville in {month} {first.year}: {n} picks for concerts, "
                   "comedy, theater, markets and free events, day by day.")
    lede = (f"The best of {escape(month)} {first.year} in Boston, Cambridge &amp; Somerville, day by day, picked from 300+ local calendars. "
            "Later dates fill in as venues announce shows. <strong>✨ Editor's picks</strong> are hand-chosen with a note on why.")
    other = [(f"../{m.strftime('%B').lower()}/", m.strftime("%B %Y")) for m in months if m != first]
    runs_html = ""
    if runs:
        runs_html = f'<section class="runs"><h2>Running in {escape(month)}</h2><ul class="run-list">{"".join(_run_html(x) for x in runs)}</ul></section>'
    sections = _day_sections(days, MONTH_PER_DAY, heading="h2") or "<p>Nothing announced yet. Check back soon.</p>"
    body = (f'{sections}{runs_html}'
            f'<section class="guide"><h2>Other months</h2>{_links_html(other)}'
            f'<h2 style="margin-top:22px">More ways to browse</h2>'
            f'{_links_html([("../", "Things to do in Boston this week")] + [("../" + h, l) for h, l in GUIDE_LINKS])}</section>')
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title, "description": description,
          "url": f"{site_url}/{path}", "isPartOf": {"@type": "WebSite", "name": "Wicked Boston Events", "url": f"{site_url}/"},
          "mainEntity": _item_list(days, MONTH_PER_DAY)}
    return _page(site_url, path, title, description, title, lede, body, ld, depth=2)


def _runs_between(runs, a, b):
    return [x for x in runs if x["to"] >= a and x["from"] <= b]


def guide_paths(today=None):
    """Site paths these pages are written to (for the sitemap)."""
    today = today or datetime.now(EASTERN).date()
    return [f"{SLUG}/"] + [f"{SLUG}/{m.strftime('%B').lower()}/" for m in _month_starts(today)]


def _redirect_html(site_url, path, depth):
    """A page that sends visitors and search engines on to /{path} (GitHub Pages has no server redirects)."""
    rel = "../" * depth + path
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
            "<title>Things to Do in Boston · Wicked Boston Events</title>"
            f'<link rel="canonical" href="{escape(site_url)}/{path}">'
            f'<meta http-equiv="refresh" content="0; url={rel}">'
            f'<script>location.replace("{rel}" + location.hash)</script>'
            f'</head><body><a href="{rel}">Things to Do in Boston &rarr;</a></body></html>\n')


def _write_old_redirects(base_dir, site_url, keep):
    """/things-to-do-boston/ and its month pages redirect to the same page under /things-to-do/
    (a month that left the window goes to the main guide)."""
    old = os.path.join(base_dir, OLD_SLUG)
    os.makedirs(old, exist_ok=True)
    with open(os.path.join(old, "index.html"), "w", encoding="utf-8") as f:
        f.write(_redirect_html(site_url, f"{SLUG}/", 1))
    for slug in MONTH_SLUGS:
        os.makedirs(os.path.join(old, slug), exist_ok=True)
        target = f"{SLUG}/{slug}/" if slug in keep else f"{SLUG}/"
        with open(os.path.join(old, slug, "index.html"), "w", encoding="utf-8") as f:
            f.write(_redirect_html(site_url, target, 2))


def write_guide_pages(base_dir, site_url=None, today=None):
    site_url = (site_url or get_site_url()).rstrip("/")
    today = today or datetime.now(EASTERN).date()
    months = _month_starts(today)
    all_days = [d for m in months for d in _month_days(m, today)]
    days, runs = build_highlight_days(today, days=all_days)
    by_date = {d["date"]: d for d in days}

    root = os.path.join(base_dir, SLUG)
    os.makedirs(root, exist_ok=True)
    week = [by_date[today + timedelta(days=i)] for i in range(7) if today + timedelta(days=i) in by_date]
    html = render_main_page(site_url, today, week, _runs_between(runs, today, today + timedelta(days=6)), months)
    with open(os.path.join(root, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote {SLUG}/index.html: {len(html):,} bytes")

    keep = set()
    for m in months:
        mdays = [by_date[d] for d in _month_days(m, today) if d in by_date]
        last = mdays[-1]["date"] if mdays else m
        html = render_month_page(site_url, m, mdays, _runs_between(runs, mdays[0]["date"] if mdays else m, last), months)
        slug = m.strftime("%B").lower()
        keep.add(slug)
        os.makedirs(os.path.join(root, slug), exist_ok=True)
        with open(os.path.join(root, slug, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote {SLUG}/{slug}/index.html: {len(html):,} bytes")
    for slug in MONTH_SLUGS:  # months that left the window
        if slug not in keep and os.path.isdir(os.path.join(root, slug)):
            shutil.rmtree(os.path.join(root, slug))
    _write_old_redirects(base_dir, site_url, keep)
