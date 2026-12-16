"""Requests: absences, day-off, overtime, ideas, shift offers and the approval-based shift handover."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import aliased

from ..errors import RuleViolationError
from ..models import Assignment, Employee, MonthPlan, Position, ShiftType, WorkRequest
from ..security import DB, Auth, fail
from ..services.calendar import month_key
from ..services.context import ABSENCE_KINDS, load_context
from ..services.rules import HARD, RuleEngine
from .common import audit, get_or_404, month_plan, notify, notify_managers, valid_date
from .schedule import execute_handover

router = APIRouter(tags=["Kérelmek és műszakátadás"])

KIND_LABELS = {"vacation": "Szabadság", "day_off": "Szabadnap", "sick": "Betegszabadság", "absence": "Egyéb távollét",
               "shift_request": "Műszakigény", "overtime": "Túlóra", "swap": "Csereigény", "offer": "Műszakátadás", "idea": "Ötlet"}
STATUS_LABELS = {"approved": "jóváhagyva", "rejected": "elutasítva", "cancelled": "visszavonva", "awaiting_approval": "jóváhagyásra vár"}
OPEN = ("pending", "awaiting_approval")


class RequestIn(BaseModel):
    kind: str
    day: str | None = None
    end_day: str | None = None
    note: str = Field(default="", max_length=500)
    assignment_id: int | None = None


class Decision(BaseModel):
    status: Literal["approved", "rejected", "cancelled"]
    note: str = Field(default="", max_length=300)


def _row(r: WorkRequest, emp: Employee, target: Employee | None, a: Assignment | None, pos: Position | None, st: ShiftType | None,
         published: bool) -> dict:
    return {"id": r.id, "employee_id": r.employee_id, "employee": emp.name, "kind": r.kind, "kind_label": KIND_LABELS.get(r.kind, r.kind),
            "day": r.day.isoformat(), "end_day": r.end_day.isoformat(), "note": r.note, "status": r.status, "source": r.source,
            "assignment_id": r.assignment_id, "target_employee": r.target_employee, "target_name": target.name if target else None,
            "shift": st.code if st else None, "position_id": a.position_id if a else None, "position": pos.name if pos else None,
            "month_published": published, "created": r.created.isoformat(), "decided_at": r.decided_at.isoformat() if r.decided_at else None}


@router.get("/requests")
def list_requests(u: Auth, db: DB, kind: str | None = None):
    T = aliased(Employee)
    q = (select(WorkRequest, Employee, T, Assignment, Position, ShiftType)
         .join(Employee, Employee.id == WorkRequest.employee_id)
         .outerjoin(T, T.id == WorkRequest.target_employee)
         .outerjoin(Assignment, Assignment.id == WorkRequest.assignment_id)
         .outerjoin(Position, Position.id == Assignment.position_id)
         .outerjoin(ShiftType, ShiftType.id == Assignment.shift_type_id))
    if not u.is_manager:
        # own requests + open offers of colleagues (the shift market)
        q = q.where((WorkRequest.employee_id == u.employee_id) | ((WorkRequest.kind == "offer") & (WorkRequest.status == "pending"))
                    | (WorkRequest.target_employee == u.employee_id))
    if kind:
        q = q.where(WorkRequest.kind == kind)
    published = {p.month for p in db.scalars(select(MonthPlan).where(MonthPlan.published))}
    return [_row(*row, month_key(row[0].day) in published) for row in db.execute(q.order_by(WorkRequest.created.desc(), WorkRequest.id.desc()))]


@router.post("/requests", status_code=201)
def create_request(r: RequestIn, u: Auth, db: DB):
    if r.kind not in KIND_LABELS:
        fail(422, "Ismeretlen kérelemtípus.")
    if not u.employee_id:
        fail(409, "A fiókhoz nem tartozik munkavállaló.")
    if r.kind == "idea":
        if len(r.note.strip()) < 5:
            fail(422, "Írd le az ötletedet legalább néhány szóban (min. 5 karakter).")
        r.day = r.day or date.today().isoformat()
    if not r.day:
        fail(422, "Hibás adatok: Nap: kötelező mező")
    start, end = valid_date(r.day), valid_date(r.end_day or r.day)
    if end < start or (end - start).days > 366:
        fail(422, "Érvénytelen időszak.")
    plan = month_plan(db, month_key(start))
    if r.kind in ("shift_request", "day_off") and plan and plan.deadline and date.today() > plan.deadline:
        fail(409, "A kérelmi határidő lejárt.")
    assignment_id = None
    if r.kind in ("offer", "swap"):
        a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
        if not a or a.employee_id != u.employee_id or a.day != start or end != start:
            fail(422, "Válassz egy saját műszakot; a dátumnak egyeznie kell a műszak napjával.")
        if a.day < date.today():
            fail(409, "Elmúlt műszak nem adható át.")
        if db.scalars(select(WorkRequest).where(WorkRequest.assignment_id == a.id, WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(OPEN))).first():
            fail(409, "Erre a műszakra már van függő átadás vagy csereigény.")
        assignment_id = a.id
    req = WorkRequest(employee_id=u.employee_id, kind=r.kind, day=start, end_day=end, note=r.note, assignment_id=assignment_id)
    db.add(req)
    db.flush()
    audit(db, u, "request.create", f"#{req.id} {KIND_LABELS[r.kind]}", "request")
    return {"id": req.id}


@router.put("/requests/{id}")
def decide(id: int, d: Decision, u: Auth, db: DB):
    r = get_or_404(db, WorkRequest, id, "Kérelem nem található.")
    own = r.employee_id == u.employee_id
    if not u.is_manager and not (own and d.status == "cancelled"):
        fail(403, "Nem engedélyezett.")
    if r.status not in OPEN:
        fail(409, "A kérelem már lezárult.")
    if d.status == "approved" and r.kind in ABSENCE_KINDS:
        clash = db.scalars(select(Assignment.day).where(Assignment.employee_id == r.employee_id, Assignment.day >= r.day,
                                                        Assignment.day <= r.end_day).order_by(Assignment.day)).all()
        if clash:
            fail(409, "A munkatársnak műszakja van ezeken a napokon: " + ", ".join(x.isoformat() for x in clash)
                 + ". Előbb töröld vagy add át ezeket a műszakokat.")
    result = {"ok": True}
    if r.kind == "offer" and d.status == "approved":
        if r.status != "awaiting_approval" or not r.target_employee:
            fail(409, "Az átadás jóváhagyásához előbb egy kollégának át kell vennie a felajánlott műszakot.")
        a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
        if not a or a.employee_id != r.employee_id:
            fail(409, "A műszak időközben megváltozott, az átadás nem hajtható végre.")
        result = execute_handover(db, u, a, r.target_employee, f"Műszakátadás (kérelem #{r.id})")
    elif r.kind == "swap" and d.status == "approved":
        fail(409, "Csereigény jóváhagyásához használd a műszak átadását (Műszakpiac) vagy az átosztást a beosztásszerkesztőben.")
    r.status, r.decided_by, r.decided_at = d.status, u.id, datetime.now().replace(microsecond=0)
    if not own:
        period = r.day.isoformat() if r.end_day == r.day else f"{r.day} – {r.end_day}"
        notify(db, r.employee_id, f"Kérelem {STATUS_LABELS[d.status]}: {KIND_LABELS.get(r.kind, r.kind)}, {period}" + (f" – {d.note}" if d.note else ""))
    if r.kind == "offer" and r.target_employee and d.status != "approved":
        notify(db, r.target_employee, f"A(z) {r.day} műszak átvétele {STATUS_LABELS[d.status]}.")
    audit(db, u, "request." + d.status, f"#{id} {KIND_LABELS.get(r.kind, r.kind)}", "request", {"note": d.note})
    return result


@router.post("/offers/{id}/claim")
def claim(id: int, u: Auth, db: DB):
    """Take over an offered shift. Draft month: immediate; published month: waits for manager approval."""
    r = db.get(WorkRequest, id)
    if not r or r.kind != "offer" or r.status != "pending" or r.employee_id == u.employee_id or not u.employee_id:
        fail(409, "Nem átvehető felajánlás.")
    a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
    if not a or a.employee_id != r.employee_id:
        fail(409, "A műszak már nem elérhető.")
    # validate the receiver: competency, hours, rest time, conflicts (excluding the shift being handed over)
    ctx = load_context(db, a.month)
    item = ctx.make_item(u.employee_id, a.day, a.shift_type_id, a.position_id, id=a.id, station=a.station)
    hard = [v for v in RuleEngine(ctx).check_change(item, {a.id}) if v.severity == HARD]
    if hard:
        raise RuleViolationError("A műszakot nem veheted át: " + hard[0].message, [v.dict() for v in hard])
    plan = month_plan(db, a.month)
    r.target_employee = u.employee_id
    if plan and plan.published:
        r.status = "awaiting_approval"
        notify(db, r.employee_id, f"{ctx.employees[u.employee_id].name} átvenné a(z) {a.day} műszakodat – vezetői jóváhagyásra vár.")
        notify_managers(db, f"Műszakátadás jóváhagyásra vár: {a.day}, {ctx.employees[r.employee_id].name} → {ctx.employees[u.employee_id].name}.")
        audit(db, u, "offer.claim", f"#{id} (jóváhagyásra vár)", "request")
        return {"status": "awaiting_approval"}
    result = execute_handover(db, u, a, u.employee_id, f"Átvett műszak (kérelem #{r.id})")
    r.status, r.decided_at = "approved", datetime.now().replace(microsecond=0)
    audit(db, u, "offer.claim", f"#{id}", "request")
    return {"status": "approved", **result}

