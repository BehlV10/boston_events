"""Lets a scrape survive a laptop that sleeps or loses its connection, and pick up where it stopped.

- While this computer is asleep or offline, sources wait instead of failing, and a read that was cut off is
  done again once the connection has been steady for a while.
- .cache/<name>_progress.json holds when the run started. It is deleted when the run finishes, so a run that was
  killed, or gave up waiting, is continued by the next one: sources saved since that start are not read again.

Used as RUN.begin(...) ... RUN.steady(...) ... RUN.finish(). Without begin() nothing changes: steady() just calls
the function. This file is the same in nyc_events and boston_events: keep them in step.
"""
import json
import os
import socket
import threading
import time

RESUME_WITHIN = 12 * 3600      # older progress is stale: start over
STEADY_SECS = 15               # a sleeping Mac wakes for a few seconds at a time: too short to read anything
GIVE_UP_SECS = 2 * 3600        # awake time spent waiting in one run
TRIES = 5
_PROBES = (("1.1.1.1", 443), ("8.8.8.8", 443), ("www.google.com", 443))


class Offline(RuntimeError):
    """This computer had no steady connection; says nothing about the source."""


def online():
    for address in _PROBES:
        try:
            socket.create_connection(address, timeout=3).close()
            return True
        except OSError:
            continue
    return False


class ScrapeRun:
    def __init__(self, probe=online, steady_secs=STEADY_SECS, give_up_secs=GIVE_UP_SECS, tick=5.0):
        self._probe, self._steady, self._give_up, self._tick = probe, steady_secs, give_up_secs, tick
        self._lock = threading.Lock()
        self._path = None
        self._clear()

    def _clear(self):
        self.active = False
        self.resumed = False
        self.started = None
        self.waited = 0.0
        self.missed = set()
        self._stop = threading.Event()
        self._last_bad = 0.0        # wall clock: the last moment we were asleep or offline
        self._good_since = None     # monotonic: when the current good stretch began

    # ---- progress -----------------------------------------------------------------------------

    def begin(self, name, cache_dir):
        self._stop.set()
        self._clear()
        self._path = os.path.join(cache_dir, f"{name}_progress.json")
        now, before = time.time(), None
        try:
            with open(self._path, encoding="utf-8") as f:
                before = float(json.load(f)["started"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.resumed = before is not None and 0 <= now - before < RESUME_WITHIN
        self.started = before if self.resumed else now
        self._save()
        self.active = True
        if self._probe():
            self._good_since = time.monotonic() - self._steady
        else:
            self._bad("no connection")
        self._thread = threading.Thread(target=self._watch, args=(self._stop,), daemon=True)
        self._thread.start()
        if self.resumed:
            print(f"continuing the unfinished run from {time.strftime('%b %d %H:%M', time.localtime(self.started))}: "
                  "sources read since then are kept")

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump({"started": self.started}, f)
        except OSError as exc:
            print(f"could not save the run's progress: {exc}")

    def finish(self):
        """End the run; returns how many sources were missed for lack of a connection."""
        if not self.active:
            return 0
        self._stop.set()
        self._thread.join(timeout=10)   # at most one connection check
        self.active = False
        if not self.missed:
            try:
                os.remove(self._path)
            except OSError:
                pass
        if self.waited >= 1:
            print(f"waited {self.waited / 60:.0f} min for the connection; {len(self.missed)} sources left for the next run")
        return len(self.missed)

    def max_age(self, ttl, force=False):
        """How old a saved source may be: its own limit, or anything read since the run being continued began."""
        if not self.resumed:
            return 0 if force else ttl
        since = time.time() - self.started
        return since if force else max(ttl, since)

    # ---- connection ---------------------------------------------------------------------------

    def _bad(self, why):
        with self._lock:
            first, self._good_since, self._last_bad = self._good_since is not None or not self._last_bad, None, time.time()
        if first:
            print(f"scrape paused: {why}")

    def _good(self):
        with self._lock:
            if self._good_since is None:
                self._good_since = time.monotonic()

    def _watch(self, stop):
        wall, mono = time.time(), time.monotonic()
        while not stop.wait(self._tick):
            now_wall, now_mono = time.time(), time.monotonic()
            asleep = (now_wall - wall) - (now_mono - mono)   # the monotonic clock stops while a Mac sleeps
            mono_before, wall, mono = mono, now_wall, now_mono
            if not self._is_steady():
                self.waited += now_mono - mono_before
            if asleep > 5:
                self._bad(f"this computer slept for {asleep / 60:.1f} min")
            if self._probe():
                self._good()
            elif not stop.is_set():
                self._bad("no connection")

    def _is_steady(self):
        with self._lock:
            return self._good_since is not None and time.monotonic() - self._good_since >= self._steady

    def _wait(self):
        """Until the connection has been good for a while. False once the run has waited too long."""
        while self.active and not self._is_steady():
            if self.waited >= self._give_up:
                return False
            time.sleep(min(1.0, self._tick))
        return True

    def steady(self, name, fn, final=()):
        """fn(), done again when sleep or a lost connection cut it off. `final`: errors that are an answer."""
        if not self.active:
            return fn()
        for _ in range(TRIES):
            if not self._wait():
                break
            since, since_mono = time.time(), time.monotonic()

            def cut_off(suspect):
                slept = (time.time() - since) - (time.monotonic() - since_mono) > 5
                if slept:
                    self._bad("this computer slept")
                elif suspect and not self._probe():
                    self._bad("no connection")
                with self._lock:
                    return self._last_bad >= since
            try:
                result = fn()
            except final:
                raise
            except Exception:
                if not cut_off(True):
                    raise
            else:
                # Many readers swallow errors and return a short or empty list
                if not cut_off(not result):
                    return result
        self.missed.add(name)
        raise Offline("no steady connection on this computer")


RUN = ScrapeRun()
