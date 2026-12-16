"""Default configuration and the fictional emergency department (test data only).

Everything here is synthetic. Running `seed_all` on an empty database creates:
  * the organisation (sections, positions with min/max staffing, competencies, shift types)
  * holidays, rule set v1 and optimisation weights v1
  * 95 fictional employees with the requested competency distribution and their accounts
"""
from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    AppMeta, Competency, Department, Device, Document, Employee, EmployeeCompetency, Holiday, Institution, Position, Section,
    ShiftType, User,
)
from .security import hash_password
from .services import settings as cfg
from .services.calendar import default_holidays

SECTIONS = [  # code, name, color
    ("FEKVO", "Fekvő részleg", "#2f6f9f"), ("ORZO", "Őrző részleg", "#7a4fa0"), ("SOKK", "Sokktalanító", "#b3362e"),
    ("JARO", "Járó részleg", "#2e8b57"), ("TRIAZS", "Triázs", "#c27c0e"), ("MV", "Műszakvezetés", "#0f2c37"),
]
COMPETENCIES = [  # code, name, group, level, color, description
    ("JARO", "Járó", "clinical", 1, "#2e8b57", "Járó részleg pozíciói"),
    ("FEKVO", "Fekvő", "clinical", 2, "#2f6f9f", "Fekvő részleg pozíciói (és alacsonyabb szintek)"),
    ("ORZO", "Őrző", "clinical", 3, "#7a4fa0", "Őrző részleg pozíciói (és alacsonyabb szintek)"),
    ("SOKK", "Sokktalanító", "clinical", 4, "#b3362e", "Sokktalanító (és minden alacsonyabb szint)"),
    ("TRIAZS", "Triázs", None, None, "#c27c0e", "Triázs pozíció"),
    ("MV", "Műszakvezető", None, None, "#0f2c37", "Mindhárom műszakvezetői pozíció"),
]
POSITIONS = [  # section, code, name, stations, competency, min, max
    ("FEKVO", "F/1", "F/1", ["F/1"], "FEKVO", 1, 2), ("FEKVO", "F/2", "F/2", ["F/2"], "FEKVO", 1, 1),
    ("FEKVO", "F/3", "F/3", ["F/3"], "FEKVO", 1, 1), ("FEKVO", "F/4", "F/4", ["F/4"], "FEKVO", 1, 1),
    ("FEKVO", "F/5", "F/5", ["F/5"], "FEKVO", 1, 2), ("FEKVO", "F/6+F/ül", "F/6 + F/ül", ["F/6", "F/ül"], "FEKVO", 1, 2),
    ("ORZO", "Ő/1-6", "Ő/1–6", ["Ő/1–6"], "ORZO", 1, 3), ("ORZO", "Ő/7-12", "Ő/7–12", ["Ő/7–12"], "ORZO", 1, 3),
    ("ORZO", "Ő/dtx+Ő/elk", "Ő/dtx + Ő/elk", ["Ő/dtx", "Ő/elk"], "ORZO", 1, 1),
    ("SOKK", "S", "Sokktalanító (S)", ["S"], "SOKK", 2, 3),
    ("JARO", "J/1", "J/1", ["J/1"], "JARO", 1, 2), ("JARO", "J/2", "J/2", ["J/2"], "JARO", 1, 3),
    ("TRIAZS", "TR", "Triázs", ["Triázs"], "TRIAZS", 2, 2),
    ("MV", "MV-J", "Járó műszakvezető", ["Járó MV"], "MV", 1, 1),
    ("MV", "MV-F", "Fektető műszakvezető", ["Fektető MV"], "MV", 1, 1),
    ("MV", "MV-O", "Őrző műszakvezető", ["Őrző MV"], "MV", 1, 1),
]
SHIFT_TYPES = [("N", "Nappali", "07:00", 720, False, "#0a6f6b"), ("É", "Éjszakai", "19:00", 720, True, "#3b4f8f")]

# Employee test configuration (editable): highest clinical level -> head count, plus add-on competencies.
EMPLOYEE_MIX = {"JARO": 10, "FEKVO": 30, "ORZO": 27, "SOKK": 28}
SHIFT_LEADERS = 20
TRIAGE = 30
PART_TIME = {75: 6, 50: 3}  # employment % -> head count; everyone else is full time

SURNAMES = ["Kovács", "Szabó", "Tóth", "Nagy", "Horváth", "Varga", "Kiss", "Molnár", "Németh", "Farkas", "Balogh", "Papp", "Takács",
            "Juhász", "Lakatos", "Mészáros", "Simon", "Rácz", "Fekete", "Szilágyi", "Török", "Fehér", "Balázs", "Gál", "Kis",
            "Szűcs", "Kocsis", "Pintér", "Fodor", "Szalai", "Sipos", "Magyar", "Lukács", "Gulyás", "Biró", "Király"]
FIRST_NAMES = ["Anna", "Bence", "Csenge", "Dávid", "Emese", "Ferenc", "Gréta", "Hunor", "Ilona", "János", "Katalin", "Levente",
               "Márta", "Nándor", "Orsolya", "Péter", "Réka", "Sándor", "Tímea", "Viktor", "Zsófia", "Ádám", "Boglárka", "Gergely",
               "Hajnalka", "Imre", "Judit", "Kristóf", "Lilla", "Máté", "Nóra", "Olivér", "Petra", "Richárd", "Szilvia"]
JOB_BY_LEVEL = {"JARO": "Ápoló", "FEKVO": "Ápoló", "ORZO": "Szakápoló", "SOKK": "Sürgősségi szakápoló"}


def _meta(db: Session, key: str, value: str) -> None:
    row = db.get(AppMeta, key)
    if row:
        row.value = value
    else:
        db.add(AppMeta(key=key, value=value))


def seed_organisation(db: Session) -> None:
    inst = Institution(name="Fiktív Városi Kórház (tesztadat)")
    db.add(inst)
    db.flush()
    dept = Department(institution_id=inst.id, code="SBO", name="Sürgősségi Betegellátó Osztály (fiktív)")
    db.add(dept)
    db.flush()
    sections = {}
    for i, (code, name, color) in enumerate(SECTIONS):
        sections[code] = Section(department_id=dept.id, code=code, name=name, color=color, sort_order=i)
        db.add(sections[code])
    comps = {}
    for i, (code, name, group, level, color, desc) in enumerate(COMPETENCIES):
        comps[code] = Competency(code=code, name=name, hierarchy_group=group, hierarchy_level=level, color=color, description=desc, sort_order=i)
        db.add(comps[code])
    db.flush()
    for i, (sec, code, name, stations, comp, lo, hi) in enumerate(POSITIONS):
        db.add(Position(section_id=sections[sec].id, code=code, name=name, stations=stations, competency_id=comps[comp].id,
                        default_min=lo, default_max=hi, sort_order=i))
    for i, (code, name, start, minutes, night, color) in enumerate(SHIFT_TYPES):
        db.add(ShiftType(code=code, name=name, start_time=start, duration_minutes=minutes, is_night=night, color=color, sort_order=i))
    year = date.today().year
    for y in (year - 1, year, year + 1):
        for d, name in default_holidays(y):
            db.add(Holiday(day=d, name=name, kind="holiday"))
    cfg.save(db, "rules", cfg.rule_defaults(), None, "Alapértelmezett tesztszabályok")
    cfg.save(db, "weights", cfg.weight_defaults(), None, "Alapértelmezett súlyozás")
    db.add(Document(title="Tesztkörnyezet használata", body="Kizárólag kitalált adatokkal használható. A beosztás nem valós munkautasítás."))
    for name, working in [("Defibrillátor (S)", True), ("Betegőrző monitor Ő/3", False), ("Infúziós pumpa F/2", True)]:
        db.add(Device(name=name, working=working))
    db.flush()


def employee_plan(rng_seed: int = 42) -> list[dict]:
    """Deterministic fictional staff list following EMPLOYEE_MIX / SHIFT_LEADERS / TRIAGE / PART_TIME."""
    rng = random.Random(rng_seed)
    names = rng.sample([f"{s} {f}" for s in SURNAMES for f in FIRST_NAMES], sum(EMPLOYEE_MIX.values()))
    levels = [lvl for lvl, n in EMPLOYEE_MIX.items() for _ in range(n)]
    rng.shuffle(levels)
    total = len(levels)
    # Shift leaders and triage come from experienced staff first (Őrző/Sokk), then Fekvő, never Járó-only.
    seniority = sorted(range(total), key=lambda i: ({"SOKK": 0, "ORZO": 1, "FEKVO": 2, "JARO": 3}[levels[i]], rng.random()))
    leaders = set(seniority[:SHIFT_LEADERS])
    triage_pool = [i for i in seniority if levels[i] != "JARO"]
    triage = set(rng.sample(triage_pool[:60], TRIAGE))
    pct = [100] * total
    part_idx = rng.sample(range(total), sum(PART_TIME.values()))
    k = 0
    for p, n in PART_TIME.items():
        for i in part_idx[k:k + n]:
            pct[i] = p
        k += n
    out = []
    for i in range(total):
        extra = (["MV"] if i in leaders else []) + (["TRIAZS"] if i in triage else [])
        out.append({"code": f"E{i + 1:03d}", "name": names[i], "level": levels[i], "extra": extra, "pct": pct[i],
                    "job": "Műszakvezető ápoló" if i in leaders else JOB_BY_LEVEL[levels[i]],
                    "overtime_allowed": True})
    return out


def seed_employees(db: Session, password: str, rng_seed: int = 42, accounts: bool = True) -> list[Employee]:
    comps = {c.code: c for c in db.scalars(select(Competency)).all()}
    dept = db.scalars(select(Department)).first()
    plan = employee_plan(rng_seed)
    emps = []
    for p in plan:
        e = Employee(department_id=dept.id if dept else None, code=p["code"], name=p["name"], job=p["job"], employment_pct=p["pct"],
                     overtime_allowed=p["overtime_allowed"])
        # The highest clinical level is stored; lower levels are inherited through the hierarchy.
        e.competencies = [EmployeeCompetency(competency_id=comps[c].id, granted=True) for c in [p["level"], *p["extra"]]]
        db.add(e)
        emps.append(e)
    db.flush()
    if accounts:
        with ThreadPoolExecutor(max_workers=8) as pool:  # PBKDF2 releases the GIL
            hashes = list(pool.map(lambda _: hash_password(password), emps))
        for i, (e, (salt, pw)) in enumerate(zip(emps, hashes), 1):
            db.add(User(username=f"dolgozo{i:03d}", salt=salt, password=pw, role="staff", employee_id=e.id))
        # convenience aliases: the first fictional nurse and the first shift leader
        leader = next(e for e, p in zip(emps, plan) if "MV" in p["extra"])
        for username, role, emp in [("admin", "admin", None), ("vezeto", "manager", leader), ("dolgozo", "staff", emps[0])]:
            salt, pw = hash_password(password)
            db.add(User(username=username, salt=salt, password=pw, role=role, employee_id=emp.id if emp else None))
    db.flush()
    return emps


def seed_all(db: Session, password: str, using_default_password: bool, rng_seed: int = 42) -> bool:
    """Seed an empty database. Returns False if it already contains data."""
    if db.scalar(select(func.count()).select_from(Institution)):
        return False
    seed_organisation(db)
    seed_employees(db, password, rng_seed)
    _meta(db, "default_password", "1" if using_default_password else "0")
    _meta(db, "seed", str(rng_seed))
    return True
