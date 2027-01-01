"""Workouts: strength sets and cardio efforts, their history and personal bests.

One row in `training` per strength set (reps, kg) or cardio effort (km, minutes, heart rate). A
"workout" is simply what was logged on a date. `log_workout`, `import_rows` (a CSV export read back)
and `delete_rows` are the only write paths, and refill any habit linked to the log
(`habits.rederive_linked`).

Notation, the same in the CLI, the app and dictation, one string per exercise:
  strength  "60x8 60x8 62.5x6"   weight x reps (kg; "135lbx5" converts)
            "100x5x3"            weight x reps x sets
            "3x8@60"             sets x reps @ weight
            "12 10 8"            reps at bodyweight ("+10x5" = 10 kg added)
  cardio    "5km 27:30 150bpm"   distance, time (m:ss, h:mm:ss, 45m, 1h05), average heart rate
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

from . import dates as D
from . import habits as H
from .store import Store, now

KINDS = ("strength", "cardio")
LB_KG = 0.45359237
MILE_KM = 1.609344
E1RM_MAX_REPS = 10  # one-rep-max estimates get unreliable past about ten reps
LINKS = ("workout", "cardio")

# name, kind, muscle, other names. Logging one of these creates it; anything else needs --new.
CATALOGUE: list[tuple[str, str, str, tuple[str, ...]]] = [
    ("Bench press", "strength", "chest", ("bench", "barbell bench press", "flat bench")),
    ("Incline bench press", "strength", "chest", ("incline bench", "incline press")),
    ("Dumbbell bench press", "strength", "chest", ("db bench", "dumbbell press")),
    ("Overhead press", "strength", "shoulders", ("ohp", "shoulder press", "military press")),
    ("Lateral raise", "strength", "shoulders", ("side raise", "lat raise")),
    ("Squat", "strength", "legs", ("back squat", "barbell squat")),
    ("Front squat", "strength", "legs", ()),
    ("Leg press", "strength", "legs", ()),
    ("Lunge", "strength", "legs", ("walking lunge",)),
    ("Leg curl", "strength", "legs", ("hamstring curl",)),
    ("Leg extension", "strength", "legs", ()),
    ("Calf raise", "strength", "legs", ()),
    ("Deadlift", "strength", "back", ("conventional deadlift",)),
    ("Romanian deadlift", "strength", "legs", ("rdl",)),
    ("Hip thrust", "strength", "glutes", ()),
    ("Barbell row", "strength", "back", ("bent over row", "row bb")),
    ("Dumbbell row", "strength", "back", ("db row",)),
    ("Seated cable row", "strength", "back", ("cable row",)),
    ("Lat pulldown", "strength", "back", ("pulldown",)),
    ("Pull-up", "strength", "back", ("pullup", "pull up")),
    ("Chin-up", "strength", "back", ("chinup", "chin up")),
    ("Push-up", "strength", "chest", ("pushup", "press up", "push up")),
    ("Dip", "strength", "chest", ("tricep dip",)),
    ("Bicep curl", "strength", "arms", ("curl", "barbell curl", "dumbbell curl")),
    ("Tricep pushdown", "strength", "arms", ("pushdown", "tricep extension")),
    ("Run", "cardio", "", ("running", "ran", "jog", "treadmill")),
    ("Walk", "cardio", "", ("walking", "walked")),
    ("Cycle", "cardio", "", ("cycling", "bike", "ride", "spin")),
    ("Swim", "cardio", "", ("swimming", "swam")),
    ("Row", "cardio", "", ("rowing", "erg", "rowing machine")),
    ("Elliptical", "cardio", "", ("cross trainer",)),
    ("Hike", "cardio", "", ("hiking",)),
]


class TrainingError(H.HabitError):
    pass


# -- exercises ------------------------------------------------------------------------------------
def exercises(store: Store) -> list[dict[str, Any]]:
    out = store.q("SELECT * FROM exercises ORDER BY name COLLATE NOCASE")
    for e in out:
        e["aliases"] = json.loads(e["aliases"])
    return out


def exercise(store: Store, ex_id: int) -> dict[str, Any]:
    e = next((x for x in exercises(store) if x["id"] == ex_id), None)
    if not e:
        raise TrainingError("no such exercise")
    return e


def _key(s: str) -> str:
    """'Pull-ups' and 'pullup' are the same thing."""
    return " ".join(w.removesuffix("s") if len(w) > 3 and not w.endswith("ss") else w for w in H.norm(s).split()).replace(" ", "")


def find_exercise(store: Store, query: str) -> dict[str, Any] | None:
    """Exact name or alias only (ignoring plurals and hyphens): 'front squat' must never land on
    'Squat'. The user's own exercises first."""
    q = _key(query)
    if not q:
        raise TrainingError("which exercise?")
    mine = exercises(store)
    for pick in (lambda e: [e["name"]], lambda e: e["aliases"]):
        for e in mine:
            if q in [_key(n) for n in pick(e)]:
                return e
    return None


def _catalogue(query: str) -> tuple[str, str, str, tuple[str, ...]] | None:
    q = _key(query)
    return next((c for c in CATALOGUE if q in [_key(c[0]), *(_key(a) for a in c[3])]), None)


def similar(store: Store, query: str) -> list[str]:
    words = {w for w in H.norm(query).split() if len(w) >= 3}
    names = dict.fromkeys([e["name"] for e in exercises(store)] + [c[0] for c in CATALOGUE])
    return [n for n in names if any(w in H.norm(n) for w in words)][:8]


def add_exercise(store: Store, name: str, kind: str = "strength", *, muscle: str = "", aliases: Iterable[str] = (),
                 demo: bool = False) -> dict[str, Any]:
    name = re.sub(r"\s+", " ", name).strip()
    if not H.norm(name) or len(name) > 60:
        raise TrainingError("an exercise needs a name of 1 to 60 characters")
    if kind not in KINDS:
        raise TrainingError("an exercise is strength or cardio")
    names = [name, *(re.sub(r"\s+", " ", a).strip()[:60] for a in aliases if a.strip())]
    for n in names:
        if other := find_exercise(store, n):
            raise TrainingError(f"{n!r} is already used by {other['name']!r}")
    eid = store.x("INSERT INTO exercises(name, kind, muscle, aliases, demo, created_at) VALUES (?,?,?,?,?,?)",
                  (name, kind, muscle.strip()[:30], json.dumps(names[1:][:12]), int(demo), now()))
    return exercise(store, eid)


def delete_exercise(store: Store, ex_id: int) -> None:
    e = exercise(store, ex_id)
    if store.one("SELECT 1 AS x FROM training WHERE exercise_id = ? LIMIT 1", (ex_id,)):
        raise TrainingError(f"{e['name']} has logged sets: delete those first")
    with store.transaction():
        for h in store.habits(include_archived=True):
            if (h.get("derive") or {}).get("exercise") == ex_id:
                store.x("UPDATE habits SET derive = '' WHERE id = ?", (h["id"],))
        store.x("DELETE FROM exercises WHERE id = ?", (ex_id,))


# -- reading the notation --------------------------------------------------------------------------
_NUM = r"\d+(?:\.\d+)?"
_WEIGHT = rf"\+?{_NUM}(?:kg|lbs?)?"


def _tokens(spec: str) -> list[str]:
    s = spec.lower().replace("×", "x").strip()
    s = re.sub(r"(\d)\s*(kg|lbs?|km|k|mi|miles?|metres?|meters?|bpm|hours?|hrs?|h|mins?|minutes?|secs?|reps?)\b", r"\1\2", s)
    s = re.sub(r"(?<=[\dgsw])\s*([x@])\s*(?=[\d+b])", r"\1", s)
    return [t for t in re.split(r"[,;\s]+", s) if t]


def _kg(text: str) -> float | None:
    if text in ("bw", "bodyweight"):
        return None
    m = re.fullmatch(rf"\+?({_NUM})(kg|lbs?)?", text)
    if not m:
        raise TrainingError(f"not a weight: {text!r}")
    v = float(m.group(1)) * (LB_KG if (m.group(2) or "").startswith("lb") else 1)
    if v > 1000:
        raise TrainingError(f"{text!r} is more than 1,000 kg")
    return round(v, 2) or None


def parse_strength(spec: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in _tokens(spec):
        sets, weight = 1, None
        if m := re.fullmatch(rf"(\d+)x(\d+)@({_WEIGHT}|bw|bodyweight)", t):
            sets, reps, weight = int(m.group(1)), int(m.group(2)), _kg(m.group(3))
        elif m := re.fullmatch(rf"({_WEIGHT}|bw|bodyweight)x(\d+)(?:reps?)?(?:x(\d+))?", t):
            weight, reps, sets = _kg(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
        elif m := re.fullmatch(r"(\d+)(?:reps?)?", t):
            reps = int(m.group(1))
        else:
            raise TrainingError(f"can't read the set {t!r} (try 60x8, 100x5x3, 3x8@60, or reps alone for bodyweight)")
        if not 1 <= reps <= 1000 or not 1 <= sets <= 50:
            raise TrainingError(f"{t!r}: reps are 1 to 1000 and sets 1 to 50")
        out += [{"reps": reps, "weight": weight} for _ in range(sets)]
    if not out:
        raise TrainingError("give at least one set, like 60x8")
    if len(out) > 100:
        raise TrainingError("at most 100 sets at a time")
    return out


def parse_time(text: str) -> float | None:
    """Cardio time -> minutes: '27:30' is minutes:seconds (unlike a habit's duration), '1:05:00'
    hours, '45m', '1h05', '90s'. None if it isn't a time."""
    if m := re.fullmatch(r"(?:(\d+):)?(\d{1,3}):([0-5]\d)", text):
        return int(m.group(1) or 0) * 60 + int(m.group(2)) + int(m.group(3)) / 60
    if m := re.fullmatch(rf"(?:({_NUM})(?:h|hr|hrs|hour|hours))?(?:({_NUM})(?:m|min|mins|minute|minutes)?)?", text):
        if m.group(1) or (m.group(2) and text != m.group(2)):  # a bare number could be anything
            return float(m.group(1) or 0) * 60 + float(m.group(2) or 0)
    if m := re.fullmatch(r"(\d+)(?:s|sec|secs)", text):
        return int(m.group(1)) / 60
    return None


def parse_cardio(spec: str) -> dict[str, Any]:
    distance, minutes, hr = None, 0.0, None
    for t in _tokens(spec):
        if re.fullmatch(r"\d{3,}m", t):  # 800m: metres or minutes?
            raise TrainingError(f"{t!r} could be metres or minutes: write {t[:-1]}metres or {t[:-1]}min")
        if m := re.fullmatch(rf"({_NUM})(km|k|mi|mile|miles|metre|metres|meter|meters)", t):
            unit = m.group(2)
            v = float(m.group(1)) * (1 if unit.startswith("k") else MILE_KM if unit.startswith("mi") else 0.001)
            distance = (distance or 0) + v
        elif m := re.fullmatch(r"(?:hr)?(\d{2,3})bpm|hr(\d{2,3})", t):
            hr = int(m.group(1) or m.group(2))
        elif (v := parse_time(t)) is not None:
            minutes += v
        else:
            raise TrainingError(f"can't read {t!r} (try 5km 27:30, 45m, or 150bpm)")
    if distance is None and not minutes:
        raise TrainingError("give a distance (5km) or a time (27:30, 45m)")
    if (distance or 0) > 1000 or minutes > 2880 or (hr is not None and not 30 <= hr <= 250):
        raise TrainingError("that distance, time or heart rate is out of range")
    return {"distance": round(distance, 3) if distance else None, "minutes": round(minutes, 3) or None, "heart_rate": hr}


def _looks_cardio(spec: str) -> bool:
    return any(re.search(r"(km|k|mi|miles?|metres?|meters?|bpm|m|mins?|minutes?|h|hrs?|hours?)$|:", t) for t in _tokens(spec))


def split_item(text: str) -> dict[str, str]:
    """'bench press: 60x8 60x8' -> {exercise, sets}."""
    name, sep, spec = text.partition(":")
    if not sep or not name.strip() or not spec.strip():
        raise TrainingError(f'write it as "exercise: sets", e.g. "bench press: 60x8 60x8" (got {text!r})')
    return {"exercise": name.strip(), "sets": spec.strip()}


# -- writing ---------------------------------------------------------------------------------------
def _day(day: date | str | None, today: date) -> date:
    try:
        d = day if isinstance(day, date) else D.parse_day(day, today)
    except D.DateError as e:
        raise TrainingError(str(e)) from e
    if d > today:
        raise TrainingError(f"{d.isoformat()} is in the future")
    return d


def _insert(store: Store, ds: str, ex_id: int, row: dict[str, Any], *, note: str, source: str, batch: str,
            demo: bool = False) -> None:
    store.x("INSERT INTO training(date, exercise_id, reps, weight, distance, minutes, heart_rate, note, source, batch,"
            " demo, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ds, ex_id, row.get("reps"), row.get("weight"), row.get("distance"), row.get("minutes"),
             row.get("heart_rate"), note, source, batch, int(demo), now()))


def log_workout(store: Store, items: list[dict[str, Any]], *, day: date | str | None = None, source: str = "app",
                today: date | None = None, create: bool = False, demo: bool = False) -> dict[str, Any]:
    """Log several exercises at once, all or nothing. Each item: {exercise, sets, note?}. A name
    not in the user's exercises or the catalogue is an error unless `create`. Returns what was
    logged, any new personal bests, and the habits that were filled from it."""
    today = today or date.today()
    d = _day(day, today)
    batch, ds = uuid.uuid4().hex, d.isoformat()
    results, errors = [], []
    with store.transaction():
        for it in items:
            name, spec = str(it.get("exercise") or "").strip(), str(it.get("sets") or "")
            try:
                ex = find_exercise(store, name)
                if not ex:
                    known = _catalogue(name)
                    if known:
                        ex = add_exercise(store, known[0], known[1], muscle=known[2],
                                          aliases=[a for a in known[3] if not find_exercise(store, a)], demo=demo)
                    elif create:
                        ex = add_exercise(store, name, "cardio" if _looks_cardio(spec) else "strength", demo=demo)
                    else:
                        near = similar(store, name)
                        raise TrainingError("no exercise called that" + (f"; close: {', '.join(near)}" if near else "")
                                            + ". To add it as a new one, use --new")
                rows = parse_strength(spec) if ex["kind"] == "strength" else [parse_cardio(spec)]
                before = bests(store, ex, up_to=ds)
                note = str(it.get("note") or "").strip()[:500]
                for row in rows:
                    _insert(store, ds, ex["id"], row, note=note, source=source, batch=batch, demo=demo)
                results.append({"exercise": ex["name"], "exercise_id": ex["id"], "kind": ex["kind"], "sets": rows,
                                "words": sets_words(ex["kind"], rows), "records": _new_records(ex, rows, before)})
            except TrainingError as e:
                errors.append(f"{name}: {e}")
        if errors:
            raise TrainingError("nothing was logged:\n  " + "\n  ".join(errors))
        if not results:
            raise TrainingError("nothing to log")
        habits = H.rederive_linked(store, LINKS, ds, source)
    return {"date": ds, "logged": results, "habits": habits}


# -- importing an export -----------------------------------------------------------------------------
IMPORT_BATCH = "import-"  # batches `undo` leaves alone: one would take a whole history with it


class _DryRun(Exception):
    pass


def _number(row: dict[str, str], col: str, top: float, places: int) -> float | None:
    """A blank cell is None (so is a weight of 0: bodyweight)."""
    text = row.get(col, "").strip()
    if not text:
        return None
    try:
        v = float(text)
    except ValueError:
        raise TrainingError(f"{col} {text!r} is not a number") from None
    if col == "weight_kg" and v == 0:
        return None
    if not 0 < v <= top or round(v, places) == 0:  # also turns away nan and inf
        raise TrainingError(f"{col} {text!r} is out of range (up to {top:g})")
    return round(v, places)


def _values(row: dict[str, str], kind: str) -> dict[str, Any]:
    """One CSV row's numbers, held to the same limits as the typed notation."""
    reps = _number(row, "reps", 1000, 3)
    weight = _number(row, "weight_kg", 1000, 2)
    distance = _number(row, "distance_km", 1000, 3)
    minutes = _number(row, "minutes", 2880, 3)
    hr = _number(row, "heart_rate", 250, 3)
    if any(v is not None and v != int(v) for v in (reps, hr)):
        raise TrainingError("reps and heart_rate are whole numbers")
    if hr is not None and hr < 30:
        raise TrainingError("heart_rate is 30 to 250")
    if kind == "strength":
        if reps is None:
            raise TrainingError("a strength set needs reps")
        if (distance, minutes, hr) != (None, None, None):
            raise TrainingError("a strength set has no distance, minutes or heart rate")
    else:
        if distance is None and minutes is None:
            raise TrainingError("cardio needs a distance_km or minutes")
        if (reps, weight) != (None, None):
            raise TrainingError("cardio has no reps or weight")
    return {"reps": None if reps is None else int(reps), "weight": weight, "distance": distance, "minutes": minutes,
            "heart_rate": None if hr is None else int(hr)}


def _same_row(ds: str, ex_id: int, r: dict[str, Any], note: str) -> tuple[Any, ...]:
    """What makes two rows the same one. Not the source: the same set is the same set whoever logged it."""
    def near(v: float | None, places: int) -> float | None:
        return None if v is None else round(v, places)

    return (ds, ex_id, r["reps"], near(r["weight"], 2), near(r["distance"], 3), near(r["minutes"], 3), r["heart_rate"],
            note.replace("\r\n", "\n").strip())


def _import_exercise(store: Store, name: str, kind: str) -> tuple[dict[str, Any], bool]:
    """The exercise a row names, creating it if need be (an export is a record of things done, so a
    new name is not a question). Returns (exercise, whether it was created)."""
    if kind and kind not in KINDS:
        raise TrainingError(f"kind is strength or cardio, not {kind!r}")
    ex = find_exercise(store, name)
    known = None
    if not ex:
        known = _catalogue(name)
        if known and kind and known[1] != kind:
            known = None  # the file says this is something else that shares a name
        if known:
            ex = find_exercise(store, known[0])
    if ex:
        if kind and ex["kind"] != kind:
            raise TrainingError(f"{ex['name']} is a {ex['kind']} exercise here, but the file says {kind}")
        return ex, False
    if known:
        return add_exercise(store, known[0], known[1], muscle=known[2],
                            aliases=[a for a in known[3] if not find_exercise(store, a)]), True
    if not kind:
        raise TrainingError("a new exercise needs a kind (strength or cardio)")
    return add_exercise(store, name, kind), True


def import_rows(store: Store, rows: list[tuple[int, dict[str, str]]], *, today: date | None = None,
                dry_run: bool = False) -> dict[str, Any]:
    """Rows of a training export, each (line number, {column: text}), all or nothing. A row already
    in the log is skipped; identical sets are counted, so three 60x8 in the file and one in the log
    adds two. A dry run does all of it and then rolls back, so it reports exactly what would happen."""
    today = today or date.today()
    batch = IMPORT_BATCH + uuid.uuid4().hex
    errors: list[str] = []
    new_exercises: list[str] = []
    added: list[dict[str, Any]] = []
    already = demo = 0
    habits: dict[int, dict[str, Any]] = {}
    try:
        with store.transaction():
            have = Counter(_same_row(r["date"], r["exercise_id"], r, r["note"])
                           for r in store.q("SELECT * FROM training WHERE demo = 0"))
            for line, row in rows:
                source = row.get("source", "").strip().lower()
                if source == "demo":  # made-up data must never pass as real
                    demo += 1
                    continue
                name = row.get("exercise", "").strip()
                try:
                    text = row.get("date", "").strip()
                    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.](\d{2}|\d{4})", text):
                        raise TrainingError(f"not a date: {text!r} (YYYY-MM-DD or DD/MM/YYYY)")
                    ds = _day(text, today).isoformat()
                    if not name:
                        raise TrainingError("no exercise name")
                    ex, created = _import_exercise(store, name, row.get("kind", "").strip().lower())
                    if created:
                        new_exercises.append(ex["name"])
                    values = _values(row, ex["kind"])
                except TrainingError as e:
                    errors.append(f"row {line}: {name + ': ' if name else ''}{e}")
                    if len(errors) > 20:
                        break
                    continue
                note = row.get("note", "").strip()[:500]
                key = _same_row(ds, ex["id"], values, note)
                if have[key]:
                    have[key] -= 1
                    already += 1
                    continue
                _insert(store, ds, ex["id"], values, note=note, batch=batch,
                        source=source if source in H.SOURCES else "import")
                added.append({"date": ds, "exercise": ex["name"], "words": set_words(ex["kind"], values)})
            if errors:
                raise TrainingError("nothing was imported:\n  " + "\n  ".join(errors))
            for ds in sorted({a["date"] for a in added}):
                for h in H.rederive_linked(store, LINKS, ds, "import"):
                    total = habits.setdefault(h["habit_id"], {"habit": h["habit"], "filled": 0, "kept": 0})
                    total["kept" if h.get("kept") else "filled"] += 1
            if dry_run:
                raise _DryRun
    except _DryRun:
        pass
    dates = sorted(a["date"] for a in added)
    return {"rows": len(rows), "added": len(added), "already": already, "demo": demo, "dry_run": dry_run,
            "first": dates[0] if dates else None, "last": dates[-1] if dates else None,
            "new_exercises": new_exercises, "habits": list(habits.values()), "preview": added[:50]}


def delete_rows(store: Store, ids: list[int]) -> list[dict[str, Any]]:
    gone = []
    with store.transaction():
        for i in ids:
            r = store.one("SELECT t.*, e.name AS exercise, e.kind FROM training t JOIN exercises e ON e.id = t.exercise_id WHERE t.id = ?", (i,))
            if r:
                store.x("DELETE FROM training WHERE id = ?", (i,))
                gone.append(r)
        for ds in {r["date"] for r in gone}:
            H.rederive_linked(store, LINKS, ds)
    return gone


def undo(store: Store, source: str) -> list[dict[str, Any]]:
    """Take back everything the last `log_workout` from `source` wrote. Imported rows keep their
    original source but are not something to undo."""
    last = store.one("SELECT batch FROM training WHERE source = ? AND batch NOT LIKE ? ORDER BY id DESC LIMIT 1",
                     (source, IMPORT_BATCH + "%"))
    if not last:
        return []
    return delete_rows(store, [r["id"] for r in store.q("SELECT id FROM training WHERE batch = ?", (last["batch"],))])


# -- words -----------------------------------------------------------------------------------------
def fmt_time(minutes: float) -> str:
    s = int(round(minutes * 60))
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def set_words(kind: str, r: dict[str, Any]) -> str:
    if kind == "strength":
        return f"{H.fmt_number(r['weight'])} kg x {r['reps']}" if r.get("weight") else f"{r['reps']} reps"
    parts = []
    if r.get("distance"):
        parts.append(f"{H.fmt_number(r['distance'])} km")
    if r.get("minutes"):
        parts.append(f"in {fmt_time(r['minutes'])}" if parts else fmt_time(r["minutes"]))
    if pace := pace_of(r.get("distance"), r.get("minutes")):
        parts.append(f"({fmt_time(pace)}/km)")
    if r.get("heart_rate"):
        parts.append(f"{r['heart_rate']} bpm")
    return " ".join(parts)


def sets_words(kind: str, rows: list[dict[str, Any]]) -> str:
    """'60 kg x 8 (x3), 62.5 kg x 6'."""
    runs: list[list[Any]] = []
    for r in rows:
        w = set_words(kind, r)
        if runs and runs[-1][0] == w:
            runs[-1][1] += 1
        else:
            runs.append([w, 1])
    return ", ".join(w + (f" (x{n})" if n > 1 else "") for w, n in runs)


def pace_of(distance: float | None, minutes: float | None) -> float | None:
    return minutes / distance if distance and minutes else None


# -- history and bests -----------------------------------------------------------------------------
def e1rm(weight: float | None, reps: int | None) -> float | None:
    """Estimated one-rep max (Epley: w x (1 + reps / 30)). An estimate, only for 1-10 reps."""
    if not weight or not reps or reps > E1RM_MAX_REPS:
        return None
    return round(weight if reps == 1 else weight * (1 + reps / 30), 1)


def bests(store: Store, ex: dict[str, Any], *, up_to: str | None = None) -> dict[str, float]:
    rows = store.q("SELECT * FROM training WHERE exercise_id = ? AND date <= ?", (ex["id"], up_to or "9999-12-31"))
    return _bests(ex["kind"], rows)


def _bests(kind: str, rows: list[dict[str, Any]]) -> dict[str, float]:
    out: dict[str, float] = {}

    def keep(key: str, v: float | None, better=max) -> None:
        if v:
            out[key] = better(out[key], v) if key in out else v

    for r in rows:
        if kind == "strength":
            keep("weight", r.get("weight"))
            keep("e1rm", e1rm(r.get("weight"), r.get("reps")))
            if not r.get("weight"):
                keep("reps", r.get("reps"))
        else:
            keep("distance", r.get("distance"))
            keep("minutes", r.get("minutes"))
            if (r.get("distance") or 0) >= 1:  # a short sprint's pace isn't comparable
                keep("pace", pace_of(r.get("distance"), r.get("minutes")), min)
    return out


def _new_records(ex: dict[str, Any], rows: list[dict[str, Any]], before: dict[str, float]) -> list[str]:
    """Which bests these rows beat (nothing on an exercise's first log: everything would be one)."""
    after = _bests(ex["kind"], rows)
    words = {"weight": lambda v: f"heaviest weight: {H.fmt_number(v)} kg",
             "e1rm": lambda v: f"best estimated one-rep max: {H.fmt_number(v)} kg",
             "reps": lambda v: f"most reps: {int(v)}",
             "distance": lambda v: f"longest: {H.fmt_number(v)} km",
             "pace": lambda v: f"fastest pace: {fmt_time(v)}/km"}
    return [say(after[k]) for k, say in words.items()
            if k in after and k in before and (after[k] < before[k] - 1e-6 if k == "pace" else after[k] > before[k] + 1e-6)]


def _summary(kind: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """One exercise on one day."""
    if kind == "strength":
        return {"sets": len(rows), "reps": sum(r["reps"] or 0 for r in rows),
                "volume": round(sum((r["reps"] or 0) * (r["weight"] or 0) for r in rows), 1),
                "weight": max((r["weight"] or 0 for r in rows), default=0) or None,
                "e1rm": max((v for r in rows if (v := e1rm(r["weight"], r["reps"]))), default=None)}
    distance = sum(r["distance"] or 0 for r in rows) or None
    minutes = sum(r["minutes"] or 0 for r in rows) or None
    timed = [r for r in rows if r["distance"] and r["minutes"]]
    return {"efforts": len(rows), "distance": distance, "minutes": minutes,
            "pace": pace_of(sum(r["distance"] for r in timed), sum(r["minutes"] for r in timed))}


def history(store: Store, ex_id: int, *, today: date | None = None) -> dict[str, Any]:
    ex = exercise(store, ex_id)
    rows = store.q("SELECT * FROM training WHERE exercise_id = ? AND date <= ? ORDER BY date, id",
                   (ex_id, (today or date.today()).isoformat()))
    days: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        days.setdefault(r["date"], []).append(r)
    return {"exercise": ex, "bests": _bests(ex["kind"], rows),
            "days": [{"date": d, "words": sets_words(ex["kind"], rs), "rows": rs, **_summary(ex["kind"], rs)}
                     for d, rs in days.items()]}


def overview(store: Store, date_from: date, date_to: date, *, today: date | None = None) -> dict[str, Any]:
    """Weekly totals, each day's workout and each exercise's bests, for one date range."""
    today = today or date.today()
    date_to = min(date_to, today)
    ws = store.week_start()
    exs = {e["id"]: e for e in exercises(store)}
    rows = store.q("SELECT * FROM training WHERE date <= ? ORDER BY date, id", (date_to.isoformat(),))
    if rows:  # don't draw empty weeks from before the first workout
        date_from = max(date_from, date.fromisoformat(rows[0]["date"]))
    date_from = min(date_from, date_to)
    first = D.period_start(date_from, "week", ws)
    weeks: dict[str, dict[str, Any]] = {}
    d = first
    while d <= date_to:
        weeks[d.isoformat()] = {"start": d.isoformat(), "label": D.period_label(d, "week"), "days": set(), "sets": 0,
                                "volume": 0.0, "cardio_km": 0.0, "cardio_min": 0.0}
        d += timedelta(days=7)
    days: dict[str, dict[int, list[dict[str, Any]]]] = {}
    per_ex: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        per_ex.setdefault(r["exercise_id"], []).append(r)
        if r["date"] < date_from.isoformat():
            continue
        days.setdefault(r["date"], {}).setdefault(r["exercise_id"], []).append(r)
    for ds, by_ex in days.items():
        w = weeks[D.period_start(datetime.fromisoformat(ds).date(), "week", ws).isoformat()]
        w["days"].add(ds)
        for ex_id, rs in by_ex.items():
            s = _summary(exs[ex_id]["kind"], rs)
            if exs[ex_id]["kind"] == "strength":
                w["sets"] += s["sets"]
                w["volume"] += s["volume"]
            else:
                w["cardio_km"] += s["distance"] or 0
                w["cardio_min"] += s["minutes"] or 0
    return {
        "range": {"from": date_from.isoformat(), "to": date_to.isoformat()},
        "weeks": [{**w, "days": len(w["days"]), "volume": round(w["volume"], 1), "cardio_km": round(w["cardio_km"], 2),
                   "cardio_min": round(w["cardio_min"], 1)} for w in weeks.values()],
        "days": [{"date": ds, "exercises": [{"exercise": exs[i]["name"], "exercise_id": i, "kind": exs[i]["kind"],
                                             "words": sets_words(exs[i]["kind"], rs), "rows": rs, **_summary(exs[i]["kind"], rs)}
                                            for i, rs in by_ex.items()]}
                 for ds, by_ex in sorted(days.items(), reverse=True)],
        "exercises": [{**e, "last": per_ex[i][-1]["date"] if i in per_ex else None,
                       "sessions": len({r["date"] for r in per_ex.get(i, [])}),
                       "bests": _bests(e["kind"], per_ex.get(i, []))} for i, e in exs.items()],
        "catalogue": [c[0] for c in CATALOGUE if not find_exercise(store, c[0])],
    }
