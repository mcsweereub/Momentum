from __future__ import annotations

from datetime import date, timedelta

import pytest

from momentum import analytics
from momentum import dates as D
from momentum import habits as H

from .conftest import TODAY, make


# -- dates ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text,expected",
    [
        (None, TODAY),
        ("today", TODAY),
        ("yesterday", TODAY - timedelta(days=1)),
        ("last night", TODAY - timedelta(days=1)),
        ("3 days ago", TODAY - timedelta(days=3)),
        ("-2", TODAY - timedelta(days=2)),
        ("thursday", TODAY),  # today is a Thursday
        ("last thursday", TODAY - timedelta(days=7)),
        ("monday", date(2026, 11, 30)),
        ("mon", date(2026, 11, 30)),
        ("2026-11-02", date(2026, 11, 2)),
        ("1/12", date(2026, 12, 1)),
        ("28/12", date(2025, 12, 28)),  # day/month in the future -> last year
        ("01/11/2026", date(2026, 11, 1)),
    ],
)
def test_parse_day(text, expected):
    assert D.parse_day(text, TODAY) == expected


@pytest.mark.parametrize("text", ["tomorrow", "2026-12-25", "banana", "32/1"])
def test_parse_day_refuses(text):
    with pytest.raises(D.DateError):
        D.parse_day(text, TODAY)


def test_periods_and_week_start():
    assert D.period_start(TODAY, "week", 0) == date(2026, 11, 30)
    assert D.period_start(TODAY, "week", 6) == date(2026, 11, 29)
    assert D.period_end(date(2026, 2, 1), "month") == date(2026, 2, 28)
    assert D.parse_days_mask("weekdays") == 0b0011111
    assert D.parse_days_mask("mon, wed,fri") == 0b10101


# -- values ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,minutes", [("90", 90), ("90m", 90), ("1h30", 90), ("1h 30m", 90), ("1.5h", 90),
                                          ("1:30", 90), ("2 hours", 120), ("45 mins", 45), ("7h", 420)])
def test_parse_duration(text, minutes):
    assert H.parse_duration(text) == minutes


def test_parse_value_units_and_thousands(store):
    steps = make(store, name="Steps", kind="count", unit="steps", target=10000)
    run = make(store, name="Run", kind="amount", unit="km", target=5)
    assert H.parse_value(steps, "10,000 steps") == 10000
    assert H.parse_value(run, "5.2km") == 5.2
    assert H.parse_value(run, "5,5") == 5.5
    with pytest.raises(H.HabitError):
        H.parse_value(run, "five")
    with pytest.raises(H.HabitError):
        H.parse_value(run, None)  # an amount needs a value


# -- habits ---------------------------------------------------------------------------------------
def test_clean_habit_rules(store):
    with pytest.raises(H.HabitError):
        make(store, name="Read", kind="amount", unit="pages")  # no target
    h = make(store, name="Gym", kind="check", target=3, period="week")
    assert h["target"] == 3 and h["aggregate"] == "sum"
    with pytest.raises(H.HabitError):
        make(store, name="Floss", kind="check", target=9, period="week")
    mood = make(store, name="Mood", kind="scale", goal="none")
    assert mood["aggregate"] == "avg" and mood["target"] is None
    with pytest.raises(H.HabitError):
        make(store, name="gym")  # names are unique, case-insensitively
    with pytest.raises(H.HabitError):
        make(store, name="Workout", aliases=["GYM"])  # an alias can't take another habit's name


def test_find_habit(store):
    make(store, name="Water", kind="count", unit="glasses", target=8, aliases=["hydration"])
    make(store, name="Running", kind="amount", unit="km", target=15, period="week", aliases=["run", "jog"])
    make(store, name="Reading", kind="amount", unit="pages", target=20)
    make(store, name="Morning walk", kind="check")
    make(store, name="Evening walk", kind="check")
    assert H.find_habit(store, "water")["name"] == "Water"
    assert H.find_habit(store, "Waters")["name"] == "Water"
    assert H.find_habit(store, "glasses of water")["name"] == "Water"
    assert H.find_habit(store, "jog")["name"] == "Running"
    assert H.find_habit(store, "runn")["name"] == "Running"
    with pytest.raises(H.Ambiguous) as e:
        H.find_habit(store, "walk")
    with pytest.raises(H.NotFound) as e:
        H.find_habit(store, "piano")
    assert "Water" in e.value.names
    assert H.find_habit(store, "evening walk")["name"] == "Evening walk"


def test_log_add_set_and_check_once(store):
    water = make(store, name="Water", kind="count", unit="glasses", target=8)
    H.log(store, water, 3, today=TODAY)
    r = H.log(store, water, "2", today=TODAY)
    assert r["day_value"] == 5
    r = H.log(store, water, 6, mode="set", today=TODAY)
    assert r["day_value"] == 6 and r["removed"] == 2
    r = H.log(store, water, 0, mode="set", today=TODAY)
    assert r["day_value"] is None and r["entry"] is None
    gym = make(store, name="Gym", kind="check")
    a = H.log(store, gym, today=TODAY)
    b = H.log(store, gym, today=TODAY, note="legs")
    assert a["created"] and not b["created"] and b["entry"]["note"] == "legs"
    with pytest.raises(H.HabitError):
        H.log(store, water, 2, day="tomorrow", today=TODAY)
    with pytest.raises(H.HabitError):
        H.log(store, water, 1.5, today=TODAY)  # counts are whole numbers


def test_aggregates(store):
    weight = make(store, name="Weight", kind="amount", unit="kg", aggregate="last", goal="none")
    H.log(store, weight, 80.2, today=TODAY)
    H.log(store, weight, 79.9, today=TODAY)
    mood = make(store, name="Mood", kind="scale", goal="none")
    H.log(store, mood, 6, today=TODAY)
    r = H.log(store, mood, 8, today=TODAY)
    assert H.day_value(store, weight, TODAY.isoformat()) == 79.9
    assert r["day_value"] == 7
    with pytest.raises(H.HabitError):
        H.log(store, mood, 11, today=TODAY)


# -- analytics ------------------------------------------------------------------------------------
def _log_days(store, habit, offsets, value=1):
    for o in offsets:
        H.log(store, habit, value, day=TODAY - timedelta(days=o), today=TODAY)


def test_daily_streaks_and_pending_today(store):
    h = make(store, name="Floss", kind="check", start=TODAY - timedelta(days=9))
    _log_days(store, h, [1, 2, 3, 5, 6])  # missed 4 days ago; today not done yet
    ev = analytics.evaluate(store, h, today=TODAY)
    assert ev.periods[-1]["state"] == "pending"
    assert ev.streaks() == (3, 3)
    H.log(store, h, day=TODAY, today=TODAY)
    ev = analytics.evaluate(store, h, today=TODAY)
    assert ev.streaks() == (4, 4)
    c = ev.consistency()
    assert c["met"] == 6 and c["missed"] == 4  # days 9,8,7,4 missed


def test_rest_days_do_not_break_streaks(store):
    # weekdays only; TODAY is Thursday 3 Dec. Log Mon-Wed and the previous Thu+Fri.
    h = make(store, name="Journal", kind="check", days=0b0011111, start=date(2026, 11, 26))
    for d in (date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 1), date(2026, 12, 2)):
        H.log(store, h, day=d, today=TODAY)
    ev = analytics.evaluate(store, h, today=TODAY)
    states = {p["start"]: p["state"] for p in ev.periods}
    assert states["2026-11-28"] == "rest" and states["2026-11-29"] == "rest"
    assert ev.streaks()[0] == 5


def test_weekly_target_and_partial_first_week(store):
    # started on Wednesday 18 Nov: that first week only counts if met
    h = make(store, name="Gym", kind="check", target=3, period="week", start=date(2026, 11, 18))
    for d in (date(2026, 11, 19), date(2026, 11, 23), date(2026, 11, 25), date(2026, 11, 27), date(2026, 12, 1)):
        H.log(store, h, day=d, today=TODAY)
    ev = analytics.evaluate(store, h, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["before", "met", "pending"]
    assert ev.periods[1]["value"] == 3
    assert analytics.progress_words(h, ev.periods[-1]) == "1 of 3 this week"


def test_at_most(store):
    h = make(store, name="Coffee", kind="count", unit="cups", goal="at_most", target=2, start=TODAY - timedelta(days=3))
    _log_days(store, h, [3], 1)
    _log_days(store, h, [2], 4)
    # day 1: nothing logged = 0 cups = met
    ev = analytics.evaluate(store, h, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "missed", "met", "pending"]
    H.log(store, h, 3, today=TODAY)
    ev = analytics.evaluate(store, h, today=TODAY)
    assert ev.periods[-1]["state"] == "missed"  # already over today: can't recover


def test_averaged_habit_without_data_is_neither(store):
    h = make(store, name="Mood", kind="scale", target=6, start=TODAY - timedelta(days=3))
    _log_days(store, h, [3], 7)
    _log_days(store, h, [1], 4)
    ev = analytics.evaluate(store, h, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "none", "missed", "pending"]


def test_goal_none_counts_logging(store):
    h = make(store, name="Weight", kind="amount", unit="kg", aggregate="last", goal="none", period="week",
             start=date(2026, 11, 16))
    H.log(store, h, 80, day=date(2026, 11, 17), today=TODAY)
    ev = analytics.evaluate(store, h, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "missed", "pending"]


def test_backfill_moves_start(store):
    h = make(store, name="Read", kind="amount", unit="pages", target=10)
    H.log(store, h, 12, day=TODAY - timedelta(days=5), today=TODAY)
    ev = analytics.evaluate(store, h, today=TODAY)
    assert ev.start == TODAY - timedelta(days=5)
    assert ev.periods[0]["state"] == "met" and ev.periods[1]["state"] == "missed"


def test_habit_stats_and_progress(store):
    h = make(store, name="Water", kind="count", unit="glasses", target=8, start=TODAY - timedelta(days=13))
    for o in range(14):
        H.log(store, h, 8 if o % 2 else 5, day=TODAY - timedelta(days=o), today=TODAY)
    s = analytics.habit_stats(store, h, TODAY - timedelta(days=6), TODAY, today=TODAY)
    assert len(s["days"]) == 7 and s["stats"]["total"] == 8 * 3 + 5 * 4
    assert s["consistency"] == {"pct": 50.0, "met": 3, "partial": 0, "missed": 3}
    p = analytics.progress(store, TODAY - timedelta(days=13), TODAY, today=TODAY)
    assert p["consistency"]["met"] == 7 and p["consistency"]["missed"] == 6
    assert p["days"][TODAY.isoformat()]["due"] == 1
