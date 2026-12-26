-- One row per saved list (follow_pages.py). No emails, people's names, IP addresses or anything else about who made it.
CREATE TABLE IF NOT EXISTS lists (
  id   TEXT PRIMARY KEY,   -- SHA-256 of the private link's key. The key itself is never stored.
  view TEXT NOT NULL UNIQUE,  -- the view-only link's id
  data TEXT NOT NULL,      -- {"p": places followed, "h": venues hidden, "s": events starred, "n": what the list is called, if anything}, '' or '-' once deleted
  ver  INTEGER NOT NULL,   -- goes up with each change, so two devices saving at once don't undo each other
  seen INTEGER NOT NULL    -- day (days since 1970) it was last opened; deleted a year after that
);
CREATE INDEX IF NOT EXISTS lists_seen ON lists (seen);
-- How many lists were made each day, for the daily limit
CREATE TABLE IF NOT EXISTS made (day INTEGER PRIMARY KEY, n INTEGER NOT NULL);
