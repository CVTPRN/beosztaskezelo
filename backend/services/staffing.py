"""Resolve min/max staffing per (day, shift type, position) from defaults and override rules."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Position, ShiftType, ShiftTypeSection, StaffingRule
from .calendar import WorkCalendar


def _specificity(r: StaffingRule) -> int:
    """Higher = more specific. A specific date beats holidays, which beat weekday+period, etc."""
    score = 0
    if r.specific_date:
        score += 1000
    if r.holidays_only:
        score += 500
    if r.valid_from or r.valid_to:
        score += 100
    if r.weekday is not None:
        score += 50
    if r.shift_type_id is not None:
        score += 10
    return score


def _matches(r: StaffingRule, day: date, shift_type_id: int, cal: WorkCalendar) -> bool:
    if not r.active:
        return False
    if r.shift_type_id is not None and r.shift_type_id != shift_type_id:
        return False
    if r.specific_date and r.specific_date != day:
        return False
    if r.weekday is not None and r.weekday != day.weekday():
        return False
    if r.valid_from and day < r.valid_from:
        return False
    if r.valid_to and day > r.valid_to:
        return False
    if r.holidays_only and not cal.is_holiday(day):
        return False
    return True


@dataclass
class Requirement:
    min: int
    max: int
    rule_id: int | None = None


class StaffingResolver:
    def __init__(self, db: Session, cal: WorkCalendar, positions: list[Position] | None = None):
        self.cal = cal
        self.positions = positions if positions is not None else db.scalars(select(Position).where(Position.active)).all()
        rules = db.scalars(select(StaffingRule).where(StaffingRule.active)).all()
        self.rules: dict[int, list[StaffingRule]] = {}
        for r in sorted(rules, key=_specificity, reverse=True):
            self.rules.setdefault(r.position_id, []).append(r)
        restrictions = db.execute(select(ShiftTypeSection.shift_type_id, ShiftTypeSection.section_id)).all()
        self.shift_sections: dict[int, set[int]] = {}
        for st, sec in restrictions:
            self.shift_sections.setdefault(st, set()).add(sec)

    def shift_allowed(self, shift_type_id: int, position: Position) -> bool:
        allowed = self.shift_sections.get(shift_type_id)
        return not allowed or position.section_id in allowed

    def requirement(self, position: Position, shift_type: ShiftType, day: date) -> Requirement:
        if not self.shift_allowed(shift_type.id, position):
            return Requirement(0, 0)
        for r in self.rules.get(position.id, []):
            if _matches(r, day, shift_type.id, self.cal):
                return Requirement(r.min_staff, r.max_staff, r.id)
        return Requirement(position.default_min, position.default_max)
