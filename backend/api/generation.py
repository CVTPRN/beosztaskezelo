"""Automatic schedule generation (CP-SAT): feasibility check, runs, preview, apply."""
from __future__ import annotations

import logging
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from .. import db as dbmod
from ..errors import RuleViolationError
from ..models import Assignment, GenerationRun, User, WorkRequest
from ..security import DB, Manager, fail
from ..services import scheduler
from ..services import settings as cfg
from ..services import versions as versvc
from ..services.context import ABSENCE_KINDS, load_context
from ..services.rules import HARD, RuleEngine
from .common import audit, get_or_404, month_plan, touch_draft, valid_month

router = APIRouter(tags=["Beosztásgenerálás"])
log = logging.getLogger("beosztas")
_running: dict[str, int] = {}
_lock = threading.Lock()

STATUS_LABELS = {
    "running": "Fut…", scheduler.COMPLETE_OPTIMAL: "Teljes, bizonyítottan optimális", scheduler.COMPLETE: "Teljes (időkorlát miatt nem bizonyítottan optimális)",
    scheduler.INCOMPLETE_PROVEN: "Hiányos – a minimumlétszám bizonyítottan nem teljesíthető", scheduler.INCOMPLETE_TIMEOUT: "Hiányos – az időkorlát alatt nem találtunk teljes megoldást",
    scheduler.INFEASIBLE: "Megoldhatatlan – a kötelező szabályok/zárolt műszakok ellentmondanak", scheduler.NO_SOLUTION: "Nincs megoldás az időkorláton belül",
    scheduler.ERROR: "Hiba", "failed": "Hiba a futás közben",
}


class RunIn(BaseModel):
    time_limit_s: int | None = Field(default=None, ge=5, le=900)
    random_seed: int | None = Field(default=None, ge=0, le=1_000_000)


def run_dict(r: GenerationRun, author: str | None = None, full: bool = False) -> dict:
    out = {"id": r.id, "month": r.month, "status": r.status, "status_label": STATUS_LABELS.get(r.status, r.status), "solver_status": r.solver_status,
           "created": r.created.isoformat(), "duration_s": r.duration_s, "params": r.params, "rules_version": r.rules_version,
           "weights_version": r.weights_version, "summary": r.summary, "applied_at": r.applied_at.isoformat() if r.applied_at else None,
           "publishable": r.status in scheduler.PUBLISHABLE, "author": author}
    if full:
        out["proposal"] = r.proposal
        out["diagnostics"] = r.diagnostics
    return out


def _pending_leave(db, month: str, first: date, last: date) -> dict[int, set[date]]:
    out: dict[int, set[date]] = defaultdict(set)
    for r in db.scalars(select(WorkRequest).where(WorkRequest.status == "pending", WorkRequest.kind.in_(ABSENCE_KINDS),
                                                  WorkRequest.day <= last, WorkRequest.end_day >= first)):
        d = max(r.day, first)
        while d <= min(r.end_day, last):
            out[r.employee_id].add(d)
            d += timedelta(days=1)
    return out


def execute_run(run_id: int) -> None:
    """Load data, solve outside any DB transaction, store the result."""
    try:
        with dbmod.session_scope() as db:
            run = db.get(GenerationRun, run_id)
            ctx = load_context(db, run.month)
            _, weights = cfg.current(db, "weights")
            weights.update({k: v for k, v in run.params.items() if v is not None})
            pending = _pending_leave(db, run.month, ctx.first, ctx.last)
        result = scheduler.solve(ctx, weights, pending)
        with dbmod.session_scope() as db:
            run = db.get(GenerationRun, run_id)
            run.status, run.solver_status, run.duration_s = result.status, result.solver_status, result.duration_s
            run.summary = {**result.summary, "phase1_status": result.phase1_status, "shortages": result.shortages}
            run.proposal, run.diagnostics = result.proposal, result.diagnostics
    except Exception:  # pragma: no cover - logged and surfaced as status
        log.exception("Generation run %s failed", run_id)
        with dbmod.session_scope() as db:
            run = db.get(GenerationRun, run_id)
            run.status = "failed"
    finally:
        with _lock:
            for m, rid in list(_running.items()):
                if rid == run_id:
                    del _running[m]


@router.get("/generation/{month}/feasibility")
def feasibility(month: str, u: Manager, db: DB):
    valid_month(month)
    return scheduler.feasibility(load_context(db, month))


@router.post("/generation/{month}/runs", status_code=202)
def start_run(month: str, data: RunIn, u: Manager, db: DB, wait: bool = False):
    valid_month(month)
    plan = month_plan(db, month)
    if plan and plan.published:
        fail(409, "Publikált hónapra nem futtatható generálás. Állítsd vissza tervezetre.")
    with _lock:
        if month in _running:
            fail(409, "Erre a hónapra már fut egy generálás.")
    rules_version, _ = cfg.current(db, "rules")
    weights_version, weights = cfg.current(db, "weights")
    params = {"time_limit_s": data.time_limit_s or weights["time_limit_s"], "random_seed": weights["random_seed"] if data.random_seed is None else data.random_seed}
    run = GenerationRun(month=month, status="running", author_id=u.id, params=params, rules_version=rules_version, weights_version=weights_version)
    db.add(run)
    db.flush()
    audit(db, u, "generation.start", f"{month} #{run.id}", "generation_run", params)
    db.commit()
    with _lock:
        _running[month] = run.id
    if wait:
        execute_run(run.id)
        db.refresh(run)
    else:
        threading.Thread(target=execute_run, args=(run.id,), daemon=True, name=f"gen-{run.id}").start()
    return run_dict(run, u.username)


@router.get("/generation/{month}/runs")
def list_runs(month: str, u: Manager, db: DB):
    valid_month(month)
    rows = db.execute(select(GenerationRun, User.username).outerjoin(User, User.id == GenerationRun.author_id)
                      .where(GenerationRun.month == month).order_by(GenerationRun.id.desc()).limit(30)).all()
    return [run_dict(r, name) for r, name in rows]


@router.get("/generation/runs/{id}")
def get_run(id: int, u: Manager, db: DB):
    r = get_or_404(db, GenerationRun, id, "A generálási futás nem található.")
    out = run_dict(r, None, full=True)
    if r.proposal:
        ctx = load_context(db, r.month)
        out["names"] = {e.id: e.name for e in ctx.employees.values()}
    return out


class ApplyIn(BaseModel):
    allow_incomplete: bool = False


@router.post("/generation/runs/{id}/apply")
def apply_run(id: int, data: ApplyIn, u: Manager, db: DB):
    r = get_or_404(db, GenerationRun, id, "A generálási futás nem található.")
    if r.status == "running":
        fail(409, "A futás még nem fejeződött be.")
    if r.applied_at:
        fail(409, "Ezt a javaslatot már alkalmazták.")
    if r.status not in scheduler.PUBLISHABLE and not (data.allow_incomplete and r.status in (scheduler.INCOMPLETE_PROVEN, scheduler.INCOMPLETE_TIMEOUT)):
        fail(409, "Hiányos vagy sikertelen javaslat csak kifejezett megerősítéssel (tervezetként) alkalmazható.")
    touch_draft(db, r.month)
    newer = db.scalars(select(GenerationRun).where(GenerationRun.month == r.month, GenerationRun.applied_at.is_not(None),
                                                   GenerationRun.id > r.id)).first()
    if newer:
        fail(409, "Egy későbbi generálást már alkalmaztak erre a hónapra.")
    versvc.snapshot(db, r.month, "snapshot", f"Automatikus mentés a #{r.id} generálás alkalmazása előtt", u.id)
    db.execute(delete(Assignment).where(Assignment.month == r.month, Assignment.locked.is_(False)))
    db.flush()
    ctx = load_context(db, r.month)
    items = [ctx.make_item(p["employee_id"], date.fromisoformat(p["day"]), p["shift_type_id"], p["position_id"]) for p in r.proposal]
    # Re-validate against the current data (absences, locks or rules may have changed since the run).
    hard = [v for v in RuleEngine(ctx).validate_month(ctx.assignments + items) if v.severity == HARD and v.code != "shortage"]
    if hard:
        db.rollback()
        raise RuleViolationError("A javaslat elavult (azóta változtak az adatok vagy a szabályok). Futtasd újra a generálást. " + hard[0].message,
                                 [v.dict() for v in hard[:100]])
    for it in items:
        db.add(Assignment(month=r.month, day=it.day, employee_id=it.employee_id, position_id=it.position_id, shift_type_id=it.shift_type_id,
                          start_at=it.start, end_at=it.end, minutes=it.minutes, is_night=it.is_night, source="generator"))
    r.applied_at = datetime.now().replace(microsecond=0)
    v = versvc.snapshot(db, r.month, "generation", f"Generálás #{r.id}: {STATUS_LABELS.get(r.status, r.status)}", u.id, r.rules_version)
    audit(db, u, "generation.apply", f"{r.month} #{r.id} → v{v.number} ({len(items)} műszak)", "generation_run")
    return {"created": len(items), "version": v.number}
