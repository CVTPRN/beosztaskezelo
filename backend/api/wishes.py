"""Employee monthly scheduling wishes (beosztásigény) and preferences."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..models import Employee, MonthlyPreference, Position, ScheduleWish, ShiftType, WorkRequest
from ..security import DB, Auth, CurrentUser, Manager, fail
from ..services.calendar import month_bounds
from .common import audit, get_or_404, month_plan, valid_date, valid_month

router = APIRouter(tags=["Beosztásigények"])


class WishDay(BaseModel):
    day: str
    kind: Literal["shift", "any", "off", "leave"]
    shift_type_id: int | None = None


class PreferenceIn(BaseModel):
    overtime: bool = False
    max_hours: int = Field(default=0, ge=0, le=100)
    preferred_position_id: int | None = None
    prefers_long_blocks: bool = False
    note: str = Field(default="", max_length=500)


class WishesIn(BaseModel):
    days: list[WishDay] = Field(default_factory=list, max_length=31)
    preference: PreferenceIn = PreferenceIn()
    submit: bool = False


def _pref_dict(p: MonthlyPreference | None) -> dict:
    if not p:
        return {"overtime": False, "max_hours": 0, "preferred_position_id": None, "prefers_long_blocks": False, "note": "", "submitted_at": None}
    return {"overtime": p.overtime, "max_hours": p.max_hours, "preferred_position_id": p.preferred_position_id,
            "prefers_long_blocks": p.prefers_long_blocks, "note": p.note, "submitted_at": p.submitted_at.isoformat() if p.submitted_at else None}


def _window(db, month: str) -> dict:
    plan = month_plan(db, month)
    deadline = plan.deadline if plan else None
    first, _ = month_bounds(month)
    reasons = []
    if plan and plan.published:
        reasons.append("A hónap beosztása már publikált.")
    if deadline and date.today() > deadline:
        reasons.append(f"A leadási határidő ({deadline.isoformat()}) lejárt.")
    if first < date.today().replace(day=1):
        reasons.append("Elmúlt hónapra nem adható le igény.")
    return {"deadline": deadline.isoformat() if deadline else None, "open": not reasons, "closed_reason": " ".join(reasons)}


def _load(db, employee_id: int, month: str) -> dict:
    wishes = db.scalars(select(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.month == month).order_by(ScheduleWish.day)).all()
    pref = db.get(MonthlyPreference, (employee_id, month))
    first, last = month_bounds(month)
    reqs = db.scalars(select(WorkRequest).where(WorkRequest.employee_id == employee_id, WorkRequest.kind.in_(("vacation", "sick", "absence", "day_off")),
                                                WorkRequest.status.in_(("approved", "pending")), WorkRequest.day <= last, WorkRequest.end_day >= first)).all()
    return {"month": month, **_window(db, month),
            "days": [{"day": w.day.isoformat(), "kind": w.kind, "shift_type_id": w.shift_type_id} for w in wishes],
            "preference": _pref_dict(pref),
            "absences": [{"id": r.id, "kind": r.kind, "day": r.day.isoformat(), "end_day": r.end_day.isoformat(), "status": r.status, "source": r.source} for r in reqs]}


def save_wishes(db, u: CurrentUser, employee_id: int, month: str, data: WishesIn, enforce_window: bool) -> dict:
    if enforce_window:
        w = _window(db, month)
        if not w["open"]:
            fail(409, "Az igények már nem módosíthatók. " + w["closed_reason"])
    first, last = month_bounds(month)
    seen = set()
    rows = []
    for d in data.days:
        day = valid_date(d.day)
        if not first <= day <= last:
            fail(422, f"A(z) {d.day} nap nem a(z) {month} hónapba esik.")
        if day in seen:
            fail(422, f"A(z) {d.day} napra több igény is szerepel.")
        seen.add(day)
        if d.kind == "shift":
            st = db.get(ShiftType, d.shift_type_id) if d.shift_type_id else None
            if not st or not st.active:
                fail(422, "Műszakigénynél válassz érvényes műszaktípust.")
        rows.append(ScheduleWish(employee_id=employee_id, month=month, day=day, kind=d.kind, shift_type_id=d.shift_type_id if d.kind == "shift" else None))
    p = data.preference
    if p.preferred_position_id and not db.get(Position, p.preferred_position_id):
        fail(422, "Ismeretlen preferált munkahely.")
    db.execute(delete(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.month == month))
    db.add_all(rows)
    pref = db.get(MonthlyPreference, (employee_id, month)) or MonthlyPreference(employee_id=employee_id, month=month)
    pref.overtime, pref.max_hours = p.overtime, p.max_hours if p.overtime else 0
    pref.preferred_position_id, pref.prefers_long_blocks, pref.note = p.preferred_position_id, p.prefers_long_blocks, p.note
    if data.submit:
        pref.submitted_at = datetime.now().replace(microsecond=0)
    db.add(pref)
    # Leave wishes become pending vacation requests (soft until approved); re-synced on every save.
    for r in db.scalars(select(WorkRequest).where(WorkRequest.employee_id == employee_id, WorkRequest.source == "wish", WorkRequest.status == "pending",
                                                  WorkRequest.day >= first, WorkRequest.day <= last)):
        r.status = "cancelled"
    covered = set()
    for r in db.scalars(select(WorkRequest).where(WorkRequest.employee_id == employee_id, WorkRequest.kind == "vacation",
                                                  WorkRequest.status.in_(("approved", "pending")), WorkRequest.source != "wish",
                                                  WorkRequest.day <= last, WorkRequest.end_day >= first)):
        d = r.day
        while d <= r.end_day:
            covered.add(d)
            d += timedelta(days=1)
    leave = sorted(r.day for r in rows if r.kind == "leave" and r.day not in covered)
    runs: list[list[date]] = []
    for d in leave:
        if runs and d - runs[-1][-1] == timedelta(days=1):
            runs[-1].append(d)
        else:
            runs.append([d])
    for run in runs:
        db.add(WorkRequest(employee_id=employee_id, kind="vacation", day=run[0], end_day=run[-1], note="Beosztásigényből", source="wish"))
    audit(db, u, "wishes.submit" if data.submit else "wishes.save", f"{month}: {len(rows)} nap", "wishes", {"employee_id": employee_id})
    db.flush()
    return _load(db, employee_id, month)


@router.get("/wishes/{month}")
def my_wishes(month: str, u: Auth, db: DB):
    valid_month(month)
    if not u.employee_id:
        fail(409, "A fiókhoz nem tartozik munkavállaló.")
    return _load(db, u.employee_id, month)


@router.put("/wishes/{month}")
def put_my_wishes(month: str, data: WishesIn, u: Auth, db: DB):
    valid_month(month)
    if not u.employee_id:
        fail(409, "A fiókhoz nem tartozik munkavállaló.")
    return save_wishes(db, u, u.employee_id, month, data, enforce_window=True)


@router.get("/wishes/{month}/employees/{employee_id}")
def employee_wishes(month: str, employee_id: int, u: Manager, db: DB):
    valid_month(month)
    get_or_404(db, Employee, employee_id, "Munkatárs nem található.")
    return _load(db, employee_id, month)


@router.put("/wishes/{month}/employees/{employee_id}")
def put_employee_wishes(month: str, employee_id: int, data: WishesIn, u: Manager, db: DB):
    """Managers may record wishes on behalf of an employee (e.g. paper submissions), also after the deadline."""
    valid_month(month)
    get_or_404(db, Employee, employee_id, "Munkatárs nem található.")
    return save_wishes(db, u, employee_id, month, data, enforce_window=False)


@router.get("/wishes/{month}/status")
def wishes_status(month: str, u: Manager, db: DB):
    valid_month(month)
    prefs = {p.employee_id: p for p in db.scalars(select(MonthlyPreference).where(MonthlyPreference.month == month))}
    counts: dict[int, dict[str, int]] = {}
    for w in db.scalars(select(ScheduleWish).where(ScheduleWish.month == month)):
        counts.setdefault(w.employee_id, {}).setdefault(w.kind, 0)
        counts[w.employee_id][w.kind] += 1
    out = []
    for e in db.scalars(select(Employee).where(Employee.active).order_by(Employee.name)):
        p = prefs.get(e.id)
        out.append({"employee_id": e.id, "name": e.name, "job": e.job, "submitted_at": p.submitted_at.isoformat() if p and p.submitted_at else None,
                    "counts": counts.get(e.id, {}), "overtime": bool(p and p.overtime), "max_hours": p.max_hours if p else 0})
    return {**_window(db, month), "employees": out, "submitted": sum(1 for x in out if x["submitted_at"]), "total": len(out)}


# ---------------------------------------------------------------- legacy v0.1 endpoints (overtime preference only)
class LegacyPreference(BaseModel):
    overtime: bool
    max_hours: int = Field(ge=0, le=100)


@router.get("/preferences/{month}")
def preference_get(month: str, u: Auth, db: DB):
    valid_month(month)
    p = db.get(MonthlyPreference, (u.employee_id, month)) if u.employee_id else None
    return {"overtime": bool(p and p.overtime), "max_hours": p.max_hours if p else 0}


@router.put("/preferences/{month}")
def preference_put(month: str, data: LegacyPreference, u: Auth, db: DB):
    valid_month(month)
    if not u.employee_id:
        fail(409, "A fiókhoz nem tartozik munkavállaló.")
    p = db.get(MonthlyPreference, (u.employee_id, month)) or MonthlyPreference(employee_id=u.employee_id, month=month)
    p.overtime, p.max_hours = data.overtime, data.max_hours if data.overtime else 0
    db.add(p)
    audit(db, u, "preference.save", month, "preference")
    return {"ok": True}
