"""Helpers shared by the API routers."""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import AuditEntry, Employee, MonthPlan, Notification, User
from ..security import CurrentUser, fail
from ..services import calendar as calsvc


def valid_month(month: str) -> str:
    try:
        calsvc.parse_month(month)
    except ValueError:
        fail(422, "Érvénytelen hónap.")
    return month


def valid_date(value: str) -> date:
    try:
        return calsvc.parse_date(value)
    except ValueError:
        fail(422, "Érvénytelen dátum.")


def audit(db: Session, user: CurrentUser | None, action: str, detail: str = "", entity: str = "", data: dict | None = None) -> None:
    db.add(AuditEntry(actor=user.id if user else None, action=action, entity=entity, detail=detail[:500], data=data))


def notify(db: Session, employee_id: int | None, text: str) -> None:
    if employee_id:
        db.add(Notification(employee_id=employee_id, text=text[:500]))


def notify_managers(db: Session, text: str) -> None:
    ids = db.scalars(select(User.employee_id).where(User.role.in_(("admin", "manager")), User.active, User.employee_id.is_not(None))).all()
    for eid in set(ids):
        notify(db, eid, text)


def month_plan(db: Session, month: str, create: bool = False) -> MonthPlan | None:
    plan = db.get(MonthPlan, month)
    if plan is None and create:
        plan = MonthPlan(month=month)
        db.add(plan)
        db.flush()
    return plan


def ensure_draft(db: Session, month: str) -> MonthPlan:
    plan = month_plan(db, month, create=True)
    if plan.published:
        fail(409, "A publikált beosztás zárolt. Módosítás csak jóváhagyott műszakátadással vagy a hónap tervezetre állításával lehetséges.")
    return plan


def touch_draft(db: Session, month: str) -> MonthPlan:
    """For edits: the month must be a draft, and any earlier approval becomes void."""
    plan = ensure_draft(db, month)
    plan.approved_at, plan.approved_by = None, None
    return plan


def get_or_404(db: Session, model, ident, message: str = "A kért elem nem található."):
    obj = db.get(model, ident)
    if obj is None:
        fail(404, message)
    return obj


def employee_name(db: Session, employee_id: int | None) -> str:
    e = db.get(Employee, employee_id) if employee_id else None
    return e.name if e else "—"


def model_dict(obj, *fields: str) -> dict:
    out = {}
    for f in fields:
        v = getattr(obj, f)
        out[f] = v.isoformat() if hasattr(v, "isoformat") else v
    return out


def cancel_open_requests(db: Session, assignment_ids: set[int], reason: str, keep_request: int | None = None) -> int:
    """Cancel open offers/swaps that involve any of the given shifts (the shift changed hands or was deleted)."""
    from ..models import WorkRequest
    if not assignment_ids:
        return 0
    n = 0
    for r in db.scalars(select(WorkRequest).where(WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(("pending", "awaiting_approval")),
                                                  WorkRequest.assignment_id.in_(assignment_ids) | WorkRequest.target_assignment_id.in_(assignment_ids))):
        if r.id == keep_request:
            continue
        r.status = "cancelled"
        notify(db, r.employee_id, f"Kérelem #{r.id}: {reason}")
        if r.target_employee:
            notify(db, r.target_employee, f"Kérelem #{r.id}: {reason}")
        n += 1
    return n
