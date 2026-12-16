"""(Re)create the demo database with the fictional emergency department (95 employees).

Usage (from the project root):
    python -m scripts.seed_fake            # initialise the DB if empty (migrations + seed)
    python -m scripts.seed_fake --reset    # delete the DB file first, then seed again
    python -m scripts.seed_fake --reset --demo-activity
                                           # also play through the full fictional demo scenario
                                           # (see scripts/demo_scenario.py; ~2-3 minutes)

Every name and record is randomly generated and fictional. The password of the seeded
accounts is DEMO_PASSWORD (or the documented local default when not exposed on the network).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from sqlalchemy import func, select

from backend import app as appmod
from backend import config, db as dbmod
from backend.models import Assignment


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true", help="delete the SQLite file before seeding")
    ap.add_argument("--demo-activity", action="store_true", help="play through the full demo scenario (schedules, requests, wishes, swaps …)")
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
        with dbmod.session_scope() as db:
            if db.scalar(select(func.count()).select_from(Assignment)):
                raise SystemExit("Az adatbázisban már van beosztás. A teljes tesztforgatókönyvhöz használd a --reset kapcsolót is.")
        from scripts import demo_scenario  # noqa: PLC0415 – imports the app only when needed
        demo_scenario.run(config.load_settings().demo_password, seed=args.seed)
    print("Kész. Adatbázis:", url)


if __name__ == "__main__":
    main()
