"""Schedule versions: immutable JSON snapshots of a month's assignments."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Assignment, ScheduleVersion

FIELDS = ("employee_id", "position_id", "shift_type_id", "station", "minutes", "is_night", "locked", "source", "note")


def serialize(a: Assignment) -> dict:
    return {"day": a.day.isoformat(), "start_at": a.start_at.isoformat(), "end_at": a.end_at.isoformat(), **{f: getattr(a, f) for f in FIELDS}}


def snapshot(db: Session, month: str, kind: str, label: str, author_id: int | None, rules_version: int | None = None) -> ScheduleVersion:
    db.flush()
    rows = db.scalars(select(Assignment).where(Assignment.month == month).order_by(Assignment.day, Assignment.employee_id)).all()
    number = (db.scalar(select(func.max(ScheduleVersion.number)).where(ScheduleVersion.month == month)) or 0) + 1
    v = ScheduleVersion(month=month, number=number, kind=kind, label=label[:200], author_id=author_id, rules_version=rules_version,
                        data=[serialize(a) for a in rows])
    db.add(v)
    db.flush()
    return v


def restore(db: Session, version: ScheduleVersion) -> int:
    """Replace the month's assignments with the snapshot (caller validates and checks draft state)."""
    db.execute(delete(Assignment).where(Assignment.month == version.month))
    for r in version.data:
        db.add(Assignment(month=version.month, day=date.fromisoformat(r["day"]), start_at=datetime.fromisoformat(r["start_at"]),
                          end_at=datetime.fromisoformat(r["end_at"]), **{f: r[f] for f in FIELDS}))
    db.flush()
    return len(version.data)


def diff(old: list[dict], new: list[dict]) -> dict:
    key = lambda r: (r["day"], r["employee_id"], r["shift_type_id"])  # noqa: E731
    a, b = {key(r): r for r in old}, {key(r): r for r in new}
    added = [b[k] for k in b.keys() - a.keys()]
    removed = [a[k] for k in a.keys() - b.keys()]
    changed = [{"before": a[k], "after": b[k]} for k in a.keys() & b.keys() if a[k]["position_id"] != b[k]["position_id"] or a[k]["locked"] != b[k]["locked"]]
    return {"added": sorted(added, key=lambda r: r["day"]), "removed": sorted(removed, key=lambda r: r["day"]), "changed": changed}
