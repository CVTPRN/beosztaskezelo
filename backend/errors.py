"""Hungarian error responses (JSON for the API, HTML pages for browsers)."""
from __future__ import annotations

import logging
import secrets

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import ROOT

log = logging.getLogger("beosztas")

HTTP_MESSAGES = {
    400: "Hibás kérés.", 401: "Bejelentkezés szükséges.", 403: "Nincs jogosultságod ehhez a művelethez.",
    404: "A kért erőforrás nem található.", 405: "Ez a művelet ezen a címen nem engedélyezett.",
    409: "A művelet ütközik a jelenlegi állapottal.", 413: "A kérés túl nagy.", 415: "Nem támogatott adatformátum.",
    422: "Hibás adatok.", 429: "Túl sok kérés, próbáld újra később.", 500: "Váratlan szerverhiba történt.",
    503: "A szolgáltatás átmenetileg nem érhető el.",
}
ERROR_PAGES = {
    404: ("Ez az oldal ma szabadnapos.", "Kerestük a beosztásban, a kérelmek között, még a gyógyszerkocsi alatt is – de nincs itt. Lehet, hogy elírtad a címet, vagy az oldal közben műszakot cserélt valakivel."),
    405: ("Ez így nem fog menni.", "Ezen a címen ez a művelet nem engedélyezett."),
    500: ("Valami félrecsúszott a műszakátadáson.", "A szerver váratlan hibába futott. Próbáld újra egy kicsit később."),
}
FIELD_LABELS = {
    "username": "Felhasználónév", "password": "Jelszó", "name": "Név", "job": "Munkakör", "code": "Kód",
    "active": "Állapot", "competencies": "Kompetenciák", "day": "Nap", "end_day": "Befejező nap",
    "employee_id": "Munkatárs", "position_id": "Pozíció", "shift_type_id": "Műszak", "note": "Megjegyzés", "month": "Hónap",
    "published": "Publikálás", "deadline": "Határidő", "kind": "Típus", "assignment_id": "Műszak", "status": "Állapot",
    "title": "Cím", "body": "Tartalom", "working": "Állapot", "score": "Pontszám", "overtime": "Túlóra", "max_hours": "Maximális túlóra",
    "employment_pct": "Foglalkoztatási arány", "individual_monthly_hours": "Egyéni havi keret", "default_min": "Minimum létszám",
    "default_max": "Maximum létszám", "min_staff": "Minimum létszám", "max_staff": "Maximum létszám", "start_time": "Kezdés",
    "duration_minutes": "Időtartam", "target_hours": "Óraszám", "station": "Munkahely", "section_id": "Részleg",
    "competency_id": "Kompetencia", "hierarchy_level": "Hierarchiaszint", "weekday": "Hét napja", "data": "Beállítások",
}


def _validation_message(e: dict) -> str:
    t, ctx = e.get("type", ""), e.get("ctx") or {}
    if t == "missing":
        return "kötelező mező"
    if t == "string_too_short":
        return f"legalább {ctx.get('min_length')} karakter szükséges"
    if t == "string_too_long":
        return f"legfeljebb {ctx.get('max_length')} karakter lehet"
    if t == "too_long":
        return f"legfeljebb {ctx.get('max_length')} elem lehet"
    if t == "greater_than_equal":
        return f"legalább {ctx.get('ge')} legyen"
    if t == "less_than_equal":
        return f"legfeljebb {ctx.get('le')} legyen"
    if t == "string_pattern_mismatch":
        return "érvénytelen formátum"
    if t.startswith("int_"):
        return "egész számot adj meg"
    if t.startswith("bool_"):
        return "igen/nem értéket adj meg"
    if t.startswith("date_"):
        return "érvényes dátumot adj meg (ÉÉÉÉ-HH-NN)"
    if t.startswith("string_"):
        return "szöveget adj meg"
    if t == "literal_error":
        return "nem megengedett érték"
    if t == "json_invalid":
        return "hibás JSON formátum"
    if t == "value_error":
        return str(ctx.get("error", e.get("msg", "érvénytelen érték")))
    return e.get("msg", "érvénytelen érték")


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api") or "text/html" not in request.headers.get("accept", "")


def error_page(code: int, extra: str = "") -> HTMLResponse:
    title, text = ERROR_PAGES.get(code, (HTTP_MESSAGES.get(code, "Hiba történt."), "Kérjük, próbáld újra, vagy térj vissza a kezdőlapra."))
    page = (ROOT / "frontend" / "error.html").read_text(encoding="utf-8")
    for k, v in {"{{code}}": str(code), "{{title}}": title, "{{text}}": text, "{{extra}}": extra}.items():
        page = page.replace(k, v)
    return HTMLResponse(page, status_code=code)


class RuleViolationError(HTTPException):
    """409 carrying the rule-engine violations, so the UI can list them."""

    def __init__(self, message: str, violations: list[dict]):
        super().__init__(409, message)
        self.violations = violations


def install(app: FastAPI) -> None:
    @app.exception_handler(RuleViolationError)
    async def rule_error(request: Request, exc: RuleViolationError):
        return JSONResponse({"detail": exc.detail, "status": 409, "violations": exc.violations}, status_code=409)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        default = HTTPException(exc.status_code).detail
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail != default else HTTP_MESSAGES.get(exc.status_code, "Hiba történt.")
        if not _wants_json(request):
            return error_page(exc.status_code)
        return JSONResponse({"detail": detail, "status": exc.status_code}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = []
        for e in exc.errors():
            loc = [str(x) for x in e.get("loc", ()) if x not in ("body", "query", "path")]
            field = loc[0] if loc else ""
            errors.append({"field": field, "label": FIELD_LABELS.get(field, field or "Kérés"), "message": _validation_message(e)})
        detail = "Hibás adatok: " + "; ".join(f"{x['label']}: {x['message']}" for x in errors) if errors else HTTP_MESSAGES[422]
        return JSONResponse({"detail": detail, "status": 422, "errors": errors}, status_code=422)

    @app.exception_handler(IntegrityError)
    async def integrity_error(request: Request, exc: IntegrityError):
        log.warning("Integrity error on %s: %s", request.url.path, exc.orig)
        return JSONResponse({"detail": "Az adatok ütköznek egy meglévő rekorddal vagy hivatkozással.", "status": 409}, status_code=409)

    @app.exception_handler(OperationalError)
    async def operational_error(request: Request, exc: OperationalError):
        error_id = secrets.token_hex(4)
        log.exception("Database error %s on %s", error_id, request.url.path)
        return JSONResponse({"detail": "Az adatbázis átmenetileg nem érhető el vagy foglalt. Próbáld újra pár másodperc múlva.", "status": 503, "error_id": error_id}, status_code=503)

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception):
        error_id = secrets.token_hex(4)
        log.exception("Unhandled error %s on %s %s", error_id, request.method, request.url.path)
        if not _wants_json(request):
            return error_page(500, f"Hibakód: {error_id}")
        return JSONResponse({"detail": f"{HTTP_MESSAGES[500]} Hibakód: {error_id}", "status": 500, "error_id": error_id}, status_code=500)
