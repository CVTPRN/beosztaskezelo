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
from ..services import hours as hoursvc
from ..services import versions as versvc
from ..services import wishes as wsvc
from ..services.context import ABSENCE_KINDS, ShiftItem, load_context
from ..services.rules import HARD, RuleEngine
from .common import audit, cancel_open_requests, get_or_404, month_plan, notify, notify_managers, valid_date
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
    target_assignment_id: int | None = None


class Decision(BaseModel):
    status: Literal["approved", "rejected", "cancelled"]
    note: str = Field(default="", max_length=300)


def _row(r: WorkRequest, emp: Employee, target: Employee | None, a: Assignment | None, pos: Position | None, st: ShiftType | None,
         published: bool, targets: dict[int, dict] | None = None) -> dict:
    return {"id": r.id, "employee_id": r.employee_id, "employee": emp.name, "kind": r.kind, "kind_label": KIND_LABELS.get(r.kind, r.kind),
            "day": r.day.isoformat(), "end_day": r.end_day.isoformat(), "note": r.note, "status": r.status, "source": r.source,
            "assignment_id": r.assignment_id, "target_employee": r.target_employee, "target_name": target.name if target else None,
            "shift": st.code if st else None, "position_id": a.position_id if a else None, "position": pos.name if pos else None,
            "month_published": published, "created": r.created.isoformat(), "decided_at": r.decided_at.isoformat() if r.decided_at else None,
            "target_assignment_id": r.target_assignment_id, "target_shift": (targets or {}).get(r.target_assignment_id)}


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
    rows = db.execute(q.order_by(WorkRequest.created.desc(), WorkRequest.id.desc())).all()
    tids = {r[0].target_assignment_id for r in rows if r[0].target_assignment_id}
    targets = {}
    if tids:
        for ta, tpos, tst in db.execute(select(Assignment, Position, ShiftType).join(Position, Position.id == Assignment.position_id)
                                        .join(ShiftType, ShiftType.id == Assignment.shift_type_id).where(Assignment.id.in_(tids))):
            targets[ta.id] = {"day": ta.day.isoformat(), "shift": tst.code, "position": tpos.name}
    return [_row(*row, month_key(row[0].day) in published, targets) for row in rows]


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
    assignment_id = target_assignment_id = target_employee = None
    if r.kind == "swap":
        a, b = _swap_pair(db, u.employee_id, r.assignment_id, r.target_assignment_id)
        _validate_swap(db, a, b)
        assignment_id, target_assignment_id, target_employee = a.id, b.id, b.employee_id
        start = end = a.day
    elif r.kind == "offer":
        a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
        if not a or a.employee_id != u.employee_id or a.day != start or end != start:
            fail(422, "Válassz egy saját műszakot; a dátumnak egyeznie kell a műszak napjával.")
        if a.day < date.today():
            fail(409, "Elmúlt műszak nem adható át.")
        if db.scalars(select(WorkRequest).where((WorkRequest.assignment_id == a.id) | (WorkRequest.target_assignment_id == a.id),
                                                WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(OPEN))).first():
            fail(409, "Erre a műszakra már van függő átadás vagy csereigény.")
        assignment_id = a.id
    req = WorkRequest(employee_id=u.employee_id, kind=r.kind, day=start, end_day=end, note=r.note, assignment_id=assignment_id,
                      target_assignment_id=target_assignment_id, target_employee=target_employee)
    db.add(req)
    db.flush()
    if r.kind == "swap":
        b = db.get(Assignment, target_assignment_id)
        notify(db, target_employee, f"{_name(db, u.employee_id)} műszakcserét kezdeményezett: az ő {start} műszakja a te {b.day} műszakodért. "
                                    "Elfogadás után vezetői jóváhagyásra kerül (Kérelmek).")
    if r.kind in ABSENCE_KINDS:
        wsvc.purge_for_range(db, u.employee_id, start, end)  # a requested absence blocks the marked shifts of those days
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
        result = execute_handover(db, u, a, r.target_employee, f"Műszakátadás (kérelem #{r.id})", request_id=r.id)
    elif r.kind == "swap" and d.status == "approved":
        if not r.target_assignment_id:
            fail(409, "Ehhez a (régi típusú) csereigényhez nincs kiválasztva a kolléga műszakja; rendezd átosztással a beosztásszerkesztőben.")
        if r.status != "awaiting_approval":
            fail(409, "A csere jóváhagyásához előbb a kollégának el kell fogadnia a cserét.")
        result = execute_swap(db, u, r)
    if d.status == "approved" and r.kind in ABSENCE_KINDS:
        wsvc.purge_for_range(db, r.employee_id, r.day, r.end_day)
    r.status, r.decided_by, r.decided_at = d.status, u.id, datetime.now().replace(microsecond=0)
    if not own:
        period = r.day.isoformat() if r.end_day == r.day else f"{r.day} – {r.end_day}"
        notify(db, r.employee_id, f"Kérelem {STATUS_LABELS[d.status]}: {KIND_LABELS.get(r.kind, r.kind)}, {period}" + (f" – {d.note}" if d.note else ""))
    if r.kind == "offer" and r.target_employee and d.status != "approved":
        notify(db, r.target_employee, f"A(z) {r.day} műszak átvétele {STATUS_LABELS[d.status]}.")
    if r.kind == "swap" and r.target_employee and r.target_employee != u.employee_id:
        notify(db, r.target_employee, f"A(z) {r.day} műszakcsere {STATUS_LABELS[d.status]}.")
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
    result = execute_handover(db, u, a, u.employee_id, f"Átvett műszak (kérelem #{r.id})", request_id=r.id)
    r.status, r.decided_at = "approved", datetime.now().replace(microsecond=0)
    audit(db, u, "offer.claim", f"#{id}", "request")
    return {"status": "approved", **result}



# ---------------------------------------------------------------- two-sided shift swap (published months, manager approval)
def _name(db, employee_id: int | None) -> str:
    e = db.get(Employee, employee_id) if employee_id else None
    return e.name if e else "?"


def _swap_pair(db, employee_id: int, own_id: int | None, other_id: int | None) -> tuple[Assignment, Assignment]:
    a = db.get(Assignment, own_id) if own_id else None
    b = db.get(Assignment, other_id) if other_id else None
    if not a or a.employee_id != employee_id:
        fail(422, "Válassz egy saját műszakot a cseréhez.")
    if not b:
        fail(422, "Válaszd ki a kolléga műszakját, amelyre cserélnél.")
    if b.employee_id == employee_id:
        fail(422, "Saját műszakodra nem cserélhetsz.")
    if a.month != b.month:
        fail(422, "Csak ugyanazon hónap műszakjai cserélhetők.")
    plan = month_plan(db, a.month)
    if not (plan and plan.published):
        fail(409, "Műszakcsere csak publikált beosztásban kezdeményezhető; tervezet módosítását kérd a vezetőtől.")
    if min(a.day, b.day) < date.today():
        fail(409, "Elmúlt műszak nem cserélhető.")
    if a.day == b.day and a.shift_type_id == b.shift_type_id:
        fail(422, "Ugyanabban a műszakban nincs mit cserélni; munkahely-módosítást a vezető végezhet.")
    if not (db.get(Employee, b.employee_id) and db.get(Employee, b.employee_id).active):
        fail(409, "A kolléga nem aktív munkavállaló.")
    if db.scalars(select(WorkRequest).where(WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(OPEN),
                                            WorkRequest.assignment_id.in_((a.id, b.id)) | WorkRequest.target_assignment_id.in_((a.id, b.id)))).first():
        fail(409, "Az egyik műszakra már van folyamatban lévő átadás vagy csere.")
    return a, b


def _validate_swap(db, a: Assignment, b: Assignment):
    ctx = load_context(db, a.month)
    hard = [v for v in RuleEngine(ctx).check_swap(ShiftItem.from_row(a), ShiftItem.from_row(b)) if v.severity == HARD]
    if hard:
        raise RuleViolationError("A csere sértené a munkarendi szabályokat: " + hard[0].message, [v.dict() for v in hard])
    return ctx


def execute_swap(db, u, r: WorkRequest) -> dict:
    a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
    b = db.get(Assignment, r.target_assignment_id) if r.target_assignment_id else None
    if not a or not b or a.employee_id != r.employee_id or b.employee_id != r.target_employee:
        fail(409, "A műszakok időközben megváltoztak, a csere nem hajtható végre.")
    ctx = _validate_swap(db, a, b)
    ea, eb = a.employee_id, b.employee_id
    before = [versvc.serialize(a), versvc.serialize(b)]
    cancel_open_requests(db, {a.id, b.id}, "a műszak cserében gazdát cserélt, a kérelem visszavonva.", keep_request=r.id)
    a.employee_id, b.employee_id = eb, ea
    a.source = b.source = "swap"
    db.flush()
    ctx = load_context(db, a.month)
    hoursvc.freeze_balances(db, ctx, {ea, eb})
    v = versvc.snapshot(db, a.month, "swap", f"Műszakcsere: {ctx.employees[ea].name} ({a.day}) ⇄ {ctx.employees[eb].name} ({b.day})", u.id, ctx.rules_version)
    audit(db, u, "assignment.swap", f"#{a.id} ⇄ #{b.id}", "assignment", {"before": before, "after": [versvc.serialize(a), versvc.serialize(b)],
                                                                         "version": v.number, "request": r.id})
    notify(db, ea, f"Műszakcsere jóváhagyva: a(z) {a.day} műszakod helyett a(z) {b.day} műszakot viszed.")
    notify(db, eb, f"Műszakcsere jóváhagyva: a(z) {b.day} műszakod helyett a(z) {a.day} műszakot viszed.")
    return {"ok": True, "version": v.number}


@router.get("/assignments/{id}/swap-candidates")
def swap_candidates(id: int, u: Auth, db: DB):
    """Colleagues' future shifts in the same (published) month that could be exchanged for this own shift without breaking a rule."""
    a = get_or_404(db, Assignment, id, "Műszak nem található.")
    if a.employee_id != u.employee_id:
        fail(403, "Csak saját műszakra kezdeményezhetsz cserét.")
    plan = month_plan(db, a.month)
    if not (plan and plan.published):
        fail(409, "Műszakcsere csak publikált beosztásban kezdeményezhető.")
    ctx = load_context(db, a.month)
    engine = RuleEngine(ctx)
    busy = set()
    for r in db.scalars(select(WorkRequest).where(WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(OPEN))):
        busy.update(x for x in (r.assignment_id, r.target_assignment_id) if x)
    mine = ShiftItem.from_row(a)
    today = date.today()
    out = []
    for b in ctx.assignments:
        if b.employee_id == a.employee_id or b.day < today or b.id in busy or (b.day == a.day and b.shift_type_id == a.shift_type_id):
            continue
        emp = ctx.employees.get(b.employee_id)
        if not emp or not emp.active or not ctx.eligible(a.employee_id, b.position_id) or not ctx.eligible(b.employee_id, a.position_id):
            continue
        if any(v.severity == HARD for v in engine.check_swap(mine, b)):
            continue
        st, pos = ctx.shift_types[b.shift_type_id], ctx.positions[b.position_id]
        out.append({"id": b.id, "day": b.day.isoformat(), "employee_id": b.employee_id, "employee": emp.name, "shift_type_id": b.shift_type_id,
                    "shift": st.code, "shift_name": st.name, "position": pos.name, "start_at": b.start.isoformat(), "end_at": b.end.isoformat()})
    out.sort(key=lambda x: (abs((date.fromisoformat(x["day"]) - a.day).days), x["day"], x["employee"]))
    return {"assignment_id": a.id, "candidates": out[:300], "total": len(out), "blocked": a.id in busy}


def _open_swap_for_target(db, id: int, u) -> WorkRequest:
    r = db.get(WorkRequest, id)
    if not r or r.kind != "swap" or r.status != "pending" or not u.employee_id or r.target_employee != u.employee_id:
        fail(409, "Nincs elfogadásra váró csere.")
    return r


@router.post("/swaps/{id}/accept")
def accept_swap(id: int, u: Auth, db: DB):
    r = _open_swap_for_target(db, id, u)
    a = db.get(Assignment, r.assignment_id) if r.assignment_id else None
    b = db.get(Assignment, r.target_assignment_id) if r.target_assignment_id else None
    if not a or not b or a.employee_id != r.employee_id or b.employee_id != u.employee_id:
        fail(409, "A műszakok időközben megváltoztak, a csere nem fogadható el.")
    _validate_swap(db, a, b)
    r.status = "awaiting_approval"
    notify(db, r.employee_id, f"{_name(db, u.employee_id)} elfogadta a műszakcserét ({a.day} ⇄ {b.day}) – vezetői jóváhagyásra vár.")
    notify_managers(db, f"Műszakcsere jóváhagyásra vár: {_name(db, r.employee_id)} ({a.day}) ⇄ {_name(db, u.employee_id)} ({b.day}).")
    audit(db, u, "swap.accept", f"#{id}", "request")
    return {"status": r.status}


@router.post("/swaps/{id}/decline")
def decline_swap(id: int, u: Auth, db: DB):
    r = _open_swap_for_target(db, id, u)
    r.status, r.decided_at = "rejected", datetime.now().replace(microsecond=0)
    notify(db, r.employee_id, f"{_name(db, u.employee_id)} nem fogadta el a(z) {r.day} műszakcserét.")
    audit(db, u, "swap.decline", f"#{id}", "request")
    return {"status": r.status}
