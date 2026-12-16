"""Employee schedule calendar: week/month ranges, own vs. full schedule, shift details, change
tracking ("changed since last visit") and calendar export (.ics for Apple Calendar / Google import).

Visibility (enforced here, not in the UI):
* own shifts: always (draft months included, marked as draft);
* colleagues' shifts and shift details: managers always, staff only in published months.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter
from fastapi.responses import Response
from sqlalchemy import select

from ..models import Assignment, Employee, MonthPlan, Position, ShiftType, User, WorkRequest
from ..security import DB, Auth, CurrentUser, fail
from ..services.calendar import add_months, load_calendar, month_key
from ..services.context import ABSENCE_KINDS
from ..services.ics import Locations, build_ics
from .common import get_or_404, valid_date

router = APIRouter(tags=["Dolgozói naptár és export"])
MAX_RANGE_DAYS = 62
OPEN = ("pending", "awaiting_approval")


def _plans(db, first: date, last: date) -> dict[str, MonthPlan | None]:
    months, m = [], month_key(first)
    while m <= month_key(last):
        months.append(m)
        m = add_months(m, 1)
    return {m: db.get(MonthPlan, m) for m in months}


def _published(plan: MonthPlan | None) -> bool:
    return bool(plan and plan.published)


def open_request_assignments(db) -> set[int]:
    ids = set()
    for r in db.scalars(select(WorkRequest).where(WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(OPEN))):
        ids.update(x for x in (r.assignment_id, r.target_assignment_id) if x)
    return ids


def shift_row(a: Assignment, emp: Employee | None, st: ShiftType | None, pos: Position | None, loc: Locations, plan: MonthPlan | None,
              me: int | None, pending: set[int]) -> dict:
    return {"id": a.id, "day": a.day.isoformat(), "employee_id": a.employee_id, "employee": emp.name if emp else "?", "job": emp.job if emp else "",
            "shift_type_id": a.shift_type_id, "shift": st.code if st else "?", "position_id": a.position_id, "position": pos.name if pos else "?",
            "station": a.station, "location": loc.text(a.position_id, a.station), "start_at": a.start_at.isoformat(), "end_at": a.end_at.isoformat(),
            "hours": a.minutes / 60, "is_night": a.is_night, "mine": a.employee_id == me, "published": _published(plan),
            "updated_at": (a.updated or a.created).isoformat(), "offered": a.id in pending}


@router.get("/calendar")
def calendar_range(start: str, end: str, u: Auth, db: DB, scope: str = "mine"):
    first, last = valid_date(start), valid_date(end)
    if last < first or (last - first).days >= MAX_RANGE_DAYS:
        fail(422, f"Érvénytelen időszak (legfeljebb {MAX_RANGE_DAYS} nap).")
    if scope not in ("mine", "all"):
        fail(422, "Ismeretlen nézet.")
    if scope == "mine" and not u.employee_id:
        fail(409, "A fiókhoz nem tartozik munkavállaló, saját beosztás nem jeleníthető meg.")
    plans = _plans(db, first, last)
    visible_all = {m for m, p in plans.items() if u.is_manager or _published(p)}
    q = select(Assignment).where(Assignment.day >= first, Assignment.day <= last).order_by(Assignment.start_at, Assignment.employee_id)
    rows = [a for a in db.scalars(q) if a.employee_id == u.employee_id or (scope == "all" and a.month in visible_all)]
    emps = {e.id: e for e in db.scalars(select(Employee))}
    types = {s.id: s for s in db.scalars(select(ShiftType))}
    poss = {p.id: p for p in db.scalars(select(Position))}
    loc, pending = Locations(db), open_request_assignments(db)
    absences = []
    if u.employee_id:
        for r in db.scalars(select(WorkRequest).where(WorkRequest.employee_id == u.employee_id, WorkRequest.kind.in_(ABSENCE_KINDS),
                                                      WorkRequest.status.in_(("approved", "pending")), WorkRequest.day <= last, WorkRequest.end_day >= first)):
            absences.append({"id": r.id, "kind": r.kind, "day": r.day.isoformat(), "end_day": r.end_day.isoformat(), "status": r.status})
    cal = load_calendar(db, first, last)
    return {
        "start": first.isoformat(), "end": last.isoformat(), "scope": scope, "employee_id": u.employee_id,
        "months": {m: {"published": _published(p), "published_at": p.published_at.isoformat() if p and p.published_at else None} for m, p in plans.items()},
        "hidden_months": [m for m in plans if scope == "all" and m not in visible_all],
        "assignments": [shift_row(a, emps.get(a.employee_id), types.get(a.shift_type_id), poss.get(a.position_id), loc, plans.get(a.month),
                                  u.employee_id, pending) for a in rows],
        "absences": absences,
        "holidays": [{"day": d.isoformat(), "name": n} for d, n in sorted(cal.holidays.items())],
    }


@router.post("/calendar/seen")
def calendar_seen(u: Auth, db: DB):
    """Marks the calendar as seen now and returns the previous visit (the baseline for 'changed since last visit')."""
    user = db.get(User, u.id)
    previous = user.schedule_seen_at
    user.schedule_seen_at = datetime.now()
    return {"previous": previous.isoformat() if previous else None, "now": user.schedule_seen_at.isoformat()}


def can_view(u: CurrentUser, a: Assignment, plan: MonthPlan | None) -> bool:
    return a.employee_id == u.employee_id or u.is_manager or _published(plan)


@router.get("/assignments/{id}/details")
def shift_details(id: int, u: Auth, db: DB):
    a = get_or_404(db, Assignment, id, "Műszak nem található.")
    plan = db.get(MonthPlan, a.month)
    if not can_view(u, a, plan):
        fail(403, "A beosztás még nem publikált: csak a saját műszakjaid részletei láthatók.")
    emps = {e.id: e for e in db.scalars(select(Employee))}
    types = {s.id: s for s in db.scalars(select(ShiftType))}
    poss = {p.id: p for p in db.scalars(select(Position))}
    loc, pending = Locations(db), open_request_assignments(db)
    show_colleagues = u.is_manager or _published(plan)
    colleagues = []
    if show_colleagues:
        same = db.scalars(select(Assignment).where(Assignment.day == a.day, Assignment.shift_type_id == a.shift_type_id, Assignment.id != a.id)).all()
        sec_of = lambda pid: poss[pid].section_id if pid in poss else None  # noqa: E731
        for c in sorted(same, key=lambda c: (sec_of(c.position_id) != sec_of(a.position_id), poss.get(c.position_id).sort_order if c.position_id in poss else 0,
                                              emps[c.employee_id].name if c.employee_id in emps else "")):
            e = emps.get(c.employee_id)
            parts = loc.parts(c.position_id, c.station)
            colleagues.append({"employee_id": c.employee_id, "name": e.name if e else "?", "job": e.job if e else "", "position": parts["position"],
                               "station": c.station, "section": parts["section"], "same_section": sec_of(c.position_id) == sec_of(a.position_id),
                               "mine": c.employee_id == u.employee_id})
    open_reqs = db.scalars(select(WorkRequest).where(WorkRequest.kind.in_(("offer", "swap")), WorkRequest.status.in_(OPEN),
                                                     (WorkRequest.assignment_id == a.id) | (WorkRequest.target_assignment_id == a.id))).all()
    st = types.get(a.shift_type_id)
    return {
        **shift_row(a, emps.get(a.employee_id), st, poss.get(a.position_id), loc, plan, u.employee_id, pending),
        "shift_name": st.name if st else "?", "place": loc.parts(a.position_id, a.station),
        "competency": poss[a.position_id].competency.name if a.position_id in poss else None,
        "colleagues": colleagues, "colleagues_visible": show_colleagues,
        "open_requests": [{"id": r.id, "kind": r.kind, "status": r.status} for r in open_reqs],
        "can_swap": a.employee_id == u.employee_id and _published(plan) and a.day >= date.today() and not open_reqs,
        "can_export": a.employee_id == u.employee_id and _published(plan),
    }


@router.get("/my-assignments.ics")
def my_ics(u: Auth, db: DB, id: int | None = None, start: str | None = None):
    """Own published shifts as an iCalendar file: one shift (id) or every shift from `start` (default today)."""
    if not u.employee_id:
        fail(409, "A fiókhoz nem tartozik munkavállaló.")
    published = {p.month for p in db.scalars(select(MonthPlan).where(MonthPlan.published))}
    if id is not None:
        a = get_or_404(db, Assignment, id, "Műszak nem található.")
        if a.employee_id != u.employee_id:
            fail(403, "Csak a saját műszakjaid exportálhatók.")
        if a.month not in published:
            fail(409, "Tervezett (még nem publikált) műszak nem exportálható.")
        rows, name = [a], f"muszak-{a.day.isoformat()}.ics"
    else:
        first = valid_date(start) if start else date.today()
        rows = [a for a in db.scalars(select(Assignment).where(Assignment.employee_id == u.employee_id, Assignment.day >= first - timedelta(days=1))
                                      .order_by(Assignment.start_at)) if a.month in published and a.end_at.date() >= first]
        name = "muszakjaim.ics"
    return Response(build_ics(db, rows), media_type="text/calendar; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
