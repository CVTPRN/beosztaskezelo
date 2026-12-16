"""Automatic monthly schedule generation with Google OR-Tools CP-SAT.

Model
-----
x[e,d,s,p] = 1  employee e works shift type s starting on day d at position p.
Variables exist only for allowed combinations (active employee, effective competency, shift type
usable at the position, no approved absence, position max > 0). Locked shifts are constants.

Hard constraints (never violated, priority 1)
  * one shift start per employee per day, and per (day, shift) at most one position
  * no overlap, minimum rest, night->day ban (pairwise conflicts, also across month borders)
  * max consecutive working days (sliding windows incl. previous/next month context)
  * position max staffing
  * monthly hours <= frame + rounding allowance + consented & permitted overtime
Soft objective (weights are configurable)
  2 shortage below min staffing (slack variables, solved first in phase 1)
  3 deviation from the monthly working-time frame, overtime
  4 wishes (requested shift / day off / unapproved leave), preferred position
  5 fairness of night and weekend shifts, blocks longer than the preferred length
  6 small reward for filling positions up to their maximum

Two phases: phase 1 minimises the total shortage only; phase 2 keeps that shortage level and
optimises everything else, hinted with the phase 1 solution. This yields lexicographic priority 2
and lets us tell "proven impossible" from "time ran out".
"""
from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from ortools.sat.python import cp_model

from .context import PlanningContext, ShiftItem
from .rules import HARD, RuleEngine

STATUS_NAMES = {cp_model.OPTIMAL: "OPTIMAL", cp_model.FEASIBLE: "FEASIBLE", cp_model.INFEASIBLE: "INFEASIBLE",
                cp_model.MODEL_INVALID: "MODEL_INVALID", cp_model.UNKNOWN: "UNKNOWN"}

# Result statuses exposed to the UI
COMPLETE_OPTIMAL = "complete_optimal"        # all minimums met, proven optimal
COMPLETE = "complete"                        # all minimums met, time limit reached before proof of optimality
INCOMPLETE_PROVEN = "incomplete_proven"      # minimums cannot be met under the hard rules (proven)
INCOMPLETE_TIMEOUT = "incomplete_timeout"    # shortage remains, but not proven unavoidable
INFEASIBLE = "infeasible"                    # hard rules contradict each other (e.g. locked shifts)
NO_SOLUTION = "no_solution"                  # nothing found within the time limit
ERROR = "error"
PUBLISHABLE = {COMPLETE_OPTIMAL, COMPLETE}


@dataclass
class SolveResult:
    status: str
    solver_status: str
    phase1_status: str
    duration_s: float
    proposal: list[dict] = field(default_factory=list)
    shortages: list[dict] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    diagnostics: dict = field(default_factory=dict)


@dataclass
class _Instance:
    day: date
    shift_type_id: int
    start: object
    end: object
    is_night: bool
    const: int  # 1 if a fixed shift (locked or outside-month context), 0 if decided by the model
    expr: object = None  # linear expression (0/1) for variable instances


def _weekendish(ctx: PlanningContext, d: date) -> bool:
    return d.weekday() >= 5 or ctx.cal.is_holiday(d)


class ScheduleModel:
    def __init__(self, ctx: PlanningContext, weights: dict, pending_leave: dict[int, set[date]] | None = None):
        self.ctx, self.w = ctx, weights
        self.pending_leave = pending_leave or {}
        self.m = cp_model.CpModel()
        self.x: dict[tuple[int, date, int, int], cp_model.IntVar] = {}
        self.shortage: dict[tuple[date, int, int], cp_model.IntVar] = {}
        self.locked = [a for a in ctx.assignments if a.locked]
        self.notes: list[str] = []
        self._build()

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        ctx, m, w = self.ctx, self.m, self.w
        rules = ctx.rules
        shifts = sorted((s for s in ctx.shift_types.values() if s.active), key=lambda s: s.sort_order)
        positions = sorted((p for p in ctx.positions.values() if p.active), key=lambda p: p.sort_order)
        employees = [e for e in ctx.employees.values() if e.active]
        self.shifts, self.positions, self.employees = shifts, positions, employees
        locked_slot = defaultdict(int)
        locked_emp_day = defaultdict(set)
        for a in self.locked:
            locked_slot[(a.day, a.shift_type_id, a.position_id)] += 1
            locked_emp_day[a.employee_id].add(a.day)

        req = {}
        for d in ctx.days:
            for s in shifts:
                for p in positions:
                    req[(d, s.id, p.id)] = ctx.staffing.requirement(p, s, d)

        # decision variables
        for e in employees:
            absent = ctx.absences.get(e.id, {})
            for d in ctx.days:
                if d in absent or d in locked_emp_day[e.id]:
                    continue
                for s in shifts:
                    for p in positions:
                        if req[(d, s.id, p.id)].max <= 0 or not ctx.eligible(e.id, p.id):
                            continue
                        self.x[(e.id, d, s.id, p.id)] = m.new_bool_var(f"x_{e.id}_{d.day}_{s.id}_{p.id}")

        by_eds = defaultdict(list)
        by_slot = defaultdict(list)
        by_emp = defaultdict(list)
        for (eid, d, sid, pid), v in self.x.items():
            by_eds[(eid, d, sid)].append(v)
            by_slot[(d, sid, pid)].append(v)
            by_emp[eid].append((d, sid, pid, v))
        self.by_eds = by_eds

        # coverage: max is hard, min via shortage slack
        self.fill_terms = []
        for key, r in req.items():
            vs = by_slot.get(key, [])
            fixed = locked_slot.get(key, 0)
            if not vs and not fixed and r.min == 0:
                continue
            cnt = sum(vs) + fixed
            if fixed > r.max:
                self.notes.append(f"{key[0]}: a zárolt műszakok száma meghaladja a maximumlétszámot.")
            m.add(cnt <= max(r.max, fixed))
            if r.min > 0:
                sh = m.new_int_var(0, r.min, f"short_{key[0].day}_{key[1]}_{key[2]}")
                m.add(cnt + sh >= r.min)
                self.shortage[key] = sh
            self.fill_terms.extend(vs)

        # per-employee structure
        self.hour_terms, self.pref_terms, self.block_terms = [], [], []
        night_counts, weekend_counts = {}, {}
        rest_h = rules["min_rest_hours"]
        for e in employees:
            frame = ctx.frames[e.id]
            insts: list[_Instance] = []
            # fixed instances: locked in month + every assignment in the context days outside the month
            fixed_items = [a for a in self.locked if a.employee_id == e.id] + [a for a in ctx.neighbours if a.employee_id == e.id]
            for a in fixed_items:
                insts.append(_Instance(a.day, a.shift_type_id, a.start, a.end, a.is_night, 1))
            for d in ctx.days:
                for s in shifts:
                    vs = by_eds.get((e.id, d, s.id))
                    if not vs:
                        continue
                    item = ctx.make_item(e.id, d, s.id, positions[0].id)
                    expr = sum(vs)
                    if len(vs) > 1:
                        m.add(expr <= 1)
                    insts.append(_Instance(d, s.id, item.start, item.end, s.is_night, 0, expr))
            if not insts:
                continue
            insts.sort(key=lambda i: i.start)
            day_work: dict[date, object] = defaultdict(int)
            for i in insts:
                day_work[i.day] = day_work[i.day] + (i.const if i.const else i.expr)
            # one shift start per calendar day
            for d, expr in day_work.items():
                if isinstance(expr, int):
                    continue
                m.add(expr <= 1)
            # pairwise conflicts (overlap / rest / night->day), only pairs that involve a variable
            for idx, a in enumerate(insts):
                for b in insts[idx + 1:]:
                    if (b.start - a.end).total_seconds() > 48 * 3600:
                        break
                    if a.const and b.const:
                        continue
                    if a.day == b.day:
                        continue  # covered by the per-day constraint
                    first, second = (a, b) if a.start <= b.start else (b, a)
                    gap = (second.start - first.end).total_seconds() / 3600
                    conflict = second.start < first.end or gap < rest_h or (
                        rules["forbid_night_then_day"] and first.is_night and not second.is_night and gap < 24)
                    if conflict:
                        ea = a.const if a.const else a.expr
                        eb = b.const if b.const else b.expr
                        m.add(ea + eb <= 1)
            # consecutive working days, windows overlapping the month
            span_first = min(ctx.days[0], min(day_work)) if day_work else ctx.days[0]
            span_last = max(ctx.days[-1], max(day_work)) if day_work else ctx.days[-1]
            all_days = [span_first + timedelta(days=k) for k in range((span_last - span_first).days + 1)]
            work = {d: day_work.get(d, 0) for d in all_days}
            k_max = rules["max_consecutive_days"]
            for i in range(len(all_days) - k_max):
                window = all_days[i:i + k_max + 1]
                if not any(ctx.first <= d <= ctx.last for d in window):
                    continue
                expr = sum(work[d] for d in window)
                if isinstance(expr, int):
                    continue
                m.add(expr <= k_max)
            k_pref = rules["preferred_consecutive_days"]
            block_w = w["long_block"] // 4 if ctx.prefs.get(e.id) and ctx.prefs[e.id].prefers_long_blocks else w["long_block"]
            if k_pref < k_max and block_w > 0:
                for i in range(len(all_days) - k_pref):
                    window = all_days[i:i + k_pref + 1]
                    if not any(ctx.first <= d <= ctx.last for d in window):
                        continue
                    expr = sum(work[d] for d in window)
                    if isinstance(expr, int):
                        continue
                    ex = m.new_int_var(0, 1, f"blk_{e.id}_{window[0]}")
                    m.add(ex >= expr - k_pref)
                    self.block_terms.append((block_w, ex))

            # monthly hours (minutes, inside the month)
            minutes = []
            locked_minutes = sum(a.minutes for a in self.locked if a.employee_id == e.id)
            for d, sid, pid, v in by_emp[e.id]:
                minutes.append(ctx.shift_types[sid].duration_minutes * v)
            planned = sum(minutes) + locked_minutes
            target = round(frame.target * 60)
            allowance = round(frame.allowance * 60)
            cap = round(frame.overtime_cap * 60)
            top = target + allowance + cap
            if locked_minutes > top:
                self.notes.append(f"{e.name}: a zárolt műszakok már meghaladják a havi keretet.")
                top = locked_minutes
            if minutes:
                m.add(planned <= top)
                under = m.new_int_var(0, max(target, 0), f"under_{e.id}")
                m.add(under >= target - planned)
                over_a = m.new_int_var(0, allowance, f"overa_{e.id}")
                over_t = m.new_int_var(0, max(cap, top - target - allowance, 0), f"overt_{e.id}")
                m.add(planned - target <= over_a + over_t)
                self.hour_terms += [(w["hours_under"], under), (w["hours_under"], over_a), (w["overtime"], over_t)]

            # fairness counters
            nights = [v for d, sid, pid, v in by_emp[e.id] if ctx.shift_types[sid].is_night]
            weekends = [v for d, sid, pid, v in by_emp[e.id] if _weekendish(ctx, d)]
            night_counts[e.id] = sum(nights) + sum(1 for a in self.locked if a.employee_id == e.id and a.is_night)
            weekend_counts[e.id] = sum(weekends) + sum(1 for a in self.locked if a.employee_id == e.id and _weekendish(ctx, a.day))

            # wishes and preferences (scaled x60 to match the per-minute hour terms)
            wishes = ctx.wishes.get(e.id, {})
            leave = self.pending_leave.get(e.id, set())
            for d in ctx.days:
                wish = wishes.get(d)
                vs_by_shift = {s.id: by_eds.get((e.id, d, s.id), []) for s in shifts}
                day_vars = [v for vs in vs_by_shift.values() for v in vs]
                if not day_vars:
                    continue
                if d in leave or (wish and wish.kind == "leave"):
                    self.pref_terms.append((w["wish_leave_violated"] * 60, sum(day_vars)))
                elif wish and wish.kind == "off":
                    self.pref_terms.append((w["wish_off_violated"] * 60, sum(day_vars)))
                elif wish and wish.kind == "shift" and wish.shift_type_id:
                    for sid, vs in vs_by_shift.items():
                        if not vs:
                            continue
                        if sid == wish.shift_type_id:
                            self.pref_terms.append((-w["wish_shift_fulfilled"] * 60, sum(vs)))
                        else:
                            self.pref_terms.append((w["wish_shift_other"] * 60, sum(vs)))
            pref = ctx.prefs.get(e.id)
            if pref and pref.preferred_position_id:
                pv = [v for d, sid, pid, v in by_emp[e.id] if pid == pref.preferred_position_id]
                if pv:
                    self.pref_terms.append((-w["preferred_position"] * 60, sum(pv)))

        # fairness: minimise the employment-adjusted maximum of night / weekend shifts
        self.fair_terms = []
        max_days = len(ctx.days)
        for name, counts, weight in (("night", night_counts, w["night_fairness"]), ("weekend", weekend_counts, w["weekend_fairness"])):
            if weight <= 0 or not counts:
                continue
            top = m.new_int_var(0, max_days, f"max_{name}")
            for eid, cnt in counts.items():
                if isinstance(cnt, int) and cnt == 0:
                    continue
                pct = ctx.employees[eid].employment_pct
                m.add(cnt * 100 <= top * pct + 99)
            self.fair_terms.append((weight * 60, top))

    # ------------------------------------------------------------------ objectives
    def total_shortage(self):
        return sum(self.shortage.values()) if self.shortage else 0

    def full_objective(self):
        w = self.w
        terms = [w["shortage"] * 60 * self.total_shortage()]
        terms += [c * v for c, v in self.hour_terms]
        terms += [c * v for c, v in self.pref_terms]
        terms += [c * 60 * v for c, v in self.block_terms]
        terms += [c * v for c, v in self.fair_terms]
        if w["fill_to_max"]:
            terms.append(-w["fill_to_max"] * 60 * sum(self.fill_terms))
        return sum(terms)


def _solver(time_limit: float, seed: int, workers: int) -> cp_model.CpSolver:
    s = cp_model.CpSolver()
    s.parameters.max_time_in_seconds = max(1.0, time_limit)
    s.parameters.random_seed = int(seed)
    s.parameters.num_search_workers = int(workers)
    s.parameters.log_search_progress = False
    return s


def solve(ctx: PlanningContext, weights: dict, pending_leave: dict[int, set[date]] | None = None) -> SolveResult:
    t0 = time.perf_counter()
    limit = float(weights["time_limit_s"])
    seed, workers = int(weights["random_seed"]), int(weights["workers"])
    model = ScheduleModel(ctx, weights, pending_leave)
    m = model.m

    # phase 1: minimum total shortage under all hard rules
    m.minimize(model.total_shortage())
    # Phase 1 stops as soon as zero shortage is found (provably optimal), so a generous share
    # costs nothing in the easy case and matters when staffing is tight.
    s1 = _solver(limit * 0.6, seed, workers)
    st1 = s1.solve(m)
    phase1 = STATUS_NAMES.get(st1, str(st1))
    if st1 == cp_model.INFEASIBLE:
        return _failed(ctx, INFEASIBLE, phase1, phase1, t0, model)
    if st1 == cp_model.MODEL_INVALID:
        return _failed(ctx, ERROR, phase1, phase1, t0, model)
    if st1 not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return _failed(ctx, NO_SOLUTION, phase1, phase1, t0, model)
    best_short = int(round(s1.objective_value))
    proven_short = st1 == cp_model.OPTIMAL

    # phase 2: keep the shortage level, optimise the rest
    m.clear_hints()
    for v in model.x.values():
        m.add_hint(v, int(s1.value(v)))
    for v in model.shortage.values():
        m.add_hint(v, int(s1.value(v)))
    if model.shortage:
        m.add(model.total_shortage() <= best_short)
    m.minimize(model.full_objective())
    remaining = max(1.0, limit - (time.perf_counter() - t0))
    s2 = _solver(remaining, seed, workers)
    st2 = s2.solve(m)
    solver = s2 if st2 in (cp_model.OPTIMAL, cp_model.FEASIBLE) else s1
    st_final = st2 if solver is s2 else st1
    proposal = [{"employee_id": eid, "day": d.isoformat(), "shift_type_id": sid, "position_id": pid}
                for (eid, d, sid, pid), v in model.x.items() if solver.value(v)]
    shortages = []
    for (d, sid, pid), v in model.shortage.items():
        n = int(solver.value(v))
        if n:
            shortages.append({"day": d.isoformat(), "shift_type_id": sid, "position_id": pid, "missing": n})
    total_short = sum(x["missing"] for x in shortages)
    if total_short == 0:
        status = COMPLETE_OPTIMAL if st_final == cp_model.OPTIMAL and solver is s2 else COMPLETE
    else:
        status = INCOMPLETE_PROVEN if proven_short else INCOMPLETE_TIMEOUT
    res = SolveResult(status, STATUS_NAMES.get(st_final, str(st_final)), phase1, round(time.perf_counter() - t0, 2), proposal, shortages)
    res.summary = {
        "variables": len(model.x), "assignments": len(proposal), "locked_kept": len(model.locked),
        "missing_person_shifts": total_short, "objective": solver.objective_value if solver is s2 else None,
        "best_bound": solver.best_objective_bound if solver is s2 else None, "notes": model.notes,
    }
    res.diagnostics = diagnose(ctx, proposal, shortages)
    return res


def _failed(ctx: PlanningContext, status: str, solver_status: str, phase1: str, t0: float, model: ScheduleModel) -> SolveResult:
    res = SolveResult(status, solver_status, phase1, round(time.perf_counter() - t0, 2))
    engine = RuleEngine(ctx)
    locked_issues = [v.dict() for v in engine.validate_month(model.locked) if v.severity == HARD and v.code != "shortage"]
    res.summary = {"variables": len(model.x), "notes": model.notes}
    res.diagnostics = {"locked_conflicts": locked_issues[:200], "feasibility": feasibility(ctx)}
    return res


def diagnose(ctx: PlanningContext, proposal: list[dict], shortages: list[dict]) -> dict:
    """Explain each remaining shortage: why could the competent staff not be scheduled?"""
    items = [ctx.make_item(p["employee_id"], date.fromisoformat(p["day"]), p["shift_type_id"], p["position_id"]) for p in proposal]
    items += [a for a in ctx.assignments if a.locked]
    tmp = PlanningContext(**{**ctx.__dict__, "assignments": items})
    engine = RuleEngine(tmp)
    working = defaultdict(set)
    for it in items:
        working[it.day].add(it.employee_id)
    out = []
    for sh in shortages:
        d = date.fromisoformat(sh["day"])
        pos = ctx.positions[sh["position_id"]]
        reasons = defaultdict(int)
        competent = [e for e in ctx.employees.values() if e.active and ctx.eligible(e.id, pos.id)]
        for e in competent:
            if d in ctx.absences.get(e.id, {}):
                reasons["absence"] += 1
                continue
            if e.id in working[d]:
                reasons["working_elsewhere"] += 1
                continue
            cand = ctx.make_item(e.id, d, sh["shift_type_id"], pos.id)
            codes = {v.code for v in engine.check_change(cand) if v.severity == HARD}
            if codes & {"rest", "night_day", "overlap"}:
                reasons["rest_time"] += 1
            elif "consecutive_max" in codes:
                reasons["consecutive_days"] += 1
            elif "hours_cap" in codes:
                reasons["hours_exhausted"] += 1
            else:
                reasons["other"] += 1
        out.append({**sh, "competent_active": len(competent), "reasons": dict(reasons)})
    return {"shortages": out, "feasibility": feasibility(ctx)}


def feasibility(ctx: PlanningContext) -> dict:
    """Necessary-condition checks before/after solving (they cannot prove feasibility, only expose clear gaps)."""
    shifts = [s for s in ctx.shift_types.values() if s.active]
    positions = [p for p in ctx.positions.values() if p.active]
    active = [e for e in ctx.employees.values() if e.active]
    req_minutes, req_by_comp, per_day = 0, defaultdict(int), []
    for d in ctx.days:
        day_need = 0
        for s in shifts:
            for p in positions:
                r = ctx.staffing.requirement(p, s, d)
                req_minutes += r.min * s.duration_minutes
                req_by_comp[p.competency_id] += r.min
                day_need += r.min
        available = sum(1 for e in active if d not in ctx.absences.get(e.id, {}))
        per_day.append({"day": d.isoformat(), "required_person_shifts": day_need, "available_employees": available,
                        "ok": available >= day_need})
    capacity_minutes = sum((ctx.frames[e.id].target + ctx.frames[e.id].allowance + ctx.frames[e.id].overtime_cap) * 60 for e in active)
    comp = []
    for cid, need in req_by_comp.items():
        c = ctx.competencies.by_id.get(cid)
        holders = [e for e in active if cid in ctx.effective.get(e.id, set())]
        comp.append({"competency_id": cid, "competency": c.name if c else str(cid), "required_person_shifts": need,
                     "holders": len(holders)})
    return {
        "required_hours": round(req_minutes / 60), "capacity_hours": round(capacity_minutes / 60),
        "capacity_ok": capacity_minutes >= req_minutes, "active_employees": len(active),
        "days_short_of_people": [x for x in per_day if not x["ok"]], "competencies": comp,
    }
