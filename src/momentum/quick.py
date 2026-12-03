"""Typed logging in the app: "3 water, gym, bed 23:40 and meditated 10 min" -> items for `log_many`.

Deliberately simple and strict: each comma / "and" separated piece names one habit (or routine) and
at most one value. A piece that matches nothing, or more than one habit, is reported back rather than
guessed (the same rule as dictation through Claude).
"""

from __future__ import annotations

import re
from typing import Any

from . import habits as H
from .store import Store

WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "a couple of": 2, "a couple": 2, "couple of": 2}
FILLER = r"^(?:i\s+|i've\s+|ive\s+|had\s+|have\s+|did\s+|done\s+|drank\s+|drunk\s+|ate\s+|went\s+to\s+(?:the\s+)?|went\s+|" \
         r"got\s+|my\s+|some\s+|the\s+|of\s+|for\s+|at\s+|was\s+|felt\s+|feeling\s+|an?\s+)+"
CLOCK = r"\d{1,2}[:.]\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm)"
DURATION = r"\d+(?:\.\d+)?\s*h(?:ours?|rs?)?(?:\s*\d{1,2}\s*m(?:in(?:ute)?s?)?)?|\d+(?:\.\d+)?\s*m(?:in(?:ute)?s?)\b|\d+:\d{2}(?=\s*h)"
NUMBER = r"\d[\d,]*(?:\.\d+)?"


def split_pieces(text: str) -> list[str]:
    parts = re.split(r"\s*(?:,(?!\d{3}\b)|;|\n|\band\b|\bthen\b|\bplus\b|&(?=\s))\s*", text.strip(), flags=re.I)
    return [p.strip(" .") for p in parts if p and p.strip(" .")]


def _value_out(piece: str) -> tuple[str, str | None]:
    """('bed 23:40') -> ('bed', '23:40'); ('3 glasses of water') -> ('glasses of water', '3')."""
    s = re.sub(FILLER, "", piece.lower().strip())
    s = re.sub(r"(\d)k\b", r"\1 k", s)  # "5k run" -> 5
    for word, n in sorted(WORD_NUMBERS.items(), key=lambda kv: -len(kv[0])):
        s = re.sub(rf"^{re.escape(word)}\s+(?=[a-z])", f"{n} ", s)
    if "=" in s:
        name, _, value = s.partition("=")
        return name.strip(), value.strip() or None
    for rx in (CLOCK, DURATION, NUMBER):
        m = re.search(rf"(?<![\w:.])({rx})(?![\w:])", s)
        if m:
            name = (s[: m.start()] + " " + s[m.end():]).strip()
            name = re.sub(r"^k\s+|\bk\b", "", name).strip()  # "5k run"
            return name, m.group(1).replace(" ", "")
    return s, None


def parse(store: Store, text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Pieces -> ([{habit, value, piece}], [problems]). Habits are resolved here, so the caller can
    show what each piece became before logging."""
    items, problems = [], []
    for piece in split_pieces(text):
        name, value = _value_out(piece)
        name = re.sub(FILLER, "", name).strip()
        name = re.sub(r"\b(?:today|yesterday|this morning|tonight|last night|again|done|please)\b", "", name).strip()
        if not name:
            problems.append(f"{piece!r}: which habit?")
            continue
        r = H.find_routine(store, name)
        if r:
            items.append({"habit": r["name"], "routine": True, "value": None, "piece": piece})
            continue
        try:
            h = H.find_habit(store, name)
        except H.HabitError as e:
            problems.append(f"{piece!r}: {e}")
            continue
        items.append({"habit": h["name"], "habit_id": h["id"], "value": value, "piece": piece})
    return items, problems
