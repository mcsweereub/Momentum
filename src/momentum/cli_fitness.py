"""The `momentum` commands for workouts and food (wired up by cli.py)."""

from __future__ import annotations

import argparse
from datetime import date, timedelta
from typing import Any

from . import dates as D
from . import food, training
from . import habits as H
from .settings import default_db_path
from .store import Store


def _store(args: argparse.Namespace) -> Store:
    return Store(args.db or default_db_path())


def _out(args: argparse.Namespace, data: Any, text: str) -> None:
    from .cli import _out as out

    out(args, data, text)


def parse_link(store: Store, text: str) -> dict[str, Any]:
    """'food:protein', 'workout', 'cardio:km', 'cardio:min:run' -> a habit's `derive`."""
    parts = [p.strip() for p in text.split(":")]
    if parts == ["workout"]:
        return {"type": "workout"}
    if parts[0] == "food" and len(parts) == 2:
        return {"type": "food", "field": parts[1].lower()}
    if parts[0] == "cardio" and len(parts) in (2, 3):
        ex = None
        if len(parts) == 3:
            known = training.find_exercise(store, parts[2])
            if not known:
                spec = training._catalogue(parts[2])
                if not spec or spec[1] != "cardio":
                    raise H.HabitError(f"no cardio exercise {parts[2]!r}")
                known = training.add_exercise(store, spec[0], "cardio", aliases=spec[3])
            ex = known["id"]
        return {"type": "cardio", "field": parts[1].lower(), "exercise": ex}
    raise H.HabitError("--from takes food:FIELD, workout, cardio:km or cardio:min (optionally :exercise)")


def link_words(d: dict[str, Any]) -> str:
    if d["type"] == "sleep":
        return "worked out from bedtime + wake-up (log those; a value logged by hand wins)"
    if d["type"] == "food":
        return f"filled from the food log ({d['field']}): log food with `eat`, not here"
    what = "any workout" if d["type"] == "workout" else f"cardio {d['field']}"
    return f"filled from the workout log ({what}): log with `workout`"


def _habit_lines(habits: list[dict[str, Any]], ds: str) -> str:
    out = []
    for h in habits:
        if h.get("kept"):
            out.append(f"  ! {h['habit']} keeps the value logged by hand on {ds} ({h['words']}): this log isn't counted in it. "
                       "Delete that entry (`entries`, then `delete`) to use the log.")
        else:
            out.append(f"  -> {h['habit']}: {h['words']}")
    return "".join("\n" + line for line in out)


def _day_head(ds: str) -> str:
    return "" if ds == date.today().isoformat() else f" on {ds}"


# -- workouts --------------------------------------------------------------------------------------
def cmd_workout(args: argparse.Namespace) -> int:
    store = _store(args)
    items = [{**training.split_item(x), "note": args.note or ""} for x in args.items]
    res = training.log_workout(store, items, day=args.date, source=args.source, create=args.new)
    lines = []
    for r in res["logged"]:
        lines.append(f"Logged {r['exercise']}{_day_head(res['date'])}: {r['words']}")
        lines += [f"  New personal best, {x}" for x in r["records"]]
    _out(args, res, "\n".join(lines) + _habit_lines(res["habits"], res["date"]))
    return 0


def cmd_training(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    o = training.overview(store, today - timedelta(days=max(1, args.days) - 1), today)
    lines = []
    for d in o["days"]:
        lines.append(d["date"])
        lines += [f"  {x['exercise']}: {x['words']}  [ids {', '.join(str(r['id']) for r in x['rows'])}]" for x in d["exercises"]]
    weeks = [f"  week of {w['label']}: {w['days']} day(s), {w['sets']} sets, {H.fmt_number(w['volume'])} kg lifted, "
             f"{H.fmt_number(w['cardio_km'])} km and {training.fmt_time(w['cardio_min'])} cardio"
             for w in o["weeks"] if w["days"]]
    text = "\n".join(lines + ["", "By week:"] + weeks) if lines else f"No workouts in the last {args.days} days."
    _out(args, o, text)
    return 0


def _bests_words(kind: str, b: dict[str, float]) -> str:
    parts = []
    if "weight" in b:
        parts.append(f"heaviest {H.fmt_number(b['weight'])} kg")
    if "e1rm" in b:
        parts.append(f"estimated one-rep max {H.fmt_number(b['e1rm'])} kg")
    if "reps" in b:
        parts.append(f"most bodyweight reps {int(b['reps'])}")
    if "distance" in b:
        parts.append(f"longest {H.fmt_number(b['distance'])} km")
    if "pace" in b:
        parts.append(f"fastest {training.fmt_time(b['pace'])}/km")
    if kind == "cardio" and "minutes" in b:
        parts.append(f"longest time {training.fmt_time(b['minutes'])}")
    return ", ".join(parts)


def cmd_exercise(args: argparse.Namespace) -> int:
    store = _store(args)
    ex = training.find_exercise(store, args.name)
    if not ex:
        near = training.similar(store, args.name)
        raise H.HabitError(f"no exercise {args.name!r}" + (f"; close: {', '.join(near)}" if near else ""))
    h = training.history(store, ex["id"])
    lines = [f"{ex['name']} - {_bests_words(ex['kind'], h['bests']) or 'nothing logged'}"]
    lines += [f"  {d['date']}: {d['words']}" for d in h["days"][-args.last:]]
    _out(args, h, "\n".join(lines))
    return 0


def cmd_exercises(args: argparse.Namespace) -> int:
    store = _store(args)
    mine = training.exercises(store)
    lines = [f"- {e['name']} ({e['kind']})" + (f": also {', '.join(e['aliases'])}" if e["aliases"] else "") for e in mine]
    ready = [c[0] for c in training.CATALOGUE if not training.find_exercise(store, c[0])]
    text = ("Yours:\n" + "\n".join(lines) + "\n\n" if lines else "") + "Ready-made (just log them): " + ", ".join(ready)
    _out(args, {"exercises": mine, "catalogue": ready}, text)
    return 0


def cmd_delete_sets(args: argparse.Namespace) -> int:
    gone = training.delete_rows(_store(args), args.ids)
    missing = sorted(set(args.ids) - {r["id"] for r in gone})
    lines = [f"Deleted [{r['id']}] {r['date']} {r['exercise']}: {training.set_words(r['kind'], r)}" for r in gone]
    _out(args, {"deleted": [r["id"] for r in gone], "missing": missing}, "\n".join(lines + [f"No set {m}" for m in missing]))
    return 2 if missing else 0


# -- food --------------------------------------------------------------------------------------------
def _food_words(r: dict[str, Any]) -> str:
    parts = [f"{H.fmt_number(r['kcal'])} kcal"]
    parts += [f"{H.fmt_number(r[m])} g {m}" for m in food.MACROS if r.get(m) is not None]
    return ", ".join(parts)


def _targets_lines(view: dict[str, Any]) -> list[str]:
    return [f"  {c['habit']['name']}: {c['progress_words']}" + (f" ({c['how_well']})" if c.get("how_well") else "")
            for c in view["targets"].values()]


def cmd_eat(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    res = food.log_food(store, [food.parse_item(x) for x in args.items], day=args.date, meal=args.meal or "",
                        source=args.source, estimated=args.estimate, save=args.save)
    lines = []
    for r in res["logged"]:
        times = f" x{r['servings']:g}" if r["servings"] != 1 else ""
        lines.append(f"Logged {r['name']}{times}{_day_head(res['date'])}: {'about ' if r['estimated'] else ''}{_food_words(r)} "
                     f"[food {r['id']}]")
    view = food.day_view(store, date.fromisoformat(res["date"]), today=today)
    lines.append(f"Day total{_day_head(res['date'])}: {_food_words(view['totals'])}")
    lines += _targets_lines(view)
    kept = [h for h in res["habits"] if h.get("kept")]
    _out(args, res, "\n".join(lines) + _habit_lines(kept, res["date"]))
    return 0


def cmd_food(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    view = food.day_view(store, D.parse_day(args.date, today), today=today)
    lines = [f"Food on {view['date']}:"]
    lines += [f"  [food {r['id']}] {r['meal'] + ': ' if r['meal'] else ''}{r['name']}"
              + (f" x{r['servings']:g}" if r["servings"] != 1 else "")
              + f" - {'about ' if r['estimated'] else ''}{_food_words(r)}" for r in view["items"]]
    t = view["totals"]
    if view["items"]:
        lines.append(f"Total: {_food_words(t)}")
        lines += [f"  ({n} item(s) have no {f}, so that total is low)" for f, n in t["missing"].items()]
    else:
        lines.append("  nothing logged")
    if view["targets"]:
        lines += ["Targets:", *_targets_lines(view)]
    if args.days:
        tr = food.trend(store, today - timedelta(days=max(1, args.days) - 1), today)
        a = tr["average"]
        if tr["logged_days"]:
            lines.append(f"Average over {tr['logged_days']} logged day(s) before today: "
                         + ", ".join(f"{H.fmt_number(a[f])}{' kcal' if f == 'kcal' else ' g ' + f}" for f in food.FIELDS if a[f] is not None))
    _out(args, view, "\n".join(lines))
    return 0


def cmd_foods(args: argparse.Namespace) -> int:
    rows = food.foods(_store(args))
    _out(args, rows, "\n".join(
        f"- {r['name']}{' (' + r['serving'] + ')' if r['serving'] else ''}: {_food_words(r)}"
        + (f"; also {', '.join(r['aliases'])}" if r["aliases"] else "") for r in rows)
        or "No saved foods. Save one with: momentum save-food \"porridge: 350kcal 12p 55c 7f\"")
    return 0


def cmd_save_food(args: argparse.Namespace) -> int:
    item = food.parse_item(args.item)
    if "servings" in item:
        raise H.HabitError("a saved food is one serving: leave out =N")
    r = food.save_food(_store(args), {**item, "serving": args.serving, "aliases": args.alias or []})
    _out(args, r, f"Saved {r['name']}: {_food_words(r)} a serving")
    return 0


def cmd_forget_food(args: argparse.Namespace) -> int:
    store = _store(args)
    r = food.find_food(store, args.name)
    if not r:
        raise H.HabitError(f"no saved food {args.name!r}")
    food.delete_food(store, r["id"])
    _out(args, {"deleted": r["id"]}, f"Forgot {r['name']} (what you already logged stays).")
    return 0


def cmd_delete_food(args: argparse.Namespace) -> int:
    gone = food.delete_rows(_store(args), args.ids)
    missing = sorted(set(args.ids) - {r["id"] for r in gone})
    lines = [f"Deleted [food {r['id']}] {r['date']} {r['name']}" for r in gone]
    _out(args, {"deleted": [r["id"] for r in gone], "missing": missing},
         "\n".join(lines + [f"No food entry {m}" for m in missing]))
    return 2 if missing else 0


def cmd_targets(args: argparse.Namespace) -> int:
    store = _store(args)
    wanted = {f: getattr(args, f) for f in food.FIELDS if getattr(args, f) is not None}
    if wanted:
        food.set_targets(store, wanted)
    linked = food.linked_habits(store)
    text = "\n".join(f"{h['name']}: {H.describe_target(h)}" for h in linked.values())
    _out(args, linked, text or "No food targets. Set some: momentum targets --kcal 2200 --protein 140")
    return 0


def cmd_undo(args: argparse.Namespace) -> int:
    store = _store(args)
    gone = (food if args.food else training).undo(store, args.source)
    if not gone:
        raise H.HabitError(f"nothing logged from {args.source} to undo")
    words = [r["name"] if args.food else f"{r['exercise']} {training.set_words(r['kind'], r)}" for r in gone]
    _out(args, {"deleted": [r["id"] for r in gone]}, "Undone: " + "; ".join(words))
    return 0


def add_parsers(sub: Any, common: argparse.ArgumentParser) -> None:
    def cmd(name: str, fn: Any, help: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, parents=[common], help=help)
        p.set_defaults(fn=fn)
        return p

    p = cmd("workout", cmd_workout, 'log sets and cardio: "bench press: 60x8 60x8" "run: 5km 27:30 150bpm"')
    p.add_argument("items", nargs="+", help='one "exercise: sets" per exercise: 60x8 (kg x reps), 100x5x3, 3x8@60, 12 10 8')
    p.add_argument("--date", "-d")
    p.add_argument("--note", "-n")
    p.add_argument("--new", action="store_true", help="create exercises that aren't known yet")

    p = cmd("training", cmd_training, "recent workouts and weekly totals")
    p.add_argument("--days", type=int, default=14)

    p = cmd("exercise", cmd_exercise, "one exercise's history and personal bests")
    p.add_argument("name")
    p.add_argument("--last", type=int, default=10, help="how many sessions to show")

    cmd("exercises", cmd_exercises, "exercises you've used, and ready-made ones")
    cmd("delete-sets", cmd_delete_sets, "delete sets or cardio efforts by id").add_argument("ids", nargs="+", type=int)

    p = cmd("eat", cmd_eat, 'log food: porridge=2 "chicken wrap: 520kcal 35p 50c 18f"')
    p.add_argument("items", nargs="+", help='a saved food (name or name=servings) or "name: 520kcal 35p 50c 18f 6fib"')
    p.add_argument("--meal", choices=food.MEALS)
    p.add_argument("--date", "-d")
    p.add_argument("--estimate", action="store_true", help="the numbers are a guess (shown as 'about')")
    p.add_argument("--save", action="store_true", help="also save these foods for next time")

    p = cmd("food", cmd_food, "what was eaten on a day, totals against targets")
    p.add_argument("--date", "-d")
    p.add_argument("--days", type=int, help="also show the average over the last N days")

    cmd("foods", cmd_foods, "saved foods")
    p = cmd("save-food", cmd_save_food, 'save or update a food: "porridge: 350kcal 12p 55c 7f"')
    p.add_argument("item")
    p.add_argument("--serving", help='what one serving is ("1 bowl", "100 g")')
    p.add_argument("--alias", action="append")
    cmd("forget-food", cmd_forget_food, "remove a saved food").add_argument("name")
    cmd("delete-food", cmd_delete_food, "delete food log entries by id").add_argument("ids", nargs="+", type=int)

    p = cmd("targets", cmd_targets, "show or set daily calorie and macro targets")
    for f in food.FIELDS:
        p.add_argument(f"--{f}", type=float)
