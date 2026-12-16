"""Standalone synthetic-data test application; never connects to the reference service."""
import calendar
import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager, asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response, Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.environ.get("BEOSZTAS_DB", str(ROOT / "data" / "demo.sqlite3")))
COOKIE = "beosztas_demo"
SHIFT_HOURS = {"N": 12, "É": 12, "R": 8}
KIND_LABELS = {"absence": "Távollét", "day_off": "Szabadnap", "shift_request": "Műszakigény", "swap": "Műszakcsere", "overtime": "Túlóra", "sick": "Betegség", "idea": "Ötlet", "offer": "Felajánlás"}
KINDS = set(KIND_LABELS)
STATUS_LABELS = {"approved": "jóváhagyva", "rejected": "elutasítva", "cancelled": "visszavonva"}
SECRET = os.environ.get("DEMO_PASSWORD", "Helyi-demo-2026!")
log = logging.getLogger("beosztas")
def now(): return datetime.now(timezone.utc).isoformat()
def month_now(): return date.today().strftime("%Y-%m")
def fail(code, message): raise HTTPException(code, message)
MONTH_RE = re.compile(r"\d{4}-\d{2}")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
def valid_month(month):
    # Strict YYYY-MM: Python 3.11+ fromisoformat also accepts e.g. "2026W51", which would break LIKE 'YYYY-MM%' queries.
    try:
        if not isinstance(month, str) or not MONTH_RE.fullmatch(month): raise ValueError()
        d = date.fromisoformat(month + "-01")
        return d.year, d.month
    except (ValueError, TypeError): fail(422, "Érvénytelen hónap.")
def valid_date(value):
    # Strict YYYY-MM-DD: days are stored and compared as text, so "20261215" or "2026-W51-2" must be rejected.
    try:
        if not isinstance(value, str) or not DATE_RE.fullmatch(value): raise ValueError()
        return date.fromisoformat(value)
    except (ValueError, TypeError): fail(422, "Érvénytelen dátum.")
def digest(token): return hashlib.sha256(token.encode()).hexdigest()
def password_hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 310000).hex()

@contextmanager
def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
def rows(c, q, args=()): return [dict(r) for r in c.execute(q, args)]
def one(c, q, args=()): 
    r = c.execute(q, args).fetchone()
    return dict(r) if r else None

SCHEMA = """
CREATE TABLE IF NOT EXISTS employees(id INTEGER PRIMARY KEY, name TEXT NOT NULL, job TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, monthly_hours INTEGER NOT NULL CHECK(monthly_hours BETWEEN 1 AND 300));
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, salt TEXT NOT NULL, password TEXT NOT NULL, role TEXT CHECK(role IN ('admin','staff')) NOT NULL, employee_id INTEGER REFERENCES employees(id));
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id) ON DELETE CASCADE, csrf TEXT NOT NULL, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS positions(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 30));
CREATE TABLE IF NOT EXISTS competencies(employee_id INTEGER REFERENCES employees(id), position_id INTEGER REFERENCES positions(id), PRIMARY KEY(employee_id, position_id));
CREATE TABLE IF NOT EXISTS months(month TEXT PRIMARY KEY, published INTEGER NOT NULL DEFAULT 0, deadline TEXT);
CREATE TABLE IF NOT EXISTS assignments(id INTEGER PRIMARY KEY, day TEXT NOT NULL, employee_id INTEGER REFERENCES employees(id), position_id INTEGER REFERENCES positions(id), shift TEXT CHECK(shift IN ('N','É','R')), note TEXT NOT NULL DEFAULT '', UNIQUE(day,employee_id));
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY, employee_id INTEGER REFERENCES employees(id), kind TEXT NOT NULL, day TEXT NOT NULL, end_day TEXT NOT NULL, note TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', assignment_id INTEGER REFERENCES assignments(id) ON DELETE SET NULL, target_employee INTEGER REFERENCES employees(id), created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, employee_id INTEGER REFERENCES employees(id), text TEXT NOT NULL, read INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS documents(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, UNIQUE(title,version));
CREATE TABLE IF NOT EXISTS acknowledgements(document_id INTEGER REFERENCES documents(id), user_id INTEGER REFERENCES users(id), at TEXT NOT NULL, PRIMARY KEY(document_id,user_id));
CREATE TABLE IF NOT EXISTS devices(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, working INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL DEFAULT '', changed TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evaluations(id INTEGER PRIMARY KEY, employee_id INTEGER REFERENCES employees(id), author_id INTEGER REFERENCES users(id), month TEXT NOT NULL, score INTEGER CHECK(score BETWEEN 1 AND 5), note TEXT NOT NULL, UNIQUE(employee_id,author_id,month));
CREATE TABLE IF NOT EXISTS preferences(employee_id INTEGER REFERENCES employees(id), month TEXT NOT NULL, overtime INTEGER NOT NULL DEFAULT 0, max_hours INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(employee_id,month));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, actor INTEGER REFERENCES users(id), action TEXT NOT NULL, detail TEXT NOT NULL, created TEXT NOT NULL);
"""
def audit(c, u, action, detail=""): c.execute("INSERT INTO audit(actor,action,detail,created) VALUES(?,?,?,?)",(u["id"],action,detail,now()))
def notify(c, emp, text): c.execute("INSERT INTO notifications(employee_id,text,created) VALUES(?,?,?)",(emp,text,now()))
def init():
    with db() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]: return
        c.executemany("INSERT INTO employees(name,job,monthly_hours) VALUES(?,?,?)",[
            ("Teszt Anna","Ápoló",168),("Teszt Béla","Ápoló",168),("Minta Csilla","Műszakvezető",168),
            ("Minta Dániel","Betegkísérő",160),("Demó Eszter","Ápoló",160),("Demó Ferenc","Ápoló",168)])
        c.executemany("INSERT INTO positions(name,capacity) VALUES(?,?)",[("Triázs",2),("Megfigyelő",2),("Műszakvezető",1),("Betegkísérés",2)])
        c.executemany("INSERT INTO competencies VALUES(?,?)",[(e,p) for e in (1,2,5,6) for p in (1,2)]+[(3,1),(3,2),(3,3),(4,4)])
        for user,role,emp in [("admin","admin",3),("dolgozo","staff",1)]:
            salt=secrets.token_hex(16)
            c.execute("INSERT INTO users(username,salt,password,role,employee_id) VALUES(?,?,?,?,?)",(user,salt,password_hash(SECRET,salt),role,emp))
        m=month_now()
        c.execute("INSERT INTO months(month) VALUES(?)",(m,))
        for day in range(1,8):
            c.execute("INSERT INTO assignments(day,employee_id,position_id,shift) VALUES(?,?,?,?)",(f"{m}-{day:02d}",1+(day%2),1,"N"))
            c.execute("INSERT INTO assignments(day,employee_id,position_id,shift) VALUES(?,?,?,?)",(f"{m}-{day:02d}",3,3,"N"))
        c.execute("INSERT INTO documents(title,body,created) VALUES(?,?,?)",("Tesztkörnyezet használata","Kizárólag kitalált adatokkal használható. A beosztás nem valós munkautasítás.",now()))
        c.executemany("INSERT INTO devices(name,working,changed) VALUES(?,?,?)",[("Demo eszköz A",1,now()),("Demo eszköz B",0,now())])
        notify(c,1,"Üdv a beosztáskezelő tesztkörnyezetében.")

@asynccontextmanager
async def lifespan(app):
    init()
    yield
app=FastAPI(title="Beosztáskezelő – teszt API",version="0.2.0",lifespan=lifespan)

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
    "username": "Felhasználónév", "password": "Jelszó", "name": "Név", "job": "Munkakör", "monthly_hours": "Havi órakeret",
    "active": "Állapot", "positions": "Kompetenciák", "capacity": "Kapacitás", "day": "Nap", "end_day": "Befejező nap",
    "employee_id": "Munkatárs", "position_id": "Pozíció", "shift": "Műszak", "note": "Megjegyzés", "month": "Hónap",
    "first_day": "Első nap", "last_day": "Utolsó nap", "per_day": "Céllétszám", "published": "Publikálás", "deadline": "Határidő",
    "kind": "Típus", "assignment_id": "Műszak", "status": "Állapot", "title": "Cím", "body": "Tartalom", "working": "Állapot",
    "score": "Pontszám", "overtime": "Túlóra", "max_hours": "Maximális óraszám",
}
def _validation_message(e):
    t, ctx = e.get("type", ""), e.get("ctx") or {}
    if t == "missing": return "kötelező mező"
    if t == "string_too_short": return f"legalább {ctx.get('min_length')} karakter szükséges"
    if t == "string_too_long": return f"legfeljebb {ctx.get('max_length')} karakter lehet"
    if t == "too_long": return f"legfeljebb {ctx.get('max_length')} elem lehet"
    if t == "greater_than_equal": return f"legalább {ctx.get('ge')} legyen"
    if t == "less_than_equal": return f"legfeljebb {ctx.get('le')} legyen"
    if t.startswith("int_"): return "egész számot adj meg"
    if t.startswith("bool_"): return "igen/nem értéket adj meg"
    if t.startswith("string_"): return "szöveget adj meg"
    if t == "literal_error": return "nem megengedett érték"
    if t == "json_invalid": return "hibás JSON formátum"
    return e.get("msg", "érvénytelen érték")
def _wants_json(request): return request.url.path.startswith("/api") or "text/html" not in request.headers.get("accept", "")
def _error_page(code, extra=""):
    title, text = ERROR_PAGES.get(code, (HTTP_MESSAGES.get(code, "Hiba történt."), "Kérjük, próbáld újra, vagy térj vissza a kezdőlapra."))
    page = (ROOT / "frontend" / "error.html").read_text(encoding="utf-8")
    for k, v in {"{{code}}": str(code), "{{title}}": title, "{{text}}": text, "{{extra}}": extra}.items(): page = page.replace(k, v)
    return HTMLResponse(page, status_code=code)

@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    detail = exc.detail if isinstance(exc.detail, str) and exc.detail != HTTPException(exc.status_code).detail else HTTP_MESSAGES.get(exc.status_code, "Hiba történt.")
    if not _wants_json(request): return _error_page(exc.status_code)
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
@app.exception_handler(sqlite3.IntegrityError)
async def integrity_error(request: Request, exc: sqlite3.IntegrityError):
    log.warning("Integrity error on %s: %s", request.url.path, exc)
    return JSONResponse({"detail": "Az adatok ütköznek egy meglévő rekorddal vagy hivatkozással.", "status": 409}, status_code=409)
@app.exception_handler(sqlite3.OperationalError)
async def operational_error(request: Request, exc: sqlite3.OperationalError):
    error_id = secrets.token_hex(4)
    log.exception("Database error %s on %s", error_id, request.url.path)
    return JSONResponse({"detail": "Az adatbázis átmenetileg nem érhető el vagy foglalt. Próbáld újra pár másodperc múlva.", "status": 503, "error_id": error_id}, status_code=503)
@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    error_id = secrets.token_hex(4)
    log.exception("Unhandled error %s on %s %s", error_id, request.method, request.url.path)
    if not _wants_json(request): return _error_page(500, f"Hibakód: {error_id}")
    return JSONResponse({"detail": f"{HTTP_MESSAGES[500]} Hibakód: {error_id}", "status": 500, "error_id": error_id}, status_code=500)

class Login(BaseModel):
    username: str = Field(max_length=80)
    password: str = Field(max_length=200)
class Employee(BaseModel):
    name: str = Field(min_length=2,max_length=100)
    job: str = Field(min_length=2,max_length=80)
    monthly_hours: int = Field(ge=1,le=300)
    active: bool = True
    positions: list[int] = Field(default_factory=list,max_length=30)
class Position(BaseModel):
    name: str = Field(min_length=2,max_length=80)
    capacity: int = Field(ge=1,le=30)
class Assignment(BaseModel):
    day: str
    employee_id: int
    position_id: int
    shift: Literal["N","É","R"]
    note: str = Field(default="",max_length=300)
class Generate(BaseModel):
    month: str
    position_id: int
    shift: Literal["N","É","R"]
    first_day: int = Field(ge=1,le=31)
    last_day: int = Field(ge=1,le=31)
    per_day: int = Field(ge=1,le=10)
    preview: bool = True
class MonthState(BaseModel):
    published: bool
    deadline: str | None = None
class WorkRequest(BaseModel):
    kind: str
    day: str | None = None
    end_day: str | None = None
    note: str = Field(default="",max_length=500)
    assignment_id: int | None = None
class Decision(BaseModel):
    status: Literal["approved","rejected","cancelled"]
class Document(BaseModel):
    title: str = Field(min_length=2,max_length=120)
    body: str = Field(min_length=2,max_length=10000)
class Device(BaseModel):
    working: bool
    note: str = Field(default="",max_length=300)
class Evaluation(BaseModel):
    employee_id: int
    month: str
    score: int = Field(ge=1,le=5)
    note: str = Field(default="",max_length=1000)
class Preference(BaseModel):
    overtime: bool
    max_hours: int = Field(ge=0,le=60)

def current(request: Request):
    token=request.cookies.get(COOKIE,"")
    if not token: fail(401,"Bejelentkezés szükséges.")
    with db() as c:
        u=one(c,"SELECT u.id,u.username,u.role,u.employee_id,e.name,s.csrf FROM sessions s JOIN users u ON u.id=s.user_id LEFT JOIN employees e ON e.id=u.employee_id WHERE s.token_hash=? AND s.expires>?",(digest(token),now()))
    if not u: fail(401,"Lejárt munkamenet.")
    if request.method not in ("GET","HEAD","OPTIONS"):
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token",""),u["csrf"]): fail(403,"Érvénytelen kérés.")
    return u
def admin(u=Depends(current)):
    if u["role"]!="admin": fail(403,"Adminisztrátori jogosultság szükséges.")
    return u
def ensure_draft(c, m):
    c.execute("INSERT OR IGNORE INTO months(month) VALUES(?)",(m,))
    if c.execute("SELECT published FROM months WHERE month=?",(m,)).fetchone()[0]: fail(409,"A publikált beosztás zárolt.")
def check_assignment(c,a):
    day=valid_date(a.day); m=a.day[:7]; ensure_draft(c,m)
    emp=one(c,"SELECT * FROM employees WHERE id=? AND active=1",(a.employee_id,))
    pos=one(c,"SELECT * FROM positions WHERE id=?",(a.position_id,))
    if not emp or not pos: fail(404,"Ismeretlen aktív munkatárs vagy pozíció.")
    if not one(c,"SELECT 1 FROM competencies WHERE employee_id=? AND position_id=?",(a.employee_id,a.position_id)): fail(409,"A munkatárs nem rendelkezik ezzel a kompetenciával.")
    if one(c,"SELECT 1 FROM assignments WHERE day=? AND employee_id=?",(a.day,a.employee_id)): fail(409,"A munkatársnak már van ezen a napon műszakja.")
    if one(c,"SELECT 1 FROM requests WHERE employee_id=? AND kind IN ('absence','day_off','sick') AND status='approved' AND day<=? AND end_day>=?",(a.employee_id,a.day,a.day)): fail(409,"Jóváhagyott távollét.")
    count=c.execute("SELECT COUNT(*) FROM assignments WHERE day=? AND position_id=? AND shift=?",(a.day,a.position_id,a.shift)).fetchone()[0]
    if count>=pos["capacity"]: fail(409,"A pozíció kapacitása betelt.")
    hours=sum(SHIFT_HOURS[r[0]] for r in c.execute("SELECT shift FROM assignments WHERE employee_id=? AND day LIKE ?",(a.employee_id,m+"%")))
    if hours+SHIFT_HOURS[a.shift]>emp["monthly_hours"]: fail(409,"A havi teszt-munkaidőkeret túllépése.")
    prev=(day-timedelta(days=1)).isoformat(); nxt=(day+timedelta(days=1)).isoformat()
    if a.shift in ("N","R") and one(c,"SELECT 1 FROM assignments WHERE day=? AND employee_id=? AND shift='É'",(prev,a.employee_id)): fail(409,"Éjszakai műszak utáni pihenőnap szükséges a demó szabály szerint.")
    if a.shift=="É" and one(c,"SELECT 1 FROM assignments WHERE day=? AND employee_id=? AND shift IN ('N','R')",(nxt,a.employee_id)): fail(409,"A következő napi műszak ütközik a demó pihenőszabállyal.")
def insert_assignment(c,a):
    check_assignment(c,a)
    return c.execute("INSERT INTO assignments(day,employee_id,position_id,shift,note) VALUES(?,?,?,?,?)",(a.day,a.employee_id,a.position_id,a.shift,a.note)).lastrowid

@app.get("/api/health")
def health():
    with db() as c: c.execute("SELECT 1")
    return {"ok":True,"environment":"demo"}
@app.post("/api/login")
def login(data:Login,response:Response):
    with db() as c:
        u=one(c,"SELECT u.*,e.name FROM users u LEFT JOIN employees e ON e.id=u.employee_id WHERE u.username=?",(data.username.strip().lower(),))
        if not u or not hmac.compare_digest(password_hash(data.password,u["salt"]),u["password"]): fail(401,"Hibás tesztfiók vagy jelszó.")
        token=secrets.token_urlsafe(32); csrf=secrets.token_urlsafe(24)
        c.execute("DELETE FROM sessions WHERE expires<=?",(now(),))
        c.execute("INSERT INTO sessions VALUES(?,?,?,?)",(digest(token),u["id"],csrf,(datetime.now(timezone.utc)+timedelta(hours=8)).isoformat()))
    response.set_cookie(COOKIE,token,httponly=True,samesite="strict",max_age=28800,secure=os.getenv("COOKIE_SECURE")=="1")
    return {"id":u["id"],"username":u["username"],"role":u["role"],"employee_id":u["employee_id"],"name":u["name"],"csrf":csrf}
@app.get("/api/session")
def session(u=Depends(current)): return u
@app.post("/api/logout")
def logout(request:Request,response:Response,u=Depends(current)):
    with db() as c: c.execute("DELETE FROM sessions WHERE token_hash=?",(digest(request.cookies[COOKIE]),))
    response.delete_cookie(COOKIE); return {"ok":True}
@app.get("/api/employees")
def employees(u=Depends(current)):
    with db() as c:
        result=rows(c,"SELECT * FROM employees ORDER BY name")
        for r in result: r["positions"]=[v[0] for v in c.execute("SELECT position_id FROM competencies WHERE employee_id=?",(r["id"],))]
    return result
def save_employee(c,e,id=None):
    if any(not one(c,"SELECT 1 FROM positions WHERE id=?",(p,)) for p in e.positions): fail(422,"Ismeretlen pozíció.")
    if id is None: id=c.execute("INSERT INTO employees(name,job,monthly_hours,active) VALUES(?,?,?,?)",(e.name,e.job,e.monthly_hours,int(e.active))).lastrowid
    else:
        if not one(c,"SELECT 1 FROM employees WHERE id=?",(id,)): fail(404,"Munkatárs nem található.")
        c.execute("UPDATE employees SET name=?,job=?,monthly_hours=?,active=? WHERE id=?",(e.name,e.job,e.monthly_hours,int(e.active),id))
        c.execute("DELETE FROM competencies WHERE employee_id=?",(id,))
    c.executemany("INSERT INTO competencies VALUES(?,?)",[(id,p) for p in set(e.positions)])
    return id
@app.post("/api/employees",status_code=201)
def create_employee(e:Employee,u=Depends(admin)):
    with db() as c: id=save_employee(c,e); audit(c,u,"employee.create",str(id)); return {"id":id}
@app.put("/api/employees/{id}")
def update_employee(id:int,e:Employee,u=Depends(admin)):
    with db() as c: save_employee(c,e,id); audit(c,u,"employee.update",str(id)); return {"id":id}
@app.get("/api/positions")
def positions(u=Depends(current)):
    with db() as c: return rows(c,"SELECT * FROM positions ORDER BY id")
@app.post("/api/positions",status_code=201)
def create_position(p:Position,u=Depends(admin)):
    with db() as c:
        if one(c,"SELECT 1 FROM positions WHERE name=?",(p.name,)): fail(409,"Már létezik.")
        id=c.execute("INSERT INTO positions(name,capacity) VALUES(?,?)",(p.name,p.capacity)).lastrowid; audit(c,u,"position.create",str(id)); return {"id":id}
@app.put("/api/positions/{id}")
def update_position(id:int,p:Position,u=Depends(admin)):
    with db() as c:
        if not one(c,"SELECT 1 FROM positions WHERE id=?",(id,)): fail(404,"Pozíció nem található.")
        if one(c,"SELECT 1 FROM positions WHERE name=? AND id<>?",(p.name,id)): fail(409,"Már létezik ilyen nevű pozíció.")
        c.execute("UPDATE positions SET name=?,capacity=? WHERE id=?",(p.name,p.capacity,id)); audit(c,u,"position.update",str(id)); return {"id":id}
@app.get("/api/summary")
def summary(month:str,u=Depends(current)):
    y,m=valid_month(month); days=calendar.monthrange(y,m)[1]; eid=u["employee_id"]
    with db() as c:
        count=lambda q,a=(): c.execute(q,a).fetchone()[0]
        st=one(c,"SELECT * FROM months WHERE month=?",(month,)) or {"month":month,"published":0,"deadline":None}
        mine=[r["shift"] for r in rows(c,"SELECT shift FROM assignments WHERE employee_id=? AND day LIKE ?",(eid,month+"%"))]
        emp=one(c,"SELECT monthly_hours FROM employees WHERE id=?",(eid,))
        res={"month":st,"days":days,
            "unread":count("SELECT COUNT(*) FROM notifications WHERE employee_id=? AND read=0",(eid,)),
            "unacknowledged":count("SELECT COUNT(*) FROM documents d WHERE d.version=(SELECT MAX(version) FROM documents WHERE title=d.title) AND NOT EXISTS(SELECT 1 FROM acknowledgements a WHERE a.document_id=d.id AND a.user_id=?)",(u["id"],)),
            "open_offers":count("SELECT COUNT(*) FROM requests WHERE kind='offer' AND status='pending' AND employee_id<>?",(eid,)),
            "my_pending":count("SELECT COUNT(*) FROM requests WHERE employee_id=? AND status='pending'",(eid,)),
            "my_shifts":len(mine),"my_hours":sum(SHIFT_HOURS[s] for s in mine),"my_limit":emp["monthly_hours"] if emp else 0,
            "broken_devices":count("SELECT COUNT(*) FROM devices WHERE working=0"),
            "upcoming_deadline":one(c,"SELECT month,deadline FROM months WHERE deadline>=? ORDER BY deadline LIMIT 1",(date.today().isoformat(),))}
        if u["role"]=="admin":
            slots=2*count("SELECT COALESCE(SUM(capacity),0) FROM positions")
            per_day={r["day"]:r["n"] for r in rows(c,"SELECT day,COUNT(*) n FROM assignments WHERE day LIKE ? AND shift IN ('N','É') GROUP BY day",(month+"%",))}
            filled=sum(per_day.values())
            res.update({"pending_requests":count("SELECT COUNT(*) FROM requests WHERE status='pending' AND kind NOT IN ('offer','swap','idea')"),
                "active_employees":count("SELECT COUNT(*) FROM employees WHERE active=1"),
                "assignments":count("SELECT COUNT(*) FROM assignments WHERE day LIKE ?",(month+"%",)),
                "coverage":round(100*filled/(slots*days)) if slots else 0,
                "gap_days":sum(1 for d in range(1,days+1) if per_day.get(f"{month}-{d:02d}",0)<0.9*slots)})
        return res
@app.get("/api/schedule")
def schedule(month:str,u=Depends(current)):
    y,m=valid_month(month)
    with db() as c:
        state=one(c,"SELECT * FROM months WHERE month=?",(month,)) or {"month":month,"published":0,"deadline":None}
        data=rows(c,"SELECT a.*,e.name employee,p.name position FROM assignments a JOIN employees e ON e.id=a.employee_id JOIN positions p ON p.id=a.position_id WHERE day LIKE ? ORDER BY day,e.name",(month+"%",)) if state["published"] or u["role"]=="admin" else []
        return {"month":state,"days":calendar.monthrange(y,m)[1],"assignments":data,"hours":sum(SHIFT_HOURS[r["shift"]] for r in data)}
@app.get("/api/my-assignments")
def my_assignments(month:str,u=Depends(current)):
    valid_month(month)
    with db() as c:
        return rows(c,"SELECT a.id,a.day,a.shift,a.note,a.position_id,p.name position,COALESCE(m.published,0) published,EXISTS(SELECT 1 FROM requests r WHERE r.assignment_id=a.id AND r.kind IN ('offer','swap') AND r.status='pending') offered FROM assignments a JOIN positions p ON p.id=a.position_id LEFT JOIN months m ON m.month=substr(a.day,1,7) WHERE a.employee_id=? AND a.day LIKE ? ORDER BY a.day",(u["employee_id"],month+"%"))
@app.post("/api/assignments",status_code=201)
def add_assignment(a:Assignment,u=Depends(admin)):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); id=insert_assignment(c,a); audit(c,u,"assignment.create",str(id)); return {"id":id}
@app.delete("/api/assignments/{id}")
def delete_assignment(id:int,u=Depends(admin)):
    with db() as c:
        a=one(c,"SELECT * FROM assignments WHERE id=?",(id,))
        if not a: fail(404,"Műszak nem található.")
        ensure_draft(c,a["day"][:7])
        for r in rows(c,"SELECT id,employee_id FROM requests WHERE assignment_id=? AND kind IN ('offer','swap') AND status='pending'",(id,)):
            c.execute("UPDATE requests SET status='cancelled' WHERE id=?",(r["id"],)); notify(c,r["employee_id"],f"Kérelem #{r['id']}: a műszakot törölték, a kérelem visszavonva.")
        c.execute("DELETE FROM assignments WHERE id=?",(id,)); audit(c,u,"assignment.delete",str(id)); return {"ok":True}
@app.post("/api/schedule/generate")
def generate(g:Generate,u=Depends(admin)):
    y,m=valid_month(g.month)
    if g.first_day>g.last_day or g.last_day>calendar.monthrange(y,m)[1]: fail(422,"Érvénytelen napintervallum.")
    result=[]; gaps=[]
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); ensure_draft(c,g.month)
        p=one(c,"SELECT * FROM positions WHERE id=?",(g.position_id,))
        if not p or g.per_day>p["capacity"]: fail(422,"Érvénytelen pozíció vagy kapacitás.")
        for n in range(g.first_day,g.last_day+1):
            day=f"{g.month}-{n:02d}"
            existing=c.execute("SELECT COUNT(*) FROM assignments WHERE day=? AND position_id=? AND shift=?",(day,g.position_id,g.shift)).fetchone()[0]
            need=max(0,g.per_day-existing)
            candidates=rows(c,"SELECT e.id,e.name FROM employees e JOIN competencies co ON co.employee_id=e.id WHERE co.position_id=? AND e.active=1",(g.position_id,))
            def load(e):
                return sum(SHIFT_HOURS[r[0]] for r in c.execute("SELECT shift FROM assignments WHERE employee_id=? AND day LIKE ?",(e["id"],g.month+"%")))
            for e in sorted(candidates,key=lambda x:(load(x),x["id"])):
                if not need: break
                a=Assignment(day=day,employee_id=e["id"],position_id=g.position_id,shift=g.shift,note="Tesztgenerátor")
                try: insert_assignment(c,a)
                except HTTPException as exc:
                    if exc.status_code==409: continue
                    raise
                result.append({"day":day,"employee":e["name"],"employee_id":e["id"],"shift":g.shift}); need-=1
            if need: gaps.append({"day":day,"missing":need})
        if g.preview: c.rollback()
        else: audit(c,u,"schedule.generate",f"{g.month}: {len(result)}")
    return {"preview":g.preview,"created":len(result),"assignments":result,"gaps":gaps}
@app.put("/api/months/{month}")
def month_state(month:str,s:MonthState,u=Depends(admin)):
    valid_month(month)
    if s.deadline: valid_date(s.deadline)
    with db() as c:
        old=one(c,"SELECT published,deadline FROM months WHERE month=?",(month,)) or {"published":0,"deadline":None}
        deadline=s.deadline if "deadline" in s.model_fields_set else old["deadline"]
        c.execute("INSERT INTO months(month,published,deadline) VALUES(?,?,?) ON CONFLICT(month) DO UPDATE SET published=excluded.published,deadline=excluded.deadline",(month,int(s.published),deadline))
        audit(c,u,"month.publish" if s.published else "month.draft",month)
        if s.published and not old["published"]:
            for e in rows(c,"SELECT id FROM employees WHERE active=1"): notify(c,e["id"],f"Publikálták a(z) {month} havi tesztbeosztást.")
        return {"ok":True}
@app.get("/api/requests")
def requests(kind:str|None=None,u=Depends(current)):
    q=("SELECT r.*,e.name employee,a.shift,a.position_id,p.name position,t.name target_name,COALESCE(mo.published,0) month_published "
       "FROM requests r JOIN employees e ON e.id=r.employee_id LEFT JOIN assignments a ON a.id=r.assignment_id LEFT JOIN positions p ON p.id=a.position_id "
       "LEFT JOIN employees t ON t.id=r.target_employee LEFT JOIN months mo ON mo.month=substr(r.day,1,7) WHERE (1=1)"); args=[]
    if u["role"]!="admin": q+=" AND (r.employee_id=? OR (r.kind='offer' AND r.status='pending'))"; args.append(u["employee_id"])
    if kind: q+=" AND r.kind=?"; args.append(kind)
    with db() as c: return rows(c,q+" ORDER BY r.created DESC",args)
@app.post("/api/requests",status_code=201)
def create_request(r:WorkRequest,u=Depends(current)):
    if r.kind not in KINDS: fail(422,"Ismeretlen kérelemtípus.")
    if r.kind=="idea":
        if len(r.note.strip())<5: fail(422,"Írd le az ötletedet legalább néhány szóban (min. 5 karakter).")
        r.day=r.day or date.today().isoformat()
    if not r.day: fail(422,"Hibás adatok: Nap: kötelező mező")
    start=valid_date(r.day); end=valid_date(r.end_day or r.day)
    if end<start or (end-start).days>366: fail(422,"Érvénytelen időszak.")
    with db() as c:
        state=one(c,"SELECT deadline FROM months WHERE month=?",(r.day[:7],))
        if r.kind in ("shift_request","day_off") and state and state["deadline"] and date.today()>valid_date(state["deadline"]): fail(409,"A kérelmi határidő lejárt.")
        assignment_id=None
        if r.kind in ("offer","swap"):
            a=one(c,"SELECT * FROM assignments WHERE id=? AND employee_id=?",(r.assignment_id,u["employee_id"]))
            if not a or a["day"]!=r.day or end!=start: fail(422,"Válassz egy saját műszakot; a dátumnak egyeznie kell a műszak napjával.")
            if r.kind=="offer" and (one(c,"SELECT published FROM months WHERE month=?",(r.day[:7],)) or {}).get("published"): fail(409,"Publikált hónap műszakja nem ajánlható fel. Egyeztess az adminisztrátorral.")
            if one(c,"SELECT 1 FROM requests WHERE assignment_id=? AND kind IN ('offer','swap') AND status='pending'",(a["id"],)): fail(409,"Erre a műszakra már van függő felajánlás vagy csereigény.")
            assignment_id=a["id"]
        id=c.execute("INSERT INTO requests(employee_id,kind,day,end_day,note,assignment_id,created) VALUES(?,?,?,?,?,?,?)",(u["employee_id"],r.kind,r.day,end.isoformat(),r.note,assignment_id,now())).lastrowid
        audit(c,u,"request.create",str(id)); return {"id":id}
@app.put("/api/requests/{id}")
def decide(id:int,d:Decision,u=Depends(current)):
    with db() as c:
        r=one(c,"SELECT * FROM requests WHERE id=?",(id,))
        if not r: fail(404,"Kérelem nem található.")
        if u["role"]!="admin" and (r["employee_id"]!=u["employee_id"] or d.status!="cancelled"): fail(403,"Nem engedélyezett.")
        if r["status"]!="pending": fail(409,"A kérelem már lezárult.")
        if d.status=="approved" and r["kind"] in ("absence","sick","day_off"):
            clash=[x["day"] for x in rows(c,"SELECT day FROM assignments WHERE employee_id=? AND day BETWEEN ? AND ? ORDER BY day",(r["employee_id"],r["day"],r["end_day"]))]
            if clash: fail(409,"A munkatársnak műszakja van ezeken a napokon: "+", ".join(clash)+". Előbb töröld vagy rendezd át ezeket.")
        if r["kind"] in ("offer","swap") and d.status=="approved": fail(409,"Az átvételhez külön műszak-átrendezési művelet szükséges.")
        c.execute("UPDATE requests SET status=? WHERE id=?",(d.status,id))
        if r["employee_id"]!=u["employee_id"]:
            period=r["day"] if r["end_day"]==r["day"] else f"{r['day']} – {r['end_day']}"
            notify(c,r["employee_id"],f"Kérelem {STATUS_LABELS[d.status]}: {KIND_LABELS.get(r['kind'],r['kind'])}, {period}")
        audit(c,u,"request."+d.status,str(id)); return {"ok":True}
@app.post("/api/offers/{id}/claim")
def claim(id:int,u=Depends(current)):
    with db() as c:
        c.execute("BEGIN IMMEDIATE"); r=one(c,"SELECT * FROM requests WHERE id=? AND kind='offer' AND status='pending'",(id,))
        if not r or r["employee_id"]==u["employee_id"]: fail(409,"Nem átvehető felajánlás.")
        a=one(c,"SELECT * FROM assignments WHERE id=? AND employee_id=?",(r["assignment_id"],r["employee_id"]))
        if not a: fail(409,"A műszak már nem elérhető.")
        a2=Assignment(day=a["day"],employee_id=u["employee_id"],position_id=a["position_id"],shift=a["shift"],note=a["note"])
        c.execute("DELETE FROM assignments WHERE id=?",(a["id"],)); new=insert_assignment(c,a2)
        c.execute("UPDATE requests SET status='approved',target_employee=?,assignment_id=? WHERE id=?",(u["employee_id"],new,id)); notify(c,r["employee_id"],"Tesztműszakodat átvették."); audit(c,u,"offer.claim",str(id)); return {"id":new}
@app.get("/api/preferences/{month}")
def preference_get(month:str,u=Depends(current)):
    valid_month(month)
    with db() as c: return one(c,"SELECT overtime,max_hours FROM preferences WHERE employee_id=? AND month=?",(u["employee_id"],month)) or {"overtime":0,"max_hours":0}
@app.put("/api/preferences/{month}")
def preference_put(month:str,p:Preference,u=Depends(current)):
    valid_month(month)
    with db() as c:
        c.execute("INSERT INTO preferences VALUES(?,?,?,?) ON CONFLICT(employee_id,month) DO UPDATE SET overtime=excluded.overtime,max_hours=excluded.max_hours",(u["employee_id"],month,int(p.overtime),p.max_hours if p.overtime else 0)); return {"ok":True}
@app.get("/api/documents")
def documents(u=Depends(current)):
    with db() as c: return rows(c,"SELECT d.*,a.at acknowledged FROM documents d LEFT JOIN acknowledgements a ON a.document_id=d.id AND a.user_id=? ORDER BY d.id DESC",(u["id"],))
@app.post("/api/documents",status_code=201)
def create_document(d:Document,u=Depends(admin)):
    with db() as c:
        v=c.execute("SELECT COALESCE(MAX(version),0)+1 FROM documents WHERE title=?",(d.title,)).fetchone()[0]
        id=c.execute("INSERT INTO documents(title,body,version,created) VALUES(?,?,?,?)",(d.title,d.body,v,now())).lastrowid
        audit(c,u,"document.publish",str(id)); return {"id":id}
@app.post("/api/documents/{id}/ack")
def acknowledge(id:int,u=Depends(current)):
    with db() as c:
        if not one(c,"SELECT 1 FROM documents WHERE id=?",(id,)): fail(404,"Dokumentum nem található.")
        c.execute("INSERT OR IGNORE INTO acknowledgements VALUES(?,?,?)",(id,u["id"],now())); return {"ok":True}
@app.get("/api/devices")
def devices(u=Depends(current)):
    with db() as c: return rows(c,"SELECT * FROM devices ORDER BY id")
@app.put("/api/devices/{id}")
def update_device(id:int,d:Device,u=Depends(admin)):
    with db() as c:
        if not one(c,"SELECT 1 FROM devices WHERE id=?",(id,)): fail(404,"Eszköz nem található.")
        c.execute("UPDATE devices SET working=?,note=?,changed=? WHERE id=?",(int(d.working),d.note,now(),id)); audit(c,u,"device.update",str(id)); return {"ok":True}
@app.get("/api/evaluations")
def evaluations(u=Depends(current)):
    with db() as c: return rows(c,"SELECT v.*,e.name employee,au.username author,au.role author_role FROM evaluations v JOIN employees e ON v.employee_id=e.id JOIN users au ON au.id=v.author_id WHERE (?='admin' OR v.author_id=? OR v.employee_id=?) ORDER BY month DESC,e.name",(u["role"],u["id"],u["employee_id"]))
@app.post("/api/evaluations")
def evaluate(e:Evaluation,u=Depends(current)):
    valid_month(e.month)
    if u["role"]!="admin" and e.employee_id!=u["employee_id"]: fail(403,"Csak önértékelés engedélyezett.")
    with db() as c:
        if not one(c,"SELECT 1 FROM employees WHERE id=?",(e.employee_id,)): fail(404,"Munkatárs nem található.")
        c.execute("INSERT INTO evaluations(employee_id,author_id,month,score,note) VALUES(?,?,?,?,?) ON CONFLICT(employee_id,author_id,month) DO UPDATE SET score=excluded.score,note=excluded.note",(e.employee_id,u["id"],e.month,e.score,e.note)); audit(c,u,"evaluation.save",str(e.employee_id)); return {"ok":True}
@app.get("/api/notifications")
def notifications(u=Depends(current)):
    with db() as c: return rows(c,"SELECT * FROM notifications WHERE employee_id=? ORDER BY id DESC",(u["employee_id"],))
@app.post("/api/notifications/read")
def read_notifications(u=Depends(current)):
    with db() as c: c.execute("UPDATE notifications SET read=1 WHERE employee_id=?",(u["employee_id"],)); return {"ok":True}
@app.post("/api/notifications/{id}/read")
def read_notification(id:int,u=Depends(current)):
    with db() as c:
        if not c.execute("UPDATE notifications SET read=1 WHERE id=? AND employee_id=?",(id,u["employee_id"])).rowcount: fail(404,"Értesítés nem található.")
        return {"ok":True}
@app.get("/api/audit")
def audit_log(u=Depends(admin)):
    with db() as c: return rows(c,"SELECT a.*,u.username FROM audit a JOIN users u ON u.id=a.actor ORDER BY a.id DESC LIMIT 100")
app.mount("/assets",StaticFiles(directory=ROOT/"frontend"),name="assets")
@app.get("/",include_in_schema=False)
def frontend(): return FileResponse(ROOT/"frontend"/"index.html")
