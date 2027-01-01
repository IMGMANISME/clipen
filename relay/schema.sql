-- Every record as it came. The same one twice is one: a computer's code and the record's own id say which it is.
-- Only the day it came is kept. AUTOINCREMENT, so that a number is never given twice (see days).
CREATE TABLE IF NOT EXISTS records (
  n INTEGER PRIMARY KEY AUTOINCREMENT,
  install TEXT NOT NULL,
  id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  kind TEXT NOT NULL,
  day TEXT NOT NULL,
  received TEXT NOT NULL,
  body TEXT NOT NULL,
  UNIQUE (install, id)
);

-- How many records each computer says it had to throw away before they were sent, in all.
CREATE TABLE IF NOT EXISTS installs (install TEXT PRIMARY KEY, dropped INTEGER NOT NULL, received TEXT NOT NULL);

-- The number each day begins with, so that the last month is read without the whole year; and how much came and was refused.
CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY, first INTEGER NOT NULL, came INTEGER NOT NULL DEFAULT 0, refused INTEGER NOT NULL DEFAULT 0);

-- Codes whose person asked for deletion: what was still on its way from them is not taken. Gone after two days.
CREATE TABLE IF NOT EXISTS forgotten (install TEXT PRIMARY KEY, asked TEXT NOT NULL);

-- How much is kept, worked out by the hour.
CREATE TABLE IF NOT EXISTS room (one INTEGER PRIMARY KEY CHECK (one = 1), bytes INTEGER NOT NULL);
INSERT OR IGNORE INTO room (one, bytes) VALUES (1, 0);
