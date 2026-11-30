"""404.html for the static site (shared with nyc_events, not_found.py there).

Without it, Cloudflare Pages answers an unknown address with the home page. The home page's links
are relative ("comedy/"), so on a wrong address like /markets-festivals-nyc/ every click stacked
another folder onto the path (/markets-festivals-nyc/boston-edm/comedy/...).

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
</style>
</head>
<body>
<main>
  <h1>Page not found</h1>
  <p>That address isn't on {escape(brand)}. The calendar has everything that's on.</p>
  <a class="home" href="/">Open the calendar →</a>
  <nav aria-label="Popular pages">{items}</nav>
</main>
</body>
</html>
"""


def write(base_dir, brand, links=()):
    path = os.path.join(base_dir, "404.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(render(brand, page_slugs(base_dir), links))
    return path
