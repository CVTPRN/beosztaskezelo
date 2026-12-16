"""Test fixtures. Every test runs on its own temporary SQLite copy; dev/production data are never touched."""
import os
import shutil
import tempfile
from datetime import date
from pathlib import Path

os.environ.setdefault("PBKDF2_ITERATIONS", "1000")  # fast hashing for tests only (must precede backend imports)
os.environ.pop("DATABASE_URL", None)
os.environ["BIND_ADDR"] = "127.0.0.1"
os.environ.pop("DEMO_PASSWORD", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as appmod  # noqa: E402
from backend import config, db as dbmod  # noqa: E402
from backend.services.calendar import add_months  # noqa: E402

PASSWORD = config.DEFAULT_DEMO_PASSWORD
_TEMPLATE_DIR = tempfile.mkdtemp(prefix="beosztas-template-")
_TEMPLATE = Path(_TEMPLATE_DIR) / "template.sqlite3"


def next_month() -> str:
    return add_months(date.today().strftime("%Y-%m"), 1)


@pytest.fixture(scope="session")
def template_db():
    os.environ["BEOSZTAS_DB"] = str(_TEMPLATE)
    appmod.init_database()
    dbmod.engine().dispose()
    yield _TEMPLATE
    shutil.rmtree(_TEMPLATE_DIR, ignore_errors=True)


@pytest.fixture
def db_path(template_db, tmp_path):
    path = tmp_path / "test.sqlite3"
    shutil.copy(template_db, path)
    os.environ["BEOSZTAS_DB"] = str(path)
    dbmod.configure(f"sqlite:///{path}")
    yield path
    dbmod.engine().dispose()


class Api:
    """Small wrapper: logs in, keeps the CSRF token, asserts status codes."""

    def __init__(self, client: TestClient):
        self.c = client
        self.csrf = {}
        self.session = None

    def login(self, username="admin", password=PASSWORD, expected=200):
        r = self.c.post("/api/login", json={"username": username, "password": password})
        assert r.status_code == expected, r.text
        if r.status_code == 200:
            self.csrf = {"X-CSRF-Token": r.json()["csrf"]}
            self.session = r.json()
        return r.json()

    def get(self, path, expected=200, **params):
        r = self.c.get("/api" + path, params=params or None)
        assert r.status_code == expected, f"{path}: {r.status_code} {r.text}"
        return r.json() if "json" in r.headers.get("content-type", "") else r

    def send(self, method, path, body=None, expected=200, **params):
        r = self.c.request(method, "/api" + path, json=body, headers=self.csrf, params=params or None)
        assert r.status_code == expected, f"{method} {path}: {r.status_code} {r.text}"
        return r.json()

    def post(self, path, body=None, expected=200, **params):
        return self.send("POST", path, body, expected, **params)

    def put(self, path, body=None, expected=200, **params):
        return self.send("PUT", path, body, expected, **params)

    def patch(self, path, body=None, expected=200, **params):
        return self.send("PATCH", path, body, expected, **params)

    def delete(self, path, expected=200, **params):
        return self.send("DELETE", path, None, expected, **params)


@pytest.fixture
def client(db_path):
    with TestClient(appmod.app) as c:
        yield c


@pytest.fixture
def api(client):
    return Api(client)


@pytest.fixture
def org(api):
    """Lookup helper for the seeded organisation."""
    api.login("admin")
    data = api.get("/org")
    emps = api.get("/employees")
    data["pos"] = {p["code"]: p for p in data["positions"]}
    data["comp"] = {c["code"]: c for c in data["competencies"]}
    data["shift"] = {s["code"]: s for s in data["shift_types"]}
    data["employees"] = emps
    data["by_level"] = {}
    for e in emps:
        data["by_level"].setdefault(e["highest_level"], []).append(e)
    api.csrf = {}
    return data


def employee_with(org, *codes, exclude=(), level=None):
    """First active employee holding all given competency codes (effective)."""
    need = {org["comp"][c]["id"] for c in codes}
    for e in org["employees"]:
        if e["active"] and need <= set(e["competencies"]) and e["id"] not in exclude:
            if level is None or e["highest_level"] == org["comp"][level]["id"]:
                return e
    raise AssertionError(f"no employee with {codes}")
