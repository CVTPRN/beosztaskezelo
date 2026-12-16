"""Employees, competencies per employee, login accounts."""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from ..models import Assignment, Employee, EmployeeCompetency, HourFrame, User
from ..security import DB, Admin, Auth, Manager, fail, hash_password, revoke_sessions
from ..services.competency import load_index
from .common import audit, get_or_404, valid_month

router = APIRouter(tags=["Munkavállalók"])


def employee_dict(e: Employee, index, full: bool) -> dict:
    eff = sorted(index.effective(e.competencies))
    out = {"id": e.id, "code": e.code, "name": e.name, "job": e.job, "active": e.active, "competencies": eff}
    if full:
        top = index.highest_level(set(eff))
        out.update({
            "employment_pct": e.employment_pct, "individual_monthly_hours": e.individual_monthly_hours,
            "overtime_allowed": e.overtime_allowed, "highest_level": top.id if top else None,
            "granted": sorted(r.competency_id for r in e.competencies if r.granted),
            "exceptions": sorted(r.competency_id for r in e.competencies if not r.granted),
        })
    return out


@router.get("/employees")
def employees(u: Auth, db: DB):
    index = load_index(db)
    rows = db.scalars(select(Employee).order_by(Employee.name)).all()
    users = {}
    if u.is_manager:
        for usr in db.scalars(select(User).where(User.employee_id.is_not(None))):
            users.setdefault(usr.employee_id, []).append({"id": usr.id, "username": usr.username, "role": usr.role, "active": usr.active})
    out = []
    for e in rows:
        d = employee_dict(e, index, u.is_manager)
        if u.is_manager:
            d["accounts"] = users.get(e.id, [])
        out.append(d)
    return out


class EmployeeIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    job: str = Field(min_length=2, max_length=80)
    code: str | None = Field(default=None, max_length=20)
    active: bool = True
    employment_pct: int = Field(default=100, ge=1, le=100)
    individual_monthly_hours: int | None = Field(default=None, ge=1, le=300)
    overtime_allowed: bool = True
    competencies: list[int] = Field(default_factory=list, max_length=50)


def _apply(db, e: Employee, data: EmployeeIn) -> None:
    index = load_index(db)
    for cid in data.competencies:
        if cid not in index.by_id:
            fail(422, "Ismeretlen kompetencia.")
    e.name, e.job, e.active = data.name, data.job, data.active
    e.employment_pct, e.individual_monthly_hours, e.overtime_allowed = data.employment_pct, data.individual_monthly_hours, data.overtime_allowed
    rows = index.normalize_selection(data.competencies)
    e.competencies = [EmployeeCompetency(competency_id=cid, granted=g) for cid, g in rows]


@router.post("/employees", status_code=201)
def create_employee(data: EmployeeIn, u: Admin, db: DB):
    n = (db.scalar(select(func.count()).select_from(Employee)) or 0) + 1
    code = data.code or f"E{n:03d}"
    while db.scalars(select(Employee).where(Employee.code == code)).first():
        n += 1
        code = f"E{n:03d}"
    e = Employee(code=code, name=data.name, job=data.job)
    db.add(e)
    _apply(db, e, data)
    db.flush()
    audit(db, u, "employee.create", f"{e.code} {e.name}", "employee", data.model_dump())
    return {"id": e.id}


@router.put("/employees/{id}")
def update_employee(id: int, data: EmployeeIn, u: Admin, db: DB):
    e = get_or_404(db, Employee, id, "Munkatárs nem található.")
    if data.code and data.code != e.code:
        if db.scalars(select(Employee).where(Employee.code == data.code)).first():
            fail(409, "Már létezik ilyen azonosító.")
        e.code = data.code
    index = load_index(db)
    before = employee_dict(e, index, True)
    was_active = e.active
    _apply(db, e, data)
    db.flush()
    result = {"id": id}
    if was_active and not e.active:
        result["revoked_sessions"] = revoke_sessions(db, employee_id=id)
        future = db.scalar(select(func.count()).select_from(Assignment).where(Assignment.employee_id == id, Assignment.day >= date.today())) or 0
        result["future_assignments"] = future
        audit(db, u, "employee.deactivate", f"{e.code} {e.name}", "employee", {"future_assignments": future})
    audit(db, u, "employee.update", f"{e.code} {e.name}", "employee", {"before": before, "after": data.model_dump()})
    return result


# ---------------------------------------------------------------- accounts
class AccountIn(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-z0-9._-]+$")
    role: Literal["admin", "manager", "staff"] = "staff"
    employee_id: int | None = None
    password: str = Field(min_length=10, max_length=200)


class AccountUpdate(BaseModel):
    role: Literal["admin", "manager", "staff"]
    active: bool
    password: str | None = Field(default=None, min_length=10, max_length=200)


@router.get("/accounts")
def accounts(u: Admin, db: DB):
    rows = db.execute(select(User, Employee).outerjoin(Employee, Employee.id == User.employee_id).order_by(User.username)).all()
    return [{"id": usr.id, "username": usr.username, "role": usr.role, "active": usr.active, "employee_id": usr.employee_id,
             "employee": emp.name if emp else None, "employee_active": emp.active if emp else None} for usr, emp in rows]


@router.post("/accounts", status_code=201)
def create_account(data: AccountIn, u: Admin, db: DB):
    if db.scalars(select(User).where(User.username == data.username)).first():
        fail(409, "A felhasználónév foglalt.")
    if data.employee_id and not db.get(Employee, data.employee_id):
        fail(422, "Ismeretlen munkatárs.")
    salt, pw = hash_password(data.password)
    usr = User(username=data.username, salt=salt, password=pw, role=data.role, employee_id=data.employee_id)
    db.add(usr)
    db.flush()
    audit(db, u, "account.create", data.username, "user", {"role": data.role, "employee_id": data.employee_id})
    return {"id": usr.id}


@router.put("/accounts/{id}")
def update_account(id: int, data: AccountUpdate, u: Admin, db: DB):
    usr = get_or_404(db, User, id, "A fiók nem található.")
    if usr.id == u.id and (not data.active or data.role != "admin"):
        fail(409, "A saját adminisztrátori fiókodat nem inaktiválhatod és nem fokozhatod le.")
    before = {"role": usr.role, "active": usr.active}
    usr.role, usr.active = data.role, data.active
    revoked = 0
    if data.password:
        usr.salt, usr.password = hash_password(data.password)
        revoked = revoke_sessions(db, user_id=id)
    if before["active"] and not data.active or before["role"] != data.role:
        revoked = revoke_sessions(db, user_id=id)
    audit(db, u, "account.update", usr.username, "user", {"before": before, "after": {"role": data.role, "active": data.active},
                                                           "password_reset": bool(data.password)})
    return {"id": id, "revoked_sessions": revoked}



# ---------------------------------------------------------------- individual monthly working-time frames
class HourFrameIn(BaseModel):
    target_hours: float = Field(ge=0, le=400)
    note: str = Field(default="", max_length=300)


@router.get("/hour-frames")
def hour_frames(month: str, u: Manager, db: DB):
    valid_month(month)
    return [{"employee_id": h.employee_id, "month": h.month, "target_hours": h.target_hours, "note": h.note}
            for h in db.scalars(select(HourFrame).where(HourFrame.month == month))]


@router.put("/hour-frames/{employee_id}/{month}")
def set_hour_frame(employee_id: int, month: str, data: HourFrameIn, u: Admin, db: DB):
    valid_month(month)
    get_or_404(db, Employee, employee_id, "Munkatárs nem található.")
    h = db.scalars(select(HourFrame).where(HourFrame.employee_id == employee_id, HourFrame.month == month)).first()
    before = h.target_hours if h else None
    if not h:
        h = HourFrame(employee_id=employee_id, month=month, target_hours=data.target_hours)
        db.add(h)
    h.target_hours, h.note = data.target_hours, data.note
    audit(db, u, "hour_frame.set", f"{month} #{employee_id}: {before} → {data.target_hours}", "hour_frame")
    return {"ok": True}


@router.delete("/hour-frames/{employee_id}/{month}")
def delete_hour_frame(employee_id: int, month: str, u: Admin, db: DB):
    valid_month(month)
    h = db.scalars(select(HourFrame).where(HourFrame.employee_id == employee_id, HourFrame.month == month)).first()
    if h:
        audit(db, u, "hour_frame.delete", f"{month} #{employee_id}", "hour_frame")
        db.delete(h)
    return {"ok": True}
