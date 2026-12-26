import json, os, sys
sys.path.insert(0, os.getcwd())
import server, template, venue_pages
evs = server._hub_events(json.load(open("events.json"))["venues"]); venue_pages.venue_index(evs)
for slug in ("edm", "dance-parties", "comedy", "music"):
    x = {}; os.makedirs("/tmp/site/" + slug, exist_ok=True)
    x["index.html"] = template.render_hub_page(slug, evs, extra_files=x)
    for n, t in x.items(): open(f"/tmp/site/{slug}/{n}", "w").write(t)
