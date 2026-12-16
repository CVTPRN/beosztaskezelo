"""Management dashboard metrics and Excel / PDF exports."""
from __future__ import annotations

import io
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import GenerationRun, MonthPlan
from .context import PlanningContext, load_context
from .hours import account_all
from .rules import HARD, RuleEngine, summarize

WEEKDAYS = ["H", "K", "Sze", "Cs", "P", "Szo", "V"]


def _dist(values: list[int]) -> dict:
    if not values:
        return {"min": 0, "max": 0, "avg": 0, "stdev": 0}
    return {"min": min(values), "max": max(values), "avg": round(statistics.mean(values), 2),
            "stdev": round(statistics.pstdev(values), 2)}


def month_report(db: Session, month: str, ctx: PlanningContext | None = None) -> dict:
    ctx = ctx or load_context(db, month)
    engine = RuleEngine(ctx)
    vs = engine.validate_month()
    summ = summarize(vs)
    cov = engine.coverage()
    with_min = [c for c in cov if c["min"] > 0]
    met = sum(1 for c in with_min if c["count"] >= c["min"])
    missing = sum(max(0, c["min"] - c["count"]) for c in cov)
    miss = {(str(c["day"]), c["shift_type_id"], c["position_id"]): c["min"] - c["count"] for c in cov if c["count"] < c["min"]}
    hours = account_all(ctx)
    names = {e.id: e.name for e in ctx.employees.values()}
    active_rows = [h for h in hours if ctx.employees[h["employee_id"]].active]
    # wishes
    by_day = defaultdict(dict)
    for it in ctx.assignments:
        by_day[it.employee_id][it.day] = it
    wish_stats = Counter()
    for eid, wishes in ctx.wishes.items():
        for d, w in wishes.items():
            work = by_day.get(eid, {}).get(d)
            if w.kind in ("off", "leave"):
                wish_stats[f"{w.kind}_total"] += 1
                wish_stats[f"{w.kind}_met"] += int(work is None)
    # marked shifts: share of the shifts of employees with marks that fall on a marked shift
    for eid, marks in ctx.shift_wishes.items():
        for it in by_day.get(eid, {}).values():
            wish_stats["shift_total"] += 1
            wish_stats["shift_met"] += int(it.shift_type_id in marks.get(it.day, set()))
    pref_total = wish_stats["shift_total"] + wish_stats["off_total"] + wish_stats["leave_total"]
    pref_met = wish_stats["shift_met"] + wish_stats["off_met"] + wish_stats["leave_met"]
    competent = sum(1 for it in ctx.assignments if ctx.eligible(it.employee_id, it.position_id))
    full_time = [h for h in active_rows if ctx.employees[h["employee_id"]].employment_pct == 100]
    plan = db.get(MonthPlan, month)
    last_run = db.scalars(select(GenerationRun).where(GenerationRun.month == month).order_by(GenerationRun.id.desc()).limit(1)).first()
    applied_run = db.scalars(select(GenerationRun).where(GenerationRun.month == month, GenerationRun.applied_at.is_not(None))
                             .order_by(GenerationRun.id.desc()).limit(1)).first()
    deviation = [h["deviation"] for h in active_rows]
    return {
        "month": month, "published": bool(plan and plan.published), "approved": bool(plan and plan.approved_at),
        "assignments": len(ctx.assignments), "planned_hours": round(sum(h["planned"] for h in hours), 1),
        "coverage": {"slots_with_minimum": len(with_min), "slots_met": met,
                     "percent": round(100 * met / len(with_min), 1) if with_min else 100.0, "missing_person_shifts": missing},
        "violations": summ,
        "preferences": {**dict(wish_stats), "total": pref_total, "met": pref_met,
                        "percent": round(100 * pref_met / pref_total, 1) if pref_total else None},
        "hours": {"target_total": round(sum(h["target"] for h in active_rows), 1), "planned_total": round(sum(h["planned"] for h in active_rows), 1),
                  "avg_abs_deviation": round(statistics.mean(abs(x) for x in deviation), 2) if deviation else 0,
                  "under_target": sum(1 for x in deviation if x < -6), "over_target": sum(1 for h in active_rows if h["overtime"] > 0)},
        "overtime_total": round(sum(h["overtime"] for h in hours), 1),
        "nights": {**_dist([h["nights"] for h in full_time]), "per_employee": sorted(({"employee_id": h["employee_id"], "name": names[h["employee_id"]], "count": h["nights"]} for h in active_rows), key=lambda x: -x["count"])},
        "weekends": {**_dist([h["weekend"] for h in full_time]), "per_employee": sorted(({"employee_id": h["employee_id"], "name": names[h["employee_id"]], "count": h["weekend"]} for h in active_rows), key=lambda x: -x["count"])},
        "competency_coverage": {"assignments": len(ctx.assignments), "competent": competent,
                                "percent": round(100 * competent / len(ctx.assignments), 1) if ctx.assignments else 100.0},
        "generation": {"last_run": {"id": last_run.id, "status": last_run.status, "duration_s": last_run.duration_s, "created": last_run.created.isoformat()} if last_run else None,
                       "applied_run": {"id": applied_run.id, "status": applied_run.status, "duration_s": applied_run.duration_s} if applied_run else None},
        "hours_by_employee": [{**h, "name": names[h["employee_id"]]} for h in hours],
        "shortages": [{**v.dict(), "missing": miss.get((v.day, v.shift_type_id, v.position_id), 1)} for v in vs if v.code == "shortage"][:300],
        "hard_violations": [v.dict() for v in vs if v.severity == HARD and v.code != "shortage"][:300],
    }


# ------------------------------------------------------------------ exports
def _grid(ctx: PlanningContext) -> tuple[list, list[list[str]]]:
    by = {(it.employee_id, it.day): it for it in ctx.assignments}
    pos = ctx.positions
    sts = ctx.shift_types
    emp_ids = sorted({it.employee_id for it in ctx.assignments} | {e.id for e in ctx.employees.values() if e.active},
                     key=lambda i: ctx.employees[i].name)
    rows = []
    for eid in emp_ids:
        cells = []
        for d in ctx.days:
            it = by.get((eid, d))
            cells.append(f"{sts[it.shift_type_id].code} {pos[it.position_id].code}" if it else "")
        rows.append([ctx.employees[eid].name] + cells)
    return emp_ids, rows


def export_xlsx(db: Session, month: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    ctx = load_context(db, month)
    rep = month_report(db, month, ctx)
    wb = Workbook()
    ws = wb.active
    ws.title = "Beosztás"
    ws.append([f"Beosztás – {month} ({'publikált' if rep['published'] else 'tervezet'}) – fiktív tesztadat"])
    ws.append(["Munkatárs"] + [f"{d.day}. {WEEKDAYS[d.weekday()]}" for d in ctx.days] + ["Óra", "Keret"])
    hours = {h["employee_id"]: h for h in rep["hours_by_employee"]}
    emp_ids, rows = _grid(ctx)
    night = PatternFill("solid", fgColor="E3E8FA")
    day_fill = PatternFill("solid", fgColor="D8EFEB")
    for eid, row in zip(emp_ids, rows):
        h = hours.get(eid, {})
        ws.append(row + [h.get("planned", 0), h.get("target", 0)])
        r = ws.max_row
        for j, d in enumerate(ctx.days, start=2):
            v = ws.cell(r, j).value
            if v:
                ws.cell(r, j).fill = night if v.startswith(tuple(s.code for s in ctx.shift_types.values() if s.is_night)) else day_fill
    ws.column_dimensions["A"].width = 24
    for j in range(2, len(ctx.days) + 4):
        ws.column_dimensions[get_column_letter(j)].width = 9
    ws.freeze_panes = "B3"
    ws["A1"].font = Font(bold=True, size=13)
    for c in ws[2]:
        c.font = Font(bold=True)
        c.alignment = Alignment(horizontal="center")

    ws2 = wb.create_sheet("Lefedettség")
    ws2.append(["Nap", "Műszak", "Pozíció", "Létszám", "Minimum", "Maximum", "Hiány"])
    for c in RuleEngine(ctx).coverage():
        ws2.append([c["day"], ctx.shift_types[c["shift_type_id"]].name, ctx.positions[c["position_id"]].name, c["count"], c["min"], c["max"],
                    max(0, c["min"] - c["count"])])
    ws3 = wb.create_sheet("Munkaidőkeret")
    ws3.append(["Munkatárs", "Alapkeret", "Jóváírt távollét", "Áthozott", "Tervezendő", "Tervezett", "Túlóra", "Fennmaradó", "Továbbvitt", "Éjszaka", "Hétvége"])
    for h in rep["hours_by_employee"]:
        ws3.append([h["name"], h["base"], h["credited"], h["carry_in"], h["target"], h["planned"], h["overtime"], h["remaining"], h["carry_out"], h["nights"], h["weekend"]])
    ws4 = wb.create_sheet("Mutatók")
    for k, v in [("Minimumlétszám-lefedettség (%)", rep["coverage"]["percent"]), ("Hiányzó fő-műszak", rep["coverage"]["missing_person_shifts"]),
                 ("Kötelező szabálysértés", rep["violations"]["rule_violations"]), ("Preferenciák teljesülése (%)", rep["preferences"]["percent"]),
                 ("Összes túlóra (óra)", rep["overtime_total"]), ("Kompetencia-lefedettség (%)", rep["competency_coverage"]["percent"]),
                 ("Éjszakák (min / átlag / max, teljes munkaidős)", f"{rep['nights']['min']} / {rep['nights']['avg']} / {rep['nights']['max']}"),
                 ("Hétvégi műszakok (min / átlag / max)", f"{rep['weekends']['min']} / {rep['weekends']['avg']} / {rep['weekends']['max']}"),
                 ("Generálási idő (mp)", (rep["generation"]["applied_run"] or {}).get("duration_s"))]:
        ws4.append([k, v])
    ws4.column_dimensions["A"].width = 48
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


_FONT = None


def _pdf_font() -> tuple[str, str]:
    global _FONT
    if _FONT:
        return _FONT
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for regular, bold in [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
                          ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf")]:
        if Path(regular).exists():
            pdfmetrics.registerFont(TTFont("AppSans", regular))
            pdfmetrics.registerFont(TTFont("AppSans-Bold", bold if Path(bold).exists() else regular))
            _FONT = ("AppSans", "AppSans-Bold")
            return _FONT
    _FONT = ("Helvetica", "Helvetica-Bold")
    return _FONT


def _pdf_text(s: str) -> str:
    if _pdf_font()[0] == "Helvetica":  # core fonts lack ő/ű
        return str(s).translate(str.maketrans({"ő": "ö", "ű": "ü", "Ő": "Ö", "Ű": "Ü", "–": "-"}))
    return str(s)


def export_pdf(db: Session, month: str, kind: str = "schedule") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A3, A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    font, bold = _pdf_font()
    ctx = load_context(db, month)
    rep = month_report(db, month, ctx)
    buf = io.BytesIO()
    page = landscape(A3) if kind == "schedule" else A4
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm,
                            title=f"Beosztás {month}")
    h1 = ParagraphStyle("h1", fontName=bold, fontSize=14, spaceAfter=6)
    small = ParagraphStyle("s", fontName=font, fontSize=8, textColor=colors.HexColor("#555555"))
    story = [Paragraph(_pdf_text(f"{'Havi beosztás' if kind == 'schedule' else 'Vezetői kimutatás'} – {month}"), h1),
             Paragraph(_pdf_text(f"{'Publikált' if rep['published'] else 'Tervezet'} · fiktív tesztadat, nem valós munkautasítás · készült: {datetime.now():%Y-%m-%d %H:%M}"), small),
             Spacer(1, 4 * mm)]
    if kind == "schedule":
        emp_ids, rows = _grid(ctx)
        head = ["Munkatárs"] + [f"{d.day}\n{WEEKDAYS[d.weekday()]}" for d in ctx.days]
        data = [head] + [[_pdf_text(r[0])] + [c.replace(" ", "\n", 1) for c in r[1:]] for r in rows]
        col = (page[0] - 20 * mm - 42 * mm) / len(ctx.days)
        t = Table(data, colWidths=[42 * mm] + [col] * len(ctx.days), repeatRows=1)
        style = [("FONT", (0, 0), (-1, -1), font, 5.5), ("FONT", (0, 0), (-1, 0), bold, 6), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c8d3d8")),
                 ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7f5f3"))]
        night_codes = tuple(s.code for s in ctx.shift_types.values() if s.is_night)
        for i, r in enumerate(rows, start=1):
            for j, c in enumerate(r[1:], start=1):
                if c:
                    style.append(("BACKGROUND", (j, i), (j, i), colors.HexColor("#e3e8fa" if c.startswith(night_codes) else "#d8efeb")))
        for j, d in enumerate(ctx.days, start=1):
            if d.weekday() >= 5 or ctx.cal.is_holiday(d):
                style.append(("TEXTCOLOR", (j, 0), (j, 0), colors.HexColor("#b3362e")))
        t.setStyle(TableStyle(style))
        story.append(t)
    else:
        rows = [["Mutató", "Érték"],
                ["Minimumlétszám-lefedettség", f"{rep['coverage']['percent']}% ({rep['coverage']['slots_met']}/{rep['coverage']['slots_with_minimum']})"],
                ["Hiányzó fő-műszak", rep["coverage"]["missing_person_shifts"]], ["Kötelező szabálysértés", rep["violations"]["rule_violations"]],
                ["Preferenciák teljesülése", f"{rep['preferences']['percent']}%" if rep["preferences"]["percent"] is not None else "nincs igény"],
                ["Tervezett / elvárt óra", f"{rep['hours']['planned_total']} / {rep['hours']['target_total']}"],
                ["Összes túlóra", f"{rep['overtime_total']} óra"], ["Kompetencia-lefedettség", f"{rep['competency_coverage']['percent']}%"],
                ["Éjszakai műszakok (min/átlag/max)", f"{rep['nights']['min']} / {rep['nights']['avg']} / {rep['nights']['max']}"],
                ["Hétvégi műszakok (min/átlag/max)", f"{rep['weekends']['min']} / {rep['weekends']['avg']} / {rep['weekends']['max']}"],
                ["Generálási idő", f"{(rep['generation']['applied_run'] or {}).get('duration_s', '—')} mp"]]
        t = Table([[_pdf_text(a), _pdf_text(b)] for a, b in rows], colWidths=[90 * mm, 80 * mm])
        t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), font, 9), ("FONT", (0, 0), (-1, 0), bold, 9), ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7f5f3"))]))
        story += [t, Spacer(1, 6 * mm), Paragraph(_pdf_text("Munkaidőkeret munkatársanként"), h1)]
        hrows = [["Munkatárs", "Tervezendő", "Tervezett", "Túlóra", "Továbbvitt", "Éjszaka", "Hétvége"]]
        hrows += [[_pdf_text(h["name"]), h["target"], h["planned"], h["overtime"], h["carry_out"], h["nights"], h["weekend"]] for h in rep["hours_by_employee"]]
        t2 = Table(hrows, repeatRows=1)
        t2.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), font, 7), ("FONT", (0, 0), (-1, 0), bold, 7), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c8d3d8"))]))
        story.append(t2)
    doc.build(story)
    return buf.getvalue()
