"""One-off check: the homepage's first screen with the JPEG banners and with the WebP copies."""
import base64, io, json, os, re, subprocess, sys
sys.path.insert(0, os.getcwd())
from PIL import Image, ImageChops, ImageStat
from static_art import art_url
page = open("index.html", encoding="utf-8").read()
swap = lambda m: "url('%s')" % art_url(m.group(1))
after, n = re.subn(r"url\('((?:banner|static/holidays/)[\w/]*\.jpg)(?:\?v=\d+)?'\)", swap, page)
open("chk_before.html", "w", encoding="utf-8").write(page); open("chk_after.html", "w", encoding="utf-8").write(after)
print("addresses swapped", n)
subprocess.run(["node", "banner_check/shoot.mjs"], check=True)
for theme in ("light", "classic", "indie", "anime", "christmas", "newyearseve", "newyear", "halloween"):
    for size in ("phone", "desktop"):
        a, b = (Image.open(f"shots/{k}-{theme}-{size}.png").convert("RGB") for k in ("before", "after"))
        d = ImageChops.difference(a, b); g = d.convert("L").point(lambda v: 255 if v > 24 else 0)
        print("DIFF", theme, size, a.size, "mean %.2f" % (sum(ImageStat.Stat(d).mean) / 3), "max", max(x[1] for x in d.getextrema()), "pixels off by more than 24:", g.histogram()[255])
        if theme in ("light", "christmas"):
            for k, im in (("before", a), ("after", b)):
                buf = io.BytesIO(); im.save(buf, "JPEG", quality=88); s = base64.b64encode(buf.getvalue()).decode()
                for i in range(0, len(s), 4000): print(f"IMG {k}-{theme}-{size} {s[i:i+4000]}")
