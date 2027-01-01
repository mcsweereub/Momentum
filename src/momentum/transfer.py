"""CSV export (a backup you can open anywhere) and import (a phone or watch export, another app).

Export columns: date, habit, value, note, source, tags. Import takes the same columns, or any CSV
with a date column and a value column for one habit you name (steps from a health app). Imported rows
go through `habits.log_many`: all-or-nothing, the usual value rules, source "import".

The workout log has its own export and `import_training`, which writes through `training.import_rows`.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime
from typing import Any

from . import habits as H
from . import training
from .store import Store, decode_entry

EXPORT_COLS = ["date", "habit", "value", "note", "source", "tags"]
MAX_ROWS = 20_000


def export_csv(store: Store) -> str:
    habits = {h["id"]: h for h in store.habits(include_archived=True)}
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(EXPORT_COLS)
    for e in store.q("SELECT * FROM entries WHERE auto = 0 ORDER BY date, id"):
        e = decode_entry(e)
        h = habits.get(e["habit_id"])
        if not h:
            continue
        value = H.fmt_clock(e["value"]) if h["kind"] == "time" else (f"{e['value']:g}")
        w.writerow([e["date"], h["name"], value, e["note"], e["source"], ";".join(e["tags"])])
    return buf.getvalue()


LOG_EXPORTS = {
    "training": "SELECT t.date, e.name AS exercise, e.kind, t.reps, t.weight AS weight_kg, t.distance AS distance_km, t.minutes,"
                " t.heart_rate, t.note, t.source FROM training t JOIN exercises e ON e.id = t.exercise_id ORDER BY t.date, t.id",
    "food": "SELECT date, meal, name, servings, kcal, protein, carbs, fat, fibre, estimated, note, source FROM food_log"
            " ORDER BY date, id",
}


def export_log(store: Store, what: str) -> str:
    """The workout or food log as CSV (the habit export doesn't hold them)."""
    rows = store.q(LOG_EXPORTS[what])
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([c[0] for c in store.db.execute(LOG_EXPORTS[what] + " LIMIT 0").description])
    w.writerows(r.values() for r in rows)
    return buf.getvalue()


TRAINING_COLS = ("date", "exercise", "kind", "reps", "weight_kg", "distance_km", "minutes", "heart_rate", "note", "source")
MAX_TRAINING_ROWS = 100_000  # one row per set, so years of lifting pass MAX_ROWS


def import_training(store: Store, text: str, *, dry_run: bool = False, today: date | None = None) -> dict[str, Any]:
    """Read back what `export_log(store, "training")` wrote. Only that format: date and exercise must
    be there, and an unknown column is refused rather than dropped (ignoring a `weight_lbs` would
    turn every set into a bodyweight one)."""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    try:
        header = [c.strip().lower() for c in next(reader, [])]
        data = [(n, r) for n, r in enumerate(reader, start=2) if any(c.strip() for c in r)]
    except csv.Error as e:
        raise H.HabitError(f"not a readable CSV file: {e}") from e
    if not {"date", "exercise"} <= set(header) or not set(header) <= set(TRAINING_COLS) or len(set(header)) != len(header):
        raise H.HabitError("not a Momentum training export. Its columns are " + ", ".join(TRAINING_COLS)
                           + f"; this file has {', '.join(header) or 'none'}. Other apps' exports aren't supported.")
    if not data:
        raise H.HabitError("the file has a header row but no rows of data")
    if len(data) > MAX_TRAINING_ROWS:
        raise H.HabitError(f"at most {MAX_TRAINING_ROWS:,} rows at a time")
    shifted = [n for n, r in data if any(c.strip() for c in r[len(header):])]
    if shifted:
        raise H.HabitError(f"nothing was imported: row {shifted[0]} has more cells than there are columns"
                           " (a comma in a note needs quotes around the note)")
    return training.import_rows(store, [(n, dict(zip(header, r, strict=False))) for n, r in data],
                                today=today, dry_run=dry_run)


def _day(text: str) -> date:
    """'2026-12-01', '2026-12-01 07:30:00', '2026-12-01T07:30', '01/12/2026' (day first)."""
    s = text.strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return date.fromisoformat(m.group(1))
    m = re.match(r"(\d{1,2})[/.](\d{1,2})[/.](\d{2,4})", s)
    if m:
        y = int(m.group(3))
        return date(y + 2000 if y < 100 else y, int(m.group(2)), int(m.group(1)))
    try:
        return datetime.fromisoformat(s).date()
    except ValueError as e:
        raise H.HabitError(f"not a date: {text!r}") from e


def _col(header: list[str], want: str | None, fallbacks: tuple[str, ...]) -> int | None:
    low = [h.strip().lower() for h in header]
    for name in ([want] if want else []) + list(fallbacks):
        if name and name.lower() in low:
            return low.index(name.lower())
    if want:
        raise H.HabitError(f"no column {want!r} (columns: {', '.join(header)})")
    return None


def import_csv(store: Store, text: str, *, habit: str | None = None, date_col: str | None = None, value_col: str | None = None,
               habit_col: str | None = None, note_col: str | None = None, mode: str = "add", dry_run: bool = False,
               today: date | None = None) -> dict[str, Any]:
    """Rows -> entries. With `habit`, every row is for that habit (only date and value columns are
    needed); otherwise a habit column names it per row. `mode` 'set' replaces each day's value
    (safe to import the same file twice); 'add' adds. Several rows for one habit and day are summed
    first (a step count split by hour), then logged as one value. Returns {rows, items, logged}."""
    today = today or date.today()
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    if len(rows) < 2:
        raise H.HabitError("the file needs a header row and at least one row of data")
    if len(rows) > MAX_ROWS:
        raise H.HabitError(f"at most {MAX_ROWS:,} rows at a time")
    header, data = rows[0], [r for r in rows[1:] if any(c.strip() for c in r)]
    di = _col(header, date_col, ("date", "day", "start", "startdate", "start date"))
    vi = _col(header, value_col, ("value", "amount", "qty", "quantity", "count", "steps"))
    hi = None if habit else _col(header, habit_col, ("habit", "name"))
    ni = _col(header, note_col, ("note", "notes"))
    if di is None or vi is None:
        raise H.HabitError(f"couldn't find the date and value columns (columns: {', '.join(header)}); name them")
    if hi is None and not habit:
        raise H.HabitError("say which habit these rows are for, or include a habit column")
    fixed = H.find_habit(store, habit) if habit else None
    grouped: dict[tuple[int, str], dict[str, Any]] = {}
    errors = []
    for n, r in enumerate(data, start=2):
        try:
            h = fixed or H.find_habit(store, r[hi])  # type: ignore[index]
            d = _day(r[di])
            raw = r[vi].strip()
            v = H.parse_value(h, raw) if raw else None
            key = (h["id"], d.isoformat())
            g = grouped.setdefault(key, {"habit": f"#{h['id']}", "date": d, "values": [], "note": "", "kind": h["kind"], "name": h["name"]})
            if v is not None:
                g["values"].append(v)
            if ni is not None and r[ni].strip():
                g["note"] = (g["note"] + "; " + r[ni].strip()).strip("; ")[:500]
        except (H.HabitError, IndexError, ValueError) as e:
            errors.append(f"row {n}: {e}")
        if len(errors) > 20:
            break
    if errors:
        raise H.HabitError("nothing was imported:\n  " + "\n  ".join(errors))
    items = []
    for g in grouped.values():
        if not g["values"]:
            continue
        habit_row = store.habit(int(g["habit"][1:]))
        assert habit_row
        value = H.combine(habit_row, g["values"]) if habit_row["kind"] != "check" else 1.0
        items.append({"habit": g["habit"], "value": value, "date": g["date"], "note": g["note"], "set": mode == "set"})
    preview = [{"habit": g["name"], "date": g["date"].isoformat(), "value": H.fmt_value(store.habit(int(g["habit"][1:])) or {}, i["value"])}
               for g, i in zip([g for g in grouped.values() if g["values"]], items, strict=True)][:50]
    if dry_run:
        return {"rows": len(data), "items": len(items), "logged": 0, "preview": preview}
    H.log_many(store, items, source="import", today=today)
    return {"rows": len(data), "items": len(items), "logged": len(items), "preview": preview}
