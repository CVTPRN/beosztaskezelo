"""FastAPI application factory. Run with:  uvicorn backend.app:app --host 127.0.0.1 --port 8000"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import config, db as dbmod, errors, migrate
from .config import ROOT
from .models import AppMeta
from .seed import seed_all

log = logging.getLogger("beosztas")


def init_database() -> None:
    """Migrate to the latest schema and seed the fictional department on first start."""
    settings = config.load_settings()
    config.check_exposure(settings)
    url = config.database_url()
    dbmod.configure(url)
    migrate.upgrade(url)
    with dbmod.session_scope() as s:
        seed_all(s, settings.demo_password, settings.using_default_password)
        flag = s.get(AppMeta, "default_password")
        if settings.exposed and flag and flag.value == "1":
            raise config.InsecureConfiguration(
                "Az adatbázis tesztfiókjai a nyilvános demójelszót használják, ezért hálózatról nem tehető elérhetővé. "
                "Hozd létre újra az adatbázist egyedi DEMO_PASSWORD értékkel (python -m scripts.seed_fake --reset).")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_database()
    yield


def create_app() -> FastAPI:
    from .api import auth, calendar, employees, generation, misc, org, reports, requests, rules_config, schedule, wishes

    app = FastAPI(title="Beosztáskezelő – teszt API", version="0.2.0", lifespan=lifespan,
                  description="Sürgősségi osztály beosztáskezelő tesztalkalmazás (kizárólag fiktív adatokkal).")
    errors.install(app)
    for module in (auth, org, employees, rules_config, schedule, calendar, generation, wishes, requests, reports, misc):
        app.include_router(module.router, prefix="/api")
    app.mount("/assets", StaticFiles(directory=ROOT / "frontend"), name="assets")

    @app.get("/", include_in_schema=False)
    def frontend():
        return FileResponse(ROOT / "frontend" / "index.html")

    return app


app = create_app()
