"""Monthly shift wishes (beosztásigény): marked shifts, day-off / leave days and the hour counter.

Rules implemented here (and nowhere else, so UI and API always agree):
* A shift may be marked several times a day and conflicting shifts may be marked as well
  (e.g. a day shift between two nights): working-time and rest rules are applied when the final
  schedule is built, not when wishes are recorded.
* A day marked "off" (szabadnap / nem szeretnék dolgozni) or "leave" (szabadság), and a day of an
  approved or pending absence request, blocks every shift that touches that calendar day – also the
  night shift that starts on the previous day and ends on the blocked day.
* Blocked marks are removed automatically (purge_forbidden) whenever wishes or absences change, so
  the stored marks, the counter and the calendar are always the same thing.
* The employee must mark at least frame target x multiplier hours (multiplier: rules config) before
  the wishes can be submitted.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import Employee, HourBalance, HourFrame, MonthlyPreference, ScheduleWish, ShiftType, ShiftWish, WorkRequest
from . import settings as cfg
from .calendar import add_months, load_calendar, month_bounds, month_days, month_key, shift_window
from .context import ABSENCE_KINDS, compute_frame

DAY_KINDS = ("off", "leave")
DAY_KIND_LABELS = {"off": "Szabadnap (nem szeretnék dolgozni)", "leave": "Szabadságigény"}
ABSENCE_LABELS = {"vacation": "Szabadság", "day_off": "Szabadnap", "sick": "Betegszabadság", "absence": "Egyéb távollét"}
OVERTIME_STEP = 12


def fmt_day(d: date) -> str:
    return f"{d.month:02d}.{d.day:02d}."


def active_shift_types(db: Session) -> list[ShiftType]:
    return list(db.scalars(select(ShiftType).where(ShiftType.active).order_by(ShiftType.sort_order, ShiftType.id)))


def touched_days(day: date, st: ShiftType) -> list[date]:
    """Calendar days a shift starting on `day` overlaps (a shift ending exactly at midnight does not touch the next day)."""
    start, end = shift_window(day, st.start_time, st.duration_minutes)
    last = (end - timedelta(microseconds=1)).date()
    out, d = [], start.date()
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


# ---------------------------------------------------------------- blocking days
@dataclass
class Block:
    kind: str      # off | leave | vacation | day_off | sick | absence
    reason: str
    source: str    # wish | request


def blocked_days(db: Session, employee_id: int, first: date, last: date) -> dict[date, Block]:
    """Days on which no shift may be marked, with the reason (approved absence > own leave/off wish > pending request)."""
    out: dict[date, Block] = {}
    reqs = db.scalars(select(WorkRequest).where(
        WorkRequest.employee_id == employee_id, WorkRequest.kind.in_(ABSENCE_KINDS), WorkRequest.status.in_(("approved", "pending")),
        WorkRequest.day <= last, WorkRequest.end_day >= first)).all()
    def add_requests(status: str, label: str) -> None:
        for r in reqs:
            if r.status != status:
                continue
            d = max(r.day, first)
            while d <= min(r.end_day, last):
                out.setdefault(d, Block(r.kind, f"{ABSENCE_LABELS.get(r.kind, r.kind)} ({label} kérelem)", "request"))
                d += timedelta(days=1)

    add_requests("approved", "jóváhagyott")
    for w in db.scalars(select(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.day >= first,
                                                   ScheduleWish.day <= last, ScheduleWish.kind.in_(DAY_KINDS))):
        out.setdefault(w.day, Block(w.kind, DAY_KIND_LABELS[w.kind], "wish"))
    add_requests("pending", "függő")
    return out


def forbidden_reason(day: date, st: ShiftType, blocked: dict[date, Block]) -> str | None:
    for td in touched_days(day, st):
        b = blocked.get(td)
        if b is None:
            continue
        if td == day:
            return f"{b.reason} – erre a napra nem jelölhető műszak."
        return f"A(z) {st.name.lower()} műszak átnyúlik {fmt_day(td)} napra: {b.reason}."
    return None


def purge_forbidden(db: Session, employee_id: int, month: str) -> int:
    """Delete marked shifts that touch a blocked day. Also covers the previous month's last-day night shift."""
    first, last = month_bounds(month)
    blocked = blocked_days(db, employee_id, first - timedelta(days=1), last + timedelta(days=1))
    if not blocked:
        return 0
    types = {s.id: s for s in db.scalars(select(ShiftType))}
    n = 0
    for sw in db.scalars(select(ShiftWish).where(ShiftWish.employee_id == employee_id, ShiftWish.day >= first - timedelta(days=1),
                                                 ShiftWish.day <= last)).all():
        st = types.get(sw.shift_type_id)
        if st and forbidden_reason(sw.day, st, blocked):
            db.delete(sw)
            n += 1
    if n:
        db.flush()
    return n


def purge_for_range(db: Session, employee_id: int, first: date, last: date) -> int:
    """Purge every month touched by an absence period (and the month before its first day, for the night spill-over)."""
    months, m = [], month_key(first - timedelta(days=1))
    while m <= month_key(last):
        months.append(m)
        m = add_months(m, 1)
    return sum(purge_forbidden(db, employee_id, x) for x in months)


# ---------------------------------------------------------------- hour counter
def employee_frame(db: Session, employee_id: int, month: str):
    """The employee's monthly working-time frame (same computation as the planning context, for one person)."""
    emp = db.get(Employee, employee_id)
    first, last = month_bounds(month)
    days = month_days(month)
    _, rules = cfg.current(db, "rules")
    cal = load_calendar(db, first, last)
    absences: dict[date, str] = {}
    for r in db.scalars(select(WorkRequest).where(WorkRequest.employee_id == employee_id, WorkRequest.status == "approved",
                                                  WorkRequest.kind.in_(ABSENCE_KINDS), WorkRequest.day <= last, WorkRequest.end_day >= first)):
        d = max(r.day, first)
        while d <= min(r.end_day, last):
            if absences.get(d) not in ("vacation", "sick", "absence"):
                absences[d] = r.kind
            d += timedelta(days=1)
    pref = db.get(MonthlyPreference, (employee_id, month))
    override = db.scalars(select(HourFrame).where(HourFrame.employee_id == employee_id, HourFrame.month == month)).first()
    bal = db.get(HourBalance, (employee_id, add_months(month, -1)))
    return compute_frame(emp, month, rules, cal, days, absences, pref, override, bal.carry_out if bal else 0.0), rules


def hours_summary(target: float, multiplier: float, marked_hours: float) -> dict:
    required = round(target * multiplier, 1)
    return {"target": round(target, 1), "multiplier": multiplier, "required": required, "marked": round(marked_hours, 1),
            "missing": round(max(0.0, required - marked_hours), 1), "can_submit": marked_hours + 1e-6 >= required}


def max_overtime(rules: dict) -> int:
    return (int(rules["max_overtime_hours"]) // OVERTIME_STEP) * OVERTIME_STEP


def overtime_error(overtime: bool, max_hours: int, rules: dict) -> str | None:
    if max_hours < 0 or max_hours % OVERTIME_STEP:
        return f"A vállalt túlóra csak {OVERTIME_STEP} óra többszöröse lehet (0, 12, 24, 36 …)."
    if overtime and max_hours > max_overtime(rules):
        return f"Legfeljebb {max_overtime(rules)} óra túlóra vállalható."
    return None


# ---------------------------------------------------------------- full state for the calendar
def wish_state(db: Session, employee_id: int, month: str) -> dict:
    first, last = month_bounds(month)
    types = active_shift_types(db)
    blocked = blocked_days(db, employee_id, first - timedelta(days=1), last + timedelta(days=1))
    marks = {(sw.day, sw.shift_type_id) for sw in db.scalars(select(ShiftWish).where(ShiftWish.employee_id == employee_id, ShiftWish.month == month))}
    statuses = {w.day: w.kind for w in db.scalars(select(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.month == month,
                                                                            ScheduleWish.kind.in_(DAY_KINDS)))}
    cal = load_calendar(db, first, last)
    frame, rules = employee_frame(db, employee_id, month)
    marked_minutes = 0
    days = []
    for d in month_days(month):
        shifts = []
        for st in types:
            reason = forbidden_reason(d, st, blocked)
            marked = (d, st.id) in marks and reason is None
            if marked:
                marked_minutes += st.duration_minutes
            shifts.append({"shift_type_id": st.id, "marked": marked, "forbidden": reason})
        b = blocked.get(d)
        days.append({"date": d.isoformat(), "weekday": d.weekday(), "holiday": cal.holidays.get(d), "status": statuses.get(d),
                     "block": {"kind": b.kind, "reason": b.reason, "source": b.source} if b else None, "shifts": shifts})
    multiplier = float(rules.get("wish_hours_multiplier", 1.5))
    return {"employee_id": employee_id, "days": days, "shift_types": [s.id for s in types],
            "hours": hours_summary(frame.target, multiplier, marked_minutes / 60),
            "overtime_max": max_overtime(rules), "overtime_step": OVERTIME_STEP}


def submission_check(db: Session, employee_id: int, month: str) -> dict:
    return wish_state(db, employee_id, month)["hours"]


def now() -> datetime:
    return datetime.now().replace(microsecond=0)


def clear_month(db: Session, employee_id: int, month: str) -> int:
    return db.execute(delete(ShiftWish).where(ShiftWish.employee_id == employee_id, ShiftWish.month == month)).rowcount or 0
