"""Management dashboard and exports."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response

from ..security import DB, Manager
from ..services import reports as repsvc
from .common import audit, valid_month

router = APIRouter(tags=["Vezetői dashboard és riportok"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/reports/{month}")
def report(month: str, u: Manager, db: DB):
    valid_month(month)
    return repsvc.month_report(db, month)


@router.get("/reports/{month}/export.xlsx")
def export_xlsx(month: str, u: Manager, db: DB):
    valid_month(month)
    data = repsvc.export_xlsx(db, month)
    audit(db, u, "report.export", f"{month} xlsx", "report")
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="beosztas-{month}.xlsx"'})


@router.get("/reports/{month}/schedule.pdf")
def export_schedule_pdf(month: str, u: Manager, db: DB):
    valid_month(month)
    data = repsvc.export_pdf(db, month, "schedule")
    audit(db, u, "report.export", f"{month} beosztás pdf", "report")
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="beosztas-{month}.pdf"'})


@router.get("/reports/{month}/report.pdf")
def export_report_pdf(month: str, u: Manager, db: DB):
    valid_month(month)
    data = repsvc.export_pdf(db, month, "report")
    audit(db, u, "report.export", f"{month} kimutatás pdf", "report")
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="kimutatas-{month}.pdf"'})
