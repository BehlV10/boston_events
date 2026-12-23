"""Pro games by their title, so a team's name can't pick the category: "Knicks vs. Utah Jazz" isn't jazz and
"Sirens vs. Hamilton Havoc" isn't the musical. Same file in nyc_events and boston_events."""
import re

# Home teams of both sites. With the full name on one side of a "vs.", the other side can be anyone.
_HOME = (r"(?:new york|ny) (?:knicks|rangers|islanders|yankees|mets|giants|jets|liberty|sirens|red bulls|city fc)|brooklyn nets|"
         r"new jersey devils|nj/ny gotham|gotham fc|nycfc|boston (?:celtics|bruins|red sox|fleet|legacy)|new england (?:patriots|revolution)")
# Nicknames that only mean the team. The rest (Jazz, Magic, Kings, Heat, Angels) count with their city.
_NICKNAMES = (r"knicks|nets|celtics|76ers|sixers|raptors|cavaliers|cavs|pacers|pistons|bucks|hornets|pelicans|spurs|mavericks|"
              r"grizzlies|timberwolves|nuggets|trail blazers|clippers|lakers|bruins|islanders|canadiens|maple leafs|penguins|flyers|"
              r"blackhawks|red wings|blue jackets|oilers|canucks|yankees|mets|red sox|white sox|orioles|phillies|astros|dodgers|"
              r"patriots|dolphins|steelers|bengals|buccaneers|seahawks|49ers|broncos|chiefs|packers")
_CITY_TEAMS = (r"utah (?:jazz|mammoth)|orlando magic|miami heat|sacramento kings|los angeles (?:kings|angels|rams|chargers|sparks)|"
               r"phoenix (?:suns|mercury)|chicago (?:bulls|bears|cubs|sky)|atlanta (?:hawks|dream|braves|falcons)|houston (?:rockets|texans)|"
               r"washington (?:wizards|capitals|nationals|commanders|mystics)|golden state (?:warriors|valkyries)|"
               r"oklahoma city thunder|minnesota (?:wild|lynx|twins|vikings|frost)|dallas (?:stars|wings|cowboys)|buffalo (?:sabres|bills)|"
               r"carolina (?:hurricanes|panthers)|florida panthers|tampa bay (?:lightning|rays)|ottawa (?:senators|charge)|"
               r"nashville predators|st\.? louis (?:blues|cardinals)|winnipeg jets|calgary flames|colorado avalanche|"
               r"seattle (?:kraken|storm|mariners)|san jose sharks|vegas golden knights|anaheim ducks|philadelphia eagles|"
               r"connecticut sun|indiana fever|las vegas aces")
# Short names that can mean other things: they count in "Eagles v 49ers", where the other side is clearly a team,
# and never after "at" ("Jazz at Patriots Hall")
_SHORT_RE = re.compile(r"(?i)\b(?:jazz|mammoth|magic|heat|kings|angels|rams|chargers|suns|bulls|bears|cubs|hawks|braves|falcons|rockets|texans|"
                       r"wizards|capitals|nationals|commanders|warriors|thunder|wild|twins|vikings|stars|cowboys|sabres|bills|hurricanes|panthers|"
                       r"lightning|rays|senators|predators|blues|cardinals|flames|avalanche|kraken|mariners|sharks|golden knights|ducks|eagles|"
                       r"rangers|devils|giants|jets|liberty|sirens|fleet|revolution|saints|ravens|browns|titans|colts|jaguars|raiders|lions|"
                       r"guardians|tigers|royals|padres|rockies|diamondbacks|brewers|pirates|reds|marlins|blue jays|athletics)\b")
_TEAM_RE = re.compile(rf"(?i)\b(?:{_HOME}|{_NICKNAMES}|{_CITY_TEAMS})\b")
_HOME_RE = re.compile(rf"(?i)\b(?:{_HOME})\b")
_VERSUS_RE = re.compile(r"(?i)\s(vs?\.?|at|@)\s")
# Something held around the game, not the game: a bar's watch party, trivia, an after party
_AROUND_RE = re.compile(r"(?i)\b(?:watch|viewing|after|pre-?game|post-?game) ?part(?:y|ies)\b|\btrivia\b|\bparty\b")


def is_pro_game(title):
    """True when the title is one pro team against another."""
    title = title or ""
    m = _VERSUS_RE.search(title)
    if not m or _AROUND_RE.search(title):
        return False
    a, b = title[:m.start()], title[m.end():]
    if _TEAM_RE.search(a) and _TEAM_RE.search(b):
        return True
    if not m.group(1).lower().startswith("v"):
        return False
    if _TEAM_RE.search(a) and _SHORT_RE.search(b) or _SHORT_RE.search(a) and _TEAM_RE.search(b):
        return True
    return bool(_HOME_RE.search(a) or _HOME_RE.search(b))
