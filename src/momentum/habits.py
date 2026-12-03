"""Habits and entries: what a habit can be, checking values, matching names, and logging.

Every write of an entry (the UI, the CLI, Claude Code through the CLI, demo data) goes through
`log` / `update_entry` / `delete_entry` here, so the same rules hold whoever logs.

Kinds:
  check     done / not done (value 1). Per week or month the target counts days done.
  count     whole numbers that add up (glasses of water, push-ups, coffees).
  amount    decimal numbers with a unit (km run, pages read, kg). Usually summed; weight-like
            measures use aggregate 'last'.
  duration  minutes (meditation, sleep, screen time); shown as 1h 30m.
  scale     a rating 1..scale_max (mood, energy); a day's ratings are averaged.
  time      a time of day, minutes after midnight 0..1439 (bedtime, wake-up); the day keeps the
            latest. Compared around the target, so 23:40 is "before 00:00" and 00:45 is 45 min
            after it. A bedtime is logged on the date the evening started, even when it's after
            midnight.

A target can have a second, looser threshold (`partial`, named by `partial_label`): reaching it is
"partly met" (bed within 30 minutes of midnight; calories over the 2,000 target but under 2,500
maintenance). How well a period went is also given as a margin: by how much it beat or missed the
target (20 min early, 150 kcal under).
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from .dates import ALL_DAYS, DateError, iso, parse_day
from .store import Store, now

KINDS = ("check", "count", "amount", "duration", "scale", "time")
AGGREGATES = ("sum", "avg", "last", "max")
GOALS = ("at_least", "at_most", "none")
PERIODS = ("day", "week", "month")
SOURCES = ("app", "claude", "cli", "demo")
DEFAULT_AGGREGATE = {"check": "sum", "count": "sum", "amount": "sum", "duration": "sum", "scale": "avg", "time": "last"}
MAX_VALUE = 1e9
DAY_MIN = 1440


# -- times of day ------------------------------------------------------------------------------
def rel_minutes(v: float, ref: float) -> float:
    """Signed minutes from `ref` to `v` on a 24h clock, the short way round (-720..720):
    23:40 vs 00:00 = -20, 00:45 vs 00:00 = +45."""
    return ((v - ref + 720) % DAY_MIN) - 720


def on_axis(habit: dict[str, Any], v: float) -> float:
    """A value as a number that compares and averages correctly. Times become minutes on a
    continuous axis around the target (with a midnight target: 00:45 -> 45, 23:40 -> -20), so
    "before" means smaller across midnight. Untargeted times centre on midnight. Everything else
    is unchanged. Charts label the axis back as clock times (mod 24h)."""
    if habit["kind"] != "time":
        return v
    ref = habit["target"] if habit.get("target") is not None else 0.0
    return ref + rel_minutes(v, ref)


def parse_clock(text: str) -> float:
    """'23:30', '2330', '11:30pm', '11pm', '12:45am', '0:45', '7' -> minutes after midnight.
    12am = midnight, 12pm = noon."""
    s = text.strip().lower().replace(".", ":").replace(" ", "")
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?(am|pm)?", s)
    if not m:
        raise HabitError(f"not a time of day: {text!r} (try 23:30, 11:30pm or 00:45)")
    h, mm, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ap:
        if not 1 <= h <= 12:
            raise HabitError(f"not a time of day: {text!r}")
        h = (h % 12) + (12 if ap == "pm" else 0)
    if h == 24 and mm == 0:
        h = 0
    if not (0 <= h <= 23 and 0 <= mm <= 59):
        raise HabitError(f"not a time of day: {text!r}")
    return float(h * 60 + mm)


def fmt_clock(minutes: float) -> str:
    m = int(round(minutes)) % DAY_MIN
    return f"{m // 60:02d}:{m % 60:02d}"


class HabitError(ValueError):
    """Something the user (or Claude) asked for that can't be done; the message says why."""


class NotFound(HabitError):
    def __init__(self, query: str, names: list[str]):
        self.query, self.names = query, names
        listing = ", ".join(names) if names else "none yet"
        super().__init__(f"no habit matches {query!r}. Habits: {listing}")


class Ambiguous(HabitError):
    def __init__(self, query: str, names: list[str]):
        self.query, self.names = query, names
        super().__init__(f"{query!r} could be: {', '.join(names)}. Use the full name.")


# -- habits ------------------------------------------------------------------------------------
HABIT_FIELDS = ("name", "kind", "unit", "aggregate", "goal", "target", "partial", "partial_label", "period", "days", "scale_max", "category",
                "color", "aliases", "description", "sort", "archived")


def clean_habit(values: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge `values` over `existing` (or defaults) and check the result makes sense together."""
    h: dict[str, Any] = dict(existing or {})
    h.update({k: v for k, v in values.items() if k in HABIT_FIELDS})
    name = str(h.get("name") or "").strip()
    if not name or len(name) > 60:
        raise HabitError("a habit needs a name of 1 to 60 characters")
    h["name"] = re.sub(r"\s+", " ", name)
    kind = h.get("kind") or "check"
    if kind not in KINDS:
        raise HabitError(f"kind must be one of {', '.join(KINDS)}")
    h["kind"] = kind
    if existing and existing["kind"] != kind and _has_entries_hint(existing):
        # changing what the numbers mean would make old entries wrong
        if {existing["kind"], kind} - {"count", "amount"}:
            raise HabitError(f"can't change a {existing['kind']} habit into a {kind} habit once it has entries")
    h["unit"] = "" if kind in ("check", "scale", "time") else ("min" if kind == "duration" else str(h.get("unit") or "").strip()[:20])
    agg = h.get("aggregate") or DEFAULT_AGGREGATE[kind]
    if "kind" in values and "aggregate" not in values and not existing:
        agg = DEFAULT_AGGREGATE[kind]
    if agg not in AGGREGATES:
        raise HabitError(f"aggregate must be one of {', '.join(AGGREGATES)}")
    if kind == "check":
        agg = "sum"
    if kind == "scale" and agg == "sum":
        agg = "avg"
    if kind == "time" and agg in ("sum", "max"):
        agg = "last"  # a day has one bedtime: adding times up means nothing
    h["aggregate"] = agg
    period = h.get("period") or "day"
    if period not in PERIODS:
        raise HabitError(f"period must be one of {', '.join(PERIODS)}")
    h["period"] = period
    goal = h.get("goal") or "at_least"
    if goal not in GOALS:
        raise HabitError(f"goal must be one of {', '.join(GOALS)}")
    h["goal"] = goal
    scale_max = int(h.get("scale_max") or 10)
    if not 2 <= scale_max <= 100:
        raise HabitError("a rating scale runs from 1 to between 2 and 100")
    h["scale_max"] = scale_max
    target = h.get("target")
    if goal == "none":
        target = None
    else:
        if target is None and kind == "check":
            target = 1
        if target is None:
            raise HabitError("a target is needed (or set the goal to 'none' to just track it)")
        target = float(target)
        if not 0 <= target <= MAX_VALUE:
            raise HabitError("the target must be 0 or more")
        if kind == "check":
            most = {"day": 1, "week": 7, "month": 31}[period]
            if period == "day":
                target = 1 if goal == "at_least" else target
            if target > most or target != int(target):
                raise HabitError(f"a done/not-done habit can be done at most {most} time(s) a {period}")
        if kind == "scale" and not (goal == "at_most" and target == 0) and not 1 <= target <= scale_max:
            raise HabitError(f"a rating target must be between 1 and {scale_max}")
        if kind == "time":
            if target >= DAY_MIN:
                raise HabitError("a time target is minutes after midnight, 0 to 1439 (00:00 to 23:59)")
        elif goal == "at_least" and target == 0:
            raise HabitError("'at least 0' is always met: give a target above 0, or set the goal to 'none'")
    h["target"] = target
    # the looser second threshold: reaching it (but not the target) is "partly met"
    partial = h.get("partial")
    if partial is None or goal == "none" or (kind == "check" and period == "day"):
        partial = None
    else:
        partial = float(partial)
        if kind == "time":
            if not 0 <= partial < DAY_MIN:
                raise HabitError("a time threshold is 00:00 to 23:59")
            looser = rel_minutes(partial, target) * (1 if goal == "at_most" else -1)
        else:
            if not 0 <= partial <= MAX_VALUE:
                raise HabitError("the partly-met threshold must be 0 or more")
            looser = (partial - target) * (1 if goal == "at_most" else -1)
        if looser <= 0:
            side = "above" if goal == "at_most" else "below"
            if kind == "time":
                side = "later than" if goal == "at_most" else "earlier than"
            raise HabitError(f"the partly-met threshold has to be {side} the target (it's the looser one)")
    h["partial"] = partial
    label = re.sub(r"\s+", " ", str(h.get("partial_label") or "")).strip()[:40]
    h["partial_label"] = label if partial is not None else ""
    days = int(h.get("days") if h.get("days") is not None else ALL_DAYS)
    if not 1 <= days <= ALL_DAYS:
        raise HabitError("pick at least one weekday")
    h["days"] = days if period == "day" else ALL_DAYS
    h["category"] = str(h.get("category") or "").strip()[:40]
    h["description"] = str(h.get("description") or "").strip()[:300]
    color = int(h.get("color") or 0)
    h["color"] = color % 8
    aliases = h.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [a for a in re.split(r"[,;]", aliases)]
    clean_aliases: list[str] = []
    for a in aliases:
        a = re.sub(r"\s+", " ", str(a)).strip()[:60]
        if a and a.lower() != h["name"].lower() and a.lower() not in (x.lower() for x in clean_aliases):
            clean_aliases.append(a)
    h["aliases"] = clean_aliases[:12]
    h["sort"] = int(h.get("sort") or 0)
    h["archived"] = bool(h.get("archived"))
    return h


def _has_entries_hint(existing: dict[str, Any]) -> bool:
    return bool(existing.get("_entries"))


def _check_alias_clash(store: Store, h: dict[str, Any], hid: int | None) -> None:
    taken: dict[str, str] = {}
    for other in store.habits(include_archived=True):
        if other["id"] == hid:
            continue
        for n in [other["name"], *other["aliases"]]:
            taken[norm(n)] = other["name"]
    for n in [h["name"], *h["aliases"]]:
        if norm(n) in taken:
            raise HabitError(f"{n!r} is already used by {taken[norm(n)]!r}")


def create_habit(store: Store, values: dict[str, Any], *, today: date | None = None, demo: bool = False) -> dict[str, Any]:
    h = clean_habit(values)
    _check_alias_clash(store, h, None)
    if "color" not in values:  # next free palette slot, so habits look different by default
        used = [x["color"] for x in store.habits()]
        h["color"] = min(range(8), key=lambda s: (used.count(s), s))
    if "sort" not in values:
        h["sort"] = ((store.one("SELECT MAX(sort) AS m FROM habits") or {}).get("m") or 0) + 1
    hid = store.x(
        "INSERT INTO habits(name, kind, unit, aggregate, goal, target, partial, partial_label, period, days, scale_max, category, color, aliases,"
        " description, sort, archived, demo, start_date, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (h["name"], h["kind"], h["unit"], h["aggregate"], h["goal"], h["target"], h["partial"], h["partial_label"], h["period"], h["days"], h["scale_max"],
         h["category"], h["color"], json.dumps(h["aliases"]), h["description"], h["sort"], int(h["archived"]), int(demo),
         iso(today or date.today()), now()),
    )
    return store.habit(hid)  # type: ignore[return-value]


def update_habit(store: Store, hid: int, values: dict[str, Any]) -> dict[str, Any]:
    existing = store.habit(hid)
    if not existing:
        raise HabitError("no such habit")
    existing["_entries"] = bool(store.one("SELECT 1 AS x FROM entries WHERE habit_id = ? LIMIT 1", (hid,)))
    h = clean_habit(values, existing)
    _check_alias_clash(store, h, hid)
    store.x(
        "UPDATE habits SET name=?, kind=?, unit=?, aggregate=?, goal=?, target=?, partial=?, partial_label=?, period=?, days=?, scale_max=?, category=?,"
        " color=?, aliases=?, description=?, sort=?, archived=? WHERE id=?",
        (h["name"], h["kind"], h["unit"], h["aggregate"], h["goal"], h["target"], h["partial"], h["partial_label"], h["period"], h["days"], h["scale_max"],
         h["category"], h["color"], json.dumps(h["aliases"]), h["description"], h["sort"], int(h["archived"]), hid),
    )
    return store.habit(hid)  # type: ignore[return-value]


def delete_habit(store: Store, hid: int) -> int:
    return store.x("DELETE FROM habits WHERE id = ?", (hid,))


# -- matching what was said to a habit --------------------------------------------------------
def norm(s: str) -> str:
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _singular(s: str) -> str:
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in s.split())


def find_habit(store: Store, query: str) -> dict[str, Any]:
    """The habit `query` means: exact name or alias, then singular/plural, then a name starting
    with it, then one containing it (or contained in it: 'glasses of water' -> Water), then a
    shared word. The first stage with exactly one habit wins; several = Ambiguous."""
    q = norm(query)
    if not q:
        raise HabitError("which habit?")
    active = store.habits()
    archived = [h for h in store.habits(include_archived=True) if h["archived"]]
    names = lambda h: [norm(h["name"]), *(norm(a) for a in h["aliases"])]  # noqa: E731
    # an id given directly ("#3" or "3"): the CLI's listings show them
    if m := re.fullmatch(r"#?(\d+)", query.strip()):
        h = store.habit(int(m.group(1)))
        if h:
            return h
    stages = [
        lambda n: n == q,
        lambda n: _singular(n) == _singular(q),
        lambda n: n.startswith(q) or any(w.startswith(q) for w in n.split()) if len(q) >= 3 else False,
        lambda n: (q in n or n in q) if min(len(q), len(n)) >= 3 else False,
        lambda n: bool({w for w in _singular(n).split() if len(w) >= 3} & {w for w in _singular(q).split() if len(w) >= 3}),
    ]
    for i, test in enumerate(stages):
        pool = active if i else active + archived  # archived habits only by their exact name
        hits = [h for h in pool if any(test(n) for n in names(h))]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise Ambiguous(query, [h["name"] for h in hits])
    raise NotFound(query, [h["name"] for h in active])


# -- values ------------------------------------------------------------------------------------
_DUR = re.compile(r"^\s*(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+(?:\.\d+)?)\s*m(?:in(?:ute)?s?)?)?\s*$")


def parse_duration(text: str) -> float:
    """'90', '90m', '1h30', '1h 30m', '1.5h', '1:30', '2 hours' -> minutes."""
    s = text.strip().lower().replace(" and ", " ")
    if m := re.fullmatch(r"(\d+):(\d{1,2})", s):
        return int(m.group(1)) * 60 + int(m.group(2))
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    if m := re.fullmatch(r"(\d+)\s*h(?:ours?|rs?)?\s*(\d{1,2})", s):  # 1h30
        return int(m.group(1)) * 60 + int(m.group(2))
    m = _DUR.match(s)
    if m and (m.group(1) or m.group(2)):
        return float(m.group(1) or 0) * 60 + float(m.group(2) or 0)
    raise HabitError(f"not a duration: {text!r} (try 45, 45m, 1h30 or 1.5h)")


def parse_value(habit: dict[str, Any], text: str | float | int | None) -> float:
    """A value as said or typed, in the habit's own terms. Units after the number are ignored
    ('5km', '3 glasses'); durations accept hours and minutes. No value = 1 (did it once)."""
    if text is None or (isinstance(text, str) and not text.strip()):
        if habit["kind"] == "scale":
            raise HabitError(f"{habit['name']} needs a rating from 1 to {habit['scale_max']}")
        if habit["kind"] == "time":
            raise HabitError(f"{habit['name']} needs a time of day, like 23:30")
        if habit["kind"] in ("amount", "duration"):
            raise HabitError(f"{habit['name']} needs a value" + (f" in {habit['unit']}" if habit["unit"] else ""))
        return 1.0
    if isinstance(text, int | float):
        return float(text)
    s = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text.strip().lower())  # 10,000 steps -> 10000
    if habit["kind"] == "check":
        if s in ("y", "yes", "done", "true", "did", "1", "x"):
            return 1.0
        if s in ("n", "no", "not", "false", "0", "undone"):
            return 0.0
    if habit["kind"] == "time":
        return parse_clock(s)
    if habit["kind"] == "duration":
        return parse_duration(s)
    m = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)\s*(?:/\s*\d+)?\s*[a-z%]*", s)
    if not m or (m.end() < len(s) and not re.fullmatch(r"[\sa-z%.]*", s[m.end():])):
        raise HabitError(f"not a number: {text!r}")
    return float(m.group(1).replace(",", "."))


def check_value(habit: dict[str, Any], value: float, mode: str) -> float:
    if value != value or abs(value) > MAX_VALUE:  # NaN or huge
        raise HabitError("that value is out of range")
    kind = habit["kind"]
    if kind == "check":
        if value not in (0, 1):
            raise HabitError(f"{habit['name']} is done or not done (1 or 0)")
        if mode == "add" and value == 0:
            raise HabitError(f"to un-do {habit['name']}, set it to 0 or delete the entry")
    elif kind == "time":
        if not 0 <= value < DAY_MIN:
            raise HabitError(f"{habit['name']} is a time of day (00:00 to 23:59)")
    elif kind == "scale":
        if not (1 <= value <= habit["scale_max"]) and not (mode == "set" and value == 0):
            raise HabitError(f"{habit['name']} is a rating from 1 to {habit['scale_max']}")
    else:
        if value < 0:
            raise HabitError(f"{habit['name']} can't be negative (to correct a total, set it instead of adding)")
        if mode == "add" and value == 0 and habit["aggregate"] == "sum":
            raise HabitError(f"adding 0 to {habit['name']} changes nothing (set it to 0 to clear the day)")
        if kind == "count" and value != int(value):
            raise HabitError(f"{habit['name']} counts whole numbers")
    return float(value)


# -- logging (the one write path for entries) ----------------------------------------------------
def log(store: Store, habit: dict[str, Any], value: float | None = None, *, day: date | str | None = None,
        note: str = "", mode: str = "add", source: str = "app", today: date | None = None) -> dict[str, Any]:
    """Add an entry (mode 'add'), or replace the day's entries with one value (mode 'set'; 0 on a
    summed habit clears the day). A done/not-done habit is done at most once a day: adding it
    again keeps the existing entry. Returns {entry, created, removed, day_value}."""
    if habit["kind"] == "time":
        mode = "set"  # one time a day: logging again replaces it
    if mode not in ("add", "set"):
        raise HabitError("mode must be add or set")
    if source not in SOURCES:
        raise HabitError("unknown source")
    try:
        d = day if isinstance(day, date) else parse_day(day, today)
    except DateError as e:
        raise HabitError(str(e)) from e
    if d > (today or date.today()):
        raise HabitError(f"{d.isoformat()} is in the future")
    v = check_value(habit, 1.0 if value is None and habit["kind"] == "check" else parse_value(habit, value), mode)
    note = (note or "").strip()[:500]
    ds = iso(d)
    out: dict[str, Any] = {"entry": None, "created": False, "removed": 0}
    with store.transaction():
        if mode == "set":
            out["removed"] = store.x("DELETE FROM entries WHERE habit_id = ? AND date = ?", (habit["id"], ds))
            clears = v == 0 and (habit["aggregate"] == "sum" or habit["kind"] == "scale")
            if not clears:
                out["entry"] = _insert(store, habit["id"], ds, v, note, source)
                out["created"] = True
        else:
            existing = (
                store.one("SELECT * FROM entries WHERE habit_id = ? AND date = ? ORDER BY id LIMIT 1", (habit["id"], ds))
                if habit["kind"] == "check" else None
            )
            if existing:
                if note and note not in existing["note"]:
                    joined = (existing["note"] + "; " + note).strip("; ")[:500]
                    store.x("UPDATE entries SET note = ? WHERE id = ?", (joined, existing["id"]))
                out["entry"] = store.one("SELECT * FROM entries WHERE id = ?", (existing["id"],))
            else:
                out["entry"] = _insert(store, habit["id"], ds, v, note, source)
                out["created"] = True
    out["date"] = ds
    out["day_value"] = day_value(store, habit, ds)
    return out


def _insert(store: Store, hid: int, ds: str, v: float, note: str, source: str) -> dict[str, Any]:
    eid = store.x("INSERT INTO entries(habit_id, date, value, note, source, created_at) VALUES (?,?,?,?,?,?)",
                  (hid, ds, v, note, source, now()))
    return store.one("SELECT * FROM entries WHERE id = ?", (eid,))  # type: ignore[return-value]


def update_entry(store: Store, eid: int, *, value: float | None = None, note: str | None = None,
                 day: str | None = None, today: date | None = None) -> dict[str, Any]:
    e = store.one("SELECT * FROM entries WHERE id = ?", (eid,))
    if not e:
        raise HabitError("no such entry")
    habit = store.habit(e["habit_id"])
    assert habit
    v = e["value"] if value is None else check_value(habit, float(value), "set")
    if v == 0 and habit["kind"] in ("check", "scale"):
        raise HabitError("delete the entry instead")
    ds = e["date"]
    if day is not None:
        try:
            ds = iso(parse_day(day, today))
        except DateError as ex:
            raise HabitError(str(ex)) from ex
    store.x("UPDATE entries SET value = ?, note = ?, date = ? WHERE id = ?",
            (v, e["note"] if note is None else note.strip()[:500], ds, eid))
    return store.one("SELECT * FROM entries WHERE id = ?", (eid,))  # type: ignore[return-value]


def delete_entry(store: Store, eid: int) -> dict[str, Any] | None:
    e = store.one("SELECT * FROM entries WHERE id = ?", (eid,))
    if e:
        store.x("DELETE FROM entries WHERE id = ?", (eid,))
    return e


def combine(habit: dict[str, Any], values: list[float]) -> float | None:
    """One day's entries -> the day's value, by the habit's aggregate (entries in logged order)."""
    if not values:
        return None
    if habit["kind"] == "check":
        return 1.0 if any(v > 0 for v in values) else 0.0
    agg = habit["aggregate"]
    if agg == "sum":
        return float(sum(values))
    if habit["kind"] == "time" and agg == "avg":
        return sum(on_axis(habit, v) for v in values) / len(values) % DAY_MIN  # averaged across midnight
    if agg == "avg":
        return sum(values) / len(values)
    if agg == "max":
        return max(values)
    return values[-1]


def day_value(store: Store, habit: dict[str, Any], ds: str) -> float | None:
    rows = store.q("SELECT value FROM entries WHERE habit_id = ? AND date = ? ORDER BY id", (habit["id"], ds))
    return combine(habit, [r["value"] for r in rows])


# -- words -------------------------------------------------------------------------------------
def fmt_duration(minutes: float) -> str:
    m = int(round(minutes))
    h, mm = divmod(m, 60)
    if not h:
        return f"{mm}m"
    return f"{h}h" if not mm else f"{h}h {mm:02d}m"


def fmt_number(v: float) -> str:
    """1,986 (whole from 1,000), 152.4 (one place from 100), 72.45."""
    places = 0 if abs(v) >= 1000 else 1 if abs(v) >= 100 else 2
    v = round(v, places)
    if v == int(v):
        return f"{int(v):,}"
    return f"{v:,.{places}f}".rstrip("0").rstrip(".")


def fmt_value(habit: dict[str, Any], v: float | None, *, unit: bool = True) -> str:
    if v is None:
        return "-"
    k = habit["kind"]
    if k == "duration":
        return fmt_duration(v)
    if k == "time":
        return fmt_clock(v)
    if k == "check":
        return "done" if v else "not done"
    if k == "scale":
        return f"{fmt_number(round(v, 1))}/{habit['scale_max']}"
    return fmt_number(round(v, 2)) + (f" {habit['unit']}" if unit and habit["unit"] else "")


def describe_target(habit: dict[str, Any]) -> str:
    """'at least 8 glasses a day', 'at most 2 a day', '3 times a week', 'just tracking'."""
    from .dates import days_mask_words

    if habit["goal"] == "none" or habit["target"] is None:
        return "just tracking"
    per = {"day": "a day", "week": "a week", "month": "a month"}[habit["period"]]
    t = habit["target"]
    if habit["kind"] == "check":
        base = "every day" if habit["period"] == "day" else f"{int(t)} time{'s' if t != 1 else ''} {per}"
        if habit["goal"] == "at_most":
            base = f"at most {int(t)} time{'s' if t != 1 else ''} {per}" if t else f"never ({per})"
    elif habit["kind"] == "time":
        word = "by" if habit["goal"] == "at_most" else "not before"
        base = f"{word} {fmt_clock(t)}" + (" every day" if habit["period"] == "day" else f" on average, {per}")
    else:
        word = "at least" if habit["goal"] == "at_least" else "at most"
        base = f"{word} {fmt_value(habit, t)} {per}"
    if habit["period"] == "day" and habit["days"] != ALL_DAYS:
        base += f" ({days_mask_words(habit['days'])})"
    if habit.get("partial") is not None:
        base += f" ({partial_words(habit)})"
    return base


def partial_words(habit: dict[str, Any]) -> str:
    """'within 30 min: by 00:30', 'under maintenance: at most 2,500 kcal', 'partly: 2 times'."""
    p = habit["partial"]
    label = habit.get("partial_label") or "partly met"
    if habit["kind"] == "time":
        word = "by" if habit["goal"] == "at_most" else "not before"
        return f"{label}: {word} {fmt_clock(p)}"
    if habit["kind"] == "check":
        return f"{label}: {int(p)} time{'s' if p != 1 else ''}"
    word = "at least" if habit["goal"] == "at_least" else "at most"
    return f"{label}: {word} {fmt_value(habit, p)}"


def margin_words(habit: dict[str, Any], margin: float | None) -> str:
    """How far a value beat (+) or missed (-) the target, in words: '20m early', '45m late',
    '150 kcal under', '300 kcal over', '2 short', 'on target'."""
    if margin is None or habit.get("target") is None or habit["goal"] == "none":
        return ""
    if abs(margin) < 1e-9:
        return "right on target" if habit["kind"] != "time" else "right on time"
    good = margin > 0
    size = abs(margin)
    size = round(size) if size >= 10 else round(size, 1)
    if not size:
        return "right on target" if habit["kind"] != "time" else "right on time"
    if habit["kind"] == "time":
        early = good if habit["goal"] == "at_most" else not good
        return f"{fmt_duration(size)} {'early' if early else 'late'}"
    if habit["kind"] == "check":
        amount = f"{fmt_number(size)} time{'s' if size != 1 else ''}"
    elif habit["kind"] == "scale":
        amount = f"{fmt_number(round(size, 1))} point{'s' if size != 1 else ''}"
    else:
        amount = fmt_value(habit, size)
    if habit["goal"] == "at_most":
        return f"{amount} {'under' if good else 'over'}"
    return f"{amount} {'over' if good else 'short'}"
