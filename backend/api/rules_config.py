"""Versioned working-time rules and optimisation weights."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..models import ConfigVersion, User
from ..security import DB, Admin, Auth, Manager, fail
from ..services import settings as cfg
from .common import audit

router = APIRouter(tags=["Munkarendi szabályok és optimalizálás"])
Kind = Literal["rules", "weights"]


class ConfigIn(BaseModel):
    data: dict
    note: str = Field(default="", max_length=300)


def _schema(kind: str) -> list[dict]:
    if kind == "rules":
        return [{"key": k, **v} for k, v in cfg.RULES_SCHEMA.items()]
    return [{"key": k, "group": "weights", **v} for k, v in cfg.WEIGHTS_SCHEMA.items()] + \
           [{"key": k, "group": "solver", **v} for k, v in cfg.SOLVER_SCHEMA.items()]


@router.get("/config/{kind}")
def get_config(kind: Kind, u: Auth, db: DB):
    version, data = cfg.current(db, kind)
    return {"kind": kind, "version": version, "data": data, "schema": _schema(kind)}


@router.get("/config/{kind}/history")
def config_history(kind: Kind, u: Manager, db: DB):
    rows = db.execute(select(ConfigVersion, User.username).outerjoin(User, User.id == ConfigVersion.author_id)
                      .where(ConfigVersion.kind == kind).order_by(ConfigVersion.version.desc())).all()
    return [{"version": r.version, "data": r.data, "note": r.note, "created": r.created.isoformat(), "author": name or "rendszer"} for r, name in rows]


@router.put("/config/{kind}")
def save_config(kind: Kind, body: ConfigIn, u: Admin, db: DB):
    old_version, old = cfg.current(db, kind)
    try:
        row = cfg.save(db, kind, body.data, u.id, body.note)
    except ValueError as exc:
        fail(422, str(exc))
    changed = {k: {"from": old.get(k), "to": v} for k, v in row.data.items() if old.get(k) != v}
    # Published schedules are snapshots; a new rule version never rewrites them.
    audit(db, u, f"config.{kind}", f"v{old_version} → v{row.version}", kind, {"changed": changed, "note": body.note})
    return {"version": row.version, "changed": changed}
