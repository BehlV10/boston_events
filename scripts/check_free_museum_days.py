"""List free_museum_days.json rules not checked in the last 90 days, and explicit dates that have run out.

    python scripts/check_free_museum_days.py

Re-read each listed museum's page, fix the rule if it changed, and set its "checked" date.
Exits 1 when anything needs a look.
"""
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import free_museum_days as F  # noqa: E402


def stale(data, today):
    out = []
    cutoff = today - timedelta(days=F.STALE_DAYS)
    for item in data["museums"] + data.get("programs", []):
        if date.fromisoformat(item["checked"]) < cutoff:
            out.append(f"{item['name']}: last checked {item['checked']} ({item['url']})")
    for m in data["museums"]:
        for p in m["programs"]:
            if p["when"]["type"] == "dates" and max(p["when"]["dates"]) < (today + timedelta(days=31)).isoformat():
                out.append(f"{m['name']} {p['name']}: no dates past {max(p['when']['dates'])}; add the next ones ({p.get('url') or m['url']})")
    return out


if __name__ == "__main__":
    city = sys.argv[sys.argv.index("--city") + 1] if "--city" in sys.argv else "boston"
    problems = stale(F.load(city=city), date.today())
    print("\n".join(problems) or "All free museum day rules are current.")
    sys.exit(1 if problems else 0)
