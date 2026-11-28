"""The year-round visitor's guide on /things-to-do-boston/: neighborhoods, museums, shows, cheap
tickets and passes, food, getting around, seasons, day trips and tips, with a table of contents.

The content is written for visitors and new residents. It names long-running places and programs
only, and anything with a price or a schedule says to check before going, since those change.
render() is shared with nyc_events (visitor_guide.py there, with New York content).

GUIDE: [section], where a section is {"id", "title", "intro", "parts": [part]} and a part is
{"title" (optional), "intro" (optional), "items": [(name, url or "", line)], "tips": [text],
 "table": (headers, rows)}. URLs starting with "../" are pages on this site.
"""
from html import escape

LAST_REVIEWED = "November 2026"

GUIDE = [
    {"id": "first-visit", "title": "If you only have a day or two",
     "intro": "Boston is small and walkable: most of the classics sit within a two-mile walk of each other, "
              "so you can see a lot on foot and use the T for the longer hops.",
     "parts": [
         {"title": "Day one: the historic core",
          "items": [
              ("Walk the Freedom Trail", "https://www.thefreedomtrail.org/",
               "Start on Boston Common and follow the red line 2.5 miles past the State House, Old State House, "
               "Faneuil Hall and the North End to Charlestown. Walking it is free; plan 3 to 4 hours with stops."),
              ("Lunch in the North End", "",
               "Pizza or a lobster roll, then a cannoli. The neighborhood is the trail's halfway point."),
              ("Boston Common & the Public Garden", "",
               "America's oldest public park, and the garden next door with the Swan Boats (spring to early fall) "
               "and the Make Way for Ducklings statues."),
              ("Evening in Back Bay or the Seaport", "",
               "Newbury Street and Copley Square for shops and dinner, or the Seaport for waterfront bars and the ICA."),
          ]},
         {"title": "Day two: pick a lane",
          "items": [
              ("Art", "", "The Museum of Fine Arts and the Isabella Stewart Gardner Museum are a five-minute walk apart in the Fenway."),
              ("Cambridge", "../cambridge/", "Harvard Yard, the free Harvard Art Museums, bookstores and an evening show at a Harvard Square club."),
              ("A game or a show", "", "Fenway Park in season, the Celtics or Bruins at TD Garden, or a Broadway tour in the Theater District."),
              ("The harbor", "", "A ferry to the Harbor Islands in summer, or the Harborwalk from the Aquarium to the Seaport any time."),
          ]},
     ]},

    {"id": "getting-around", "title": "Getting around",
     "intro": "You rarely need a car in Boston, and parking downtown is scarce and expensive.",
     "parts": [
         {"items": [
             ("The T (subway, bus and ferry)", "https://www.mbta.com/fares/charlie/tap-ride",
              "Tap a contactless credit card, phone or watch at the gates and on buses; a CharlieCard works too. "
              "Tap-to-pay doesn't work on the Commuter Rail, which has its own tickets (the mTicket app)."),
             ("From Logan Airport", "https://www.massport.com/logan-airport/to-from-logan/",
              "The Silver Line SL1 bus runs from the terminals to South Station, and a free airport shuttle connects "
              "to the Blue Line at Airport station. Water taxis cross the harbor in a few minutes."),
             ("Walking", "", "The fastest way around downtown, the North End, Beacon Hill and Back Bay. Wear real shoes: brick sidewalks and cobblestones."),
             ("Bluebikes", "https://www.bluebikes.com/", "Bike share with docks all over Boston, Cambridge and Somerville; day passes in the app."),
             ("Commuter Rail & ferries", "https://www.mbta.com/",
              "Trains to Salem, Concord, Rockport and Providence; seasonal ferries to Salem, Provincetown and the Harbor Islands."),
         ],
          "tips": ["The T stops running around 12:30 to 1am. After that it's rideshare or a long walk.",
                   "Cambridge and Somerville are separate cities, but the T, Bluebikes and our calendar treat the whole area as one.",
                   "Plan for traffic on Storrow Drive and the tunnels at rush hour; the Red and Orange lines are usually faster."]},
     ]},

    {"id": "neighborhoods", "title": "Neighborhood by neighborhood",
     "intro": "What to see and where to eat in each part of town. Restaurants change: check hours before you go, "
              "and book ahead for dinner on weekends.",
     "parts": [
         {"title": "Downtown, Faneuil Hall & the Waterfront",
          "items": [
              ("Faneuil Hall & Quincy Market", "", "The historic market hall, a food colonnade and street performers. Busy, touristy and still fun once."),
              ("Rose Kennedy Greenway", "https://www.rosekennedygreenway.org/", "A park over the old highway with a carousel, fountains, food trucks and summer markets."),
              ("New England Aquarium", "https://www.neaq.org/", "The four-story ocean tank, penguins and harbor seals on Central Wharf."),
              ("Boston Public Market & Haymarket", "https://bostonpublicmarket.org/",
               "An indoor market of New England food makers, and next door the open-air Haymarket produce stalls on Fridays and Saturdays."),
              ("Eat: Union Oyster House", "https://www.unionoysterhouse.com/", "Open since 1826; chowder and oysters at the raw bar in a building older than the country."),
              ("Eat: James Hook & Co.", "", "A lobster pound on Atlantic Avenue with no-frills lobster rolls by the water."),
          ]},
         {"title": "North End",
          "intro": "Boston's Italian neighborhood and its oldest. Narrow streets, packed restaurants and the second half of the Freedom Trail.",
          "items": [
              ("Paul Revere House & Old North Church", "https://www.paulreverehouse.org/", "Revere's 1680 house and the steeple of \"one if by land, two if by sea.\""),
              ("Eat: Neptune Oyster", "https://www.neptuneoyster.com/", "The famous warm-buttered lobster roll. Small, no reservations at peak times: go early or late."),
              ("Eat: Regina Pizzeria", "https://www.pizzeriaregina.com/", "The original Thacher Street location, making brick-oven pies since 1926."),
              ("Cannoli: Mike's, Modern or Bova's", "",
               "Mike's Pastry has the line and the boxes, Modern Pastry fills them to order, and Bova's Bakery is open around the clock."),
          ],
          "tips": ["Late summer brings the religious feasts, like the Saint Anthony's Feast in late August: processions, music and street food."]},
         {"title": "Beacon Hill",
          "items": [
              ("Acorn Street & Louisburg Square", "", "Gas lamps, brick rowhouses and the most photographed lane in the city. Be quiet; people live here."),
              ("Massachusetts State House", "https://www.sec.state.ma.us/trs/", "The gold dome on the Common; free tours on weekdays."),
              ("Museum of African American History", "https://www.maah.org/", "The African Meeting House and the Black Heritage Trail start here."),
              ("Charles Street", "", "Antique shops, cafes and a neighborhood main street at the foot of the hill."),
          ]},
         {"title": "Back Bay",
          "items": [
              ("Copley Square", "", "Trinity Church, the Boston Public Library and the Boston Marathon finish line on Boylston Street."),
              ("Boston Public Library", "https://www.bpl.org/", "Free to walk in: the reading room of Bates Hall, the murals and a courtyard café."),
              ("Newbury Street", "", "Eight blocks of shops and galleries in brownstones, from the Public Garden to Mass Ave."),
              ("Commonwealth Avenue Mall", "", "A tree-lined walking boulevard, especially good when the magnolias bloom in spring."),
              ("View Boston", "https://www.viewboston.com/", "The observation deck at the top of the Prudential Center."),
              ("Eat: Saltie Girl", "https://www.saltiegirl.com/", "Seafood bar known for its tinned fish and lobster roll."),
          ]},
         {"title": "South End",
          "items": [
              ("Victorian rowhouse streets", "", "The country's largest Victorian brownstone neighborhood, with small parks on every other block."),
              ("SoWa Open Market", "https://www.sowaboston.com/", "Sunday market of makers, vintage, farmers and food trucks, May through October."),
              ("SoWa Art + Design District", "", "Artist studios open to the public on First Fridays."),
              ("Eat: Toro, Myers + Chang, Flour", "", "Tapas at Toro, Taiwanese-inspired small plates at Myers + Chang, and Flour Bakery's sticky buns."),
          ]},
         {"title": "Fenway & Kenmore",
          "items": [
              ("Fenway Park", "https://www.mlb.com/redsox/ballpark/tours", "The oldest ballpark in the majors. Games April to early fall, tours all year."),
              ("Museum of Fine Arts", "https://www.mfa.org/", "One of the great encyclopedic museums: Egyptian, Impressionist and American wings."),
              ("Isabella Stewart Gardner Museum", "https://www.gardnermuseum.org/", "A Venetian palazzo around a flowering courtyard, still hung exactly as she left it."),
              ("Back Bay Fens", "", "Part of Olmsted's Emerald Necklace, with the Victory Gardens and a rose garden."),
              ("Eat: Eastern Standard", "https://www.easternstandardboston.com/", "The Kenmore Square brasserie and bar that fills up before and after games."),
          ]},
         {"title": "Seaport & Fort Point",
          "items": [
              ("Institute of Contemporary Art", "https://www.icaboston.org/", "Contemporary art in a cantilevered building over the harbor."),
              ("Boston Tea Party Ships & Museum", "https://www.bostonteapartyship.com/", "Replica ships and a theatrical retelling on Fort Point Channel."),
              ("Boston Children's Museum", "https://bostonchildrensmuseum.org/", "Three floors of climbing and play, next to the giant milk bottle."),
              ("Harborwalk", "", "Waterfront path from the North End through the Seaport, with views of planes landing at Logan."),
              ("Eat: Row 34", "https://www.row34.com/", "An oyster bar and beer list in a Fort Point warehouse."),
          ]},
         {"title": "South Boston & Castle Island",
          "items": [
              ("Castle Island & Fort Independence", "", "A loop walk around an old granite fort, with the harbor on every side."),
              ("Eat: Sullivan's", "", "Hot dogs and fried clams at Castle Island, open from late winter through the fall since 1951."),
          ]},
         {"title": "Chinatown & the Theater District",
          "items": [
              ("Chinatown Gate", "", "The paifang on Beach Street marks a dense neighborhood of bakeries, noodle shops and dim sum halls."),
              ("Eat: dim sum and dumplings", "", "Weekend dim sum at the big banquet halls, and soup dumplings at the small spots on Beach Street."),
              ("The Theater District", "", "Broadway tours at the Emerson Colonial, Citizens Bank Opera House and Wang Theatre, all a few blocks apart."),
          ]},
         {"title": "Charlestown",
          "items": [
              ("USS Constitution", "https://www.navy.mil/USS-Constitution/", "\"Old Ironsides,\" the oldest commissioned warship afloat. Free to board with photo ID."),
              ("USS Constitution Museum", "https://ussconstitutionmuseum.org/", "Hands-on museum next to the ship in the Navy Yard."),
              ("Bunker Hill Monument", "https://www.nps.gov/bost/", "Free; climb the 294 steps for the view."),
          ]},
         {"title": "East Boston",
          "items": [
              ("Piers Park", "", "The best skyline view in the city, one Blue Line stop from downtown."),
              ("Eat: Santarpio's", "", "Thin, charred pizza and grilled lamb skewers, here since 1903."),
          ]},
         {"title": "Jamaica Plain",
          "items": [
              ("Arnold Arboretum", "https://arboretum.harvard.edu/", "Harvard's 281-acre tree collection, free and open every day. Lilac Sunday is in May."),
              ("Jamaica Pond", "", "A 1.5-mile loop with boat rentals in summer."),
              ("Samuel Adams Brewery", "https://www.samueladams.com/", "Tours and a taproom at the original Boston Beer brewery."),
          ]},
         {"title": "Cambridge: Harvard Square",
          "intro": "Across the Charles River, ten minutes on the Red Line.",
          "items": [
              ("Harvard Yard", "https://www.harvard.edu/visit/", "Free to walk; student-led tours start at the Smith Campus Center."),
              ("Harvard Art Museums", "https://harvardartmuseums.org/", "Free admission, with a strong collection of European, Asian and modern art."),
              ("Harvard Museum of Natural History", "https://hmnh.harvard.edu/", "Dinosaurs, minerals and the Glass Flowers."),
              ("Bookstores", "", "Harvard Book Store, the Grolier Poetry Book Shop and the Harvard Coop."),
              ("Club Passim & the Brattle Theatre", "../film/", "A folk club in a basement since 1958, and a repertory cinema showing 35mm prints."),
              ("Eat: Pinocchio's & Felipe's", "", "A Sicilian slice at Pinocchio's and burritos on the roof at Felipe's Taqueria."),
          ]},
         {"title": "Cambridge: Kendall, Central & Inman",
          "items": [
              ("MIT Museum", "https://mitmuseum.mit.edu/", "Robots, holograms and kinetic sculpture in Kendall Square."),
              ("Central Square", "", "The area's live-music corner: The Middle East's three stages and bars with bands most nights."),
              ("Eat: Toscanini's", "", "Ice cream in Central Square, burnt caramel being the order."),
              ("Eat: Oleana & Sofra", "", "Eastern Mediterranean dinner at Oleana in Inman Square, and pastries at its sister bakery Sofra."),
          ]},
         {"title": "Somerville",
          "intro": "Boston's neighbor to the northwest: younger, full of bars and good food. Red, Orange and Green Line stops.",
          "items": [
              ("Davis Square", "", "The Somerville Theatre for movies and concerts, plus bars and cafes around the T stop."),
              ("Union Square & Bow Market", "", "A courtyard of tiny food stalls, shops and a comedy room, and a Saturday farmers market in season."),
              ("Assembly Row", "", "Outlets, a cinema and a riverside park on the Orange Line."),
              ("Eat: Sarma", "", "Mediterranean meze in Winter Hill, one of the area's most-loved restaurants."),
          ]},
     ]},

    {"id": "museums", "title": "Museums",
     "intro": "Most museums have a free or discounted night; see Cheap tickets & passes below.",
     "parts": [
         {"items": [
             ("Museum of Fine Arts", "https://www.mfa.org/", "Plan half a day. The Art of the Americas wing and the Impressionists are the highlights."),
             ("Isabella Stewart Gardner Museum", "https://www.gardnermuseum.org/", "Timed tickets; the courtyard alone is worth it. Named Isabella? You get in free."),
             ("Institute of Contemporary Art", "https://www.icaboston.org/", "Contemporary art and a harbor view from the glass-walled media room."),
             ("Museum of Science", "https://www.mos.org/", "Hands-on science, the Hayden Planetarium and the Mugar Omni dome theater."),
             ("New England Aquarium", "https://www.neaq.org/", "Plus the Simons IMAX theater and harbor whale watches in season."),
             ("JFK Presidential Library & Museum", "https://www.jfklibrary.org/", "I.M. Pei's building at Columbia Point, on the Red Line plus a free shuttle."),
             ("Harvard Art Museums", "https://harvardartmuseums.org/", "Free, and rarely crowded."),
             ("MIT Museum", "https://mitmuseum.mit.edu/", "Science and technology for adults and kids."),
             ("Mapparium", "https://www.marybakereddylibrary.org/", "A three-story stained-glass globe you walk through, at the Christian Science Plaza."),
             ("Boston Children's Museum", "https://bostonchildrensmuseum.org/", "For kids up to about ten."),
         ]},
     ]},

    {"id": "shows", "title": "Shows, music, comedy & sports",
     "intro": "Our calendar lists every show; these are the places to know.",
     "parts": [
         {"title": "Theater",
          "items": [
              ("Broadway in Boston", "https://www.broadwayinboston.com/", "Touring Broadway shows at the Emerson Colonial, Citizens Bank Opera House and Wang Theatre."),
              ("The Huntington", "https://www.huntingtontheatre.org/", "Boston's flagship nonprofit theater, often sending new plays on to New York."),
              ("American Repertory Theater", "https://americanrepertorytheater.org/", "Harvard's theater in Cambridge, a launchpad for Broadway musicals."),
              ("SpeakEasy Stage & Lyric Stage", "", "Smaller companies doing recent off-Broadway hits and musicals."),
              ("Blue Man Group", "https://www.blueman.com/boston", "A long-running show at the Charles Playhouse."),
          ]},
         {"title": "Music & dance",
          "items": [
              ("Boston Symphony Orchestra & the Pops", "https://www.bso.org/", "Symphony Hall's acoustics are among the best in the world; the Pops play spring and holidays."),
              ("Boston Ballet", "https://www.bostonballet.org/", "The Nutcracker every December at the Citizens Bank Opera House."),
              ("Big concert rooms", "../music/", "MGM Music Hall at Fenway, the Roadrunner, House of Blues and the Leader Bank Pavilion in summer."),
              ("Clubs", "../music/", "The Paradise, Royale, Brighton Music Hall, the Sinclair, the Middle East and Club Passim."),
              ("Jazz", "../jazz/", "Wally's Cafe in the South End has had live jazz nightly since 1947."),
          ]},
         {"title": "Comedy",
          "items": [
              ("Comedy clubs", "../comedy/", "Laugh Boston in the Seaport, the Comedy Studio in Harvard Square, Improv Asylum in the North End, and big names at the Wilbur."),
          ]},
         {"title": "Sports",
          "items": [
              ("Red Sox", "https://www.mlb.com/redsox", "Fenway Park, April to early fall."),
              ("Celtics & Bruins", "", "TD Garden above North Station, fall through spring."),
              ("Boston Marathon", "https://www.baa.org/", "Patriots' Day, the third Monday in April. Watch from Boylston Street or the Newton hills."),
              ("Head of the Charles", "https://www.hocr.org/", "The world's biggest rowing regatta, on a weekend in October. Free to watch from the bridges."),
          ]},
     ]},

    {"id": "deals", "title": "Cheap tickets & passes",
     "intro": "Ways to see shows and museums for less. Prices and rules change, so check each link before you count on it.",
     "parts": [
         {"title": "Shows",
          "table": (("Program", "What you get", "How"), [
              ("LuckySeat lotteries", "Discounted seats to Broadway in Boston tours", "Enter online for the date you want; we list open lotteries on the <a href=\"../\">main calendar</a>. <a href=\"https://www.luckyseat.com/\" target=\"_blank\" rel=\"noopener\">luckyseat.com</a>"),
              ("The Huntington: HYPE", "$40 tickets for ages 40 and under; $25 for full-time students", "Any performance, with ID. <a href=\"https://www.huntingtontheatre.org/ticketing-services/discount-tickets/\" target=\"_blank\" rel=\"noopener\">Discount programs</a>"),
              ("BSO under 40", "$30 tickets to select concerts", "Promo code at checkout, proof of age at the door. <a href=\"https://www.bso.org/special-ticket-opportunities\" target=\"_blank\" rel=\"noopener\">Special tickets</a>"),
              ("BSO rush", "$15 day-of tickets for some Thursday, Friday and Sunday concerts", "At the Symphony Hall box office on the day."),
              ("Lyric Stage", "$35 tickets for ages 35 and under", "<a href=\"https://www.lyricstage.com/tickets/lyric-for-all/\" target=\"_blank\" rel=\"noopener\">Lyric for All</a>"),
              ("BosTix", "Half-price day-of tickets to theater, comedy and music", "ArtsBoston's booths at Faneuil Hall and Copley Square, and online."),
              ("Student & rush tickets", "Most theaters hold some", "Ask the box office; A.R.T., SpeakEasy and the Boston Ballet all have programs."),
          ])},
         {"title": "Museums",
          "table": (("Where", "Deal", "Notes"), [
              ("Harvard Art Museums", "Free every day", "No ticket needed."),
              ("ICA", "Free Thursday evenings, 5 to 9pm", "Timed tickets can run out; reserve online."),
              ("Isabella Stewart Gardner Museum", "Free evenings on select Thursdays; free on your birthday and for anyone named Isabella", "Check the museum's site for this month's dates."),
              ("Museum of Fine Arts", "Free community days on some holidays", "Usually MLK Day, Memorial Day, Juneteenth and Indigenous Peoples' Day."),
              ("Harvard Museum of Natural History & Peabody", "Free for Massachusetts residents at set times", "Sunday mornings and Wednesday afternoons; bring proof of residency."),
              ("Library museum passes", "Free or reduced admission to dozens of museums", "With a Boston, Cambridge or Somerville library card. <a href=\"https://www.bpl.org/museum-passes/\" target=\"_blank\" rel=\"noopener\">BPL museum passes</a>"),
              ("CityPASS & Go City", "Bundled tickets to the big attractions", "Worth it only if you'll see three or more paid sights in a few days."),
          ])},
         {"title": "Always free",
          "items": [
              ("The Freedom Trail, the Common and the Public Garden", "", ""),
              ("Boston Public Library, the State House and the Bunker Hill Monument", "", ""),
              ("USS Constitution and the Arnold Arboretum", "", ""),
              ("Free events this week", "../free/", "Concerts, museum nights, talks and festivals, updated daily."),
          ]},
     ]},

    {"id": "food", "title": "Food & drink",
     "intro": "The dishes Boston is known for, and where locals send visitors.",
     "parts": [
         {"items": [
             ("Lobster rolls", "", "Neptune Oyster (hot with butter), Row 34, Saltie Girl and James Hook & Co. Ask for it warm with butter or cold with mayo."),
             ("Clam chowder & oysters", "", "Union Oyster House, Legal Sea Foods and any raw bar with local oysters like Wellfleets and Duxburys."),
             ("Pizza", "", "Regina in the North End, Santarpio's in East Boston, Pinocchio's in Harvard Square."),
             ("Cannoli & pastry", "", "Mike's, Modern and Bova's in the North End; Flour and Tatte across the city."),
             ("Roast beef", "", "The North Shore's own sandwich: a \"three-way\" with sauce, mayo and cheese at Kelly's on Revere Beach."),
             ("Dim sum & dumplings", "", "Chinatown, especially on weekend mornings."),
             ("Ice cream", "", "Toscanini's in Cambridge and J.P. Licks, which started in Jamaica Plain. New Englanders eat it all winter."),
             ("Food halls & markets", "", "Boston Public Market, Bow Market in Somerville, Haymarket on weekends and SoWa on summer Sundays."),
             ("Breweries", "", "Harpoon in the Seaport, Samuel Adams in Jamaica Plain, Trillium in Fort Point and a cluster of taprooms in Somerville."),
         ],
          "tips": ["Book weekend dinners a week or more ahead for popular spots; many take walk-ins at the bar.",
                   "Tip 18 to 20 percent at restaurants and bars. Boston adds a meals tax to the menu price."]},
     ]},

    {"id": "seasons", "title": "Through the year",
     "intro": "What's on each season. Our calendar has the dates.",
     "parts": [
         {"items": [
             ("Spring", "", "The Boston Marathon on Patriots' Day, Red Sox opening day, the Swan Boats' return, magnolias on Commonwealth Avenue and Lilac Sunday at the Arboretum."),
             ("Summer", "../markets-festivals-boston/", "Harborfest and the Pops' Fourth of July fireworks on the Esplanade, free Shakespeare on the Common, North End feasts, outdoor movies and Harbor Islands ferries."),
             ("Fall", "", "Foliage, apple picking, the Head of the Charles, Halloween in Salem (book early; it's packed all October) and the start of the Celtics and Bruins."),
             ("Winter", "../holiday/", "Skating on the Frog Pond, the Common's tree lighting, holiday markets, the Nutcracker and First Night on New Year's Eve."),
         ]},
     ]},

    {"id": "day-trips", "title": "Day trips",
     "intro": "All reachable without a car unless noted.",
     "parts": [
         {"items": [
             ("Salem", "", "Witch trials history and the Peabody Essex Museum; 30 minutes on the Commuter Rail, or a summer ferry."),
             ("Concord & Lexington", "https://www.nps.gov/mima/", "Minute Man National Historical Park, Walden Pond and the homes of Alcott, Emerson and Thoreau. Easiest by car."),
             ("Provincetown & Cape Cod", "", "A fast ferry from the Seaport reaches Provincetown in about 90 minutes, late spring to fall."),
             ("Rockport & Gloucester", "", "Fishing towns at the end of the Commuter Rail's Newburyport/Rockport Line, with beaches and lobster shacks."),
             ("Plymouth", "", "Plymouth Rock, the Mayflower II and Plimoth Patuxet Museums; by car or the Kingston Line."),
             ("Portland, Maine", "https://www.amtrakdowneaster.com/", "About two and a half hours on the Downeaster from North Station."),
         ]},
     ]},

    {"id": "tips", "title": "Local tips",
     "intro": "",
     "parts": [
         {"tips": [
             "Dress in layers. Weather swings fast, the wind off the harbor is cold, and summers can be humid.",
             "Bars close at 2am, and the T stops around 12:30 to 1am, so plan the ride home.",
             "Sunday mornings are quiet, and some shops open late; brunch is the main event.",
             "Book popular things ahead in high season: Fenway tours, the Gardner, whale watches, Salem in October.",
             "Locals cross mid-block and drivers expect it. Look both ways anyway.",
             "\"Wicked\" means very. \"The T\" is the subway. \"Packie\" is a liquor store. \"Comm Ave\" is Commonwealth Avenue.",
         ]},
     ]},
]


def _link(name, url):
    if not url:
        return escape(name)
    if url.startswith(".."):
        return f'<a href="{escape(url)}">{escape(name)}</a>'
    return f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(name)}</a>'


def _part_html(part):
    out = []
    if part.get("title"):
        out.append(f'<h3>{escape(part["title"])}</h3>')
    if part.get("intro"):
        out.append(f'<p class="vg-intro">{escape(part["intro"])}</p>')
    if part.get("items"):
        lis = "".join(
            f'<li><strong>{_link(n, u)}</strong>' + (f'<span class="vg-line">{escape(line)}</span>' if line else "") + "</li>"
            for n, u, line in part["items"])
        out.append(f'<ul class="vg-list">{lis}</ul>')
    if part.get("table"):
        heads, rows = part["table"]
        th = "".join(f"<th>{escape(h)}</th>" for h in heads)
        # Table cells are written in this file (trusted), so they may carry a link.
        trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
        out.append(f'<div class="vg-table-wrap"><table class="vg-table"><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>')
    if part.get("tips"):
        out.append('<ul class="vg-tips">' + "".join(f"<li>{escape(t)}</li>" for t in part["tips"]) + "</ul>")
    return "".join(out)


def toc_html(guide, extra=()):
    """extra: (id, title) entries added after the guide's own sections (e.g. this week's picks)."""
    entries = [(s["id"], s["title"]) for s in guide] + list(extra)
    lis = "".join(f'<li><a href="#{escape(i)}">{escape(t)}</a></li>' for i, t in entries)
    return f'<nav class="vg-toc" aria-label="Contents"><h2>In this guide</h2><ol>{lis}</ol></nav>'


def sections_html(guide):
    return "".join(
        f'<section class="vg-section" id="{escape(s["id"])}"><h2>{escape(s["title"])}</h2>'
        + (f'<p class="vg-intro">{escape(s["intro"])}</p>' if s.get("intro") else "")
        + "".join(_part_html(p) for p in s["parts"]) + "</section>"
        for s in guide)


CSS = """
  .vg-toc { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 18px; margin: 18px 0 26px; }
  .vg-toc h2 { font-size: 15px; margin: 0 0 8px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); }
  .vg-toc ol { margin: 0; padding-left: 20px; columns: 2 220px; column-gap: 28px; }
  .vg-toc li { margin: 3px 0; break-inside: avoid; }
  .vg-toc a { text-decoration: none; }
  .vg-toc a:hover { text-decoration: underline; }
  .vg-section { margin: 34px 0 0; scroll-margin-top: 80px; }
  .vg-section h2 { font-size: 24px; margin: 0 0 6px; }
  .vg-section h3 { font-size: 17px; margin: 22px 0 6px; }
  .vg-intro { color: var(--muted); margin: 0 0 10px; }
  .vg-list { list-style: none; margin: 0 0 12px; padding: 0; background: var(--card); border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }
  .vg-list li { padding: 10px 14px; border-top: 1px solid var(--border); }
  .vg-list li:first-child { border-top: 0; }
  .vg-list strong, .vg-list strong a { color: var(--fg); }
  .vg-list strong a { text-decoration: underline; text-decoration-color: var(--border); text-underline-offset: 3px; }
  .vg-line { display: block; color: var(--muted); font-size: 14.5px; margin-top: 2px; }
  .vg-tips { margin: 8px 0 12px; padding-left: 20px; }
  .vg-tips li { margin: 5px 0; }
  .vg-table-wrap { overflow-x: auto; margin: 0 0 12px; border: 1px solid var(--border); border-radius: 12px; }
  .vg-table { width: 100%; border-collapse: collapse; font-size: 14.5px; background: var(--card); }
  .vg-table th { text-align: left; font-size: 12.5px; text-transform: uppercase; letter-spacing: .05em; color: var(--muted); padding: 10px 12px; border-bottom: 1px solid var(--border); }
  .vg-table td { padding: 10px 12px; border-top: 1px solid var(--border); vertical-align: top; }
  .vg-table td:first-child { font-weight: 650; white-space: nowrap; }
  .vg-reviewed { color: var(--muted); font-size: 13px; margin-top: 26px; }
  @media (max-width: 640px) { .vg-table td:first-child { white-space: normal; } .vg-toc ol { columns: 1; } }
"""
