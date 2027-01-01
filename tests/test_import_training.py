from datetime import timedelta

import pytest

from momentum import habits as H
from momentum import training, transfer
from momentum.store import Store

from .conftest import TODAY, make

YESTERDAY = TODAY - timedelta(days=1)
HEADER = ",".join(transfer.TRAINING_COLS) + "\n"


def load(store, text, **kw):
    return transfer.import_training(store, text, today=TODAY, **kw)


def count(store, table="training"):
    return store.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]


def source_log(path):
    """A log with everything an export can hold."""
    s = Store(path)
    items = ["bench: 60x8 60x8 62.5x6", "pull-up: 10 8", "run: 5km 27:20 150bpm", "bike: 45m"]
    training.log_workout(s, [training.split_item(i) for i in items], day=YESTERDAY, today=TODAY, source="claude")
    training.log_workout(s, [{"exercise": "Zercher squat", "sets": "80x5", "note": 'slow, "paused"\nbelt'}],
                         today=TODAY, create=True)
    return s


def test_round_trip_and_twice(store, tmp_path):
    old = source_log(tmp_path / "old.sqlite3")
    text = transfer.export_log(old, "training")
    res = load(store, text)
    assert (res["added"], res["already"]) == (8, 0)
    assert "Zercher squat" in res["new_exercises"]
    assert transfer.export_log(store, "training") == text  # numbers, notes, sources and order survive
    again = load(store, text)
    assert (again["added"], again["already"], again["new_exercises"]) == (0, 8, [])
    assert load(old, text)["added"] == 0  # into the log it came from
    old.close()


def test_identical_sets_are_counted(store):
    training.log_workout(store, [training.split_item("bench: 60x8")], today=TODAY)
    row = f"{TODAY},Bench press,strength,8,60.0,,,,,cli\n"
    res = load(store, HEADER + row * 3)
    assert (res["added"], res["already"], count(store)) == (2, 1, 3)


def test_all_or_nothing(store):
    text = (HEADER + f"{TODAY},Bench press,strength,8,60,,,,,\n"
            + f"{TODAY + timedelta(days=1)},Squat,strength,5,100,,,,,\n"
            + f"{TODAY},Run,cardio,,,nan,,,,\n"
            + f"{TODAY},Squat,strength,2.5,100,,,,,\n"
            + f"{TODAY},Deadlift,strength,5,100,3,,,,\n"
            + ",Squat,strength,5,100,,,,,\n")
    with pytest.raises(H.HabitError) as e:
        load(store, text)
    assert all(f"row {n}:" in str(e.value) for n in (3, 4, 5, 6, 7)) and "row 2:" not in str(e.value)
    assert count(store) == 0 and count(store, "exercises") == 0


def test_kind_must_match(store):
    training.log_workout(store, [training.split_item("bench: 60x8")], today=TODAY)
    with pytest.raises(H.HabitError, match="strength exercise"):
        load(store, HEADER + f"{TODAY},Bench press,cardio,,,5,,,,\n")
    # "Row" is the rowing machine in the catalogue; a file that says strength means something else
    load(store, HEADER + f"{TODAY},Row,strength,8,40,,,,,\n")
    assert training.find_exercise(store, "row")["kind"] == "strength"


def test_alias_lands_on_the_catalogue_name(store):
    res = load(store, f"date,exercise,reps\n{TODAY.strftime('%d/%m/%Y')},bench,8\n")
    assert res["new_exercises"] == ["Bench press"] and res["first"] == TODAY.isoformat()


@pytest.mark.parametrize("header", [
    "Date,Workout Name,Exercise Name,Set Order,Weight,Reps",  # another app's shape
    "date,exercise,kind,reps,weight_lbs",  # dropping the column would lose the weight
    "date,exercise,reps,reps",
    "",
])
def test_other_formats_are_refused(store, header):
    with pytest.raises(H.HabitError, match="not a Momentum training export"):
        load(store, header + f"\n{TODAY},Squat,strength,5,100\n")


def test_unquoted_comma_is_refused(store):
    with pytest.raises(H.HabitError, match="more cells"):
        load(store, HEADER + f"{TODAY},Squat,strength,5,100,,,,heavy, slow,cli\n")


def test_linked_habits_are_filled(store):
    make(store, name="Running", kind="amount", unit="km", target=5, derive={"type": "cardio", "field": "km", "exercise": None})
    make(store, name="Gym", kind="check", derive={"type": "workout"})
    text = HEADER + f"{YESTERDAY},Run,cardio,,,5.5,30,,,\n{TODAY},Run,cardio,,,3,18,,,\n"
    res = load(store, text)
    assert {h["habit"]: h["filled"] for h in res["habits"]} == {"Running": 2, "Gym": 2}
    running = H.find_habit(store, "running")
    assert H.day_value(store, running, YESTERDAY.isoformat()) == 5.5
    assert load(store, text)["habits"] == []


def test_dry_run_writes_nothing(store):
    make(store, name="Gym", kind="check", derive={"type": "workout"})
    before = store.revision()
    res = load(store, HEADER + f"{TODAY},Squat,strength,5,100,,,,,\n", dry_run=True)
    assert res["added"] == 1 and res["new_exercises"] == ["Squat"] and res["habits"][0]["filled"] == 1
    assert (count(store), count(store, "exercises"), count(store, "entries"), store.revision()) == (0, 0, 0, before)


def test_undo_leaves_an_import_alone(store):
    training.log_workout(store, [training.split_item("bench: 60x8")], today=TODAY, source="cli")
    load(store, HEADER + f"{YESTERDAY},Squat,strength,5,100,,,,,cli\n")
    assert [r["exercise"] for r in training.undo(store, "cli")] == ["Bench press"]
    assert training.undo(store, "cli") == [] and count(store) == 1


def test_demo_rows_are_skipped_and_odd_sources_become_import(store):
    res = load(store, HEADER + f"{TODAY},Squat,strength,5,100,,,,,demo\n{TODAY},Squat,strength,5,90,,,,,garmin\n")
    assert (res["added"], res["demo"]) == (1, 1)
    assert store.one("SELECT source FROM training")["source"] == "import"
