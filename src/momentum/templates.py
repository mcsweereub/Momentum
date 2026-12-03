"""Ready-made habits: a starting point in the New habit form (and `momentum add-habit --template`).

Aliases are the other ways people say it, so dictated logs ("had three glasses of water",
"went to the gym") find the habit.
"""

from __future__ import annotations

from typing import Any

TEMPLATES: list[dict[str, Any]] = [
    # Health
    {"key": "water", "name": "Water", "kind": "count", "unit": "glasses", "goal": "at_least", "target": 8, "period": "day",
     "category": "Health", "aliases": ["drink water", "glasses of water", "hydration"]},
    {"key": "sleep", "name": "Sleep", "kind": "duration", "goal": "at_least", "target": 420, "period": "day",
     "category": "Health", "aliases": ["slept", "hours of sleep", "hours slept"],
     "description": "Logged on the day you wake up."},
    {"key": "bedtime", "name": "Bedtime", "kind": "time", "goal": "at_most", "target": 0, "partial": 30,
     "partial_label": "within 30 min", "period": "day", "category": "Health",
     "aliases": ["went to bed", "bed", "lights out", "sleep time"],
     "description": "Logged on the date the evening started, even after midnight."},
    {"key": "wake", "name": "Wake up", "kind": "time", "goal": "at_most", "target": 420, "partial": 450,
     "partial_label": "within 30 min", "period": "day", "category": "Health", "aliases": ["woke up", "got up", "wake time"]},
    {"key": "calories", "name": "Calories", "kind": "amount", "unit": "kcal", "goal": "at_most", "target": 2000,
     "partial": 2500, "partial_label": "under maintenance", "period": "day", "category": "Diet",
     "aliases": ["kcal", "cals", "calorie intake", "ate"],
     "description": "Target = the deficit you're aiming for; partly met = under your maintenance calories."},
    {"key": "protein", "name": "Protein", "kind": "amount", "unit": "g", "goal": "at_least", "target": 150, "partial": 120,
     "partial_label": "close", "period": "day", "category": "Diet", "aliases": ["grams of protein"]},
    {"key": "steps", "name": "Steps", "kind": "count", "unit": "steps", "aggregate": "max", "goal": "at_least",
     "target": 10000, "period": "day", "category": "Health", "aliases": ["walked", "step count"],
     "description": "The day's total from your phone or watch: logging again keeps the highest."},
    {"key": "veg", "name": "Fruit & veg", "kind": "count", "unit": "portions", "goal": "at_least", "target": 5,
     "period": "day", "category": "Health", "aliases": ["vegetables", "fruit", "five a day", "veg"]},
    {"key": "weight", "name": "Weight", "kind": "amount", "unit": "kg", "aggregate": "last", "goal": "none",
     "period": "week", "category": "Health", "aliases": ["weighed", "weigh in", "body weight"]},
    {"key": "floss", "name": "Floss", "kind": "check", "goal": "at_least", "period": "day", "category": "Health",
     "aliases": ["flossed", "flossing"]},
    # Fitness
    {"key": "exercise", "name": "Exercise", "kind": "check", "goal": "at_least", "target": 3, "period": "week",
     "category": "Fitness", "aliases": ["workout", "gym", "training", "worked out"]},
    {"key": "run", "name": "Running", "kind": "amount", "unit": "km", "goal": "at_least", "target": 15, "period": "week",
     "category": "Fitness", "aliases": ["run", "ran", "jog", "jogging"]},
    {"key": "pushups", "name": "Push-ups", "kind": "count", "unit": "reps", "goal": "at_least", "target": 50,
     "period": "day", "category": "Fitness", "aliases": ["pushups", "press ups", "press-ups"]},
    {"key": "stretch", "name": "Stretching", "kind": "duration", "goal": "at_least", "target": 10, "period": "day",
     "category": "Fitness", "aliases": ["stretch", "yoga", "mobility"]},
    # Mind
    {"key": "meditate", "name": "Meditation", "kind": "duration", "goal": "at_least", "target": 10, "period": "day",
     "category": "Mind", "aliases": ["meditate", "meditated", "mindfulness"]},
    {"key": "read", "name": "Reading", "kind": "amount", "unit": "pages", "goal": "at_least", "target": 20, "period": "day",
     "category": "Mind", "aliases": ["read", "pages", "book"]},
    {"key": "journal", "name": "Journal", "kind": "check", "goal": "at_least", "period": "day", "category": "Mind",
     "aliases": ["journaled", "journalling", "diary"]},
    {"key": "mood", "name": "Mood", "kind": "scale", "goal": "none", "period": "day", "category": "Mind",
     "aliases": ["feeling", "how i feel"]},
    {"key": "energy", "name": "Energy", "kind": "scale", "goal": "none", "period": "day", "category": "Mind",
     "aliases": ["energy level", "tiredness"]},
    # Cutting back
    {"key": "coffee", "name": "Coffee", "kind": "count", "unit": "cups", "goal": "at_most", "target": 2, "period": "day",
     "category": "Cutting back", "aliases": ["coffees", "caffeine", "espresso"]},
    {"key": "alcohol", "name": "Alcohol", "kind": "count", "unit": "drinks", "goal": "at_most", "target": 14,
     "period": "week", "category": "Cutting back", "aliases": ["drinks", "beer", "wine", "units"]},
    {"key": "screen", "name": "Screen time", "kind": "duration", "goal": "at_most", "target": 120, "period": "day",
     "category": "Cutting back", "aliases": ["phone", "phone time", "social media"]},
    {"key": "nosugar", "name": "No sugar", "kind": "check", "goal": "at_least", "period": "day", "category": "Cutting back",
     "aliases": ["sugar free", "no sweets"]},
    # Growth
    {"key": "practice", "name": "Practice", "kind": "duration", "goal": "at_least", "target": 150, "period": "week",
     "category": "Growth", "aliases": ["guitar", "piano", "instrument"]},
    {"key": "language", "name": "Language", "kind": "duration", "goal": "at_least", "target": 15, "period": "day",
     "category": "Growth", "aliases": ["duolingo", "spanish", "french"]},
    {"key": "call", "name": "Call someone", "kind": "check", "goal": "at_least", "target": 1, "period": "week",
     "category": "Social", "aliases": ["called", "phoned", "call family", "call a friend"]},
]


def template(key: str) -> dict[str, Any] | None:
    t = next((t for t in TEMPLATES if t["key"] == key), None)
    return {k: v for k, v in t.items() if k != "key"} if t else None
