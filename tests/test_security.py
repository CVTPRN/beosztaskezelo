"""Authentication, inactive users, roles, CSRF, exposure checks, evaluation visibility."""
import pytest

from backend import config
from tests.conftest import next_month


def test_inactive_employee_cannot_login_and_sessions_are_revoked(api, client, org):
    staff = api.login("dolgozo")
    staff_cookie = client.cookies.get("beosztas_session")
    api.login("admin")
    e = next(x for x in api.get("/employees") if x["id"] == staff["employee_id"])
    r = api.put(f"/employees/{e['id']}", {"name": e["name"], "job": e["job"], "active": False, "employment_pct": e["employment_pct"], "competencies": e["competencies"]})
    assert r["revoked_sessions"] >= 1
    client.cookies.set("beosztas_session", staff_cookie)
    assert client.get("/api/session").status_code == 401  # old session invalid
    api.login("dolgozo", expected=403)  # login refused


def test_inactive_account_checked_on_every_request(api, client):
    api.login("dolgozo001")
    cookie = client.cookies.get("beosztas_session")
    from backend import db as dbmod
    from backend.models import User
    from sqlalchemy import update
    with dbmod.session_scope() as s:  # bypass the API: even then the next request is refused
        s.execute(update(User).where(User.username == "dolgozo001").values(active=False))
    client.cookies.set("beosztas_session", cookie)
    assert client.get("/api/summary", params={"month": next_month()}).status_code == 401


def test_account_management(api):
    api.login("admin")
    accts = {a["username"]: a for a in api.get("/accounts")}
    assert {"admin", "vezeto", "dolgozo", "dolgozo001", "dolgozo095"} <= set(accts)
    api.put(f"/accounts/{accts['admin']['id']}", {"role": "staff", "active": True}, 409)  # cannot demote yourself
    api.put(f"/accounts/{accts['dolgozo002']['id']}", {"role": "staff", "active": False})
    api.login("dolgozo002", expected=403)


def test_role_permissions(api):
    m = next_month()
    api.login("dolgozo")
    for path in (f"/schedule/{m}/issues", f"/reports/{m}", f"/generation/{m}/runs", "/audit", f"/wishes/{m}/status"):
        api.get(path, 403)
    api.login("vezeto")
    api.get(f"/reports/{m}")
    api.get(f"/wishes/{m}/status")
    api.get("/audit", 403)  # audit log and configuration are admin only
    api.put("/config/weights", {"data": {}}, 403)


def test_csrf_required_for_writes(api, client):
    api.login("admin")
    assert client.post("/api/documents", json={"title": "x" * 3, "body": "yyy"}).status_code == 403
    assert client.post("/api/documents", json={"title": "x" * 3, "body": "yyy"}, headers={"X-CSRF-Token": "rossz"}).status_code == 403


def test_password_change(api):
    api.login("dolgozo003")
    api.post("/password", {"old_password": "rossz-jelszo", "new_password": "Uj-jelszo-2026!"}, 422)
    api.post("/password", {"old_password": config.DEFAULT_DEMO_PASSWORD, "new_password": "Uj-jelszo-2026!"})
    api.login("dolgozo003", expected=401)
    api.login("dolgozo003", password="Uj-jelszo-2026!")


def test_network_binding_requires_custom_password():
    local = config.Settings(config.DEFAULT_DEMO_PASSWORD, "127.0.0.1", False, 8, "Europe/Budapest")
    config.check_exposure(local)
    exposed = config.Settings(config.DEFAULT_DEMO_PASSWORD, "0.0.0.0", False, 8, "Europe/Budapest")
    with pytest.raises(config.InsecureConfiguration):
        config.check_exposure(exposed)
    with pytest.raises(config.InsecureConfiguration):
        config.check_exposure(config.Settings("rovid", "0.0.0.0", False, 8, "Europe/Budapest"))
    config.check_exposure(config.Settings("Egyedi-hosszu-jelszo-42", "0.0.0.0", False, 8, "Europe/Budapest"))


def test_evaluation_visibility(api, org):
    m = next_month()
    a = api.login("dolgozo001")
    b = api.login("dolgozo002")
    api.login("vezeto")
    api.post("/evaluations", {"employee_id": a["employee_id"], "month": m, "score": 5, "note": "Bizalmas", "shared": False})
    shared = api.post("/evaluations", {"employee_id": b["employee_id"], "month": m, "score": 4, "note": "Megosztott", "shared": True})
    api.login("dolgozo001")
    mine = api.get("/evaluations")
    assert mine == []  # unshared manager evaluation is not visible, even about themselves
    api.post("/evaluations", {"employee_id": a["employee_id"], "month": m, "score": 3, "note": "Önértékelés"})
    assert [e["note"] for e in api.get("/evaluations")] == ["Önértékelés"]
    api.login("dolgozo002")
    assert [e["note"] for e in api.get("/evaluations")] == ["Megosztott"]  # never others' evaluations
    api.login("vezeto")
    api.put(f"/evaluations/{shared['id']}/share", {"shared": False})
    api.login("dolgozo002")
    assert api.get("/evaluations") == []
