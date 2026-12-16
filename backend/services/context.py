"""Loads everything needed to validate or generate one month's schedule.

The same PlanningContext feeds the rule engine (manual edits, publication checks) and the CP-SAT
optimizer, so both apply exactly the same rules.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (
    Assignment, Employee, HourBalance, HourFrame, MonthlyPreference, MonthPlan, Position, ScheduleWish, ShiftType, ShiftWish, WorkRequest,
)
from . import settings as cfg
from .calendar import WorkCalendar, add_months, load_calendar, month_bounds, month_days, shift_window
from .competency import CompetencyIndex, load_index
from .staffing import StaffingResolver

ABSENCE_KINDS = {"vacation", "sick", "absence", "day_off"}  # approved -> hard block
CREDITED_KINDS = {"vacation", "sick", "absence"}             # credited towards the monthly frame
CONTEXT_DAYS = 7  # days before/after the month taken into account (consecutive days, rest time)


@dataclass
class ShiftItem:
    employee_id: int
    day: date
    shift_type_id: int
    position_id: int
    start: datetime
    end: datetime
    minutes: int
    is_night: bool
    id: int | None = None
    locked: bool = False
    station: str | None = None

    @property
    def hours(self) -> float:
        return self.minutes / 60

    @classmethod
    def from_row(cls, a: Assignment) -> "ShiftItem":
        return cls(a.employee_id, a.day, a.shift_type_id, a.position_id, a.start_at, a.end_at, a.minutes, a.is_night, a.id, a.locked, a.station)


@dataclass
class Frame:
    """Monthly working-time frame of one employee (hours)."""
    base: float
    credited: float
    carry_in: float
    target: float
    overtime_cap: float
    allowance: float
    override: bool = False


@dataclass
class PlanningContext:
    month: str
    days: list[date]
    first: date
    last: date
    rules: dict
    rules_version: int
    cal: WorkCalendar
    shift_types: dict[int, ShiftType]
    positions: dict[int, Position]
    staffing: StaffingResolver
    competencies: CompetencyIndex
    employees: dict[int, Employee]
    effective: dict[int, set[int]]
    absences: dict[int, dict[date, str]]
    wishes: dict[int, dict[date, ScheduleWish]]          # day-level wishes: off / leave
    prefs: dict[int, MonthlyPreference]
    frames: dict[int, Frame]
    published: bool
    assignments: list[ShiftItem] = field(default_factory=list)       # inside the month
    neighbours: list[ShiftItem] = field(default_factory=list)        # context days outside the month
    shift_wishes: dict[int, dict[date, set[int]]] = field(default_factory=dict)  # employee -> day -> marked shift type ids

    # ----- helpers -----
    def eligible(self, employee_id: int, position_id: int) -> bool:
        p = self.positions.get(position_id)
        return bool(p) and p.competency_id in self.effective.get(employee_id, set())

    def make_item(self, employee_id: int, day: date, shift_type_id: int, position_id: int, **kw) -> ShiftItem:
        st = self.shift_types[shift_type_id]
        start, end = shift_window(day, st.start_time, st.duration_minutes)
        return ShiftItem(employee_id, day, shift_type_id, position_id, start, end, st.duration_minutes, st.is_night, **kw)

    def requirement(self, position_id: int, shift_type_id: int, day: date):
        return self.staffing.requirement(self.positions[position_id], self.shift_types[shift_type_id], day)


def compute_frame(emp: Employee, month: str, rules: dict, cal: WorkCalendar, days: list[date], absences: dict[date, str],
                  pref: MonthlyPreference | None, override: HourFrame | None, carry_in: float) -> Frame:
    ratio = emp.employment_pct / 100
    daily = rules["daily_base_hours"] * ratio
    workdays = cal.working_days(days)
    if override is not None:
        base, is_override = float(override.target_hours), True
    elif emp.individual_monthly_hours:
        base, is_override = float(emp.individual_monthly_hours), True
    else:
        base, is_override = len(workdays) * daily, False
    credited = sum(daily for d in workdays if absences.get(d) in CREDITED_KINDS)
    carry_in = carry_in if rules["carryover_enabled"] else 0.0
    target = max(0.0, base - credited - carry_in)
    cap = 0.0
    if emp.overtime_allowed and pref and pref.overtime:
        cap = float(min(pref.max_hours, rules["max_overtime_hours"]))
    allowance = float(min(rules["carryover_over_allowance_hours"], rules["carryover_max_hours"])) if rules["carryover_enabled"] else 0.0
    return Frame(round(base, 2), round(credited, 2), round(carry_in, 2), round(target, 2), cap, allowance, is_override)


def load_context(db: Session, month: str) -> PlanningContext:
    first, last = month_bounds(month)
    days = month_days(month)
    rules_version, rules = cfg.current(db, "rules")
    ctx_first, ctx_last = first - timedelta(days=CONTEXT_DAYS), last + timedelta(days=CONTEXT_DAYS)
    cal = load_calendar(db, ctx_first, ctx_last)
    shift_types = {s.id: s for s in db.scalars(select(ShiftType)).all()}
    positions = {p.id: p for p in db.scalars(select(Position)).all()}
    staffing = StaffingResolver(db, cal, [p for p in positions.values() if p.active])
    index = load_index(db)
    employees = {e.id: e for e in db.scalars(select(Employee)).all()}
    effective = {eid: index.effective(e.competencies) for eid, e in employees.items()}

    absences: dict[int, dict[date, str]] = defaultdict(dict)
    reqs = db.scalars(select(WorkRequest).where(WorkRequest.status == "approved", WorkRequest.kind.in_(ABSENCE_KINDS),
                                                WorkRequest.day <= ctx_last, WorkRequest.end_day >= ctx_first)).all()
    for r in reqs:
        d = max(r.day, ctx_first)
        while d <= min(r.end_day, ctx_last):
            # a credited absence wins over a plain day off on the same day
            if absences[r.employee_id].get(d) not in CREDITED_KINDS:
                absences[r.employee_id][d] = r.kind
            d += timedelta(days=1)

    wishes: dict[int, dict[date, ScheduleWish]] = defaultdict(dict)
    for w in db.scalars(select(ScheduleWish).where(ScheduleWish.month == month)).all():
        wishes[w.employee_id][w.day] = w
    shift_wishes: dict[int, dict[date, set[int]]] = defaultdict(lambda: defaultdict(set))
    for sw in db.scalars(select(ShiftWish).where(ShiftWish.month == month)).all():
        shift_wishes[sw.employee_id][sw.day].add(sw.shift_type_id)
    prefs = {p.employee_id: p for p in db.scalars(select(MonthlyPreference).where(MonthlyPreference.month == month)).all()}
    overrides = {h.employee_id: h for h in db.scalars(select(HourFrame).where(HourFrame.month == month)).all()}
    prev = add_months(month, -1)
    carry = {b.employee_id: b.carry_out for b in db.scalars(select(HourBalance).where(HourBalance.month == prev)).all()}
    frames = {eid: compute_frame(e, month, rules, cal, days, absences.get(eid, {}), prefs.get(eid), overrides.get(eid), carry.get(eid, 0.0))
              for eid, e in employees.items()}

    rows = db.scalars(select(Assignment).where(Assignment.day >= ctx_first, Assignment.day <= ctx_last)).all()
    inside = [ShiftItem.from_row(a) for a in rows if first <= a.day <= last]
    outside = [ShiftItem.from_row(a) for a in rows if not first <= a.day <= last]
    plan = db.get(MonthPlan, month)
    return PlanningContext(month, days, first, last, rules, rules_version, cal, shift_types, positions, staffing, index, employees,
                           effective, dict(absences), dict(wishes), prefs, frames, bool(plan and plan.published), inside, outside,
                           {eid: dict(days_) for eid, days_ in shift_wishes.items()})
