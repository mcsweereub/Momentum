"""Demo data: five months of made-up habits and entries, clearly labelled as demo in the UI and
removable in one go. Entries go through `habits.log`, the same path real ones take."""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

from . import habits as H
from .store import Store
from .templates import template

DAYS = 150


class DemoError(ValueError):
    pass


def load(store: Store, *, today: date | None = None, seed: int = 7) -> dict[str, Any]:
    today = today or date.today()
    if store.habits(include_archived=True):
        raise DemoError("demo data can only be loaded when there are no habits yet")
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
    return {"habits": len(made), "entries": n}


def clear(store: Store) -> dict[str, Any]:
    removed = store.x("DELETE FROM habits WHERE demo = 1")
    store.x("DELETE FROM breaks WHERE demo = 1")
    return {"habits_removed": removed}
