"""The workout studios this site knows: the part of studio_classes.py that differs between the Boston and New York sites.

A brand on a shared booking system is one row (its locations come from the system); the rest are listed place by place."""
import math
import re

CITIES = (("boston", "Boston"), ("cambridge", "Cambridge"), ("somerville", "Somerville"), ("other", "Nearby towns"))
# How people type a brand when it isn't how the studio writes it
ALIASES = {"The Handle Bar": "handlebar hb", "CycleBar": "cycle bar", "B/SPOKE Studios": "bspoke", "btone FITNESS": "b tone", "EverybodyFights": "everybody fights ebf",
           "BREATHE Cambridge": "harvard square", "FitLAB Pilates": "fit lab inman square", "CorePower Yoga": "core power cpy",
           "[solidcore]": "solid core", "SoulCycle": "soul cycle", "YogaSix": "yoga six y6", "Barre & Soul": "barre and soul",
           "JETSET Pilates": "jet set", "BODYROK – South End": "body rok bodyrock", "Boston Yoga Union": "byu", "JP Centre Yoga": "jp center jamaica plain",
           "The Dance Complex – Classes": "dancecomplex bollyx bolly x bollywood"}
# /classes/, in this city's words
PAGE = {"title": "Boston Classes Today: Dance, Yoga, Pilates, Cycling & Strength",
        "description": "Dance, yoga, Pilates, cycling and strength classes in Boston, Cambridge and Somerville by day and time, at {n} studios including the Dance Complex, "
                       "Handle Bar, Barry's, CycleBar and btone. Follow the locations you go to and their classes show up in your feed.",
        "list": "Boston dance and workout studios", "place": "City", "what": "dance, yoga, Pilates, cycling and strength classes"}

CENTER = (42.3601, -71.0589)
NEAR_KM = 25       # as scrapers._near_boston
STATE = "MA"
BRAND_PAGES = {"corepower": "https://www.corepoweryoga.com/yoga-studios/ma/boston/"}


def near(lat, lng):
    dy = (float(lat) - CENTER[0]) * 111.0
    dx = (float(lng) - CENTER[1]) * 111.0 * math.cos(math.radians(CENTER[0]))
    return math.hypot(dx, dy) <= NEAR_KM


def hood_of(lat, lng):
    import neighborhood_pages as NP
    return next((NP.area_info(a)["name"] for a in NP.areas_at(lat, lng) if NP.area_info(a)), "")


def event_place(e):
    """(city, neighborhood) of a class that's on the calendar, ("", "") when we can't tell."""
    import template
    city = template._event_city(e.get("venue"), e.get("_source_venue"), event=e)
    return (city, "") if city in dict(CITIES) else ("", "")


def address_of(street, town, lat, lng):
    return ", ".join(x for x in (street, town) if x)


def place_name(name):
    return re.sub(r"^(.*) \(Southie\)$", r"South Boston (\1)", name)


def city_key(city, address="", lat=None, lng=None):
    c = f"{city} {address}".lower()
    return next((k for k in ("somerville", "cambridge") if k in (city or "").lower()), "boston" if re.search(
        r"\bboston\b|charlestown|dorchester|brighton|allston|jamaica plain|roxbury|east boston|south boston", c) else "other")


# Handle Bar's own booking page for each location; the other brands book on one page
_HB_BOOK = {"Charlestown": "charlestown", "Fenway": "fenway", "Harvard Square": "harvardsquare", "Kenmore Square": "kenmore-square", "North End": "north-end",
            "North Station": "northstation", "Dorchester Ave (Southie)": "southboston", "East Broadway (Southie)": "southboston", "South End": "southend"}

# Brands on Mariana Tek: site name, brand, what it is, the class type when a title doesn't say, booking page (a dict for one per location)
MARIANA = (
    ("thehandlebar", "The Handle Bar", "Cycling, sculpt & strength studio", "cycling class", _HB_BOOK),
    ("barrysbootcamp", "Barry's", "Run & lift studio", "strength class", "https://www.barrys.com/studios"),
    ("bspoke", "B/SPOKE Studios", "Cycling, strength & Pilates studio", "strength class", "https://bspokestudios.com/"),
    ("btone", "btone FITNESS", "Reformer Pilates studio", "pilates class", "https://www.btonefitness.com/"),
    ("slt", "SLT", "Megaformer Pilates studio", "pilates class", "https://sltnyc.com/"),
    ("barregroove", "Barre Groove", "Trampoline & barre studio", "pilates class", "https://barregroove.com/schedule-boston"),
    ("asanacharlestown", "ASANA", "Yoga & Pilates studio", "yoga class", "https://www.asanacharlestown.com/schedule-here"),
    ("everybodyfights", "EverybodyFights", "Boxing & strength gym", "boxing class", "https://everybodyfights.com/schedule/"),
)
# Xponential brands: members' site, brand, kind, class type
XPONENTIAL = (
    ("members.cyclebar.com", "cyclebar", "CycleBar", "Cycling studio", "cycling class"),
    ("members.rumbleboxinggym.com", "rumble", "Rumble Boxing", "Boxing studio", "boxing class"),
    ("members.yogasix.com", "yogasix", "YogaSix", "Yoga studio", "yoga class"),
    ("members.clubpilates.com", "clubpilates", "Club Pilates", "Reformer Pilates studio", "pilates class"),
    ("members.purebarre.com", "purebarre", "Pure Barre", "Barre studio", "pilates class"),
)
# CorePower Yoga: place, address, city, (lat, lng), its page under /yoga-studios/ma/boston/, its center in the booking system
COREPOWER = (
    ("Back Bay", "399 Boylston Street, Boston", "boston", (42.35178, -71.07211), "back-bay", "5a622854-e7c0-420d-8fc7-1735153da6a0"),
    ("Charlestown", "19 Austin Street, Charlestown", "boston", (42.37593, -71.06535), "charlestown", "d7f0e732-e91e-484f-9265-7ab508d2ffb4"),
    ("Comm Ave", "1119 Commonwealth Avenue, Boston", "boston", (42.35170, -71.12600), "comm-ave", "b1fe5efb-8a44-42f9-b350-d634a5bb0956"),
    ("Downtown Crossing", "18 Kingston Street, Boston", "boston", (42.35355, -71.05864), "downtown-crossing", "a9471ad0-69dc-4804-9b8a-8ff5988895a3"),
    ("Fenway", "1282 Boylston Street, Boston", "boston", (42.34463, -71.09686), "fenway", "a63ae6ea-de59-46e3-821e-178d11a48bb2"),
    ("Fresh Pond", "170R Alewife Brook Parkway, Cambridge", "cambridge", (42.39095, -71.13948), "fresh-pond", "6173a4f7-ddb1-424f-814b-d6d209d612fd"),
    ("South End (Ink Block)", "36 Traveler Street, Boston", "boston", (42.34453, -71.06310), "ink-block", "fcd386b9-e5b3-494c-9ac6-4fe4925005df"),
    ("Kendall Square", "205 Galileo Galilei Way, Cambridge", "cambridge", (42.36491, -71.08900), "kendall-square", "4dacb541-f23f-4be9-8fdf-e85ba9e72118"),
    ("Medford", "312 Mystic Avenue, Medford", "other", (42.40422, -71.09963), "medford", "565220de-52b3-4627-9a6e-e1f6e27f1784"),
    ("Newton", "305 Centre Street, Newton", "other", (42.35793, -71.18484), "newton", "5f8d8f54-b0ab-49a7-a823-f8b3f5054687"),
    ("Seaport", "20 Innovation Way, Boston", "boston", (42.35172, -71.04080), "seaport", "1b36665e-81a0-4ddb-83d3-fec43b5a0315"),
    ("South Boston", "241 Old Colony Avenue, South Boston", "boston", (42.33163, -71.05350), "southie", "21330932-3fbb-49df-a696-59d17d93dd1e"),
)
SOLIDCORE_SITE = 458110   # its Boston site in the booking system
# [solidcore]: place, address, city, (lat, lng), its page under /studios/, its location number
SOLIDCORE = (
    ("Fenway", "94 Van Ness Street, Boston", "boston", (42.34484, -71.09971), "fenway", 3),
    ("North Station", "106 Beverly Street, Boston", "boston", (42.36535, -71.05985), "north-station", 2),
    ("Seaport", "399 Congress Street, Boston", "boston", (42.34903, -71.04474), "seaport", 5),
    ("South End", "345 Harrison Avenue, Boston", "boston", (42.34489, -71.06422), "south-end", 1),
    ("Chestnut Hill", "27 Boylston Street, Chestnut Hill", "other", (42.32309, -71.16776), "chestnut-hill", 7),
    ("Burlington", "101 Middlesex Turnpike, Burlington", "other", (42.48571, -71.22014), "burlington", 8),
)
# SoulCycle: place, address, city, (lat, lng), its page under /studios/, its schedule under /find-a-class/studio/
SOULCYCLE = (
    ("Back Bay", "500 Boylston Street, Boston", "boston", (42.35033, -71.07428), "ma-boston-backbay", 1035),
    ("Seaport", "101 Seaport Boulevard, Boston", "boston", (42.35148, -71.04544), "ma-boston-seaport", 1072),
    ("Chestnut Hill", "200 Boylston Street, Chestnut Hill", "other", (42.31975, -71.17690), "ma-chestnuthill", 1010),
)
# Studios whose site shows Walla's schedule: name, kind, class type, the widget's public id, booking page
WALLA = (("Barre & Soul", "Barre, yoga & Pilates studio", "pilates class", "d13f0c16-f3bd-4ccb-b74b-f877af968f9e", "https://www.barresoul.com/schedule"),)
# Studios on Momence: name, kind, class type, host number, booking page, then each place: name, address, city, (lat, lng), location numbers (one per room)
MOMENCE = (("Boston Yoga Union", "Yoga studio", "yoga class", 170167, "https://bostonyogaunion.com/schedule", (
    ("Back Bay", "364 Boylston St, Boston", "boston", (42.35177, -71.07084), (149871,)),
    ("Coolidge Corner", "1297 Beacon St, Brookline", "other", (42.34225, -71.12012), (149872,)))),)
# JETSET Pilates: place, address, city, (lat, lng), its page
JETSET = (
    ("Belmont", "62 Leonard St, Belmont", "other", (42.39669, -71.17603), "ma/belmont"),
    ("Wellesley", "98 Central St, Wellesley", "other", (42.29587, -71.29865), "ma/wellesley"),
)
# Single studios: name, kind, class type, address, city, (lat, lng), booking page, reader, what the reader needs
SINGLES = (
    ("BREATHE Cambridge", "Hot yoga & Pilates studio", "yoga class", "30 JFK St, Cambridge", "cambridge", (42.37273, -71.11966),
     "https://www.breathecambridge.com/class-schedule", "branded", "de241147666"),
    ("Rumba y Timbal Dance Company", "Latin dance studio", "dance class", "7 Temple St, Cambridge", "cambridge", (42.36670, -71.10416),
     "https://www.rumbaytimbal.com/rumba-schedule/", "branded", "b12447216d8"),
    # The building is a venue too (its shows), so this has a name of its own. BollyX's Cambridge class is in its calendar
    ("The Dance Complex – Classes", "Dance studio", "dance class", "536 Massachusetts Ave, Cambridge", "cambridge", (42.36443, -71.10217),
     "https://www.dancecomplex.org/classes-workshops/adult-classes/", "tribe", "https://www.dancecomplex.org"),
    ("Beacon Hill Yoga / REPS", "Yoga studio", "yoga class", "1 Grove St, Boston", "boston", (42.36094, -71.06901),
     "https://www.yogabeaconhill.com/schedule", "healcode", "9a103022b591"),
    ("BronCore Fitness", "Strength & conditioning gym", "strength class", "42 Court St, Boston", "boston", (42.35907, -71.05937),
     "https://broncorefitness.com/schedule", "healcode", "3b1262018c03"),
    ("FitLAB Pilates", "Pilates studio", "pilates class", "1305 Cambridge St, Cambridge", "cambridge", (42.37374, -71.09936),
     "https://www.fitlabpilates.com/schedule", "healcode", "f0126551a70f"),
    ("JP Centre Yoga", "Yoga studio", "yoga class", "670 Centre St, Jamaica Plain", "boston", (42.31242, -71.11409),
     "https://www.jpcentreyoga.com/yoga-class-schedule", "healcode", "77173802dfd5"),
    ("Artemis Yoga", "Yoga studio", "yoga class", "639 Mt. Auburn St, Watertown", "other", (42.37151, -71.15754),
     "https://artemisyoga.com/classes/", "healcode", "aa2567497a9"),
    ("BODYROK – South End", "Reformer Pilates studio", "pilates class", "496 Tremont St, Boston", "boston", (42.34535, -71.06972),
     "https://bodyrok.com/studio/boston-south-end/", "branded", "c48853172a7"),
    ("exhale Battery Wharf", "Barre & yoga studio", "pilates class", "2 Battery Wharf, Boston", "boston", (42.36689, -71.05118),
     "https://book.exhalespa.com/classes/boston", "exhale", ""),
)
MOVEMENT = ()
# Brands with one Mindbody schedule for all their studios: name, kind, class type, widget, booking page, {its name for a place: (ours, address, city, pin)}
SHARED = (("Down Under School of Yoga", "Yoga studio", "yoga class", "2c23487c5da", "https://downunderyoga.com/full-schedule", {
    "Harvard Square": ("Harvard Square", "22 John F. Kennedy St, Cambridge", "cambridge", (42.37291, -71.11953)),
    "Central Square": ("Central Square", "585 Massachusetts Ave, Cambridge", "cambridge", (42.36518, -71.10275)),
    "Porter Square": ("Porter Square", "2000 Massachusetts Ave, Cambridge", "cambridge", (42.39026, -71.12149)),
    "Boston - Back Bay": ("Back Bay", "1112 Boylston St, Boston", "boston", (42.34680, -71.08871)),
    "Boston - South End": ("South End", "505 Tremont St, Boston", "boston", (42.34510, -71.07041)),
    "Brookline": ("Brookline", "1054 Beacon St, Brookline", "other", (42.34593, -71.10900)),
    "Newton": ("Newton", "306 Walnut St, Newton", "other", (42.35043, -71.20660)),
    "Wellesley": ("Wellesley", "159 Linden St, Wellesley", "other", (42.29923, -71.29317)),
}),)
# Studios with no schedule we read: name, what it is, address, city, website ("" when we haven't found one that works)
DIRECTORY = (
    ("Urbanity Dance", "Dance studio", "1180 Washington St, Boston", "boston", "https://www.urbanitydance.org/"),
    ("Salsa y Control", "Latin dance studio", "161 Harvard Ave, Allston", "boston", "https://www.salsaycontrol.com/classes/allston"),
    ("SoWa Health + Wellness", "Health club", "560 Harrison Ave, Boston", "boston", "https://sowahealthandwellness.com/group-fitness"),
    ("Boston Body Pilates – Waterfront", "Pilates studio", "34 Commercial Wharf, Boston", "boston", "https://bostonbody.com/"),
    ("Boston Body Pilates – Newbury Street", "Pilates studio", "17 Arlington St, Boston", "boston", "https://bostonbody.com/"),
    ("North End Pilates", "Pilates studio", "278 North St, Boston", "boston", "https://www.northendpilates.com/"),
    ("Pilates Back Bay", "Pilates studio", "376 Boylston St, Boston", "boston", ""),
    ("DivaDance Boston", "Dance studio", "107 South St, Boston", "boston", ""),
    ("Orangetheory Fitness – Back Bay", "Interval training studio", "10 Saint James Ave, Boston", "boston", "https://www.orangetheory.com/en-us"),
    ("Healthworks – Back Bay", "Women's gym", "441 Stuart Street, Boston", "boston", "https://healthworksfitness.com/back-bay-schedule/"),
    ("Sunbeam Yoga Studio", "Yoga & Pilates studio", "1773 Massachusetts Ave, Cambridge", "cambridge", "https://www.sunbeam-yoga-studio.com/schedule"),
    ("Ginsberg Academy", "Jiu-jitsu & kickboxing gym", "2000 Massachusetts Ave, Cambridge", "cambridge", "https://www.ginsbergacademy.com/"),
    ("Healthworks – Porter Square", "Women's gym", "35 White Street, Cambridge", "cambridge", "https://healthworksfitness.com/cambridge-schedule/"),
    ("Healthworks – Coolidge Corner", "Women's gym", "325 Harvard Street, Brookline", "other", "https://healthworksfitness.com/coolidge-corner-schedule/"),
    ("Orangetheory Fitness – Assembly Row", "Interval training studio", "383 Revolution Drive, Somerville", "somerville", "https://www.orangetheory.com/en-us"),
    ("F45 Training – Financial District", "Interval training studio", "99 Summer St, Boston", "boston", "https://f45training.com/"),
    ("F45 Training – North End", "Interval training studio", "99 Blackstone St, Boston", "boston", "https://f45training.com/"),
    ("Beantown Bootcamp", "Boot camp", "90 Canal St, Boston", "boston", "https://www.beantownbootcamp.com/schedule/"),
    ("Redemption Strength & Conditioning", "Strength gym", "107 Atlantic Ave, Boston", "boston", "https://redemptionstrength.com/"),
    ("VIM Fitness", "Gym", "579 Massachusetts Ave, Cambridge", "cambridge", "https://vimfitness.com/class-schedule/"),
    ("VIM Fitness", "Gym", "350 Massachusetts Ave, Cambridge", "cambridge", "https://vimfitness.com/class-schedule/"),
    ("Cambridge Athletic Club", "Health club", "600 Technology Square, Cambridge", "cambridge", ""),
    ("Retro Fitness Cambridge", "Gym", "822 Somerville Ave, Cambridge", "cambridge", ""),
    ("Orangetheory Fitness – Kendall Square", "Interval training studio", "270 Third St, Cambridge", "cambridge",
     "https://www.orangetheory.com/en-us/locations/cambridge-massachusetts-0780"),
    ("Dirty Water Fitness", "Strength gym", "247 Cambridge St, Cambridge", "cambridge", ""),
    ("Bouldering Project – Somerville", "Climbing gym with yoga", "12A Tyler St, Somerville", "somerville", "https://boulderingproject.com/class-calendar/"),
    ("Republic Fitness – Davis Square", "Gym", "393 Highland Ave, Somerville", "somerville", "https://republicbos.com/davis-square/classes/"),
    ("Ever Fitness", "Gym", "14 McGrath Hwy, Somerville", "somerville", "https://everfitness.com/"),
    ("New York Sports Club – Davis Square", "Health club", "1 Davis Square, Somerville", "somerville", "https://www.newyorksportsclubs.com/classes/"),
    ("EMBODI", "Pilates, strength & dance studio", "11 Bow St, Somerville", "somerville", ""),
    ("F45 Training – East Somerville", "Interval training studio", "443 McGrath Hwy, Somerville", "somerville", "https://f45training.com/studio/eastsomerville/"),
    ("Commonwealth CrossFit", "CrossFit gym", "630 Somerville Ave, Somerville", "somerville", "https://commonwealthcrossfit.com/more-info/"),
    ("Rx Strength Training", "Strength gym", "50 Tufts St, Somerville", "somerville", "https://www.rxstrengthtraining.com/"),
    ("The Training Room", "Strength gym", "691A Somerville Ave, Somerville", "somerville", "https://www.thetrainingroomboston.com/"),
    ("Bru Barbell", "Strength gym", "35 Prospect St, Somerville", "somerville", "https://brubarbell.com/"),
    # Equinox, Soma and Majestic: their schedules refuse automated requests
    ("Equinox – Dartmouth Street", "Health club", "131 Dartmouth St, Boston", "boston", "https://www.equinox.com/clubs/boston/dartmouth"),
    ("Equinox – Franklin Street", "Health club", "225 Franklin St, Boston", "boston", "https://www.equinox.com/clubs/boston/franklinst"),
    ("Equinox – Seaport", "Health club", "27 Northern Ave, Boston", "boston", "https://www.equinox.com/clubs/boston/seaport"),
    ("Equinox – Sports Club Boston", "Health club", "4 Avery St, Boston", "boston", "https://www.equinox.com/clubs/boston/sportsclubboston"),
    ("Equinox – Chestnut Hill", "Health club", "200 Boylston St, Chestnut Hill", "other", "https://www.equinox.com/clubs/boston/chestnuthill"),
    ("Soma Yoga Center", "Yoga & Pilates studio", "256 Hanover St, Boston", "boston", "https://www.somayogacenter.com/schedule"),
    ("Majestic Yoga Studio", "Yoga studio", "382 Huron Ave, Cambridge", "cambridge", "https://www.majesticyogastudio.com/classes"),
    ("Redline Fight Sports", "Boxing & martial arts gym", "21 Prospect St, Cambridge", "cambridge", "https://www.redlinefightsports.com/"),
    ("CrossFit Southie", "CrossFit gym", "383 Dorchester Ave, South Boston", "boston", "https://www.crossfitsouthie.com/schedule/"),
    ("The Bar Method – Brookline", "Barre studio", "39 Harvard St, Brookline", "other", "https://barmethod.com/"),
)

# What one class costs, for the studios whose schedule doesn't say: brand or studio -> its pricing page ("{page}" is the studio's own page), what to find in the
# page's text, and how to show it when it isn't just "$31". Never an intro offer, a pack or a plan. The MARIANA and MOMENCE ones come with their schedules.
PRICES = {
    "CorePower Yoga": ("{page}", r"\$(\d+) / Single Studio Class"),
    # Its prices are for the city last looked at, which is ours once its schedule has been read
    "SoulCycle": ("https://www.soul-cycle.com/series/", r"Main Content Massachusetts United States .*? 1 SOULCYCLE 1 Class \$(\d+)"),
    "JETSET Pilates": ("{page}/pricing", r"(?<!Offer )(?<!Offer - )Single Class \$(\d+)"),
    "Down Under School of Yoga": ("https://downunderyoga.com/memberships-pricing", r"MAT \$(\d+) BUY REFORMER \$(\d+) BUY", "$%s mat, $%s reformer"),
    "Barre & Soul": ("https://www.barresoul.com/pricing", r"Mat Class Drop-In - \$(\d+) .*?Reformer Pilates Drop-In - \$(\d+)", "$%s mat, $%s reformer"),
    "BREATHE Cambridge": ("https://www.breathecambridge.com/plans-pricing", r"Single class drop-in ?: \$(\d+)"),
    "Beacon Hill Yoga / REPS": ("https://www.yogabeaconhill.com/rates", r"Drop-in: \$(\d+)"),
    "BronCore Fitness": ("https://broncorefitness.com/pricing", r"\$(\d+) Drop-in workout"),
    "Artemis Yoga": ("https://artemisyoga.com/prices/", r"SINGLE Class \$(\d+)"),
    "Rumba y Timbal Dance Company": ("https://www.rumbaytimbal.com/rumba-our-prices/", r"Drop-In Class \(45 minutes\) Valid for 3 months \$(\d+)", "$%s for 45 minutes"),
}
