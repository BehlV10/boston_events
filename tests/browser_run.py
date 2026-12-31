"""Runs a tests/browser/*.mjs script in headless Chrome.

Now and then Chrome doesn't come up on a busy build machine. That says nothing about the site, but it failed the build, so
the day's listings weren't read or published (Boston, Dec 31, 2026). It gets another go then, and only then: a check
that fails is never run again.
"""
import subprocess
import time

NOT_STARTED = "chrome did not start"   # what every script says when it can't reach Chrome
TRIES = 3


def run_page(args, **kw):
    """subprocess.run(args), again when Chrome didn't start. Returns the last run."""
    for attempt in range(1, TRIES + 1):
        proc = subprocess.run(args, **kw)
        if proc.returncode == 0 or NOT_STARTED not in (proc.stdout or "") or attempt == TRIES:
            return proc
        print(f"{NOT_STARTED} (try {attempt} of {TRIES})")
        time.sleep(attempt)
