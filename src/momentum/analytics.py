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
  away      a day on a break (vacation, sick) that wasn't met anyway; a week or month entirely on one.
            A week partly on a break needs proportionally less ("4 a week", away 3 days -> 3 of 4 days' worth)
  none      no data for an averaged/last-value habit (a mood not rated): neither met nor missed
  before    the first, partial period before the habit started, when it wasn't met

Each decided period also has a margin: how far it beat (+) or missed (-) the target.

Streaks count consecutive met periods, skipping rest/away/none/pending/partial; a miss ends them.
Consistency = (met + partial / 2) / (met + partial + missed).
A summed habit with nothing logged counts as 0 for the day.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import dates as D
from .habits import DAY_MIN, combine, describe_target, fmt_value, is_avoid, margin_words, on_axis
from .store import Store, decode_entry

EPS = 1e-9
ROLLING = {"day": 28, "week": 8, "month": 6}  # periods in the rolling-consistency window
DECIDED = ("met", "partial", "missed")


def summed(habit: dict[str, Any]) -> bool:
    return habit["kind"] == "check" or habit["aggregate"] == "sum"


def blank_is_unknown(habit: dict[str, Any]) -> bool:
    """A day with no food logged isn't a day with 0 kcal eaten: it's no data, not a met limit."""
    return (habit.get("derive") or {}).get("type") == "food"


@dataclass
class Evaluation:
    habit: dict[str, Any]
    today: date
    start: date
    day_values: dict[str, float]
    periods: list[dict[str, Any]] = field(default_factory=list)  # chronological, start..today
    away: dict[str, str] = field(default_factory=dict)  # date -> what the break was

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
    ev.away = away_days(store, habit, start, today)
    period = habit["period"]
    buckets: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for d, v in sorted(dv.items()):
        buckets[D.period_start(date.fromisoformat(d), period, ws).isoformat()].append((d, v))
    for s, e in D.periods(start, today, period, ws):
        ev.periods.append(_period(habit, buckets.get(s.isoformat(), []), s, e, today, start, ev.away))
    return ev


def away_days(store: Store, habit: dict[str, Any], first: date, last: date) -> dict[str, str]:
    """{date: 'vacation (Lisbon)'} for the days between first and last that a break covers."""
    out: dict[str, str] = {}
    fs, ls = first.isoformat(), last.isoformat()
    for b in store.breaks(habit["id"]):
        if b["last_day"] < fs or b["first_day"] > ls:
            continue
        a = max(date.fromisoformat(b["first_day"]), first)
        z = min(date.fromisoformat(b["last_day"]), last)
        word = b["kind"] + (f" ({b['label']})" if b["label"] else "")
        for d in D.days(a, z):
            out.setdefault(d.isoformat(), word)
    return out


def _period(habit: dict[str, Any], vals: list[tuple[str, float]], s: date, e: date, today: date, start: date,
            away: dict[str, str] | None = None) -> dict[str, Any]:
    """One period's value, state and margin; `vals` = its days' values, in date order."""
    away = away or {}
    daily = habit["period"] == "day"
    # a week or month partly on a break: an "at least" target shrinks to the days you were around
    n_days = (e - s).days + 1
    n_away = sum(1 for d in D.days(s, e) if d.isoformat() in away)
    if not daily and n_away and habit["goal"] == "at_least" and habit["target"] is not None:
        f = (n_days - n_away) / n_days
        t = habit["target"] * f
        if habit["kind"] in ("check", "count"):
            t = float(-(-t // 1))  # whole days / counts, rounded up
        habit = {**habit, "target": t, "partial": habit["partial"] * f if habit.get("partial") is not None else None}
    ss, es = s.isoformat(), e.isoformat()
    has = bool(vals)
    agg = habit["aggregate"]
    value: float | None
    if not has:
        value = 0.0 if summed(habit) and not blank_is_unknown(habit) else None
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
    if daily and not D.scheduled(s, habit["days"]):
        state = "rest"
    elif n_away == n_days and not (has and goal != "none" and target is not None
                                   and _settled_met(habit, vals, value)):
        state = "away"
    elif goal == "none" or target is None:
        logged = has and (not summed(habit) or (value or 0) > 0)
        state = "met" if logged else ("pending" if current else "missed")
    elif value is None:
        state = "pending" if current else "none"
    elif goal == "between":
        x = on_axis(habit, value)
        lo, hi = target, _hi_on_axis(habit)
        margin = 0.0 if lo - EPS <= x <= hi + EPS else (x - lo if x < lo else x - hi)
        verdict = "met" if margin == 0 else "missed"
        if open_:  # a total can still grow into the range, but once over it can't come back
            state = "missed" if summed(habit) and x > hi + EPS else "pending"
        else:
            state = verdict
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


def _hi_on_axis(habit: dict[str, Any]) -> float:
    """A range's high end on the value axis (times: minutes after the low end, going forward)."""
    if habit["kind"] == "time":
        return habit["target"] + (habit["target_hi"] - habit["target"]) % DAY_MIN
    return habit["target_hi"]


def _settled_met(habit: dict[str, Any], vals: list[tuple[str, float]], value: float | None) -> bool:
    """Met even though it was a break (you still did it): counts, like any met period."""
    if value is None:
        return False
    x = on_axis(habit, value)
    if habit["goal"] == "between":
        return habit["target"] - EPS <= x <= _hi_on_axis(habit) + EPS
    if is_avoid(habit):
        return False  # nothing to celebrate: a clean day on holiday is just away
    return judge(habit, x) == "met"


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
    if p["state"] == "away":
        return f"away {when}"
    if habit["goal"] == "none" or t is None:
        return f"{fmt_value(habit, v)} {when}" if v is not None and (v or not summed(habit)) else f"nothing yet {when}"
    if is_avoid(habit):
        return f"slipped {when}" if v else (f"clean {when}" if p["state"] != "pending" else f"clean so far {when}")
    if habit["goal"] == "between":
        lo, hi = fmt_value(habit, t, unit=habit["kind"] == "time"), fmt_value(habit, habit["target_hi"])
        shown = fmt_value(habit, v) if v is not None and (v or not summed(habit)) else "nothing yet"
        return f"{shown} (aim {lo}-{hi}) {when}"
    if habit["kind"] == "check":
        if habit["period"] == "day":
            return f"done {when}" if v else f"not done {when}"
        return f"{int(v or 0)} of {int(t)} {when}" if habit["goal"] == "at_least" else f"{int(v or 0)} (limit {int(t)}) {when}"
    if habit["kind"] == "time":
        return f"{fmt_value(habit, v)} {when}" if v is not None else f"not logged {when}"
    shown = fmt_value(habit, v, unit=False) if v is not None else ("nothing yet" if summed(habit) else "no rating")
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
    entries = store.q("SELECT id, date, value, note, source, tags, auto, created_at FROM entries WHERE habit_id = ? AND date = ? ORDER BY id",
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
        "entries": [decode_entry(e) for e in entries],
        "away": ev.away.get(ds),
        "since_slip": since_slip(ev) if is_avoid(habit) else None,
    }


def since_slip(ev: Evaluation) -> int:
    """Avoid habits: whole days since the last slip (or since the habit started)."""
    slips = [d for d, v in ev.day_values.items() if v]
    last = date.fromisoformat(max(slips)) if slips else ev.start - timedelta(days=1)
    return (ev.today - last).days


def how_well(habit: dict[str, Any], p: dict[str, Any] | None) -> str:
    """By how much: "20m early", "within 30 min, 15m late", "under maintenance, 300 kcal over",
    "500 kcal under so far" while the day (or week) is still open."""
    if not p or p.get("margin") is None or p["state"] in ("rest", "before", "none", "away"):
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
                         "margin": p.get("margin"), "away": ev.away.get(ds)})
    roll = ev.rolling()
    idx = [i for i, p in enumerate(ev.periods) if p["end"] >= fs and p["start"] <= ts]
    periods = [{**ev.periods[i], "rolling": roll[i],
                "x": on_axis(habit, ev.periods[i]["value"]) if ev.periods[i]["value"] is not None else None} for i in idx]
    in_range = [v for d, v in ev.day_values.items() if fs <= d <= ts]
    elapsed_from = max(date_from, ev.start)
    n_days = (date_to - elapsed_from).days + 1 if elapsed_from <= date_to else 0
    averaged_over = len(in_range) if blank_is_unknown(habit) else n_days  # unlogged days aren't 0 kcal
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
        "hi_x": _hi_on_axis(habit) if habit["goal"] == "between" and habit.get("target_hi") is not None else None,
        "trend": trend(habit, ev),
        "breaks": [b for b in store.breaks(habit["id"]) if b["last_day"] >= fs and b["first_day"] <= ts],
        "since_slip": since_slip(ev) if is_avoid(habit) else None,
        "streak": {"current": cur, "best": best, "unit": D.period_noun(habit["period"])},
        "consistency": ev.consistency(fs, ts),
        "current": card(store, habit, ev),
        "stats": {
            "total": total,
            "per_day": (total / averaged_over if averaged_over else None) if total is not None else (combine({**habit, "aggregate": "avg"}, in_range) if in_range else None),
            "margin": ev.margin(fs, ts) if habit["goal"] != "between" else None,
            "margin_words": margin_words(habit, ev.margin(fs, ts)) if habit["goal"] != "between" else "",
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
    due = [c for c in cards if c["due"] and c["habit"]["period"] == "day" and c["period"] and c["period"]["state"] != "away"]
    done = sum(c["period"]["state"] == "met" for c in due)
    partly = sum(c["period"]["state"] == "partial" for c in due)
    return {"date": on.isoformat(), "today": today.isoformat(), "habits": cards, "due": len(due), "done": done, "partial": partly}


# -- trend of a measure (weight) -------------------------------------------------------------------
TREND_DAYS = 56


def trend(habit: dict[str, Any], ev: Evaluation) -> dict[str, Any] | None:
    """A straight line fitted to a measure's last 8 weeks (weight, resting heart rate): how fast it's
    moving, and when it would reach the target at that rate. None for totals and too little data."""
    if summed(habit) or habit["kind"] in ("time", "check"):
        return None
    first = ev.today - timedelta(days=TREND_DAYS - 1)
    pts = [((date.fromisoformat(d) - first).days, v) for d, v in sorted(ev.day_values.items()) if d >= first.isoformat()]
    if len(pts) < 4 or pts[-1][0] - pts[0][0] < 14:
        return None
    n = len(pts)
    mx = sum(x for x, _ in pts) / n
    my = sum(y for _, y in pts) / n
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    slope = sum((x - mx) * (y - my) for x, y in pts) / sxx
    at = lambda x: my + slope * (x - mx)  # noqa: E731
    x0, x1 = pts[0][0], (ev.today - first).days
    per_week = slope * 7
    if abs(per_week) < max(1e-9, 0.002 * abs(my)):
        words = "steady"
    else:
        words = f"{'rising' if per_week > 0 else 'falling'} {fmt_value(habit, abs(per_week))} a week"
    projected = None
    t = habit.get("target")
    now_v = at(x1)
    if t is not None and habit["goal"] in ("at_least", "at_most") and slope:
        need = t - now_v
        if (habit["goal"] == "at_most" and need < 0 and slope < 0) or (habit["goal"] == "at_least" and need > 0 and slope > 0):
            days = need / slope
            if 0 < days <= 730:
                projected = (ev.today + timedelta(days=round(days))).isoformat()
                words += f"; at this rate {fmt_value(habit, t)} around {date.fromisoformat(projected).strftime('%d %b %Y').lstrip('0')}"
        elif (habit["goal"] == "at_most" and need >= 0) or (habit["goal"] == "at_least" and need <= 0):
            words += "; at the target"
        else:
            words += "; moving away from the target"
    return {"from": (first + timedelta(days=x0)).isoformat(), "to": ev.today.isoformat(), "start_value": at(x0), "end_value": now_v,
            "per_week": per_week, "words": words, "projected": projected, "points": n}


# -- insights: patterns between habits ---------------------------------------------------------------
MIN_DAYS = 8
MIN_STRENGTH = 0.6  # standardised difference; many pairs are compared, so small ones are mostly noise


def insights(store: Store, date_from: date, date_to: date, *, today: date | None = None, limit: int = 10) -> dict[str, Any]:
    """Patterns across daily habits (and entry tags): how one habit's days differ when another was met.
    Compares averages (or how often a target was met) on days with and without each factor, the same
    day and the next day. Patterns, not causes: only differences big enough to notice, with enough
    days on both sides, are kept."""
    today = today or date.today()
    ws = store.week_start()
    date_to = min(date_to, today)
    fs, ts = date_from.isoformat(), date_to.isoformat()
    habits = [h for h in store.habits() if h["period"] == "day"]
    evs = {h["id"]: evaluate(store, h, today=today, week_start=ws) for h in habits}
    factors: list[tuple[str, dict[str, bool], dict[str, Any]]] = []  # (words, {date: yes/no}, info)
    outcomes: list[tuple[dict[str, Any], dict[str, float], str]] = []  # (habit, {date: number}, 'mean' | 'rate')
    for h in habits:
        ev = evs[h["id"]]
        states = {p["start"]: p["state"] for p in ev.periods if fs <= p["start"] <= ts}
        if h["goal"] != "none" and h["target"] is not None:
            f = {d: st == "met" for d, st in states.items() if st in DECIDED}
            if is_avoid(h):
                words = f"On days you avoided {h['name']}"
            elif h["kind"] == "check":
                words = f"On days you did {h['name']}"
            else:
                words = f"On days you met your {h['name']} target"
            factors.append((words, f, {"type": "habit", "id": h["id"], "name": h["name"]}))
        if h["kind"] in ("check",) or (is_avoid(h)):
            if h["goal"] != "none" and h["target"] is not None:
                outcomes.append((h, {d: 1.0 if st == "met" else 0.0 for d, st in states.items() if st in DECIDED}, "rate"))
        else:
            vals = {d: on_axis(h, v) for d, v in ev.day_values.items() if fs <= d <= ts and states.get(d) not in ("away", "rest")}
            if len(vals) >= 2 * MIN_DAYS:
                outcomes.append((h, vals, "mean"))
    # tags: days with a tagged entry vs other days with something logged
    tagged: dict[str, set[str]] = defaultdict(set)
    logged_days = set()
    for r in store.q("SELECT date, tags FROM entries WHERE date BETWEEN ? AND ?", (fs, ts)):
        logged_days.add(r["date"])
        for t in decode_entry({"tags": r["tags"]})["tags"]:
            tagged[t].add(r["date"])
    for t, days in tagged.items():
        if len(days) >= MIN_DAYS:
            factors.append((f"On days tagged '{t}'", {d: d in days for d in logged_days}, {"type": "tag", "name": t}))
    found = []
    for fwords, f, finfo in factors:
        for h, vals, how in outcomes:
            if finfo.get("type") == "habit" and finfo["id"] == h["id"]:
                continue
            best = None
            for lag in (0, 1):
                yes, no = [], []
                for d, flag in f.items():
                    od = (date.fromisoformat(d) + timedelta(days=lag)).isoformat() if lag else d
                    if od in vals:
                        (yes if flag else no).append(vals[od])
                if len(yes) < MIN_DAYS or len(no) < MIN_DAYS:
                    continue
                m1, m0 = sum(yes) / len(yes), sum(no) / len(no)
                if how == "rate":
                    pooled = (sum(yes) + sum(no)) / (len(yes) + len(no))
                    spread = (pooled * (1 - pooled)) ** 0.5
                    if abs(m1 - m0) < 0.25:
                        continue
                else:
                    var = (sum((v - m1) ** 2 for v in yes) + sum((v - m0) ** 2 for v in no)) / max(1, len(yes) + len(no) - 2)
                    spread = var ** 0.5
                if not spread:  # no variation at all on either side: any difference is as clear as it gets
                    if abs(m1 - m0) < EPS:
                        continue
                    spread = abs(m1 - m0) / 9.99
                strength = (m1 - m0) / spread
                if abs(strength) < MIN_STRENGTH:
                    continue
                if best is None or abs(strength) > abs(best["strength"]):
                    best = {"lag": lag, "yes": m1, "no": m0, "n_yes": len(yes), "n_no": len(no), "strength": round(strength, 2)}
            if not best:
                continue
            when = " the next day" if best["lag"] else ""
            if how == "rate":
                words = (f"{fwords}, you met {h['name']}{when} {round(best['yes'] * 100)}% of the time, "
                         f"against {round(best['no'] * 100)}% on other days.")
            else:
                yes_w, no_w = (fmt_value(h, v % DAY_MIN if h["kind"] == "time" else round(v, 1)) for v in (best["yes"], best["no"]))
                words = f"{fwords}, {h['name']}{when} averaged {yes_w}, against {no_w} on other days."
            found.append({**best, "factor": finfo, "outcome": {"id": h["id"], "name": h["name"], "color": h["color"]},
                          "how": how, "words": words})
    found.sort(key=lambda x: -abs(x["strength"]))
    return {"range": {"from": fs, "to": ts}, "insights": found[:limit], "factors": len(factors), "outcomes": len(outcomes)}


# -- the end-of-week review: days nothing was logged -----------------------------------------------------
REVIEW_GRACE = 3  # days into the next week that last week's review still shows


def review_week(today: date, week_start: int) -> date | None:
    """The week whose review is due today: this week on its last day, last week for the first few
    days of the next. None the rest of the week."""
    ws = D.period_start(today, "week", week_start)
    if today == ws + timedelta(days=6):
        return ws
    if (today - ws).days < REVIEW_GRACE:
        return ws - timedelta(days=7)
    return None


def gaps(store: Store, week_first: date, *, today: date | None = None) -> list[dict[str, Any]]:
    """Due days in a week with nothing logged (before today), per habit; weekly habits with nothing
    logged all week once the week is over or on its last day. Avoid habits (nothing logged = clean),
    worked-out habits (they follow their sources) and days on a break are left out."""
    today = today or date.today()
    last = week_first + timedelta(days=6)
    out = []
    for h in store.habits():
        if is_avoid(h) or (h.get("derive") or {}).get("type") == "sleep" or h["period"] == "month":
            continue
        start = date.fromisoformat(h["start_date"])
        logged = {r["date"] for r in store.q("SELECT DISTINCT date FROM entries WHERE habit_id = ? AND date BETWEEN ? AND ?",
                                              (h["id"], week_first.isoformat(), last.isoformat()))}
        away = away_days(store, h, week_first, last)
        if h["period"] == "day":
            days = [d.isoformat() for d in D.days(max(week_first, start), min(last, today - timedelta(days=1)))
                    if D.scheduled(d, h["days"]) and d.isoformat() not in logged and d.isoformat() not in away]
            if days:
                out.append({"habit": public(h), "days": days, "week": False})
        elif not logged and today >= last and start <= last and len(away) < 7:
            out.append({"habit": public(h), "days": [], "week": True})
    return out


def review(store: Store, *, today: date | None = None, week: date | None = None) -> dict[str, Any]:
    """What the Today page and `momentum gaps` show: the week under review and its gaps."""
    today = today or date.today()
    ws_n = store.week_start()
    due_week = review_week(today, ws_n)
    first = week or due_week or D.period_start(today, "week", ws_n)
    dismissed = store.settings().get("review_dismissed") == first.isoformat()
    g = gaps(store, first, today=today)
    return {"week_start": first.isoformat(), "week_end": (first + timedelta(days=6)).isoformat(),
            "label": D.period_label(first, "week"), "due": due_week == first and bool(g) and not dismissed,
            "dismissed": dismissed, "gaps": g, "missing_days": sum(len(x["days"]) or 1 for x in g)}
