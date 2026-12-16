"""Rule engine: one implementation of every working-time, competency and staffing rule.

Used for manual edits (single change), full-month validation (editor, publication, reports) and
to double-check optimizer output. Messages are Hungarian because they go straight to the UI.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from .context import PlanningContext, ShiftItem

HARD, SOFT, INFO = "hard", "soft", "info"


@dataclass
class Violation:
    code: str
    severity: str
    message: str
    employee_id: int | None = None
    day: str | None = None
    position_id: int | None = None
    shift_type_id: int | None = None
    assignment_id: int | None = None

    def dict(self) -> dict:
        return asdict(self)


def _fmt(d: date) -> str:
    return d.strftime("%Y.%m.%d.")


class RuleEngine:
    def __init__(self, ctx: PlanningContext):
        self.ctx = ctx
        self.r = ctx.rules

    # ------------------------------------------------------------------ per item
    def item_violations(self, it: ShiftItem) -> list[Violation]:
        ctx, out = self.ctx, []
        emp = ctx.employees.get(it.employee_id)
        pos = ctx.positions.get(it.position_id)
        st = ctx.shift_types.get(it.shift_type_id)
        base = dict(employee_id=it.employee_id, day=it.day.isoformat(), position_id=it.position_id, shift_type_id=it.shift_type_id, assignment_id=it.id)
        if not emp:
            return [Violation("unknown_employee", HARD, "Ismeretlen munkavállaló.", **base)]
        if not emp.active:
            out.append(Violation("inactive", HARD, f"{emp.name} inaktív munkavállaló, nem osztható be.", **base))
        if not pos or not pos.active:
            out.append(Violation("position_inactive", HARD, "A pozíció nem létezik vagy inaktív.", **base))
        if not st:
            out.append(Violation("shift_unknown", HARD, "Ismeretlen műszaktípus.", **base))
        if pos and st and not ctx.staffing.shift_allowed(st.id, pos):
            out.append(Violation("shift_not_allowed", HARD, f"A(z) {st.name} műszak nem használható a(z) {pos.name} pozíción.", **base))
        if pos and not ctx.eligible(it.employee_id, it.position_id):
            comp = ctx.competencies.by_id.get(pos.competency_id)
            out.append(Violation("competency", HARD, f"{emp.name} nem rendelkezik a(z) {pos.name} pozícióhoz szükséges kompetenciával ({comp.name if comp else '?'}).", **base))
        absence = ctx.absences.get(it.employee_id, {}).get(it.day)
        if absence:
            out.append(Violation("absence", HARD, f"{emp.name} jóváhagyott távolléten van ({_fmt(it.day)}).", **base))
        if pos and it.station and pos.stations and it.station not in pos.stations:
            out.append(Violation("station", HARD, f"A(z) {it.station} hely nem tartozik a(z) {pos.name} egységhez.", **base))
        return out

    # ------------------------------------------------------------------ per employee timeline
    def timeline_violations(self, employee_id: int, items: list[ShiftItem], focus: ShiftItem | None = None) -> list[Violation]:
        """Rules between shifts of one employee. With `focus`, only violations involving that shift are returned."""
        r, out = self.r, []
        emp = self.ctx.employees.get(employee_id)
        name = emp.name if emp else str(employee_id)
        items = sorted(items, key=lambda x: x.start)
        involved = (lambda *xs: focus is None or any(x is focus for x in xs))
        in_month = lambda d: self.ctx.first <= d <= self.ctx.last  # noqa: E731
        for a, b in zip(items, items[1:]):
            if not involved(a, b) or not (in_month(a.day) or in_month(b.day)):
                continue
            meta = dict(employee_id=employee_id, day=b.day.isoformat(), position_id=b.position_id, shift_type_id=b.shift_type_id, assignment_id=b.id)
            gap_h = (b.start - a.end).total_seconds() / 3600
            if a.day == b.day:
                out.append(Violation("double_shift", HARD, f"{name}: egy napon ({_fmt(b.day)}) csak egy műszak kezdődhet.", **meta))
                continue
            if b.start < a.end:
                out.append(Violation("overlap", HARD, f"{name}: egyidejű vagy átfedő műszakok ({_fmt(a.day)} és {_fmt(b.day)}).", **meta))
                continue
            if gap_h < r["min_rest_hours"]:
                out.append(Violation("rest", HARD, f"{name}: csak {gap_h:g} óra pihenőidő {_fmt(a.day)} és {_fmt(b.day)} között (minimum {r['min_rest_hours']} óra).", **meta))
            if r["forbid_night_then_day"] and a.is_night and not b.is_night and gap_h < 24:
                out.append(Violation("night_day", HARD, f"{name}: éjszakai műszak után közvetlenül nappali műszak ({_fmt(b.day)}).", **meta))
        # consecutive working days (a working day = a calendar day on which a shift starts)
        work_days = sorted({x.day for x in items})
        runs, run = [], []
        for d in work_days:
            if run and d - run[-1] == timedelta(days=1):
                run.append(d)
            else:
                if run:
                    runs.append(run)
                run = [d]
        if run:
            runs.append(run)
        long_ok = bool(self.ctx.prefs.get(employee_id) and self.ctx.prefs[employee_id].prefers_long_blocks)
        for run in runs:
            if focus is not None and focus.day not in run:
                continue
            if not any(in_month(d) for d in run):
                continue
            meta = dict(employee_id=employee_id, day=run[-1].isoformat())
            if len(run) > r["max_consecutive_days"]:
                out.append(Violation("consecutive_max", HARD, f"{name}: {len(run)} egymást követő munkanap ({_fmt(run[0])}–{_fmt(run[-1])}), a megengedett maximum {r['max_consecutive_days']}.", **meta))
            elif len(run) > r["preferred_consecutive_days"]:
                out.append(Violation("consecutive_pref", INFO if long_ok else SOFT,
                                     f"{name}: {len(run)} napos munkablokk ({_fmt(run[0])}–{_fmt(run[-1])}), a preferált legfeljebb {r['preferred_consecutive_days']}.", **meta))
        return out

    # ------------------------------------------------------------------ hours
    def hours_violations(self, employee_id: int, items: list[ShiftItem]) -> list[Violation]:
        f = self.ctx.frames.get(employee_id)
        emp = self.ctx.employees.get(employee_id)
        if not f or not emp:
            return []
        planned = sum(x.hours for x in items if self.ctx.first <= x.day <= self.ctx.last)
        over = planned - f.target - f.allowance
        meta = dict(employee_id=employee_id)
        if over > f.overtime_cap + 1e-6:
            why = "nem vállalt túlórát" if f.overtime_cap == 0 else f"legfeljebb {f.overtime_cap:g} óra túlórát vállalt"
            return [Violation("hours_cap", HARD, f"{emp.name}: {planned:g} tervezett óra a {f.target:g} órás keret mellett – {why}.", **meta)]
        if over > 1e-6:
            return [Violation("overtime", INFO, f"{emp.name}: {over:g} óra vállalt túlóra.", **meta)]
        return []

    # ------------------------------------------------------------------ single change
    def check_change(self, new: ShiftItem, exclude_ids: set[int] = frozenset()) -> list[Violation]:
        """Violations caused by adding `new` (optionally replacing assignments in exclude_ids)."""
        ctx = self.ctx
        out = self.item_violations(new)
        mine = [x for x in ctx.assignments + ctx.neighbours if x.employee_id == new.employee_id and x.id not in exclude_ids]
        out += self.timeline_violations(new.employee_id, mine + [new], focus=new)
        out += [v for v in self.hours_violations(new.employee_id, mine + [new]) if v.severity == HARD]
        if new.position_id in ctx.positions and new.shift_type_id in ctx.shift_types:
            req = ctx.requirement(new.position_id, new.shift_type_id, new.day)
            same = sum(1 for x in ctx.assignments if x.id not in exclude_ids and x.day == new.day
                       and x.position_id == new.position_id and x.shift_type_id == new.shift_type_id)
            if same + 1 > req.max:
                out.append(Violation("max_staff", HARD, f"{ctx.positions[new.position_id].name}: a maximumlétszám ({req.max} fő) betelt.",
                                     day=new.day.isoformat(), position_id=new.position_id, shift_type_id=new.shift_type_id))
        return out

    def check_swap(self, a: ShiftItem, b: ShiftItem) -> list[Violation]:
        """Violations of exchanging two existing shifts between their employees (positions and counts stay the same)."""
        ctx = self.ctx
        new_a = ctx.make_item(b.employee_id, a.day, a.shift_type_id, a.position_id, id=a.id, station=a.station)
        new_b = ctx.make_item(a.employee_id, b.day, b.shift_type_id, b.position_id, id=b.id, station=b.station)
        exclude = {a.id, b.id}
        out = self.item_violations(new_a) + self.item_violations(new_b)
        for new in (new_a, new_b):
            mine = [x for x in ctx.assignments + ctx.neighbours if x.employee_id == new.employee_id and x.id not in exclude]
            out += self.timeline_violations(new.employee_id, mine + [new], focus=new)
            out += [v for v in self.hours_violations(new.employee_id, mine + [new]) if v.severity == HARD]
        return out

    # ------------------------------------------------------------------ whole month
    def coverage(self, items: list[ShiftItem] | None = None) -> list[dict]:
        ctx = self.ctx
        items = ctx.assignments if items is None else items
        count = Counter((x.day, x.shift_type_id, x.position_id) for x in items)
        out = []
        for d in ctx.days:
            for st in sorted((s for s in ctx.shift_types.values() if s.active), key=lambda s: s.sort_order):
                for p in sorted((p for p in ctx.positions.values() if p.active), key=lambda p: p.sort_order):
                    req = ctx.staffing.requirement(p, st, d)
                    n = count.get((d, st.id, p.id), 0)
                    if req.max == 0 and n == 0:
                        continue
                    out.append({"day": d.isoformat(), "shift_type_id": st.id, "position_id": p.id, "count": n, "min": req.min, "max": req.max})
        return out

    def validate_month(self, items: list[ShiftItem] | None = None) -> list[Violation]:
        ctx = self.ctx
        items = ctx.assignments if items is None else items
        out: list[Violation] = []
        for it in items:
            out += self.item_violations(it)
        by_emp: dict[int, list[ShiftItem]] = defaultdict(list)
        for it in items + ctx.neighbours:
            by_emp[it.employee_id].append(it)
        for eid, its in by_emp.items():
            if not any(ctx.first <= x.day <= ctx.last for x in its):
                continue
            out += self.timeline_violations(eid, its)
            out += self.hours_violations(eid, its)
        for c in self.coverage(items):
            name = ctx.positions[c["position_id"]].name
            st = ctx.shift_types[c["shift_type_id"]].name
            meta = dict(day=c["day"], position_id=c["position_id"], shift_type_id=c["shift_type_id"])
            if c["count"] > c["max"]:
                out.append(Violation("max_staff", HARD, f"{c['day']} {st} – {name}: {c['count']} fő a megengedett {c['max']} helyett.", **meta))
            elif c["count"] < c["min"]:
                out.append(Violation("shortage", HARD, f"{c['day']} {st} – {name}: {c['min'] - c['count']} fő hiányzik (minimum {c['min']}).", **meta))
        return out


def summarize(violations: list[Violation]) -> dict:
    by = Counter(v.severity for v in violations)
    codes = Counter(v.code for v in violations)
    return {"hard": by.get(HARD, 0), "soft": by.get(SOFT, 0), "info": by.get(INFO, 0),
            "shortages": codes.get("shortage", 0), "rule_violations": by.get(HARD, 0) - codes.get("shortage", 0), "codes": dict(codes)}
