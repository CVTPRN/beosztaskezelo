"""Monthly schedule: editor operations, validation, versions, approval and publication."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from ..errors import RuleViolationError
from ..models import Assignment, Employee, MonthPlan, ScheduleVersion, ScheduleWish, ShiftType, ShiftWish, User, WorkRequest
from ..security import DB, Admin, Auth, CurrentUser, Manager, fail
from ..services import hours as hoursvc
from ..services import versions as versvc
from ..services.calendar import month_key
from ..services.context import PlanningContext, ShiftItem, load_context
from ..services.rules import HARD, RuleEngine, summarize
from ..services.ics import Locations
from .common import audit, cancel_open_requests, ensure_draft, get_or_404, month_plan, notify, touch_draft, valid_date, valid_month

router = APIRouter(tags=["Beosztás"])


# ---------------------------------------------------------------- serialization
def assignment_dict(a: Assignment, ctx: PlanningContext) -> dict:
    emp, pos, st = ctx.employees.get(a.employee_id), ctx.positions.get(a.position_id), ctx.shift_types.get(a.shift_type_id)
    return {"id": a.id, "day": a.day.isoformat(), "employee_id": a.employee_id, "employee": emp.name if emp else "?",
            "position_id": a.position_id, "position": pos.name if pos else "?", "position_code": pos.code if pos else "?",
            "shift_type_id": a.shift_type_id, "shift": st.code if st else "?", "station": a.station,
            "start_at": a.start_at.isoformat(), "end_at": a.end_at.isoformat(), "hours": a.minutes / 60, "is_night": a.is_night,
            "locked": a.locked, "source": a.source, "note": a.note, "updated_at": (a.updated or a.created).isoformat() if a.created else None}


def plan_dict(plan: MonthPlan | None, month: str) -> dict:
    if not plan:
        return {"month": month, "published": False, "deadline": None, "approved": False, "approved_at": None, "published_at": None, "publish_note": ""}
    return {"month": month, "published": plan.published, "deadline": plan.deadline.isoformat() if plan.deadline else None,
            "approved": plan.approved_at is not None, "approved_at": plan.approved_at.isoformat() if plan.approved_at else None,
            "published_at": plan.published_at.isoformat() if plan.published_at else None, "publish_note": plan.publish_note}


def day_info(ctx: PlanningContext) -> list[dict]:
    return [{"date": d.isoformat(), "weekday": d.weekday(), "weekend": d.weekday() >= 5, "holiday": ctx.cal.holidays.get(d),
             "working_day": ctx.cal.is_working_day(d)} for d in ctx.days]


def month_rows(db, month: str) -> list[Assignment]:
    return db.scalars(select(Assignment).where(Assignment.month == month).order_by(Assignment.day, Assignment.employee_id)).all()


# ---------------------------------------------------------------- read
@router.get("/schedule")
def schedule(month: str, u: Auth, db: DB):
    valid_month(month)
    ctx = load_context(db, month)
    plan = month_plan(db, month)
    visible = u.is_manager or (plan and plan.published)
    rows = month_rows(db, month) if visible else []
    out = {"month": plan_dict(plan, month), "days": day_info(ctx), "assignments": [assignment_dict(a, ctx) for a in rows],
           "hours": sum(a.minutes for a in rows) / 60, "rules_version": ctx.rules_version}
    if u.is_manager:
        engine = RuleEngine(ctx)
        out["coverage"] = engine.coverage()
        out["hours_by_employee"] = hoursvc.account_all(ctx)
        # one entry per employee-day: a day-level wish (off/leave) wins, otherwise the marked shift types
        merged: dict[tuple[int, str], dict] = {}
        for sw in db.scalars(select(ShiftWish).where(ShiftWish.month == month).order_by(ShiftWish.shift_type_id)):
            e = merged.setdefault((sw.employee_id, sw.day.isoformat()), {"employee_id": sw.employee_id, "day": sw.day.isoformat(), "kind": "shift",
                                                                          "shift_type_id": sw.shift_type_id, "shift_type_ids": []})
            e["shift_type_ids"].append(sw.shift_type_id)
        for w in db.scalars(select(ScheduleWish).where(ScheduleWish.month == month, ScheduleWish.kind.in_(("off", "leave")))):
            merged[(w.employee_id, w.day.isoformat())] = {"employee_id": w.employee_id, "day": w.day.isoformat(), "kind": w.kind,
                                                          "shift_type_id": None, "shift_type_ids": []}
        out["wishes"] = list(merged.values())
        out["absences"] = [{"employee_id": eid, "day": d.isoformat(), "kind": k} for eid, ds in ctx.absences.items() for d, k in ds.items()
                           if ctx.first <= d <= ctx.last]
    return out


@router.get("/my-assignments")
def my_assignments(month: str, u: Auth, db: DB):
    valid_month(month)
    if not u.employee_id:
        return []
    plan = month_plan(db, month)
    ctx = load_context(db, month)
    rows = db.scalars(select(Assignment).where(Assignment.month == month, Assignment.employee_id == u.employee_id).order_by(Assignment.day)).all()
    pending = set()
    for r in db.scalars(select(WorkRequest).where(WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(("pending", "awaiting_approval")))):
        pending.update(x for x in (r.assignment_id, r.target_assignment_id) if x)
    loc = Locations(db)
    return [{**assignment_dict(a, ctx), "published": bool(plan and plan.published), "offered": a.id in pending,
             "location": loc.text(a.position_id, a.station)} for a in rows]


@router.get("/schedule/{month}/issues")
def issues(month: str, u: Manager, db: DB):
    valid_month(month)
    ctx = load_context(db, month)
    engine = RuleEngine(ctx)
    vs = engine.validate_month()
    return {"summary": summarize(vs), "violations": [v.dict() for v in vs]}


@router.get("/schedule/{month}/hours")
def month_hours(month: str, u: Manager, db: DB):
    valid_month(month)
    ctx = load_context(db, month)
    return hoursvc.account_all(ctx)


@router.get("/my-hours")
def my_hours(month: str, u: Auth, db: DB):
    valid_month(month)
    if not u.employee_id:
        return None
    ctx = load_context(db, month)
    plan = month_plan(db, month)
    items = ctx.assignments if (plan and plan.published) else [x for x in ctx.assignments if x.employee_id == u.employee_id]
    return hoursvc.account(ctx, u.employee_id, items)


# ---------------------------------------------------------------- editing
class AssignmentIn(BaseModel):
    day: str
    employee_id: int
    position_id: int
    shift_type_id: int | None = None
    shift: str | None = Field(default=None, max_length=8, description="shift code, alternative to shift_type_id")
    station: str | None = Field(default=None, max_length=40)
    note: str = Field(default="", max_length=300)
    locked: bool = False


class AssignmentPatch(BaseModel):
    day: str | None = None
    employee_id: int | None = None
    position_id: int | None = None
    shift_type_id: int | None = None
    station: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=300)
    locked: bool | None = None


def _shift_id(db, data) -> int:
    if data.shift_type_id:
        return data.shift_type_id
    if data.shift:
        st = db.scalars(select(ShiftType).where(ShiftType.code == data.shift)).first()
        if st:
            return st.id
    fail(422, "Hibás adatok: Műszak: kötelező mező")


def _raise_hard(violations, message="A módosítás sérti a kötelező szabályokat.") -> None:
    hard = [v.dict() for v in violations if v.severity == HARD]
    if hard:
        raise RuleViolationError(message + " " + hard[0]["message"], hard)


def _validated_item(ctx: PlanningContext, employee_id: int, day: date, shift_type_id: int, position_id: int, station: str | None,
                    exclude: set[int], item_id: int | None = None, locked: bool = False):
    if shift_type_id not in ctx.shift_types or not ctx.shift_types[shift_type_id].active:
        fail(422, "Ismeretlen vagy inaktív műszaktípus.")
    if position_id not in ctx.positions:
        fail(422, "Ismeretlen pozíció.")
    if employee_id not in ctx.employees:
        fail(404, "Ismeretlen munkatárs.")
    item = ctx.make_item(employee_id, day, shift_type_id, position_id, id=item_id, locked=locked, station=station)
    vs = RuleEngine(ctx).check_change(item, exclude)
    _raise_hard(vs)
    return item, [v.dict() for v in vs if v.severity != HARD]


def _store(a: Assignment, item: ShiftItem) -> None:
    a.employee_id, a.day, a.month, a.position_id, a.shift_type_id = item.employee_id, item.day, month_key(item.day), item.position_id, item.shift_type_id
    a.start_at, a.end_at, a.minutes, a.is_night, a.station = item.start, item.end, item.minutes, item.is_night, item.station


@router.post("/assignments/validate")
def validate_assignment(data: AssignmentIn, u: Manager, db: DB, exclude_id: int | None = None):
    day = valid_date(data.day)
    ctx = load_context(db, month_key(day))
    st = _shift_id(db, data)
    item = ctx.make_item(data.employee_id, day, st, data.position_id, station=data.station)
    vs = RuleEngine(ctx).check_change(item, {exclude_id} if exclude_id else set())
    return {"ok": not any(v.severity == HARD for v in vs), "violations": [v.dict() for v in vs]}


@router.post("/assignments", status_code=201)
def add_assignment(data: AssignmentIn, u: Manager, db: DB):
    day = valid_date(data.day)
    month = month_key(day)
    touch_draft(db, month)
    ctx = load_context(db, month)
    item, warnings = _validated_item(ctx, data.employee_id, day, _shift_id(db, data), data.position_id, data.station, set(), locked=data.locked)
    a = Assignment(locked=data.locked, source="manual", note=data.note)
    _store(a, item)
    db.add(a)
    db.flush()
    audit(db, u, "assignment.create", f"#{a.id} {day} {ctx.employees[a.employee_id].name}", "assignment", versvc.serialize(a))
    return {"id": a.id, "warnings": warnings}


@router.patch("/assignments/{id}")
def patch_assignment(id: int, data: AssignmentPatch, u: Manager, db: DB):
    a = get_or_404(db, Assignment, id, "Műszak nem található.")
    touch_draft(db, a.month)
    moves = {k for k, v in data.model_dump(exclude_unset=True).items() if k not in ("note", "locked") and v is not None}
    if a.locked and moves and data.locked is not False:
        fail(409, "Zárolt műszak nem módosítható. Előbb oldd fel a zárolást.")
    before = versvc.serialize(a)
    warnings = []
    if moves:
        day = valid_date(data.day) if data.day else a.day
        if month_key(day) != a.month:
            fail(422, "A műszak csak ugyanazon a hónapon belül helyezhető át.")
        ctx = load_context(db, a.month)
        item, warnings = _validated_item(ctx, data.employee_id or a.employee_id, day, data.shift_type_id or a.shift_type_id,
                                         data.position_id or a.position_id, data.station if "station" in data.model_fields_set else a.station, {a.id}, a.id)
        _store(a, item)
        a.source = "manual"
    if data.note is not None:
        a.note = data.note
    if data.locked is not None:
        a.locked = data.locked
    db.flush()
    action = "assignment.lock" if moves == set() and data.locked is not None else "assignment.update"
    audit(db, u, action, f"#{a.id} {a.day}", "assignment", {"before": before, "after": versvc.serialize(a)})
    return {"id": a.id, "warnings": warnings}


@router.delete("/assignments/{id}")
def delete_assignment(id: int, u: Manager, db: DB):
    a = get_or_404(db, Assignment, id, "Műszak nem található.")
    touch_draft(db, a.month)
    if a.locked:
        fail(409, "Zárolt műszak nem törölhető. Előbb oldd fel a zárolást.")
    cancel_open_requests(db, {id}, "a műszakot törölték, a kérelem visszavonva.")
    audit(db, u, "assignment.delete", f"#{id} {a.day}", "assignment", versvc.serialize(a))
    db.delete(a)
    return {"ok": True}


class LockIn(BaseModel):
    locked: bool
    ids: list[int] = Field(default_factory=list, max_length=2000)


@router.post("/schedule/{month}/lock")
def lock_many(month: str, data: LockIn, u: Manager, db: DB):
    valid_month(month)
    touch_draft(db, month)
    q = select(Assignment).where(Assignment.month == month)
    if data.ids:
        q = q.where(Assignment.id.in_(data.ids))
    n = 0
    for a in db.scalars(q):
        a.locked = data.locked
        n += 1
    audit(db, u, "assignment.lock_many", f"{month}: {n} műszak {'zárolva' if data.locked else 'feloldva'}", "assignment")
    return {"count": n}


# ---------------------------------------------------------------- manager reassignment (works in published months)
class ReassignIn(BaseModel):
    employee_id: int
    note: str = Field(default="", max_length=300)


def execute_handover(db, u: CurrentUser, a: Assignment, to_employee: int, reason: str, request_id: int | None = None) -> dict:
    """Move one shift to another employee after full validation; new version + audit + balances. Caller owns the transaction."""
    plan = month_plan(db, a.month, create=True)
    if not plan.published:
        touch_draft(db, a.month)
    ctx = load_context(db, a.month)
    item, warnings = _validated_item(ctx, to_employee, a.day, a.shift_type_id, a.position_id, a.station, {a.id}, a.id, a.locked)
    from_employee = a.employee_id
    before = versvc.serialize(a)
    cancel_open_requests(db, {a.id}, "a műszak gazdát cserélt, a kérelem visszavonva.", keep_request=request_id)
    a.employee_id = to_employee
    a.source = "handover"
    a.note = (reason or a.note)[:300]
    db.flush()
    if plan.published:
        ctx = load_context(db, a.month)
        hoursvc.freeze_balances(db, ctx, {from_employee, to_employee})
    v = versvc.snapshot(db, a.month, "handover", f"Műszakátadás: {a.day} {ctx.employees[from_employee].name} → {ctx.employees[to_employee].name}", u.id, ctx.rules_version)
    audit(db, u, "assignment.handover", f"#{a.id} {a.day}: {ctx.employees[from_employee].name} → {ctx.employees[to_employee].name}", "assignment",
          {"before": before, "after": versvc.serialize(a), "version": v.number})
    notify(db, from_employee, f"A(z) {a.day} műszakod átkerült: {ctx.employees[to_employee].name}.")
    notify(db, to_employee, f"Új műszakot kaptál műszakátadással: {a.day}, {ctx.positions[a.position_id].name}.")
    return {"id": a.id, "version": v.number, "warnings": warnings}


@router.post("/assignments/{id}/reassign")
def reassign(id: int, data: ReassignIn, u: Manager, db: DB):
    a = get_or_404(db, Assignment, id, "Műszak nem található.")
    if data.employee_id == a.employee_id:
        fail(422, "A műszak már ehhez a munkatárshoz tartozik.")
    return execute_handover(db, u, a, data.employee_id, data.note)


# ---------------------------------------------------------------- versions
class VersionIn(BaseModel):
    label: str = Field(default="Kézi mentés", max_length=200)


def _version_dict(v: ScheduleVersion, author: str | None) -> dict:
    return {"id": v.id, "month": v.month, "number": v.number, "kind": v.kind, "label": v.label, "created": v.created.isoformat(),
            "author": author or "rendszer", "assignments": len(v.data), "rules_version": v.rules_version}


@router.get("/schedule/{month}/versions")
def versions(month: str, u: Manager, db: DB):
    valid_month(month)
    rows = db.execute(select(ScheduleVersion, User.username).outerjoin(User, User.id == ScheduleVersion.author_id)
                      .where(ScheduleVersion.month == month).order_by(ScheduleVersion.number.desc())).all()
    return [_version_dict(v, name) for v, name in rows]


@router.post("/schedule/{month}/versions", status_code=201)
def save_version(month: str, data: VersionIn, u: Manager, db: DB):
    valid_month(month)
    v = versvc.snapshot(db, month, "snapshot", data.label, u.id)
    audit(db, u, "schedule.version", f"{month} v{v.number}", "schedule_version")
    return {"id": v.id, "number": v.number}


@router.get("/versions/{id}")
def version_detail(id: int, u: Manager, db: DB):
    v = get_or_404(db, ScheduleVersion, id, "A verzió nem található.")
    current = [versvc.serialize(a) for a in month_rows(db, v.month)]
    return {**_version_dict(v, None), "data": v.data, "diff_to_current": versvc.diff(v.data, current)}


@router.post("/versions/{id}/restore")
def restore_version(id: int, u: Manager, db: DB):
    v = get_or_404(db, ScheduleVersion, id, "A verzió nem található.")
    touch_draft(db, v.month)
    versvc.snapshot(db, v.month, "snapshot", f"Automatikus mentés a v{v.number} visszaállítása előtt", u.id)
    count = versvc.restore(db, v)
    ctx = load_context(db, v.month)
    hard = [x for x in RuleEngine(ctx).validate_month() if x.severity == HARD and x.code != "shortage"]
    if hard:
        db.rollback()
        raise RuleViolationError("A verzió a jelenlegi szabályok és adatok mellett nem állítható vissza: " + hard[0].message, [x.dict() for x in hard[:100]])
    nv = versvc.snapshot(db, v.month, "restore", f"Visszaállítva: v{v.number}", u.id, ctx.rules_version)
    audit(db, u, "schedule.restore", f"{v.month} v{v.number} → v{nv.number}", "schedule_version")
    return {"restored": count, "version": nv.number}


# ---------------------------------------------------------------- approval and publication
class MonthState(BaseModel):
    published: bool | None = None
    deadline: str | None = None
    override_reason: str | None = Field(default=None, max_length=500)


class ApproveIn(BaseModel):
    note: str = Field(default="", max_length=500)
    override_reason: str | None = Field(default=None, max_length=500)


OVERRIDE_PREFIX = "Hiányos beosztás kivételes engedélyezése: "


def _check_publishable(ctx: PlanningContext, u: CurrentUser, override_reason: str | None) -> str:
    vs = RuleEngine(ctx).validate_month()
    hard = [v for v in vs if v.severity == HARD and v.code != "shortage"]
    if hard:
        raise RuleViolationError(f"{len(hard)} kötelező szabálysértés miatt nem hagyható jóvá / publikálható. {hard[0].message}", [v.dict() for v in hard[:200]])
    shortages = [v for v in vs if v.code == "shortage"]
    if shortages:
        if not (u.is_admin and override_reason and len(override_reason.strip()) >= 10):
            raise RuleViolationError(
                f"A beosztás hiányos ({len(shortages)} műszakban nincs meg a minimumlétszám), normál módon nem publikálható. "
                "Kivételes esetben adminisztrátor legalább 10 karakteres indoklással engedélyezheti.", [v.dict() for v in shortages[:200]])
        return OVERRIDE_PREFIX + override_reason.strip()
    return ""


@router.post("/months/{month}/approve")
def approve(month: str, data: ApproveIn, u: Manager, db: DB):
    valid_month(month)
    plan = ensure_draft(db, month)
    ctx = load_context(db, month)
    note = _check_publishable(ctx, u, data.override_reason)
    plan.approved_at, plan.approved_by, plan.approval_note = datetime.now().replace(microsecond=0), u.id, (note or data.note)[:500]
    v = versvc.snapshot(db, month, "approval", "Jóváhagyott tervezet", u.id, ctx.rules_version)
    audit(db, u, "month.approve", f"{month} v{v.number}", "month", {"override": bool(note)})
    return {"ok": True, "version": v.number}


@router.put("/months/{month}")
def month_state(month: str, s: MonthState, u: Manager, db: DB):
    valid_month(month)
    plan = month_plan(db, month, create=True)
    if "deadline" in s.model_fields_set:
        plan.deadline = valid_date(s.deadline) if s.deadline else None
        audit(db, u, "month.deadline", f"{month}: {s.deadline or '—'}", "month")
    if s.published is True and not plan.published:
        ctx = load_context(db, month)
        approved_override = plan.approved_at is not None and plan.approval_note.startswith(OVERRIDE_PREFIX)
        reason = s.override_reason or (plan.approval_note[len(OVERRIDE_PREFIX):] if approved_override else None)
        note = _check_publishable(ctx, u, reason)
        if plan.approved_at is None:
            if note:
                fail(409, "Hiányos beosztás csak előzetes, indokolt jóváhagyás után publikálható.")
            plan.approved_at, plan.approved_by = datetime.now().replace(microsecond=0), u.id  # approve + publish in one step
        plan.published, plan.published_at, plan.published_by, plan.publish_note = True, datetime.now(), u.id, note or plan.approval_note
        hoursvc.freeze_balances(db, ctx)
        v = versvc.snapshot(db, month, "publish", "Publikált beosztás", u.id, ctx.rules_version)
        audit(db, u, "month.publish", f"{month} v{v.number}", "month", {"override": bool(note)})
        for e in db.scalars(select(Employee).where(Employee.active)):
            notify(db, e.id, f"Publikálták a(z) {month} havi beosztást.")
    elif s.published is False and plan.published:
        if not u.is_admin:
            fail(403, "Publikált beosztást csak adminisztrátor állíthat vissza tervezetre.")
        plan.published, plan.approved_at = False, None
        audit(db, u, "month.draft", month, "month")
    return plan_dict(plan, month)


@router.delete("/schedule/{month}/assignments")
def clear_month(month: str, u: Admin, db: DB, keep_locked: bool = True):
    """Delete the month's (unlocked) assignments – draft only. A snapshot is saved first."""
    valid_month(month)
    touch_draft(db, month)
    versvc.snapshot(db, month, "snapshot", "Automatikus mentés törlés előtt", u.id)
    q = delete(Assignment).where(Assignment.month == month)
    if keep_locked:
        q = q.where(Assignment.locked.is_(False))
    n = db.execute(q).rowcount
    audit(db, u, "schedule.clear", f"{month}: {n} műszak törölve", "schedule")
    return {"deleted": n}

