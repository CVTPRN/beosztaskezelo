"""Organisation configuration: sections, positions, competencies, shift types, staffing rules, holidays."""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select

from ..models import (
    Assignment, Competency, Department, Employee, Holiday, Institution, Position, Section, ShiftType,
    ShiftTypeSection, StaffingRule,
)
from ..security import DB, Admin, Auth, fail
from ..services.competency import load_index
from .common import audit, get_or_404, model_dict

router = APIRouter(tags=["Szervezet és konfiguráció"])
TIME_RE = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


# ---------------------------------------------------------------- serializers
def section_dict(s: Section) -> dict:
    return model_dict(s, "id", "department_id", "code", "name", "color", "sort_order", "active")


def position_dict(p: Position) -> dict:
    return {**model_dict(p, "id", "section_id", "code", "name", "competency_id", "default_min", "default_max", "sort_order", "active"),
            "stations": list(p.stations or [])}


def competency_dict(c: Competency) -> dict:
    return model_dict(c, "id", "code", "name", "description", "hierarchy_group", "hierarchy_level", "color", "sort_order", "active")


def shift_dict(s: ShiftType, sections: list[int]) -> dict:
    return {**model_dict(s, "id", "code", "name", "start_time", "duration_minutes", "is_night", "color", "sort_order", "active"),
            "section_ids": sections}


def staffing_dict(r: StaffingRule) -> dict:
    return model_dict(r, "id", "position_id", "shift_type_id", "weekday", "specific_date", "valid_from", "valid_to", "holidays_only",
                      "min_staff", "max_staff", "note", "active")


@router.get("/org")
def org(u: Auth, db: DB):
    """Whole organisation configuration in one call (used by every screen)."""
    inst = db.scalars(select(Institution)).first()
    dept = db.scalars(select(Department)).first()
    restr: dict[int, list[int]] = {}
    for st, sec in db.execute(select(ShiftTypeSection.shift_type_id, ShiftTypeSection.section_id)).all():
        restr.setdefault(st, []).append(sec)
    return {
        "institution": {"id": inst.id, "name": inst.name} if inst else None,
        "department": model_dict(dept, "id", "code", "name", "active") if dept else None,
        "sections": [section_dict(s) for s in db.scalars(select(Section).order_by(Section.sort_order, Section.id))],
        "positions": [position_dict(p) for p in db.scalars(select(Position).order_by(Position.sort_order, Position.id))],
        "competencies": [competency_dict(c) for c in db.scalars(select(Competency).order_by(Competency.sort_order, Competency.id))],
        "shift_types": [shift_dict(s, restr.get(s.id, [])) for s in db.scalars(select(ShiftType).order_by(ShiftType.sort_order, ShiftType.id))],
    }


# ---------------------------------------------------------------- department
class DepartmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    institution_name: str = Field(min_length=2, max_length=160)


@router.put("/department")
def update_department(data: DepartmentIn, u: Admin, db: DB):
    dept = db.scalars(select(Department)).first()
    inst = db.get(Institution, dept.institution_id)
    before = {"name": dept.name, "institution": inst.name}
    dept.name, inst.name = data.name, data.institution_name
    audit(db, u, "department.update", data.name, "department", {"before": before, "after": data.model_dump()})
    return {"ok": True}


# ---------------------------------------------------------------- sections
class SectionIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=2, max_length=120)
    color: str = Field(default="#0b7a76", pattern=r"^#[0-9a-fA-F]{6}$")
    sort_order: int = Field(default=0, ge=0, le=1000)
    active: bool = True


@router.post("/sections", status_code=201)
def create_section(data: SectionIn, u: Admin, db: DB):
    dept = db.scalars(select(Department)).first()
    if db.scalars(select(Section).where(Section.code == data.code)).first():
        fail(409, "Már létezik ilyen kódú részleg.")
    s = Section(department_id=dept.id, **data.model_dump())
    db.add(s)
    db.flush()
    audit(db, u, "section.create", data.name, "section", data.model_dump())
    return {"id": s.id}


@router.put("/sections/{id}")
def update_section(id: int, data: SectionIn, u: Admin, db: DB):
    s = get_or_404(db, Section, id, "A részleg nem található.")
    if db.scalars(select(Section).where(Section.code == data.code, Section.id != id)).first():
        fail(409, "Már létezik ilyen kódú részleg.")
    before = section_dict(s)
    for k, v in data.model_dump().items():
        setattr(s, k, v)
    audit(db, u, "section.update", data.name, "section", {"before": before, "after": data.model_dump()})
    return {"id": id}


# ---------------------------------------------------------------- positions
class PositionIn(BaseModel):
    section_id: int
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=120)
    stations: list[str] = Field(default_factory=list, max_length=10)
    competency_id: int
    default_min: int = Field(ge=0, le=30)
    default_max: int = Field(ge=0, le=30)
    sort_order: int = Field(default=0, ge=0, le=1000)
    active: bool = True

    @field_validator("stations")
    @classmethod
    def _stations(cls, v):
        v = [s.strip() for s in v if s.strip()]
        if any(len(s) > 40 for s in v):
            raise ValueError("egy munkahely neve legfeljebb 40 karakter")
        return v


def _check_position(db, data: PositionIn, id: int | None = None):
    if data.default_max < data.default_min:
        fail(422, "A maximumlétszám nem lehet kisebb a minimumnál.")
    if not db.get(Section, data.section_id):
        fail(422, "Ismeretlen részleg.")
    if not db.get(Competency, data.competency_id):
        fail(422, "Ismeretlen kompetencia.")
    q = select(Position).where(Position.code == data.code)
    if id:
        q = q.where(Position.id != id)
    if db.scalars(q).first():
        fail(409, "Már létezik ilyen kódú pozíció.")


@router.get("/positions")
def positions(u: Auth, db: DB):
    return [position_dict(p) for p in db.scalars(select(Position).order_by(Position.sort_order, Position.id))]


@router.post("/positions", status_code=201)
def create_position(data: PositionIn, u: Admin, db: DB):
    _check_position(db, data)
    p = Position(**{**data.model_dump(), "stations": data.stations or [data.name]})
    db.add(p)
    db.flush()
    audit(db, u, "position.create", data.name, "position", data.model_dump())
    return {"id": p.id}


@router.put("/positions/{id}")
def update_position(id: int, data: PositionIn, u: Admin, db: DB):
    p = get_or_404(db, Position, id, "A pozíció nem található.")
    _check_position(db, data, id)
    before = position_dict(p)
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    if not p.stations:
        p.stations = [p.name]
    audit(db, u, "position.update", data.name, "position", {"before": before, "after": data.model_dump()})
    return {"id": id}


# ---------------------------------------------------------------- competencies
class CompetencyIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    hierarchy_group: str | None = Field(default=None, max_length=40)
    hierarchy_level: int | None = Field(default=None, ge=1, le=20)
    color: str = Field(default="#3b4f8f", pattern=r"^#[0-9a-fA-F]{6}$")
    sort_order: int = Field(default=0, ge=0, le=1000)
    active: bool = True


def _check_competency(db, data: CompetencyIn, id: int | None = None):
    if (data.hierarchy_group is None) != (data.hierarchy_level is None):
        fail(422, "A hierarchiacsoport és a szint csak együtt adható meg.")
    q = select(Competency).where(Competency.code == data.code)
    if id:
        q = q.where(Competency.id != id)
    if db.scalars(q).first():
        fail(409, "Már létezik ilyen kódú kompetencia.")
    if data.hierarchy_group:
        q = select(Competency).where(Competency.hierarchy_group == data.hierarchy_group, Competency.hierarchy_level == data.hierarchy_level)
        if id:
            q = q.where(Competency.id != id)
        if db.scalars(q).first():
            fail(409, "Ebben a hierarchiában már van ilyen szintű kompetencia.")


@router.get("/competencies")
def competencies(u: Auth, db: DB):
    index = load_index(db)
    out = []
    for c in db.scalars(select(Competency).order_by(Competency.sort_order, Competency.id)):
        out.append({**competency_dict(c), "implies": sorted(index.implied_by(c.id) - {c.id})})
    return out


@router.post("/competencies", status_code=201)
def create_competency(data: CompetencyIn, u: Admin, db: DB):
    _check_competency(db, data)
    c = Competency(**data.model_dump())
    db.add(c)
    db.flush()
    audit(db, u, "competency.create", data.name, "competency", data.model_dump())
    return {"id": c.id}


@router.put("/competencies/{id}")
def update_competency(id: int, data: CompetencyIn, u: Admin, db: DB):
    c = get_or_404(db, Competency, id, "A kompetencia nem található.")
    _check_competency(db, data, id)
    before = competency_dict(c)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    audit(db, u, "competency.update", data.name, "competency", {"before": before, "after": data.model_dump()})
    return {"id": id}


# ---------------------------------------------------------------- shift types
class ShiftTypeIn(BaseModel):
    code: str = Field(min_length=1, max_length=8)
    name: str = Field(min_length=2, max_length=80)
    start_time: str
    duration_minutes: int = Field(ge=60, le=1440)
    is_night: bool = False
    color: str = Field(default="#0a6f6b", pattern=r"^#[0-9a-fA-F]{6}$")
    sort_order: int = Field(default=0, ge=0, le=1000)
    active: bool = True
    section_ids: list[int] = Field(default_factory=list, max_length=50)

    @field_validator("start_time")
    @classmethod
    def _time(cls, v):
        if not TIME_RE.fullmatch(v):
            raise ValueError("ÓÓ:PP formátumú időpontot adj meg")
        return v


def _save_shift(db, s: ShiftType, data: ShiftTypeIn):
    for k, v in data.model_dump(exclude={"section_ids"}).items():
        setattr(s, k, v)
    db.flush()
    db.execute(delete(ShiftTypeSection).where(ShiftTypeSection.shift_type_id == s.id))
    for sec in set(data.section_ids):
        if not db.get(Section, sec):
            fail(422, "Ismeretlen részleg.")
        db.add(ShiftTypeSection(shift_type_id=s.id, section_id=sec))


@router.post("/shift-types", status_code=201)
def create_shift_type(data: ShiftTypeIn, u: Admin, db: DB):
    if db.scalars(select(ShiftType).where(ShiftType.code == data.code)).first():
        fail(409, "Már létezik ilyen jelölésű műszak.")
    s = ShiftType(code=data.code, name=data.name, start_time=data.start_time, duration_minutes=data.duration_minutes)
    db.add(s)
    db.flush()
    _save_shift(db, s, data)
    audit(db, u, "shift_type.create", data.name, "shift_type", data.model_dump())
    return {"id": s.id}


@router.put("/shift-types/{id}")
def update_shift_type(id: int, data: ShiftTypeIn, u: Admin, db: DB):
    s = get_or_404(db, ShiftType, id, "A műszaktípus nem található.")
    if db.scalars(select(ShiftType).where(ShiftType.code == data.code, ShiftType.id != id)).first():
        fail(409, "Már létezik ilyen jelölésű műszak.")
    before = shift_dict(s, [])
    _save_shift(db, s, data)
    # Existing assignments keep their own copied start/end/minutes: no retroactive change.
    audit(db, u, "shift_type.update", data.name, "shift_type", {"before": before, "after": data.model_dump()})
    return {"id": id}


# ---------------------------------------------------------------- staffing rules
class StaffingIn(BaseModel):
    position_id: int
    shift_type_id: int | None = None
    weekday: int | None = Field(default=None, ge=0, le=6)
    specific_date: date | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    holidays_only: bool = False
    min_staff: int = Field(ge=0, le=30)
    max_staff: int = Field(ge=0, le=30)
    note: str = Field(default="", max_length=300)
    active: bool = True


def _check_staffing(db, data: StaffingIn):
    if data.max_staff < data.min_staff:
        fail(422, "A maximumlétszám nem lehet kisebb a minimumnál.")
    if not db.get(Position, data.position_id):
        fail(422, "Ismeretlen pozíció.")
    if data.shift_type_id and not db.get(ShiftType, data.shift_type_id):
        fail(422, "Ismeretlen műszaktípus.")
    if data.valid_from and data.valid_to and data.valid_to < data.valid_from:
        fail(422, "Az időszak vége nem lehet korábbi a kezdeténél.")


@router.get("/staffing-rules")
def staffing_rules(u: Auth, db: DB):
    return [staffing_dict(r) for r in db.scalars(select(StaffingRule).order_by(StaffingRule.position_id, StaffingRule.id))]


@router.post("/staffing-rules", status_code=201)
def create_staffing(data: StaffingIn, u: Admin, db: DB):
    _check_staffing(db, data)
    r = StaffingRule(**data.model_dump())
    db.add(r)
    db.flush()
    audit(db, u, "staffing.create", f"#{r.id}", "staffing_rule", data.model_dump(mode="json"))
    return {"id": r.id}


@router.put("/staffing-rules/{id}")
def update_staffing(id: int, data: StaffingIn, u: Admin, db: DB):
    r = get_or_404(db, StaffingRule, id, "A létszámszabály nem található.")
    _check_staffing(db, data)
    before = staffing_dict(r)
    for k, v in data.model_dump().items():
        setattr(r, k, v)
    audit(db, u, "staffing.update", f"#{id}", "staffing_rule", {"before": before, "after": data.model_dump(mode="json")})
    return {"id": id}


@router.delete("/staffing-rules/{id}")
def delete_staffing(id: int, u: Admin, db: DB):
    r = get_or_404(db, StaffingRule, id, "A létszámszabály nem található.")
    audit(db, u, "staffing.delete", f"#{id}", "staffing_rule", staffing_dict(r))
    db.delete(r)
    return {"ok": True}


# ---------------------------------------------------------------- holidays
class HolidayIn(BaseModel):
    day: date
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["holiday", "workday", "restday"] = "holiday"


@router.get("/holidays")
def holidays(u: Auth, db: DB, year: int | None = None):
    q = select(Holiday).order_by(Holiday.day)
    if year:
        q = q.where(Holiday.day >= date(year, 1, 1), Holiday.day <= date(year, 12, 31))
    return [model_dict(h, "id", "day", "name", "kind") for h in db.scalars(q)]


@router.post("/holidays", status_code=201)
def create_holiday(data: HolidayIn, u: Admin, db: DB):
    if db.scalars(select(Holiday).where(Holiday.day == data.day)).first():
        fail(409, "Erre a napra már van naptárbejegyzés.")
    h = Holiday(**data.model_dump())
    db.add(h)
    db.flush()
    audit(db, u, "holiday.create", f"{data.day} {data.name}", "holiday", data.model_dump(mode="json"))
    return {"id": h.id}


@router.delete("/holidays/{id}")
def delete_holiday(id: int, u: Admin, db: DB):
    h = get_or_404(db, Holiday, id, "A naptárbejegyzés nem található.")
    audit(db, u, "holiday.delete", f"{h.day} {h.name}", "holiday")
    db.delete(h)
    return {"ok": True}


@router.get("/org/stats")
def org_stats(u: Auth, db: DB):
    """Active employees holding each competency (effective, after inheritance)."""
    index = load_index(db)
    emps = db.scalars(select(Employee).where(Employee.active)).all()
    counts: dict[int, int] = {}
    for e in emps:
        for cid in index.effective(e.competencies):
            counts[cid] = counts.get(cid, 0) + 1
    return {"active_employees": len(emps), "competency_holders": counts,
            "assignments": db.scalar(select(func.count()).select_from(Assignment)) or 0}

