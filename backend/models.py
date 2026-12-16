"""ORM data model.

Organisation:  Institution -> Department -> Section (részleg) -> Position (munkavégzési egység)
A Position may cover several stations (e.g. "F/6" + "F/ül"); min/max staffing applies to the
position as a whole. Staffing defaults live on the position, overrides in StaffingRule.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, CheckConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _now_precise() -> datetime:
    """Sub-second precision: a change right after publication / a visit must still compare as later."""
    return datetime.now()


class Institution(Base):
    __tablename__ = "institutions"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(primary_key=True)
    institution_id: Mapped[int] = mapped_column(ForeignKey("institutions.id"))
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Section(Base):
    """Részleg (Fekvő, Őrző, Sokktalanító, Járó, Triázs, Műszakvezetés…)."""
    __tablename__ = "sections"
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    code: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    color: Mapped[str] = mapped_column(String(16), default="#0b7a76")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (UniqueConstraint("department_id", "code"),)


class Competency(Base):
    """A competency. Competencies sharing a hierarchy_group form a ladder: a higher level implies lower levels."""
    __tablename__ = "competencies"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    hierarchy_group: Mapped[str | None] = mapped_column(String(40), nullable=True)
    hierarchy_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    color: Mapped[str] = mapped_column(String(16), default="#3b4f8f")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Position(Base):
    """Munkavégzési egység; stations lists the merged places (e.g. ["F/6", "F/ül"])."""
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id"))
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    stations: Mapped[list] = mapped_column(JSON, default=list)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id"))
    default_min: Mapped[int] = mapped_column(Integer, default=1)
    default_max: Mapped[int] = mapped_column(Integer, default=1)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    section: Mapped[Section] = relationship()
    competency: Mapped[Competency] = relationship()
    __table_args__ = (CheckConstraint("default_min >= 0 AND default_max >= default_min", name="ck_position_minmax"),)


class ShiftType(Base):
    __tablename__ = "shift_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(8), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    start_time: Mapped[str] = mapped_column(String(5))  # "HH:MM", local time
    duration_minutes: Mapped[int] = mapped_column(Integer)
    is_night: Mapped[bool] = mapped_column(Boolean, default=False)
    color: Mapped[str] = mapped_column(String(16), default="#0a6f6b")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("duration_minutes BETWEEN 60 AND 1440", name="ck_shift_duration"),)


class ShiftTypeSection(Base):
    """Restricts a shift type to sections. No rows for a shift type = usable everywhere."""
    __tablename__ = "shift_type_sections"
    shift_type_id: Mapped[int] = mapped_column(ForeignKey("shift_types.id", ondelete="CASCADE"), primary_key=True)
    section_id: Mapped[int] = mapped_column(ForeignKey("sections.id", ondelete="CASCADE"), primary_key=True)


class StaffingRule(Base):
    """Overrides a position's default min/max. Null filters match everything; the most specific rule wins."""
    __tablename__ = "staffing_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id", ondelete="CASCADE"))
    shift_type_id: Mapped[int | None] = mapped_column(ForeignKey("shift_types.id", ondelete="CASCADE"), nullable=True)
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0 = Monday
    specific_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    holidays_only: Mapped[bool] = mapped_column(Boolean, default=False)
    min_staff: Mapped[int] = mapped_column(Integer)
    max_staff: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (CheckConstraint("min_staff >= 0 AND max_staff >= min_staff", name="ck_staffing_minmax"),)


class Holiday(Base):
    """kind: holiday (munkaszüneti nap), workday (áthelyezett munkanap), restday (áthelyezett pihenőnap)."""
    __tablename__ = "holidays"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, unique=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(16), default="holiday")


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    job: Mapped[str] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    employment_pct: Mapped[int] = mapped_column(Integer, default=100)
    individual_monthly_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overtime_allowed: Mapped[bool] = mapped_column(Boolean, default=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    competencies: Mapped[list["EmployeeCompetency"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    __table_args__ = (CheckConstraint("employment_pct BETWEEN 1 AND 100", name="ck_employment_pct"),)


class EmployeeCompetency(Base):
    """granted=True: explicitly held; granted=False: explicit exception removing an inherited competency."""
    __tablename__ = "employee_competencies"
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), primary_key=True)
    competency_id: Mapped[int] = mapped_column(ForeignKey("competencies.id", ondelete="CASCADE"), primary_key=True)
    granted: Mapped[bool] = mapped_column(Boolean, default=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    salt: Mapped[str] = mapped_column(String(64))
    password: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(16))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    schedule_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # last visit of the schedule calendar
    __table_args__ = (CheckConstraint("role IN ('admin','manager','staff')", name="ck_user_role"),)


class SessionToken(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires: Mapped[datetime] = mapped_column(DateTime)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AppMeta(Base):
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class MonthPlan(Base):
    __tablename__ = "months"
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    published: Mapped[bool] = mapped_column(Boolean, default=False)
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approval_note: Mapped[str] = mapped_column(String(500), default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    publish_note: Mapped[str] = mapped_column(String(500), default="")


class Assignment(Base):
    """One shift of one employee. Times and hours are copied at creation so later shift-type edits
    never change already planned or published shifts retroactively."""
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"))
    shift_type_id: Mapped[int] = mapped_column(ForeignKey("shift_types.id"))
    station: Mapped[str | None] = mapped_column(String(40), nullable=True)
    start_at: Mapped[datetime] = mapped_column(DateTime)
    end_at: Mapped[datetime] = mapped_column(DateTime)
    minutes: Mapped[int] = mapped_column(Integer)
    is_night: Mapped[bool] = mapped_column(Boolean, default=False)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    note: Mapped[str] = mapped_column(String(300), default="")
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated: Mapped[datetime] = mapped_column(DateTime, default=_now_precise, onupdate=_now_precise)  # drives "changed since last visit"
    __table_args__ = (UniqueConstraint("employee_id", "day", "shift_type_id"), Index("ix_assign_slot", "day", "shift_type_id", "position_id"))


class ScheduleVersion(Base):
    __tablename__ = "schedule_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    number: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))  # snapshot, generation, publish, handover, restore
    label: Mapped[str] = mapped_column(String(200), default="")
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    rules_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data: Mapped[list] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("month", "number"),)


class WorkRequest(Base):
    __tablename__ = "requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    day: Mapped[date] = mapped_column(Date)
    end_day: Mapped[date] = mapped_column(Date)
    note: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    assignment_id: Mapped[int | None] = mapped_column(ForeignKey("assignments.id", ondelete="SET NULL"), nullable=True)
    # swap: the colleague's shift that the requester would take in exchange
    target_assignment_id: Mapped[int | None] = mapped_column(ForeignKey("assignments.id", ondelete="SET NULL", name="fk_requests_target_assignment"), nullable=True)
    target_employee: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="manual")
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ScheduleWish(Base):
    """Day-level wish: off (szabadnap / nem szeretnék dolgozni) or leave (szabadság kérés).

    Since v0.3 shift wishes live in ShiftWish (several per day); the legacy kinds "shift"/"any"
    were migrated there and are no longer written. shift_type_id is kept for schema compatibility."""
    __tablename__ = "schedule_wishes"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    month: Mapped[str] = mapped_column(String(7), index=True)
    day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(10))
    shift_type_id: Mapped[int | None] = mapped_column(ForeignKey("shift_types.id"), nullable=True)
    __table_args__ = (UniqueConstraint("employee_id", "day"),)


class ShiftWish(Base):
    """One marked shift (beosztásigény): the employee is available for / asks for this shift.
    Several per day are allowed, also mutually conflicting ones; the rules apply when the schedule is built."""
    __tablename__ = "shift_wishes"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    day: Mapped[date] = mapped_column(Date)
    shift_type_id: Mapped[int] = mapped_column(ForeignKey("shift_types.id", ondelete="CASCADE"))
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (UniqueConstraint("employee_id", "day", "shift_type_id"),)


class MonthlyPreference(Base):
    __tablename__ = "preferences"
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    overtime: Mapped[bool] = mapped_column(Boolean, default=False)
    max_hours: Mapped[int] = mapped_column(Integer, default=0)  # max overtime hours offered (multiple of 12)
    preferred_position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id"), nullable=True)  # deprecated in v0.3, kept for old data
    prefers_long_blocks: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(String(500), default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HourFrame(Base):
    """Per-employee, per-month override of the computed monthly working-time frame."""
    __tablename__ = "hour_frames"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    month: Mapped[str] = mapped_column(String(7))
    target_hours: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(300), default="")
    __table_args__ = (UniqueConstraint("employee_id", "month"),)


class HourBalance(Base):
    """Frozen at publication: what the month's plan meant for each employee's time bank."""
    __tablename__ = "hour_balances"
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    target: Mapped[float] = mapped_column(Float)
    planned: Mapped[float] = mapped_column(Float)
    credited: Mapped[float] = mapped_column(Float)
    carry_in: Mapped[float] = mapped_column(Float, default=0)
    carry_out: Mapped[float] = mapped_column(Float, default=0)
    computed_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class ConfigVersion(Base):
    """Versioned configuration documents. kind: rules | weights. The highest version is in force."""
    __tablename__ = "config_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    version: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(String(300), default="")
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (UniqueConstraint("kind", "version"),)


class GenerationRun(Base):
    __tablename__ = "generation_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)
    status: Mapped[str] = mapped_column(String(20))
    solver_status: Mapped[str] = mapped_column(String(20), default="")
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    duration_s: Mapped[float] = mapped_column(Float, default=0)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    rules_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weights_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    proposal: Mapped[list] = mapped_column(JSON, default=list)
    diagnostics: Mapped[dict] = mapped_column(JSON, default=dict)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(String(500))
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (UniqueConstraint("title", "version"),)


class Acknowledgement(Base):
    __tablename__ = "acknowledgements"
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    working: Mapped[bool] = mapped_column(Boolean, default=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    changed: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Evaluation(Base):
    """shared=True makes a manager's evaluation visible to the evaluated employee."""
    __tablename__ = "evaluations"
    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    month: Mapped[str] = mapped_column(String(7))
    score: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(1000), default="")
    shared: Mapped[bool] = mapped_column(Boolean, default=False)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now)
    __table_args__ = (UniqueConstraint("employee_id", "author_id", "month"), CheckConstraint("score BETWEEN 1 AND 5", name="ck_eval_score"))


class AuditEntry(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    actor: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str] = mapped_column(String(60), default="")
    detail: Mapped[str] = mapped_column(String(500), default="")
    data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created: Mapped[datetime] = mapped_column(DateTime, default=_now, index=True)
