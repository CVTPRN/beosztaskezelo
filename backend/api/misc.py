"""Overview summary, notifications, documents, devices, evaluations, audit log."""
from __future__ import annotations

from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update

from ..models import (
    Acknowledgement, Assignment, AuditEntry, Device, Document, Employee, Evaluation, MonthlyPreference, MonthPlan, Notification, User, WorkRequest,
)
from ..security import DB, Admin, Auth, Manager, fail
from ..services.context import load_context
from ..services.hours import account
from .common import audit, get_or_404, month_plan, valid_month

router = APIRouter(tags=["Áttekintés, értesítések, dokumentumok"])


def _unacknowledged(db, user_id: int) -> int:
    latest: dict[str, Document] = {}
    for d in db.scalars(select(Document)):
        if d.title not in latest or d.version > latest[d.title].version:
            latest[d.title] = d
    acked = set(db.scalars(select(Acknowledgement.document_id).where(Acknowledgement.user_id == user_id)))
    return sum(1 for d in latest.values() if d.id not in acked)


@router.get("/summary")
def summary(month: str, u: Auth, db: DB):
    valid_month(month)
    plan = month_plan(db, month)
    eid = u.employee_id
    count = lambda q: db.scalar(q) or 0  # noqa: E731
    res = {
        "month": {"month": month, "published": bool(plan and plan.published), "approved": bool(plan and plan.approved_at),
                  "deadline": plan.deadline.isoformat() if plan and plan.deadline else None},
        "unread": count(select(func.count()).select_from(Notification).where(Notification.employee_id == eid, Notification.read.is_(False))) if eid else 0,
        "unacknowledged": _unacknowledged(db, u.id),
        "open_offers": count(select(func.count()).select_from(WorkRequest).where(WorkRequest.kind == "offer", WorkRequest.status == "pending",
                                                                                 WorkRequest.employee_id != (eid or 0))),
        "my_pending": count(select(func.count()).select_from(WorkRequest).where(WorkRequest.employee_id == eid, WorkRequest.status.in_(("pending", "awaiting_approval")))) if eid else 0,
        "swap_invites": count(select(func.count()).select_from(WorkRequest).where(WorkRequest.kind == "swap", WorkRequest.status == "pending",
                                                                                  WorkRequest.target_employee == eid)) if eid else 0,
        "broken_devices": count(select(func.count()).select_from(Device).where(Device.working.is_(False))),
        "upcoming_deadline": None,
    }
    nxt = db.scalars(select(MonthPlan).where(MonthPlan.deadline >= date.today()).order_by(MonthPlan.deadline).limit(1)).first()
    if nxt:
        res["upcoming_deadline"] = {"month": nxt.month, "deadline": nxt.deadline.isoformat()}
    if eid:
        mine = db.scalars(select(Assignment).where(Assignment.employee_id == eid, Assignment.month == month)).all()
        ctx = load_context(db, month)
        acc = account(ctx, eid, [x for x in ctx.assignments if x.employee_id == eid])
        pref = db.get(MonthlyPreference, (eid, month))
        res.update({"my_shifts": len(mine), "my_hours": acc["planned"], "my_limit": acc["target"], "my_frame": acc,
                    "wishes_submitted": bool(pref and pref.submitted_at)})
    else:
        res.update({"my_shifts": 0, "my_hours": 0, "my_limit": 0, "my_frame": None, "wishes_submitted": False})
    if u.is_manager:
        res.update({
            "pending_requests": count(select(func.count()).select_from(WorkRequest).where(
                ((WorkRequest.status == "pending") & WorkRequest.kind.not_in(("offer", "swap", "idea"))) | (WorkRequest.status == "awaiting_approval"))),
            "awaiting_handovers": count(select(func.count()).select_from(WorkRequest).where(WorkRequest.status == "awaiting_approval")),
            "active_employees": count(select(func.count()).select_from(Employee).where(Employee.active)),
            "assignments": count(select(func.count()).select_from(Assignment).where(Assignment.month == month)),
            "wishes_submitted_count": count(select(func.count()).select_from(MonthlyPreference).where(MonthlyPreference.month == month, MonthlyPreference.submitted_at.is_not(None))),
        })
    return res


# ---------------------------------------------------------------- notifications
@router.get("/notifications")
def notifications(u: Auth, db: DB):
    if not u.employee_id:
        return []
    rows = db.scalars(select(Notification).where(Notification.employee_id == u.employee_id).order_by(Notification.id.desc()).limit(200))
    return [{"id": n.id, "text": n.text, "read": n.read, "created": n.created.isoformat()} for n in rows]


@router.post("/notifications/read")
def read_all(u: Auth, db: DB):
    db.execute(update(Notification).where(Notification.employee_id == u.employee_id).values(read=True))
    return {"ok": True}


@router.post("/notifications/{id}/read")
def read_one(id: int, u: Auth, db: DB):
    n = db.get(Notification, id)
    if not n or n.employee_id != u.employee_id:
        fail(404, "Értesítés nem található.")
    n.read = True
    return {"ok": True}


# ---------------------------------------------------------------- documents
class DocumentIn(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    body: str = Field(min_length=2, max_length=10000)


@router.get("/documents")
def documents(u: Auth, db: DB):
    acks = {a.document_id: a.at for a in db.scalars(select(Acknowledgement).where(Acknowledgement.user_id == u.id))}
    return [{"id": d.id, "title": d.title, "body": d.body, "version": d.version, "created": d.created.isoformat(),
             "acknowledged": acks[d.id].isoformat() if d.id in acks else None} for d in db.scalars(select(Document).order_by(Document.id.desc()))]


@router.post("/documents", status_code=201)
def create_document(d: DocumentIn, u: Manager, db: DB):
    v = (db.scalar(select(func.max(Document.version)).where(Document.title == d.title)) or 0) + 1
    doc = Document(title=d.title, body=d.body, version=v)
    db.add(doc)
    db.flush()
    audit(db, u, "document.publish", f"{d.title} v{v}", "document")
    return {"id": doc.id}


@router.post("/documents/{id}/ack")
def acknowledge(id: int, u: Auth, db: DB):
    get_or_404(db, Document, id, "Dokumentum nem található.")
    if not db.get(Acknowledgement, (id, u.id)):
        db.add(Acknowledgement(document_id=id, user_id=u.id))
    return {"ok": True}


# ---------------------------------------------------------------- devices
class DeviceIn(BaseModel):
    working: bool
    note: str = Field(default="", max_length=300)


@router.get("/devices")
def devices(u: Auth, db: DB):
    return [{"id": d.id, "name": d.name, "working": d.working, "note": d.note, "changed": d.changed.isoformat()} for d in db.scalars(select(Device).order_by(Device.id))]


@router.put("/devices/{id}")
def update_device(id: int, d: DeviceIn, u: Manager, db: DB):
    dev = get_or_404(db, Device, id, "Eszköz nem található.")
    dev.working, dev.note, dev.changed = d.working, d.note, datetime.now().replace(microsecond=0)
    audit(db, u, "device.update", dev.name, "device")
    return {"ok": True}


# ---------------------------------------------------------------- evaluations
class EvaluationIn(BaseModel):
    employee_id: int
    month: str
    score: int = Field(ge=1, le=5)
    note: str = Field(default="", max_length=1000)
    shared: bool = False


class ShareIn(BaseModel):
    shared: bool


@router.get("/evaluations")
def evaluations(u: Auth, db: DB):
    """Managers see every evaluation. An employee sees their own self-evaluations and only those
    manager evaluations about them that were explicitly shared; never other employees' evaluations."""
    q = select(Evaluation, Employee.name, User.username, User.role).join(Employee, Employee.id == Evaluation.employee_id).join(User, User.id == Evaluation.author_id)
    if not u.is_manager:
        q = q.where(Evaluation.employee_id == u.employee_id, (Evaluation.author_id == u.id) | Evaluation.shared.is_(True))
    rows = db.execute(q.order_by(Evaluation.month.desc(), Employee.name))
    return [{"id": e.id, "employee_id": e.employee_id, "employee": name, "author_id": e.author_id, "author": author,
             "author_role": "admin" if role in ("admin", "manager") else "staff", "month": e.month, "score": e.score, "note": e.note,
             "shared": e.shared, "self": e.author_id == u.id and e.employee_id == u.employee_id} for e, name, author, role in rows]


@router.post("/evaluations")
def evaluate(e: EvaluationIn, u: Auth, db: DB):
    valid_month(e.month)
    if not u.is_manager and e.employee_id != u.employee_id:
        fail(403, "Csak önértékelés engedélyezett.")
    get_or_404(db, Employee, e.employee_id, "Munkatárs nem található.")
    row = db.scalars(select(Evaluation).where(Evaluation.employee_id == e.employee_id, Evaluation.author_id == u.id, Evaluation.month == e.month)).first()
    if not row:
        row = Evaluation(employee_id=e.employee_id, author_id=u.id, month=e.month, score=e.score)
        db.add(row)
    row.score, row.note = e.score, e.note
    row.shared = e.shared if u.is_manager else True  # self-evaluations are visible to their author and to managers
    db.flush()
    audit(db, u, "evaluation.save", f"#{row.id}", "evaluation", {"employee_id": e.employee_id, "shared": row.shared})
    return {"ok": True, "id": row.id}


@router.put("/evaluations/{id}/share")
def share_evaluation(id: int, data: ShareIn, u: Manager, db: DB):
    row = get_or_404(db, Evaluation, id, "Értékelés nem található.")
    row.shared = data.shared
    audit(db, u, "evaluation.share", f"#{id}: {'megosztva' if data.shared else 'visszavonva'}", "evaluation")
    return {"ok": True}


# ---------------------------------------------------------------- audit
@router.get("/audit")
def audit_log(u: Admin, db: DB, limit: int = 200, action: str | None = None):
    q = select(AuditEntry, User.username).outerjoin(User, User.id == AuditEntry.actor).order_by(AuditEntry.id.desc()).limit(min(max(limit, 1), 1000))
    if action:
        q = q.where(AuditEntry.action.like(action + "%"))
    return [{"id": a.id, "action": a.action, "entity": a.entity, "detail": a.detail, "data": a.data, "created": a.created.isoformat(),
             "username": name or "rendszer"} for a, name in db.execute(q)]
