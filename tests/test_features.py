from __future__ import annotations

from datetime import timedelta

import pytest

from momentum import analytics, cli, quick, transfer
from momentum import habits as H
from momentum.templates import template

from .conftest import TODAY, make


def ago(n: int):
    return TODAY - timedelta(days=n)


# -- ranges --------------------------------------------------------------------------------------
def test_between_range(store):
    sl = make(store, **template("sleep_range"), start=ago(3))
    assert H.describe_target(sl) == "between 7h and 9h a day"
    for n, v in ((3, "8h"), (2, "6h30"), (1, "9h45")):
        H.log(store, sl, v, day=ago(n), today=TODAY)
    ev = analytics.evaluate(store, sl, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "missed", "missed", "pending"]
    assert [H.margin_words(sl, p["margin"]) for p in ev.periods[:3]] == ["in range", "30m short", "45m over"]
    with pytest.raises(H.HabitError, match="above the low end"):
        make(store, name="Bad", kind="duration", goal="between", target=500, target_hi=400)


def test_between_time_wraps_midnight(store):
    bed = make(store, name="Bed window", kind="time", goal="between", target=1380, target_hi=30, start=ago(2))
    H.log(store, bed, "00:15", day=ago(2), today=TODAY)
    H.log(store, bed, "22:30", day=ago(1), today=TODAY)
    ev = analytics.evaluate(store, bed, today=TODAY)
    assert [p["state"] for p in ev.periods[:2]] == ["met", "missed"]
    assert H.margin_words(bed, ev.periods[1]["margin"]) == "30m early"


# -- avoid habits & caveats ------------------------------------------------------------------------
def test_avoid_habit_counts_clean_days(store):
    sm = make(store, **template("social_media"), start=ago(5))
    assert H.is_avoid(sm) and sm["caveat"] == "up to 10 minutes to message a friend is fine"
    assert H.describe_target(sm) == "avoid it (log slips)"
    H.log(store, sm, day=ago(3), today=TODAY)  # a slip
    ev = analytics.evaluate(store, sm, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "met", "missed", "met", "met", "pending"]
    c = analytics.card(store, sm, ev)
    assert c["since_slip"] == 3 and c["progress_words"] == "clean so far today"
    assert analytics.gaps(store, ago(6), today=TODAY) == []  # nothing to ask about


# -- breaks ---------------------------------------------------------------------------------------
def test_vacation_days_are_away_and_keep_streaks(store):
    w = make(store, **template("water"), start=ago(6))
    for n in (6, 5, 1):
        H.log(store, w, 8, day=ago(n), today=TODAY)
    H.add_break(store, ago(4), ago(2), kind="vacation", label="Lisbon", today=TODAY)
    ev = analytics.evaluate(store, w, today=TODAY)
    assert [p["state"] for p in ev.periods] == ["met", "met", "away", "away", "away", "met", "pending"]
    assert ev.streaks() == (3, 3)
    assert ev.consistency()["pct"] == 100.0
    assert analytics.card(store, w, ev, ago(3))["progress_words"] == "away today"


def test_break_shrinks_a_weekly_target_and_can_be_in_the_future(store):
    ex = make(store, **template("exercise"), start=ago(30))  # 3 times a week
    # last week (Mon 23 Nov - Sun 29 Nov): away Mon-Thu, exercised once -> needs ceil(3 * 3/7) = 2
    H.log(store, ex, day="2026-11-28", today=TODAY)
    H.add_break(store, "2026-11-23", "2026-11-26", today=TODAY)
    ev = analytics.evaluate(store, ex, today=TODAY)
    wk = next(p for p in ev.periods if p["start"] == "2026-11-23")
    assert wk["state"] == "missed"
    H.log(store, ex, day="2026-11-29", today=TODAY)
    ev = analytics.evaluate(store, ex, today=TODAY)
    assert next(p for p in ev.periods if p["start"] == "2026-11-23")["state"] == "met"
    b = H.add_break(store, "next friday", "in 10 days", today=TODAY, habit_ids=[ex["id"]])
    assert b["first_day"] == "2026-12-04" and b["last_day"] == "2026-12-13"
    assert "Exercise" in H.break_words(store, b)


# -- derived sleep ----------------------------------------------------------------------------------
def test_sleep_worked_out_from_bedtime_and_wake(store):
    bed = make(store, **template("bedtime"), start=ago(5))
    wake = make(store, name="Wake up", kind="time", goal="none", start=ago(5))
    sleep = make(store, **{**template("sleep"), "derive": {"type": "sleep", "bed": bed["id"], "wake": wake["id"]}}, start=ago(5))
    H.log(store, bed, "23:40", day=ago(2), today=TODAY)
    r = H.log(store, wake, "07:10", day=ago(1), today=TODAY)
    assert r["derived"][0]["value"] == 450
    assert H.day_value(store, sleep, ago(1).isoformat()) == 450
    H.log(store, bed, "00:10", day=ago(2), today=TODAY)  # corrected bedtime -> sleep follows
    assert H.day_value(store, sleep, ago(1).isoformat()) == 420
    H.log(store, sleep, "8h", day=ago(1), mode="set", today=TODAY)  # by hand: wins
    H.log(store, wake, "06:00", day=ago(1), today=TODAY)
    assert H.day_value(store, sleep, ago(1).isoformat()) == 480
    e = store.one("SELECT id FROM entries WHERE habit_id = ? AND auto = 0", (sleep["id"],))
    H.delete_entry(store, e["id"])  # the hand-logged one gone: worked out again
    assert H.day_value(store, sleep, ago(1).isoformat()) == 350
    with pytest.raises(H.HabitError):
        make(store, name="Bad", kind="count", derive={"type": "sleep", "bed": bed["id"], "wake": wake["id"]})


def test_linking_fills_in_history(store):
    bed = make(store, **template("bedtime"), start=ago(5))
    wake = make(store, name="Wake up", kind="time", goal="none", start=ago(5))
    sleep = make(store, **template("sleep"), start=ago(5))
    H.log(store, bed, "23:00", day=ago(3), today=TODAY)
    H.log(store, wake, "07:00", day=ago(2), today=TODAY)
    H.update_habit(store, sleep["id"], {"derive": {"type": "sleep", "bed": bed["id"], "wake": wake["id"]}})
    assert H.day_value(store, sleep, ago(2).isoformat()) == 480


# -- trend -------------------------------------------------------------------------------------------
def test_weight_trend_and_projection(store):
    w = make(store, name="Weight", kind="amount", unit="kg", aggregate="last", goal="at_most", target=78, period="week",
             start=ago(50))
    for i, n in enumerate(range(49, -1, -7)):
        H.log(store, w, 82 - 0.5 * i, day=ago(n), today=TODAY)
    t = analytics.trend(w, analytics.evaluate(store, w, today=TODAY))
    assert t and round(t["per_week"], 2) == -0.5
    assert t["words"].startswith("falling 0.5 kg a week; at this rate 78 kg around")
    assert t["projected"] is not None


# -- routines -----------------------------------------------------------------------------------------
def test_routine_logs_its_habits_all_or_nothing(store):
    floss = make(store, **template("floss"))
    read = make(store, **template("read"))
    r = H.create_routine(store, {"name": "Evening routine", "aliases": ["wind down"], "items": ["floss", "reading=10"]})
    res = H.log_many(store, [{"habit": "wind down"}], source="app", today=TODAY)
    assert {x["habit"]["name"] for x in res} == {"Floss", "Reading"}
    assert H.day_value(store, read, TODAY.isoformat()) == 10
    with pytest.raises(H.HabitError, match="already used"):
        make(store, name="Evening routine")
    with pytest.raises(H.HabitError, match="nothing was logged"):
        H.log_many(store, [{"habit": "evening routine"}, {"habit": "nope"}], source="app", today=TODAY)
    H.delete_habit(store, floss["id"])
    assert [i["habit_id"] for i in store.routines()[0]["items"]] == [read["id"]]
    assert r["id"] == store.routines()[0]["id"]


# -- weekly review -------------------------------------------------------------------------------------
def test_review_lists_unlogged_due_days(store):
    w = make(store, **template("water"), start=ago(20))
    ex = make(store, **template("exercise"), start=ago(20))
    for n in (3, 1):  # this week = Mon 30 Nov .. Sun 6 Dec; TODAY is Thursday
        H.log(store, w, 8, day=ago(n), today=TODAY)
    H.add_break(store, ago(2), ago(2), habit_ids=[w["id"]], today=TODAY)
    g = analytics.gaps(store, ago(3), today=TODAY)
    assert g == []
    last = analytics.gaps(store, ago(10), today=TODAY)  # last week, all unlogged
    assert {x["habit"]["name"]: (len(x["days"]), x["week"]) for x in last} == {"Water": (7, False), "Exercise": (0, True)}
    assert analytics.review_week(TODAY, 0) is None
    assert analytics.review_week(ago(-3), 0).isoformat() == "2026-11-30"  # Sunday: this week
    assert analytics.review_week(ago(-4), 0).isoformat() == "2026-11-30"  # Monday: last week
    assert ex


def test_review_due_and_dismissed(store):
    make(store, **template("water"), start=ago(20))
    sunday = ago(-3)
    rv = analytics.review(store, today=sunday)
    assert rv["due"] and rv["missing_days"] == 6  # Mon..Sat before Sunday
    store.save_settings({"review_dismissed": rv["week_start"]})
    assert not analytics.review(store, today=sunday)["due"]


# -- tags & insights ------------------------------------------------------------------------------------
def test_tags_and_insights(store):
    ex = make(store, **template("exercise"), start=ago(40))
    ex = H.update_habit(store, ex["id"], {"period": "day", "target": 1})
    mood = make(store, **template("mood"), start=ago(40))
    for n in range(1, 41):
        did = n % 2 == 0
        if did:
            H.log(store, ex, day=ago(n), today=TODAY, tags=["Gym, morning"] if n % 4 == 0 else None)
        H.log(store, mood, 8 if did else 5, day=ago(n), today=TODAY)
    tags = store.one("SELECT tags FROM entries WHERE tags != '[]' LIMIT 1")["tags"]
    assert tags == '["gym", "morning"]'
    res = analytics.insights(store, ago(40), TODAY, today=TODAY)
    top = res["insights"][0]
    assert top["outcome"]["name"] == "Mood" and top["lag"] == 0
    assert "On days you did Exercise, Mood averaged 8/10, against 5/10 on other days." == top["words"]


# -- typed logging ---------------------------------------------------------------------------------------
def test_quick_parse(store):
    for k in ("water", "exercise", "bedtime", "meditate", "run", "steps"):
        make(store, **template(k))
    items, problems = quick.parse(store, "3 water, gym, bed 23:40 and meditated 10 min, went for a 5k run, 10,000 steps, flying")
    assert [(i["habit"], i["value"]) for i in items] == [("Water", "3"), ("Exercise", None), ("Bedtime", "23:40"),
                                                         ("Meditation", "10min"), ("Running", "5"), ("Steps", "10,000")]
    assert len(problems) == 1 and "flying" in problems[0]


# -- export / import ---------------------------------------------------------------------------------------
def test_export_import_round_trip(store, tmp_path):
    w = make(store, **template("water"), start=ago(5))
    bed = make(store, **template("bedtime"), start=ago(5))
    H.log(store, w, 3, day=ago(1), today=TODAY, note="hot day", tags=["travel"])
    H.log(store, bed, "23:40", day=ago(1), today=TODAY)
    text = transfer.export_csv(store)
    assert text.splitlines()[1:] == ["2026-12-02,Water,3,hot day,app,travel", "2026-12-02,Bedtime,23:40,,app,"]
    res = transfer.import_csv(store, text, mode="set", today=TODAY)
    assert res["logged"] == 2 and H.day_value(store, w, ago(1).isoformat()) == 3  # set: importing twice is safe
    steps = make(store, **template("steps"), start=ago(5))
    hourly = "Start,Steps\n2026-12-01 08:00:00,4000\n2026-12-01 18:00:00,3500\n01/12/2026,\n"
    res = transfer.import_csv(store, hourly, habit="steps", mode="set", today=TODAY)
    assert res["items"] == 1 and H.day_value(store, steps, "2026-12-01") == 4000  # steps keep the max
    with pytest.raises(H.HabitError, match="nothing was imported"):
        transfer.import_csv(store, "date,habit,value\n2026-12-01,nope,1\n", today=TODAY)


# -- CLI --------------------------------------------------------------------------------------------------
def test_cli_new_commands(tmp_path, capsys):
    db = str(tmp_path / "c.sqlite3")
    run = lambda *a: cli.main(["--db", db, *a])  # noqa: E731
    assert run("add-habit", "No social media", "--avoid", "--caveat", "10 min to message a friend is fine") == 0
    assert run("add-habit", "Sleep", "--kind", "duration", "--between", "7h", "9h") == 0
    assert run("add-habit", "Floss", "--template", "floss") == 0
    out = capsys.readouterr().out
    assert "avoid: log only slips" in out and "caveat: 10 min to message a friend is fine" in out
    assert "between 7h and 9h a day" in out
    assert run("log", "no social media", "--tag", "travel") == 0
    assert "Logged a slip for No social media" in capsys.readouterr().out
    assert run("routine", "add", "Night", "--item", "floss") == 0
    assert run("log", "night") == 0
    assert "Floss: done" in capsys.readouterr().out
    assert run("away", "tomorrow", "in 7 days", "--label", "Lisbon") == 0
    assert "vacation (Lisbon)" in capsys.readouterr().out
    assert run("breaks") == 0 and "#1 vacation (Lisbon)" in capsys.readouterr().out
    assert run("gaps", "--week", "last") == 0 and "Week " in capsys.readouterr().out
    assert run("habits") == 0 and "Routines (log by name): Night = Floss" in capsys.readouterr().out
    out_file = tmp_path / "e.csv"
    assert run("export", "--out", str(out_file)) == 0 and "date,habit,value" in out_file.read_text(encoding="utf-8")
    assert run("import", str(out_file), "--dry-run") == 0 and "Would import" in capsys.readouterr().out


def test_cli_habits_table(tmp_path, capsys):
    db = str(tmp_path / "t.sqlite3")
    run = lambda *a: cli.main(["--db", db, *a])  # noqa: E731
    run("add-habit", "Water", "--template", "water")
    run("add-habit", "Wake up", "--kind", "time", "--no-target")
    run("add-habit", "No social media", "--avoid", "--caveat", "messaging is fine")
    run("log", "water=3")
    capsys.readouterr()
    assert run("habits", "--table") == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "| Habit | Say | Target | Today | This week | Streak | 30 days |"
    assert any(line.startswith("| Water (also:") and "| water=2 |" in line and "| 3 glasses |" in line for line in lines)
    assert '"wake up=07:00"' in out and '"no social media" (a slip)' in out and "caveat: messaging is fine" in out
