"""Shift handover in a published month, employee wishes, reports and exports."""
import io
from datetime import date

from openpyxl import load_workbook

from backend.services.calendar import month_days
from tests.conftest import employee_with, next_month


def _publish_with(api, org, m, assignments):
    api.login("admin")
    ids = [api.post("/assignments", a, 201)["id"] for a in assignments]
    api.post(f"/months/{m}/approve", {"override_reason": "Teszt: részleges beosztás publikálása"})
    api.put(f"/months/{m}", {"published": True})
    return ids


def test_handover_in_published_month_requires_approval(api, org):
    m = next_month()
    giver = employee_with(org, "FEKVO")
    taker = employee_with(org, "FEKVO", exclude={giver["id"]})
    pos = org["pos"]["F/4"]["id"]
    [aid] = _publish_with(api, org, m, [{"day": f"{m}-14", "employee_id": giver["id"], "position_id": pos, "shift": "N"}])
    versions_before = len(api.get(f"/schedule/{m}/versions"))
    api.login(giver["accounts"][0]["username"])
    rid = api.post("/requests", {"kind": "offer", "day": f"{m}-14", "assignment_id": aid, "note": "Családi ok"}, 201)["id"]
    api.login(taker["accounts"][0]["username"])
    assert api.post(f"/offers/{rid}/claim")["status"] == "awaiting_approval"
    api.login("admin")
    assert next(a for a in api.get("/schedule", month=m)["assignments"] if a["id"] == aid)["employee_id"] == giver["id"]
    assert api.get("/summary", month=m)["awaiting_handovers"] == 1
    r = api.put(f"/requests/{rid}", {"status": "approved"})
    assert r["version"] == versions_before + 1
    row = next(a for a in api.get("/schedule", month=m)["assignments"] if a["id"] == aid)
    assert row["employee_id"] == taker["id"] and row["source"] == "handover"
    assert api.get("/schedule", month=m)["month"]["published"] is True  # no revert to draft needed
    assert any(a["action"] == "assignment.handover" for a in api.get("/audit"))
    assert api.get(f"/schedule/{m}/versions")[0]["kind"] == "handover"


def test_handover_validates_receiver(api, org):
    m = next_month()
    giver = employee_with(org, "SOKK")
    jaro = next(e for e in org["employees"] if e["highest_level"] == org["comp"]["JARO"]["id"])
    busy = employee_with(org, "SOKK", exclude={giver["id"]})
    pos = org["pos"]["S"]["id"]
    aid, _ = _publish_with(api, org, m, [{"day": f"{m}-14", "employee_id": giver["id"], "position_id": pos, "shift": "N"},
                                         {"day": f"{m}-13", "employee_id": busy["id"], "position_id": pos, "shift": "É"}])
    api.login(giver["accounts"][0]["username"])
    rid = api.post("/requests", {"kind": "offer", "day": f"{m}-14", "assignment_id": aid}, 201)["id"]
    api.login(jaro["accounts"][0]["username"])
    r = api.post(f"/offers/{rid}/claim", None, 409)
    assert r["violations"][0]["code"] == "competency"
    api.login(busy["accounts"][0]["username"])
    r = api.post(f"/offers/{rid}/claim", None, 409)  # night shift the day before -> rest/night-day rule
    assert {v["code"] for v in r["violations"]} & {"rest", "night_day"}
    # manager reassignment uses the same validation and also works in a published month
    api.login("vezeto")
    api.post(f"/assignments/{aid}/reassign", {"employee_id": jaro["id"]}, 409)
    ok = employee_with(org, "SOKK", exclude={giver["id"], busy["id"]})
    api.post(f"/assignments/{aid}/reassign", {"employee_id": ok["id"], "note": "Vezetői átosztás"})


def test_wishes_deadline_and_leave_requests(api, org):
    m = next_month()
    days = month_days(m)
    api.login("dolgozo")
    w = api.put(f"/wishes/{m}", {"days": [{"day": days[1].isoformat(), "kind": "leave"}, {"day": days[2].isoformat(), "kind": "leave"},
                                           {"day": days[5].isoformat(), "kind": "off"}, {"day": days[6].isoformat(), "kind": "shift", "shift_type_id": org["shift"]["N"]["id"]},
                                           {"day": days[7].isoformat(), "kind": "any"}],
                                  "preference": {"overtime": True, "max_hours": 24, "prefers_long_blocks": True}})
    assert sum(1 for d in w["days"] if d["status"]) == 3 and sum(s["marked"] for d in w["days"] for s in d["shifts"]) == 3
    # submission needs frame x 1.5 hours of marked shifts (v0.3)
    api.put(f"/wishes/{m}", {"days": [], "submit": True}, 409)
    extra = [{"day": d.isoformat(), "kind": "any"} for d in days[8:20]]
    w = api.put(f"/wishes/{m}", {"days": [{"day": days[1].isoformat(), "kind": "leave"}, {"day": days[2].isoformat(), "kind": "leave"},
                                           {"day": days[5].isoformat(), "kind": "off"}, {"day": days[6].isoformat(), "kind": "shift", "shift_type_id": org["shift"]["N"]["id"]},
                                           {"day": days[7].isoformat(), "kind": "any"}, *extra],
                                  "preference": {"overtime": True, "max_hours": 24, "prefers_long_blocks": True}, "submit": True})
    assert w["preference"]["submitted_at"] and w["hours"]["can_submit"]
    leave = [a for a in w["absences"] if a["source"] == "wish"]
    assert len(leave) == 1 and leave[0]["day"] == days[1].isoformat() and leave[0]["end_day"] == days[2].isoformat() and leave[0]["status"] == "pending"
    api.put(f"/wishes/{m}", {"days": [{"day": days[1].isoformat(), "kind": "shift"}]}, 422)  # shift wish needs a shift type
    api.put(f"/wishes/{m}", {"days": [{"day": "2020-01-01", "kind": "off"}]}, 422)
    api.login("vezeto")
    st = api.get(f"/wishes/{m}/status")
    assert st["submitted"] == 1 and st["total"] == 95
    api.put(f"/months/{m}", {"deadline": date.fromordinal(date.today().toordinal() - 1).isoformat()})
    api.login("dolgozo")
    assert api.get(f"/wishes/{m}")["open"] is False
    api.put(f"/wishes/{m}", {"days": []}, 409)
    api.login("vezeto")  # managers can still record on behalf of the employee
    me = st["employees"][0]["employee_id"]
    api.put(f"/wishes/{m}/employees/{me}", {"days": [{"day": days[3].isoformat(), "kind": "off"}]})


def test_reports_and_exports(api, org):
    m = next_month()
    e = employee_with(org, "FEKVO")
    api.login("admin")
    api.post("/assignments", {"day": f"{m}-02", "employee_id": e["id"], "position_id": org["pos"]["F/1"]["id"], "shift": "É"}, 201)
    rep = api.get(f"/reports/{m}")
    for k in ("coverage", "violations", "preferences", "hours", "overtime_total", "nights", "weekends", "competency_coverage", "generation"):
        assert k in rep
    assert rep["coverage"]["missing_person_shifts"] == 18 * 2 * len(month_days(m)) - 1
    x = api.c.get(f"/api/reports/{m}/export.xlsx")
    assert x.status_code == 200
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Beosztás", "Lefedettség", "Munkaidőkeret", "Mutatók"]
    for path in ("schedule.pdf", "report.pdf"):
        r = api.c.get(f"/api/reports/{m}/{path}")
        assert r.status_code == 200 and r.content.startswith(b"%PDF")
    api.login("dolgozo")
    assert api.c.get(f"/api/reports/{m}/export.xlsx").status_code == 403


def test_versions_and_restore(api, org):
    m = next_month()
    e = employee_with(org, "FEKVO")
    api.login("admin")
    a1 = api.post("/assignments", {"day": f"{m}-02", "employee_id": e["id"], "position_id": org["pos"]["F/1"]["id"], "shift": "N"}, 201)["id"]
    v = api.post(f"/schedule/{m}/versions", {"label": "Első"}, 201)
    api.delete(f"/assignments/{a1}")
    detail = api.get(f"/versions/{v['id']}")
    assert len(detail["diff_to_current"]["removed"]) == 1
    api.post(f"/versions/{v['id']}/restore")
    assert len(api.get("/schedule", month=m)["assignments"]) == 1
