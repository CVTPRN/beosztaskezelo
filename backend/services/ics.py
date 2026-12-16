"""Calendar export: iCalendar (.ics, Apple Calendar / Google import) and the human-readable work location.

Shift times are stored as local wall-clock time of the department (Europe/Budapest); the .ics file
carries them with TZID=Europe/Budapest and an embedded VTIMEZONE (CET/CEST rules), so calendar apps
show the right time without relying on the server's time-zone database.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Assignment, Department, Institution, Position, Section, ShiftType

TZID = "Europe/Budapest"
PRODID = "-//Beosztaskezelo//Muszakexport v0.3//HU"
VTIMEZONE = [
    "BEGIN:VTIMEZONE", f"TZID:{TZID}",
    "BEGIN:DAYLIGHT", "TZOFFSETFROM:+0100", "TZOFFSETTO:+0200", "TZNAME:CEST", "DTSTART:19700329T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU", "END:DAYLIGHT",
    "BEGIN:STANDARD", "TZOFFSETFROM:+0200", "TZOFFSETTO:+0100", "TZNAME:CET", "DTSTART:19701025T030000",
    "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU", "END:STANDARD",
    "END:VTIMEZONE",
]


class Locations:
    """Builds 'Position (station) – Section, Department, Institution' texts with a small cache."""

    def __init__(self, db: Session):
        self.db = db
        self.pos = {p.id: p for p in db.scalars(select(Position))}
        self.sec = {s.id: s for s in db.scalars(select(Section))}
        self.dept = {d.id: d for d in db.scalars(select(Department))}
        self.inst = {i.id: i for i in db.scalars(select(Institution))}

    def parts(self, position_id: int, station: str | None) -> dict:
        p = self.pos.get(position_id)
        s = self.sec.get(p.section_id) if p else None
        d = self.dept.get(s.department_id) if s else None
        i = self.inst.get(d.institution_id) if d else None
        place = (p.name if p else "?") + (f" ({station})" if station and p and len(p.stations or []) > 1 else "")
        return {"position": p.name if p else "?", "station": station, "section": s.name if s else None,
                "department": d.name if d else None, "institution": i.name if i else None,
                "text": ", ".join(x for x in [place, s.name if s else None, d.name if d else None, i.name if i else None] if x)}

    def text(self, position_id: int, station: str | None) -> str:
        return self.parts(position_id, station)["text"]


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """RFC 5545 line folding at 75 octets (UTF-8 safe)."""
    out, cur = [], ""
    for ch in line:
        limit = 75 if not out else 74
        if len((cur + ch).encode("utf-8")) > limit:
            out.append(cur)
            cur = ch
        else:
            cur += ch
    out.append(cur)
    return [out[0]] + [" " + x for x in out[1:]]


def _local(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%S")


def event_lines(a: Assignment, st: ShiftType | None, location: str, stamp: datetime) -> list[str]:
    name = st.name if st else "Műszak"
    updated = a.updated or a.created or stamp
    return [
        "BEGIN:VEVENT",
        f"UID:assignment-{a.id}@beosztaskezelo",
        f"DTSTAMP:{stamp.strftime('%Y%m%dT%H%M%SZ')}",
        f"SEQUENCE:{int(updated.timestamp()) // 60 % 2_000_000_000}",
        f"DTSTART;TZID={TZID}:{_local(a.start_at)}",
        f"DTEND;TZID={TZID}:{_local(a.end_at)}",
        f"SUMMARY:{_esc(f'{name} műszak – {location.split(',')[0]}')}",
        f"LOCATION:{_esc(location)}",
        f"DESCRIPTION:{_esc(f'{name} műszak ({a.minutes / 60:g} óra)\nHely: {location}' + (f'\nMegjegyzés: {a.note}' if a.note else ''))}",
        "TRANSP:OPAQUE",
        "END:VEVENT",
    ]


def build_ics(db: Session, rows: list[Assignment], calname: str = "Műszakjaim") -> str:
    loc = Locations(db)
    types = {s.id: s for s in db.scalars(select(ShiftType))}
    stamp = datetime.now(timezone.utc).replace(microsecond=0)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:{PRODID}", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{_esc(calname)}", f"X-WR-TIMEZONE:{TZID}", *VTIMEZONE]
    for a in rows:
        lines += event_lines(a, types.get(a.shift_type_id), loc.text(a.position_id, a.station), stamp)
    lines.append("END:VCALENDAR")
    return "\r\n".join(f for line in lines for f in _fold(line)) + "\r\n"
