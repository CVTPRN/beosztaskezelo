"""Alembic migrations: upgrade/downgrade on an empty database, models match the migration head."""
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from backend.db import Base
from backend.migrate import alembic_config


def test_upgrade_downgrade_roundtrip(tmp_path):
    url = f"sqlite:///{tmp_path / 'mig.sqlite3'}"
    cfg = alembic_config(url)
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    tables = set(inspect(eng).get_table_names())
    assert {"employees", "positions", "assignments", "schedule_versions", "config_versions", "generation_runs", "alembic_version"} <= tables
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"render_as_batch": True}), Base.metadata)
    assert diff == [], f"models and migrations differ: {diff}"
    eng.dispose()
    command.downgrade(cfg, "base")
    eng = create_engine(url)
    assert set(inspect(eng).get_table_names()) <= {"alembic_version"}
    eng.dispose()


def test_legacy_v01_database_is_moved_aside(tmp_path, monkeypatch):
    import sqlite3
    from backend import db as dbmod, migrate
    path = tmp_path / "old.sqlite3"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE employees(id INTEGER PRIMARY KEY, name TEXT)")
    con.commit()
    con.close()
    url = f"sqlite:///{path}"
    dbmod.configure(url)
    migrate.upgrade(url)
    assert list(tmp_path.glob("old.v01-*.bak"))
    assert "alembic_version" in inspect(dbmod.engine()).get_table_names()
    dbmod.engine().dispose()
