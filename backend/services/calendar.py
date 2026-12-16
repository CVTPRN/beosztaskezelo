"""Month/day helpers and the working-day calendar (holidays, transferred work/rest days)."""
from __future__ import annotations

import calendar as _cal
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Holiday

MONTH_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def parse_month(month: str) -> tuple[int, int]:
    if not isinstance(month, str) or not MONTH_RE.fullmatch(month):
        raise ValueError("Érvénytelen hónap.")
    y, m = map(int, month.split("-"))
    return y, m


def parse_date(value: str) -> date:
    if not isinstance(value, str) or not DATE_RE.fullmatch(value):
        raise ValueError("Érvénytelen dátum.")
    return date.fromisoformat(value)


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def month_days(month: str) -> list[date]:
    y, m = parse_month(month)
    return [date(y, m, d) for d in range(1, _cal.monthrange(y, m)[1] + 1)]


def month_bounds(month: str) -> tuple[date, date]:
    days = month_days(month)
    return days[0], days[-1]


def add_months(month: str, n: int) -> str:
    y, m = parse_month(month)
    idx = y * 12 + (m - 1) + n
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def shift_window(day: date, start_time: str, duration_minutes: int) -> tuple[datetime, datetime]:
    """Start/end of a shift that starts on `day`; may end on the next day (or next month/year)."""
    hh, mm = map(int, start_time.split(":"))
    start = datetime.combine(day, time(hh, mm))
    return start, start + timedelta(minutes=duration_minutes)


def easter(year: int) -> date:
    """Anonymous Gregorian algorithm."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def default_holidays(year: int) -> list[tuple[date, str]]:
    """Hungarian public holidays as test defaults (verify against the official calendar before real use)."""
    e = easter(year)
    return [
        (date(year, 1, 1), "Újév"), (date(year, 3, 15), "Nemzeti ünnep"),
        (e - timedelta(days=2), "Nagypéntek"), (e + timedelta(days=1), "Húsvéthétfő"),
        (date(year, 5, 1), "A munka ünnepe"), (e + timedelta(days=50), "Pünkösdhétfő"),
        (date(year, 8, 20), "Államalapítás ünnepe"), (date(year, 10, 23), "Nemzeti ünnep"),
        (date(year, 11, 1), "Mindenszentek"), (date(year, 12, 24), "Szenteste"),
        (date(year, 12, 25), "Karácsony"), (date(year, 12, 26), "Karácsony"),
    ]


@dataclass
class WorkCalendar:
    holidays: dict[date, str]
    workdays: set[date]   # transferred working days (e.g. a Saturday)
    restdays: set[date]   # transferred rest days (e.g. a bridging Friday)

    def is_holiday(self, d: date) -> bool:
        return d in self.holidays

    def is_weekend(self, d: date) -> bool:
        return d.weekday() >= 5

    def is_working_day(self, d: date) -> bool:
        if d in self.holidays or d in self.restdays:
            return False
        if d in self.workdays:
            return True
        return d.weekday() < 5

    def working_days(self, days: list[date]) -> list[date]:
        return [d for d in days if self.is_working_day(d)]


def load_calendar(db: Session, first: date, last: date) -> WorkCalendar:
    rows = db.scalars(select(Holiday).where(Holiday.day >= first, Holiday.day <= last)).all()
    return WorkCalendar(
        holidays={r.day: r.name for r in rows if r.kind == "holiday"},
        workdays={r.day for r in rows if r.kind == "workday"},
        restdays={r.day for r in rows if r.kind == "restday"},
    )
