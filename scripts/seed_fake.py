"""(Re)create the demo database with the fictional emergency department (95 employees).

Usage (from the project root):
    python -m scripts.seed_fake            # initialise the DB if empty (migrations + seed)
    python -m scripts.seed_fake --reset    # delete the DB file first, then seed again
    python -m scripts.seed_fake --reset --demo-activity
                                           # also add sample overtime preferences for next month

Every name and record is randomly generated and fictional. The password of the seeded
accounts is DEMO_PASSWORD (or the documented local default when not exposed on the network).
"""
from __future__ import annotations

import argparse
import random
from datetime import date
from pathlib import Path

from backend import app as appmod
from backend import config, db as dbmod
from backend.models import Employee, MonthlyPreference
from backend.services.calendar import add_months


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="delete the SQLite file before seeding")
    ap.add_argument("--demo-activity", action="store_true", help="add sample overtime preferences for next month")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    url = config.database_url()
    if args.reset and url.startswith("sqlite:///"):
        p = Path(url.removeprefix("sqlite:///"))
        for f in (p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm")):
            if f.exists():
                f.unlink()
        print(f"Törölve: {p}")
    appmod.init_database()

    if args.demo_activity:
        rnd = random.Random(args.seed)
        month = add_months(date.today().strftime("%Y-%m"), 1)
        with dbmod.session_scope() as db:
            emps = db.query(Employee).filter(Employee.active, Employee.overtime_allowed).all()
            for e in rnd.sample(emps, k=min(25, len(emps))):
                if not db.get(MonthlyPreference, (e.id, month)):
                    db.add(MonthlyPreference(employee_id=e.id, month=month, overtime=True, max_hours=rnd.choice([12, 24])))
        print(f"Túlóravállalás rögzítve 25 dolgozónak ({month}).")
    print("Kész. Adatbázis:", url)


if __name__ == "__main__":
    main()
