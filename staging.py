"""/staging/: preview of upcoming or controversial UI changes before publishing them to the live homepage.
The Boston copy of nyc_events/staging.py.

    /staging/   the homepage with every entry in FEATURES switched on

Built alongside the live homepage from its finished HTML and event data, reusing the live page's later-day
files and search index so it adds almost no build time. Kept out of search engines (noindex + _headers),
the sitemap, menus, and anonymous click totals (tally.js).

How to stage a new UI change:
1. Add a key and short description to FEATURES below.
2. Apply it in apply_features() (or gate it on staging mode if it needs template-level changes).
3. Review /staging/ live after deploy; once approved, promote it to the live homepage and remove it from FEATURES.
"""
from html import escape
import os
import re
import shutil

FOLDER = "staging"
TITLE = "Staging preview · Wicked Boston Events"
SITE = "https://www.wickedbostonevents.com"

# Controversial or in-review UI changes active on /staging/ only.
FEATURES = {
    "home_picks": "Tonight's & weekend picks above search + email sign-up",
}

# Links and pictures in the homepage are relative to the site root; /staging/ sits one folder down.
_LINK_RE = re.compile(r'''((?:href|src)=")(?![a-z][a-z0-9+.-]*:|[#/$"{])(?:\./)?([^"]*")''', re.I)
_CSS_URL_RE = re.compile(r'''(?<![\w.])url\((['"]?)(?![a-z]+:|[/#$'"`])([^)'"`]+)\1\)''')
_OG_RE = re.compile(r'<link rel="canonical"[^>]*>\n?|<meta property="og:(?:url|title)"[^>]*>\n?|<meta name="twitter:title"[^>]*>\n?|<meta name="robots"[^>]*>\n?')

BANNER_CSS = """
  .stg-bar { display:flex; align-items:center; justify-content:center; flex-wrap:wrap; gap:6px 14px; min-height:48px; padding:6px 14px; background:#92400e; color:#fffbeb; font-size:14px; line-height:1.35; border-bottom:1px solid rgba(255,255,255,.18); }
  .stg-badge { display:inline-flex; align-items:center; padding:2px 8px; border-radius:999px; background:rgba(255,255,255,.18); font-size:12px; font-weight:700; letter-spacing:.04em; text-transform:uppercase; white-space:nowrap; }
  .stg-list { opacity:.95; }
  .stg-bar a { display:inline-flex; align-items:center; min-height:34px; padding:0 12px; border:1px solid rgba(255,255,255,.55); border-radius:8px; color:#fff !important; font-size:13px; font-weight:600; text-decoration:none; white-space:nowrap; }
  .stg-bar a:hover { background:rgba(255,255,255,.16); }
  .stg-bar a:focus-visible { outline:3px solid #ffd866; outline-offset:2px; }
"""

BANNER_JS = """
    // ---- staging.py: carry active filters when jumping to the live homepage ----
    const stgLive = document.getElementById('stg-live');
    if (stgLive) stgLive.addEventListener('click', () => { stgLive.hash = location.hash; });
"""


def _rooted(html):
    return _CSS_URL_RE.sub(r"url(\1/\2\1)", _LINK_RE.sub(r"\1/\2", html))


def _swap(html, old, new):
    if html.count(old) != 1:
        raise ValueError(f"expected one {old!r} in the page, found {html.count(old)}")
    return html.replace(old, new)


def _banner_html(features):
    desc = "; ".join(features.values()) if features else "No staged changes active (matches live)"
    return (
        f'  <div class="stg-bar" id="stg-bar" role="region" aria-label="Staging preview">'
        f'<span class="stg-badge">Staging preview</span>'
        f'<span class="stg-list">{escape(desc)}</span>'
        f'<a href="/" id="stg-live">Live site →</a>'
        f'</div>\n'
    )


def apply_features(html, dated=None, slug_of=None, now=None, features=None):
    """Apply active staging UI features to a rooted homepage HTML string."""
    active = FEATURES if features is None else features
    if "home_picks" in active and dated:
        import picks
        block = picks.home_html(dated, now=now, prefix="/", slug_of=slug_of, enabled=True)
        if block:
            anchor = '<div class="home-search" role="search">'
            html = _swap(html, anchor, f"{block}\n      {anchor}")
    return html


def build(home, dated=None, slug_of=None, now=None, features=None):
    """Turn the rendered live homepage into /staging/index.html with staged features enabled."""
    active = FEATURES if features is None else features
    html = _swap(home, "fetch(`days/", "fetch(`/days/")
    html = _swap(html, "fetch('deferred_days.html')", "fetch('/deferred_days.html')")
    html = _swap(html, 'const uxIndexUrl = "', 'const uxIndexUrl = "/')
    html = re.sub(r'<script type="application/ld\+json">.*?</script>\n?', "", html, flags=re.S)
    html = re.sub(r"<title>.*?</title>", f"<title>{TITLE}</title>", _OG_RE.sub("", html), count=1, flags=re.S)
    html = _rooted(html)
    if html.count("document.baseURI") != 2:   # the details panel's two links to an event's own page
        raise ValueError("the details panel's links have changed")
    html = html.replace("document.baseURI", "location.origin")
    html = _swap(html, "register('sw.js')", "register('/sw.js')")
    html = html.replace("<head>\n", f'''<head>
<meta name="robots" content="noindex, nofollow">
<meta property="og:title" content="{TITLE}">
<meta property="og:url" content="{SITE}/{FOLDER}/">
''', 1)
    html = _swap(html, "</style>\n</head>\n<body>\n", f"{BANNER_CSS}</style>\n</head>\n<body>\n")
    skip = '<a class="skip-link" href="#main">Skip to events</a>\n'
    html = _swap(html, skip, skip + _banner_html(active))
    start = "    apply();\n\n    window.addEventListener('beforeinstallprompt'"
    html = _swap(html, start, BANNER_JS + start)
    return apply_features(html, dated=dated, slug_of=slug_of, now=now, features=active)


def write(base_dir, home, dated=None, slug_of=None, now=None, features=None):
    """Write <base_dir>/staging/index.html. Cleans up stale output on failure and never blocks the live site."""
    out = os.path.join(base_dir, FOLDER)
    shutil.rmtree(out, ignore_errors=True)
    try:
        page = build(home, dated=dated, slug_of=slug_of, now=now, features=features)
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
            f.write(page)
    except (OSError, ValueError) as exc:
        print(f"Warning: /{FOLDER}/ was not built: {exc}")
        shutil.rmtree(out, ignore_errors=True)
        return False
    print(f"wrote /{FOLDER}/: {len(page.encode('utf-8')):,} bytes")
    return True
