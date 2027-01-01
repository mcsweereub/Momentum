from datetime import timedelta

import pytest

from momentum import analytics, demo, food, training, transfer
from momentum import habits as H
from momentum.cli import main

from .conftest import AUTH, TODAY, make

YESTERDAY = TODAY - timedelta(days=1)


def workout(store, *items, **kw):
    kw.setdefault("today", TODAY)
    return training.log_workout(store, [training.split_item(i) for i in items], **kw)


def eat(store, *items, **kw):
    kw.setdefault("today", TODAY)
    return food.log_food(store, [food.parse_item(i) for i in items], **kw)


def value(store, habit, day=TODAY):
    return H.day_value(store, habit, day.isoformat())


# -- notation -----------------------------------------------------------------------------------
@pytest.mark.parametrize("spec, expected", [
    ("60x8 60x8, 62.5x6", [(60, 8), (60, 8), (62.5, 6)]),
    ("100 kg x 5 x 3", [(100, 5)] * 3),
    ("3x8@60", [(60, 8)] * 3),
    ("12 10 8", [(None, 12), (None, 10), (None, 8)]),
    ("+10x5 bwx8", [(10, 5), (None, 8)]),
    ("135lbx5", [(61.23, 5)]),
])
def test_strength_notation(spec, expected):
    assert [(r["weight"], r["reps"]) for r in training.parse_strength(spec)] == expected


@pytest.mark.parametrize("spec, km, minutes, hr", [
    ("5km 27:30 150bpm", 5, 27.5, 150),
    ("5k 1:05:00", 5, 65, None),
    ("3 mi", 4.828, None, None),
    ("45 min", None, 45, None),
    ("1h05 800 metres", 0.8, 65, None),
])
def test_cardio_notation(spec, km, minutes, hr):
    assert training.parse_cardio(spec) == {"distance": km, "minutes": minutes, "heart_rate": hr}


@pytest.mark.parametrize("spec", ["sixty by eight", "60x0", "5"])
def test_unreadable_cardio_and_sets(spec):
    with pytest.raises(H.HabitError):
        training.parse_cardio(spec)
    if spec != "5":
        with pytest.raises(H.HabitError):
            training.parse_strength(spec)


def test_800m_is_ambiguous():
    with pytest.raises(H.HabitError, match="metres or minutes"):
        training.parse_cardio("800m")


def test_macros():
    assert food.parse_item("chicken wrap: 520kcal 35p 50c 18f") == {
        "name": "chicken wrap", "kcal": 520, "protein": 35, "carbs": 50, "fat": 18}
    assert food.parse_macros("35 g protein, 520 kcal") == {"protein": 35, "kcal": 520}
    assert food.parse_item("porridge=2") == {"name": "porridge", "servings": 2}
    with pytest.raises(H.HabitError):
        food.parse_macros("lots")


# -- workouts -------------------------------------------------------------------------------------
def test_exercise_names_are_never_guessed(store):
    workout(store, "bench: 60x8", "squats: 100x5", "front squat: 60x5")
    assert [e["name"] for e in training.exercises(store)] == ["Bench press", "Front squat", "Squat"]
    with pytest.raises(H.HabitError, match="--new"):
        workout(store, "bench: 60x8", "zercher squat: 60x5")
    assert len(store.q("SELECT * FROM training")) == 3  # all or nothing
    workout(store, "zercher squat: 60x5", create=True)
    assert training.find_exercise(store, "Zercher Squats")["kind"] == "strength"
    workout(store, "ski erg: 2km 9:00", create=True)
    assert training.find_exercise(store, "ski erg")["kind"] == "cardio"


def test_personal_bests_and_history(store):
    first = workout(store, "bench: 60x8", "run: 5km 30:00", day=YESTERDAY)
    assert [r["records"] for r in first["logged"]] == [[], []]  # a first log beats nothing
    second = workout(store, "bench: 65x6 20x30", "run: 5km 27:30")
    assert second["logged"][0]["records"] == ["heaviest weight: 65 kg", "best estimated one-rep max: 78 kg"]
    assert second["logged"][1]["records"] == ["fastest pace: 5:30/km"]
    h = training.history(store, second["logged"][0]["exercise_id"], today=TODAY)
    assert h["bests"] == {"weight": 65, "e1rm": 78}  # 30 reps doesn't estimate a max
    assert [d["volume"] for d in h["days"]] == [480, 990]


def test_overview_and_delete(store):
    workout(store, "squat: 100x5x3", day=TODAY - timedelta(days=7))
    workout(store, "run: 5km 27:30")
    o = training.overview(store, TODAY - timedelta(days=83), TODAY, today=TODAY)
    assert [(w["days"], w["sets"], w["volume"], w["cardio_km"]) for w in o["weeks"]] == [(1, 3, 1500, 0), (1, 0, 0, 5)]
    ex_id = o["days"][0]["exercises"][0]["exercise_id"]
    with pytest.raises(H.HabitError, match="delete those first"):
        training.delete_exercise(store, ex_id)
    assert training.undo(store, "app")
    training.delete_exercise(store, ex_id)


def test_habits_filled_from_workouts(store):
    gym = make(store, name="Gym", kind="check", target=3, period="week")
    workout(store, "bench: 60x8", day=YESTERDAY)
    km = make(store, name="Running", kind="amount", target=15, period="week", derive={"type": "cardio", "field": "km"})
    gym = H.update_habit(store, gym["id"], {"derive": {"type": "workout"}})
    assert value(store, gym, YESTERDAY) == 1  # linking fills history in
    assert value(store, km, YESTERDAY) is None  # no cardio that day
    res = workout(store, "run: 5km 30:00", "run: 2km 10:00")
    assert value(store, km) == 7 and value(store, gym) == 1
    assert {h["habit"] for h in res["habits"]} == {"Gym", "Running"}
    training.undo(store, "app")
    assert value(store, km) is None and value(store, gym) is None


# -- food -----------------------------------------------------------------------------------------
def test_saved_foods_and_totals(store):
    food.save_food(store, {"name": "Porridge", "kcal": 350, "protein": 12, "aliases": ["oats"]})
    eat(store, "oats=2", meal="breakfast")
    eat(store, "toast: 30p 20c 10f", save=True)
    t = food.day_view(store, TODAY, today=TODAY)["totals"]
    assert (t["kcal"], t["protein"], t["carbs"], t["missing"]) == (990, 54, 20, {"carbs": 1, "fat": 1})
    food.save_food(store, {"name": "porridge", "kcal": 1000})  # history keeps its own numbers
    assert food.day_view(store, TODAY, today=TODAY)["totals"]["kcal"] == 990
    assert food.find_food(store, "toast")["kcal"] == 290  # 4/4/9 from the macros
    with pytest.raises(H.HabitError, match="isn't a saved food"):
        eat(store, "porridge", "mystery")
    with pytest.raises(H.HabitError, match="calories"):
        eat(store, "soup: 10p")
    assert food.day_view(store, TODAY, today=TODAY)["totals"]["items"] == 2


def test_targets_become_habits_and_blank_days_are_not_successes(store):
    food.set_targets(store, {"kcal": 2000, "protein": 150}, today=TODAY - timedelta(days=5))
    kcal, protein = (food.linked_habits(store)[f] for f in ("kcal", "protein"))
    assert (kcal["goal"], protein["goal"], kcal["partial"]) == ("at_most", "at_least", None)
    eat(store, "dinner: 1800kcal 100p", day=YESTERDAY)
    ev = analytics.evaluate(store, kcal, today=TODAY)
    assert [p["state"] for p in ev.periods][-3:] == ["none", "met", "pending"]
    assert ev.consistency()["missed"] == 0 and ev.streaks()[0] == 1
    food.set_targets(store, {"kcal": 1700}, today=TODAY)
    assert len(store.habits()) == 2  # changed, not duplicated


def test_hand_logged_values_are_never_silently_replaced(store):
    food.set_targets(store, {"kcal": 2000}, today=YESTERDAY)
    h = food.linked_habits(store)["kcal"]
    eat(store, "lunch: 700kcal")
    with pytest.raises(H.HabitError, match="comes from the food log"):
        H.log(store, h, 200, today=TODAY)
    assert value(store, h) == 700
    H.log(store, h, 1500, mode="set", today=TODAY)
    res = eat(store, "snack: 100kcal")
    assert value(store, h) == 1500 and res["habits"][0]["kept"]
    # deleting the hand value brings the log's total back
    H.delete_entry(store, store.one("SELECT id FROM entries WHERE auto = 0")["id"])
    assert value(store, h) == 800


def test_unlinking_and_wrong_links(store):
    food.set_targets(store, {"kcal": 2000}, today=TODAY)
    h = food.linked_habits(store)["kcal"]
    eat(store, "lunch: 700kcal")
    H.update_habit(store, h["id"], {"derive": None})
    assert value(store, h) is None
    with pytest.raises(H.HabitError):
        make(store, name="x", kind="check", derive={"type": "food", "field": "kcal"})
    with pytest.raises(H.HabitError):
        make(store, name="y", kind="amount", target=1, derive={"type": "cardio", "field": "km", "exercise": 999})


# -- API, export, demo, CLI -------------------------------------------------------------------------
def test_api(client, store):
    assert client.get("/api/training").status_code == 401
    r = client.post("/api/training", headers=AUTH, json={"items": [{"exercise": "bench", "sets": "60x8x3"}]})
    assert r.status_code == 200 and r.json()["logged"][0]["words"] == "60 kg x 8 (x3)"
    o = client.get("/api/training?date_from=2000-01-01", headers=AUTH).json()
    assert len(o["weeks"]) == 1 and o["exercises"][0]["sessions"] == 1
    assert client.get(f"/api/exercises/{o['exercises'][0]['id']}", headers=AUTH).json()["bests"]["weight"] == 60
    row = o["days"][0]["exercises"][0]["rows"][0]["id"]
    assert client.delete(f"/api/training/{row}", headers=AUTH).status_code == 200
    assert client.put("/api/food-targets", headers=AUTH, json={"kcal": 2100}).status_code == 200
    r = client.post("/api/food", headers=AUTH, json={"items": [{"name": "soup", "kcal": 300, "servings": 2}], "meal": "lunch"})
    assert r.status_code == 200
    d = client.get("/api/food", headers=AUTH).json()
    assert d["totals"]["kcal"] == 600 and d["targets"]["kcal"]["day_value"] == 600
    assert client.get("/api/food/trend", headers=AUTH).json()["days"][-1]["kcal"] == 600
    assert "soup" in client.get("/api/export.csv?what=food", headers=AUTH).text
    assert client.post("/api/food", headers=AUTH, json={"items": [{"name": "nothing"}]}).status_code == 422
    # a linked habit survives a save from the API, link and all
    h = d["targets"]["kcal"]["habit"]
    saved = client.put(f"/api/habits/{h['id']}", headers=AUTH, json={"derive": h["derive"], "target": 1900})
    assert saved.json()["habit"]["derive"] == {"type": "food", "field": "kcal"}


def test_export_headers_when_empty(store):
    assert transfer.export_log(store, "training").startswith("date,exercise,kind,reps,weight_kg")


def test_demo_has_fitness_data_and_clears_it(store):
    demo.load(store, today=TODAY)
    o = training.overview(store, TODAY - timedelta(days=83), TODAY, today=TODAY)
    assert len(o["days"]) > 20 and food.trend(store, TODAY - timedelta(days=29), TODAY, today=TODAY)["logged_days"] >= 18
    assert set(food.linked_habits(store)) == {"kcal", "protein"}
    demo.clear(store)
    for table in ("habits", "entries", "training", "food_log", "foods", "exercises"):
        assert store.q(f"SELECT * FROM {table}") == [], table


def test_cli(tmp_path, capsys):
    def run(*args):
        code = main(["--db", str(tmp_path / "c.sqlite3"), "--source", "claude", *args])
        out = capsys.readouterr()
        return code, out.out + out.err

    assert run("targets", "--kcal", "2200", "--protein", "140")[0] == 0
    assert run("add-habit", "Running", "--kind", "amount", "--target", "15", "--per", "week", "--from", "cardio:km:run")[0] == 0
    code, out = run("workout", "bench press: 60x8 60x8", "run: 5km 27:30")
    assert code == 0 and "60 kg x 8 (x2)" in out and "-> Running: 5 km" in out
    code, out = run("eat", "wrap: 520kcal 35p", "--meal", "lunch", "--estimate", "--save")
    assert code == 0 and "about 520 kcal, 35 g protein" in out and "Calories:" in out
    code, out = run("habits")
    assert "filled from the food log" in out and "filled from the workout log" in out
    assert run("habits", "--table")[0] == 0
    code, out = run("log", "calories=100")
    assert code == 2 and "comes from the food log" in out
    for args in (("food", "--days", "7"), ("foods",), ("training",), ("exercise", "bench"), ("exercises",), ("targets",),
                 ("export", "--what", "training"), ("--json", "training")):
        assert run(*args)[0] == 0, args
    assert run("undo")[0] == 2  # only auto totals exist: they aren't habit entries to undo
    assert "Undone: wrap" in run("undo", "--food")[1]
    assert "Undone: " in run("undo", "--workout")[1]
    assert run("delete-food", "99")[0] == 2
    assert run("workout", "nonsense")[0] == 2


def test_moving_a_hand_value_never_doubles_a_day(store):
    food.set_targets(store, {"kcal": 2000}, today=YESTERDAY)
    h = food.linked_habits(store)["kcal"]
    eat(store, "lunch: 700kcal", day=YESTERDAY)
    eat(store, "lunch: 900kcal")
    H.log(store, h, 1500, mode="set", day=YESTERDAY, today=TODAY)
    entry = store.one("SELECT id FROM entries WHERE auto = 0")["id"]
    H.update_entry(store, entry, day=TODAY.isoformat(), today=TODAY)
    assert (value(store, h, YESTERDAY), value(store, h)) == (700, 1500)


def test_archived_linked_habits_and_averages(store):
    food.set_targets(store, {"kcal": 2000}, today=TODAY - timedelta(days=9))
    h = food.linked_habits(store)["kcal"]
    H.update_habit(store, h["id"], {"archived": True})
    eat(store, "lunch: 700kcal")
    assert value(store, h) == 700
    stats = analytics.habit_stats(store, h, TODAY - timedelta(days=9), TODAY, today=TODAY)
    assert stats["stats"]["per_day"] == 700
