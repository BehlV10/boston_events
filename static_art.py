"""Addresses for the banner art. Pages use the WebP copy that sits next to each JPEG (about a quarter of the
size, same picture), and the address changes only when the picture does, so browsers can keep it (see _headers).
The JPEGs stay as the originals: after changing one, run  python3 static_art.py  to redo the copies.
"""
import glob
import hashlib
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
QUALITY = 84


def webp_of(rel):
    """banner.jpg -> banner.webp when that copy exists, else the path unchanged."""
    copy = os.path.splitext(rel)[0] + ".webp"
    return copy if os.path.exists(os.path.join(ROOT, copy)) else rel


def art_url(rel):
    """The path to put in a page, with ?v=<hash of the file>. (A file's date is the checkout's date in a
    GitHub build, so dating it made every visitor download the same picture again after each deploy.)"""
    rel = webp_of(rel)
    try:
        with open(os.path.join(ROOT, rel), "rb") as f:
            return f"{rel}?v={hashlib.sha1(f.read()).hexdigest()[:10]}"
    except OSError:
        return rel


def originals():
    found = glob.glob(os.path.join(ROOT, "banner*.jpg")) + glob.glob(os.path.join(ROOT, "static", "holidays", "*.jpg"))
    return sorted(os.path.relpath(p, ROOT).replace(os.sep, "/") for p in found)


def make_copies():
    from PIL import Image
    for rel in originals():
        src, out = os.path.join(ROOT, rel), os.path.join(ROOT, os.path.splitext(rel)[0] + ".webp")
        Image.open(src).convert("RGB").save(out, "WEBP", quality=QUALITY, method=6)
        print(f"{rel}: {os.path.getsize(src) // 1000} KB -> {os.path.getsize(out) // 1000} KB")


if __name__ == "__main__":
    make_copies()
