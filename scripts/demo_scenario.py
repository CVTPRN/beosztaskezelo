"""Fictional demo activity: fills the seeded database so that every feature can be tried out.

Everything is created through the real HTTP API (FastAPI TestClient, logged in as the acting
user), so validations, notifications, audit entries, schedule versions and frozen hour balances
are produced exactly as in normal use. All dates are relative to today:

  P  = previous month  – generated, published (hour balances frozen → carry-over into C)
  C  = current month   – wishes, absences, locked shifts, generated, approved, published; then the
                         shift market (offers in every state), two-sided swaps in every state,
                         a manager reassignment, a pending leave that clashes with a shift,
                         a deactivated employee with future shifts
  D  = next month      – open wish window (deadline in a few days), wishes in every state,
                         requests of every kind and status, hour-frame overrides, staffing
                         overrides, transferred rest/work day, two generation runs (one applied),
                         manual edits and versions; stays a draft (approve/publish can be tested)
  D2 = month after D   – left empty for testing everything from scratch

If fewer than 7 days are left in the calendar month, every month shifts one month later so the
published month still has future shifts for the market and swaps.
"""
from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend import app as appmod
from backend import db as dbmod
from backend import models as m
from backend.services.calendar import add_months, month_bounds, month_days, month_key

GEN_SECONDS = 30
NOTE = "(fiktív tesztadat)"


class ApiError(RuntimeError):
    def __init__(self, msg: str, status: int):
        super().__init__(msg)
        self.status = status


class Client:
    """One logged-in user (own cookie jar + CSRF token)."""

    def __init__(self, username: str, password: str):
        self.username = username
        self.c = TestClient(appmod.app)
        r = self.c.post("/api/login", json={"username": username, "password": password})
        if r.status_code != 200:
            raise ApiError(f"login {username}: {r.status_code} {r.text[:200]}", r.status_code)
        self.me = r.json()
        self.csrf = {"X-CSRF-Token": self.me["csrf"]}

    def call(self, method: str, path: str, body=None, **params):
        r = self.c.request(method, "/api" + path, json=body, headers=self.csrf,
                           params={k: v for k, v in params.items() if v is not None} or None)
        if r.status_code >= 400:
            raise ApiError(f"{self.username} {method} {path}: {r.status_code} {r.text[:300]}", r.status_code)
        return r.json() if "json" in r.headers.get("content-type", "") else r

    def get(self, path, **p):
        return self.call("GET", path, **p)

    def post(self, path, body=None, **p):
        return self.call("POST", path, body, **p)

    def put(self, path, body=None, **p):
        return self.call("PUT", path, body, **p)

    def patch(self, path, body=None, **p):
        return self.call("PATCH", path, body, **p)

    def delete(self, path, **p):
        return self.call("DELETE", path, **p)

    def attempt(self, method, path, body=None, **p):
        """Like call(), but returns None on a 4xx answer (used where the outcome depends on the generated schedule)."""
        try:
            return self.call(method, path, body, **p)
        except ApiError as exc:
            if 400 <= exc.status < 500:
                return None
            raise


def say(msg: str) -> None:
    print("  " + msg, flush=True)


class Scenario:
    def __init__(self, password: str, seed: int = 7, today: date | None = None):
        self.password = password
        self.rnd = random.Random(seed)
        self.today = today or date.today()
        first_c, last_c = month_bounds(month_key(self.today))
        base = month_key(self.today) if (last_c - self.today).days >= 7 else add_months(month_key(self.today), 1)
        self.P, self.C, self.D, self.D2 = add_months(base, -1), base, add_months(base, 1), add_months(base, 2)
        self.clients: dict[str, Client] = {}
        self.admin = self.login("admin")
        self.mgr = self.login("vezeto")
        org = self.admin.get("/org")
        self.pos = {p["id"]: p for p in org["positions"]}
        self.comp = {c["code"]: c["id"] for c in org["competencies"]}
        self.shift = {s["code"]: s["id"] for s in org["shift_types"]}
        self.N, self.E = self.shift["N"], self.shift["É"]
        self.reload_employees()
        accounts = self.admin.get("/accounts")
        self.username = {}
        for a in sorted(accounts, key=lambda a: a["username"]):
            if a["employee_id"] and a["username"].startswith("dolgozo") and a["username"] != "dolgozo":
                self.username.setdefault(a["employee_id"], a["username"])
        self.d1 = self.login("dolgozo001").me["employee_id"]      # the documented "dolgozo" test account
        self.d2 = self.login("dolgozo002").me["employee_id"]
        self.leader = self.mgr.me["employee_id"]
        self.reserved = {self.d1, self.d2, self.leader}
        self.used: dict[str, set[int]] = defaultdict(set)       # per month: employees already given a role

    # ------------------------------------------------------------ helpers
    def login(self, username: str) -> Client:
        if username not in self.clients:
            self.clients[username] = Client(username, self.password)
        return self.clients[username]

    def as_emp(self, emp_id: int) -> Client:
        return self.login(self.username[emp_id])

    def reload_employees(self) -> None:
        self.emps = {e["id"]: e for e in self.admin.get("/employees")}

    def name(self, emp_id: int) -> str:
        return self.emps[emp_id]["name"]

    def pick(self, month: str, n: int, pred=None) -> list[int]:
        pool = sorted(e["id"] for e in self.emps.values() if e["active"] and e["id"] not in self.reserved
                      and e["id"] not in self.used[month] and (pred is None or pred(e)))
        out = self.rnd.sample(pool, min(n, len(pool)))
        self.used[month].update(out)
        return out

    def day(self, month: str, n: int) -> date:
        first, last = month_bounds(month)
        return min(first + timedelta(days=n - 1), last)

    def request(self, emp_id: int, kind: str, start: date, end: date | None = None, note: str = "", **extra) -> int:
        body = {"kind": kind, "day": start.isoformat(), "end_day": (end or start).isoformat(), "note": note, **extra}
        return self.as_emp(emp_id).post("/requests", body)["id"]

    def decide(self, req_id: int, status: str, note: str = "") -> None:
        self.mgr.put(f"/requests/{req_id}", {"status": status, "note": note})

    def absence_block(self, month: str, emp_id: int, kind: str, length: int, status: str, note: str,
                      earliest: date | None = None) -> int:
        first, last = month_bounds(month)
        lo = max(first, earliest or first)
        start = lo + timedelta(days=self.rnd.randint(0, max(0, (last - lo).days - length)))
        rid = self.request(emp_id, kind, start, min(last, start + timedelta(days=length - 1)), note)
        if status != "pending":
            self.decide(rid, status, "Rendben." if status == "approved" else "Erre az időszakra már sok a távollét.")
        return rid

    def eligible_positions(self, emp_id: int) -> list[int]:
        comps = set(self.emps[emp_id]["competencies"])
        return [p["id"] for p in self.pos.values() if p["active"] and p["competency_id"] in comps]

    def validate(self, emp_id: int, a: dict) -> bool:
        r = self.mgr.post("/assignments/validate", {"day": a["day"], "employee_id": emp_id, "position_id": a["position_id"],
                                                     "shift_type_id": a["shift_type_id"]}, exclude_id=a["id"])
        return r["ok"]

    def schedule(self, month: str) -> list[dict]:
        return self.mgr.get("/schedule", month=month)["assignments"]

    def future(self, month: str, emp_id: int | None = None, min_days: int = 1) -> list[dict]:
        cut = self.today + timedelta(days=min_days)
        return [a for a in self.schedule(month) if date.fromisoformat(a["day"]) >= cut and (emp_id is None or a["employee_id"] == emp_id)]

    def add_locked(self, month: str, emp_id: int, day: date, shift_id: int, note: str) -> bool:
        for pid in self.rnd.sample(self.eligible_positions(emp_id), len(self.eligible_positions(emp_id))):
            if self.mgr.attempt("POST", "/assignments", {"day": day.isoformat(), "employee_id": emp_id, "position_id": pid,
                                                          "shift_type_id": shift_id, "locked": True, "note": note}):
                return True
        return False

    def wish_days(self, month: str, required: float, extra: int, n_off: int, n_leave: int) -> list[dict]:
        days = month_days(month)
        special = self.rnd.sample(days, n_off + n_leave)
        blocked = set(special)
        out = [{"day": d.isoformat(), "kind": "off"} for d in special[:n_off]]
        out += [{"day": d.isoformat(), "kind": "leave"} for d in special[n_off:]]
        cand = [(d, s) for d in days if d not in blocked for s in (self.N, self.E)
                if not (s == self.E and d + timedelta(days=1) in blocked)]
        n = min(len(cand), math.ceil(required / 12) + extra)
        out += [{"day": d.isoformat(), "kind": "shift", "shift_type_id": s} for d, s in self.rnd.sample(cand, n)]
        return out

    def preference(self, emp_id: int, overtime_share: float = 0.35) -> dict:
        e = self.emps[emp_id]
        ot = e["overtime_allowed"] and self.rnd.random() < overtime_share
        return {"overtime": ot, "max_hours": self.rnd.choice([12, 24, 36]) if ot else 0,
                "prefers_long_blocks": self.rnd.random() < 0.25,
                "note": self.rnd.choice(["", "", "", "Hétvégén inkább nappalos lennék.", "Éjszakát szívesen vállalok.",
                                         "Hétfőnként délután egyetemi óra (fiktív)."])}

    def generate(self, month: str, seconds: int, seed: int, apply: bool = True) -> dict:
        run = self.mgr.post(f"/generation/{month}/runs", {"time_limit_s": seconds, "random_seed": seed}, wait="true")
        say(f"generálás #{run['id']} ({month}, {seconds} mp): {run['status_label']}, "
            f"{run['summary'].get('assignments', 0)} műszak, hiány: {run['summary'].get('missing_person_shifts', '–')}")
        if apply:
            res = self.mgr.post(f"/generation/runs/{run['id']}/apply", {"allow_incomplete": not run["publishable"]})
            say(f"  alkalmazva → v{res['version']}")
        return run

    def publish(self, month: str, note: str) -> None:
        if self.mgr.attempt("POST", f"/months/{month}/approve", {"note": note}):
            self.mgr.put(f"/months/{month}", {"published": True})
        else:  # shortage left: exceptional approval by the admin with a reason
            reason = "Tesztadat: a maradék létszámhiányt helyettesítéssel pótoljuk."
            self.admin.post(f"/months/{month}/approve", {"note": note, "override_reason": reason})
            self.admin.put(f"/months/{month}", {"published": True})
        say(f"{month} jóváhagyva és publikálva")

    def update_employee(self, emp_id: int, **changes) -> dict:
        e = self.emps[emp_id]
        body = {"name": e["name"], "job": e["job"], "code": e["code"], "active": e["active"], "employment_pct": e["employment_pct"],
                "individual_monthly_hours": e["individual_monthly_hours"], "overtime_allowed": e["overtime_allowed"],
                "competencies": e["competencies"], **changes}
        res = self.admin.put(f"/employees/{emp_id}", body)
        self.reload_employees()
        return res

    # ------------------------------------------------------------ steps
    def run(self) -> None:
        print(f"Forgatókönyv (ma: {self.today}): előző {self.P}, aktuális {self.C}, tervezett {self.D}, üres {self.D2}")
        self.configuration()
        self.staff_changes()
        self.previous_month()
        self.current_month()
        self.market_and_swaps()
        self.next_month()
        self.misc()
        self.report()

    def configuration(self) -> None:
        print("Konfiguráció…")
        rules = self.admin.get("/config/rules")["data"]
        self.admin.put("/config/rules", {"data": {**rules, "carryover_max_hours": 36},
                                         "note": "Továbbvihető egyenleg ±36 óra (tesztbeállítás)"})
        weights = self.admin.get("/config/weights")["data"]
        self.admin.put("/config/weights", {"data": {**weights, "time_limit_s": GEN_SECONDS, "wish_shift_fulfilled": 150},
                                           "note": "Rövidebb futási idő, erősebb igénykiszolgálás"})
        code = {p["code"]: p["id"] for p in self.pos.values()}
        d_first, d_last = month_bounds(self.D)
        rules_in = [
            {"position_id": code["J/2"], "holidays_only": True, "min_staff": 1, "max_staff": 1, "note": "Ünnepnapon kisebb járóforgalom"},
            {"position_id": code["J/2"], "weekday": 6, "min_staff": 1, "max_staff": 2, "note": "Vasárnap"},
            {"position_id": code["S"], "shift_type_id": self.E, "specific_date": d_first.isoformat(), "min_staff": 3, "max_staff": 3,
             "note": "Fokozott készenlét a hónap első éjszakáján"},
            {"position_id": code["F/1"], "shift_type_id": self.N, "valid_from": self.day(self.D, 10).isoformat(), "valid_to": self.day(self.D, 16).isoformat(),
             "min_staff": 2, "max_staff": 2, "note": "Ideiglenes ágyszám-bővítés " + NOTE},
            {"position_id": code["F/5"], "min_staff": 2, "max_staff": 2, "active": False, "note": "Inaktív minta-szabály (nem érvényes)"},
        ]
        for r in rules_in:
            self.admin.post("/staffing-rules", r)
        # transferred rest day (a weekday) and working day (a Saturday) in D, if not already holidays
        existing = {h["day"] for h in self.admin.get("/holidays")}
        fri = next(d for d in month_days(self.D)[7:] if d.weekday() == 4 and d.isoformat() not in existing)
        sat = fri + timedelta(days=15)
        self.admin.post("/holidays", {"day": fri.isoformat(), "name": "Áthelyezett pihenőnap " + NOTE, "kind": "restday"})
        if month_key(sat) == self.D and sat.isoformat() not in existing:
            self.admin.post("/holidays", {"day": sat.isoformat(), "name": "Áthelyezett munkanap " + NOTE, "kind": "workday"})
        devices = self.admin.get("/devices")
        self.mgr.put(f"/devices/{devices[1]['id']}", {"working": False, "note": "Szervizben, csere folyamatban " + NOTE})
        self.mgr.put(f"/devices/{devices[2]['id']}", {"working": True, "note": "Átvizsgálva, rendben."})
        self.mgr.post("/documents", {"title": "Műszakátadás rendje",
                                     "body": "A műszakot csak vezetői jóváhagyás után lehet átadni. A cserét a kollégának is el kell fogadnia. " + NOTE})
        self.mgr.post("/documents", {"title": "Tesztkörnyezet használata",
                                     "body": "2. változat: kizárólag kitalált adatokkal használható; a beosztás nem valós munkautasítás. "
                                             "Új: igénynaptár, műszakcsere, naptárexport."})
        say("szabály- és súlyverzió v2, 5 létszámszabály, áthelyezett nap(ok), eszközök, 2 dokumentum")

    def staff_changes(self) -> None:
        print("Munkatársak és fiókok…")
        new = self.admin.post("/employees", {"name": "Vámos Liliána", "job": "Ápoló (új belépő)", "employment_pct": 50,
                                             "overtime_allowed": False, "competencies": [self.comp["JARO"]]})["id"]
        self.admin.post("/accounts", {"username": "dolgozo096", "role": "staff", "employee_id": new, "password": self.password})
        self.reload_employees()
        mv = self.comp["MV"]
        deputy = next(e["id"] for e in sorted(self.emps.values(), key=lambda e: e["code"]) if mv in e["competencies"] and e["id"] not in self.reserved)
        self.admin.post("/accounts", {"username": "vezeto2", "role": "manager", "employee_id": deputy, "password": self.password})
        self.reserved.add(deputy)
        inactive_acc = self.admin.post("/accounts", {"username": "regi.fiok", "role": "staff", "employee_id": None, "password": self.password})["id"]
        self.admin.put(f"/accounts/{inactive_acc}", {"role": "staff", "active": False})
        full = [e["id"] for e in self.emps.values() if e["employment_pct"] == 100 and e["id"] not in self.reserved]
        ind, no_ot = self.rnd.sample(full, 1)[0], self.rnd.sample(full, 3)
        self.update_employee(ind, individual_monthly_hours=150)
        for eid in no_ot:
            if eid != ind:
                self.update_employee(eid, overtime_allowed=False)
        sokk = [e["id"] for e in self.emps.values() if e["highest_level"] == self.comp["SOKK"] and e["id"] not in self.reserved]
        exc = self.rnd.choice(sokk)
        self.update_employee(exc, competencies=[c for c in self.emps[exc]["competencies"] if c != self.comp["JARO"]])
        self.reserved.update({new})
        say(f"új belépő: Vámos Liliána (dolgozo096, 50%), helyettes vezető: vezeto2 ({self.name(deputy)}), inaktív fiók: regi.fiok")
        say(f"egyéni 150 órás keret: {self.name(ind)}; túlóra tiltva: {', '.join(self.name(x) for x in no_ot)}; "
            f"kompetencia-kivétel (Járó nélkül): {self.name(exc)}")

    def previous_month(self) -> None:
        print(f"Előző hónap ({self.P})…")
        P = self.P
        for eid in self.pick(P, 8):
            self.absence_block(P, eid, "vacation", self.rnd.randint(3, 6), "approved", "Családi program")
        for eid in self.pick(P, 2):
            self.absence_block(P, eid, "sick", self.rnd.randint(2, 5), "approved", "Orvosi igazolás leadva")
        eid = self.pick(P, 1)[0]
        self.absence_block(P, eid, "absence", 2, "approved", "Kötelező továbbképzés " + NOTE)
        eid = self.pick(P, 1)[0]
        self.absence_block(P, eid, "vacation", 5, "rejected", "Hosszú hétvége")
        eid = self.pick(P, 1)[0]
        rid = self.absence_block(P, eid, "vacation", 2, "pending", "Mégsem kell")
        self.as_emp(eid).put(f"/requests/{rid}", {"status": "cancelled"})
        self.mgr.put(f"/months/{P}", {"deadline": (month_bounds(P)[0] - timedelta(days=10)).isoformat()})
        self.generate(P, GEN_SECONDS, seed=11)
        self.publish(P, "Előző havi beosztás " + NOTE)

    def current_month(self) -> None:
        print(f"Aktuális hónap ({self.C})…")
        C = self.C
        # wishes recorded by the manager (paper submissions) – before generation, so the generator uses them
        wishers = self.pick(C, 45)
        for eid in wishers:
            req = self.mgr.get(f"/wishes/{C}/employees/{eid}")["hours"]["required"]
            days = self.wish_days(C, req, self.rnd.randint(0, 6), self.rnd.randint(0, 3), 1 if self.rnd.random() < 0.2 else 0)
            self.mgr.put(f"/wishes/{C}/employees/{eid}", {"days": days, "preference": self.preference(eid), "submit": True})
        wish_leaves = [r for r in self.mgr.get("/requests", kind="vacation") if r["source"] == "wish" and r["status"] == "pending"
                       and month_key(date.fromisoformat(r["day"])) == C]
        for i, r in enumerate(wish_leaves):
            self.decide(r["id"], "rejected" if i == 0 else "approved", "")
        # dolgozo001 offers overtime, so a colleague's shift can be taken over from the market on top of the full frame
        self.mgr.put(f"/wishes/{C}/employees/{self.d1}/preference", {"overtime": True, "max_hours": 24, "prefers_long_blocks": False,
                                                                     "note": "Szívesen beugrom, ha kell."})
        say(f"igények: {len(wishers)} dolgozó (véglegesítve), szabadságigényből lett kérelmek: {len(wish_leaves)}")
        for eid in self.pick(C, 6):
            self.absence_block(C, eid, "vacation", self.rnd.randint(2, 6), "approved", "Szabadság")
        first, _ = month_bounds(C)
        for eid in self.pick(C, 2):
            self.absence_block(C, eid, "sick", 4, "approved", "Táppénz " + NOTE, earliest=first)
        for eid in self.pick(C, 3):
            self.absence_block(C, eid, "day_off", 1, "approved", "Hivatalos ügyintézés")
        self.absence_block(C, self.pick(C, 1)[0], "absence", 1, "approved", "Munkavédelmi oktatás")
        # pre-agreed locked shifts (kept by the generator)
        tomorrow = self.today + timedelta(days=1)
        locked = 0
        for k, (eid, sid) in enumerate([(self.d1, self.N), (self.d1, self.E), (self.d2, self.N)]):
            d = tomorrow + timedelta(days=2 + 4 * k)
            if month_key(d) == C:
                locked += self.add_locked(C, eid, d, sid, "Előre egyeztetett műszak")
        say(f"távollétek jóváhagyva, {locked} zárolt műszak")
        self.generate(C, GEN_SECONDS, seed=12)
        self.publish(C, "Aktuális havi beosztás " + NOTE)
        self.mgr.put(f"/months/{C}", {"deadline": (first - timedelta(days=10)).isoformat()})

    def market_and_swaps(self) -> None:
        print(f"Műszakpiac, csere, átosztás ({self.C})…")
        C = self.C
        busy: set[int] = set()            # employees already involved, keeps the cases independent
        self.login("dolgozo001").post("/calendar/seen")   # baseline for "changed since your last visit"
        for u in ("dolgozo002", "vezeto"):
            self.login(u).post("/calendar/seen")

        def find_swap(initiator: int, partner: int | None = None, avoid=frozenset()):
            cl = self.as_emp(initiator)
            mine = self.future(C, initiator)
            self.rnd.shuffle(mine)
            for a in mine:
                if a["id"] in avoid:
                    continue
                res = cl.attempt("GET", f"/assignments/{a['id']}/swap-candidates")
                if not res or res["blocked"]:
                    continue
                cands = [c for c in res["candidates"] if (partner is None and c["employee_id"] not in busy | self.reserved)
                         or c["employee_id"] == partner]
                if cands:
                    return a, self.rnd.choice(cands[:20])
            return None

        def swap(initiator: int, note: str, partner: int | None = None):
            found = find_swap(initiator, partner)
            if not found:
                return None
            a, b = found
            rid = self.as_emp(initiator).post("/requests", {"kind": "swap", "day": a["day"], "assignment_id": a["id"],
                                                            "target_assignment_id": b["id"], "note": note})["id"]
            busy.update({initiator, b["employee_id"]})
            return rid, b["employee_id"]

        def initiators(n: int):
            pool = [e["id"] for e in self.emps.values() if e["active"] and e["id"] not in self.reserved | busy]
            self.rnd.shuffle(pool)
            return pool[:n]

        done = Counter()
        # 1) approved swap involving dolgozo001 (after the calendar visit → "módosult" highlight + notifications)
        r = swap(self.d1, "Családi esemény miatt cserélnék.")
        if r:
            self.as_emp(r[1]).post(f"/swaps/{r[0]}/accept")
            self.decide(r[0], "approved", "Rendben, a csere jóváhagyva.")
            done["csere jóváhagyva (dolgozo001)"] += 1
        # 2) a colleague asks dolgozo001 for a swap → dolgozo001 can accept / decline it
        for eid in initiators(40):
            r = swap(eid, "Cserélnél velem? Aznap vizsgám van " + NOTE, partner=self.d1)
            if r:
                done["csere dolgozo001 elfogadására vár"] += 1
                break
        # 3) dolgozo001's own outgoing swap, waiting for the colleague
        r = swap(self.d1, "Ha neked is jó, cseréljünk.")
        if r:
            done["dolgozo001 saját csereigénye (kollégára vár)"] += 1
        # 4) accepted by the colleague → waiting for the manager; 5) declined; 6) withdrawn by the initiator; 7) rejected by the manager
        for eid in initiators(60):
            state = next((s for s in ("awaiting", "declined", "cancelled", "rejected", "awaiting2") if done["swap_" + s] == 0), None)
            if state is None:
                break
            r = swap(eid, {"awaiting": "Gyerekfelügyelet miatt.", "awaiting2": "Sportverseny (fiktív).", "declined": "Nekem jobb lenne.",
                           "cancelled": "Közben megoldódott.", "rejected": "Szeretnék hosszabb pihenőt."}[state])
            if not r:
                continue
            rid, partner = r
            if state.startswith("awaiting"):
                self.as_emp(partner).post(f"/swaps/{rid}/accept")
            elif state == "declined":
                self.as_emp(partner).post(f"/swaps/{rid}/decline")
            elif state == "cancelled":
                self.as_emp(eid).put(f"/requests/{rid}", {"status": "cancelled"})
            else:
                self.as_emp(partner).post(f"/swaps/{rid}/accept")
                self.decide(rid, "rejected", "Így a pihenőidő túl rövid lenne a részlegen.")
            done["swap_" + state] += 1

        # offers (shift market)
        def offer(eid: int, note: str, avoid_ids: set[int]) -> tuple[int, dict] | None:
            for a in self.rnd.sample(self.future(C, eid, 2), len(self.future(C, eid, 2))):
                if a["id"] in avoid_ids:
                    continue
                rid = self.as_emp(eid).attempt("POST", "/requests", {"kind": "offer", "day": a["day"], "assignment_id": a["id"], "note": note})
                if rid:
                    busy.add(eid)
                    return rid["id"], a
            return None

        def taker(a: dict, exclude: set[int]) -> int | None:
            pool = [e["id"] for e in self.emps.values() if e["active"] and e["id"] not in self.reserved | busy | exclude]
            self.rnd.shuffle(pool)
            for eid in pool[:40]:
                if self.validate(eid, a):
                    return eid
            return None

        market = 0
        rows = [a for a in self.future(C, None, 2) if a["employee_id"] not in self.reserved | busy]
        for a in self.rnd.sample(rows, min(200, len(rows))):   # one open offer that dolgozo001 can take over
            if self.validate(self.d1, a):
                rid = self.as_emp(a["employee_id"]).attempt("POST", "/requests", {"kind": "offer", "day": a["day"], "assignment_id": a["id"],
                                                                                   "note": "Bárki átveheti, köszönöm!"})
                if rid:
                    busy.add(a["employee_id"])
                    market += 1
                    done["felajánlás, amelyet dolgozo001 átvehet"] += 1
                    break
        for eid in initiators(10):   # further open offers on the market
            if offer(eid, self.rnd.choice(["Családi ok miatt átadnám.", "Orvosi vizsgálat (fiktív).", "Bárki átveheti."]), set()):
                market += 1
            if market >= 4:
                break
        done["nyitott felajánlás (műszakpiac)"] = market
        for state in ("awaiting", "approved", "rejected"):
            for eid in initiators(15):
                o = offer(eid, "Átadnám a műszakot.", set())
                if not o:
                    continue
                t = taker(o[1], {eid})
                if t is None:
                    self.as_emp(eid).put(f"/requests/{o[0]}", {"status": "cancelled"})
                    continue
                self.as_emp(t).post(f"/offers/{o[0]}/claim")
                busy.add(t)
                if state != "awaiting":
                    self.decide(o[0], state, "" if state == "approved" else "Az átvevőnek már sok éjszakája van.")
                done[f"átadás: {state}"] += 1
                break
        # manager reassignment (sick leave) and a pending leave that clashes with a published shift
        for a in self.rnd.sample(self.future(C, None, 2), 60):
            if a["employee_id"] in busy | self.reserved:
                continue
            t = taker(a, {a["employee_id"]})
            if t:
                self.mgr.post(f"/assignments/{a['id']}/reassign", {"employee_id": t, "note": "Betegség miatti átosztás " + NOTE})
                busy.update({a["employee_id"], t})
                done["vezetői átosztás"] += 1
                break
        for a in self.rnd.sample(self.future(C, None, 3), 60):
            if a["employee_id"] not in busy | self.reserved:
                d = date.fromisoformat(a["day"])
                self.request(a["employee_id"], "vacation", d, d, "Váratlan családi esemény – ütközik a beosztással")
                busy.add(a["employee_id"])
                done["függő szabadság, ütközik műszakkal"] += 1
                break
        # deactivated employee who still has future shifts
        for a in self.rnd.sample(self.future(C, None, 3), 60):
            eid = a["employee_id"]
            if eid not in busy | self.reserved:
                res = self.update_employee(eid, active=False)
                busy.add(eid)
                say(f"inaktivált dolgozó: {self.name(eid)} ({self.username[eid]}), {res.get('future_assignments')} jövőbeli műszakkal")
                break
        for k, v in done.items():
            say(f"{k.replace('swap_', 'csere: ')}: {v}")

    def next_month(self) -> None:
        print(f"Következő hónap ({self.D}, tervezet)…")
        D = self.D
        first, last = month_bounds(D)
        self.mgr.put(f"/months/{D}", {"deadline": min(self.today + timedelta(days=6), first - timedelta(days=1)).isoformat()})
        frames = self.pick(D, 2)
        self.admin.put(f"/hour-frames/{frames[0]}/{D}", {"target_hours": 120, "note": "Fokozatos visszatérés " + NOTE})
        self.admin.put(f"/hour-frames/{frames[1]}/{D}", {"target_hours": 180, "note": "Egyéni megállapodás " + NOTE})
        n = Counter()
        for eid in self.pick(D, 6):
            self.absence_block(D, eid, "vacation", self.rnd.randint(3, 7), "approved", "Téli szabadság"); n["szabadság jóváhagyva"] += 1
        self.absence_block(D, self.pick(D, 1)[0], "absence", 3, "approved", "Szakmai konferencia " + NOTE); n["egyéb távollét"] += 1
        for eid in self.pick(D, 3):
            self.absence_block(D, eid, "day_off", 1, "approved", "Költözés"); n["szabadnap jóváhagyva"] += 1
        self.absence_block(D, self.pick(D, 1)[0], "vacation", 10, "rejected", "Két hét utazás"); n["elutasított"] += 1
        for eid in self.pick(D, 3):
            self.absence_block(D, eid, "vacation", self.rnd.randint(2, 4), "pending", "Szabadságkérés"); n["függő szabadság"] += 1
        for eid in self.pick(D, 2):
            self.absence_block(D, eid, "day_off", 1, "pending", "Szabadnapot kérnék"); n["függő szabadnap"] += 1
        for eid in self.pick(D, 2):
            self.request(eid, "shift_request", self.day(D, self.rnd.randint(3, 25)), note="Ezen a napon szívesen dolgoznék éjszaka.")
            n["műszakigény"] += 1
        for eid in self.pick(D, 2, lambda e: e["overtime_allowed"]):
            self.request(eid, "overtime", self.day(D, self.rnd.randint(3, 25)), note="Plusz műszakot vállalnék.")
            n["túlóra-kérelem"] += 1
        ideas = [("Legyen közös hűtő a pihenőben.", "approved"), ("A triázspultra kellene még egy monitor.", "pending"),
                 ("Péntekenként legyen rövid eligazítás.", "rejected")]
        for eid, (text, st) in zip(self.pick(D, 3), ideas):
            rid = self.request(eid, "idea", self.today, note=text)
            if st != "pending":
                self.decide(rid, st, "Köszönjük!" if st == "approved" else "Jelenleg nem megvalósítható.")
            n["ötlet"] += 1
        eid = self.pick(D, 1)[0]
        rid = self.absence_block(D, eid, "vacation", 2, "pending", "Visszavonom")
        self.as_emp(eid).put(f"/requests/{rid}", {"status": "cancelled"})
        n["visszavont"] += 1
        say(", ".join(f"{k}: {v}" for k, v in n.items()))

        # wishes: dolgozo001 – in progress (not submitted); dolgozo002 – submitted with off/leave days
        c1 = self.login("dolgozo001")
        marks = self.rnd.sample([d for d in month_days(D) if d.day > 3], 8)
        for d in marks:
            c1.post(f"/wishes/{D}/shift", {"day": d.isoformat(), "shift_type_id": self.rnd.choice([self.N, self.E]), "marked": True})
        free = [d for d in month_days(D) if d not in marks and d + timedelta(days=1) not in marks and d - timedelta(days=1) not in marks]
        c1.put(f"/wishes/{D}/day", {"day": free[0].isoformat(), "kind": "off"})
        c1.put(f"/wishes/{D}/day", {"day": free[-1].isoformat(), "kind": "leave"})
        if self.emps[self.d1]["overtime_allowed"]:
            c1.put(f"/wishes/{D}/preference", {"overtime": True, "max_hours": 24, "prefers_long_blocks": False, "note": "Hétvégén is jöhetek."})
        c2 = self.login("dolgozo002")
        req = c2.get(f"/wishes/{D}")["hours"]["required"]
        c2.put(f"/wishes/{D}", {"days": self.wish_days(D, req, 4, 3, 2), "preference": self.preference(self.d2, 1.0), "submit": True})
        # others, recorded through the manager route: submitted / below the minimum / everything marked / nothing
        counts = Counter()
        for i, eid in enumerate(self.pick(D, 55)):
            if i < 38:
                req = self.mgr.get(f"/wishes/{D}/employees/{eid}")["hours"]["required"]
                days = self.wish_days(D, req, self.rnd.randint(0, 6), self.rnd.randint(0, 4), 1 if self.rnd.random() < 0.25 else 0)
                self.mgr.put(f"/wishes/{D}/employees/{eid}", {"days": days, "preference": self.preference(eid), "submit": True})
                counts["véglegesítve"] += 1
            elif i < 48:
                req = self.mgr.get(f"/wishes/{D}/employees/{eid}")["hours"]["required"]
                days = self.wish_days(D, req * 0.5, 0, self.rnd.randint(0, 2), 0)
                self.mgr.put(f"/wishes/{D}/employees/{eid}", {"days": days, "preference": self.preference(eid), "submit": False})
                counts["minimum alatt, nem véglegesítve"] += 1
            else:
                self.mgr.post(f"/wishes/{D}/employees/{eid}/bulk", {"action": "all"})
                self.mgr.post(f"/wishes/{D}/employees/{eid}/submit", {"preference": self.preference(eid, 0.6)})
                counts["mindent vállal"] += 1
        say("igények: dolgozo001 folyamatban, dolgozo002 véglegesítve, " + ", ".join(f"{k}: {v}" for k, v in counts.items()))

        locked = sum(self.add_locked(D, eid, self.day(D, k), sid, "Előre egyeztetett műszak")
                     for eid, k, sid in [(self.d1, 5, self.N), (self.d2, 9, self.E), (self.leader, 2, self.N)])
        say(f"{locked} zárolt műszak")
        self.generate(D, 5, seed=1, apply=False)              # short run kept in the history (not applied)
        self.generate(D, 45, seed=21)
        self.mgr.post(f"/schedule/{D}/versions", {"label": "Kézi mentés – egyeztetés előtt"})
        rows = [a for a in self.schedule(D) if not a["locked"]]
        self.mgr.post(f"/schedule/{D}/lock", {"locked": True, "ids": [a["id"] for a in self.rnd.sample(rows, 6)]})
        rows = [a for a in self.schedule(D) if not a["locked"]]
        edits = 0
        for a in self.rnd.sample(rows, 30):   # a manual move that keeps every minimum (the draft stays publishable)
            other = [p for p in self.eligible_positions(a["employee_id"]) if p != a["position_id"]]
            if not other or not self.mgr.attempt("PATCH", f"/assignments/{a['id']}", {"position_id": self.rnd.choice(other),
                                                                                       "note": "Kézi áthelyezés"}):
                continue
            if self.mgr.get(f"/schedule/{D}/issues")["summary"]["hard"] == 0:
                edits += 1
                break
            self.mgr.patch(f"/assignments/{a['id']}", {"position_id": a["position_id"], "note": ""})
        say(f"kézi mentés, 6 műszak zárolva, {edits} kézi áthelyezés")

    def misc(self) -> None:
        print("Értékelések, dokumentumok, értesítések…")
        P = self.P
        targets = self.rnd.sample([e["id"] for e in self.emps.values() if e["active"] and e["id"] not in self.reserved], 10)
        for i, eid in enumerate(targets):
            self.mgr.post("/evaluations", {"employee_id": eid, "month": P, "score": self.rnd.randint(3, 5), "shared": i < 6,
                                           "note": self.rnd.choice(["Megbízható, pontos munkavégzés.", "Jól kezelte a csúcsforgalmat.",
                                                                    "A dokumentáción még javíthat."])})
        self.mgr.post("/evaluations", {"employee_id": self.d1, "month": P, "score": 5, "shared": True, "note": "Kiváló együttműködés."})
        self.admin.post("/evaluations", {"employee_id": self.d1, "month": P, "score": 4, "shared": False, "note": "Belső feljegyzés (nem megosztott)."})
        self.login("dolgozo001").post("/evaluations", {"employee_id": self.d1, "month": P, "score": 4, "note": "Önértékelés: jól ment a hónap."})
        for eid in targets[:3]:
            self.as_emp(eid).post("/evaluations", {"employee_id": eid, "month": P, "score": self.rnd.randint(3, 5), "note": "Önértékelés."})
        docs = self.admin.get("/documents")
        readers = [self.username[e] for e in self.rnd.sample(sorted(self.username), 25) if self.emps.get(e, {}).get("active")]
        for u in readers + ["vezeto"]:
            cl = self.login(u)
            for d in docs:
                if self.rnd.random() < 0.7:
                    cl.post(f"/documents/{d['id']}/ack")
            if self.rnd.random() < 0.6 and u not in ("dolgozo001", "vezeto"):
                cl.post("/notifications/read")
        say(f"{len(targets) + 2} vezetői és {4} önértékelés, {len(readers) + 1} felhasználó dokumentum-visszaigazolása")

    def report(self) -> None:
        print("Összesítés:")
        with dbmod.session_scope() as db:
            def cnt(model, *where):
                return db.scalar(select(func.count()).select_from(model).where(*where)) or 0
            for mth in (self.P, self.C, self.D):
                plan = db.get(m.MonthPlan, mth)
                say(f"{mth}: {cnt(m.Assignment, m.Assignment.month == mth)} műszak, "
                    f"{cnt(m.ScheduleVersion, m.ScheduleVersion.month == mth)} verzió, "
                    f"{'publikált' if plan and plan.published else 'tervezet'}")
            by = Counter((k, s) for k, s in db.execute(select(m.WorkRequest.kind, m.WorkRequest.status)))
            say("kérelmek: " + ", ".join(f"{k}/{s}: {v}" for (k, s), v in sorted(by.items())))
            say(f"igényjelölések: {cnt(m.ShiftWish)}, napi igények: {cnt(m.ScheduleWish)}, preferenciák: {cnt(m.MonthlyPreference)}, "
                f"órakeret-egyenlegek: {cnt(m.HourBalance)}, értesítések: {cnt(m.Notification)}, auditbejegyzések: {cnt(m.AuditEntry)}")


def run(password: str, seed: int = 7, today: date | None = None) -> None:
    Scenario(password, seed, today).run()
