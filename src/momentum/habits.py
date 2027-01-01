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

Goals: at_least / at_most a target, `between` a low (target) and high (target_hi) end ("sleep 7 to 9
hours"), or none. A daily done/not-done habit with "at most 0" is an *avoid* habit: you log slips,
and a day with nothing logged is clean. A `caveat` says, in words, what doesn't count against the
goal ("10 minutes to message a friend is fine"); Claude reads it before logging.

A habit can be worked out from others (`derive`): sleep = wake-up time minus the previous evening's
bedtime; or filled from the food log (calories, protein...) or the workout log (done a workout, cardio
km or minutes). Those entries are marked `auto`, written here whenever their source changes, and give
way to a value logged by hand.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

from .dates import ALL_DAYS, DateError, iso, parse_any_day, parse_day
from .store import Store, decode_entry, now

KINDS = ("check", "count", "amount", "duration", "scale", "time")
AGGREGATES = ("sum", "avg", "last", "max")
GOALS = ("at_least", "at_most", "between", "none")
PERIODS = ("day", "week", "month")
SOURCES = ("app", "claude", "cli", "import", "demo")
BREAK_KINDS = ("vacation", "sick", "other")
DEFAULT_AGGREGATE = {"check": "sum", "count": "sum", "amount": "sum", "duration": "sum", "scale": "avg", "time": "last"}
MAX_VALUE = 1e9
DAY_MIN = 1440
# habits filled from the food and workout logs (`derive`); the field is a food_log column
FOOD_FIELDS = {"kcal": "kcal", "protein": "g", "carbs": "g", "fat": "g", "fibre": "g"}
CARDIO_FIELDS = {"km": "distance", "min": "minutes"}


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
HABIT_FIELDS = ("name", "kind", "unit", "aggregate", "goal", "target", "target_hi", "partial", "partial_label", "caveat", "derive",
                "period", "days", "scale_max", "category", "color", "aliases", "description", "sort", "archived")
_COLS = ("name", "kind", "unit", "aggregate", "goal", "target", "target_hi", "partial", "partial_label", "caveat", "derive", "period",
         "days", "scale_max", "category", "color", "aliases", "description", "sort", "archived")


def is_avoid(habit: dict[str, Any]) -> bool:
    """A daily done/not-done habit with "at most 0": entries are slips, an empty day is clean."""
    return habit["kind"] == "check" and habit["goal"] == "at_most" and habit["period"] == "day" and not habit.get("target")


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
    hi = h.get("target_hi")
    if goal == "between":
        if kind == "check":
            raise HabitError("a done/not-done habit can't have a range: use at least or at most")
        if hi is None:
            raise HabitError("a range needs a high end too (between LOW and HIGH)")
        hi = float(hi)
        if kind == "time":
            if not 0 <= hi < DAY_MIN or rel_minutes(hi, target) == 0:
                raise HabitError("the range's end has to be another time of day, 00:00 to 23:59")
        elif not target < hi <= MAX_VALUE:
            raise HabitError("the high end of the range has to be above the low end")
    else:
        hi = None
    h["target_hi"] = hi
    h["target"] = target
    # the looser second threshold: reaching it (but not the target) is "partly met"
    partial = h.get("partial")
    if partial is None or goal in ("none", "between") or (kind == "check" and period == "day"):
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
    h["caveat"] = re.sub(r"\s+", " ", str(h.get("caveat") or "")).strip()[:200]
    d = h.get("derive")
    if isinstance(d, str):
        d = json.loads(d) if d.strip() else None
    d = _clean_derive(h, d) if d else None
    h["derive"] = d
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


def _clean_derive(h: dict[str, Any], d: Any) -> dict[str, Any]:
    """Check a habit's link fits its kind; a linked total is always summed, in the log's unit."""
    t = d.get("type") if isinstance(d, dict) else None
    if t == "sleep":
        if h["kind"] != "duration" or not isinstance(d.get("bed"), int) or not isinstance(d.get("wake"), int) or d["bed"] == d["wake"]:
            raise HabitError("only a duration habit can be worked out, from a bedtime and a wake-up habit")
        return {"type": "sleep", "bed": d["bed"], "wake": d["wake"]}
    if t == "workout":
        if h["kind"] != "check":
            raise HabitError("only a done/not-done habit can be filled from workouts")
        return {"type": "workout"}
    if t == "food":
        field = d.get("field")
        if field not in FOOD_FIELDS:
            raise HabitError(f"the food log has: {', '.join(FOOD_FIELDS)}")
        if h["kind"] != "amount":
            raise HabitError("a habit filled from the food log has to be an amount")
        h["unit"], h["aggregate"] = FOOD_FIELDS[field], "sum"
        return {"type": "food", "field": field}
    if t == "cardio":
        field, ex = d.get("field"), d.get("exercise")
        want = {"km": "amount", "min": "duration"}.get(field)
        if not want:
            raise HabitError("cardio gives km or min")
        if h["kind"] != want:
            raise HabitError(f"a habit filled with cardio {field} has to be {'an amount' if want == 'amount' else 'a duration'}")
        h["aggregate"] = "sum"
        if field == "km":
            h["unit"] = "km"
        return {"type": "cardio", "field": field, "exercise": ex if isinstance(ex, int) else None}
    raise HabitError("a habit can be worked out from sleep times, the food log, workouts or cardio")


def _has_entries_hint(existing: dict[str, Any]) -> bool:
    return bool(existing.get("_entries"))


def _check_alias_clash(store: Store, h: dict[str, Any], hid: int | None, routine_id: int | None = None) -> None:
    """Names and aliases are unique across habits and routines, so a spoken name means one thing.
    `hid` / `routine_id` = the habit or routine being edited (its own names don't clash)."""
    taken: dict[str, str] = {}
    for other in store.habits(include_archived=True):
        if other["id"] == hid and routine_id is None:
            continue
        for n in [other["name"], *other["aliases"]]:
            taken[norm(n)] = other["name"]
    for r in store.routines():
        if r["id"] == routine_id:
            continue
        for n in [r["name"], *r["aliases"]]:
            taken[norm(n)] = r["name"]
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
    _check_derive(store, h, None)
    cols = ", ".join(_COLS)
    hid = store.x(f"INSERT INTO habits({cols}, demo, start_date, created_at) VALUES ({', '.join('?' * (len(_COLS) + 3))})",
                  (*_row(h), int(demo), iso(today or date.today()), now()))
    if h["derive"]:
        rederive_all(store, store.habit(hid))  # type: ignore[arg-type]
    return store.habit(hid)  # type: ignore[return-value]


def _row(h: dict[str, Any]) -> tuple[Any, ...]:
    enc = {"aliases": json.dumps(h["aliases"]), "derive": json.dumps(h["derive"]) if h["derive"] else "", "archived": int(h["archived"])}
    return tuple(enc.get(c, h[c]) for c in _COLS)


def _check_derive(store: Store, h: dict[str, Any], hid: int | None) -> None:
    d = h.get("derive")
    if not d:
        return
    if d["type"] == "cardio" and d["exercise"] is not None:
        if not store.one("SELECT 1 AS x FROM exercises WHERE id = ? AND kind = 'cardio'", (d["exercise"],)):
            raise HabitError("pick a cardio exercise")
    if d["type"] != "sleep":
        return
    for key in ("bed", "wake"):
        src = store.habit(d[key])
        if not src or src["kind"] != "time" or src["id"] == hid:
            raise HabitError(f"to work out {h['name']}, the {'bedtime' if key == 'bed' else 'wake-up'} has to be a time-of-day habit")


def update_habit(store: Store, hid: int, values: dict[str, Any]) -> dict[str, Any]:
    existing = store.habit(hid)
    if not existing:
        raise HabitError("no such habit")
    existing["_entries"] = bool(store.one("SELECT 1 AS x FROM entries WHERE habit_id = ? LIMIT 1", (hid,)))
    h = clean_habit(values, existing)
    _check_alias_clash(store, h, hid)
    _check_derive(store, h, hid)
    with store.transaction():
        store.x(f"UPDATE habits SET {', '.join(c + '=?' for c in _COLS)} WHERE id=?", (*_row(h), hid))
        if existing.get("derive") != h["derive"]:
            store.x("DELETE FROM entries WHERE habit_id = ? AND auto = 1", (hid,))
            if h["derive"]:
                rederive_all(store, store.habit(hid))  # type: ignore[arg-type]
    return store.habit(hid)  # type: ignore[return-value]


def delete_habit(store: Store, hid: int) -> int:
    """Its entries go with it; routines and breaks forget it; a sleep worked out from it stops."""
    with store.transaction():
        for r in store.routines():
            items = [i for i in r["items"] if i["habit_id"] != hid]
            if len(items) != len(r["items"]):
                if items:
                    store.x("UPDATE routines SET items = ? WHERE id = ?", (json.dumps(items), r["id"]))
                else:
                    store.x("DELETE FROM routines WHERE id = ?", (r["id"],))
        for b in store.breaks():
            if hid in b["habits"]:
                rest = [i for i in b["habits"] if i != hid]
                if rest:
                    store.x("UPDATE breaks SET habits = ? WHERE id = ?", (json.dumps(rest), b["id"]))
                else:
                    store.x("DELETE FROM breaks WHERE id = ?", (b["id"],))
        for h in store.habits(include_archived=True):
            if h.get("derive") and hid in (h["derive"].get("bed"), h["derive"].get("wake")):
                store.x("UPDATE habits SET derive = '' WHERE id = ?", (h["id"],))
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
def clean_tags(tags: list[str] | str | None) -> list[str]:
    """'travel, ill' or ['Travel'] -> ['travel', 'ill']: short lowercase words, at most 8."""
    if isinstance(tags, str):
        tags = [tags]
    out: list[str] = []
    for t in (part for item in tags or [] for part in re.split(r"[,;]", str(item))):
        t = re.sub(r"[^a-z0-9 _-]+", "", str(t).lower()).strip()[:24]
        if t and t not in out:
            out.append(t)
    return out[:8]


def log(store: Store, habit: dict[str, Any], value: float | None = None, *, day: date | str | None = None,
        note: str = "", mode: str = "add", source: str = "app", today: date | None = None,
        tags: list[str] | str | None = None) -> dict[str, Any]:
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
    tag_list = clean_tags(tags)
    ds = iso(d)
    out: dict[str, Any] = {"entry": None, "created": False, "removed": 0}
    with store.transaction():
        link = (habit.get("derive") or {}).get("type")
        if link in ("food", "cardio") and mode == "add":
            auto = store.one("SELECT value FROM entries WHERE habit_id = ? AND date = ? AND auto = 1", (habit["id"], ds))
            if auto:
                where, how = ("food", "`momentum eat`") if link == "food" else ("workout", "`momentum workout`")
                raise HabitError(f"{habit['name']} on {ds} comes from the {where} log ({fmt_value(habit, auto['value'])}). "
                                 f"Add to it with {how}, or use --set to replace the day's total")
        if habit.get("derive"):  # logged by hand: it replaces the worked-out value for that day
            store.x("DELETE FROM entries WHERE habit_id = ? AND date = ? AND auto = 1", (habit["id"], ds))
        if mode == "set":
            out["removed"] = store.x("DELETE FROM entries WHERE habit_id = ? AND date = ?", (habit["id"], ds))
            clears = v == 0 and (habit["aggregate"] == "sum" or habit["kind"] == "scale")
            if not clears:
                out["entry"] = _insert(store, habit["id"], ds, v, note, source, tag_list)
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
                if tag_list:
                    merged = clean_tags(json.loads(existing.get("tags") or "[]") + tag_list)
                    store.x("UPDATE entries SET tags = ? WHERE id = ?", (json.dumps(merged), existing["id"]))
                out["entry"] = decode_entry(store.one("SELECT * FROM entries WHERE id = ?", (existing["id"],)) or {})
            else:
                out["entry"] = _insert(store, habit["id"], ds, v, note, source, tag_list)
                out["created"] = True
        out["derived"] = _rederive_from(store, habit, ds, source)
    out["date"] = ds
    out["day_value"] = day_value(store, habit, ds)
    return out


def _insert(store: Store, hid: int, ds: str, v: float, note: str, source: str, tags: list[str] | None = None,
            auto: bool = False) -> dict[str, Any]:
    eid = store.x("INSERT INTO entries(habit_id, date, value, note, source, tags, auto, created_at) VALUES (?,?,?,?,?,?,?,?)",
                  (hid, ds, v, note, source, json.dumps(tags or []), int(auto), now()))
    return decode_entry(store.one("SELECT * FROM entries WHERE id = ?", (eid,)) or {})


# -- worked-out habits (sleep from bedtime + wake-up) ---------------------------------------------
def _derived_from(store: Store, habit: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Habits worked out from this one, with the role it plays ('bed' or 'wake')."""
    out = []
    for h in store.habits(include_archived=True):
        d = h.get("derive")
        if d and d["type"] == "sleep" and habit["id"] in (d["bed"], d["wake"]):
            out.append((h, "bed" if d["bed"] == habit["id"] else "wake"))
    return out


def _rederive_from(store: Store, habit: dict[str, Any], ds: str, source: str = "app") -> list[dict[str, Any]]:
    """After a bedtime / wake-up on `ds` changed: redo the sleep it feeds. A bedtime on the evening
    of D feeds the sleep logged on D + 1 (the day you wake up)."""
    out = []
    for target, role in _derived_from(store, habit):
        day = date.fromisoformat(ds) + timedelta(days=1 if role == "bed" else 0)
        r = rederive(store, target, iso(day), source)
        if r:
            out.append(r)
    return out


def _worked_out(store: Store, d: dict[str, Any], ds: str) -> tuple[float, str] | None:
    """(value, note) for a linked habit on `ds`, or None when its source has nothing for that day."""
    if d["type"] == "sleep":
        bed_h, wake_h = store.habit(d["bed"]), store.habit(d["wake"])
        if not bed_h or not wake_h:
            return None
        bed = day_value(store, bed_h, iso(date.fromisoformat(ds) - timedelta(days=1)))
        wake = day_value(store, wake_h, ds)
        if bed is None or wake is None or not (wake - bed) % DAY_MIN:
            return None
        return float((wake - bed) % DAY_MIN), f"from bedtime {fmt_clock(bed)} and wake-up {fmt_clock(wake)}"
    if d["type"] == "food":
        col = d["field"]
        assert col in FOOD_FIELDS  # it goes into the SQL
        r = store.one(f"SELECT SUM({col}) AS v, COUNT(*) AS n, COUNT({col}) AS known FROM food_log WHERE date = ?", (ds,))
        if not r or not r["known"]:
            return None
        missing = r["n"] - r["known"]
        return round(r["v"], 1), "from the food log" + (f" ({missing} item(s) without {col})" if missing else "")
    if d["type"] == "workout":
        r = store.one("SELECT COUNT(*) AS n FROM training WHERE date = ?", (ds,))
        return (1.0, "from the workout log") if r and r["n"] else None
    col = CARDIO_FIELDS[d["field"]]
    sql = (f"SELECT SUM(t.{col}) AS v FROM training t JOIN exercises e ON e.id = t.exercise_id "
           "WHERE t.date = ? AND e.kind = 'cardio'")
    args: list[Any] = [ds]
    if d["exercise"] is not None:
        sql += " AND e.id = ?"
        args.append(d["exercise"])
    r = store.one(sql, args)
    return (round(r["v"], 3), "from the workout log") if r and r["v"] else None


def rederive(store: Store, habit: dict[str, Any], ds: str, source: str = "app") -> dict[str, Any] | None:
    """Work out `habit` on `ds` from its source (bedtime and wake-up, the food log, workouts). A
    value logged by hand that day wins; a source with nothing for the day clears the worked-out value."""
    d = habit.get("derive")
    if not d:
        return None
    with store.transaction():
        if store.one("SELECT 1 AS x FROM entries WHERE habit_id = ? AND date = ? AND auto = 0", (habit["id"], ds)):
            return None
        store.x("DELETE FROM entries WHERE habit_id = ? AND date = ? AND auto = 1", (habit["id"], ds))
        got = _worked_out(store, d, ds)
        if got is None:
            return None
        value, note = got
        e = _insert(store, habit["id"], ds, value, note, source if source in SOURCES else "app", auto=True)
    return {"habit": habit["name"], "habit_id": habit["id"], "date": ds, "value": value, "words": fmt_value(habit, value),
            "entry": e}


def rederive_linked(store: Store, types: tuple[str, ...], ds: str, source: str = "app") -> list[dict[str, Any]]:
    """After the food or workout log changed on `ds`: refill every habit fed by it. A habit whose
    hand-logged value stands is reported too ({kept: True}), so nothing is silently left out."""
    out = []
    with store.transaction():
        for h in store.habits(include_archived=True):  # archived ones stay right for when they come back
            d = h.get("derive")
            if not d or d["type"] not in types:
                continue
            r = rederive(store, h, ds, source)
            if r:
                out.append(r)
            elif not h["archived"] and _worked_out(store, d, ds) is not None:
                v = day_value(store, h, ds)
                out.append({"habit": h["name"], "habit_id": h["id"], "date": ds, "value": v, "words": fmt_value(h, v),
                            "kept": True})
    return out


def rederive_all(store: Store, habit: dict[str, Any]) -> int:
    """Fill a newly linked habit in from everything its source already has."""
    d = habit.get("derive")
    if not d:
        return 0
    if d["type"] == "sleep":
        rows = store.q("SELECT DISTINCT date FROM entries WHERE habit_id = ?", (d["wake"],))
    else:
        rows = store.q(f"SELECT DISTINCT date FROM {'food_log' if d['type'] == 'food' else 'training'}")
    return sum(1 for r in rows if rederive(store, habit, r["date"]))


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
    with store.transaction():
        store.x("UPDATE entries SET value = ?, note = ?, date = ?, auto = 0 WHERE id = ?",
                (v, e["note"] if note is None else note.strip()[:500], ds, eid))
        if habit.get("derive"):  # a hand value replaces the day it lands on; the day it left is filled again
            store.x("DELETE FROM entries WHERE habit_id = ? AND date = ? AND auto = 1", (habit["id"], ds))
            rederive(store, habit, e["date"])
        for day in {e["date"], ds}:
            _rederive_from(store, habit, day)
    return decode_entry(store.one("SELECT * FROM entries WHERE id = ?", (eid,)) or {})


def delete_entry(store: Store, eid: int) -> dict[str, Any] | None:
    e = store.one("SELECT * FROM entries WHERE id = ?", (eid,))
    if e:
        with store.transaction():
            store.x("DELETE FROM entries WHERE id = ?", (eid,))
            habit = store.habit(e["habit_id"])
            if habit:
                _rederive_from(store, habit, e["date"])
                if e["auto"] == 0 and habit.get("derive"):  # the hand-logged sleep is gone: work it out again
                    rederive(store, habit, e["date"])
    return decode_entry(e) if e else None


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
    if is_avoid(habit):
        base = "avoid it (log slips)"
    elif habit["goal"] == "between":
        lo, hi = fmt_value(habit, t), fmt_value(habit, habit["target_hi"])
        if habit["kind"] == "time":
            base = f"between {lo} and {hi}" + (" every day" if habit["period"] == "day" else f" on average, {per}")
        else:
            base = f"between {fmt_value(habit, t, unit=False)} and {hi} {per}"
    elif habit["kind"] == "check":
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
    if habit["goal"] == "between":
        return _range_words(habit, margin)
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


# -- several at once (a dictation, a routine, an import) -------------------------------------------
def find_routine(store: Store, query: str) -> dict[str, Any] | None:
    """A routine named (or aliased) exactly `query`, or None."""
    q = norm(query)
    for r in store.routines():
        if q in [norm(r["name"]), *(norm(a) for a in r["aliases"])]:
            return r
    return None


def log_many(store: Store, items: list[dict[str, Any]], *, source: str, today: date) -> list[dict[str, Any]]:
    """Log several items all-or-nothing. Each item: {habit, value?, date?, note?, set?, tags?};
    `habit` may name a routine, which stands for its habits. Every item is resolved and checked
    before anything is written; then everything is written in one transaction. Raises HabitError
    listing every problem (nothing written)."""
    expanded: list[dict[str, Any]] = []
    for it in items:
        name = str(it.get("habit") or "").strip()
        r = find_routine(store, name) if name and not re.fullmatch(r"#?\d+", name) else None
        if r:
            for ri in r["items"]:
                expanded.append({**it, "habit": f"#{ri['habit_id']}", "value": ri.get("value"), "_routine": r["name"]})
        else:
            expanded.append(it)
    errors, plan = [], []
    for it in expanded:
        try:
            h = find_habit(store, str(it["habit"]))
            day = parse_day(it.get("date"), today) if not isinstance(it.get("date"), date) else it["date"]
            mode = "set" if it.get("set") else "add"
            v = it.get("value")
            value = 1.0 if v is None and h["kind"] == "check" else parse_value(h, v)
            check_value(h, value, "set" if h["kind"] == "time" else mode)
            plan.append((h, value, day, mode, str(it.get("note") or ""), it.get("tags")))
        except (HabitError, DateError) as e:
            errors.append(f"{it.get('_routine') + ' > ' if it.get('_routine') else ''}{it.get('habit')}: {e}")
    if errors:
        raise HabitError("nothing was logged:\n  " + "\n  ".join(errors))
    results = []
    with store.transaction():
        for h, value, day, mode, note, tags in plan:
            res = log(store, h, value, day=day, note=note, mode=mode, source=source, today=today, tags=tags)
            results.append({"habit": h, "value": value, "mode": mode, **res})
    return results


# -- routines ----------------------------------------------------------------------------------------
def _clean_routine(store: Store, values: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
    r = {**(existing or {}), **{k: v for k, v in values.items() if k in ("name", "aliases", "items")}}
    name = re.sub(r"\s+", " ", str(r.get("name") or "")).strip()
    if not name or len(name) > 60:
        raise HabitError("a routine needs a name of 1 to 60 characters")
    aliases = r.get("aliases") or []
    if isinstance(aliases, str):
        aliases = re.split(r"[,;]", aliases)
    aliases = [a for a in dict.fromkeys(re.sub(r"\s+", " ", str(a)).strip()[:60] for a in aliases) if a and a.lower() != name.lower()][:12]
    items = []
    for it in r.get("items") or []:
        if isinstance(it, str):  # "floss" or "water=1"
            hname, _, val = it.partition("=")
            it = {"habit": hname, "value": val.strip() or None}
        h = store.habit(it["habit_id"]) if it.get("habit_id") is not None else find_habit(store, str(it.get("habit")))
        if not h:
            raise HabitError("a routine item names a habit that doesn't exist")
        val = it.get("value")
        val = None if val in (None, "") else str(val)
        if val is None and h["kind"] not in ("check", "count"):
            raise HabitError(f"{h['name']} needs a value in a routine (e.g. {h['name'].lower()}=10m)")
        if val is not None:
            check_value(h, parse_value(h, val), "add")
        if all(x["habit_id"] != h["id"] for x in items):
            items.append({"habit_id": h["id"], "value": val})
    if not items:
        raise HabitError("a routine needs at least one habit")
    out = {"name": name, "aliases": aliases, "items": items}
    _check_alias_clash(store, {"name": name, "aliases": aliases}, None, routine_id=(existing or {}).get("id", -1))
    return out


def create_routine(store: Store, values: dict[str, Any]) -> dict[str, Any]:
    r = _clean_routine(store, values, None)
    sort = ((store.one("SELECT MAX(sort) AS m FROM routines") or {}).get("m") or 0) + 1
    rid = store.x("INSERT INTO routines(name, aliases, items, sort, created_at) VALUES (?,?,?,?,?)",
                  (r["name"], json.dumps(r["aliases"]), json.dumps(r["items"]), sort, now()))
    return next(x for x in store.routines() if x["id"] == rid)


def update_routine(store: Store, rid: int, values: dict[str, Any]) -> dict[str, Any]:
    existing = next((x for x in store.routines() if x["id"] == rid), None)
    if not existing:
        raise HabitError("no such routine")
    r = _clean_routine(store, values, existing)
    store.x("UPDATE routines SET name = ?, aliases = ?, items = ? WHERE id = ?",
            (r["name"], json.dumps(r["aliases"]), json.dumps(r["items"]), rid))
    return next(x for x in store.routines() if x["id"] == rid)


def delete_routine(store: Store, rid: int) -> int:
    return store.x("DELETE FROM routines WHERE id = ?", (rid,))


# -- breaks (vacations, sick days) -------------------------------------------------------------------
def add_break(store: Store, first: str | date, last: str | date | None = None, *, kind: str = "vacation", label: str = "",
              habit_ids: list[int] | None = None, today: date | None = None, demo: bool = False) -> dict[str, Any]:
    """Days off from some or all habits: they count neither for nor against (no streak lost). Can be
    in the future (a holiday booked) or the past (you were ill last week)."""
    today = today or date.today()
    try:
        a = first if isinstance(first, date) else parse_any_day(first, today)
        b = a if last is None else (last if isinstance(last, date) else parse_any_day(last, today))
    except DateError as e:
        raise HabitError(str(e)) from e
    if b < a:
        raise HabitError("a break ends on or after the day it starts")
    if (b - a).days > 366:
        raise HabitError("a break can be at most a year (archive the habit instead)")
    if kind not in BREAK_KINDS:
        raise HabitError(f"a break is one of: {', '.join(BREAK_KINDS)}")
    ids = sorted(set(habit_ids or []))
    for hid in ids:
        if not store.habit(hid):
            raise HabitError("no such habit")
    bid = store.x("INSERT INTO breaks(first_day, last_day, kind, label, habits, demo, created_at) VALUES (?,?,?,?,?,?,?)",
                  (iso(a), iso(b), kind, re.sub(r"\s+", " ", label).strip()[:60], json.dumps(ids), int(demo), now()))
    return next(x for x in store.breaks() if x["id"] == bid)


def delete_break(store: Store, bid: int) -> int:
    return store.x("DELETE FROM breaks WHERE id = ?", (bid,))


def break_words(store: Store, b: dict[str, Any]) -> str:
    """'vacation (Lisbon), 20 Dec - 27 Dec 2026, all habits'."""
    from .dates import MONTHS

    def d(s: str, year: bool) -> str:
        x = date.fromisoformat(s)
        return f"{x.day} {MONTHS[x.month - 1]}" + (f" {x.year}" if year else "")

    span = d(b["first_day"], True) if b["first_day"] == b["last_day"] else f"{d(b['first_day'], False)} - {d(b['last_day'], True)}"
    names = [h["name"] for hid in b["habits"] if (h := store.habit(hid))]
    who = ", ".join(names) if names else "all habits"
    return f"{b['kind']}{' (' + b['label'] + ')' if b['label'] else ''}, {span}, {who}"


def _range_words(habit: dict[str, Any], margin: float) -> str:
    """A range's margin is 0 inside it, - below the low end, + above the high end."""
    size = abs(margin)
    size = round(size) if size >= 10 else round(size, 1)
    if not size:
        return "in range"
    if habit["kind"] == "time":
        return f"{fmt_duration(size)} {'early' if margin < 0 else 'late'}"
    amount = f"{fmt_number(size)} point{'s' if size != 1 else ''}" if habit["kind"] == "scale" else fmt_value(habit, size)
    return f"{amount} {'short' if margin < 0 else 'over'}"
