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
    momentum install-skill                       teach Claude Code to use this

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

from . import analytics, settings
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
    """Resolve and check every item first, then log them all in one transaction."""
    errors, plan = [], []
    for it in items:
        try:
            h = H.find_habit(store, str(it["habit"]))
            day = D.parse_day(it.get("date"), today)
            mode = "set" if it.get("set") else "add"
            v = it.get("value")
            value = 1.0 if v is None and h["kind"] == "check" else H.parse_value(h, v)
            H.check_value(h, value, mode)
            plan.append((h, value, day, mode, str(it.get("note") or "")))
        except (H.HabitError, D.DateError) as e:
            errors.append(f"{it.get('habit')}: {e}")
    if errors:
        raise CliError("nothing was logged:\n  " + "\n  ".join(errors))
    results = []
    with store.transaction():
        for h, value, day, mode, note in plan:
            res = H.log(store, h, value, day=day, note=note, mode=mode, source=source, today=today)
            results.append({"habit": h, "value": value, "mode": mode, **res})
    for r in results:  # progress after everything landed (two items for one habit add up)
        h = r["habit"]
        ev = analytics.evaluate(store, h, today=today)
        r["card"] = analytics.card(store, h, ev, date.fromisoformat(r["date"]))
    return results


def describe_result(r: dict[str, Any], today: date) -> str:
    h, card = r["habit"], r["card"]
    day = r["date"]
    when = "" if day == today.isoformat() else f" on {_day_words(day, today)}"
    if r["mode"] == "set":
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
    return f"{what} -> {progress}{flag}{streak}.{eid}"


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
    items = [{"habit": n, "value": v, "date": args.date, "note": args.note or "", "set": args.set}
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
    line = f"#{h['id']} {h['name']} ({kind}) - {c['target_words']} - {c['progress_words']}"
    if c["streak"]:
        line += f" - streak {c['streak']} {D.period_noun(h['period'], c['streak'])}"
    extras = []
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
    _out(args, [_card_json(c) for c in cards], "\n".join(_habit_line(c) for c in cards))
    return 0


def _card_json(c: dict[str, Any]) -> dict[str, Any]:
    h = c["habit"]
    keep = ("id", "name", "kind", "unit", "aggregate", "goal", "target", "period", "days", "scale_max", "category",
            "aliases", "archived")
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
        mark = {"met": "[x]", "missed": "[!]", "rest": "[-]"}.get(state, "[ ]")
        rest = " (day off)" if not c["due"] else ""
        lines.append(f"  {mark} {h['name']}: {c['progress_words']}{rest}")
    _out(args, {"date": view["date"], "done": view["done"], "due": view["due"],
                "habits": [{**_card_json(c), "state": c["period"]["state"] if c["period"] else None, "due": c["due"]}
                           for c in view["habits"]]}, "\n".join(lines))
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
    e = store.one("SELECT * FROM entries WHERE source = ? ORDER BY id DESC LIMIT 1", (args.source,))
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
    if args.alias:
        v["aliases"] = list(v.get("aliases") or []) + args.alias
    return v


def cmd_add_habit(args: argparse.Namespace) -> int:
    store = _store(args)
    values = _habit_values(args, None)
    values["name"] = args.name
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
    p.set_defaults(fn=cmd_habits)

    p = sub.add_parser("log", parents=[common], help="log one or more habits: water=3 run=5.2 meditation=10m")
    p.add_argument("items", nargs="+", help="habit=value items (or: HABIT VALUE). A bare habit name = done / +1")
    p.add_argument("--date", "-d", help="today (default), yesterday, a weekday, '3 days ago' or YYYY-MM-DD")
    p.add_argument("--note", "-n", help="a note on the entry")
    p.add_argument("--set", action="store_true", help="replace that day's value instead of adding to it")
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

    p = sub.add_parser("undo", parents=[common], help="delete the last entry logged from this source")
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
