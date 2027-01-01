"""Demo data: five months of made-up habits and entries, clearly labelled as demo in the UI and
removable in one go. Entries go through `habits.log`, the same path real ones take."""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from . import food, training
from . import habits as H
from .store import Store
from .templates import template

DAYS = 150


class DemoError(ValueError):
    pass


def load(store: Store, *, today: date | None = None, seed: int = 7) -> dict[str, Any]:
    today = today or date.today()
    if store.habits(include_archived=True) or store.one("SELECT 1 AS x FROM training UNION ALL SELECT 1 FROM food_log LIMIT 1"):
        raise DemoError("demo data can only be loaded when nothing has been tracked yet")
    rng = random.Random(seed)
    start = today - timedelta(days=DAYS - 1)
    made: dict[str, dict[str, Any]] = {}
    with store.transaction():
        for key in ("water", "exercise", "run", "sleep", "bedtime", "meditate", "read", "journal", "coffee", "weight", "mood"):
            t = template(key)
            assert t
            if key == "journal":
                t["days"] = 0b0011111  # weekdays only: shows a schedule with rest days
            made[key] = H.create_habit(store, t, today=start, demo=True)
        n = 0
        weight = 82.4
        trip = (today - timedelta(days=46), today - timedelta(days=40))  # a week away: nothing logged, no streak lost
        H.add_break(store, trip[0], trip[1], kind="vacation", label="demo trip", today=today, demo=True)
        for i in range(DAYS):
            d = start + timedelta(days=i)
            f = i / DAYS  # 0 -> 1: habits get steadier over time
            weekend = d.weekday() >= 5

            partial = d == today  # today is only partly logged, like a real day
            if trip[0] <= d <= trip[1]:
                continue

            def add(key: str, value: float, note: str = "", d: date = d, partial: bool = partial) -> None:
                nonlocal n
                if partial and rng.random() < 0.5:
                    return
                H.log(store, made[key], value, day=d, note=note, source="demo", today=today)
                n += 1

            # water: several entries a day, drifting up from ~5 to ~8 glasses
            if rng.random() < 0.9:
                for _ in range(max(1, round(rng.gauss(4.5 + 3.5 * f, 1.4)) // 2)):
                    add("water", rng.choice([1, 2, 2, 3]))
            exercised = rng.random() < (0.32 + 0.25 * f + (0.12 if weekend else 0))
            if exercised:
                add("exercise", 1)
            if rng.random() < (0.2 + 0.18 * f + (0.15 if d.weekday() in (2, 5) else 0)):
                add("run", round(rng.uniform(4, 7 + 4 * f), 1))
            if rng.random() < 0.93:
                add("sleep", round(rng.gauss(400 + 25 * f + (45 if weekend else 0), 35) / 5) * 5)
            if rng.random() < 0.9 and d < today:  # bedtime: drifting from ~00:30 towards ~23:45
                add("bedtime", (round(rng.gauss(30 - 45 * f + (25 if weekend else 0), 25)) + 1440) % 1440)
            if rng.random() < 0.35 + 0.5 * f:
                add("meditate", rng.choice([5, 10, 10, 12, 15, 20]))
            if rng.random() < 0.75:
                add("read", rng.choice([8, 12, 15, 20, 25, 30, 40]) + (15 if weekend else 0))
            if d.weekday() < 5 and rng.random() < 0.55 + 0.35 * f:
                add("journal", 1)
            cups = max(0, round(rng.gauss(3.1 - 1.4 * f, 0.8)))
            if cups and rng.random() < 0.95:
                add("coffee", cups)
            if d.weekday() in (0, 4) and rng.random() < 0.85:
                weight += rng.gauss(-0.22, 0.35)
                add("weight", round(weight, 1))
            if rng.random() < 0.85:
                mood = rng.gauss(5.8 + 1.2 * f + (0.8 if exercised else 0), 1.2)
                add("mood", min(10, max(1, round(mood))))
        _fitness(store, made, today)
    return {"habits": len(store.habits()), "entries": n}


def _fitness(store: Store, made: dict[str, dict[str, Any]], today: date) -> None:
    """Eight weeks of lifting and running and three of meals, then link the habits to those logs
    (days already logged by hand keep their value)."""
    rng = random.Random(11)
    plans = (
        (0, [("Squat", 80, 2.5, 5), ("Bench press", 55, 1.25, 8), ("Barbell row", 50, 1.25, 8)]),
        (2, [("Deadlift", 100, 2.5, 5), ("Overhead press", 35, 0.5, 8), ("Lat pulldown", 50, 1.25, 10)]),
        (4, [("Squat", 75, 2.5, 8), ("Incline bench press", 45, 1.25, 8), ("Bicep curl", 25, 0.5, 10)]),
    )
    for back in range(55, 0, -1):
        d = today - timedelta(days=back)
        week = (55 - back) // 7
        items = [{"exercise": name, "sets": f"{start + step * week}x{reps}x3"}
                 for weekday, plan in plans if weekday == d.weekday() for name, start, step, reps in plan]
        if d.weekday() in (1, 5) and rng.random() < 0.85:
            km = round(rng.uniform(4, 6) + week * 0.2, 1)
            pace = rng.uniform(5.7, 6.1) - week * 0.05
            items.append({"exercise": "Run", "sets": f"{km}km {training.fmt_time(km * pace)} {rng.randint(142, 162)}bpm"})
        if items and rng.random() < 0.93:
            training.log_workout(store, items, day=d, source="demo", today=today, demo=True)
    meals = {
        "breakfast": [("Porridge with banana", 420, 15, 68, 9), ("Eggs on toast", 390, 24, 30, 19)],
        "lunch": [("Chicken wrap", 540, 38, 52, 19), ("Lentil soup and bread", 480, 22, 70, 11)],
        "dinner": [("Salmon, rice and greens", 720, 44, 70, 28), ("Pasta bolognese", 810, 42, 92, 29)],
        "snack": [("Protein shake", 160, 30, 6, 2), ("Greek yoghurt", 150, 15, 9, 6), ("Chocolate", 230, 3, 25, 13)],
    }
    for back in range(21, 0, -1):
        for meal, options in meals.items():
            name, kcal, p, c, f = rng.choice(options)
            if rng.random() < 0.94:
                food.log_food(store, [{"name": name, "kcal": kcal, "protein": p, "carbs": c, "fat": f}], meal=meal,
                              day=today - timedelta(days=back), source="demo", today=today, demo=True)
    for name, kcal, p, c, f in (meals["breakfast"][0], meals["snack"][0], meals["lunch"][0]):
        food.save_food(store, {"name": name, "kcal": kcal, "protein": p, "carbs": c, "fat": f, "serving": "1 portion"}, demo=True)
    for key, link in (("exercise", {"type": "workout"}),
                      ("run", {"type": "cardio", "field": "km", "exercise": training.find_exercise(store, "Run")["id"]})):
        H.update_habit(store, made[key]["id"], {"derive": link})
    food.set_targets(store, {"kcal": 2200, "protein": 130}, today=today - timedelta(days=21))
    store.x("UPDATE habits SET demo = 1 WHERE name IN ('Calories', 'Protein')")


def clear(store: Store) -> dict[str, Any]:
    removed = store.x("DELETE FROM habits WHERE demo = 1")
    store.x("DELETE FROM training WHERE demo = 1")
    store.x("DELETE FROM food_log WHERE demo = 1")
    store.x("DELETE FROM foods WHERE demo = 1")
    # an exercise made by the demo stays if the user has logged it since
    store.x("DELETE FROM exercises WHERE demo = 1 AND id NOT IN (SELECT exercise_id FROM training)")
    store.x("DELETE FROM breaks WHERE demo = 1")
    return {"habits_removed": removed}
