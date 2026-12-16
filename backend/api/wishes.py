"""Employee monthly scheduling wishes (beosztásigény) and preferences.

Every mutating endpoint returns the complete, freshly computed state (marks, blocked shifts, hour
counter), so the calendar on the screen is always rendered from what is stored in the database.
Each operation exists for the employee (/wishes/{month}/…) and for managers acting on behalf of an
employee (/wishes/{month}/employees/{id}/…, also after the deadline).
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..models import Employee, MonthlyPreference, ScheduleWish, ShiftType, ShiftWish, WorkRequest
from ..security import DB, Auth, CurrentUser, Manager, fail
from ..services import settings as cfg
from ..services import wishes as wsvc
from ..services.calendar import month_bounds
from ..services.context import load_context
from .common import audit, get_or_404, month_plan, valid_date, valid_month

router = APIRouter(tags=["Beosztásigények"])


# ---------------------------------------------------------------- input models
class WishDay(BaseModel):
    """Legacy full-replace format. kind=shift needs shift_type_id; any = every active shift type."""
    day: str
    kind: Literal["shift", "any", "off", "leave"]
    shift_type_id: int | None = None


class PreferenceIn(BaseModel):
    overtime: bool = False
    max_hours: int = Field(default=0, ge=0, le=200)
    prefers_long_blocks: bool = False
    note: str = Field(default="", max_length=500)


class WishesIn(BaseModel):
    days: list[WishDay] = Field(default_factory=list, max_length=31 * 8)
    preference: PreferenceIn = PreferenceIn()
    submit: bool = False


class ShiftMarkIn(BaseModel):
    day: str
    shift_type_id: int
    marked: bool


class DayStatusIn(BaseModel):
    day: str
    kind: Literal["off", "leave"] | None = None


class BulkIn(BaseModel):
    action: Literal["clear", "all"]


class SubmitIn(BaseModel):
    preference: PreferenceIn | None = None


# ---------------------------------------------------------------- helpers
def _pref_dict(p: MonthlyPreference | None) -> dict:
    if not p:
        return {"overtime": False, "max_hours": 0, "prefers_long_blocks": False, "note": "", "submitted_at": None}
    return {"overtime": p.overtime, "max_hours": p.max_hours, "prefers_long_blocks": p.prefers_long_blocks, "note": p.note,
            "submitted_at": p.submitted_at.isoformat() if p.submitted_at else None}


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


def _load(db, employee_id: int, month: str, **extra) -> dict:
    pref = db.get(MonthlyPreference, (employee_id, month))
    first, last = month_bounds(month)
    reqs = db.scalars(select(WorkRequest).where(WorkRequest.employee_id == employee_id, WorkRequest.kind.in_(("vacation", "sick", "absence", "day_off")),
                                                WorkRequest.status.in_(("approved", "pending")), WorkRequest.day <= last, WorkRequest.end_day >= first)).all()
    return {"month": month, **_window(db, month), **wsvc.wish_state(db, employee_id, month), "preference": _pref_dict(pref),
            "absences": [{"id": r.id, "kind": r.kind, "day": r.day.isoformat(), "end_day": r.end_day.isoformat(), "status": r.status, "source": r.source} for r in reqs],
            **extra}


def _employee(db, u: CurrentUser, employee_id: int | None) -> int:
    if employee_id is None:
        if not u.employee_id:
            fail(409, "A fiókhoz nem tartozik munkavállaló.")
        return u.employee_id
    get_or_404(db, Employee, employee_id, "Munkatárs nem található.")
    return employee_id


def _ensure_open(db, month: str, enforce_window: bool) -> None:
    if enforce_window:
        w = _window(db, month)
        if not w["open"]:
            fail(409, "Az igények már nem módosíthatók. " + w["closed_reason"])


def _day_in_month(value: str, month: str) -> date:
    day = valid_date(value)
    first, last = month_bounds(month)
    if not first <= day <= last:
        fail(422, f"A(z) {value} nap nem a(z) {month} hónapba esik.")
    return day


def _active_shift(db, shift_type_id: int | None) -> ShiftType:
    st = db.get(ShiftType, shift_type_id) if shift_type_id else None
    if not st or not st.active:
        fail(422, "Érvényes, aktív műszaktípust válassz.")
    return st


def _sync_leave_requests(db, employee_id: int, month: str) -> None:
    """Leave wishes become pending vacation requests (soft until approved); re-synced after every change."""
    first, last = month_bounds(month)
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
    leave = sorted(w.day for w in db.scalars(select(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.month == month,
                                                                        ScheduleWish.kind == "leave")) if w.day not in covered)
    runs: list[list[date]] = []
    for d in leave:
        if runs and d - runs[-1][-1] == timedelta(days=1):
            runs[-1].append(d)
        else:
            runs.append([d])
    for run in runs:
        db.add(WorkRequest(employee_id=employee_id, kind="vacation", day=run[0], end_day=run[-1], note="Beosztásigényből", source="wish"))
    db.flush()


def _after_change(db, employee_id: int, month: str) -> dict:
    """Purge blocked marks; a submission that no longer meets the minimum is withdrawn. Returns extra response fields."""
    db.flush()
    removed = wsvc.purge_forbidden(db, employee_id, month)
    extra = {"removed": removed, "unsubmitted": False}
    pref = db.get(MonthlyPreference, (employee_id, month))
    if pref and pref.submitted_at and not wsvc.submission_check(db, employee_id, month)["can_submit"]:
        pref.submitted_at = None
        extra["unsubmitted"] = True
    return extra


def _save_preference(db, employee_id: int, month: str, p: PreferenceIn) -> MonthlyPreference:
    _, rules = cfg.current(db, "rules")
    err = wsvc.overtime_error(p.overtime, p.max_hours, rules)
    if err:
        fail(422, err)
    pref = db.get(MonthlyPreference, (employee_id, month)) or MonthlyPreference(employee_id=employee_id, month=month)
    pref.overtime, pref.max_hours = p.overtime, p.max_hours if p.overtime else 0
    pref.prefers_long_blocks, pref.note = p.prefers_long_blocks, p.note
    db.add(pref)
    db.flush()
    return pref


def _submit(db, u: CurrentUser, employee_id: int, month: str) -> None:
    hours = wsvc.submission_check(db, employee_id, month)
    if not hours["can_submit"]:
        fail(409, f"Az igények még nem véglegesíthetők: legalább {hours['required']:g} óra műszakot kell megjelölnöd "
                  f"(havi keret {hours['target']:g} óra × {hours['multiplier']:g}). Megjelölve: {hours['marked']:g} óra, hiányzik: {hours['missing']:g} óra.")
    pref = db.get(MonthlyPreference, (employee_id, month)) or MonthlyPreference(employee_id=employee_id, month=month)
    pref.submitted_at = wsvc.now()
    db.add(pref)
    audit(db, u, "wishes.submit", f"{month}: {hours['marked']:g} / {hours['required']:g} óra", "wishes", {"employee_id": employee_id})


# ---------------------------------------------------------------- operations (shared by own and manager routes)
def op_mark(db, u, employee_id, month, data: ShiftMarkIn, enforce_window: bool) -> dict:
    _ensure_open(db, month, enforce_window)
    day = _day_in_month(data.day, month)
    st = _active_shift(db, data.shift_type_id)
    row = db.scalars(select(ShiftWish).where(ShiftWish.employee_id == employee_id, ShiftWish.day == day, ShiftWish.shift_type_id == st.id)).first()
    if data.marked:
        blocked = wsvc.blocked_days(db, employee_id, day - timedelta(days=1), day + timedelta(days=2))
        reason = wsvc.forbidden_reason(day, st, blocked)
        if reason:
            fail(409, reason)
        if row is None:
            db.add(ShiftWish(employee_id=employee_id, month=month, day=day, shift_type_id=st.id))
    elif row is not None:
        db.delete(row)
    return _load(db, employee_id, month, **_after_change(db, employee_id, month))


def op_day(db, u, employee_id, month, data: DayStatusIn, enforce_window: bool) -> dict:
    _ensure_open(db, month, enforce_window)
    day = _day_in_month(data.day, month)
    row = db.scalars(select(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.day == day)).first()
    if data.kind is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(ScheduleWish(employee_id=employee_id, month=month, day=day, kind=data.kind))
    else:
        row.kind, row.shift_type_id = data.kind, None
    db.flush()
    _sync_leave_requests(db, employee_id, month)
    extra = _after_change(db, employee_id, month)
    audit(db, u, "wishes.day", f"{day}: {data.kind or 'törölve'}" + (f", {extra['removed']} ütköző műszakjelölés törölve" if extra["removed"] else ""),
          "wishes", {"employee_id": employee_id})
    return _load(db, employee_id, month, **extra)


def op_bulk(db, u, employee_id, month, data: BulkIn, enforce_window: bool) -> dict:
    _ensure_open(db, month, enforce_window)
    if data.action == "clear":
        n = wsvc.clear_month(db, employee_id, month)
        detail = f"{month}: minden műszakjelölés törölve ({n})"
    else:
        state = wsvc.wish_state(db, employee_id, month)
        existing = {(sw.day, sw.shift_type_id) for sw in db.scalars(select(ShiftWish).where(ShiftWish.employee_id == employee_id, ShiftWish.month == month))}
        n = 0
        for d in state["days"]:
            day = date.fromisoformat(d["date"])
            for s in d["shifts"]:
                if s["forbidden"] is None and (day, s["shift_type_id"]) not in existing:
                    db.add(ShiftWish(employee_id=employee_id, month=month, day=day, shift_type_id=s["shift_type_id"]))
                    n += 1
        detail = f"{month}: minden szabad műszak megjelölve (+{n})"
    audit(db, u, "wishes.bulk", detail, "wishes", {"employee_id": employee_id, "action": data.action})
    return _load(db, employee_id, month, **_after_change(db, employee_id, month))


def op_preference(db, u, employee_id, month, data: PreferenceIn, enforce_window: bool) -> dict:
    _ensure_open(db, month, enforce_window)
    _save_preference(db, employee_id, month, data)
    audit(db, u, "preference.save", month, "preference", {"employee_id": employee_id})
    return _load(db, employee_id, month)


def op_submit(db, u, employee_id, month, data: SubmitIn, enforce_window: bool) -> dict:
    _ensure_open(db, month, enforce_window)
    if data.preference is not None:
        _save_preference(db, employee_id, month, data.preference)
    _submit(db, u, employee_id, month)
    return _load(db, employee_id, month)


def save_wishes(db, u: CurrentUser, employee_id: int, month: str, data: WishesIn, enforce_window: bool) -> dict:
    """Legacy full replace of the month's wishes (API clients, bulk import). Blocked marks are rejected."""
    _ensure_open(db, month, enforce_window)
    statuses: dict[date, str] = {}
    marks: set[tuple[date, int]] = set()
    active = wsvc.active_shift_types(db)
    for d in data.days:
        day = _day_in_month(d.day, month)
        if d.kind in wsvc.DAY_KINDS:
            if day in statuses:
                fail(422, f"A(z) {d.day} napra több napi igény (szabadnap/szabadság) is szerepel.")
            statuses[day] = d.kind
        elif d.kind == "shift":
            marks.add((day, _active_shift(db, d.shift_type_id).id))
        else:
            marks.update((day, s.id) for s in active)
    db.execute(delete(ScheduleWish).where(ScheduleWish.employee_id == employee_id, ScheduleWish.month == month))
    wsvc.clear_month(db, employee_id, month)
    db.add_all(ScheduleWish(employee_id=employee_id, month=month, day=day, kind=k) for day, k in statuses.items())
    db.flush()
    _sync_leave_requests(db, employee_id, month)
    first, last = month_bounds(month)
    blocked = wsvc.blocked_days(db, employee_id, first - timedelta(days=1), last + timedelta(days=1))
    types = {s.id: s for s in active}
    for day, sid in sorted(marks):
        reason = wsvc.forbidden_reason(day, types[sid], blocked)
        if reason:
            fail(422, f"{day.isoformat()} {types[sid].name}: {reason}")
        db.add(ShiftWish(employee_id=employee_id, month=month, day=day, shift_type_id=sid))
    _save_preference(db, employee_id, month, data.preference)
    extra = _after_change(db, employee_id, month)
    if data.submit:
        _submit(db, u, employee_id, month)
    else:
        audit(db, u, "wishes.save", f"{month}: {len(marks)} műszak, {len(statuses)} nap", "wishes", {"employee_id": employee_id})
    return _load(db, employee_id, month, **extra)


# ---------------------------------------------------------------- routes
@router.get("/wishes/{month}")
def my_wishes(month: str, u: Auth, db: DB):
    valid_month(month)
    return _load(db, _employee(db, u, None), month)


@router.put("/wishes/{month}")
def put_my_wishes(month: str, data: WishesIn, u: Auth, db: DB):
    valid_month(month)
    return save_wishes(db, u, _employee(db, u, None), month, data, enforce_window=True)


@router.post("/wishes/{month}/shift")
def mark_my_shift(month: str, data: ShiftMarkIn, u: Auth, db: DB):
    valid_month(month)
    return op_mark(db, u, _employee(db, u, None), month, data, True)


@router.put("/wishes/{month}/day")
def set_my_day(month: str, data: DayStatusIn, u: Auth, db: DB):
    valid_month(month)
    return op_day(db, u, _employee(db, u, None), month, data, True)


@router.post("/wishes/{month}/bulk")
def bulk_mine(month: str, data: BulkIn, u: Auth, db: DB):
    valid_month(month)
    return op_bulk(db, u, _employee(db, u, None), month, data, True)


@router.put("/wishes/{month}/preference")
def my_preference(month: str, data: PreferenceIn, u: Auth, db: DB):
    valid_month(month)
    return op_preference(db, u, _employee(db, u, None), month, data, True)


@router.post("/wishes/{month}/submit")
def submit_mine(month: str, data: SubmitIn, u: Auth, db: DB):
    valid_month(month)
    return op_submit(db, u, _employee(db, u, None), month, data, True)


@router.get("/wishes/{month}/employees/{employee_id}")
def employee_wishes(month: str, employee_id: int, u: Manager, db: DB):
    valid_month(month)
    return _load(db, _employee(db, u, employee_id), month)


@router.put("/wishes/{month}/employees/{employee_id}")
def put_employee_wishes(month: str, employee_id: int, data: WishesIn, u: Manager, db: DB):
    """Managers may record wishes on behalf of an employee (e.g. paper submissions), also after the deadline."""
    valid_month(month)
    return save_wishes(db, u, _employee(db, u, employee_id), month, data, enforce_window=False)


@router.post("/wishes/{month}/employees/{employee_id}/shift")
def mark_employee_shift(month: str, employee_id: int, data: ShiftMarkIn, u: Manager, db: DB):
    valid_month(month)
    return op_mark(db, u, _employee(db, u, employee_id), month, data, False)


@router.put("/wishes/{month}/employees/{employee_id}/day")
def set_employee_day(month: str, employee_id: int, data: DayStatusIn, u: Manager, db: DB):
    valid_month(month)
    return op_day(db, u, _employee(db, u, employee_id), month, data, False)


@router.post("/wishes/{month}/employees/{employee_id}/bulk")
def bulk_employee(month: str, employee_id: int, data: BulkIn, u: Manager, db: DB):
    valid_month(month)
    return op_bulk(db, u, _employee(db, u, employee_id), month, data, False)


@router.put("/wishes/{month}/employees/{employee_id}/preference")
def employee_preference(month: str, employee_id: int, data: PreferenceIn, u: Manager, db: DB):
    valid_month(month)
    return op_preference(db, u, _employee(db, u, employee_id), month, data, False)


@router.post("/wishes/{month}/employees/{employee_id}/submit")
def submit_employee(month: str, employee_id: int, data: SubmitIn, u: Manager, db: DB):
    valid_month(month)
    return op_submit(db, u, _employee(db, u, employee_id), month, data, False)


@router.get("/wishes/{month}/status")
def wishes_status(month: str, u: Manager, db: DB):
    valid_month(month)
    prefs = {p.employee_id: p for p in db.scalars(select(MonthlyPreference).where(MonthlyPreference.month == month))}
    counts: dict[int, dict[str, int]] = {}
    for w in db.scalars(select(ScheduleWish).where(ScheduleWish.month == month, ScheduleWish.kind.in_(wsvc.DAY_KINDS))):
        counts.setdefault(w.employee_id, {}).setdefault(w.kind, 0)
        counts[w.employee_id][w.kind] += 1
    ctx = load_context(db, month)
    marked: dict[int, float] = {}
    for sw in db.scalars(select(ShiftWish).where(ShiftWish.month == month)):
        st = ctx.shift_types.get(sw.shift_type_id)
        if st and st.active:
            counts.setdefault(sw.employee_id, {}).setdefault("shift", 0)
            counts[sw.employee_id]["shift"] += 1
            marked[sw.employee_id] = marked.get(sw.employee_id, 0) + st.duration_minutes / 60
    multiplier = float(ctx.rules.get("wish_hours_multiplier", 1.5))
    out = []
    for e in db.scalars(select(Employee).where(Employee.active).order_by(Employee.name)):
        p = prefs.get(e.id)
        hours = wsvc.hours_summary(ctx.frames[e.id].target, multiplier, marked.get(e.id, 0.0))
        out.append({"employee_id": e.id, "name": e.name, "job": e.job, "submitted_at": p.submitted_at.isoformat() if p and p.submitted_at else None,
                    "counts": counts.get(e.id, {}), "overtime": bool(p and p.overtime), "max_hours": p.max_hours if p else 0, "hours": hours})
    return {**_window(db, month), "employees": out, "submitted": sum(1 for x in out if x["submitted_at"]), "total": len(out), "multiplier": multiplier}


# ---------------------------------------------------------------- legacy v0.1 endpoints (overtime preference only)
class LegacyPreference(BaseModel):
    overtime: bool
    max_hours: int = Field(ge=0, le=200)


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
    _, rules = cfg.current(db, "rules")
    err = wsvc.overtime_error(data.overtime, data.max_hours, rules)
    if err:
        fail(422, err)
    p = db.get(MonthlyPreference, (u.employee_id, month)) or MonthlyPreference(employee_id=u.employee_id, month=month)
    p.overtime, p.max_hours = data.overtime, data.max_hours if data.overtime else 0
    db.add(p)
    audit(db, u, "preference.save", month, "preference")
    return {"ok": True}
