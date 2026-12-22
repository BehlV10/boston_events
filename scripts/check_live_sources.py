"""Run the scraper tests that use saved pages against the real sites instead.

    python scripts/check_live_sources.py

For checking by hand whether a venue's page still reads the way the saved copy in
tests/data/pages/ does. Not part of the test suite, the scrape or the deploy: a venue's site
being down must not stop ours. Prints each failure and exits 1 if there is one.
"""
import os
import sys
import unittest

os.environ["LIVE_PAGES"] = "1"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
sys.path[:0] = [ROOT, TESTS]


def live_tests(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from live_tests(t)
        elif getattr(getattr(t, t._testMethodName, None), "uses_saved_pages", False):
            yield t


if __name__ == "__main__":
    tests = unittest.TestSuite(live_tests(unittest.defaultTestLoader.discover(TESTS)))
    print(f"{tests.countTestCases()} tests against the live sites")
    sys.exit(not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful())
