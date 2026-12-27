"""The guides that used to be plain lists (/this-weekend/, /cambridge/, /jazz/, /trivia/...), on the shared
layout of /comedy/ and /music/ (comedy_hub.py): featured row, search, dates, city, type, free, Near me, map
and "load more". Each entry here is a PROFILES entry for comedy_hub, built from a short spec.

Also the site-wide list of guides by topic (GUIDE_GROUPS, the More menu) and which guides link to which
(RELATED, the "Keep exploring" cards).
"""
import re
from html import escape

import genre_hubs
import line_icons

# (key, label, icon) by home-page category; the last is the catch-all
_KIND_BY_BUCKET = {
    "Music & nightlife": "music", "Stage": "stage", "Arts & culture": "arts", "Games & trivia": "games", "Play": "outdoors",
    "Outdoors & active": "outdoors", "Food & drink": "food", "Food & Drink": "food", "Markets & Festivals": "markets",
    "Tech & Startups": "tech", "Kids & Family": "kids",
}
_KIND_BY_CAT = {"comedy": "stage", "theater": "stage", "food": "food", "markets": "markets", "gaming": "games", "games": "games", "trivia": "games"}
_KINDS = (("music", "Music & nightlife", "music"), ("stage", "Theater & comedy", "ticket"), ("arts", "Arts, books & film", "palette"),
          ("games", "Games & trivia", "dice"), ("outdoors", "Outdoors & active", "tree"), ("food", "Food & drink", "glass"),
          ("markets", "Markets & festivals", "bag"), ("tech", "Tech & startups", "laptop"), ("kids", "Kids & family", "balloon"),
          ("community", "Community", "spark"))


def _kind_of(e):
    from scrapers import category_bucket
    from template import _effective_category
    cat = _effective_category(e)
    if cat in _KIND_BY_CAT:
        return _KIND_BY_CAT[cat]
    return _KIND_BY_BUCKET.get(category_bucket(cat or "other"), "community")


def _by_title(*rules, venue=False):
    """style_of from (key, regex) pairs: the first that matches the title, else the last style."""
    compiled = [(k, re.compile(rx, re.I)) for k, rx in rules]

    def style(e):
        text = f"{e.get('title') or e.get('name') or ''} {e.get('category') or ''}" + (f" {e.get('venue') or ''}" if venue else "")
        return next((k for k, rx in compiled if rx.search(text)), "other")
    return style


_talk_kind = _by_title(("museum", r"\b(gallery talk|artist talk|curator|museum|exhibition)"), ("panel", r"\b(panel|debate|forum|symposium|in conversation|conversation with)"),
                       ("science", r"\b(science|scien|astronom|physics|history|archaeolog|climate|brain|nature)"))
_BAR_TALK_SERIES = (("tap", re.compile(r"(?i)\blectures? on tap\b")), ("after5", re.compile(r"(?i)\bafter ?5 ?(?:boston|society)\b")),
                    ("astro", re.compile(r"(?i)\bastronomy on tap\b")),
                    ("pub", re.compile(r"(?i)\b(?:tavern talk|science by the pint|pint of science|binge thinking|nerd nite|profs (?:and|&) pints|(?:science|history) on tap)\b")))
_BAR_RE = re.compile(r"(?i)\b(?:brewing|brewery|taproom|beer hall|pub|tavern)\b")


def _talk_style(e):
    """Talks in bars by series, then any other talk at a bar, then the kind of talk."""
    title = e.get("title") or e.get("name") or ""
    series = next((k for k, rx in _BAR_TALK_SERIES if rx.search(title)), None)
    return series or ("pub" if _BAR_RE.search(e.get("venue") or "") else _talk_kind(e))


def _genre_of(e):
    from comedy_hub import _music_style
    return _music_style(e)


def _lgbtq_style(e):
    title, cat = (e.get("title") or e.get("name") or ""), (e.get("category") or "")
    if re.search(r"(?i)\bdrag\b|burlesque|\bqueens?\b", title):
        return "drag"
    if cat in ("clubbing", "party", "music", "dance"):
        return "party"
    if cat in ("comedy", "theater", "stage", "film"):
        return "stage"
    return "other"


# slug -> settings; the heading and the line under it come from template.HUBS. accent: button colour (white text on it passes 4.5:1); glow: hero tint.
_TIME = dict(styles=_KINDS, style_of=_kind_of, style_title="Category", accent="#2563eb", glow="59,130,246",
             search="Shows, venues, neighborhoods…")
SPECS = {
    "today": {**_TIME, "eyebrow": "Worth going out for today"},
    "cambridge-events-tonight": {**_TIME, "eyebrow": "Worth going out for tonight", "accent": "#be185d", "glow": "236,72,153"},
    "this-weekend": {**_TIME, "eyebrow": "The weekend's big ones"},
    "free-this-weekend": {**_TIME, "eyebrow": "Free this weekend", "accent": "#047857", "glow": "16,185,129"},
    "boston": {**_TIME, "eyebrow": "Big this week in Boston"},
    "cambridge": {**_TIME, "eyebrow": "Big this week in Cambridge", "accent": "#be185d", "glow": "236,72,153"},
    "somerville": {**_TIME, "eyebrow": "Big this week in Somerville", "accent": "#b45309", "glow": "245,158,11"},
    "live-music-somerville": dict(
        styles=(("rock_indie", "Rock & indie", "music"), ("jazz_blues", "Jazz & blues", "music"), ("electronic", "Electronic & club", "music"),
                ("folk_trad", "Folk & trad", "music"), ("classical", "Classical", "music"), ("other", "Other live music", "music")),
        style_of=_genre_of, style_title="Genre", accent="#6d4aff", glow="109,74,255", search="Artists, venues…",
        eyebrow="Big shows coming up", noun="shows", unit="shows"),
    "board-games": dict(
        styles=(("trivia", "Trivia & bingo", "dice"), ("board", "Board & card games", "dice"), ("chess", "Chess", "dice"),
                ("rpg", "D&D & tabletop", "dice"), ("other", "Other game nights", "dice")),
        style_of=_by_title(("trivia", r"\b(trivia|quiz|bingo|jeopardy)"), ("chess", r"\bchess"), ("rpg", r"(\bd ?& ?d\b|dungeons|warhammer|rpg|role[- ]?play|tabletop)"),
                           ("board", r"\b(board|card|game night|mahjong|mah jongg|magic|pok[eé]mon|catan|scrabble|bridge|poker|dominoes|gaming)")),
        style_title="Game", accent="#6d28d9", glow="139,92,246", search="Trivia, chess, game cafés…", eyebrow="Game nights coming up", noun="game nights", unit="nights"),
    "trivia": dict(
        styles=(("bingo", "Bingo & music trivia", "music"), ("theme", "Themed trivia", "film"), ("other", "Pub trivia", "dice")),
        style_of=_by_title(("bingo", r"\b(bingo|name that tune|music trivia)"),
                           ("theme", r"(\btrivia\s*:|: ?[\w' ]+trivia|\b(harry potter|taylor|swift|office|friends|disney|star wars|holiday|christmas|movie|film|tv|90s|80s|seinfeld|simpsons|marvel|sports)\b)")),
        style_title="Type", accent="#6d28d9", glow="139,92,246", search="Bars, hosts, themes…", eyebrow="Themed nights coming up", noun="trivia nights", unit="nights", place="bar"),
    "goth": dict(
        styles=(("goth", "Goth & darkwave", "music"), ("industrial", "Industrial & EBM", "music"), ("postpunk", "Post-punk & new wave", "music"), ("other", "Other dark nights", "moon")),
        style_of=_by_title(("industrial", r"\b(industrial|ebm)"), ("postpunk", r"\b(post[- ]?punk|new wave|minimal synth)"),
                           ("goth", r"\b(goth|darkwave|coldwave|deathrock|crypt|xmortis|chamber|vampire)")),
        style_title="Sound", accent="#7e22ce", glow="126,34,206", search="Bands, DJs, clubs…", eyebrow="Dark nights ahead", noun="nights", unit="nights"),
    "metal": dict(
        styles=(("metal", "Metal", "music"), ("punk", "Punk", "music"), ("hardcore", "Hardcore & emo", "music"), ("shoegaze", "Shoegaze & noise", "music"), ("other", "Other heavy shows", "music")),
        style_of=_by_title(("shoegaze", r"\b(shoegaze|noise rock)"), ("hardcore", r"\b(hardcore|emo|screamo)"), ("punk", r"\bpunk"),
                           ("metal", r"\b(metal|doom|thrash|sludge|grindcore|deathcore|stoner)")),
        style_title="Sound", accent="#b91c1c", glow="185,28,28", search="Bands, venues…", eyebrow="Loud and coming up", noun="shows"),
    "rock": dict(
        styles=genre_hubs.styles("rock"), style_of=genre_hubs.style_of("rock"),
        style_title="Sound", accent="#c2410c", glow="249,115,22", search="Bands, venues…", eyebrow="Big shows & picks", noun="shows", unit="shows",
        rooms=("td garden", "mgm music hall", "house of blues", "roadrunner", "paradise rock", "brighton music hall", "sinclair", "wang theatre", "wilbur", "chevalier", "palladium")),
    "folk": dict(
        styles=genre_hubs.styles("folk"), style_of=genre_hubs.style_of("folk"),
        style_title="Style", accent="#4d7c0f", glow="132,204,22", search="Artists, sessions, pubs…", eyebrow="Concerts coming up", noun="shows & sessions", unit="shows", place="venue",
        rooms=("td garden", "mgm music hall", "house of blues", "roadrunner", "paradise rock", "sinclair", "wilbur", "city winery", "somerville theatre", "passim", "back room")),
    "jazz": dict(
        styles=(("blues", "Blues", "music"), ("latin", "Latin jazz", "music"), ("big", "Big band & swing", "music"), ("vocal", "Vocalists", "mic"), ("brunch", "Jazz brunch", "glass"), ("other", "Jazz", "music")),
        style_of=_by_title(("brunch", r"\bbrunch"), ("blues", r"\bblues"), ("latin", r"\b(latin|afro[- ]?cuban|bossa|brazil|salsa)"), ("big", r"\b(big band|orchestra|swing)"), ("vocal", r"\b(sings|vocal|singer)")),
        style_title="Style", accent="#1d4ed8", glow="37,99,235", search="Musicians, clubs…", eyebrow="On the stand", noun="sets", unit="sets", place="club",
        rooms=("scullers", "regattabar", "berklee performance", "city winery", "sanders theatre", "jordan hall", "symphony hall")),
    "classical": dict(
        styles=(("opera", "Opera & choral", "ticket"), ("orch", "Orchestra", "music"), ("chamber", "Chamber & recitals", "music"), ("other", "Other classical", "music")),
        style_of=_by_title(("opera", r"\b(opera|choral|choir|chorus|messiah|carol|singers|vocal|cantata|oratorio)"), ("orch", r"\b(symphon|orchestra|philharmonic|concerto)"),
                           ("chamber", r"\b(chamber|quartet|trio|quintet|recital|sonata|piano|violin|cello|organ)")),
        style_title="Type", accent="#92400e", glow="217,119,6", search="Composers, halls, ensembles…", eyebrow="In the big halls", noun="concerts", unit="concerts", place="hall",
        rooms=("symphony hall", "jordan hall", "sanders theatre", "opera house", "longy", "calderwood", "trinity church", "old south", "emmanuel church", "king's chapel")),
    "latin": dict(
        styles=(("reggaeton", "Reggaeton & perreo", "music"), ("salsa", "Salsa & bachata", "people"), ("jazz", "Latin jazz", "music"), ("cumbia", "Cumbia & merengue", "music"), ("other", "Other Latin nights", "music")),
        style_of=_by_title(("reggaeton", r"\b(reggaeton|perreo|dembow|bad bunny)"), ("jazz", r"\blatin jazz"), ("salsa", r"\b(salsa|bachata)"), ("cumbia", r"\b(cumbia|merengue)")),
        style_title="Style", accent="#be123c", glow="225,29,72", search="DJs, clubs, styles…", eyebrow="Nights coming up", noun="nights", unit="nights", place="club"),
    "dance": dict(
        styles=(("salsa", "Salsa & bachata", "people"), ("swing", "Swing & lindy hop", "people"), ("tango", "Tango", "people"), ("zouk", "Kizomba & zouk", "spark"),
                ("folk", "Contra, square & folk", "music"), ("ballroom", "Ballroom & line", "people"), ("other", "Other dance nights", "music")),
        style_of=_by_title(("salsa", r"\b(salsa|bachata|mambo|cumbia)"), ("swing", r"\b(swing|lindy|westie|balboa|shag)"), ("tango", r"\b(tango|milonga)"), ("zouk", r"\b(kizomba|zouk)"),
                           ("folk", r"\b(contra|square|folk|ceili|ceilidh|scottish|irish|english country|israeli)"), ("ballroom", r"\b(ballroom|waltz|line danc|two[- ]?step|hustle)")),
        style_title="Dance", accent="#be185d", glow="236,72,153", search="Styles, studios, socials…", eyebrow="Socials coming up", noun="dances", unit="dances"),
    "karaoke": dict(
        styles=(("karaoke", "Karaoke", "mic"), ("poetry", "Poetry & spoken word", "book"), ("sing", "Sing-alongs", "music"), ("other", "Open mics", "mic")),
        style_of=_by_title(("karaoke", r"\bkaraoke"), ("poetry", r"\b(poet|spoken word|slam)"), ("sing", r"\bsing[- ]?along")),
        style_title="Type", accent="#a21caf", glow="192,38,211", search="Bars, hosts…", eyebrow="Get on stage", noun="nights", unit="nights", place="bar"),
    "book": dict(
        styles=(("poetry", "Poetry", "book"), ("club", "Book clubs", "people"), ("story", "Storytelling", "mic"), ("other", "Author talks & readings", "book")),
        style_of=_by_title(("poetry", r"\b(poet|spoken word)"), ("club", r"\b(book club|book group|reading group|book discussion|silent book)"), ("story", r"\b(storytell|story slam|the moth)")),
        style_title="Type", accent="#0f766e", glow="20,184,166", search="Authors, bookstores…", eyebrow="Author nights coming up", noun="book events", place="bookstore"),
    "talks": dict(
        styles=(("tap", "Lectures on Tap", "glass"), ("after5", "After 5 Society", "glass"), ("astro", "Astronomy on Tap", "glass"), ("pub", "Other talks in bars", "glass"),
                ("panel", "Panels & debates", "people"), ("museum", "Gallery & museum talks", "palette"), ("science", "Science & history", "spark"), ("other", "Lectures & talks", "mic")),
        style_of=_talk_style,
        style_title="Type", accent="#0f766e", glow="20,184,166", search="Topics, speakers, places…", eyebrow="Talks coming up", noun="talks", unit="talks"),
    "art": dict(
        styles=(("opening", "Openings & parties", "glass"), ("tour", "Tours & talks", "mic"), ("draw", "Drawing & open studios", "palette"), ("other", "Exhibitions & events", "palette")),
        style_of=_by_title(("opening", r"\b(opening|reception|vernissage|party|first (friday|saturday))"), ("draw", r"\b(draw|sketch|open studio)"), ("tour", r"\b(tour|talk|lecture|curator|walk)")),
        style_title="Type", accent="#be123c", glow="244,63,94", search="Artists, museums, galleries…", eyebrow="Openings and big shows", noun="art events", place="museum or gallery",
        rooms=("museum of fine arts", "mfa boston", "ica", "institute of contemporary art", "gardner museum", "harvard art museums", "mit list", "peabody essex", "decordova")),
    "crafts": dict(
        styles=(("clay", "Pottery & clay", "palette"), ("fiber", "Knitting, sewing & fiber", "palette"), ("paint", "Painting & drawing", "palette"), ("print", "Print, paper & books", "palette"),
                ("flower", "Flowers, wreaths & candles", "spark"), ("other", "Other workshops", "spark")),
        style_of=_by_title(("clay", r"\b(potter|ceramic|clay|wheel)"), ("fiber", r"\b(knit|crochet|sew|embroid|weav|quilt|macram|textile|yarn|felt)"), ("paint", r"\b(paint|watercolor|draw)"),
                           ("print", r"\b(print|linocut|bookbind|calligraph|origami|collage|paper|zine|card)"), ("flower", r"\b(flower|floral|wreath|candle|terrarium|soap)")),
        style_title="Craft", accent="#b45309", glow="245,158,11", search="Pottery, knitting, studios…", eyebrow="Make something", noun="workshops", unit="workshops", place="studio"),
    "fitness": dict(
        styles=(("yoga", "Yoga & pilates", "ball"), ("run", "Running", "ball"), ("hike", "Hikes & walks", "tree"), ("bike", "Cycling", "ball"), ("water", "On the water", "wave"), ("other", "Workouts & sports", "spark")),
        style_of=_by_title(("yoga", r"\b(yoga|pilates|tai chi|meditat|stretch)"), ("run", r"\b(run|5k|10k|marathon)"), ("bike", r"\b(bike|cycl|ride)"), ("water", r"\b(kayak|row|paddle|swim)"),
                           ("hike", r"\b(hik|walk|trail|bird)")),
        style_title="Type", accent="#15803d", glow="34,197,94", search="Yoga, runs, parks…", eyebrow="Get moving", noun="activities", unit="activities"),
    "food-drink": dict(
        styles=(("wine", "Wine", "glass"), ("beer", "Beer & cider", "glass"), ("spirits", "Cocktails & spirits", "glass"), ("cook", "Cooking classes", "people"), ("tour", "Tours & festivals", "people"), ("dinner", "Dinners & brunch", "glass"), ("other", "Other tastings", "glass")),
        style_of=_by_title(("cook", r"\b(cooking|baking|class|workshop|making|lesson)"), ("tour", r"\b(tour|crawl|festival|fest)\b"), ("wine", r"\b(wine|sommelier|champagne)"), ("beer", r"\b(beer|brew|cider|tap)"),
                           ("spirits", r"\b(cocktail|whisk|bourbon|tequila|mezcal|sake|spirits|mixolog|distill|gin|rum)"), ("dinner", r"\b(dinner|brunch|supper|chef|tea|table)")),
        style_title="Type", accent="#9f1239", glow="190,24,93", search="Tastings, chefs, classes…", eyebrow="Tables and tastings", noun="food events"),
    "tech": dict(
        styles=(("ai", "AI", "laptop"), ("hack", "Hackathons & demos", "music"), ("founders", "Startups & investors", "laptop"), ("dev", "Dev & engineering", "laptop"),
                ("web3", "Web3 & crypto", "laptop"), ("other", "Networking & socials", "people")),
        style_of=_by_title(("hack", r"\b(hackathon|hack night|build night|demo night|demo day|buildathon|shipathon|(code|coding) jam|vibe ?cod)"),
                           ("ai", r"\b(ai|artificial intelligence|llms?|gpt|agents?|agentic|machine learning|deep learning|genai|claude|openai|anthropic|rag|mcp)\b"),
                           ("web3", r"\b(web3|crypto|blockchain|ethereum|solana|bitcoin|defi|nft|onchain)"),
                           ("dev", r"\b(developers?|engineers?|engineering|python|javascript|typescript|rust|golang|react|kubernetes|cloud|devops|data|security|cybersecurity|open source|software)\b"),
                           ("founders", r"\b(startups?|founders?|entrepreneurs?|pitch|accelerator|y combinator|gtm|saas|fintech|venture|vc|investors?|angel|fundraising)\b")),
        style_title="Topic", accent="#c2410c", glow="255,90,0", search="AI, startups, hackathons…", eyebrow="Meetups and demos coming up", noun="tech events"),
    "lgbtq": dict(
        styles=(("drag", "Drag & burlesque", "ticket"), ("party", "Parties & music", "music"), ("stage", "Comedy, theater & film", "ticket"), ("other", "Community & more", "people")),
        style_of=_lgbtq_style, style_title="Type", accent="#a21caf", glow="217,70,239", search="Drag, parties, venues…", eyebrow="Out this week", noun="events"),
}


def profiles_for(hubs):
    """{slug: PROFILES entry} in the shape comedy_hub's own entries have, for template.HUBS."""
    out = {}
    for slug, s in SPECS.items():
        hub = hubs[slug]
        time = {"tonight": "today"}.get(hub.get("time_filter"), hub.get("time_filter"))
        noun, unit, place = s.get("noun", "events"), s.get("unit", "events"), s.get("place", "venue")
        out[slug] = {
            "h1": escape(hub["title"]), "sub": hub["subtitle"], "noun": noun, "unit": unit, "place": place,
            "styles": s["styles"], "style_of": s["style_of"], "style_title": s["style_title"],
            "eyebrow": escape(s["eyebrow"]), "feat_label": "featured", "big_rooms": s.get("rooms"), "big_tag": "",
            "feat_price": None, "feat_skip_style": None, "feat_prefer_image": True, "feat_fill": 12, "feat_min": 3,
            "feat_window": 1 if time == "today" else 21,
            "search_ph": s["search"], "venue_title": "Venue", "map_title": "Map",
            "mob": f"Filter {noun}", "fallback_venue": "Greater Boston", "more": "Load more",
            "disclaimer": "Times and prices can change. Check with the venue before you go.",
            "free_lbl": f"Free {noun} only", "soldout_lbl": "Hide sold-out",
            "guide": True, "time": time, "one_area": bool(hub.get("city_filter")), "one_price": bool(hub.get("free_only")),
        }
    return out


def css(slug):
    s = SPECS[slug]
    r, g, b = (int(s["accent"][i:i + 2], 16) for i in (1, 3, 5))
    return (f"body.comedy-hub.ch-{slug} {{ --c-red:{s['accent']}; --c-red-hover:color-mix(in srgb, {s['accent']} 85%, #000); "
            f"--c-accent-rgb:{r},{g},{b}; --nav-accent:{s['accent']}; }}\n"
            f".ch-{slug} .ch-hero {{ background:radial-gradient(ellipse 70% 90% at 50% 0%, rgba({s['glow']},0.32) 0%, "
            f"rgba({s['glow']},0.08) 50%, #0c0e14 100%); }}\n")


# Every guide by topic: the More menu on each subpage. (slug, label)
GUIDE_GROUPS = (
    ("When & where", (("today", "Today"), ("cambridge-events-tonight", "Cambridge tonight"), ("this-weekend", "This weekend"),
                      ("free-this-weekend", "Free this weekend"), ("free", "Free events"), ("boston", "Boston"),
                      ("cambridge", "Cambridge"), ("somerville", "Somerville"), ("neighborhoods", "Neighborhoods"),
                      ("venues", "Venues"), ("things-to-do", "Visitor's guide"))),
    ("Music", (("music", "Live music"), ("live-music-somerville", "Somerville music"), ("rock", "Rock & indie"), ("folk", "Folk, Irish & country"), ("jazz", "Jazz & blues"), ("classical", "Classical & opera"),
               ("metal", "Metal & punk"), ("goth", "Goth & industrial"), ("latin", "Latin nights"), ("edm", "EDM, house & techno"), ("dance-parties", "Dance parties"))),
    ("Going out", (("comedy", "Comedy"), ("theater", "Theater"), ("karaoke", "Karaoke & open mics"), ("trivia", "Trivia nights"), ("board-games", "Games"),
                   ("dance", "Social dance"), ("lgbtq", "LGBTQ+"), ("food-drink", "Food & drink"))),
    ("Arts & ideas", (("exhibitions", "Exhibitions"), ("free-museum-days", "Free museum days"), ("art", "Art events"), ("film", "Film"), ("book", "Books & readings"),
                      ("talks", "Talks & lectures"), ("college", "College events"), ("tech", "Tech & startups"))),
    ("Active & hands-on", (("fitness", "Fitness & outdoors"), ("classes", "Classes"), ("crafts", "Crafts & workshops"), ("markets-festivals", "Markets & festivals"),
                           ("kids-family", "Kids & family"), ("summer-camps", "Summer camps"))),
    ("Picks & seasons", (("highlights", "Highlights"), ("holiday", "Holiday events"))),
)
LABELS = {slug: label for _g, items in GUIDE_GROUPS for slug, label in items}

# "Keep exploring" at the end of each guide: the closest guides first.
RELATED = {
    "today": ("this-weekend", "cambridge-events-tonight", "highlights", "comedy", "music", "free"),
    "cambridge-events-tonight": ("cambridge", "today", "music", "comedy", "book", "this-weekend"),
    "this-weekend": ("free-this-weekend", "highlights", "music", "markets-festivals", "kids-family", "exhibitions"),
    "free-this-weekend": ("this-weekend", "free", "free-museum-days", "markets-festivals", "fitness", "kids-family"),
    "free": ("free-this-weekend", "free-museum-days", "talks", "college", "trivia", "kids-family"),
    "boston": ("neighborhoods", "today", "this-weekend", "theater", "music", "exhibitions"),
    "cambridge": ("cambridge-events-tonight", "neighborhoods", "somerville", "book", "talks", "music"),
    "somerville": ("live-music-somerville", "neighborhoods", "cambridge", "crafts", "comedy", "markets-festivals"),
    "live-music-somerville": ("somerville", "music", "rock", "folk", "jazz", "this-weekend"),
    "music": ("rock", "jazz", "folk", "classical", "metal", "edm"),
    "rock": ("metal", "music", "folk", "live-music-somerville", "goth", "this-weekend"),
    "folk": ("music", "rock", "jazz", "live-music-somerville", "dance", "karaoke"),
    "jazz": ("music", "classical", "folk", "latin", "food-drink", "today"),
    "classical": ("music", "jazz", "college", "theater", "free", "talks"),
    "metal": ("goth", "rock", "live-music-somerville", "dance-parties", "comedy", "this-weekend"),
    "goth": ("metal", "dance-parties", "music", "lgbtq", "karaoke", "this-weekend"),
    "latin": ("dance", "music", "dance-parties", "jazz", "lgbtq", "this-weekend"),
    "dance-parties": ("edm", "latin", "goth", "dance", "lgbtq", "music"),
    "edm": ("dance-parties", "music", "goth", "latin", "lgbtq", "this-weekend"),
    "comedy": ("karaoke", "theater", "trivia", "lgbtq", "today", "this-weekend"),
    "theater": ("comedy", "classical", "film", "lgbtq", "highlights", "this-weekend"),
    "film": ("theater", "talks", "exhibitions", "free", "book", "this-weekend"),
    "karaoke": ("comedy", "trivia", "book", "music", "board-games", "lgbtq"),
    "trivia": ("board-games", "karaoke", "comedy", "free", "food-drink", "today"),
    "board-games": ("trivia", "karaoke", "crafts", "comedy", "tech", "free"),
    "dance": ("latin", "dance-parties", "fitness", "lgbtq", "karaoke", "this-weekend"),
    "lgbtq": ("dance-parties", "comedy", "theater", "karaoke", "dance", "this-weekend"),
    "food-drink": ("markets-festivals", "crafts", "trivia", "jazz", "this-weekend", "free"),
    "art": ("exhibitions", "free-museum-days", "talks", "crafts", "film", "free"),
    "book": ("talks", "karaoke", "art", "film", "free", "crafts"),
    "talks": ("book", "college", "tech", "art", "exhibitions", "free"),
    "tech": ("talks", "college", "board-games", "free", "book", "this-weekend"),
    "college": ("talks", "classical", "free", "tech", "theater", "this-weekend"),
    "crafts": ("art", "food-drink", "markets-festivals", "book", "board-games", "kids-family"),
    "fitness": ("classes", "dance", "free", "this-weekend", "kids-family", "markets-festivals", "trivia"),
    "classes": ("fitness", "dance", "latin", "crafts", "free", "this-weekend"),
    "markets-festivals": ("food-drink", "crafts", "free", "kids-family", "this-weekend", "holiday"),
    "kids-family": ("free-museum-days", "summer-camps", "markets-festivals", "free-this-weekend", "crafts", "fitness"),
    "summer-camps": ("kids-family", "free-museum-days", "fitness", "crafts", "free", "markets-festivals"),
    "holiday": ("markets-festivals", "theater", "classical", "kids-family", "highlights", "this-weekend"),
    "highlights": ("this-weekend", "music", "theater", "comedy", "exhibitions", "free"),
    "exhibitions": ("free-museum-days", "art", "talks", "film", "free", "this-weekend"),
    "venues": ("neighborhoods", "music", "comedy", "theater", "jazz", "exhibitions"),
    "neighborhoods": ("venues", "boston", "cambridge", "somerville", "today", "this-weekend"),
}
_BLURBS = {
    "today": "Everything on today and tonight", "cambridge-events-tonight": "Shows and gigs tonight", "this-weekend": "Friday to Sunday", "free-this-weekend": "No ticket needed",
    "free": "Concerts, talks, libraries and more", "boston": "The next seven days", "cambridge": "Harvard to Kendall, this week", "somerville": "Davis to Assembly, this week",
    "live-music-somerville": "Bands from Davis to Union Square", "music": "Concerts at rooms big and small", "rock": "Club gigs and arena tours", "folk": "Sessions, songwriters, bluegrass", "jazz": "Tonight's sets, club by club", "classical": "Orchestras, recitals and opera",
    "metal": "Metal, punk and hardcore", "goth": "Darkwave, industrial, post-punk", "latin": "Reggaeton, salsa, cumbia", "edm": "House, techno, bass and trance", "dance-parties": "Every club night, on a map",
    "comedy": "Stand-up, improv and open mics", "theater": "Broadway tours, plays and deals", "karaoke": "Karaoke, open mics, poetry", "trivia": "Bar trivia every night",
    "board-games": "Board games, chess, tabletop", "dance": "Salsa, swing, contra socials", "lgbtq": "Drag, parties and community", "food-drink": "Tastings, classes and dinners",
    "exhibitions": "Every show on view now", "free-museum-days": "Which museums are free, and when", "art": "Openings, tours and talks", "film": "Showtimes and special screenings",
    "book": "Readings and author talks", "talks": "Lectures, panels and debates", "college": "Games, concerts and campus talks", "tech": "Meetups, demos and hackathons",
    "fitness": "Run clubs, yoga and hikes", "classes": "Dance, yoga, cycling and more", "crafts": "Pottery, knitting, printmaking", "markets-festivals": "Fleas, farmers markets and fairs", "kids-family": "Storytimes, shows and museum days",
    "summer-camps": "Ages, prices and sign-up dates", "highlights": "Our picks for every day", "holiday": "Markets, lights and Nutcrackers",
    "neighborhoods": "This week, square by square", "venues": "What's next at each club and stage",
}
_ICONS = {"today": "moon", "cambridge-events-tonight": "moon", "this-weekend": "calendar", "free-this-weekend": "ticket", "free": "spark", "boston": "museum", "cambridge": "museum", "somerville": "palette",
          "live-music-somerville": "music", "music": "music", "rock": "music", "folk": "music", "jazz": "music", "classical": "music", "metal": "music", "goth": "music", "latin": "music", "edm": "music", "dance-parties": "music", "comedy": "mic", "theater": "ticket",
          "karaoke": "mic", "trivia": "dice", "board-games": "dice", "dance": "people", "lgbtq": "people", "food-drink": "glass", "exhibitions": "palette", "free-museum-days": "museum", "art": "palette", "film": "film",
          "book": "book", "talks": "mic", "college": "ball", "tech": "laptop", "fitness": "ball", "classes": "ball", "crafts": "palette", "markets-festivals": "bag", "kids-family": "balloon", "summer-camps": "tree",
          "highlights": "star", "holiday": "spark", "neighborhoods": "pin", "venues": "ticket"}


def main_links():
    """(slug, label as HTML) of the header's fixed links, for the bar on the main page."""
    from template import _MAIN_NAV
    return [(slug, label) for _href, label, slug in _MAIN_NAV if slug]


def related_html(slug, prefix="../"):
    """The "Keep exploring" cards."""
    picks = [s for s in RELATED.get(slug, RELATED["today"]) if s != slug]
    cards = "".join(
        f'<a href="{prefix}{s}/" class="hub-guide-card">{line_icons.tag(_ICONS.get(s, "pin"), "hub-guide-card-icon")}'
        f'<span class="hub-guide-card-info"><strong>{escape(LABELS.get(s, s))}</strong><span>{escape(_BLURBS.get(s, ""))}</span></span></a>'
        for s in picks)
    return (f'<nav class="hub-more-guides" aria-label="Keep exploring"><h2>Keep exploring</h2>'
            f'<div class="hub-more-guides-grid">{cards}</div></nav>')


def hood_menu():
    """[(city, [(slug, name)])] for the Neighborhoods menu in the top bar: every page, in neighborhood_pages.py's order."""
    from neighborhood_pages import CITY_NAMES, NEIGHBORHOODS

    by = {}
    for slug, h in NEIGHBORHOODS.items():
        by.setdefault(CITY_NAMES[h["borough"]], []).append((slug, h["name"]))
    return [(c, by[c]) for c in sorted(by, key=lambda c: -len(by[c]))]


def neighborhoods_link_html(prefix="../", active=False, where="bar"):
    """Neighborhoods, which opens its menu (MENU_JS). It's a link like the ones around it, so it always looks like them, and without
    script it goes to the neighborhoods page. where: "bar", or "strip" for the end of the links that scroll sideways on a phone."""
    cls = "hood-menu-btn" + (" in-strip" if where == "strip" else "") + (" active" if active else "")
    here = ' aria-current="page"' if active else ""
    return f'<a href="{prefix}neighborhoods/" class="{cls}" data-hood-menu aria-haspopup="true"{here}>Neighborhoods<span aria-hidden="true">&nbsp;▾</span></a>'


def my_feed_link_html(prefix="../", active=False):
    """My Feed (follow_pages.py), second in the bar."""
    from follow_pages import NAME, SLUG
    here = ' class="nav-hi active" aria-current="page"' if active else ' class="nav-hi"'
    return f'<a href="{prefix}{SLUG}/"{here}>{NAME}</a>'


def new_years_link_html(prefix="../", active=False, today=None):
    """New Year's Eve (new_years.py), after My Feed while it's in season."""
    if not _new_years_on(today):
        return ""
    here = ' class="nav-hi nav-nye active" aria-current="page"' if active else ' class="nav-hi nav-nye"'
    return f'<a href="{prefix}new-years-eve/"{here}>New Year\'s Eve</a>'


def _new_years_on(today=None):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import new_years
    return new_years.in_season(today or datetime.now(ZoneInfo("America/New_York")).date())


# Opens the Neighborhoods menu from its links. A press outside an open menu closes it before the click arrives, so a click on
# the link while it's open leaves it closed.
MENU_JS = """<script>
(function () {
  var was = false;
  function link(e) { return e.target.closest && e.target.closest('[data-hood-menu]'); }
  document.addEventListener('pointerdown', function (e) { was = !!link(e) && document.getElementById('hood-menu').matches(':popover-open'); }, true);
  document.addEventListener('click', function (e) {
    var menu = document.getElementById('hood-menu');
    if (!link(e) || !menu.showPopover || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault(); if (!was) menu.showPopover(); was = false;
  });
})();
</script>"""


def neighborhoods_menu_html(prefix="../"):
    groups = "".join(
        f'<section data-boro="{escape(title)}"><h3>{escape(title)}</h3><ul>' + "".join(
            f'<li><a href="{prefix}neighborhoods/{s}/">{escape(label)}</a></li>' for s, label in items) + "</ul></section>"
        for title, items in hood_menu())
    return ('<div class="hub-more-panel hood-menu" id="hood-menu" popover><p class="hub-more-head"><strong>Neighborhoods</strong>'
            '<button type="button" popovertarget="hood-menu" popovertargetaction="hide" aria-label="Close">✕</button></p>'
            f'<p class="hood-menu-top"><a href="{prefix}neighborhoods/">See them on a map</a><a href="{prefix}neighborhoods/mix/">Combine a few</a></p>'
            f'<div class="hood-menu-list">{groups}</div></div>')


def more_menu_html(prefix="../", active=None):
    """The More button, its panel and the Neighborhoods menu (native popovers, so they open above the scrolling bar without script)."""
    from follow_pages import NAME, SLUG

    def item(slug, label):
        opens = slug == "neighborhoods"   # its menu, like the link in the bar
        return (f'<li><a href="{prefix}{slug}/"{" data-hood-menu" if opens else ""}{" aria-current=page" if slug == active else ""}>{escape(label)}'
                f'{"&nbsp;▾" if opens else ""}</a></li>')

    groups = "".join(
        f'<section><h3>{escape(title)}</h3><ul>' + "".join(item(s, label) for s, label in items) + "</ul></section>"
        for title, items in ((t, (((SLUG, NAME),) + ((("new-years-eve", "New Year's Eve"),) if _new_years_on() else ()) if i == 0 else ()) + tuple(items)) for i, (t, items) in enumerate(GUIDE_GROUPS)))
    return ('<button type="button" class="hub-more-btn" popovertarget="hub-more" aria-haspopup="true">More<span aria-hidden="true"> ▾</span></button>'
            f'<div class="hub-more-panel" id="hub-more" popover><p class="hub-more-head"><strong>All guides</strong>'
            '<button type="button" popovertarget="hub-more" popovertargetaction="hide" aria-label="Close">✕</button></p>'
            f'<div class="hub-more-grid">{groups}</div></div>{neighborhoods_menu_html(prefix)}{MENU_JS}')
