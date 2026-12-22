"""/redesign/: the home page in two trial layouts (clean_layout.py), so visitors can compare them with today's page.

    /redesign/        A, one line per event
    /redesign/?v=b    B, grouped by hour
    /redesign/today/  today's page with the same switch on top, so nobody loses the comparison

A and B are the same file: the rows are identical and data-layout, set from the address before anything draws,
decides the rest. Today's page is a copy of the finished home page and loads the home page's own later days. Same
events, search, filters, map and saved stars as the home page. Kept out of search engines, the sitemap and the menus.
Ported from nyc_events (#519, #529). To take the page down, delete its step in server.export_html and this file.
"""
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))

FOLDER = "redesign"
TODAY = "today"
TITLE = "Wicked Boston Events: which layout do you like?"
SITE = "https://www.wickedbostonevents.com"

# Links and pictures in the page are relative to the site's front page; this one sits a folder down.
_LINK_RE = re.compile(r'''((?:href|src)=")(?![a-z][a-z0-9+.-]*:|[#/$"{])(?:\./)?([^"]*")''', re.I)
_CSS_URL_RE = re.compile(r'''(?<![\w.])url\((['"]?)(?![a-z]+:|[/#$'"`])([^)'"`]+)\1\)''')
_OG_RE = re.compile(r'<link rel="canonical"[^>]*>\n?|<meta property="og:(?:url|title)"[^>]*>\n?|<meta name="twitter:title"[^>]*>\n?|<meta name="robots"[^>]*>\n?')

PICK_LAYOUT = """<script>
  if (new URLSearchParams(location.search).get('v') === 'b') document.documentElement.dataset.layout = 'hours';
</script>
"""

SWITCH = """
  <div class="rd-bar" id="rd-bar"><b>Which layout do you like?</b>
    <nav aria-label="Layouts to compare"><a href="/redesign/" data-v="a">A<span>: one line each</span></a><a href="/redesign/?v=b" data-v="b">B<span>: by hour</span></a><a href="/redesign/today/" data-v="now">Today's page</a></nav>
  </div>
"""

SWITCH_CSS = """
  .rd-bar { display:flex; align-items:center; justify-content:center; gap:6px 16px; min-height:52px; padding:4px 14px; background:#1d4ed8; color:#fff; font-size:15px; }
  .rd-bar nav { display:flex; gap:6px; }
  .rd-bar a { display:inline-flex; align-items:center; min-height:40px; padding:0 13px; border:1px solid rgba(255,255,255,.55); border-radius:10px; color:#fff !important; font-size:14px; font-weight:600; text-decoration:none; white-space:nowrap; }
  .rd-bar a:hover { background:rgba(255,255,255,.16); }
  .rd-bar a[aria-current] { background:#fff; border-color:#fff; color:#1d4ed8 !important; }
  .rd-bar a:focus-visible { outline:3px solid #ffd866; outline-offset:2px; }
  @media (max-width:860px) { .rd-bar { flex-wrap:wrap; height:92px; align-content:center; } .home-nav { top:102px !important; } }
  @media (max-width:460px) { .rd-bar a { min-height:44px; } .rd-bar a[data-v="b"] span, .rd-bar a[data-v="a"] span { font-size:13px; } .rd-bar a { padding:0 10px; } }
"""

# Filters live in the address, so they come along to the other layout. The sort order doesn't: it's what differs.
SWITCH_JS = """
    // ---- redesign.py: the switch between the layouts ----
    document.querySelectorAll('.rd-bar a').forEach(a => {
      if (a.dataset.v === __HERE__) a.setAttribute('aria-current', 'page');
      a.addEventListener('click', () => { const p = new URLSearchParams(location.hash.slice(1)); p.delete('order'); a.hash = p.toString(); });
    });
"""


def _rooted(html):
    return _CSS_URL_RE.sub(r"url(\1/\2\1)", _LINK_RE.sub(r"\1/\2", html))


def _swap(html, old, new):
    if html.count(old) != 1:
        raise ValueError(f"expected one {old!r} in the page, found {html.count(old)}")
    return html.replace(old, new)


def _on_trial(html, path, here, extra_head=""):
    """A home page render made into one of the pages compared here: links from the site root, out of search engines, the switch on top."""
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
<meta property="og:url" content="{SITE}/{path}">
{extra_head}''', 1)
    html = _swap(html, "</style>\n</head>\n<body>\n", f"{SWITCH_CSS}</style>\n</head>\n<body>\n")
    skip = '<a class="skip-link" href="#main">Skip to events</a>\n'
    html = _swap(html, skip, skip + SWITCH)
    start = "    apply();\n\n    window.addEventListener('beforeinstallprompt'"
    return _swap(html, start, SWITCH_JS.replace("__HERE__", here) + start)


def today_page(home):
    """Today's page from the finished home page. Its later days and search index are the home page's own files."""
    home = _swap(home, "fetch(`days/", "fetch(`/days/")
    home = _swap(home, "fetch('deferred_days.html')", "fetch('/deferred_days.html')")
    home = _swap(home, "const uxIndexUrl = \"", "const uxIndexUrl = \"/")
    return _on_trial(home, f"{FOLDER}/{TODAY}/", "'now'")


def build(data, out):
    """Writes the page, its later days and its search index into `out`; returns the page."""
    import template
    from affiliate import rewrite_html
    venues, weather, lucky = (data.get("venues"), data.get("weather"), data.get("luckyseat")) if isinstance(data, dict) else (data, None, None)
    was = os.environ.get("CLEAN_LAYOUT")
    os.environ["CLEAN_LAYOUT"] = "ledger"
    try:
        html = rewrite_html(template.render_page(venues or [], weather=weather, luckyseat_shows=lucky or [], out_dir=out))
    finally:
        os.environ.pop("CLEAN_LAYOUT") if was is None else os.environ.update(CLEAN_LAYOUT=was)
    html = _on_trial(html, f"{FOLDER}/", "(clHours ? 'b' : 'a')", PICK_LAYOUT)
    days = os.path.join(out, "days")
    for path in [os.path.join(out, "deferred_days.html"), *(os.path.join(days, n) for n in (os.listdir(days) if os.path.isdir(days) else []))]:
        with open(path, encoding="utf-8") as f:
            text = _rooted(f.read())
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    return html


def write(base_dir, source_json="events.json"):
    """Builds from the crawl file itself, since rendering the home page works on its own copy of the events."""
    with open(source_json, encoding="utf-8") as f:
        data = json.load(f)
    out = os.path.join(base_dir, FOLDER)
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    return build(data, out)


def start(base_dir, source_json="events.json"):
    """Builds in a second process: a render takes minutes, so it runs beside the home page's rather than after it."""
    shutil.rmtree(os.path.join(base_dir, FOLDER), ignore_errors=True)   # if this build fails, yesterday's page doesn't stay up
    return subprocess.Popen([sys.executable, os.path.join(ROOT, "redesign.py"), base_dir, source_json], cwd=ROOT)


def finish(process, base_dir, home, timeout=300):
    """Waits for start(), which has had the whole home page export to work in, then adds today's page from the home page's
    html. If either fails there's no /redesign/ at all, and the rest of the site goes out as usual."""
    out = os.path.join(base_dir, FOLDER)
    try:
        ok = process.wait(timeout=timeout) == 0
        if ok:
            page = today_page(home)
            os.makedirs(os.path.join(out, TODAY), exist_ok=True)
            with open(os.path.join(out, TODAY, "index.html"), "w", encoding="utf-8") as f:
                f.write(page)
    except subprocess.TimeoutExpired:
        process.kill()
        ok = False
    except (OSError, ValueError) as exc:
        print(f"Warning: today's page for /redesign/: {exc}")
        shutil.rmtree(out, ignore_errors=True)
        ok = False
    print("wrote /redesign/" if ok else "Warning: /redesign/ was not built")
    return ok


if __name__ == "__main__":
    print(f"redesign: {len(write(sys.argv[1], sys.argv[2]).encode('utf-8')):,} bytes")
