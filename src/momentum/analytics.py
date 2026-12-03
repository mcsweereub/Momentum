"""Progress and consistency, computed one way for every view (Today, a habit's page, Progress,
the CLI's summary): `evaluate()` turns a habit and its entries into day values and one state per
period, and everything else reads from that.

Period states:
  met       the target was reached (at least) or not exceeded (at most); goal 'none': something logged
  missed    the period is over and it wasn't
  pending   the current period, not decided yet (an 'at most' habit already over its limit is missed)
  rest      a daily habit's day off (not one of its weekdays)
  none      no data for an averaged/last-value habit (a mood not rated): neither met nor missed
  before    the first, partial period before the habit started, when it wasn't met

Streaks count consecutive met periods, skipping rest/none/pending; a miss ends them. Consistency
= met / (met + missed). A summed habit with nothing logged counts as 0 for the day.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import dates as D
from .habits import combine, describe_target, fmt_value
from .store import Store

EPS = 1e-9
ROLLING = {"day": 28, "week": 8, "month": 6}  # periods in the rolling-consistency window
DECIDED = ("met", "missed")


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
        """(current, best) in periods. `upto` = evaluate as if the last period were that index."""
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
        met = sum(p["state"] == "met" for p in sel)
        missed = sum(p["state"] == "missed" for p in sel)
        return {"pct": round(100 * met / (met + missed), 1) if met + missed else None, "met": met, "missed": missed}

    def rolling(self) -> list[float | None]:
        """For each period: % met over the last ROLLING[period] periods (decided ones only)."""
        w = ROLLING[self.habit["period"]]
        out: list[float | None] = []
        for i in range(len(self.periods)):
            win = self.periods[max(0, i - w + 1): i + 1]
            met = sum(p["state"] == "met" for p in win)
            dec = sum(p["state"] in DECIDED for p in win)
            out.append(round(100 * met / dec, 1) if dec else None)
        return out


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
    """One period's value and state; `vals` = its days' values, in date order."""
    ss, es = s.isoformat(), e.isoformat()
    has = bool(vals)
    agg = habit["aggregate"]
    value: float | None
    if not has:
        value = 0.0 if summed(habit) else None
    elif summed(habit):
        value = float(sum(v for _, v in vals))
    elif agg == "avg":
        value = sum(v for _, v in vals) / len(vals)
    elif agg == "max":
        value = max(v for _, v in vals)
    else:  # last
        value = vals[-1][1]
    current = s <= today <= e
    goal, target = habit["goal"], habit["target"]
    if habit["period"] == "day" and not D.scheduled(s, habit["days"]):
        state = "rest"
    elif goal == "none" or target is None:
        logged = has and (not summed(habit) or (value or 0) > 0)
        state = "met" if logged else ("pending" if current else "missed")
    elif value is None:
        state = "pending" if current else "none"
    elif goal == "at_least":
        state = "met" if value >= target - EPS else ("pending" if current else "missed")
    else:  # at_most
        state = "missed" if value > target + EPS else ("pending" if current else "met")
    if s < start and state != "met":
        state = "before"  # a first, partial week/month isn't held against you
    return {"start": ss, "end": es, "label": D.period_label(s, habit["period"]), "value": value, "state": state,
            "days_logged": len(vals)}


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
        "remaining": remaining,
        "streak": cur,
        "best_streak": best,
        "streak_unit": D.period_noun(habit["period"]),
        "consistency_30d": last30["pct"],
        "recent": [{"start": r["start"], "label": r["label"], "state": r["state"], "value": r["value"]} for r in recent],
        "entries": entries,
    }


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
        days_out.append({"date": ds, "value": ev.day_values.get(ds), "state": st})
    roll = ev.rolling()
    idx = [i for i, p in enumerate(ev.periods) if p["end"] >= fs and p["start"] <= ts]
    periods = [{**ev.periods[i], "rolling": roll[i]} for i in idx]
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
        "streak": {"current": cur, "best": best, "unit": D.period_noun(habit["period"])},
        "consistency": ev.consistency(fs, ts),
        "current": card(store, habit, ev),
        "stats": {
            "total": total,
            "per_day": (total / n_days if n_days else None) if total is not None else (sum(in_range) / len(in_range) if in_range else None),
            "per_period": (sum(decided) / len(decided)) if decided else None,
            "logged_days": len(in_range),
            "days": n_days,
            "entries": entries,
            "best_day": {"date": best_day[0], "value": best_day[1]} if best_day else None,
        },
    }


def progress(store: Store, date_from: date, date_to: date, *, today: date | None = None, habits: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Across all active habits: weekly consistency, a daily completion map, and a row per habit."""
    today = today or date.today()
    ws = store.week_start()
    date_to = min(date_to, today)
    fs, ts = date_from.isoformat(), date_to.isoformat()
    habits = habits if habits is not None else store.habits()
    weeks = D.periods(date_from, date_to, "week", ws)
    week_met = defaultdict(int)
    week_missed = defaultdict(int)
    day_met = defaultdict(int)
    day_due = defaultdict(int)
    rows = []
    all_met = all_missed = 0
    for h in habits:
        ev = evaluate(store, h, today=today, week_start=ws)
        for p in ev.periods:
            if p["end"] < fs or p["start"] > ts:
                continue
            if h["period"] == "day":
                if p["state"] in ("met", "missed", "pending"):
                    day_due[p["start"]] += 1
                    day_met[p["start"]] += p["state"] == "met"
            if h["period"] in ("day", "week") and p["state"] in DECIDED:
                wk = D.period_start(date.fromisoformat(p["start"]), "week", ws).isoformat()
                if p["state"] == "met":
                    week_met[wk] += 1
                else:
                    week_missed[wk] += 1
        c = ev.consistency(fs, ts)
        all_met += c["met"]
        all_missed += c["missed"]
        roll = ev.rolling()
        sel = [i for i, p in enumerate(ev.periods) if p["end"] >= fs and p["start"] <= ts]
        cur, best = ev.streaks()
        rows.append({
            **card(store, h, ev, history=14),
            "consistency": c,
            "trend": [{"start": ev.periods[i]["start"], "label": ev.periods[i]["label"], "pct": roll[i]} for i in sel],
            "streak": cur,
            "best_streak": best,
        })
    week_rows = []
    for s, _e in weeks:
        k = s.isoformat()
        m, x = week_met.get(k, 0), week_missed.get(k, 0)
        week_rows.append({"start": k, "label": D.period_label(s, "week"), "met": m, "missed": x,
                          "pct": round(100 * m / (m + x), 1) if m + x else None})
    daymap = {d: {"met": day_met[d], "due": n, "pct": round(100 * day_met[d] / n, 1)} for d, n in day_due.items() if n}
    entries = store.q("SELECT COUNT(*) AS n FROM entries WHERE date BETWEEN ? AND ?", (fs, ts))[0]["n"]
    return {
        "range": {"from": fs, "to": ts},
        "consistency": {"pct": round(100 * all_met / (all_met + all_missed), 1) if all_met + all_missed else None,
                        "met": all_met, "missed": all_missed},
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
    return {"date": on.isoformat(), "today": today.isoformat(), "habits": cards, "due": len(due), "done": done}
