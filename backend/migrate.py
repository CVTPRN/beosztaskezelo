"""Programmatic Alembic upgrade used at application start-up and by the tests."""
from __future__ import annotations

import logging
import shutil
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from . import db as dbmod
from .config import ROOT

log = logging.getLogger("beosztas")


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    cfg.attributes["configure_logger"] = False
    return cfg


def _backup_legacy(url: str) -> None:
    """v0.1 created tables without Alembic. Its demo data is synthetic, so it is moved aside, not converted."""
    if not url.startswith("sqlite:///"):
        return
    insp = inspect(dbmod.engine())
    tables = set(insp.get_table_names())
    if tables and "alembic_version" not in tables:
        dbmod.engine().dispose()
        path = Path(url.split("///", 1)[1])
        backup = path.with_suffix(f".v01-{datetime.now():%Y%m%d%H%M%S}.bak")
        shutil.move(path, backup)
        for ext in ("-wal", "-shm"):
            side = Path(str(path) + ext)
            if side.exists():
                side.unlink()
        log.warning("Régi (v0.1) adatbázis félretéve: %s", backup)
        dbmod.configure(url)


def upgrade(url: str) -> None:
    _backup_legacy(url)
    command.upgrade(alembic_config(url), "head")
