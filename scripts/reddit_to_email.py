#!/usr/bin/env python3
"""Turn a Reddit roundup post (reddit/*.md) into the body of the weekly email.

The email carries the post's own words: the same picks, links, times, prices and the
hand-written notes from highlights.json. Only Reddit-only wording changes: the title comment
becomes the subject line, "add anything I missed below" becomes "reply to this email", and a
short forward/sign-up line is added at the end. Nothing is written or summarized by a model.

    python3 scripts/reddit_to_email.py reddit/week-of-2026-11-30.md          # write email/week-of-2026-11-30.html
    python3 scripts/reddit_to_email.py reddit/week-of-2026-11-30.md --copy   # ...and copy the HTML to the clipboard

The roundup scripts call write_email() themselves, so each new post gets an email version too.
Paste the HTML into the email's rich text module (Advanced > Source code) in HubSpot, set the
subject and preview text it prints, and send yourself a test before sending to the list.
"""
import os
import re
import subprocess
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- Per-site settings (the NYC copy of this file differs only here) ---
NEWSLETTER = "Wicked Boston Events Weekly"
SITE_URL = "https://www.wickedbostonevents.com/"
ACCENT = "#2563eb"
# ---

GMAIL_CLIP_BYTES = 102 * 1024   # Gmail hides everything after ~102KB ("[Message clipped]")
SIZE_WARN_BYTES = 75 * 1024     # leave room for HubSpot's own template and footer

_REPLY_LINE = "Know something we missed? Just hit reply and tell us."
# Sentences that only make sense on Reddit ("add anything I missed below", "drop it in the comments")
_REDDIT_ASK = re.compile(r"[^.!?]*\b(?:below|in the comments|comment|upvote)\b[^.!?]*[.!?]", re.I)


def _inline(text):
    t = escape(text, quote=False)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}" style="color:{ACCENT};">{m.group(1)}</a>', t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", t)
    return t


def _emailify(line):
    """Swap Reddit-only asks for an email one; everything else is kept word for word."""
    if not _REDDIT_ASK.search(line):
        return line
    return _REDDIT_ASK.sub("", line).rstrip() + " " + _REPLY_LINE


def split_post(md):
    """(title, body) from a post whose first line is <!-- Title: ... --> or a # heading."""
    m = re.match(r"\s*<!--\s*Title:\s*(.*?)\s*-->\s*", md, re.S) or re.match(r"\s*#\s+(.+?)\n+", md)
    if m:
        return m.group(1).strip(), md[m.end():]
    return "", md


H2 = 'style="font-size:18px;margin:26px 0 8px;padding-bottom:4px;border-bottom:2px solid #eee;"'
H3 = 'style="font-size:16px;margin:20px 0 6px;"'
UL = 'style="margin:0 0 12px;padding-left:20px;"'
LI = 'style="margin:0 0 9px;line-height:1.45;"'
NOTE = 'style="color:#555;"'


def body_to_html(body):
    """The Markdown the roundup scripts write: bold-only lines and ##/### as headings, * and -
    bullets with an indented note line, ---, paragraphs, links, bold and italics."""
    out, in_list = [], False
    for raw in body.split("\n"):
        line = raw.rstrip()
        if raw.startswith("  ") and in_list and line.strip():
            out[-1] = out[-1][:-5] + f'<br><span {NOTE}>{_inline(line.strip())}</span></li>'
            continue
        is_item = line.startswith(("* ", "- "))
        if in_list and not is_item:
            out.append("</ul>")
            in_list = False
        stripped = line.strip()
        if is_item:
            if not in_list:
                out.append(f"<ul {UL}>")
                in_list = True
            out.append(f"<li {LI}>{_inline(line[2:].strip())}</li>")
        elif re.fullmatch(r"\*\*[^*]+\*\*", stripped) or line.startswith("## "):
            text = stripped.strip("*") if stripped.startswith("**") else line[3:]
            out.append(f"<h2 {H2}>{_inline(text)}</h2>")
        elif line.startswith("### "):
            out.append(f"<h3 {H3}>{_inline(line[4:])}</h3>")
        elif line.startswith("# "):
            continue  # the post title; the email has its own subject line
        elif stripped == "---":
            out.append('<hr style="border:0;border-top:1px solid #ddd;margin:24px 0;">')
        elif stripped:
            out.append(f"<p>{_inline(_emailify(stripped))}</p>")
    if in_list:
        out.append("</ul>")
    out.append(f'<p style="color:#555;">Enjoying {escape(NEWSLETTER)}? Forward it to a friend; they can sign up at '
               f'<a href="{SITE_URL}newsletter/" style="color:{ACCENT};">{SITE_URL.split("//")[1]}newsletter</a>.</p>')
    return "\n".join(out)


def _plain(md_line):
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", md_line)
    return re.sub(r"[*_]", "", t).strip()


def subject_and_preview(title, body):
    """Subject = the post title minus a trailing list (': concerts, comedy & more'); preview = the intro's first sentence."""
    subject = re.sub(r":\s+[^:·]*,[^:·]*$", "", re.sub(r"\s+·\s+[^·]*$", "", title)) if title else NEWSLETTER
    intro = next((_plain(l) for l in body.split("\n") if l.strip() and not l.startswith(("*", "#", "-"))), "")
    intro = re.sub(r"^Hi [^!]+!\s*", "", intro)
    preview = re.split(r"(?<=[.!?])\s", intro, maxsplit=1)[0]
    return subject, preview


def write_email(md_path, out_dir=None):
    """Write email/<name>.html next to the reddit/ folder; returns (html_path, subject, preview, size)."""
    with open(md_path, encoding="utf-8") as f:
        title, body = split_post(f.read())
    html = body_to_html(body)
    subject, preview = subject_and_preview(title, body)
    out_dir = out_dir or os.path.join(ROOT, "email")
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.splitext(os.path.basename(md_path))[0]
    html_path = os.path.join(out_dir, f"{name}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(html)
    with open(os.path.join(out_dir, f"{name}.txt"), "w", encoding="utf-8") as f:
        f.write(f"Subject: {subject}\nPreview text: {preview}\n")
    size = len(html.encode("utf-8"))
    return html_path, subject, preview, size


def report(md_path):
    html_path, subject, preview, size = write_email(md_path)
    print(f"Email:   {html_path} ({size / 1024:.0f}KB)")
    print(f"Subject: {subject}")
    print(f"Preview: {preview}")
    if size > SIZE_WARN_BYTES:
        print(f"WARNING: over {SIZE_WARN_BYTES // 1024}KB; with HubSpot's template Gmail may clip it at "
              f"{GMAIL_CLIP_BYTES // 1024}KB. Trim some picks from the post before sending.")
    return html_path


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit(__doc__)
    html_path = report(args[0])
    if "--copy" in sys.argv:
        with open(html_path, encoding="utf-8") as f:
            subprocess.run(["pbcopy"], input=f.read().encode("utf-8"), check=True)
        print("Copied the HTML to the clipboard.")


if __name__ == "__main__":
    main()
