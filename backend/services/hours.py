"""Monthly working-time accounting per employee (planned, worked, credited, overtime, remaining, carry-over)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..models import HourBalance
from .context import PlanningContext, ShiftItem


def account(ctx: PlanningContext, employee_id: int, items: list[ShiftItem], now: datetime | None = None) -> dict:
    now = now or datetime.now()
    f = ctx.frames[employee_id]
    mine = [x for x in items if x.employee_id == employee_id and ctx.first <= x.day <= ctx.last]
    planned = sum(x.hours for x in mine)
    worked = sum(x.hours for x in mine if x.end <= now) if ctx.published else 0.0
    deviation = planned - f.target
    overtime = max(0.0, deviation - f.allowance)
    r = ctx.rules
    carry_out = 0.0
    if r["carryover_enabled"]:
        carry_out = max(-r["carryover_max_hours"], min(r["carryover_max_hours"], deviation - overtime))
    return {
        "employee_id": employee_id, "base": f.base, "credited": f.credited, "carry_in": f.carry_in, "target": f.target,
        "allowance": f.allowance, "overtime_cap": f.overtime_cap, "override": f.override, "planned": round(planned, 2),
        "worked": round(worked, 2), "overtime": round(overtime, 2), "remaining": round(max(0.0, f.target - planned), 2),
        "deviation": round(deviation, 2), "carry_out": round(carry_out, 2), "shifts": len(mine),
        "nights": sum(1 for x in mine if x.is_night), "weekend": sum(1 for x in mine if x.day.weekday() >= 5 or ctx.cal.is_holiday(x.day)),
    }


def account_all(ctx: PlanningContext, items: list[ShiftItem] | None = None) -> list[dict]:
    items = ctx.assignments if items is None else items
    with_shifts = {x.employee_id for x in items}
    ids = [e.id for e in ctx.employees.values() if e.active or e.id in with_shifts]
    return [account(ctx, eid, items) for eid in ids]


def freeze_balances(db: Session, ctx: PlanningContext, employee_ids: set[int] | None = None) -> None:
    """Store the month's balances (called on publication and after an approved handover)."""
    rows = account_all(ctx)
    for row in rows:
        if employee_ids is not None and row["employee_id"] not in employee_ids:
            continue
        db.execute(delete(HourBalance).where(HourBalance.employee_id == row["employee_id"], HourBalance.month == ctx.month))
        db.add(HourBalance(employee_id=row["employee_id"], month=ctx.month, target=row["target"], planned=row["planned"],
                           credited=row["credited"], carry_in=row["carry_in"], carry_out=row["carry_out"]))
