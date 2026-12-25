"""404.html for the static site (shared with nyc_events, not_found.py there).

Without it, Cloudflare Pages answers an unknown address with the home page. The home page's links
are relative ("comedy/"), so on a wrong address like /markets-festivals-nyc/ every click stacked
another folder onto the path (/markets-festivals-nyc/edm/comedy/...).

With it, an unknown address gets a real 404. When the path contains one of the site's pages (a
stacked path, or a page under a wrong prefix), the script sends the visitor straight to that page.
"""
import json
import os
from html import escape


def page_slugs(base_dir):
    """Top-level folders that hold a page (comedy/, film/, ...)."""
    out = []
    for name in sorted(os.listdir(base_dir)):
        if not name.startswith((".", "_")) and os.path.isfile(os.path.join(base_dir, name, "index.html")):
            out.append(name)
    return out


def render(brand, slugs, links=()):
    """links: [(href, label)] shown on the page, e.g. [("/comedy/", "Comedy")]."""
    items = "".join(f'<a href="{escape(h)}">{escape(lbl)}</a>' for h, lbl in links)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Page not found · {escape(brand)}</title>
<script>
(function () {{
  // A stacked or mis-prefixed path that contains one of our pages: go to the last one named.
  var pages = {json.dumps(slugs)};
  var segs = location.pathname.split('/').filter(Boolean);
  if (segs[0] === 'e' && segs.length === 2) return;  // an event that's over: the script below says so
  for (var i = segs.length - 1; i >= 0; i--) {{
    if (pages.indexOf(segs[i]) !== -1) {{
      var target = '/' + segs[i] + '/';
      if (target !== location.pathname) location.replace(target + location.hash);
      return;
    }}
  }}
}})();
</script>
<style>
  :root {{ color-scheme: dark light; }}
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:#0c0e14; color:#eef1f8; }}
  @media (prefers-color-scheme: light) {{ body {{ background:#f5f6fa; color:#161a24; }} }}
  main {{ max-width:560px; padding:32px 20px; text-align:center; }}
  h1 {{ font-size:1.6rem; margin:0 0 8px; }}
  p {{ opacity:.8; margin:0 0 20px; }}
  .home {{ display:inline-block; padding:10px 18px; border-radius:999px; background:#5d9bff; color:#fff;
    text-decoration:none; font-weight:700; }}
  nav {{ margin-top:22px; display:flex; flex-wrap:wrap; gap:8px; justify-content:center; }}
  nav a {{ padding:6px 12px; border-radius:999px; border:1px solid rgba(127,127,127,.35); color:inherit;
    text-decoration:none; font-size:.9rem; }}
  .top {{ position:fixed; inset:0 0 auto; display:flex; gap:18px; align-items:center; padding:14px 20px; overflow-x:auto; border-bottom:1px solid rgba(127,127,127,.25); }}
  .top a {{ color:inherit; text-decoration:none; white-space:nowrap; font-size:.9rem; opacity:.8; padding:8px 0; }} .top .logo {{ font-weight:800; opacity:1; font-size:1.05rem; }}
  form {{ display:flex; gap:8px; margin:0 0 18px; }}
  input {{ flex:1; min-width:0; font:inherit; font-size:16px; padding:11px 16px; border-radius:999px; border:1px solid rgba(127,127,127,.45); background:transparent; color:inherit; }}
  button {{ font:inherit; font-weight:700; padding:11px 18px; border:0; border-radius:999px; background:#5d9bff; color:#0c0e14; cursor:pointer; }}
  main {{ padding-top:90px !important; }}
  main {{ max-width:560px; padding:32px 20px; text-align:center; }}
  h1 {{ font-size:1.6rem; margin:0 0 8px; }}
  p {{ opacity:.8; margin:0 0 20px; }}
  .home {{ display:inline-block; padding:10px 18px; border-radius:999px; background:#5d9bff; color:#0c0e14;
    text-decoration:none; font-weight:700; }}
  nav {{ margin-top:22px; display:flex; flex-wrap:wrap; gap:8px; justify-content:center; }}
  nav a {{ padding:6px 12px; border-radius:999px; border:1px solid rgba(127,127,127,.35); color:inherit;
    text-decoration:none; font-size:.9rem; }}
</style>
</head>
<body>
<header class="top"><a class="logo" href="/">{escape(brand)}</a>{items}</header>
<main>
  <h1 id="t">Page not found</h1>
  <p id="m">That address isn't on {escape(brand)}. Search every date, or open the calendar.</p>
  <form id="f" role="search"><input id="q" type="search" aria-label="Search events" placeholder="Events, venues, performers"><button>Search</button></form>
  <a class="home" id="h" href="/">Open the calendar →</a>
</main>
<script>
(function () {{
  var $ = function (id) {{ return document.getElementById(id); }};
  $('f').addEventListener('submit', function (e) {{
    e.preventDefault();
    location.href = '/#q=' + encodeURIComponent($('q').value.trim());
  }});
  // An event page goes away once the event is over
  var segs = location.pathname.split('/').filter(Boolean);
  if (segs[0] !== 'e' || !segs[1]) return;
  $('t').textContent = 'This event is over';
  $('m').textContent = "It has passed, or the listing changed. Search for another date, or see what's on now.";
}})();
</script>
</body>
</html>
"""


def write(base_dir, brand, links=()):
    path = os.path.join(base_dir, "404.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render(brand, page_slugs(base_dir), links))
    return path
