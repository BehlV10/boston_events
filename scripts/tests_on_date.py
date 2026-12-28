"""Run the tests as if it were another day: python scripts/tests_on_date.py 2027-01-01T00:20 [test_module ...]

The live update runs the tests before it publishes, so a test (or the code under it) that only works on some dates
stops the site on the day it breaks: Dec 25, 26 and 27, 2026 each had one, mostly dates after New Year read in
December. .github/workflows/coming-dates.yml runs this for days still ahead, so they show up while there is time.

Times are New York's. The browser tests are skipped: Chrome keeps the real clock, so its pages wouldn't match.
Needs `pip install time-machine`. This file is the same in nyc_events and boston_events: keep them in step.
"""
import os
import shutil
import sys
import time
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv):
    if not argv:
        sys.exit(__doc__)
    import time_machine
    when = datetime.fromisoformat(argv[0]).replace(tzinfo=ZoneInfo("America/New_York"))
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    for name in ("CHROME", "CHROME_PATH"):
        os.environ.pop(name, None)
    which = shutil.which
    shutil.which = lambda cmd, *a, **k: None if "chrom" in str(cmd).lower() else which(cmd, *a, **k)
    # A file a test writes gets the real clock's time, so a cache saved a moment ago would look days old
    began, shift, getmtime, real = time.time(), when.timestamp() - time.time(), os.path.getmtime, time_machine.escape_hatch.time.time

    def mtime(path):
        saved = getmtime(path)
        return saved + shift if began - 1 <= saved <= real() else saved
    os.path.getmtime = mtime
    print(f"Running the tests as if it were {when:%A, %B %-d, %Y, %-I:%M %p} in New York")
    with time_machine.travel(when, tick=True):
        names = [f"tests.{n}" if not n.startswith("tests") else n for n in argv[1:]]
        run = unittest.main(module=None, argv=["tests"] + (names or ["discover", "-s", "tests"]), exit=False)
    sys.exit(not run.result.wasSuccessful())


if __name__ == "__main__":
    main(sys.argv[1:])
