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


def test_0002_converts_existing_wishes_and_keeps_data(tmp_path):
    """v0.2 data: 'shift' and 'any' wishes move to shift_wishes, off/leave stay, overtime is rounded to 12, assignments get 'updated'."""
    url = f"sqlite:///{tmp_path / 'data.sqlite3'}"
    cfg = alembic_config(url)
    command.upgrade(cfg, "0001")
    eng = create_engine(url)
    with eng.begin() as c:
        c.exec_driver_sql("INSERT INTO shift_types (id, code, name, start_time, duration_minutes, is_night, color, sort_order, active) VALUES "
                          "(1,'N','Nappali','07:00',720,0,'#0',0,1),(2,'É','Éjszakai','19:00',720,1,'#0',1,1),(3,'X','Régi','08:00',480,0,'#0',2,0)")
        c.exec_driver_sql("INSERT INTO employees (id, code, name, job, active, employment_pct, overtime_allowed, created) VALUES (1,'E1','Teszt Elek','ápoló',1,100,1,'2026-01-01 00:00:00')")
        c.exec_driver_sql("INSERT INTO schedule_wishes (employee_id, month, day, kind, shift_type_id) VALUES "
                          "(1,'2027-01','2027-01-02','shift',2),(1,'2027-01','2027-01-03','any',NULL),(1,'2027-01','2027-01-04','off',NULL),(1,'2027-01','2027-01-05','leave',NULL)")
        c.exec_driver_sql("INSERT INTO preferences (employee_id, month, overtime, max_hours, prefers_long_blocks, note) VALUES (1,'2027-01',1,30,0,'')")
        c.exec_driver_sql("INSERT INTO positions (id, section_id, code, name, stations, competency_id, default_min, default_max, sort_order, active) "
                          "VALUES (1,1,'P','P','[]',1,1,1,0,1)")
        c.exec_driver_sql("INSERT INTO assignments (id, month, day, employee_id, position_id, shift_type_id, start_at, end_at, minutes, is_night, locked, source, note, created) "
                          "VALUES (1,'2027-01','2027-01-10',1,1,1,'2027-01-10 07:00:00','2027-01-10 19:00:00',720,0,0,'manual','','2026-12-01 10:00:00')")
    eng.dispose()
    command.upgrade(cfg, "head")
    eng = create_engine(url)
    with eng.connect() as c:
        marks = sorted(tuple(r) for r in c.exec_driver_sql("SELECT day, shift_type_id FROM shift_wishes ORDER BY day, shift_type_id"))
        assert marks == [("2027-01-02", 2), ("2027-01-03", 1), ("2027-01-03", 2)]   # 'any' -> every active shift type
        assert sorted(r[0] for r in c.exec_driver_sql("SELECT kind FROM schedule_wishes")) == ["leave", "off"]
        assert c.exec_driver_sql("SELECT max_hours FROM preferences").scalar() == 24
        assert c.exec_driver_sql("SELECT updated FROM assignments").scalar().startswith("2026-12-01 10:00:00")
    eng.dispose()
