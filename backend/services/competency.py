"""Competency hierarchy resolution.

Effective competencies of an employee =
    explicitly granted
  ∪ every lower level in the same hierarchy group as a granted competency
  − explicit exceptions (granted=False rows)
"""
from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Competency, Employee, EmployeeCompetency


class CompetencyIndex:
    def __init__(self, competencies: Iterable[Competency]):
        self.by_id = {c.id: c for c in competencies}
        self.groups: dict[str, list[Competency]] = defaultdict(list)
        for c in self.by_id.values():
            if c.hierarchy_group and c.hierarchy_level is not None and c.active:
                self.groups[c.hierarchy_group].append(c)

    def implied_by(self, competency_id: int) -> set[int]:
        """Competency itself plus all lower levels of its ladder."""
        c = self.by_id.get(competency_id)
        if not c:
            return set()
        out = {c.id}
        if c.hierarchy_group and c.hierarchy_level is not None:
            out |= {x.id for x in self.groups.get(c.hierarchy_group, []) if x.hierarchy_level < c.hierarchy_level}
        return out

    def effective(self, rows: Iterable[EmployeeCompetency]) -> set[int]:
        rows = list(rows)
        granted = {r.competency_id for r in rows if r.granted}
        denied = {r.competency_id for r in rows if not r.granted}
        out: set[int] = set()
        for cid in granted:
            out |= self.implied_by(cid)
        out -= denied
        return {cid for cid in out if cid in self.by_id and self.by_id[cid].active}

    def highest_level(self, effective: set[int], group: str = "clinical") -> Competency | None:
        ladder = [c for c in self.groups.get(group, []) if c.id in effective]
        return max(ladder, key=lambda c: c.hierarchy_level, default=None)

    def normalize_selection(self, selected: Iterable[int]) -> list[tuple[int, bool]]:
        """Store a UI selection so that the effective set equals the selection exactly:
        selected ids are explicit grants; inherited ids the user unticked become exceptions."""
        selected = set(selected)
        implied = set().union(*(self.implied_by(c) for c in selected)) if selected else set()
        return [(cid, True) for cid in sorted(selected)] + [(cid, False) for cid in sorted(implied - selected)]


def load_index(db: Session) -> CompetencyIndex:
    return CompetencyIndex(db.scalars(select(Competency)).all())


def effective_map(db: Session, employees: Iterable[Employee], index: CompetencyIndex | None = None) -> dict[int, set[int]]:
    index = index or load_index(db)
    return {e.id: index.effective(e.competencies) for e in employees}
