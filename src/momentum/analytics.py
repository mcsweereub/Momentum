"""Progress and consistency, computed one way for every view (Today, a habit's page, Progress,
the CLI's summary): `evaluate()` turns a habit and its entries into day values and one state per
period, and everything else reads from that.

Period states:
  met       the target was reached (at least) or not exceeded (at most); goal 'none': something logged
  partial   not the target, but within the looser threshold ("partly met": bed within 30 min, under
            maintenance calories); shown with its label
  missed    the period is over and it wasn't
  pending   the current period, not decided yet (an 'at most' habit already over its limit is missed)
  rest      a daily habit's day off (not one of its weekdays)
  none      no data for an averaged/last-value habit (a mood not rated): neither met nor missed
  before    the first, partial period before the habit started, when it wasn't met

Each decided period also has a margin: how far it beat (+) or missed (-) the target.

Streaks count consecutive met periods, skipping rest/none/pending/partial; a miss ends them.
Consistency = (met + partial / 2) / (met + partial + missed).
A summed habit with nothing logged counts as 0 for the day.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import dates as D
from .habits import combine, describe_target, fmt_value, margin_words, on_axis
from .store import Store

EPS = 1e-9
ROLLING = {"day": 28, "week": 8, "month": 6}  # periods in the rolling-consistency window
DECIDED = ("met", "partial", "missed")


def summed(habit: dict[str, Any]) -> bool:
    return habit["kind"] == "check" or habit["aggregate"] == "sum"


@dataclass
class Evaluation:
    habit: dict[str, Any]
    today: date
    start: date
    day_values: dict[str, float]
    periods: list[dict[str, Any]] = field(default_factory=list)  # chronological, start..today

    # -- lookups ----------------------------------------------------------------------------
    def period_index(self, d: date) -> int | None:
        ds = d.isoformat()
        for i in range(len(self.periods) - 1, -1, -1):
            p = self.periods[i]
            if p["start"] <= ds <= p["end"]:
                return i
        return None

    def current(self) -> dict[str, Any] | None:
        return self.periods[-1] if self.periods else None

    # -- streaks & consistency ----------------------------------------------------------------
    def streaks(self, upto: int | None = None) -> tuple[int, int]:
        """(current, best) in periods. `upto` = evaluate as if the last period were that index.
        A partly-met period neither extends nor breaks a streak."""
        ps = self.periods if upto is None else self.periods[: upto + 1]
        cur = 0
        for p in reversed(ps):
            if p["state"] == "met":
                cur += 1
            elif p["state"] in ("missed", "before"):
                break
        best = run = 0
        for p in ps:
            if p["state"] == "met":
                run += 1
                best = max(best, run)
            elif p["state"] in ("missed", "before"):
                run = 0
        return cur, best

    def consistency(self, date_from: str | None = None, date_to: str | None = None) -> dict[str, Any]:
        sel = [p for p in self.periods if (not date_from or p["end"] >= date_from) and (not date_to or p["start"] <= date_to)]
        return score([p["state"] for p in sel])

    def rolling(self) -> list[float | None]:
        """For each period: the consistency score over the last ROLLING[period] periods."""
        w = ROLLING[self.habit["period"]]
        return [score([p["state"] for p in self.periods[max(0, i - w + 1): i + 1]])["pct"] for i in range(len(self.periods))]

    def margin(self, date_from: str | None = None, date_to: str | None = None) -> float | None:
        """The average margin over decided periods: + = beat the target by that much on average."""
        ms = [p["margin"] for p in self.periods if p["state"] in DECIDED and p["margin"] is not None
              and (not date_from or p["end"] >= date_from) and (not date_to or p["start"] <= date_to)]
        return sum(ms) / len(ms) if ms else None


def score(states: list[str]) -> dict[str, Any]:
    """Consistency of some periods: met counts 1, partly met 1/2, missed 0 (others don't count)."""
    met = states.count("met")
    partial = states.count("partial")
    missed = states.count("missed")
    n = met + partial + missed
    return {"pct": round(100 * (met + partial / 2) / n, 1) if n else None, "met": met, "partial": partial, "missed": missed}


def evaluate(store: Store, habit: dict[str, Any], *, today: date | None = None, week_start: int | None = None,
             entries: list[dict[str, Any]] | None = None) -> Evaluation:
    today = today or date.today()
    ws = store.week_start() if week_start is None else week_start
    rows = entries if entries is not None else store.entries_for(habit["id"], date_to=today.isoformat())
    by_day: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        if r["date"] <= today.isoformat():
            by_day[r["date"]].append(r["value"])
    dv = {d: v for d, vals in by_day.items() if (v := combine(habit, vals)) is not None}
    start = date.fromisoformat(habit["start_date"])
    if dv:
        start = min(start, date.fromisoformat(min(dv)))
    start = min(start, today)
    ev = Evaluation(habit, today, start, dv)
    period = habit["period"]
    buckets: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for d, v in sorted(dv.items()):
        buckets[D.period_start(date.fromisoformat(d), period, ws).isoformat()].append((d, v))
    for s, e in D.periods(start, today, period, ws):
        ev.periods.append(_period(habit, buckets.get(s.isoformat(), []), s, e, today, start))
    return ev


def _period(habit: dict[str, Any], vals: list[tuple[str, float]], s: date, e: date, today: date, start: date) -> dict[str, Any]:
    """One period's value, state and margin; `vals` = its days' values, in date order."""
    ss, es = s.isoformat(), e.isoformat()
    has = bool(vals)
    agg = habit["aggregate"]
    value: float | None
    if not has:
        value = 0.0 if summed(habit) else None
    elif summed(habit):
        value = float(sum(v for _, v in vals))
    elif agg == "avg":
        value = combine(habit, [v for _, v in vals])
    elif agg == "max":
        value = max(v for _, v in vals)
    else:  # last
        value = vals[-1][1]
    current = s <= today <= e
    # a day's "latest value" (bedtime, weight) is settled once logged; totals and averages can still move
    open_ = current and not (has and agg == "last" and habit["period"] == "day" and not summed(habit))
    goal, target = habit["goal"], habit["target"]
    margin = None
    if habit["period"] == "day" and not D.scheduled(s, habit["days"]):
        state = "rest"
    elif goal == "none" or target is None:
        logged = has and (not summed(habit) or (value or 0) > 0)
        state = "met" if logged else ("pending" if current else "missed")
    elif value is None:
        state = "pending" if current else "none"
    else:
        x = on_axis(habit, value)
        margin = (x - target) if goal == "at_least" else (target - x)
        verdict = judge(habit, x)
        if goal == "at_least":
            state = "met" if verdict == "met" else ("pending" if open_ else verdict)
        else:  # at most: going over can't be undone (a total only grows), so that shows at once
            state = ("pending" if verdict == "met" else verdict) if open_ else verdict
    if s < start and state != "met":
        state = "before"  # a first, partial week/month isn't held against you
    return {"start": ss, "end": es, "label": D.period_label(s, habit["period"]), "value": value, "state": state,
            "margin": margin, "days_logged": len(vals)}


def judge(habit: dict[str, Any], x: float) -> str:
    """met / partial / missed for a value already on the habit's axis (see habits.on_axis)."""
    t = habit["target"]
    p = habit.get("partial")
    p = on_axis(habit, p) if p is not None else None
    if habit["goal"] == "at_least":
        if x >= t - EPS:
            return "met"
        return "partial" if p is not None and x >= p - EPS else "missed"
    if x <= t + EPS:
        return "met"
    return "partial" if p is not None and x <= p + EPS else "missed"


# -- summaries ----------------------------------------------------------------------------------
def progress_words(habit: dict[str, Any], p: dict[str, Any] | None) -> str:
    """'5 of 8 glasses today', '2 of 3 this week', 'done today', '1 of at most 2 today'."""
    if not p:
        return ""
    when = D.this_period_words(habit["period"])
    v, t = p["value"], habit["target"]
    if habit["goal"] == "none" or t is None:
        return f"{fmt_value(habit, v)} {when}" if v is not None and (v or not summed(habit)) else f"nothing yet {when}"
    if habit["kind"] == "check":
        if habit["period"] == "day":
            return f"done {when}" if v else f"not done {when}"
        return f"{int(v or 0)} of {int(t)} {when}" if habit["goal"] == "at_least" else f"{int(v or 0)} (limit {int(t)}) {when}"
    if habit["kind"] == "time":
        return f"{fmt_value(habit, v)} {when}" if v is not None else f"not logged {when}"
    shown = fmt_value(habit, v, unit=False) if v is not None else "no rating"
    if habit["goal"] == "at_least":
        return f"{shown} of {fmt_value(habit, t)} {when}"
    return f"{shown} (limit {fmt_value(habit, t)}) {when}"


def card(store: Store, habit: dict[str, Any], ev: Evaluation, on: date | None = None, *, history: int = 7) -> dict[str, Any]:
    """What a list or the Today page shows for a habit: the period containing `on`, the streak
    as of now, recent period states, and the day's entries."""
    on = on or ev.today
    idx = ev.period_index(on)
    p = ev.periods[idx] if idx is not None else None
    cur, best = ev.streaks()
    recent = ev.periods[max(0, (idx if idx is not None else len(ev.periods) - 1) - history + 1): (idx if idx is not None else len(ev.periods) - 1) + 1]
    ds = on.isoformat()
    entries = store.q("SELECT id, date, value, note, source, created_at FROM entries WHERE habit_id = ? AND date = ? ORDER BY id",
                      (habit["id"], ds))
    last30 = ev.consistency((ev.today - timedelta(days=29)).isoformat(), ev.today.isoformat())
    t = habit["target"]
    remaining = None
    if p and t is not None and habit["goal"] == "at_least" and p["value"] is not None:
        remaining = max(0.0, t - p["value"])
    elif p and t is not None and habit["goal"] == "at_most" and p["value"] is not None:
        remaining = t - p["value"]  # negative = over the limit
    return {
        "habit": public(habit),
        "target_words": describe_target(habit),
        "date": ds,
        "day_value": ev.day_values.get(ds),
        "due": habit["period"] != "day" or D.scheduled(on, habit["days"]),
        "period": p,
        "progress_words": progress_words(habit, p),
        "how_well": how_well(habit, p),
        "remaining": remaining,
        "streak": cur,
        "best_streak": best,
        "streak_unit": D.period_noun(habit["period"]),
        "consistency_30d": last30["pct"],
        "recent": [{"start": r["start"], "label": r["label"], "state": r["state"], "value": r["value"]} for r in recent],
        "entries": entries,
    }


def how_well(habit: dict[str, Any], p: dict[str, Any] | None) -> str:
    """By how much: "20m early", "within 30 min, 15m late", "under maintenance, 300 kcal over",
    "500 kcal under so far" while the day (or week) is still open."""
    if not p or p.get("margin") is None or p["state"] in ("rest", "before", "none"):
        return ""
    words = margin_words(habit, p["margin"])
    if p["state"] == "partial":
        return f"{habit.get('partial_label') or 'partly met'}, {words}"
    return words + (" so far" if p["state"] == "pending" else "")


def public(habit: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in habit.items() if not k.startswith("_")}


def habit_stats(store: Store, habit: dict[str, Any], date_from: date, date_to: date, *, today: date | None = None) -> dict[str, Any]:
    """Everything a habit's own page draws, for one date range."""
    ev = evaluate(store, habit, today=today)
    today = ev.today
    date_to = min(date_to, today)
    date_from = min(date_from, date_to)
    fs, ts = date_from.isoformat(), date_to.isoformat()
    by_start = {p["start"]: p for p in ev.periods}
    daily = habit["period"] == "day"
    days_out = []
    for d in D.days(date_from, date_to):
        ds = d.isoformat()
        st = by_start.get(ds, {}).get("state") if daily else None
        if d < ev.start:
            st = "before"
        v = ev.day_values.get(ds)
        p = by_start.get(ds, {}) if daily else {}
        # x = the value on the chart axis (times wrap around the target, so 00:45 plots after 23:40)
        days_out.append({"date": ds, "value": v, "x": on_axis(habit, v) if v is not None else None, "state": st,
                         "margin": p.get("margin")})
    roll = ev.rolling()
    idx = [i for i, p in enumerate(ev.periods) if p["end"] >= fs and p["start"] <= ts]
    periods = [{**ev.periods[i], "rolling": roll[i],
                "x": on_axis(habit, ev.periods[i]["value"]) if ev.periods[i]["value"] is not None else None} for i in idx]
    in_range = [v for d, v in ev.day_values.items() if fs <= d <= ts]
    elapsed_from = max(date_from, ev.start)
    n_days = (date_to - elapsed_from).days + 1 if elapsed_from <= date_to else 0
    total = sum(in_range) if summed(habit) else None
    best_day = max(((d, v) for d, v in ev.day_values.items() if fs <= d <= ts), key=lambda x: (x[1], x[0]), default=None)
    decided = [ev.periods[i]["value"] for i in idx if ev.periods[i]["state"] in DECIDED and ev.periods[i]["value"] is not None]
    cur, best = ev.streaks()
    entries = store.q("SELECT COUNT(*) AS n FROM entries WHERE habit_id = ? AND date BETWEEN ? AND ?", (habit["id"], fs, ts))[0]["n"]
    return {
        "habit": public(habit),
        "target_words": describe_target(habit),
        "range": {"from": fs, "to": ts},
        "started": ev.start.isoformat(),
        "days": days_out,
        "periods": periods,
        "rolling_window": ROLLING[habit["period"]],
        "partial_x": on_axis(habit, habit["partial"]) if habit.get("partial") is not None else None,
        "streak": {"current": cur, "best": best, "unit": D.period_noun(habit["period"])},
        "consistency": ev.consistency(fs, ts),
        "current": card(store, habit, ev),
        "stats": {
            "total": total,
            "per_day": (total / n_days if n_days else None) if total is not None else (combine({**habit, "aggregate": "avg"}, in_range) if in_range else None),
            "margin": ev.margin(fs, ts),
            "margin_words": margin_words(habit, ev.margin(fs, ts)),
            "per_period": (sum(decided) / len(decided)) if decided else None,
            "logged_days": len(in_range),
            "days": n_days,
            "entries": entries,
            "best_day": {"date": best_day[0], "value": best_day[1]} if best_day else None,
        },
    }


def progress(store: Store, date_from: date, date_to: date, *, today: date | None = None, habits: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Across all active habits: weekly consistency, a daily completion map, and a row per habit.
    Partly met counts as half everywhere (see `score`)."""
    today = today or date.today()
    ws = store.week_start()
    date_to = min(date_to, today)
    fs, ts = date_from.isoformat(), date_to.isoformat()
    habits = habits if habits is not None else store.habits()
    weeks = D.periods(date_from, date_to, "week", ws)
    week_states: dict[str, list[str]] = defaultdict(list)
    day_states: dict[str, list[str]] = defaultdict(list)
    all_states: list[str] = []
    rows = []
    for h in habits:
        ev = evaluate(store, h, today=today, week_start=ws)
        for p in ev.periods:
            if p["end"] < fs or p["start"] > ts:
                continue
            if h["period"] == "day" and p["state"] in (*DECIDED, "pending"):
                day_states[p["start"]].append(p["state"])
            if h["period"] in ("day", "week") and p["state"] in DECIDED:
                week_states[D.period_start(date.fromisoformat(p["start"]), "week", ws).isoformat()].append(p["state"])
            all_states.append(p["state"])
        roll = ev.rolling()
        sel = [i for i, p in enumerate(ev.periods) if p["end"] >= fs and p["start"] <= ts]
        cur, best = ev.streaks()
        rows.append({
            **card(store, h, ev, history=14),
            "consistency": ev.consistency(fs, ts),
            "margin_words": margin_words(h, ev.margin(fs, ts)),
            "trend": [{"start": ev.periods[i]["start"], "label": ev.periods[i]["label"], "pct": roll[i]} for i in sel],
            "streak": cur,
            "best_streak": best,
        })
    week_rows = []
    for s, _e in weeks:
        k = s.isoformat()
        week_rows.append({"start": k, "label": D.period_label(s, "week"), **score(week_states.get(k, []))})
    daymap = {}
    for d, sts in day_states.items():
        sc = score([s if s != "pending" else "missed" for s in sts])  # today: share done so far
        daymap[d] = {"met": sc["met"], "partial": sc["partial"], "due": len(sts), "pct": sc["pct"]}
    entries = store.q("SELECT COUNT(*) AS n FROM entries WHERE date BETWEEN ? AND ?", (fs, ts))[0]["n"]
    return {
        "range": {"from": fs, "to": ts},
        "consistency": score(all_states),
        "weeks": week_rows,
        "days": daymap,
        "habits": rows,
        "entries": entries,
    }


def today_view(store: Store, on: date, *, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    ws = store.week_start()
    cards = [card(store, h, evaluate(store, h, today=today, week_start=ws), on) for h in store.habits()]
    due = [c for c in cards if c["due"] and c["habit"]["period"] == "day" and c["period"]]
    done = sum(c["period"]["state"] == "met" for c in due)
    partly = sum(c["period"]["state"] == "partial" for c in due)
    return {"date": on.isoformat(), "today": today.isoformat(), "habits": cards, "due": len(due), "done": done, "partial": partly}
