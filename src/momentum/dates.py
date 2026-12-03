"""Dates: periods (day / week / month), and the day words people use when they dictate.

All dates are local calendar dates (what "today" means to the user), stored as YYYY-MM-DD.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
DAY_ABBR = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
ALL_DAYS = 127


class DateError(ValueError):
    pass


def iso(d: date) -> str:
    return d.isoformat()


def parse_day(text: str | None, today: date | None = None) -> date:
    """'today', 'yesterday', 'monday' (the most recent one, today included), 'last monday'
    (strictly before today), '3 days ago', '-2', '2026-12-01', '1/12' or '01/12/2026' (UK day/month).
    Future dates are refused: you log what happened."""
    today = today or date.today()
    s = (text or "today").strip().lower()
    out: date | None = None
    if s in ("", "today", "now", "tonight", "this morning", "this evening", "this afternoon"):
        out = today
    elif s in ("yesterday", "last night", "yday"):
        out = today - timedelta(days=1)
    elif m := re.fullmatch(r"-?(\d{1,4})(?:\s*days?\s*ago)?", s):
        if s.startswith("-") or "ago" in s:
            out = today - timedelta(days=int(m.group(1)))
    elif m := re.fullmatch(r"(last\s+|on\s+)?([a-z]+)", s):
        name = m.group(2)
        idx = next((i for i, w in enumerate(WEEKDAYS) if name in (w, w[:3], w[:4])), None)
        if idx is not None:
            back = (today.weekday() - idx) % 7
            if back == 0 and (m.group(1) or "").startswith("last"):
                back = 7
            out = today - timedelta(days=back)
    if out is None:
        try:
            out = date.fromisoformat(s)
        except ValueError:
            m = re.fullmatch(r"(\d{1,2})[/.](\d{1,2})(?:[/.](\d{2,4}))?", s)
            if m:
                d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
                year = (int(y) + (2000 if len(y) == 2 else 0)) if y else today.year
                try:
                    out = date(year, mo, d)
                except ValueError as e:
                    raise DateError(f"not a date: {text!r}") from e
                if not y and out > today:  # "28/12" said in January means last December
                    out = date(year - 1, mo, d)
    if out is None:
        raise DateError(f"not a date: {text!r} (try today, yesterday, a weekday, '3 days ago' or YYYY-MM-DD)")
    if out > today:
        raise DateError(f"{out.isoformat()} is in the future")
    return out


def parse_any_day(text: str | None, today: date | None = None) -> date:
    """Like parse_day, but the future is fine (a vacation booked ahead): also 'tomorrow',
    'next friday' (the coming one), 'in 3 days', and day/month dates that are still to come."""
    today = today or date.today()
    s = (text or "today").strip().lower()
    if s == "tomorrow":
        return today + timedelta(days=1)
    if m := re.fullmatch(r"in\s+(\d{1,3})\s*days?", s):
        return today + timedelta(days=int(m.group(1)))
    if m := re.fullmatch(r"(next|this)\s+([a-z]+)", s):
        idx = next((i for i, w in enumerate(WEEKDAYS) if m.group(2) in (w, w[:3], w[:4])), None)
        if idx is not None:
            ahead = (idx - today.weekday()) % 7 or 7
            return today + timedelta(days=ahead)
    if m := re.fullmatch(r"(\d{1,2})[/.](\d{1,2})", s):
        d, mo = int(m.group(1)), int(m.group(2))
        try:
            out = date(today.year, mo, d)
        except ValueError as e:
            raise DateError(f"not a date: {text!r}") from e
        return out if out >= today - timedelta(days=183) else date(today.year + 1, mo, d)  # "2/1" in December = next January
    try:
        return date.fromisoformat(s)
    except ValueError:
        pass
    return parse_day(text, today)


# -- periods ---------------------------------------------------------------------------------
def period_start(d: date, period: str, week_start: int = 0) -> date:
    if period == "week":
        return d - timedelta(days=(d.weekday() - week_start) % 7)
    if period == "month":
        return d.replace(day=1)
    return d


def period_end(start: date, period: str) -> date:
    if period == "week":
        return start + timedelta(days=6)
    if period == "month":
        return start.replace(day=calendar.monthrange(start.year, start.month)[1])
    return start


def next_period(start: date, period: str) -> date:
    return period_end(start, period) + timedelta(days=1)


def periods(first: date, last: date, period: str, week_start: int = 0) -> list[tuple[date, date]]:
    """Every period touching [first, last], as (start, end)."""
    out = []
    s = period_start(first, period, week_start)
    while s <= last:
        out.append((s, period_end(s, period)))
        s = next_period(s, period)
    return out


def days(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def period_label(start: date, period: str) -> str:
    """Short axis label: '3 Dec' (day), 'w/c 1 Dec' (week), 'Dec 26' (month)."""
    if period == "month":
        return f"{MONTHS[start.month - 1]} {str(start.year)[2:]}"
    if period == "week":
        return f"{start.day} {MONTHS[start.month - 1]}"
    return f"{start.day} {MONTHS[start.month - 1]}"


def period_noun(period: str, n: int = 1) -> str:
    word = {"day": "day", "week": "week", "month": "month"}[period]
    return word if n == 1 else word + "s"


def this_period_words(period: str) -> str:
    return {"day": "today", "week": "this week", "month": "this month"}[period]


def scheduled(d: date, days_mask: int) -> bool:
    return bool(days_mask & (1 << d.weekday()))


def parse_days_mask(text: str) -> int:
    """'mon,wed,fri', 'weekdays', 'weekends', 'daily' -> bit mask (bit 0 = Monday)."""
    s = text.strip().lower()
    if s in ("", "all", "daily", "every day", "everyday"):
        return ALL_DAYS
    if s == "weekdays":
        return 0b0011111
    if s == "weekends":
        return 0b1100000
    mask = 0
    for part in re.split(r"[\s,]+", s):
        if not part:
            continue
        idx = next((i for i, w in enumerate(WEEKDAYS) if part in (w, w[:3], w[:2], w[:4])), None)
        if idx is None:
            raise DateError(f"not a weekday: {part!r}")
        mask |= 1 << idx
    if not mask:
        raise DateError("no weekdays given")
    return mask


def days_mask_words(mask: int) -> str:
    if mask == ALL_DAYS:
        return "every day"
    if mask == 0b0011111:
        return "weekdays"
    if mask == 0b1100000:
        return "weekends"
    return ", ".join(DAY_ABBR[i].title() for i in range(7) if mask & (1 << i))
