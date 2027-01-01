"""SQLite storage: habits, entries and settings.

An entry is one logged value for one habit on one local date (several a day are fine: they're
combined by the habit's `aggregate`). The API and the `momentum` CLI (which Claude Code runs) write
to the same file at the same time, so: WAL, a busy timeout, and a `revision` counter bumped by
triggers on every change, which the UI polls to notice writes it didn't make.

One connection shared across threads behind a lock (the API is small and local).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS habits (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL,                       -- check | count | amount | duration | scale | time
  unit TEXT NOT NULL DEFAULT '',            -- glasses, km, pages... (duration: minutes; check/scale: '')
  aggregate TEXT NOT NULL DEFAULT 'sum',    -- how a day's entries combine: sum | avg | last | max
  goal TEXT NOT NULL DEFAULT 'at_least',    -- at_least | at_most | between | none (just track it)
  target REAL,                              -- per period; NULL when goal = none (time: minutes after midnight); between: the low end
  target_hi REAL,                           -- between: the high end
  partial REAL,                             -- a looser threshold: reaching it is "partly met"; NULL = none
  partial_label TEXT NOT NULL DEFAULT '',   -- what partly met means here ("under maintenance")
  caveat TEXT NOT NULL DEFAULT '',          -- exceptions to the goal, in words ("10 min to message a friend is fine")
  derive TEXT NOT NULL DEFAULT '',          -- JSON: worked out from other habits, e.g. {"type": "sleep", "bed": 7, "wake": 8}
  period TEXT NOT NULL DEFAULT 'day',       -- day | week | month
  days INTEGER NOT NULL DEFAULT 127,        -- daily habits: weekdays it's due, bit 0 = Monday
  scale_max INTEGER NOT NULL DEFAULT 10,    -- scale habits: ratings run 1..scale_max
  category TEXT NOT NULL DEFAULT '',
  color INTEGER NOT NULL DEFAULT 0,         -- palette slot 0..7
  aliases TEXT NOT NULL DEFAULT '[]',       -- JSON list of other names (for matching what's said)
  description TEXT NOT NULL DEFAULT '',
  sort INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  demo INTEGER NOT NULL DEFAULT 0,
  start_date TEXT NOT NULL,                 -- local date it was created (earlier entries move it back)
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY,
  habit_id INTEGER NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
  date TEXT NOT NULL,                       -- local date, YYYY-MM-DD
  value REAL NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'app',       -- app | claude | cli | import | demo
  tags TEXT NOT NULL DEFAULT '[]',          -- JSON list of short words ("travel", "ill"): context for insights
  auto INTEGER NOT NULL DEFAULT 0,          -- 1 = worked out from other habits (sleep from bedtime + wake-up)
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_habit_date ON entries(habit_id, date);
CREATE INDEX IF NOT EXISTS entries_date ON entries(date);
CREATE TABLE IF NOT EXISTS breaks (            -- vacations, sick days: days that count neither way
  id INTEGER PRIMARY KEY,
  first_day TEXT NOT NULL,                  -- YYYY-MM-DD
  last_day TEXT NOT NULL,                   -- inclusive
  kind TEXT NOT NULL DEFAULT 'vacation',    -- vacation | sick | other
  label TEXT NOT NULL DEFAULT '',
  habits TEXT NOT NULL DEFAULT '[]',        -- JSON habit ids it applies to; [] = every habit
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS routines (          -- several habits logged in one go ("evening routine")
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  aliases TEXT NOT NULL DEFAULT '[]',
  items TEXT NOT NULL DEFAULT '[]',         -- JSON [{"habit_id": 3, "value": "1"}], value optional
  sort INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exercises (         -- things you do in a workout (training.py)
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  kind TEXT NOT NULL,                       -- strength | cardio
  muscle TEXT NOT NULL DEFAULT '',
  aliases TEXT NOT NULL DEFAULT '[]',
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS training (          -- one row per strength set or cardio effort
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  exercise_id INTEGER NOT NULL REFERENCES exercises(id),
  reps INTEGER,                             -- strength
  weight REAL,                              -- kg; NULL = bodyweight
  distance REAL,                            -- cardio, km
  minutes REAL,                             -- cardio
  heart_rate INTEGER,                       -- cardio, average bpm
  note TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'app',
  batch TEXT NOT NULL DEFAULT '',           -- rows logged in one go (what undo removes)
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS training_date ON training(date);
CREATE INDEX IF NOT EXISTS training_exercise ON training(exercise_id, date);
CREATE TABLE IF NOT EXISTS foods (             -- saved foods and meals, per serving (food.py)
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  serving TEXT NOT NULL DEFAULT '',         -- what one serving is ("1 bowl", "100 g")
  kcal REAL NOT NULL,
  protein REAL, carbs REAL, fat REAL, fibre REAL,   -- grams; NULL = not known
  aliases TEXT NOT NULL DEFAULT '[]',
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS food_log (          -- what was eaten; numbers are copied, so editing a food keeps history
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  meal TEXT NOT NULL DEFAULT '',            -- '' | breakfast | lunch | dinner | snack
  name TEXT NOT NULL,
  servings REAL NOT NULL DEFAULT 1,
  kcal REAL NOT NULL,                       -- totals for these servings
  protein REAL, carbs REAL, fat REAL, fibre REAL,
  estimated INTEGER NOT NULL DEFAULT 0,     -- 1 = the numbers are a guess
  note TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT 'app',
  batch TEXT NOT NULL DEFAULT '',
  demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS food_log_date ON food_log(date);
CREATE TABLE IF NOT EXISTS client_ops (        -- ids of writes already done, so a resend from the phone isn't logged twice
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
  k TEXT PRIMARY KEY,
  v INTEGER NOT NULL
);
INSERT OR IGNORE INTO meta(k, v) VALUES ('revision', 0);
"""

# Any change by any writer (API, CLI, another process) bumps the revision.
TRIGGERS = "".join(
    f"CREATE TRIGGER IF NOT EXISTS rev_{t}_{op[0].lower()} AFTER {op} ON {t} "
    "BEGIN UPDATE meta SET v = v + 1 WHERE k = 'revision'; END;\n"
    for t in ("habits", "entries", "settings", "breaks", "routines", "exercises", "training", "foods", "food_log")
    for op in ("INSERT", "UPDATE", "DELETE")
)

# Columns added after the first release: added to existing databases on open.
MIGRATIONS = [
    ("habits", "partial", "REAL"),
    ("habits", "partial_label", "TEXT NOT NULL DEFAULT ''"),
    ("habits", "target_hi", "REAL"),
    ("habits", "caveat", "TEXT NOT NULL DEFAULT ''"),
    ("habits", "derive", "TEXT NOT NULL DEFAULT ''"),
    ("entries", "tags", "TEXT NOT NULL DEFAULT '[]'"),
    ("entries", "auto", "INTEGER NOT NULL DEFAULT 0"),
]

SETTINGS_DEFAULTS: dict[str, Any] = {
    "week_start": "mon",  # mon | sun
    "review_dismissed": "",  # the week (its first day) whose end-of-week review was put away
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.lock = threading.RLock()
        # timeout: the CLI and the API may write at the same moment; wait rather than fail
        self.db = sqlite3.connect(self.path, check_same_thread=False, timeout=15, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA busy_timeout = 15000")
        self._migrate()
        self.db.executescript(SCHEMA + TRIGGERS)
        self._depth = 0

    def _migrate(self) -> None:
        for table, col, decl in MIGRATIONS:
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if cols and col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")

    # -- low level -------------------------------------------------------------------------
    def q(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, tuple(args)).fetchall()]

    def one(self, sql: str, args: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self.q(sql, args)
        return rows[0] if rows else None

    def x(self, sql: str, args: Iterable[Any] = ()) -> int:
        """Execute (committed at once unless inside `transaction()`); returns lastrowid for inserts,
        rowcount otherwise."""
        with self.lock:
            cur = self.db.execute(sql, tuple(args))
            return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All-or-nothing: a batch of entries from one dictation lands together or not at all."""
        with self.lock:
            outer = self._depth == 0
            if outer:
                self.db.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
            except BaseException:
                self._depth -= 1
                if outer:
                    self.db.execute("ROLLBACK")
                raise
            self._depth -= 1
            if outer:
                self.db.execute("COMMIT")

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # -- meta & settings ---------------------------------------------------------------------
    def revision(self) -> int:
        row = self.one("SELECT v FROM meta WHERE k = 'revision'")
        return int(row["v"]) if row else 0

    def settings(self) -> dict[str, Any]:
        out = dict(SETTINGS_DEFAULTS)
        for r in self.q("SELECT key, value FROM settings"):
            if r["key"] in out:
                out[r["key"]] = json.loads(r["value"])
        return out

    def save_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        with self.transaction():
            for k, v in values.items():
                if k in SETTINGS_DEFAULTS:
                    self.x("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                           (k, json.dumps(v)))
        return self.settings()

    def week_start(self) -> int:
        """0 = weeks start on Monday, 6 = on Sunday (date.weekday() numbering)."""
        return 6 if self.settings()["week_start"] == "sun" else 0

    # -- habits ------------------------------------------------------------------------------
    def habits(self, include_archived: bool = False) -> list[dict[str, Any]]:
        where = "" if include_archived else "WHERE archived = 0"
        return [decode(h) for h in self.q(f"SELECT * FROM habits {where} ORDER BY archived, sort, id")]

    def habit(self, hid: int) -> dict[str, Any] | None:
        h = self.one("SELECT * FROM habits WHERE id = ?", (hid,))
        return decode(h) if h else None

    def entries_for(self, hid: int, date_from: str | None = None, date_to: str | None = None) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM entries WHERE habit_id = ?", [hid]
        if date_from:
            sql += " AND date >= ?"
            args.append(date_from)
        if date_to:
            sql += " AND date <= ?"
            args.append(date_to)
        return self.q(sql + " ORDER BY date, id", args)

    def breaks(self, habit_id: int | None = None) -> list[dict[str, Any]]:
        """All breaks, or those that apply to one habit (every-habit breaks included)."""
        rows = [decode_break(b) for b in self.q("SELECT * FROM breaks ORDER BY first_day, id")]
        return rows if habit_id is None else [b for b in rows if not b["habits"] or habit_id in b["habits"]]

    def routines(self) -> list[dict[str, Any]]:
        out = []
        for r in self.q("SELECT * FROM routines ORDER BY sort, id"):
            r["aliases"] = _json_list(r["aliases"])
            r["items"] = [i for i in _json_list(r["items"]) if isinstance(i, dict) and isinstance(i.get("habit_id"), int)]
            out.append(r)
        return out

    def has_demo(self) -> bool:
        return bool(self.one("SELECT 1 AS x FROM habits WHERE demo = 1 LIMIT 1"))


def _json_list(text: str | None) -> list[Any]:
    try:
        v = json.loads(text or "[]")
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def decode_break(b: dict[str, Any]) -> dict[str, Any]:
    b = dict(b)
    b["habits"] = [i for i in _json_list(b["habits"]) if isinstance(i, int)]
    b["demo"] = bool(b["demo"])
    return b


def decode_entry(e: dict[str, Any]) -> dict[str, Any]:
    e = dict(e)
    if "tags" in e:
        e["tags"] = [t for t in _json_list(e["tags"]) if isinstance(t, str)]
    if "auto" in e:
        e["auto"] = bool(e["auto"])
    return e


def decode(h: dict[str, Any]) -> dict[str, Any]:
    h = dict(h)
    h["aliases"] = [a for a in _json_list(h.get("aliases")) if isinstance(a, str)]
    try:
        d = json.loads(h.get("derive") or "null")
    except ValueError:
        d = None
    h["derive"] = d if isinstance(d, dict) else None
    h["archived"] = bool(h["archived"])
    h["demo"] = bool(h["demo"])
    return h
