"""The v0.1 test scenarios, ported to the v0.2 API (same intent, new data model)."""

from tests.conftest import employee_with, next_month


def test_auth_and_permissions(api, client):
    assert client.get("/api/employees").status_code == 401
    assert client.get("/").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/api/health").json()["ok"] is True
    api.login("dolgozo")
    assert api.get("/schedule", month=next_month())["assignments"] == []  # draft month is hidden from staff
    api.post("/positions", {"section_id": 1, "code": "X", "name": "Teszt", "competency_id": 1, "default_min": 1, "default_max": 1}, 403)
    assert client.post("/api/logout").status_code == 403  # CSRF header missing
    api.post("/logout")
    assert client.get("/api/session").status_code == 401


def test_schedule_constraints_and_publish(api, org):
    m = next_month()
    api.login("admin")
    e = employee_with(org, "FEKVO")
    a = {"day": f"{m}-15", "employee_id": e["id"], "position_id": org["pos"]["F/2"]["id"], "shift": "N"}
    rid = api.post("/assignments", a, 201)["id"]
    api.post("/assignments", a, 409)  # same employee, same day
    jaro_only = next(x for x in org["employees"] if x["highest_level"] == org["comp"]["JARO"]["id"] and org["comp"]["FEKVO"]["id"] not in x["competencies"])
    r = api.post("/assignments", {**a, "employee_id": jaro_only["id"]}, 409)  # missing competency
    assert r["violations"][0]["code"] == "competency"
    # incomplete month cannot be published normally
    api.put("/months/" + m, {"published": True}, 409)
    api.put("/months/" + m, {"published": True, "override_reason": "Teszt: kivételes publikálás"}, 409)  # needs prior approval
    api.post(f"/months/{m}/approve", {"override_reason": "Teszt: kivételes publikálás indoklással"})
    api.put("/months/" + m, {"published": True})
    api.delete(f"/assignments/{rid}", 409)  # published = locked
    api.login("dolgozo")
    assert api.get("/schedule", month=m)["assignments"]
    api.login("admin")
    api.put("/months/" + m, {"published": False})
    api.delete(f"/assignments/{rid}")


def test_requests_and_absence_conflict(api, org):
    m = next_month()
    api.login("dolgozo")
    me = api.session["employee_id"]
    req = api.post("/requests", {"kind": "vacation", "day": f"{m}-19", "end_day": f"{m}-20"}, 201)
    api.put(f"/requests/{req['id']}", {"status": "approved"}, 403)
    api.login("admin")
    api.put(f"/requests/{req['id']}", {"status": "approved"})
    emp = next(e for e in org["employees"] if e["id"] == me)
    pos = next(p for p in org["positions"] if p["competency_id"] in emp["competencies"])
    r = api.post("/assignments", {"day": f"{m}-19", "employee_id": me, "position_id": pos["id"], "shift": "N"}, 409)
    assert any(v["code"] == "absence" for v in r["violations"])
    api.login("dolgozo")
    assert any("Kérelem" in x["text"] for x in api.get("/notifications"))
    api.post("/notifications/read")
    assert all(x["read"] for x in api.get("/notifications"))


def test_employee_preferences_and_document(api, org):
    m = next_month()
    api.login("admin")
    i = api.post("/employees", {"name": "Teszt Új", "job": "Ápoló", "competencies": [org["comp"]["JARO"]["id"]]}, 201)["id"]
    api.put(f"/employees/{i}", {"name": "Teszt Módosított", "job": "Ápoló", "competencies": [org["comp"]["JARO"]["id"]], "active": False})
    did = api.post("/documents", {"title": "Teszt", "body": "Kitalált tartalom"}, 201)["id"]
    api.login("dolgozo")
    api.post(f"/documents/{did}/ack")
    assert next(x for x in api.get("/documents") if x["id"] == did)["acknowledged"]
    api.put("/preferences/" + m, {"overtime": True, "max_hours": 12})
    assert api.get("/preferences/" + m)["max_hours"] == 12
    other = next(e for e in org["employees"] if e["id"] != api.session["employee_id"])
    api.post("/evaluations", {"employee_id": other["id"], "month": m, "score": 3}, 403)
    api.post("/evaluations", {"employee_id": api.session["employee_id"], "month": m, "score": 4})


def test_offer_claim_in_draft_month(api, org):
    m = next_month()
    api.login("admin")
    giver = employee_with(org, "FEKVO")
    taker_user = "dolgozo"
    api.login(taker_user)
    taker_id = api.session["employee_id"]
    taker = next(e for e in org["employees"] if e["id"] == taker_id)
    pos = next(p for p in org["positions"] if p["competency_id"] in taker["competencies"] and p["competency_id"] in giver["competencies"])
    api.login("admin")
    aid = api.post("/assignments", {"day": f"{m}-23", "employee_id": giver["id"], "position_id": pos["id"], "shift": "N"}, 201)["id"]
    giver_user = next(a["username"] for a in giver["accounts"])
    api.login(giver_user)
    rid = api.post("/requests", {"kind": "offer", "day": f"{m}-23", "assignment_id": aid}, 201)["id"]
    api.login(taker_user)
    assert api.post(f"/offers/{rid}/claim")["status"] == "approved"
    api.login("admin")
    rows = api.get("/schedule", month=m)["assignments"]
    assert any(a["id"] == aid and a["employee_id"] == taker_id for a in rows)


def test_strict_dates_and_month_state(api, org):
    m = next_month()
    api.login("admin")
    e = employee_with(org, "FEKVO")
    api.post("/assignments", {"day": m.replace("-", "") + "20", "employee_id": e["id"], "position_id": org["pos"]["F/1"]["id"], "shift": "N"}, 422)
    api.get("/schedule", 422, month=m.replace("-", ""))
    api.put("/months/" + m, {"deadline": f"{m}-28"})
    assert api.get("/schedule", month=m)["month"]["deadline"] == f"{m}-28"


def test_error_handling(api, client):
    r = client.get("/api/nincs-ilyen")
    assert r.status_code == 404 and r.json()["detail"] == "A kért erőforrás nem található."
    r = client.get("/nincs-ilyen-oldal", headers={"Accept": "text/html"})
    assert r.status_code == 404 and "szabadnapos" in r.text and "text/html" in r.headers["content-type"]
    assert client.delete("/api/health").status_code == 405
    api.login("admin")
    r = client.post("/api/employees", json={"name": "X", "job": "Ápoló", "employment_pct": 500}, headers=api.csrf)
    assert r.status_code == 422
    fields = {e["field"]: e["message"] for e in r.json()["errors"]}
    assert "name" in fields and "employment_pct" in fields
    assert r.json()["detail"].startswith("Hibás adatok:")
    api.put("/requests/9999", {"status": "approved"}, 404)


def test_summary_and_ideas(api):
    m = next_month()
    api.login("admin")
    s = api.get("/summary", month=m)
    for k in ("unread", "pending_requests", "my_hours", "upcoming_deadline", "active_employees"):
        assert k in s
    assert s["active_employees"] == 95
    api.login("dolgozo")
    api.post("/requests", {"kind": "idea", "note": "ok"}, 422)
    api.post("/requests", {"kind": "idea", "note": "Közös naptár a cserékhez"}, 201)
    assert "pending_requests" not in api.get("/summary", month=m)


def test_absence_conflict_lists_days(api, org):
    m = next_month()
    api.login("dolgozo")
    me = api.session["employee_id"]
    emp = next(e for e in org["employees"] if e["id"] == me)
    pos = next(p for p in org["positions"] if p["competency_id"] in emp["competencies"])
    api.login("admin")
    api.post("/assignments", {"day": f"{m}-03", "employee_id": me, "position_id": pos["id"], "shift": "N"}, 201)
    api.login("dolgozo")
    rid = api.post("/requests", {"kind": "absence", "day": f"{m}-01", "end_day": f"{m}-07"}, 201)["id"]
    api.login("admin")
    r = api.put(f"/requests/{rid}", {"status": "approved"}, 409)
    assert f"{m}-03" in r["detail"]


def test_request_assignment_validation(api, org):
    m = next_month()
    api.login("dolgozo")
    me = api.session["employee_id"]
    api.post("/requests", {"kind": "absence", "day": f"{m}-25", "assignment_id": 99999}, 201)  # assignment ignored for absences
    emp = next(e for e in org["employees"] if e["id"] == me)
    pos = next(p for p in org["positions"] if p["competency_id"] in emp["competencies"])
    api.login("admin")
    aid = api.post("/assignments", {"day": f"{m}-12", "employee_id": me, "position_id": pos["id"], "shift": "N"}, 201)["id"]
    api.login("dolgozo")
    rid = api.post("/requests", {"kind": "offer", "day": f"{m}-12", "assignment_id": aid}, 201)["id"]
    api.post("/requests", {"kind": "offer", "day": f"{m}-12", "assignment_id": aid}, 409)
    api.login("admin")
    api.delete(f"/assignments/{aid}")
    api.login("dolgozo")
    assert next(r for r in api.get("/requests") if r["id"] == rid)["status"] == "cancelled"

