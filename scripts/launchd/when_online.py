#!/usr/bin/env python3
"""Run a Mac snapshot job once this computer has a steady connection, and again if sleep or a drop cut it off.

    python3 scripts/launchd/when_online.py <command> [args...]

Used by the launchd jobs in this folder, from the job's own clone. Each try: wait for the connection, pull main,
push a snapshot an earlier try committed but could not send (then stop), or run the command. A command that fails
while the computer stayed awake and online is not run again: the site refused us or changed, and asking again
right away would not help. Works with macOS's own python3 (3.9).
"""
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
from scrape_run import online  # noqa: E402

TRIES = 4
STEADY_SECS = 15
GIVE_UP_SECS = 6 * 3600     # awake time; the clock stops while the Mac sleeps


def log(text):
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}", flush=True)


def slept(wall, mono):
    return (time.time() - wall) - (time.monotonic() - mono) > 5


def wait_online(until, probe=online, steady=STEADY_SECS, pause=20):
    """True once the connection held for `steady` seconds without the computer sleeping; False at `until`."""
    said = False
    while time.monotonic() < until:
        wall, mono = time.time(), time.monotonic()
        if probe():
            time.sleep(steady)
            if not slept(wall, mono) and probe():
                return True
        elif not said:
            log("no connection: waiting")
            said = True
        time.sleep(pause)
    return False


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True)


def main(command, probe=online, run=subprocess.call, steady=STEADY_SECS, pause=20, give_up=GIVE_UP_SECS):
    until, code = time.monotonic() + give_up, 1
    for attempt in range(1, TRIES + 1):
        if not wait_online(until, probe, steady, pause):
            log("gave up waiting for a connection")
            return 1
        wall, mono = time.time(), time.monotonic()
        pulled = git("pull", "-q", "--rebase", "--autostash", "origin", "main")
        if pulled.returncode:
            log(f"try {attempt}: git pull failed: {pulled.stderr.strip()[:200]}")
            time.sleep(pause)
            continue
        if git("rev-list", "--count", "origin/main..HEAD").stdout.strip() not in ("", "0"):
            if git("push", "-q", "origin", "HEAD:main").returncode == 0:
                log("sent the snapshot an earlier try could not")
                return 0
            time.sleep(pause)
            continue
        code = run(command, cwd=REPO)
        if code == 0:
            return 0
        if not slept(wall, mono) and probe():
            log(f"the job failed (exit {code}) with the connection up; not trying again")
            return code
        log(f"try {attempt} was cut off by sleep or a lost connection")
    log(f"gave up after {TRIES} tries")
    return code


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    # caffeinate: no idle sleep while the job runs (a closed lid still sleeps)
    sys.exit(main(["/usr/bin/caffeinate", "-i", *sys.argv[1:]]))
