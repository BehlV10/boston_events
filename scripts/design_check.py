#!/usr/bin/env python3
"""Checks built pages against DESIGN.md and prints what breaks a rule, page by page.

    python3 server.py export html index.html     # build the site first
    python3 scripts/design_check.py              # the key pages
    python3 scripts/design_check.py comedy/index.html feed/index.html
    python3 scripts/design_check.py --json > before.json

Standard library only, and it reads files; it never changes one. It looks at each page's own CSS and
markup, so it finds what is written, not what a browser paints: text over a photo still needs an eye.
"""

import json
import os
import re
import sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY_PAGES = ("index.html", "music/index.html", "comedy/index.html", "theater/index.html", "free/index.html",
             "dance-parties/index.html", "tech/index.html", "film/index.html", "things-to-do/index.html",
             "neighborhoods/index.html", "newsletter/index.html", "feed/index.html", "classes/index.html",
             "404.html")
SYSTEM_FONTS = {"inter", "system-ui", "-apple-system", "blinkmacsystemfont", "segoe ui", "roboto", "helvetica",
                "helvetica neue", "arial", "sans-serif", "inherit", "initial", "ui-sans-serif", "monospace", "ui-monospace"}
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u2604\u2607-\u26FF\u2700-\u2712\u2716-\u27BF\uFE0F]")
KEPT_SIGNS = "\u2713\u2715\u2605\u2606\u2665\u2661"   # check, close, the stars and the hearts are text signs, not emoji
HOLIDAY = re.compile(r'\[data-theme="(?!light|dark)')   # a holiday theme may dress up for its day


def css_rules(css):
    """(selector, declarations) for every rule, those inside @media included."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(s.strip(), d) for s, d in re.findall(r"([^{}]+)\{([^{}]*)\}", css) if not HOLIDAY.search(s)]


class Page(HTMLParser):
    """The parts of a page the rules are about."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.css, self.stack, self.headings, self.links, self.controls = [], [], [], [], []
        self.images = self.unsized = 0
        self.unlabelled = 0
        self.external_fonts = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "fonts.googleapis.com/css" in (a.get("href") or ""):
            self.external_fonts.append(a["href"])
        if tag in ("h1", "h2", "h3", "h4", "button", "a", "label", "summary", "style", "script", "title"):
            self.stack.append([tag, a, ""])
        if tag == "img":
            self.images += 1
            if self.stack and self.stack[-1][0] in ("a", "button"):
                self.stack[-1][2] += a.get("alt") or ""
            if "alt" not in a:
                self.unlabelled += 1

    def handle_data(self, data):
        for item in self.stack:
            item[2] += data

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                name, a, text = self.stack.pop(i)
                if name == "style":
                    self.css.append(text)
                elif name in ("h1", "h2", "h3", "h4"):
                    self.headings.append((int(name[1]), " ".join(text.split())))
                elif name in ("button", "a", "summary", "label"):
                    self.controls.append((name, a, " ".join(text.split())))
                return


def px(decl, prop="font-size"):
    m = re.search(rf"(?<![\w-]){prop}\s*:\s*([\d.]+)px", decl)
    if m:
        return float(m.group(1))
    m = re.search(r"(?<![\w-])font\s*:[^;]*?([\d.]+)px(?:/|\s)", decl) if prop == "font-size" else None
    return float(m.group(1)) if m else None


def check(path):
    """{rule: [what breaks it]} for one built page."""
    with open(path, encoding="utf-8") as f:
        html = f.read()
    page = Page()
    page.feed(html)
    rules = css_rules("\n".join(page.css))
    out = {}

    def add(rule, items):
        items = list(dict.fromkeys(items))
        if items:
            out[rule] = items

    faces = []
    for s, d in rules:
        if ".hood-hero h1 .name" in s or (s.endswith("@font-face") and "Fraunces" in d):
            continue   # the owner's pick: a neighborhood's own name is in a serif
        for stack in re.findall(r"(?:font-family|--head|--big|--hood-display|--hood-mono)\s*:\s*([^;]+)", d) + \
                re.findall(r"(?<![\w-])font\s*:[^;]*?px(?:/[\d.]+)?\s+([^;]+)", d):
            first = stack.replace("!important", "").split(",")[0].strip(" \"'")
            if first and not first.startswith("var(") and first.lower() not in SYSTEM_FONTS:
                faces.append(first)
    faces = [f for f in dict.fromkeys(faces) if f != "Barlow Condensed" and "@" not in f]
    add("one heading face", faces)
    add("no outside font files", page.external_fonts)
    add("no glow or glass", [s for s, d in rules if "backdrop-filter:blur" in d.replace(" ", "")
                             or re.search(r"background(?:-image)?\s*:[^;]*radial-gradient\([^;]*(?:rgba|hsla?)\(", d)])
    add("no gradient text", [s for s, d in rules if re.search(r"background-clip\s*:\s*text", d)])
    add("text is 12px or more", [f"{s} {px(d):g}px" for s, d in rules if px(d) is not None and 0 < px(d) < 12
                                 and "svg" not in s and ".ctx-" not in s])
    add("no spaced-out capitals", [s for s, d in rules if re.search(r"text-transform\s*:\s*uppercase", d)
                                   and re.search(r"letter-spacing\s*:\s*(?:0?\.(?:0[4-9]|[1-9])\d*em|[1-9])", d)])
    add("no colored stripe on a side", [s for s, d in rules if re.search(r"border-left\s*:\s*[3-9]px solid (?!transparent)", d)])
    add("nothing moves forever", [s for s, d in rules if re.search(r"animation[^;]*infinite", d) and "spin" not in d])
    add("focus stays visible", [s for s, d in rules if ":not(:focus-visible)" not in s and re.search(r"outline\s*:\s*(?:none|0)\b", d) and "main" not in s and not re.search(r"\bh[1-6]$", s)
                                and not re.search(r"border(?:-color|-bottom-color)?\s*:|box-shadow\s*:", d)
                                and not any(s.replace(":focus", "") in s2 and ":focus" in s2 and "border" in d2 for s2, d2 in rules)])
    add("no emoji in buttons and headings", [t[:60] for _n, a, t in page.controls if not {"data-star", "data-venue", "data-filter-venue"} & set(a) and
                                             not re.search(r"theme-toggle|theme-pill|home-theme", (a.get("class") or "")) and   # the owner's pick
                                             "http" not in (a.get("href") or "") and
                                             EMOJI.search("".join(c for c in t if c not in KEPT_SIGNS))]
        + [t[:60] for _l, t in page.headings if _l < 3 and EMOJI.search("".join(c for c in t if c not in KEPT_SIGNS))])
    add("no arrows on buttons", [t[:60] for _n, a, t in page.controls if t.endswith("\u2192") and len(t) > 2
                               and "week-next" not in (a.get("id") or "")])
    add("no long dash in our words", [t[:80] for _l, t in page.headings if _l < 3 and "\u2014" in t])
    levels = [lv for lv, _t in page.headings]
    add("one main heading", [f"{levels.count(1)} h1"] if levels.count(1) != 1 else [])
    add("pictures say what they are", [f"{page.unlabelled} without alt"] if page.unlabelled else [])
    return out


def main(argv):
    as_json = "--json" in argv
    root = next((a.split("=", 1)[1] for a in argv if a.startswith("--root=")), ROOT)
    pages = [a for a in argv if not a.startswith("--")] or [p for p in KEY_PAGES if os.path.exists(os.path.join(root, p))]
    found = {p: check(os.path.join(root, p)) for p in pages}
    if as_json:
        print(json.dumps(found, indent=1, ensure_ascii=False))
        return 0
    totals = {}
    for p, rules in found.items():
        print(f"\n{p}: {'nothing to fix' if not rules else ''}")
        for rule, items in rules.items():
            totals[rule] = totals.get(rule, 0) + len(items)
            print(f"  {rule}: {len(items)}  ({'; '.join(items[:3])[:150]}{', ...' if len(items) > 3 else ''})")
    print("\nAll pages: " + (", ".join(f"{r} {n}" for r, n in sorted(totals.items(), key=lambda x: -x[1])) or "nothing to fix"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
