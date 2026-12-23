#!/usr/bin/env python3
"""Label a built copy of the site as staging: a small button in the corner of every page that lists what's new
here compared with the live site, and links to the same page there. Used by .github/workflows/staging.yml.

    python3 scripts/mark_staging.py <deploy-dir> <live site> <file with one change per line>
"""
import html
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

MARK = 'id="staging-note"'
SHOWN = 12


def note(changes, live, built):
    e = html.escape
    items = "".join(f"<li>{e(c)}</li>" for c in changes[:SHOWN])
    if len(changes) > SHOWN:
        items += f"<li>and {len(changes) - SHOWN} more</li>"
    new = f"<b>New here, not on the live site yet:</b><ul style='margin:6px 0;padding-left:18px'>{items}</ul>" if items else "<p style='margin:6px 0'>Nothing new: this matches the live site.</p>"
    return (f'<details {MARK} style="position:fixed;left:10px;bottom:10px;z-index:99999;max-width:min(340px,calc(100vw - 20px));'
            'max-height:60vh;overflow:auto;background:#ffd400;color:#111;border-radius:10px;font:14px/1.4 system-ui,sans-serif;box-shadow:0 2px 10px rgba(0,0,0,.4)">'
            '<summary style="padding:10px 14px;font-weight:700;cursor:pointer">Staging</summary>'
            f'<div style="padding:0 14px 12px">{new}<p style="margin:6px 0">Built {e(built)}</p>'
            f'<a href="{e(live)}/" onclick="this.href=\'{e(live)}\'+location.pathname+location.search+location.hash" style="color:#111;text-decoration:underline">See this page on the live site</a></div></details>')


def mark(root, live, changes, now=None):
    """Adds the note to every full page (day fragments have no </body>). Returns how many pages got it."""
    now = now or datetime.now(ZoneInfo("America/New_York"))
    tag = note(changes, live.rstrip("/"), f"{now:%b} {now.day}, {now.hour % 12 or 12}:{now:%M %p}")
    n = 0
    for folder, _dirs, names in os.walk(root):
        for name in names:
            if not name.endswith(".html"):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8", newline="") as f:
                text = f.read()
            i = text.rfind("</body>")
            if i < 0 or MARK in text:
                continue
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text[:i] + tag + "\n" + text[i:])
            n += 1
    return n


if __name__ == "__main__":
    with open(sys.argv[3], encoding="utf-8") as fh:
        lines = [x.strip() for x in fh if x.strip()]
    print(f"Marked {mark(sys.argv[1], sys.argv[2], list(dict.fromkeys(lines)))} pages as staging, {len(lines)} changes listed")
