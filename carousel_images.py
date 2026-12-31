"""Small copies of the carousel pictures, made while the site is built.

The guides' featured cards showed each venue's own picture straight from its site: some are 3 MB posters for a
245-pixel card, and some hosts are slow or refuse other sites. localize() runs after the pages are written:
it downloads each picture once, saves a small WebP under carousel/ and points the cards at that copy. A picture that
can't be fetched keeps its original address, and the card's own fallback covers it if that fails too.

carousel/ is ignored by git and stays between builds, so a build only fetches the pictures that are new.
"""
import glob
import hashlib
import io
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from html import escape, unescape
from urllib.parse import urlparse

DIR = "carousel"
WIDTH, HEIGHT, QUALITY = 520, 320, 74   # a card's picture is 245 x 150, so this is sharp on a phone's screen
TOP = 0.12                              # the home page's picks are cut closer to the top, so a tall photo of a person keeps the head
MAX_BYTES = 12_000_000
LEAD_WIDTH = 400                        # a picture at least this wide may lead the home page's picks (a small logo looks blurred there)
BUDGET_SECS = 150                       # the rest of the pictures keep their own address until the next build
KEEP_DAYS = 45
_STRIP_RE = re.compile(r'( data-img=")(https?://[^"]+)(")')   # the home page's picks (picks_strip.py)
_IMG_RE = re.compile(r'(<(?:a|div) class="ch-feat-media"[^>]*><img src=")(https?://[^"]+)(")')


def _name(url, top=False):
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16] + ("-top.webp" if top else ".webp")


def shrink(data, top=False):
    """WebP bytes, cropped to the card's shape from the top-middle, or None when it isn't a usable picture."""
    width, height = WIDTH, HEIGHT
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width < 80 or im.height < 60 or im.width * im.height > 80_000_000:
                return None
            im.draft("RGB", (width * 2, height * 2))
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                back = Image.new("RGBA", im.size, (21, 24, 34, 255))
                im = Image.alpha_composite(back, im)
            im = im.convert("RGB")
            w, h = min(width, im.width), min(height, im.height)
            if w / h > width / height:
                w = round(h * width / height)
            else:
                h = round(w * height / width)
            im = ImageOps.fit(im, (w, h), Image.LANCZOS, centering=(0.5, TOP if top else 0.35))
            out = io.BytesIO()
            im.save(out, "WEBP", quality=QUALITY, method=4)
            return out.getvalue()
    except Exception:  # noqa: BLE001 - not a picture Pillow can read
        return None


def _fetch(url, path, deadline):
    import requests

    if time.time() > deadline:
        return False
    try:
        with requests.get(url, timeout=(5, 10), stream=True, headers={
                "User-Agent": "Mozilla/5.0 (compatible; site-image-cache)", "Accept": "image/*"}) as resp:
            if resp.status_code != 200 or not resp.headers.get("Content-Type", "image/").startswith("image/"):
                return False
            data = b""
            for chunk in resp.iter_content(65536):
                data += chunk
                if len(data) > MAX_BYTES:
                    return False
    except Exception:  # noqa: BLE001 - the card keeps the original address
        return False
    small = shrink(data, path.endswith("-top.webp"))
    if not small:
        return False
    with open(path + ".tmp", "wb") as f:
        f.write(small)
    os.replace(path + ".tmp", path)
    return True


def localize(base_dir, budget=BUDGET_SECS):
    """Point the featured cards of every <guide>/index.html under base_dir, and the home page's picks (index.html
    and its later days), at small local copies.
    Returns the copies in use. Two pictures at a time from any one host."""
    from threading import Semaphore

    try:
        import PIL  # noqa: F401
    except ImportError:
        print("Pillow not installed; carousel pictures stay on their own sites")
        return []
    root = os.path.join(base_dir, DIR)
    os.makedirs(root, exist_ok=True)
    pages, urls = {}, {}
    home = [p for name in ("index.html", "deferred_days*.html", "days/*.html") for p in sorted(glob.glob(os.path.join(base_dir, name)))]
    # (pattern, address of the copies from that page)
    kind = {**{p: (_IMG_RE, f"../{DIR}") for p in glob.glob(os.path.join(base_dir, "*", "index.html"))}, **{p: (_STRIP_RE, DIR) for p in home}}
    for page, (rx, _to) in kind.items():
        with open(page, encoding="utf-8") as f:
            html = f.read()
        found = [unescape(m.group(2)) for m in rx.finditer(html)]
        if found:
            pages[page] = html
            urls.update(dict.fromkeys((u, rx is _STRIP_RE) for u in found))
    deadline, gates = time.time() + budget, {}
    for u, _top in urls:
        gates.setdefault(urlparse(u).netloc, Semaphore(2))

    def one(key):   # (address, cut near the top?)
        u, path = key[0], os.path.join(root, _name(*key))
        if os.path.exists(path):
            os.utime(path)
            return key, True
        with gates[urlparse(u).netloc]:
            return key, _fetch(u, path, deadline)

    with ThreadPoolExecutor(max_workers=16) as pool:
        ok = dict(pool.map(one, urls))
    for page, html in pages.items():
        rx, to = kind[page]

        def wide(key):
            from PIL import Image

            try:
                with Image.open(os.path.join(root, _name(*key))) as im:
                    return im.width >= LEAD_WIDTH
            except OSError:   # an unreadable copy never stops the build
                return False

        def small(m):
            key = (unescape(m.group(2)), rx is _STRIP_RE)
            return m.group(1) + (f"{to}/{_name(*key)}" if ok.get(key) else escape(key[0])) + m.group(3) \
                + (' data-wide="1"' if key[1] and ok.get(key) and wide(key) else "")

        new = rx.sub(small, html)
        if new != html:
            with open(page, "w", encoding="utf-8") as f:
                f.write(new)
    old = time.time() - KEEP_DAYS * 86400
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if name.endswith(".tmp") or os.path.getmtime(path) < old:
            os.remove(path)
    used = [os.path.join(root, _name(*key)) for key, good in ok.items() if good]
    print(f"Carousel pictures: {len(used)} of {len(urls)} shrunk ({sum(map(os.path.getsize, used)) // 1024:,} KB)")
    return used
