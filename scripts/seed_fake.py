"""Fill the demo database with fictional employees and related test data.

Usage (from the project root):
    python -m scripts.seed_fake                # adds 100 fictional employees to the current DB
    python -m scripts.seed_fake --reset        # deletes the DB file first, then seeds
    python -m scripts.seed_fake --count 50 --seed 7

Every name and record is randomly generated and fictional. Assignments go through the
application's own validation (competency, capacity, monthly hours, absence, rest rule),
so the result is consistent with what the API would allow.
"""
import argparse
import calendar
import random
import secrets
from datetime import date, timedelta

from backend import app as appmod
from backend.app import Assignment, HTTPException, SHIFT_HOURS, audit, db, init, insert_assignment, notify, now, password_hash

MARKER = "seed.fake"
SURNAMES = ["Kovács", "Szabó", "Tóth", "Nagy", "Horváth", "Varga", "Kiss", "Molnár", "Németh", "Farkas", "Balogh", "Papp",
            "Takács", "Juhász", "Lakatos", "Mészáros", "Oláh", "Simon", "Rácz", "Fekete", "Szilágyi", "Török", "Fehér",
            "Balázs", "Gál", "Kis", "Szűcs", "Kocsis", "Orsós", "Pintér", "Fodor", "Szalai", "Sipos", "Magyar", "Lukács"]
FIRST_NAMES = ["Anna", "Bence", "Csenge", "Dávid", "Emese", "Ferenc", "Gréta", "Hunor", "Ilona", "János", "Katalin", "Levente",
               "Márta", "Nándor", "Orsolya", "Péter", "Réka", "Sándor", "Tímea", "Viktor", "Zsófia", "Ádám", "Boglárka",
               "Gergely", "Hajnalka", "Imre", "Judit", "Kristóf", "Lilla", "Máté", "Nóra", "Olivér", "Petra", "Richárd", "Szilvia"]
JOBS = [("Ápoló", 50), ("Szakápoló", 20), ("Betegkísérő", 18), ("Műszakvezető", 7), ("Gyakornok", 5)]
EXTRA_POSITIONS = [("Sürgősségi ellátás", 8), ("Ambulancia", 6), ("Gyógyszerelés", 4)]
NOTES = {
    "absence": ["Családi esemény", "Hivatalos ügyintézés", "Továbbképzés", "Költözés"],
    "day_off": ["Szabadság", "Pihenőnap kérése", "Hosszú hétvége", "Gyermek iskolai programja"],
    "sick": ["Táppénz", "Orvosi igazolás leadva", "Lázas megbetegedés"],
    "shift_request": ["Szívesen vállalnék éjszakát", "Hétvégi nappalt kérek", "Rövid műszakot kérnék"],
    "overtime": ["Vállalok plusz műszakot", "Túlóra a hónap második felében", "Hétvégi túlóra"],
    "idea": ["Új átadás-átvételi sablon", "Gyógyszerkocsi átrendezése", "Közös naptár a cserékhez", "Pihenőszoba felújítása"],
    "swap": ["Cserélnék valakivel", "Családi ok miatt cserét kérek"],
    "offer": ["Felajánlom ezt a műszakot", "Átadnám, ha valaki vállalja"],
}
DEVICES = ["Infúziós pumpa #01", "Infúziós pumpa #02", "Infúziós pumpa #03", "Defibrillátor (F)", "Defibrillátor (K)",
           "Betegőrző monitor 1", "Betegőrző monitor 2", "Szállítókocsi A", "Szállítókocsi B", "Vérnyomásmérő 5", "Pulzoximéter 7",
           "EKG készülék"]
DOCS = [("Átadás-átvétel rendje", "Kitalált eljárásrend: műszakváltáskor szóbeli és írásos átadás szükséges."),
        ("Eszközhiba bejelentése", "Kitalált tájékoztató: a hibás eszközt az Eszközök oldalon kell jelezni."),
        ("Átadás-átvétel rendje", "Kitalált eljárásrend, 2. verzió: az átadás a pihenőidő előtt 15 perccel kezdődik.")]


def shift_month(d, delta):
    m = d.month - 1 + delta
    return date(d.year + m // 12, m % 12 + 1, 1)


def month_key(d): return d.strftime("%Y-%m")


def random_range(rng, first: date, span_days=3):
    days = calendar.monthrange(first.year, first.month)[1]
    start = first + timedelta(days=rng.randrange(days))
    end = min(start + timedelta(days=rng.randrange(span_days)), first + timedelta(days=days - 1))
    return start.isoformat(), end.isoformat()


def seed(count=100, rng_seed=42, accounts=True, password=None):
    rng = random.Random(rng_seed)
    password = password or appmod.SECRET
    init()
    with db() as c:
        if c.execute("SELECT 1 FROM audit WHERE action=?", (MARKER,)).fetchone():
            raise SystemExit("A fiktív adatok már be vannak töltve. Újratöltéshez: python -m scripts.seed_fake --reset")
        admin = dict(c.execute("SELECT * FROM users WHERE role='admin' ORDER BY id LIMIT 1").fetchone())

        # Positions: the default catalogue is too small for 100 people, so add larger fictional units.
        for name, cap in EXTRA_POSITIONS:
            c.execute("INSERT OR IGNORE INTO positions(name,capacity) VALUES(?,?)", (name, cap))
        pos = {r["name"]: r["id"] for r in c.execute("SELECT id,name FROM positions")}
        caps = {r["id"]: r["capacity"] for r in c.execute("SELECT id,capacity FROM positions")}
        nursing = [pos["Triázs"], pos["Megfigyelő"], pos["Sürgősségi ellátás"], pos["Ambulancia"], pos["Gyógyszerelés"]]

        # Employees, unique fictional names
        names = rng.sample([f"{s} {f}" for s in SURNAMES for f in FIRST_NAMES], count)
        jobs, weights = zip(*JOBS)
        emp_ids = []
        for i, name in enumerate(names, 1):
            job = rng.choices(jobs, weights)[0]
            hours = rng.choice([120, 140, 160, 168, 168, 176])
            active = 0 if rng.random() < 0.07 else 1
            eid = c.execute("INSERT INTO employees(name,job,monthly_hours,active) VALUES(?,?,?,?)", (name, job, hours, active)).lastrowid
            if job == "Betegkísérő":
                comp = {pos["Betegkísérés"]} | ({pos["Ambulancia"]} if rng.random() < 0.4 else set())
            elif job == "Műszakvezető":
                comp = {pos["Műszakvezető"], pos["Triázs"], pos["Sürgősségi ellátás"]}
            elif job == "Gyakornok":
                comp = {rng.choice([pos["Megfigyelő"], pos["Gyógyszerelés"]])}
            else:
                comp = set(rng.sample(nursing, rng.randint(2, 4)))
            c.executemany("INSERT INTO competencies VALUES(?,?)", [(eid, p) for p in comp])
            emp_ids.append((eid, active))
        active_ids = [e for e, a in emp_ids if a]

        # Login accounts: dolgozo001 … dolgozoNNN, same demo password as the default accounts
        user_of = {}
        if accounts:
            for i, (eid, _) in enumerate(emp_ids, 1):
                salt = secrets.token_hex(16)
                user_of[eid] = c.execute("INSERT INTO users(username,salt,password,role,employee_id) VALUES(?,?,?,?,?)",
                                         (f"dolgozo{i:03d}", salt, password_hash(password, salt), "staff", eid)).lastrowid

        today = date.today()
        prev_m, cur_m, next_m = shift_month(today, -1), shift_month(today, 0), shift_month(today, 1)

        def add_request(eid, kind, start, end, status, assignment_id=None):
            created = (today - timedelta(days=rng.randrange(40), minutes=rng.randrange(1440))).isoformat()
            return c.execute("INSERT INTO requests(employee_id,kind,day,end_day,note,status,assignment_id,created) VALUES(?,?,?,?,?,?,?,?)",
                             (eid, kind, start, end, rng.choice(NOTES[kind]), status, assignment_id, created)).lastrowid

        # Approved absences first, so the schedule respects them.
        for _ in range(count // 2):
            m = rng.choice([prev_m, cur_m, next_m])
            add_request(rng.choice(active_ids), rng.choice(["absence", "day_off", "sick"]), *random_range(rng, m), "approved")

        # Schedule: previous month (later published) and current month (draft); next month stays empty for the generator.
        stats = {}
        for m in (prev_m, cur_m):
            mk = month_key(m)
            c.execute("INSERT OR IGNORE INTO months(month) VALUES(?)", (mk,))
            load = {e: 0 for e in active_ids}
            comp = {}
            for r in c.execute("SELECT employee_id,position_id FROM competencies"):
                comp.setdefault(r[1], []).append(r[0])
            created = 0
            # Targets per (day, position, shift), then fill them round-robin one slot at a time,
            # so that the limited hour budgets are spread evenly over the whole month.
            targets = {}
            for d in range(1, calendar.monthrange(m.year, m.month)[1] + 1):
                day = f"{mk}-{d:02d}"
                for pid, cap in caps.items():
                    for shift in ("N", "É", "R"):
                        target = cap if shift != "R" else (1 if rng.random() < 0.3 else 0)
                        if shift != "R" and rng.random() < 0.15:
                            target = max(0, target - 1)  # leave realistic gaps
                        target -= c.execute("SELECT COUNT(*) FROM assignments WHERE day=? AND position_id=? AND shift=?", (day, pid, shift)).fetchone()[0]
                        if target > 0: targets[(day, pid, shift)] = target
            slots = list(targets)
            for round_no in range(max(targets.values(), default=0)):
                rng.shuffle(slots)
                for key in slots:
                    if targets[key] <= round_no: continue
                    day, pid, shift = key
                    cands = [e for e in comp.get(pid, []) if e in load]
                    rng.shuffle(cands)
                    for e in sorted(cands, key=lambda x: load[x]):
                        try:
                            insert_assignment(c, Assignment(day=day, employee_id=e, position_id=pid, shift=shift))
                        except HTTPException as exc:
                            if exc.status_code == 409: continue
                            raise
                        load[e] += SHIFT_HOURS[shift]; created += 1
                        break
            stats[mk] = created
        c.execute("UPDATE months SET published=1, deadline=? WHERE month=?", ((prev_m - timedelta(days=10)).isoformat(), month_key(prev_m)))
        c.execute("UPDATE months SET deadline=? WHERE month=?", ((cur_m - timedelta(days=10)).isoformat(), month_key(cur_m)))
        c.execute("INSERT INTO months(month,published,deadline) VALUES(?,0,?) ON CONFLICT(month) DO UPDATE SET deadline=excluded.deadline",
                  (month_key(next_m), (next_m - timedelta(days=5)).isoformat()))

        # Other requests with mixed statuses
        for _ in range(count + count // 2):
            kind = rng.choices(["absence", "day_off", "sick", "shift_request", "overtime", "idea"], [3, 4, 1, 3, 2, 2])[0]
            m = rng.choice([cur_m, next_m])
            status = rng.choices(["pending", "rejected", "cancelled"] + (["approved"] if kind not in ("absence", "day_off", "sick") else []),
                                 [6, 2, 1] + ([2] if kind not in ("absence", "day_off", "sick") else []))[0]
            add_request(rng.choice(active_ids), kind, *random_range(rng, m), status)

        # Pending offers and swaps for current-month draft shifts (one per shift)
        fake = set(e for e, _ in emp_ids)
        shifts = [r for r in c.execute("SELECT id,employee_id,day FROM assignments WHERE day LIKE ? AND day>=?", (month_key(cur_m) + "%", today.isoformat())) if r[1] in fake]
        for i, (aid, eid, day) in enumerate(rng.sample(shifts, min(len(shifts), count // 5))):
            add_request(eid, "offer" if i % 3 else "swap", day, day, "pending", aid)

        # Preferences, notifications, evaluations, acknowledgements
        for eid in active_ids:
            for m in (cur_m, next_m):
                if rng.random() < 0.6:
                    ot = rng.random() < 0.5
                    c.execute("INSERT OR IGNORE INTO preferences VALUES(?,?,?,?)", (eid, month_key(m), int(ot), rng.choice([8, 12, 24, 36]) if ot else 0))
            notify(c, eid, f"Publikálták a(z) {month_key(prev_m)} havi tesztbeosztást.")
            if rng.random() < 0.4:
                notify(c, eid, "Új eljárásrend érhető el: Átadás-átvétel rendje (v2).")
        c.execute("UPDATE notifications SET read=1 WHERE id IN (SELECT id FROM notifications WHERE employee_id IN (%s) AND abs(random()) %% 2 = 0)"
                  % ",".join(map(str, active_ids)))
        for eid in rng.sample(active_ids, len(active_ids) * 2 // 3):
            c.execute("INSERT OR IGNORE INTO evaluations(employee_id,author_id,month,score,note) VALUES(?,?,?,?,?)",
                      (eid, admin["id"], month_key(prev_m), rng.randint(2, 5), rng.choice(["Megbízható munkavégzés.", "Jó csapatmunka.", "Fejlődés látható.", "Pontosabb dokumentáció javasolt."])))
            if eid in user_of and rng.random() < 0.5:
                c.execute("INSERT OR IGNORE INTO evaluations(employee_id,author_id,month,score,note) VALUES(?,?,?,?,?)",
                          (eid, user_of[eid], month_key(prev_m), rng.randint(3, 5), "Önértékelés (kitalált)."))

        for name in DEVICES:
            c.execute("INSERT OR IGNORE INTO devices(name,working,note,changed) VALUES(?,?,?,?)",
                      (name.strip(), int(rng.random() > 0.2), rng.choice(["", "", "Kalibrálás esedékes", "Akkumulátor gyenge"]), now()))
        for title, body in DOCS:
            v = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM documents WHERE title=?", (title,)).fetchone()[0]
            did = c.execute("INSERT INTO documents(title,body,version,created) VALUES(?,?,?,?)", (title, body, v, now())).lastrowid
            for uid in user_of.values():
                if rng.random() < 0.5:
                    c.execute("INSERT OR IGNORE INTO acknowledgements VALUES(?,?,?)", (did, uid, now()))

        audit(c, admin, MARKER, f"{count} fiktív munkatárs")
        total = c.execute("SELECT COUNT(*) FROM requests").fetchone()[0]
    return {"employees": count, "accounts": len(user_of), "assignments": stats, "requests": total}


def main():
    ap = argparse.ArgumentParser(description="Fiktív tesztadatok betöltése")
    ap.add_argument("--count", type=int, default=100)
    ap.add_argument("--seed", type=int, default=42, help="véletlenszám-mag (azonos mag = azonos adatok)")
    ap.add_argument("--reset", action="store_true", help="az adatbázisfájl törlése betöltés előtt")
    ap.add_argument("--no-accounts", action="store_true", help="ne hozzon létre belépési fiókokat")
    a = ap.parse_args()
    if not 1 <= a.count <= len(SURNAMES) * len(FIRST_NAMES):
        raise SystemExit("Érvénytelen --count.")
    if a.reset and appmod.DB.exists():
        appmod.DB.unlink()
    print(f"Adatbázis: {appmod.DB}")
    print(seed(a.count, a.seed, accounts=not a.no_accounts))


if __name__ == "__main__":
    main()
