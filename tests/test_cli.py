from __future__ import annotations

import io
import json
from datetime import date, timedelta

import pytest

from momentum import cli
from momentum.store import Store


@pytest.fixture
def db(tmp_path):
    return tmp_path / "cli.sqlite3"


def run(db, *argv, stdin=None, capsys=None, monkeypatch=None):
    if stdin is not None:
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    code = cli.main(["--db", str(db), *argv])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def habits(db, capsys):
    run(db, "add-habit", "Water", "--template", "water", capsys=capsys)
    run(db, "add-habit", "Running", "--kind", "amount", "--unit", "km", "--target", "15", "--per", "week",
        "--alias", "run", capsys=capsys)
    run(db, "add-habit", "Meditation", "--kind", "duration", "--target", "10m", capsys=capsys)
    run(db, "add-habit", "Mood", "--kind", "scale", "--no-target", capsys=capsys)
    run(db, "add-habit", "Gym", "--target", "3", "--per", "week", capsys=capsys)


def test_log_several_items(db, habits, capsys):
    code, out, err = run(db, "--source", "claude", "log", "water=3", "run=5.2km", "meditation=1h", "mood=7", "gym",
                         capsys=capsys)
    assert code == 0, err
    assert "Logged Water +3 glasses -> 3 of 8 glasses today" in out
    assert "Logged Running +5.2 km -> 5.2 of 15 km this week" in out
    assert "Meditation +1h -> 1h of 10m today (target met)" in out
    assert "Logged Gym: done -> 1 of 3 this week" in out
    assert "Logged Mood: 7/10 -> 7/10 today." in out  # no target, so no "(target met)"
    s = Store(db)
    assert {r["source"] for r in s.q("SELECT source FROM entries")} == {"claude"}


def test_single_habit_value_form_and_set(db, habits, capsys):
    run(db, "log", "water", "3", capsys=capsys)
    code, out, _ = run(db, "log", "water", "6", "--set", capsys=capsys)
    assert code == 0 and "Set Water to 6 glasses -> 6 of 8 glasses today" in out


def test_all_or_nothing(db, habits, capsys):
    code, _, err = run(db, "log", "water=3", "piano=20m", "mood=12", capsys=capsys)
    assert code == 2
    assert "nothing was logged" in err and "piano" in err and "mood" in err
    assert Store(db).q("SELECT COUNT(*) AS n FROM entries")[0]["n"] == 0


def test_dates_and_json(db, habits, capsys):
    code, out, _ = run(db, "--json", "log", "water=2", "--date", "yesterday", capsys=capsys)
    data = json.loads(out)
    assert data[0]["date"] == (date.today() - timedelta(days=1)).isoformat() and data[0]["created"]
    code, _, err = run(db, "log", "water=2", "--date", "tomorrow", capsys=capsys)
    assert code == 2


def test_batch(db, habits, capsys, monkeypatch):
    items = [{"habit": "water", "value": 2}, {"habit": "mood", "value": 6, "date": "yesterday", "note": "tired"}]
    code, out, err = run(db, "batch", "-", stdin=json.dumps(items), capsys=capsys, monkeypatch=monkeypatch)
    assert code == 0, err
    assert "Logged Mood: 6/10 on yesterday" in out


def test_undo_and_delete(db, habits, capsys):
    run(db, "--source", "claude", "log", "water=3", capsys=capsys)
    run(db, "--source", "claude", "log", "water=2", capsys=capsys)
    code, out, _ = run(db, "--source", "claude", "undo", capsys=capsys)
    assert code == 0 and "Water: 2 glasses" in out
    code, out, _ = run(db, "entries", "--habit", "water", capsys=capsys)
    eid = int(out.split("]")[0].strip("["))
    code, out, _ = run(db, "delete", str(eid), capsys=capsys)
    assert code == 0 and "Deleted" in out


def test_readouts(db, habits, capsys):
    run(db, "log", "water=8", "gym", capsys=capsys)
    code, out, _ = run(db, "habits", capsys=capsys)
    assert "#1 Water (count, glasses) - at least 8 glasses a day - 8 of 8 glasses today" in out
    assert "aliases: run" in out
    code, out, _ = run(db, "today", capsys=capsys)
    assert "[x] Water" in out
    code, out, _ = run(db, "summary", "--days", "7", capsys=capsys)
    assert code == 0 and "Water" in out


def test_unknown_and_ambiguous(db, habits, capsys):
    code, _, err = run(db, "log", "m=3", capsys=capsys)
    assert code == 2
    code, _, err = run(db, "log", "piano=3", capsys=capsys)
    assert code == 2 and "Habits: Water, Running" in err


def test_edit_habit(db, habits, capsys):
    code, out, err = run(db, "edit-habit", "gym", "--target", "4", "--alias", "workout", capsys=capsys)
    assert code == 0, err
    assert "4 times a week" in out
    code, out, _ = run(db, "log", "workout", capsys=capsys)
    assert "Logged Gym" in out


def test_install_skill(tmp_path, capsys):
    code = cli.main(["install-skill", "--dest", str(tmp_path / "skill")])
    assert code == 0
    text = (tmp_path / "skill" / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: momentum") and "{{" not in text
    assert "momentum --source claude" in text


def test_import_training(db, tmp_path, capsys):
    run(db, "workout", "bench press: 60x8 60x8", capsys=capsys)
    out_file = tmp_path / "log.csv"
    run(db, "export", "--what", "training", "--out", str(out_file), capsys=capsys)
    other = tmp_path / "other.sqlite3"
    code, out, err = run(other, "import-training", str(out_file), "--dry-run", capsys=capsys)
    assert code == 0, err
    assert "Would import 2 of 2 rows" in out and "New exercises: Bench press" in out and "60 kg x 8" in out
    code, out, _ = run(other, "import-training", str(out_file), capsys=capsys)
    assert code == 0 and "Imported 2 of 2 rows" in out
    code, out, _ = run(other, "import-training", str(out_file), capsys=capsys)
    assert code == 0 and "Imported 0 of 2 rows." in out and "2 already in the log" in out
    code, _, err = run(other, "import-training", str(tmp_path / "missing.csv"), capsys=capsys)
    assert code == 2 and "can't read" in err
    out_file.write_text("date,exercise\n", encoding="utf-16")
    code, _, err = run(other, "import-training", str(out_file), capsys=capsys)
    assert code == 2 and "UTF-8" in err
