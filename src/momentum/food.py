"""Food: what was eaten, with calories and macros, and a library of saved foods.

`food_log` rows carry their own numbers (copied from a saved food when used), so changing a saved
food never rewrites history. `log_food` / `delete_rows` are the only write paths, and refill the
habits linked to the log (`habits.rederive_linked`): targets, streaks and "am I on track" are those
habits', worked out by the one calculation in analytics.

An item as written (CLI, app, dictation):
  "porridge"                       a saved food, one serving
  "porridge=2"                     two servings of it
  "chicken wrap: 520kcal 35p 50c 18f 6fib"   numbers for this one (p/c/f/fib in grams)
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import date, timedelta
from typing import Any

from . import analytics
from . import dates as D
from . import habits as H
from .store import Store, now
from .templates import template

MACROS = ("protein", "carbs", "fat", "fibre")
FIELDS = ("kcal", *MACROS)
MEALS = ("breakfast", "lunch", "dinner", "snack")
KCAL_PER_G = {"protein": 4, "carbs": 4, "fat": 9}  # the general Atwater factors
_SUFFIX = {"kcal": "kcal", "cal": "kcal", "cals": "kcal", "p": "protein", "protein": "protein", "c": "carbs",
           "carbs": "carbs", "carb": "carbs", "f": "fat", "fat": "fat", "fib": "fibre", "fibre": "fibre", "fiber": "fibre"}


class FoodError(H.HabitError):
    pass


# -- reading an item -------------------------------------------------------------------------------
def parse_macros(text: str) -> dict[str, float]:
    """'520kcal 35p 50c 18f' or '35g protein, 520 kcal' -> {kcal, protein, ...}."""
    s = text.lower().replace(",", " ")
    s = re.sub(r"(\d)\s*(?:g|grams?)\b(?:\s+of\b)?", r"\1", s)
    s = re.sub(r"(\d)\s+(?=(?:kcal|cals?|p|c|f|fib|protein|carbs?|fat|fibre|fiber)\b)", r"\1", s)
    out: dict[str, float] = {}
    for token in s.split():
        m = re.fullmatch(r"(\d+(?:\.\d+)?)([a-z]+)", token)
        if not m or m.group(2) not in _SUFFIX:
            raise FoodError(f"can't read {token!r} (try 520kcal 35p 50c 18f 6fib)")
        out[_SUFFIX[m.group(2)]] = float(m.group(1))
    return out


def parse_item(text: str) -> dict[str, Any]:
    head, sep, numbers = text.partition(":")
    name, eq, servings = head.partition("=")
    item: dict[str, Any] = {"name": name.strip()}
    if eq:
        try:
            item["servings"] = float(servings.strip())
        except ValueError as e:
            raise FoodError(f"not a number of servings: {servings.strip()!r}") from e
    if sep:
        item.update(parse_macros(numbers))
    return item


def _numbers(values: dict[str, Any], name: str) -> dict[str, float | None]:
    """kcal and macros, checked. kcal can be worked out only when protein, carbs and fat are all given."""
    out: dict[str, float | None] = {}
    for f in FIELDS:
        v = values.get(f)
        if v is not None:
            v = float(v)
            if not 0 <= v <= (20_000 if f == "kcal" else 2_000):
                raise FoodError(f"{name}: {f} of {v:g} is out of range")
        out[f] = v
    if out["kcal"] is None:
        if all(out[m] is not None for m in KCAL_PER_G):
            out["kcal"] = float(sum(out[m] * k for m, k in KCAL_PER_G.items()))
        else:
            raise FoodError(f"{name}: give the calories (or all of protein, carbs and fat)")
    return out


def _name(text: Any) -> str:
    name = re.sub(r"\s+", " ", str(text or "")).strip()
    if not name or len(name) > 80:
        raise FoodError("a food needs a name of 1 to 80 characters")
    return name


# -- saved foods -----------------------------------------------------------------------------------
def foods(store: Store) -> list[dict[str, Any]]:
    out = store.q("SELECT * FROM foods ORDER BY name COLLATE NOCASE")
    for f in out:
        f["aliases"] = json.loads(f["aliases"])
    return out


def find_food(store: Store, query: str) -> dict[str, Any] | None:
    """A saved food by exact name or alias (ignoring case and punctuation): never a guess."""
    q = H.norm(query)
    return next((f for f in foods(store) if q and q in [H.norm(f["name"]), *(H.norm(a) for a in f["aliases"])]), None)


def save_food(store: Store, values: dict[str, Any], *, demo: bool = False) -> dict[str, Any]:
    """Add a saved food, or update the one with that name."""
    name = _name(values.get("name"))
    n = _numbers(values, name)
    serving = re.sub(r"\s+", " ", str(values.get("serving") or "")).strip()[:40]
    aliases = [re.sub(r"\s+", " ", a).strip()[:80] for a in values.get("aliases") or [] if a.strip()][:12]
    with store.transaction():
        old = find_food(store, name)
        for a in aliases:
            other = find_food(store, a)
            if other and (not old or other["id"] != old["id"]):
                raise FoodError(f"{a!r} is already used by {other['name']!r}")
        row = (name, serving or (old or {}).get("serving", ""), *(n[f] for f in FIELDS),
               json.dumps(aliases or (old or {}).get("aliases", [])))
        if old:
            store.x("UPDATE foods SET name=?, serving=?, kcal=?, protein=?, carbs=?, fat=?, fibre=?, aliases=? WHERE id=?",
                    (*row, old["id"]))
        else:
            store.x("INSERT INTO foods(name, serving, kcal, protein, carbs, fat, fibre, aliases, demo, created_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)", (*row, int(demo), now()))
    return find_food(store, name)  # type: ignore[return-value]


def delete_food(store: Store, food_id: int) -> int:
    return store.x("DELETE FROM foods WHERE id = ?", (food_id,))


# -- the log ---------------------------------------------------------------------------------------
def log_food(store: Store, items: list[dict[str, Any]], *, day: date | str | None = None, meal: str = "",
             source: str = "app", today: date | None = None, estimated: bool = False, save: bool = False,
             demo: bool = False) -> dict[str, Any]:
    """Log several things at once, all or nothing. An item with no numbers must name a saved food;
    `save` also keeps items that have numbers in the library (numbers = one serving)."""
    today = today or date.today()
    try:
        d = day if isinstance(day, date) else D.parse_day(day, today)
    except D.DateError as e:
        raise FoodError(str(e)) from e
    if d > today:
        raise FoodError(f"{d.isoformat()} is in the future")
    if meal and meal not in MEALS:
        raise FoodError(f"a meal is one of: {', '.join(MEALS)}")
    if not items:
        raise FoodError("nothing to log")
    ds, batch = d.isoformat(), uuid.uuid4().hex
    logged, errors = [], []
    with store.transaction():
        for it in items:
            try:
                name = _name(it.get("name"))
                servings = float(it.get("servings") if it.get("servings") is not None else 1)
                if not 0 < servings <= 100:
                    raise FoodError(f"{name}: servings are more than 0, at most 100")
                own = any(it.get(f) is not None for f in FIELDS)
                if own:
                    per = _numbers(it, name)
                    if save:
                        save_food(store, {**it, "name": name}, demo=demo)
                else:
                    food = find_food(store, name)
                    if not food:
                        raise FoodError(f"{name!r} isn't a saved food: give its numbers, like \"{name}: 300kcal 20p\"")
                    name, per = food["name"], {f: food[f] for f in FIELDS}
                total = {f: None if per[f] is None else round(per[f] * servings, 1) for f in FIELDS}
                eid = store.x(
                    "INSERT INTO food_log(date, meal, name, servings, kcal, protein, carbs, fat, fibre, estimated, note, source,"
                    " batch, demo, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ds, meal, name, servings, *(total[f] for f in FIELDS), int(estimated or bool(it.get("estimated"))),
                     str(it.get("note") or "").strip()[:500], source, batch, int(demo), now()))
                logged.append({"id": eid, "name": name, "servings": servings, **total,
                               "estimated": estimated or bool(it.get("estimated"))})
            except FoodError as e:
                errors.append(str(e))
        if errors:
            raise FoodError("nothing was logged:\n  " + "\n  ".join(errors))
        habits = H.rederive_linked(store, ("food",), ds, source)
    return {"date": ds, "logged": logged, "habits": habits}


def delete_rows(store: Store, ids: list[int]) -> list[dict[str, Any]]:
    gone = []
    with store.transaction():
        for i in ids:
            r = store.one("SELECT * FROM food_log WHERE id = ?", (i,))
            if r:
                store.x("DELETE FROM food_log WHERE id = ?", (i,))
                gone.append(r)
        for ds in {r["date"] for r in gone}:
            H.rederive_linked(store, ("food",), ds)
    return gone


def undo(store: Store, source: str) -> list[dict[str, Any]]:
    last = store.one("SELECT batch FROM food_log WHERE source = ? ORDER BY id DESC LIMIT 1", (source,))
    if not last:
        return []
    return delete_rows(store, [r["id"] for r in store.q("SELECT id FROM food_log WHERE batch = ?", (last["batch"],))])


def totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Sums, and how many items didn't have each number (so a low total isn't read as fact)."""
    out: dict[str, Any] = {"items": len(rows), "missing": {}}
    for f in FIELDS:
        known = [r[f] for r in rows if r[f] is not None]
        out[f] = round(sum(known), 1) if known else None
        if known and len(known) < len(rows):
            out["missing"][f] = len(rows) - len(known)
    return out


def linked_habits(store: Store) -> dict[str, dict[str, Any]]:
    """{field: habit} for the habits filled from the food log: these hold the targets."""
    out: dict[str, dict[str, Any]] = {}
    for h in store.habits():
        d = h.get("derive")
        if d and d["type"] == "food":
            out.setdefault(d["field"], h)
    return out


def day_view(store: Store, on: date, *, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    rows = store.q("SELECT * FROM food_log WHERE date = ? ORDER BY id", (on.isoformat(),))
    targets = {f: analytics.card(store, h, analytics.evaluate(store, h, today=today), on)
               for f, h in linked_habits(store).items()}
    return {"date": on.isoformat(), "items": rows, "totals": totals(rows), "targets": targets, "foods": foods(store)}


def trend(store: Store, date_from: date, date_to: date, *, today: date | None = None) -> dict[str, Any]:
    """A row per day (days with nothing logged are blank, not zero) and averages over logged days.
    Today is still being eaten, so it's left out of the averages."""
    today = today or date.today()
    date_to = min(date_to, today)
    rows = store.q("SELECT * FROM food_log WHERE date BETWEEN ? AND ? ORDER BY date, id", (date_from.isoformat(), date_to.isoformat()))
    by_day: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_day.setdefault(r["date"], []).append(r)
    first = date.fromisoformat(min(by_day)) if by_day else date_to
    days = []
    d = first
    while d <= date_to:
        ds = d.isoformat()
        days.append({"date": ds, **totals(by_day.get(ds, []))})
        d += timedelta(days=1)
    done = [x for x in days if x["items"] and x["date"] != today.isoformat()]
    average = {f: round(sum(v) / len(v), 1) if (v := [x[f] for x in done if x[f] is not None]) else None for f in FIELDS}
    return {"range": {"from": first.isoformat(), "to": date_to.isoformat()}, "days": days, "average": average,
            "logged_days": len(done)}


# -- targets ---------------------------------------------------------------------------------------
TARGET_TEMPLATES = {"kcal": "calories", "protein": "protein", "carbs": None, "fat": None, "fibre": None}
TARGET_NAMES = {"kcal": "Calories", "protein": "Protein", "carbs": "Carbs", "fat": "Fat", "fibre": "Fibre"}


def set_targets(store: Store, targets: dict[str, float], *, today: date | None = None) -> list[dict[str, Any]]:
    """Set daily calorie and macro targets. Each is an ordinary habit filled from the food log: the
    one already linked, else one with the usual name, else a new one. Calories, carbs and fat are
    "at most", protein and fibre "at least"; an existing habit keeps its direction."""
    out = []
    with store.transaction():
        linked = linked_habits(store)
        for field, target in targets.items():
            if target is None:
                continue
            if field not in FIELDS or not 0 < float(target) <= 20_000:
                raise FoodError(f"not a usable {field} target: {target!r}")
            h = linked.get(field) or next((x for x in store.habits() if H.norm(x["name"]) == H.norm(TARGET_NAMES[field])
                                           and x["kind"] == "amount"), None)
            link = {"type": "food", "field": field}
            goal = "at_least" if field in ("protein", "fibre") else "at_most"
            if h:
                values: dict[str, Any] = {"derive": link, "target": float(target)}
                if h["goal"] == "none":
                    values["goal"] = goal
                if h["goal"] == "between":
                    raise FoodError(f"{h['name']} has a range as its target: change it on the habit itself")
                p = h.get("partial")  # keep the looser threshold only if it's still looser
                if p is not None and (p - float(target)) * (1 if h["goal"] == "at_most" else -1) <= 0:
                    values["partial"] = None
                out.append(H.update_habit(store, h["id"], values))
            else:
                key = TARGET_TEMPLATES[field]
                values = template(key) if key else {"name": TARGET_NAMES[field], "kind": "amount", "category": "Diet"}
                assert values
                values.update(goal=goal, target=float(target), partial=None, partial_label="", derive=link, description="")
                out.append(H.create_habit(store, values, today=today))
    return out
