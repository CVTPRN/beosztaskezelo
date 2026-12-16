"""SQLAlchemy engine and session handling.

SQLite specifics are isolated here (foreign keys, WAL, BEGIN IMMEDIATE) so that switching to
PostgreSQL later only needs a different DATABASE_URL.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from . import config


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)


def _sqlite_setup(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _record):  # pragma: no cover - driver hook
        dbapi_conn.isolation_level = None  # let SQLAlchemy emit BEGIN itself
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=15000")
        cur.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn):  # pragma: no cover - driver hook
        # Take the write lock up front: avoids SQLITE_BUSY on read->write upgrades.
        conn.exec_driver_sql("BEGIN IMMEDIATE")


def configure(url: str | None = None) -> Engine:
    """(Re)create the engine. Tests call this with a temporary database URL."""
    global _engine
    url = url or config.database_url()
    if _engine is not None:
        _engine.dispose()
    kwargs = {}
    if url.startswith("sqlite"):
        path = url.split("///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
    _engine = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):
        _sqlite_setup(_engine)
    SessionLocal.configure(bind=_engine)
    return _engine


def engine() -> Engine:
    return _engine or configure()


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one transaction per request, committed on success."""
    engine()
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    engine()
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
