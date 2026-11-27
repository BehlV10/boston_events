"""Public curated guide pages rendered directly from the latest Reddit roundup .md files:

    /weekend-guide/   latest curated weekend roundup with full AI/hand-written descriptions
    /weekday-guide/   latest curated weekday roundup with full AI/hand-written descriptions

Supports both indented description lines (`* **[Title](url)** ...\\n  Description`) and inline
descriptions separated by ` — ` after the last ` · ` metadata separator.
"""
import glob
import json
import os
import re
from datetime import datetime
from html import escape

import hub_theme
from highlights_page import PAGE_CSS
from newsletter import newsletter_signup_html
from template import EASTERN, _main_hub_nav, build_seo_meta_tags, get_site_url

ROOT = os.path.dirname(os.path.abspath(__file__))
REDDIT_DIR = os.path.join(ROOT, "reddit")

GUIDES = {
    "weekend-guide": {
        "patterns": ("weekend-roundup-*.md", "weekend_post_*.md"),
        "exclude": ("sold-out", "cambridge", "somerville", "prompt"),
        "default_title": "Boston Weekend Events Guide",
        "eyebrow": "Curated Weekend Guide",
        "other_slug": "weekday-guide",
        "other_label": "Weekday Guide",
        "description": "Curated weekend guide to the best concerts, comedy, markets, film, sports and free events in Boston, Cambridge & Somerville — with notes on why each pick is worth going to.",
    },
    "weekday-guide": {
        "patterns": ("weekday_post_*.md", "weekday-roundup-*.md"),
        "exclude": ("prompt", "sold-out"),
        "default_title": "Boston Weekday Events Guide",
        "eyebrow": "Curated Weekday Guide",
        "other_slug": "weekend-guide",
        "other_label": "Weekend Guide",
        "description": "Curated Monday–Friday guide to the best concerts, comedy, film, jazz, talks and free things to do in Boston, Cambridge & Somerville.",
    },
}

CITY_KEYS = [
    ("boston", "Boston"),
    ("cambridge", "Cambridge"),
    ("somerville", "Somerville"),
]

_REDDIT_ASK = re.compile(r"[^.!?]*\b(?:add anything|drop it|in the comments|comment|upvote)\b[^.!?]*[.!?]", re.I)
_REDDIT_BELOW = re.compile(r"[^.!?]*\bbelow\b[^.!?]*[.!?]", re.I)
_COMMENTS_PAREN = re.compile(r"\s*\([^)]*\bcomments?\b[^)]*\)", re.I)
_ITEM_RE = re.compile(
    r"^(?:\*\(([^)]+)\)\*\s+)?\*\*\[([^\]]+)\]\((https?://[^)\s]+)\)\*\*\s*(?:@\s*)?(.*)$"
)

GUIDE_CSS = """
  .guide-eyebrow { font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
    color: var(--accent); margin: 0 0 6px; }
  .guide-intro { color: var(--muted); margin: 0 0 12px; max-width: 720px; font-size: 15px; }
  .guide-intro strong { color: var(--fg); }
  .guide-links { display: flex; gap: 10px; flex-wrap: wrap; margin: 14px 0 18px; }
  .guide-links a { display: inline-block; background: var(--card); border: 1px solid var(--border);
    border-radius: 999px; padding: 6px 13px; font-size: 13px; font-weight: 600; color: var(--fg); text-decoration: none; }
  .guide-links a:hover { border-color: var(--accent); color: var(--accent); }
  .jump-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .jump-bar a { background: var(--card-2); color: var(--fg); border: 1px solid var(--border);
    border-radius: 999px; padding: 4px 11px; font-size: 12px; font-weight: 600; text-decoration: none; }
  .jump-bar a:hover { border-color: var(--accent); color: var(--accent); }
  .guide-pick { padding: 12px 15px; border-top: 1px solid var(--border); }
  .guide-pick:first-child { border-top: 0; }
  .guide-pick-head { font-weight: 650; font-size: 15px; overflow-wrap: anywhere; }
  .guide-pick-head a { color: var(--fg); text-decoration: none; }
  .guide-pick-head a:hover { color: var(--accent); text-decoration: underline; }
  .guide-tag { display: inline-block; margin-right: 6px; font-size: 11px; font-weight: 700; color: var(--gold);
    background: var(--gold-bg); border: 1px solid currentColor; border-radius: 999px; padding: 0 7px; vertical-align: 1px; }
  .guide-meta { font-size: 13px; color: var(--muted); margin-top: 2px; overflow-wrap: anywhere; }
  .guide-desc { margin: 5px 0 0; font-size: 14px; color: var(--fg); opacity: .92; }
"""


def _inline_html(text):
    t = escape(text, quote=False)
    t = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}" target="_blank" rel="noopener">{m.group(1)}</a>',
        t,
    )
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    return t


def _clean_intro(line):
    s = line.strip()
    if not s:
        return ""
    if re.search(r"setup a newsletter|view the full calendar|curated from \d+\+ local", s, re.I):
        return ""
    s = _COMMENTS_PAREN.sub("", s)
    s = _REDDIT_ASK.sub("", s)
    s = _REDDIT_BELOW.sub("", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _split_meta_and_desc(rest):
    """Split 'Venue · Time · Price · Area — Description' without breaking 'The Burren — Back Room'."""
    last_dot = rest.rfind(" · ")
    search_from = last_dot + 3 if last_dot != -1 else 0
    dash = rest.find(" — ", search_from)
    if dash != -1:
        return rest[:dash].strip(), rest[dash + 3:].strip()
    return rest.strip(), ""


def _city_slug(heading_text):
    low = heading_text.lower()
    for slug, _ in CITY_KEYS:
        if slug in low:
            return slug
    return "all"


def _slugify(text):
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "section"


def find_latest_post(slug, reddit_dir=REDDIT_DIR):
    cfg = GUIDES[slug]
    candidates = []
    for pat in cfg["patterns"]:
        for path in glob.glob(os.path.join(reddit_dir, pat)):
            name = os.path.basename(path).lower()
            if any(ex in name for ex in cfg["exclude"]):
                continue
            candidates.append(path)
    if not candidates:
        return None
    candidates.sort(key=lambda p: (os.path.getmtime(p), os.path.basename(p)), reverse=True)
    return candidates[0]


def parse_roundup_md(md_text):
    """Return {'title': str, 'intro': [str], 'sections': [{'id', 'title', 'groups': [{'city', 'label', 'items'}]}]}."""
    m = re.match(r"\s*<!--\s*Title:\s*(.*?)\s*-->\s*", md_text, re.S)
    title = m.group(1).strip() if m else ""
    body = md_text[m.end():] if m else md_text

    intro = []
    sections = []
    cur_sec = None
    cur_grp = None
    last_item = None

    for raw in body.splitlines():
        line = raw.rstrip()
        if raw.startswith("  ") and last_item is not None and line.strip():
            last_item["desc"] = (last_item["desc"] + " " + line.strip()).strip()
            continue
        stripped = line.strip()
        if not stripped or stripped == "---":
            last_item = None
            continue
        if stripped.startswith("## "):
            sec_title = stripped[3:].strip()
            cur_sec = {"id": _slugify(sec_title), "title": sec_title, "groups": []}
            sections.append(cur_sec)
            cur_grp = None
            last_item = None
            continue
        if stripped.startswith("### "):
            grp_title = stripped[4:].strip()
            if cur_sec is None:
                continue
            if "more on " in grp_title.lower():
                cur_grp = None
                last_item = None
                continue
            cur_grp = {"city": _city_slug(grp_title), "label": grp_title, "items": []}
            cur_sec["groups"].append(cur_grp)
            last_item = None
            continue
        if stripped.startswith(("* ", "- ")) and cur_sec is not None:
            content = stripped[2:].strip()
            im = _ITEM_RE.match(content)
            if im:
                tag, ev_title, url, rest = im.groups()
                meta, desc = _split_meta_and_desc(rest)
                item = {
                    "tag": (tag or "").strip(),
                    "title": ev_title.strip(),
                    "url": url.strip(),
                    "meta": meta,
                    "desc": desc,
                }
            else:
                item = {"tag": "", "title": content, "url": "", "meta": "", "desc": ""}
            if cur_grp is None:
                cur_grp = {"city": "all", "label": "", "items": []}
                cur_sec["groups"].append(cur_grp)
            cur_grp["items"].append(item)
            last_item = item
            continue
        if cur_sec is None:
            cleaned = _clean_intro(stripped)
            if cleaned:
                intro.append(cleaned)
        last_item = None

    sections = [s for s in sections if any(g["items"] for g in s["groups"])]
    return {"title": title, "intro": intro, "sections": sections}


def _render_item(item, city):
    tag = f'<span class="guide-tag">{escape(item["tag"])}</span>' if item["tag"] else ""
    title_html = _inline_html(item["title"])
    head = (
        f'<a href="{escape(item["url"])}" target="_blank" rel="noopener">{title_html}</a>'
        if item["url"] else title_html
    )
    meta = f'<div class="guide-meta">{_inline_html(item["meta"])}</div>' if item["meta"] else ""
    desc = f'<p class="guide-desc">{_inline_html(item["desc"])}</p>' if item["desc"] else ""
    return (
        f'<li class="guide-pick" data-city="{escape(city)}">'
        f'<div class="guide-pick-head">{tag}{head}</div>{meta}{desc}</li>'
    )


def render_guide_page(slug, md_path, site_url=None):
    cfg = GUIDES[slug]
    site_url = (site_url or get_site_url()).rstrip("/")
    with open(md_path, encoding="utf-8") as f:
        parsed = parse_roundup_md(f.read())

    page_title = parsed["title"] or cfg["default_title"]
    h1_title = re.sub(r"\s+·\s+[^·]*$", "", page_title)
    meta = build_seo_meta_tags(
        site_url=site_url,
        title=f"{page_title} · Wicked Boston Events",
        description=cfg["description"],
        path=f"{slug}/",
        image_url=f"{site_url}/og-boston-weekend.jpg?v=2" if slug == "weekend-guide" else f"{site_url}/og-image.jpg?v=2",
    )

    total_items = sum(len(g["items"]) for s in parsed["sections"] for g in s["groups"])
    jump_links = "".join(
        f'<a href="#{escape(s["id"])}">{escape(s["title"])}</a>' for s in parsed["sections"]
    )
    city_chips = (
        '<button class="chip" data-city="all" aria-pressed="true">All cities</button>'
        + "".join(
            f'<button class="chip" data-city="{c}" aria-pressed="false">{lbl}</button>'
            for c, lbl in CITY_KEYS
        )
    )

    sections_html = []
    for sec in parsed["sections"]:
        groups_html = []
        sec_count = sum(len(g["items"]) for g in sec["groups"])
        for grp in sec["groups"]:
            if not grp["items"]:
                continue
            items_html = "".join(_render_item(it, grp["city"]) for it in grp["items"])
            heading = f'<h3>{escape(grp["label"])}</h3>' if grp["label"] else ""
            groups_html.append(
                f'<div class="city-group" data-city="{escape(grp["city"])}">{heading}'
                f'<ul class="picks">{items_html}</ul></div>'
            )
        sections_html.append(
            f'<section class="day" id="{escape(sec["id"])}">'
            f'<h2><span>{escape(sec["title"])}</span>'
            f'<span class="day-count">{sec_count} picks</span></h2>'
            f'{"".join(groups_html)}</section>'
        )

    intro_html = "".join(f'<p class="guide-intro">{_inline_html(p)}</p>' for p in parsed["intro"])
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": page_title,
        "description": cfg["description"],
        "url": f"{site_url}/{slug}/",
        "isPartOf": {"@type": "WebSite", "name": "Wicked Boston Events", "url": f"{site_url}/"},
    }
    ld_json = json.dumps(ld).replace("</", "<\\/")
    nav = hub_theme.with_toggle(_main_hub_nav(slug))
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
{PAGE_CSS}{GUIDE_CSS}{hub_theme.TOGGLE_CSS}</style>
</head>
<body>
<header>
  <a class="logo" href="../">Wicked <span>Boston</span> Events</a>
{nav}
</header>
<main>
  <p class="guide-eyebrow">{escape(cfg["eyebrow"])}</p>
  <h1>{escape(h1_title)}</h1>
  {intro_html}
  <div class="guide-links">
    <a href="../{cfg["other_slug"]}/">{escape(cfg["other_label"])} →</a>
    <a href="../boston-event-highlights/">Next 2 Weeks Highlights ✨</a>
    <a href="../">Full Live Calendar</a>
  </div>
  <div class="controls" role="region" aria-label="Filter guide">
    <div class="chips" id="city-chips">{city_chips}</div>
    <div class="jump-bar">{jump_links}</div>
    <div class="status" id="status" aria-live="polite">{total_items} curated picks</div>
  </div>
  {"".join(sections_html)}
  <p class="empty-range" id="empty" hidden>No picks for this city in this guide.</p>
</main>
{newsletter_signup_html("../")}
<footer>Updated {escape(built)} from {escape(os.path.basename(md_path))}. Spot something we missed? Tell us on Instagram at @wickedbostonevents.</footer>
<script>
(function () {{
  var city = 'all';
  var sections = [].slice.call(document.querySelectorAll('section.day'));
  var status = document.getElementById('status'), empty = document.getElementById('empty');
  function apply() {{
    var shown = 0;
    sections.forEach(function (sec) {{
      var n = 0;
      sec.querySelectorAll('.guide-pick').forEach(function (li) {{
        var ok = city === 'all' || li.dataset.city === 'all' || li.dataset.city === city;
        li.hidden = !ok;
        if (ok) n++;
      }});
      sec.querySelectorAll('.city-group').forEach(function (g) {{
        g.hidden = !g.querySelector('.guide-pick:not([hidden])');
      }});
      var dc = sec.querySelector('.day-count');
      if (dc) dc.textContent = n + ' pick' + (n === 1 ? '' : 's');
      sec.hidden = n === 0;
      shown += n;
    }});
    empty.hidden = shown > 0;
    status.textContent = shown + ' curated pick' + (shown === 1 ? '' : 's');
  }}
  document.getElementById('city-chips').addEventListener('click', function (ev) {{
    var b = ev.target.closest('button[data-city]'); if (!b) return;
    city = b.dataset.city;
    document.querySelectorAll('#city-chips button').forEach(function (x) {{
      x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
    }});
    apply();
  }});
}})();
</script>
{hub_theme.THEME_TOGGLE_JS}
</body>
</html>
"""


def roundup_guide_paths(reddit_dir=REDDIT_DIR):
    paths = ["highlights/"]
    for slug in GUIDES:
        if find_latest_post(slug, reddit_dir) or os.path.exists(os.path.join(ROOT, slug, "index.html")):
            paths.append(f"{slug}/")
    return paths


def write_highlights_redirect(base_dir, site_url=None):
    """Write /highlights/index.html showing the main calendar autofiltered to all highlights at /highlights/."""
    site_url = (site_url or get_site_url()).rstrip("/")
    idx_path = os.path.join(base_dir, "index.html")
    d = os.path.join(base_dir, "highlights")
    os.makedirs(d, exist_ok=True)
    out_path = os.path.join(d, "index.html")
    for slug in ("weekend", "weekdays"):
        sd = os.path.join(base_dir, slug)
        os.makedirs(sd, exist_ok=True)
        redir_html = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            '<title>Boston Event Highlights · Wicked Boston Events</title>'
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">'
            '<meta http-equiv="refresh" content="0; url=../highlights/">'
            '<script>location.replace("../highlights/")</script>'
            '</head><body><a href="../highlights/">View all Boston highlights &rarr;</a></body></html>\n'
        )
        with open(os.path.join(sd, "index.html"), "w", encoding="utf-8") as f:
            f.write(redir_html)

    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            html = f.read()
        inject = '<base href="../">\n<script>window.__DEFAULT_HIGHLIGHTS__=true;</script>\n'
        html = html.replace("<head>\n", f"<head>\n{inject}", 1)
        if '<base href="../">' not in html:
            html = html.replace("<head>", f"<head>\n{inject}", 1)
        html = re.sub(
            r'<link rel="canonical" href="[^"]*">',
            f'<link rel="canonical" href="{escape(site_url)}/highlights/">',
            html,
            count=1,
        )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote highlights/index.html (in-place highlights calendar): {len(html):,} bytes")
        return out_path
    url = site_url + "/#picks=1&t=all"
    html = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<title>Boston Event Highlights · Wicked Boston Events</title>'
        f'<link rel="canonical" href="{escape(url)}">'
        '<meta http-equiv="refresh" content="0; url=../#picks=1&amp;t=all">'
        '<script>location.replace("../#picks=1&t=all")</script>'
        '</head><body><a href="../#picks=1&amp;t=all">View all Boston highlights →</a></body></html>\n'
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"wrote highlights/index.html: {len(html):,} bytes")
    return out_path


def write_roundup_guides(base_dir, site_url=None, reddit_dir=None):
    rdir = reddit_dir or os.path.join(base_dir, "reddit")
    written = [write_highlights_redirect(base_dir, site_url)]
    for slug in GUIDES:
        md_path = find_latest_post(slug, rdir)
        if not md_path:
            continue
        html = render_guide_page(slug, md_path, site_url)
        out_dir = os.path.join(base_dir, slug)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, "index.html")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"wrote {slug}/index.html from {os.path.basename(md_path)}: {len(html):,} bytes")
        written.append(out_path)
    return written


if __name__ == "__main__":
    write_roundup_guides(ROOT)
