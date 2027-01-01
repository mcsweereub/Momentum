"""`momentum`: log habits and read progress from a terminal. This is what Claude Code runs when you
dictate ("log three glasses of water and a 5k run"); see the `momentum` skill (`momentum
install-skill`). It writes to the same database as the app, which picks the change up by itself.

    momentum habits                              what's tracked (names, units, targets, aliases)
    momentum log water=3 running=5.2 meditation=10m mood=7 [--date yesterday] [--set] [--note ...]
    momentum log water 3                         the same for one habit
    momentum batch file.json | -                 JSON list of {habit, value, date, note, set}
    momentum today [--date D]                    progress for a day
    momentum summary [--days 30]                 streaks and consistency
    momentum entries [--habit H] [--days 7]      recent entries, with ids
    momentum undo | delete ID...                 take entries back
    momentum add-habit NAME [...] | edit-habit HABIT [...] | templates
    momentum gaps [--week last]                  days nothing was logged (the end-of-week review)
    momentum away FROM [TO] [--habit H]          a vacation / sick days: they count neither way
    momentum breaks [--delete ID]                list (or remove) breaks
    momentum routine add NAME --item floss --item water=1 | routines | routine delete NAME
    momentum insights [--days 90]                patterns between habits
    momentum export [--out FILE] | import FILE [--habit H]
    momentum import-training FILE [--dry-run]    read back an `export --what training` CSV
    momentum install-skill                       teach Claude Code to use this
    momentum workout "bench press: 60x8 60x8" "run: 5km 27:30" | training | exercise NAME | delete-sets ID...
    momentum eat porridge=2 "wrap: 520kcal 35p" | food | foods | save-food | delete-food ID... | targets

Several items in one `log` (or `batch`) are all-or-nothing: if any can't be logged, none are.
Exit code 2 = something couldn't be done (the message says why, with the candidates).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import analytics, cli_fitness, settings, transfer
from . import dates as D
from . import habits as H
from .store import Store
from .templates import TEMPLATES, template


class CliError(Exception):
    pass


def _out(args: argparse.Namespace, data: Any, text: str) -> None:
    print(json.dumps(data, indent=1, default=str) if args.json else text)


def _store(args: argparse.Namespace) -> Store:
    return Store(args.db or settings.default_db_path())


# -- log ---------------------------------------------------------------------------------------
def _looks_like_value(s: str) -> bool:
    s = s.strip().lower()
    return bool(s) and (s[0].isdigit() or s[0] in "-." or s in ("yes", "no", "done", "y", "n"))


def parse_items(raw: list[str]) -> list[tuple[str, str | None]]:
    """['water=3', 'meditation'] -> [('water', '3'), ('meditation', None)]; ['water', '3'] -> [('water', '3')]."""
    if len(raw) == 2 and "=" not in raw[0] and "=" not in raw[1] and _looks_like_value(raw[1]):
        return [(raw[0], raw[1])]
    out = []
    for item in raw:
        name, sep, value = item.partition("=")
        if not name.strip():
            raise CliError(f"no habit name in {item!r}")
        out.append((name.strip(), value.strip() if sep else None))
    return out


def run_items(store: Store, items: list[dict[str, Any]], source: str, today: date) -> list[dict[str, Any]]:
    """Resolve and check every item first, then log them all in one transaction (habits.log_many);
    a routine's name stands for its habits."""
    results = H.log_many(store, items, source=source, today=today)
    for r in results:  # progress after everything landed (two items for one habit add up)
        h = r["habit"]
        ev = analytics.evaluate(store, h, today=today)
        r["card"] = analytics.card(store, h, ev, date.fromisoformat(r["date"]))
    return results


def describe_result(r: dict[str, Any], today: date) -> str:
    h, card = r["habit"], r["card"]
    day = r["date"]
    when = "" if day == today.isoformat() else f" on {_day_words(day, today)}"
    if H.is_avoid(h):
        what = f"Logged a slip for {h['name']}{when}" if r["created"] else f"{h['name']}: a slip was already logged{when}"
    elif r["mode"] == "set":
        what = f"Set {h['name']} to {H.fmt_value(h, r['value'])}{when}" if r["created"] else f"Cleared {h['name']}{when}"
    elif not r["created"]:
        what = f"{h['name']} was already done{when}"
    elif h["kind"] == "check":
        what = f"Logged {h['name']}: done{when}"
    elif h["kind"] in ("scale", "time"):
        what = f"Logged {h['name']}: {H.fmt_value(h, r['value'])}{when}"
    else:
        what = f"Logged {h['name']} +{H.fmt_value(h, r['value'])}{when}"
    progress = card["progress_words"]
    if day != today.isoformat() and h["period"] == "day":
        progress = progress.replace(" today", " that day")
    state = card["period"]["state"] if card["period"] else ""
    flag = ""
    if h["goal"] != "none":
        flag = {"met": " (target met)", "partial": f" (partly met: {h.get('partial_label') or 'close'})",
                "missed": " (over the limit)" if h["goal"] == "at_most" and h["kind"] != "time" else " (missed)"}.get(state, "")
    how = card.get("how_well") or ""
    if how and state != "partial":
        flag += f", {how}"
    elif how:
        flag = f" (partly met: {how})"
    streak = f", streak {card['streak']} {D.period_noun(h['period'], card['streak'])}" if card["streak"] > 1 else ""
    eid = f" [entry {r['entry']['id']}]" if r.get("entry") else ""
    if H.is_avoid(h):
        flag, streak = "", ""
    derived = "".join(f"\n  -> {d['habit']} worked out as {d['words']} on {_day_words(d['date'], today)}"
                      for d in r.get("derived") or [])
    return f"{what} -> {progress}{flag}{streak}.{eid}{derived}"


def _day_words(ds: str, today: date) -> str:
    d = date.fromisoformat(ds)
    if d == today - timedelta(days=1):
        return f"yesterday ({ds})"
    if (today - d).days < 7:
        return f"{D.WEEKDAYS[d.weekday()].title()} {ds}"
    return ds


def cmd_log(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    items = [{"habit": n, "value": v, "date": args.date, "note": args.note or "", "set": args.set, "tags": args.tag}
             for n, v in parse_items(args.items)]
    results = run_items(store, items, args.source, today)
    _out(args, [_jsonable(r) for r in results], "\n".join(describe_result(r, today) for r in results))
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    try:
        items = json.loads(text)
    except ValueError as e:
        raise CliError(f"not valid JSON: {e}") from e
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or not all(isinstance(i, dict) and i.get("habit") for i in items):
        raise CliError('expected a JSON list like [{"habit": "water", "value": 3, "date": "yesterday"}]')
    store = _store(args)
    today = date.today()
    results = run_items(store, items, args.source, today)
    _out(args, [_jsonable(r) for r in results], "\n".join(describe_result(r, today) for r in results))
    return 0


def _jsonable(r: dict[str, Any]) -> dict[str, Any]:
    c = r["card"]
    return {"habit": r["habit"]["name"], "habit_id": r["habit"]["id"], "date": r["date"], "mode": r["mode"],
            "value": r["value"], "created": r["created"], "entry_id": (r.get("entry") or {}).get("id"),
            "day_value": r["day_value"], "progress": c["progress_words"],
            "state": c["period"]["state"] if c["period"] else None, "streak": c["streak"]}


# -- read ----------------------------------------------------------------------------------------
def _habit_line(c: dict[str, Any]) -> str:
    h = c["habit"]
    kind = h["kind"] + (f", {h['unit']}" if h["unit"] and h["kind"] != "duration" else "")
    if h["kind"] == "scale":
        kind += f" 1-{h['scale_max']}"
    if h["aggregate"] not in ("sum",) and h["kind"] != "scale":
        kind += f", keeps {h['aggregate']}"
    if H.is_avoid(h):
        kind = "avoid: log only slips; a day with nothing logged is clean"
    line = f"#{h['id']} {h['name']} ({kind}) - {c['target_words']} - {c['progress_words']}"
    if c.get("since_slip") is not None:
        line += f" - clean for {c['since_slip']} day{'s' if c['since_slip'] != 1 else ''}"
    elif c["streak"]:
        line += f" - streak {c['streak']} {D.period_noun(h['period'], c['streak'])}"
    if c.get("away"):
        line += f" - away today ({c['away']})"
    extras = []
    if h.get("caveat"):
        extras.append(f"caveat: {h['caveat']}")
    if h.get("derive"):
        extras.append(cli_fitness.link_words(h["derive"]))
    if h["aliases"]:
        extras.append("aliases: " + ", ".join(h["aliases"]))
    if h["category"]:
        extras.append("category: " + h["category"])
    if h.get("archived"):
        extras.append("ARCHIVED")
    return line + ("\n     " + "; ".join(extras) if extras else "")


def cmd_habits(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    cards = [analytics.card(store, h, analytics.evaluate(store, h, today=today)) for h in store.habits(args.all)]
    if not cards:
        _out(args, [], "No habits yet. Create one with `momentum add-habit` (see `momentum templates`).")
        return 0
    if args.table:
        _out(args, [_card_json(c) for c in cards], habits_table(store, cards, today) + _review_footer(store, today))
        return 0
    text = "\n".join(_habit_line(c) for c in cards)
    routines = store.routines()
    if routines:
        names = {h["id"]: h["name"] for h in store.habits(include_archived=True)}
        text += "\n\nRoutines (log by name): " + "; ".join(
            f"{r['name']} = " + ", ".join(names.get(i["habit_id"], "?") + (f"={i['value']}" if i.get("value") else "") for i in r["items"])
            for r in routines)
    text += _review_footer(store, today)
    _out(args, [_card_json(c) for c in cards], text)
    return 0


def say_example(h: dict[str, Any]) -> str:
    """How to say (and log) it: water=2, exercise, bedtime=23:30, "no social media" (a slip)."""
    def q(item: str) -> str:
        return f'"{item}"' if " " in item else item

    key = h["name"].lower()
    if H.is_avoid(h):
        return f"{q(key)} (a slip)"
    link = (h.get("derive") or {}).get("type")
    if link == "sleep":
        return f"from bedtime + wake-up (or {q(key + '=7h30')})"
    if link == "food":
        return "what you ate"
    if link in ("workout", "cardio"):
        return "your workout"
    if h["kind"] == "time":
        t = h.get("target")
        example = "=" + (H.fmt_clock(t) if t is not None else ("07:00" if "wake" in key or "up" in key.split() else "22:00"))
    else:
        example = {"check": "", "count": "=2", "duration": "=20m", "amount": "=5"}.get(h["kind"], "=7")
    out = q(key + example)
    return out + (f" (1-{h['scale_max']})" if h["kind"] == "scale" else "")


def _week_words(store: Store, h: dict[str, Any], ev: analytics.Evaluation, today: date) -> str:
    """This week so far: '3/4 met' for daily habits; the period's progress otherwise."""
    if h["period"] == "day":
        ws = D.period_start(today, "week", store.week_start()).isoformat()
        ps = [p for p in ev.periods if p["start"] >= ws and p["state"] not in ("rest", "away", "before")]
        met = sum(1 for p in ps if p["state"] == "met")
        if h["goal"] == "none" or h["target"] is None:
            return f"{met}/{len(ps)} logged"
        part = sum(1 for p in ps if p["state"] == "partial")
        return f"{met}/{len(ps)} met" + (f" (+{part} partly)" if part else "")
    return analytics.progress_words(h, ev.current()).replace(" this week", "").replace(" this month", " (month)")


def habits_table(store: Store, cards: list[dict[str, Any]], today: date) -> str:
    """A markdown table to show the user before dictating: what to say, target, today, this week,
    streak and 30-day consistency."""
    def cell(x: Any) -> str:
        return " ".join(str(x).replace("|", "/").split())

    rows = ["| Habit | Say | Target | Today | This week | Streak | 30 days |", "|---|---|---|---|---|---|---|"]
    for c in cards:
        h = c["habit"]
        ev = analytics.evaluate(store, h, today=today)
        if H.is_avoid(h):
            now = "slipped" if c["day_value"] else "clean so far"
            streak = f"clean {c['since_slip']}d"
        else:
            now = H.fmt_value(h, c["day_value"]) if c["day_value"] is not None else "-"
            streak = f"{c['streak']} {D.period_noun(h['period'], c['streak'])}" if c["streak"] else "-"
        if c.get("away"):
            now = f"away ({c['away']})"
        aliases = f" (also: {', '.join(h['aliases'][:4])})" if h["aliases"] else ""
        target = c["target_words"] + (f"; caveat: {h['caveat']}" if h.get("caveat") else "")
        cons = f"{c['consistency_30d']:.0f}%" if c["consistency_30d"] is not None else "-"
        cells = (h["name"] + aliases, say_example(h), target, now, _week_words(store, h, ev, today), streak, cons)
        rows.append("| " + " | ".join(cell(x) for x in cells) + " |")
    out = "\n".join(rows)
    routines = store.routines()
    if routines:
        names = {h["id"]: h["name"] for h in store.habits(include_archived=True)}
        out += "\n\nRoutines (say the name): " + "; ".join(
            f"{r['name']} = " + ", ".join(names.get(i["habit_id"], "?") + (f" {i['value']}" if i.get("value") else "") for i in r["items"])
            for r in routines)
    out += ('\n\nSay several at once, e.g. "3 water, gym, bed at 23:40 last night". '
            'Today by default; "yesterday", a weekday or a date also work.')
    return out


def _review_footer(store: Store, today: date) -> str:
    """At the end of a week (its last day, or the first days of the next): a nudge about unlogged days."""
    rv = analytics.review(store, today=today)
    if not rv["due"]:
        return ""
    return (f"\n\nEnd of week ({rv['label']}): {rv['missing_days']} due day(s) with nothing logged. "
            "Run `momentum gaps` and ask the user about them.")


def _card_json(c: dict[str, Any]) -> dict[str, Any]:
    h = c["habit"]
    keep = ("id", "name", "kind", "unit", "aggregate", "goal", "target", "target_hi", "period", "days", "scale_max", "category",
            "aliases", "archived", "caveat")
    return {**{k: h[k] for k in keep}, "target_words": c["target_words"], "progress": c["progress_words"],
            "streak": c["streak"], "best_streak": c["best_streak"], "consistency_30d": c["consistency_30d"]}


def cmd_today(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    on = D.parse_day(args.date, today)
    view = analytics.today_view(store, on, today=today)
    lines = [f"{_day_words(view['date'], today) if on != today else 'Today'} - {view['done']} of {view['due']} daily targets met"]
    group = None
    for c in view["habits"]:
        h = c["habit"]
        if h["category"] != group:
            group = h["category"]
            lines.append(f"\n{group or 'Other'}")
        state = c["period"]["state"] if c["period"] else "-"
        mark = {"met": "[x]", "partial": "[~]", "missed": "[!]", "rest": "[-]", "away": "[a]"}.get(state, "[ ]")
        rest = " (day off)" if not c["due"] else (f" ({c['away']})" if c.get("away") else "")
        lines.append(f"  {mark} {h['name']}: {c['progress_words']}{rest}")
    _out(args, {"date": view["date"], "done": view["done"], "due": view["due"],
                "habits": [{**_card_json(c), "state": c["period"]["state"] if c["period"] else None, "due": c["due"]}
                           for c in view["habits"]]}, "\n".join(lines) + _review_footer(store, today))
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    frm = today - timedelta(days=max(1, args.days) - 1)
    p = analytics.progress(store, frm, today, today=today)
    pct = p["consistency"]["pct"]
    lines = [f"Last {args.days} days: {pct if pct is not None else '-'}% of targets met "
             f"({p['consistency']['met']} met, {p['consistency']['missed']} missed), {p['entries']} entries"]
    for r in p["habits"]:
        h = r["habit"]
        c = r["consistency"]
        unit = D.period_noun(h["period"], 2)
        cons = f"{c['pct']:.0f}% ({c['met']}/{c['met'] + c['missed']} {unit})" if c["pct"] is not None else "no full periods yet"
        lines.append(f"- {h['name']}: {cons}; streak {r['streak']}, best {r['best_streak']}; now {r['progress_words']}")
    _out(args, {"from": frm.isoformat(), "to": today.isoformat(), "consistency": p["consistency"], "entries": p["entries"],
                "habits": [{"name": r["habit"]["name"], "consistency": r["consistency"], "streak": r["streak"],
                            "best_streak": r["best_streak"], "progress": r["progress_words"]} for r in p["habits"]]},
         "\n".join(lines))
    return 0


def cmd_entries(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    where, qa = ["e.date >= ?"], [(today - timedelta(days=max(1, args.days) - 1)).isoformat()]
    if args.habit:
        h = H.find_habit(store, args.habit)
        where.append("e.habit_id = ?")
        qa.append(h["id"])
    rows = store.q(
        "SELECT e.*, h.name AS habit FROM entries e JOIN habits h ON h.id = e.habit_id WHERE " + " AND ".join(where) +
        " ORDER BY e.date DESC, e.id DESC LIMIT ?", [*qa, args.limit])
    habits = {h["id"]: h for h in store.habits(include_archived=True)}
    lines = [f"[{r['id']}] {r['date']} {r['habit']}: {H.fmt_value(habits[r['habit_id']], r['value'])}"
             f" ({r['source']}){' - ' + r['note'] if r['note'] else ''}" for r in rows]
    _out(args, rows, "\n".join(lines) or "No entries in that time.")
    return 0


# -- take back -------------------------------------------------------------------------------------
def _entry_words(store: Store, e: dict[str, Any]) -> str:
    h = store.habit(e["habit_id"])
    return f"[{e['id']}] {e['date']} {h['name'] if h else '?'}: {H.fmt_value(h, e['value']) if h else e['value']}"


def cmd_delete(args: argparse.Namespace) -> int:
    store = _store(args)
    gone, missing = [], []
    with store.transaction():
        for eid in args.ids:
            e = H.delete_entry(store, eid)
            (gone if e else missing).append(e or eid)
    lines = [f"Deleted {_entry_words(store, e)}" for e in gone] + [f"No entry {m}" for m in missing]
    _out(args, {"deleted": [e["id"] for e in gone], "missing": missing}, "\n".join(lines))
    return 0 if not missing else 2


def cmd_undo(args: argparse.Namespace) -> int:
    store = _store(args)
    if args.food or args.workout:
        return cli_fitness.cmd_undo(args)
    # not the totals filled in from the food or workout logs: those go with --food / --workout
    e = store.one("SELECT * FROM entries WHERE source = ? AND auto = 0 ORDER BY id DESC LIMIT 1", (args.source,))
    if not e:
        raise CliError(f"nothing logged from {args.source} to undo")
    words = _entry_words(store, e)
    H.delete_entry(store, e["id"])
    _out(args, {"deleted": e["id"]}, f"Undone: {words}")
    return 0


# -- habits ------------------------------------------------------------------------------------------
def _habit_values(args: argparse.Namespace, kind_hint: str | None, goal_hint: str | None = None) -> dict[str, Any]:
    """Options -> habit values. `--target` keeps an edited habit's direction (at most stays at most);
    for a time of day it means "by this time"."""
    v: dict[str, Any] = {}
    if args.template:
        t = template(args.template)
        if not t:
            raise CliError(f"no template {args.template!r} (see `momentum templates`)")
        v.update(t)
    for k in ("kind", "unit", "category", "description"):
        if getattr(args, k) is not None:
            v[k] = getattr(args, k)
    if args.agg:
        v["aggregate"] = args.agg
    if args.per:
        v["period"] = args.per
    if args.scale_max:
        v["scale_max"] = args.scale_max
    if args.days_due:
        v["days"] = D.parse_days_mask(args.days_due)
    if args.color is not None:
        v["color"] = args.color
    kind = v.get("kind") or kind_hint or "check"

    def amount(s: str) -> float:
        if kind == "time":
            return H.parse_clock(s)
        return H.parse_duration(s) if kind == "duration" else H.parse_value({"kind": "amount", "name": "target", "unit": ""}, s)

    if args.no_target:
        v["goal"], v["target"] = "none", None
    elif args.avoid:
        v.update(kind="check", goal="at_most", target=0, period="day")
    elif args.between:
        v["goal"], v["target"], v["target_hi"] = "between", amount(args.between[0]), amount(args.between[1])
    elif args.at_most is not None:
        v["goal"], v["target"] = "at_most", amount(args.at_most)
    elif args.target is not None:
        keep = goal_hint if goal_hint in ("at_least", "at_most") else None
        v["goal"], v["target"] = keep or ("at_most" if kind == "time" else "at_least"), amount(args.target)
    if args.no_partial:
        v["partial"] = None
    elif args.partial is not None:
        v["partial"] = amount(args.partial)
    if args.partial_label is not None:
        v["partial_label"] = args.partial_label
    if args.caveat is not None:
        v["caveat"] = args.caveat
    if args.no_caveat:
        v["caveat"] = ""
    if args.no_derive:
        v["derive"] = None
    if args.alias:
        v["aliases"] = list(v.get("aliases") or []) + args.alias
    return v


def _derive_values(store: Store, args: argparse.Namespace, values: dict[str, Any]) -> None:
    if args.link:
        values["derive"] = cli_fitness.parse_link(store, args.link)
    if args.derive_from:
        parts = [x.strip() for x in args.derive_from.split(",")]
        if len(parts) != 2:
            raise CliError("--derive-from takes BEDTIME,WAKEUP (two habit names)")
        values["derive"] = {"type": "sleep", "bed": H.find_habit(store, parts[0])["id"], "wake": H.find_habit(store, parts[1])["id"]}


def cmd_add_habit(args: argparse.Namespace) -> int:
    store = _store(args)
    values = _habit_values(args, None)
    values["name"] = args.name
    _derive_values(store, args, values)
    if "kind" not in values:
        values["kind"] = "check"
    h = H.create_habit(store, values)
    c = analytics.card(store, h, analytics.evaluate(store, h))
    _out(args, _card_json(c), "Created " + _habit_line(c))
    return 0


def cmd_edit_habit(args: argparse.Namespace) -> int:
    store = _store(args)
    h = H.find_habit(store, args.habit)
    values = _habit_values(args, h["kind"], h["goal"])
    _derive_values(store, args, values)
    if args.alias:
        values["aliases"] = h["aliases"] + args.alias
    if args.remove_alias:
        drop = {a.lower() for a in args.remove_alias}
        values["aliases"] = [a for a in values.get("aliases", h["aliases"]) if a.lower() not in drop]
    if args.name:
        values["name"] = args.name
    if args.archive:
        values["archived"] = True
    if args.unarchive:
        values["archived"] = False
    if not values:
        raise CliError("nothing to change (see `momentum edit-habit --help`)")
    h = H.update_habit(store, h["id"], values)
    c = analytics.card(store, h, analytics.evaluate(store, h))
    _out(args, _card_json(c), "Updated " + _habit_line(c))
    return 0


def cmd_templates(args: argparse.Namespace) -> int:
    lines = []
    for t in TEMPLATES:
        hh = {**t, "id": 0, "days": t.get("days", D.ALL_DAYS), "scale_max": 10, "unit": t.get("unit", ""),
              "target": t.get("target", 1 if t["kind"] == "check" and t["goal"] != "none" else None)}
        lines.append(f"{t['key']:<10} {t['name']} ({t['kind']}{', ' + t['unit'] if t.get('unit') else ''}) - "
                     f"{H.describe_target(hh)} [{t['category']}]")
    _out(args, TEMPLATES, "\n".join(lines) + "\n\nUse one with: momentum add-habit NAME --template KEY [overrides]")
    return 0


# -- review, breaks, routines, insights, export / import ----------------------------------------------
def cmd_gaps(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    week = None
    if args.week == "this":
        week = D.period_start(today, "week", store.week_start())
    elif args.week == "last":
        week = D.period_start(today, "week", store.week_start()) - timedelta(days=7)
    elif args.week:
        week = D.period_start(D.parse_day(args.week, today), "week", store.week_start())
    rv = analytics.review(store, today=today, week=week)
    lines = [f"Week {rv['label']} ({rv['week_start']} to {rv['week_end']}):"]
    for g in rv["gaps"]:
        if g["week"]:
            lines.append(f"- {g['habit']['name']}: nothing logged all week")
        else:
            lines.append(f"- {g['habit']['name']}: " + ", ".join(_day_words(d, today) for d in g["days"]))
    if not rv["gaps"]:
        lines.append("Nothing missing: every due day has something logged.")
    else:
        lines.append("Ask the user what happened on those days, then log it with --date (or `momentum away` if they were away).")
    _out(args, rv, "\n".join(lines))
    return 0


def cmd_away(args: argparse.Namespace) -> int:
    store = _store(args)
    ids = [H.find_habit(store, n)["id"] for n in args.habit or []]
    b = H.add_break(store, args.first, args.last, kind=args.kind, label=args.label or "", habit_ids=ids)
    _out(args, b, f"Added break #{b['id']}: {H.break_words(store, b)}. Those days count neither for nor against.")
    return 0


def cmd_breaks(args: argparse.Namespace) -> int:
    store = _store(args)
    if args.delete:
        if not H.delete_break(store, args.delete):
            raise CliError(f"no break #{args.delete}")
        _out(args, {"deleted": args.delete}, f"Removed break #{args.delete}.")
        return 0
    bs = store.breaks()
    _out(args, bs, "\n".join(f"#{b['id']} {H.break_words(store, b)}" for b in bs) or "No breaks.")
    return 0


def cmd_routine(args: argparse.Namespace) -> int:
    store = _store(args)
    if args.action == "add":
        r = H.create_routine(store, {"name": args.name, "items": args.item or [], "aliases": args.alias or []})
        _out(args, r, f"Created routine {r['name']} ({len(r['items'])} habits). Log it with: momentum log \"{r['name']}\"")
        return 0
    r = H.find_routine(store, args.name)
    if not r:
        raise CliError(f"no routine {args.name!r}")
    H.delete_routine(store, r["id"])
    _out(args, {"deleted": r["id"]}, f"Deleted routine {r['name']}.")
    return 0


def cmd_routines(args: argparse.Namespace) -> int:
    store = _store(args)
    names = {h["id"]: h["name"] for h in store.habits(include_archived=True)}
    rs = store.routines()
    _out(args, rs, "\n".join(
        f"{r['name']}: " + ", ".join(names.get(i["habit_id"], "?") + (f"={i['value']}" if i.get("value") else "") for i in r["items"])
        + (f" (aliases: {', '.join(r['aliases'])})" if r["aliases"] else "") for r in rs) or "No routines.")
    return 0


def cmd_insights(args: argparse.Namespace) -> int:
    store = _store(args)
    today = date.today()
    res = analytics.insights(store, today - timedelta(days=max(14, args.days) - 1), today, today=today)
    lines = [f"- {i['words']} ({i['n_yes']} vs {i['n_no']} days)" for i in res["insights"]]
    _out(args, res, ("Patterns, not proof of cause:\n" + "\n".join(lines)) if lines else "No clear patterns yet (they need a few weeks of logs).")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    store = _store(args)
    text = transfer.export_csv(store) if args.what == "habits" else transfer.export_log(store, args.what)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {text.count(chr(10)) - 1} entries to {args.out}")
    else:
        sys.stdout.write(text)
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    store = _store(args)
    text = Path(args.file).read_text(encoding="utf-8-sig")
    res = transfer.import_csv(store, text, habit=args.habit, date_col=args.date_col, value_col=args.value_col,
                              habit_col=args.habit_col, mode="add" if args.add else "set", dry_run=args.dry_run)
    head = "Would import" if args.dry_run else "Imported"
    lines = [f"{head} {res['items']} day values from {res['rows']} rows."] + [f"  {p['date']} {p['habit']}: {p['value']}" for p in res["preview"][:10]]
    _out(args, res, "\n".join(lines))
    return 0


def cmd_import_training(args: argparse.Namespace) -> int:
    store = _store(args)
    try:
        text = Path(args.file).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        raise CliError(f"{args.file} isn't UTF-8 text: save it as 'CSV UTF-8', or write exports with `export --out FILE`") from e
    except OSError as e:
        raise CliError(f"can't read {args.file}: {e.strerror}") from e
    res = transfer.import_training(store, text, dry_run=args.dry_run)
    head = "Would import" if args.dry_run else "Imported"
    span = f", {res['first']} to {res['last']}" if res["added"] else ""
    lines = [f"{head} {res['added']} of {res['rows']} rows{span}."]
    if res["already"]:
        lines.append(f"  {res['already']} already in the log, skipped.")
    if res["demo"]:
        lines.append(f"  {res['demo']} demo rows skipped.")
    if res["new_exercises"]:
        lines.append(f"  New exercises: {', '.join(res['new_exercises'])}")
    for h in res["habits"]:
        verb = "would be filled" if args.dry_run else "filled"
        kept = f", {h['kept']} kept as logged by hand" if h["kept"] else ""
        lines.append(f"  -> {h['habit']}: {h['filled']} day(s) {verb}{kept}")
    if args.dry_run:
        lines += [f"  {p['date']} {p['exercise']}: {p['words']}" for p in res["preview"][:10]]
    _out(args, res, "\n".join(lines))
    return 0


# -- the Claude Code skill ---------------------------------------------------------------------------
def skill_text() -> str:
    root = settings.REPO_ROOT.as_posix()
    cmd = f"uv run -q --project {root} momentum --source claude"
    tpl = (Path(__file__).parent / "skill.md").read_text(encoding="utf-8")
    return tpl.replace("{{CMD}}", cmd).replace("{{ROOT}}", root)


def cmd_install_skill(args: argparse.Namespace) -> int:
    text = skill_text()
    if args.print:
        print(text)
        return 0
    dest = Path(args.dest) if args.dest else Path.home() / ".claude" / "skills" / "momentum"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "SKILL.md").write_text(text, encoding="utf-8")
    print(f"Installed the Momentum skill for Claude Code at {dest / 'SKILL.md'}.\n"
          "In any Claude Code session you can now say things like \"log 3 glasses of water and a 20 minute walk\".")
    return 0


# -- parser --------------------------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    # SUPPRESS: a subcommand must not reset a --json given before it (momentum --json habits)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    ap = argparse.ArgumentParser(prog="momentum", description="Log habits and see progress (Momentum).")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--source", choices=["cli", "claude"], default="cli", help="who is logging (shown in the app)")
    ap.add_argument("--db", type=Path, help="SQLite file (default: .momentum_data/momentum.sqlite3)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("habits", parents=[common], help="list habits")
    p.add_argument("--all", action="store_true", help="include archived habits")
    p.add_argument("--table", action="store_true", help="a table to show the user: what to say, target, today, week, streak")
    p.set_defaults(fn=cmd_habits)

    p = sub.add_parser("log", parents=[common], help="log one or more habits: water=3 run=5.2 meditation=10m")
    p.add_argument("items", nargs="+", help="habit=value items (or: HABIT VALUE). A bare habit name = done / +1")
    p.add_argument("--date", "-d", help="today (default), yesterday, a weekday, '3 days ago' or YYYY-MM-DD")
    p.add_argument("--note", "-n", help="a note on the entry")
    p.add_argument("--set", action="store_true", help="replace that day's value instead of adding to it")
    p.add_argument("--tag", "-t", action="append", help="a context word on the entries (travel, ill): repeatable")
    p.set_defaults(fn=cmd_log)

    p = sub.add_parser("batch", parents=[common], help="log a JSON list of items (file or - for stdin)")
    p.add_argument("file")
    p.set_defaults(fn=cmd_batch)

    p = sub.add_parser("today", parents=[common], help="progress for a day")
    p.add_argument("--date", "-d")
    p.set_defaults(fn=cmd_today)

    p = sub.add_parser("summary", parents=[common], help="streaks and consistency")
    p.add_argument("--days", type=int, default=30)
    p.set_defaults(fn=cmd_summary)

    p = sub.add_parser("entries", parents=[common], help="recent entries with their ids")
    p.add_argument("--habit")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(fn=cmd_entries)

    p = sub.add_parser("delete", parents=[common], help="delete entries by id")
    p.add_argument("ids", nargs="+", type=int)
    p.set_defaults(fn=cmd_delete)

    p = sub.add_parser("undo", parents=[common], help="delete the last thing logged from this source")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--food", action="store_true", help="the last `eat` instead of the last habit entry")
    g.add_argument("--workout", action="store_true", help="the last `workout`")
    p.set_defaults(fn=cmd_undo)

    for name, fn in (("add-habit", cmd_add_habit), ("edit-habit", cmd_edit_habit)):
        p = sub.add_parser(name, parents=[common], help=f"{name.split('-')[0]} a habit")
        if name == "add-habit":
            p.add_argument("name")
        else:
            p.add_argument("habit", help="the habit to change (name, alias or #id)")
            p.add_argument("--name", help="rename it")
            p.add_argument("--remove-alias", action="append")
            g = p.add_mutually_exclusive_group()
            g.add_argument("--archive", action="store_true")
            g.add_argument("--unarchive", action="store_true")
        p.add_argument("--template", help="start from a template (see `momentum templates`)")
        p.add_argument("--kind", choices=H.KINDS)
        p.add_argument("--unit")
        g = p.add_mutually_exclusive_group()
        g.add_argument("--target", help="at least this much per period (durations: 20m, 1h30; times: by 23:30)")
        g.add_argument("--at-most", help="no more than this per period")
        g.add_argument("--no-target", action="store_true", help="just track it")
        g.add_argument("--between", nargs=2, metavar=("LOW", "HIGH"), help="a range: 7h 9h, 1800 2200, 06:30 07:30")
        g.add_argument("--avoid", action="store_true", help="something to avoid: log only slips, a day with nothing logged is clean")
        p.add_argument("--caveat", help="what doesn't count against the goal, in words (\"10 min to message a friend is fine\")")
        p.add_argument("--no-caveat", action="store_true")
        p.add_argument("--derive-from", metavar="BEDTIME,WAKEUP", help="duration habits: work it out from these two time habits")
        p.add_argument("--from", dest="link", metavar="LOG",
                       help="fill it from a log: food:kcal|protein|carbs|fat|fibre, workout, cardio:km[:exercise], cardio:min[:exercise]")
        p.add_argument("--no-derive", action="store_true")
        p.add_argument("--partial", help="a looser second threshold that counts as partly met (bed by 00:30; under 2500 kcal)")
        p.add_argument("--partial-label", help="what partly met means, e.g. \"under maintenance\" or \"within 30 min\"")
        p.add_argument("--no-partial", action="store_true", help="remove the partly-met threshold")
        p.add_argument("--per", choices=H.PERIODS, help="the target's period (default day)")
        p.add_argument("--agg", choices=H.AGGREGATES, help="how a day's entries combine (default: sum; ratings avg)")
        p.add_argument("--days-due", help="daily habits: mon,wed,fri | weekdays | weekends")
        p.add_argument("--scale-max", type=int, help="ratings run 1..N (default 10)")
        p.add_argument("--category")
        p.add_argument("--alias", action="append", help="another name for it (repeatable)")
        p.add_argument("--description")
        p.add_argument("--color", type=int, choices=range(8))
        p.set_defaults(fn=fn)

    p = sub.add_parser("templates", parents=[common], help="ready-made habits")
    p.set_defaults(fn=cmd_templates)

    p = sub.add_parser("gaps", parents=[common], help="days nothing was logged in a week (default: the week under review)")
    p.add_argument("--week", help="this | last | a date in the week")
    p.set_defaults(fn=cmd_gaps)

    p = sub.add_parser("away", parents=[common], help="add a break (vacation, sick days): days that count neither way")
    p.add_argument("first", help="first day: YYYY-MM-DD, today, tomorrow, next friday, 20/12")
    p.add_argument("last", nargs="?", help="last day (default: the same day)")
    p.add_argument("--kind", choices=H.BREAK_KINDS, default="vacation")
    p.add_argument("--label", help="e.g. Lisbon, flu")
    p.add_argument("--habit", action="append", help="only for this habit (repeatable); default every habit")
    p.set_defaults(fn=cmd_away)

    p = sub.add_parser("breaks", parents=[common], help="list breaks, or remove one")
    p.add_argument("--delete", type=int, metavar="ID")
    p.set_defaults(fn=cmd_breaks)

    p = sub.add_parser("routine", parents=[common], help="add or delete a routine (several habits logged by one name)")
    p.add_argument("action", choices=["add", "delete"])
    p.add_argument("name")
    p.add_argument("--item", action="append", help="a habit, optionally with a value: floss, water=1, meditation=10m")
    p.add_argument("--alias", action="append")
    p.set_defaults(fn=cmd_routine)

    p = sub.add_parser("routines", parents=[common], help="list routines")
    p.set_defaults(fn=cmd_routines)

    p = sub.add_parser("insights", parents=[common], help="patterns between habits")
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(fn=cmd_insights)

    cli_fitness.add_parsers(sub, common)

    p = sub.add_parser("export", parents=[common], help="all entries as CSV")
    p.add_argument("--what", choices=["habits", "training", "food"], default="habits", help="which log (default: habit entries)")
    p.add_argument("--out", help="file to write (default: print)")
    p.set_defaults(fn=cmd_export)

    p = sub.add_parser("import", parents=[common], help="entries from a CSV (date, habit, value) or one habit's column")
    p.add_argument("file")
    p.add_argument("--habit", help="every row is this habit (then only date and value columns are needed)")
    p.add_argument("--date-col")
    p.add_argument("--value-col")
    p.add_argument("--habit-col")
    p.add_argument("--add", action="store_true", help="add to each day instead of replacing it")
    p.add_argument("--dry-run", action="store_true", help="show what would be imported")
    p.set_defaults(fn=cmd_import)

    p = sub.add_parser("import-training", parents=[common], help="workouts and cardio from an `export --what training` CSV")
    p.add_argument("file")
    p.add_argument("--dry-run", action="store_true", help="show what would be imported")
    p.set_defaults(fn=cmd_import_training)

    p = sub.add_parser("install-skill", parents=[common], help="install the Claude Code skill (~/.claude/skills/momentum)")
    p.add_argument("--dest", help="folder to write SKILL.md into")
    p.add_argument("--print", action="store_true", help="print it instead")
    p.set_defaults(fn=cmd_install_skill)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except (CliError, H.HabitError, D.DateError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
