from __future__ import annotations

import sqlite3
from datetime import timedelta

import pytest

from momentum import analytics, cli
from momentum import habits as H
from momentum.store import Store
from momentum.templates import template

from .conftest import TODAY, make


@pytest.mark.parametrize("text,minutes", [("23:30", 1410), ("2330", 1410), ("11:30pm", 1410), ("11pm", 1380),
                                          ("12:45am", 45), ("0:45", 45), ("00:00", 0), ("12am", 0), ("12pm", 720),
                                          ("24:00", 0), ("7", 420), ("7.15", 435)])
def test_parse_clock(text, minutes):
    assert H.parse_clock(text) == minutes


@pytest.mark.parametrize("text", ["25:00", "13pm", "noonish", "12:60"])
def test_parse_clock_refuses(text):
    with pytest.raises(H.HabitError):
        H.parse_clock(text)


def test_times_wrap_around_the_target():
    bed = {"kind": "time", "target": 0.0}
    assert H.rel_minutes(1420, 0) == -20 and H.rel_minutes(45, 0) == 45
    assert H.on_axis(bed, 1420) == -20 and H.on_axis(bed, 45) == 45
    wake = {"kind": "time", "target": 420.0}
    assert H.on_axis(wake, 390) == 390 and H.on_axis(wake, 1430) == -10  # 23:50 is "early" for 07:00


def test_bedtime_states_and_margins(store):
    bed = make(store, **template("bedtime"), start=TODAY - timedelta(days=4))
    assert H.describe_target(bed) == "by 00:00 every day (within 30 min: by 00:30)"
    for days_ago, t in ((4, "23:40"), (3, "00:20"), (2, "01:15")):
        H.log(store, bed, t, day=TODAY - timedelta(days=days_ago), today=TODAY)
    ev = analytics.evaluate(store, bed, today=TODAY)
    states = [p["state"] for p in ev.periods]
    assert states == ["met", "partial", "missed", "none", "pending"]  # a night not logged: no data
    assert [p["margin"] for p in ev.periods[:3]] == [20, -20, -75]
    assert H.margin_words(bed, 20) == "20m early" and H.margin_words(bed, -75) == "1h 15m late"
    c = ev.consistency()
    assert c == {"pct": 50.0, "met": 1, "partial": 1, "missed": 1}
    # logging tonight settles today straight away (one bedtime a day; logging again replaces it)
    H.log(store, bed, "23:50", today=TODAY)
    r = H.log(store, bed, "23:55", today=TODAY)
    assert r["day_value"] == 1435 and r["removed"] == 1
    card = analytics.card(store, bed, analytics.evaluate(store, bed, today=TODAY))
    assert card["period"]["state"] == "met" and card["how_well"] == "5m early"
    assert card["progress_words"] == "23:55 today"


def test_bedtime_not_logged_is_no_data(store):
    # a bedtime keeps the latest, so a night not logged has no data: neither met nor missed
    bed = make(store, **template("bedtime"), start=TODAY - timedelta(days=1))
    ev = analytics.evaluate(store, bed, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["none", "pending"]


def test_calories_three_tiers(store):
    cal = make(store, **template("calories"), start=TODAY - timedelta(days=3))
    for days_ago, kcal in ((3, 1850), (2, 2300), (1, 2700)):
        H.log(store, cal, kcal, day=TODAY - timedelta(days=days_ago), today=TODAY)
    H.log(store, cal, 1200, today=TODAY)
    ev = analytics.evaluate(store, cal, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "partial", "missed", "pending"]
    cards = [analytics.how_well(cal, p) for p in ev.periods]
    assert cards == ["150 kcal under", "under maintenance, 300 kcal over", "700 kcal over", "800 kcal under so far"]
    H.log(store, cal, 1000, today=TODAY)  # 2,200: over the target already, so partly met at best, at once
    ev = analytics.evaluate(store, cal, today=TODAY)
    assert ev.periods[-1]["state"] == "partial"
    assert ev.streaks() == (0, 1)  # partly met neither extends nor breaks, the miss on day 1 does


def test_at_least_partial(store):
    pro = make(store, **template("protein"), start=TODAY - timedelta(days=2))
    H.log(store, pro, 130, day=TODAY - timedelta(days=2), today=TODAY)
    H.log(store, pro, 100, day=TODAY - timedelta(days=1), today=TODAY)
    ev = analytics.evaluate(store, pro, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["partial", "missed", "pending"]
    assert H.margin_words(pro, -20) == "20 g short"


def test_partial_must_be_looser(store):
    with pytest.raises(H.HabitError, match="above"):
        make(store, name="Cal", kind="amount", unit="kcal", goal="at_most", target=2000, partial=1800)
    with pytest.raises(H.HabitError, match="later"):
        make(store, name="Bed", kind="time", goal="at_most", target=0, partial=1410)
    h = make(store, name="Read", kind="amount", unit="pages", target=20, partial=10, partial_label="  some  ")
    assert h["partial"] == 10 and h["partial_label"] == "some"
    h = H.update_habit(store, h["id"], {"goal": "none"})
    assert h["partial"] is None and h["partial_label"] == ""


def test_cli_bedtime_and_calories(tmp_path, capsys):
    db = str(tmp_path / "c.sqlite3")
    assert cli.main(["--db", db, "add-habit", "Bedtime", "--template", "bedtime"]) == 0
    assert cli.main(["--db", db, "add-habit", "Calories", "--kind", "amount", "--unit", "kcal", "--at-most", "2000",
                     "--partial", "2500", "--partial-label", "under maintenance"]) == 0
    out = capsys.readouterr().out
    assert "by 00:00 every day (within 30 min: by 00:30)" in out
    assert "at most 2,000 kcal a day (under maintenance: at most 2,500 kcal)" in out
    assert cli.main(["--db", db, "log", "bedtime=11:40pm", "--date", "yesterday"]) == 0
    assert "Logged Bedtime: 23:40 on yesterday" in capsys.readouterr().out
    assert cli.main(["--db", db, "log", "bedtime=00:20"]) == 0
    out = capsys.readouterr().out
    assert "(partly met: within 30 min, 20m late)" in out
    assert cli.main(["--db", db, "log", "calories=1500"]) == 0
    assert "500 kcal under so far" in capsys.readouterr().out
    assert cli.main(["--db", db, "edit-habit", "bedtime", "--target", "23:30", "--partial", "00:00"]) == 0
    assert "by 23:30 every day (within 30 min: by 00:00)" in capsys.readouterr().out


def test_old_database_gets_new_columns(tmp_path):
    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE habits (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, kind TEXT NOT NULL,"
               " unit TEXT NOT NULL DEFAULT '', aggregate TEXT NOT NULL DEFAULT 'sum', goal TEXT NOT NULL DEFAULT 'at_least',"
               " target REAL, period TEXT NOT NULL DEFAULT 'day', days INTEGER NOT NULL DEFAULT 127, scale_max INTEGER NOT NULL"
               " DEFAULT 10, category TEXT NOT NULL DEFAULT '', color INTEGER NOT NULL DEFAULT 0, aliases TEXT NOT NULL DEFAULT"
               " '[]', description TEXT NOT NULL DEFAULT '', sort INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0,"
               " demo INTEGER NOT NULL DEFAULT 0, start_date TEXT NOT NULL, created_at TEXT NOT NULL)")
    db.execute("INSERT INTO habits(name, kind, target, start_date, created_at) VALUES ('Water', 'count', 8, '2026-12-01', 'x')")
    db.commit()
    db.close()
    s = Store(path)
    h = s.habits()[0]
    assert h["partial"] is None and h["partial_label"] == ""
    s.close()


def test_sleep_and_bedtime_templates_coexist(store):
    make(store, **template("sleep"))
    bed = make(store, **template("bedtime"))
    assert H.find_habit(store, "went to bed")["id"] == bed["id"]


@pytest.mark.parametrize("v,text", [(1986.39, "1,986"), (152.44, "152.4"), (72.45, "72.45"), (5.0, "5")])
def test_fmt_number_rounds_big_values(v, text):
    assert H.fmt_number(v) == text


def test_margin_words_round():
    cal = {"kind": "amount", "unit": "kcal", "goal": "at_most", "target": 2000}
    assert H.margin_words(cal, 3.83) == "3.8 kcal under" and H.margin_words(cal, -152.6) == "153 kcal over"
    assert H.margin_words(cal, 0.02) == "right on target"
