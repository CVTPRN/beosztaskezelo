"""Competency hierarchy and rule engine (manual editing path)."""
from datetime import date, timedelta

from backend.services.calendar import add_months, month_days
from backend.services.competency import CompetencyIndex
from tests.conftest import employee_with, next_month


class _C:
    def __init__(self, id, group=None, level=None, active=True):
        self.id, self.hierarchy_group, self.hierarchy_level, self.active = id, group, level, active


class _R:
    def __init__(self, cid, granted=True):
        self.competency_id, self.granted = cid, granted


def _index():
    return CompetencyIndex([_C(1, "clinical", 1), _C(2, "clinical", 2), _C(3, "clinical", 3), _C(4, "clinical", 4), _C(5), _C(6)])


def test_hierarchy_inherits_lower_levels():
    idx = _index()
    assert idx.effective([_R(3)]) == {1, 2, 3}
    assert idx.effective([_R(4), _R(6)]) == {1, 2, 3, 4, 6}
    assert idx.effective([_R(5)]) == {5}  # triage is outside the ladder


def test_individual_exception_removes_inherited_competency():
    idx = _index()
    rows = idx.normalize_selection({3, 1})  # Őrző selected, Fekvő unticked
    assert (2, False) in rows and (3, True) in rows
    assert idx.effective([_R(c, g) for c, g in rows]) == {1, 3}


def test_hierarchy_is_configurable(api, org):
    api.login("admin")
    e = next(x for x in org["employees"] if x["highest_level"] == org["comp"]["FEKVO"]["id"])
    assert org["comp"]["JARO"]["id"] in e["competencies"]
    jaro = org["comp"]["JARO"]
    # take Járó out of the ladder: Fekvő no longer implies it
    api.put(f"/competencies/{jaro['id']}", {**{k: jaro[k] for k in ("code", "name", "description", "color", "sort_order", "active")},
                                            "hierarchy_group": None, "hierarchy_level": None})
    e2 = next(x for x in api.get("/employees") if x["id"] == e["id"])
    assert jaro["id"] not in e2["competencies"]
    assert any(a["action"] == "competency.update" for a in api.get("/audit"))


def test_employee_selection_auto_fills_and_exception_persists(api, org):
    api.login("admin")
    c = org["comp"]
    eid = api.post("/employees", {"name": "Teszt Kompetencia", "job": "Ápoló", "competencies": [c["SOKK"]["id"], c["ORZO"]["id"], c["JARO"]["id"]]}, 201)["id"]
    e = next(x for x in api.get("/employees") if x["id"] == eid)
    assert set(e["competencies"]) == {c["SOKK"]["id"], c["ORZO"]["id"], c["JARO"]["id"]}  # Fekvő removed as an exception
    assert e["exceptions"] == [c["FEKVO"]["id"]]
    m = next_month()
    r = api.post("/assignments", {"day": f"{m}-10", "employee_id": eid, "position_id": org["pos"]["F/2"]["id"], "shift": "N"}, 409)
    assert r["violations"][0]["code"] == "competency"
    api.post("/assignments", {"day": f"{m}-10", "employee_id": eid, "position_id": org["pos"]["S"]["id"], "shift": "N"}, 201)


def test_shift_leader_competency_covers_all_three_positions_once(api, org):
    api.login("admin")
    m = next_month()
    leader = employee_with(org, "MV")
    for code in ("MV-J", "MV-F", "MV-O"):
        assert org["pos"][code]["competency_id"] == org["comp"]["MV"]["id"]
    api.post("/assignments", {"day": f"{m}-05", "employee_id": leader["id"], "position_id": org["pos"]["MV-J"]["id"], "shift": "N"}, 201)
    r = api.post("/assignments", {"day": f"{m}-05", "employee_id": leader["id"], "position_id": org["pos"]["MV-O"]["id"], "shift": "É"}, 409)
    assert {v["code"] for v in r["violations"]} & {"double_shift", "rest"}


def test_combined_position_min_max(api, org):
    api.login("admin")
    m = next_month()
    pos = org["pos"]["F/6+F/ül"]
    assert pos["stations"] == ["F/6", "F/ül"] and pos["default_max"] == 2
    used = set()
    for station in ("F/6", "F/ül"):
        e = employee_with(org, "FEKVO", exclude=used)
        used.add(e["id"])
        api.post("/assignments", {"day": f"{m}-08", "employee_id": e["id"], "position_id": pos["id"], "shift": "N", "station": station}, 201)
    e = employee_with(org, "FEKVO", exclude=used)
    r = api.post("/assignments", {"day": f"{m}-08", "employee_id": e["id"], "position_id": pos["id"], "shift": "N", "station": "F/6"}, 409)
    assert r["violations"][0]["code"] == "max_staff"
    r = api.post("/assignments", {"day": f"{m}-09", "employee_id": e["id"], "position_id": pos["id"], "shift": "N", "station": "F/3"}, 409)
    assert r["violations"][0]["code"] == "station"
    cov = [c for c in api.get("/schedule", month=m)["coverage"] if c["position_id"] == pos["id"] and c["day"] == f"{m}-08" and c["shift_type_id"] == org["shift"]["N"]["id"]]
    assert cov[0]["count"] == 2 and cov[0]["min"] == 1


def test_staffing_override_by_weekday_and_date(api, org):
    api.login("admin")
    m = next_month()
    days = month_days(m)
    saturday = next(d for d in days if d.weekday() == 5)
    pos = org["pos"]["S"]
    api.post("/staffing-rules", {"position_id": pos["id"], "weekday": 5, "min_staff": 3, "max_staff": 4}, 201)
    api.post("/staffing-rules", {"position_id": pos["id"], "specific_date": saturday.isoformat(), "shift_type_id": org["shift"]["É"]["id"], "min_staff": 1, "max_staff": 1}, 201)
    cov = {(c["day"], c["shift_type_id"]): c for c in api.get("/schedule", month=m)["coverage"] if c["position_id"] == pos["id"]}
    assert cov[(saturday.isoformat(), org["shift"]["N"]["id"])]["min"] == 3
    assert cov[(saturday.isoformat(), org["shift"]["É"]["id"])]["max"] == 1  # most specific rule wins
    monday = next(d for d in days if d.weekday() == 0)
    assert cov[(monday.isoformat(), org["shift"]["N"]["id"])]["min"] == 2


def test_rest_time_and_night_then_day(api, org):
    api.login("admin")
    m = next_month()
    e = employee_with(org, "SOKK")
    p = org["pos"]["S"]["id"]
    api.post("/assignments", {"day": f"{m}-10", "employee_id": e["id"], "position_id": p, "shift": "É"}, 201)
    r = api.post("/assignments", {"day": f"{m}-11", "employee_id": e["id"], "position_id": p, "shift": "N"}, 409)
    codes = {v["code"] for v in r["violations"]}
    assert "rest" in codes and "night_day" in codes
    r = api.post("/assignments", {"day": f"{m}-11", "employee_id": e["id"], "position_id": p, "shift": "É"}, 201)  # night after night is fine
    api.post("/assignments", {"day": f"{m}-13", "employee_id": e["id"], "position_id": p, "shift": "N"}, 201)  # 24h after night end


def test_consecutive_days_limit_and_month_boundary(api, org):
    api.login("admin")
    m1 = next_month()
    m2 = add_months(m1, 1)
    e = employee_with(org, "SOKK")
    p = org["pos"]["S"]["id"]
    last = month_days(m1)[-1]
    # 3 days at the end of m1, then 3 days in m2 = 6 consecutive: allowed; a 7th is not
    for k in range(3):
        api.post("/assignments", {"day": (last - timedelta(days=k)).isoformat(), "employee_id": e["id"], "position_id": p, "shift": "N"}, 201)
    first2 = date.fromisoformat(f"{m2}-01")
    for k in range(3):
        r = api.post("/assignments", {"day": (first2 + timedelta(days=k)).isoformat(), "employee_id": e["id"], "position_id": p, "shift": "N"}, 201)
    assert any(w["code"] == "consecutive_pref" for w in r["warnings"])  # soft: longer than the preferred 3
    r = api.post("/assignments", {"day": (first2 + timedelta(days=3)).isoformat(), "employee_id": e["id"], "position_id": p, "shift": "N"}, 409)
    assert r["violations"][0]["code"] == "consecutive_max"


def test_shift_crossing_month_boundary_counts_for_rest(api, org):
    api.login("admin")
    m1 = next_month()
    m2 = add_months(m1, 1)
    e = employee_with(org, "SOKK")
    p = org["pos"]["S"]["id"]
    last = month_days(m1)[-1].isoformat()
    a = api.post("/assignments", {"day": last, "employee_id": e["id"], "position_id": p, "shift": "É"}, 201)
    row = next(x for x in api.get("/schedule", month=m1)["assignments"] if x["id"] == a["id"])
    assert row["end_at"].startswith(f"{m2}-01T07:00")  # ends next month at 07:00
    r = api.post("/assignments", {"day": f"{m2}-01", "employee_id": e["id"], "position_id": p, "shift": "N"}, 409)
    assert "rest" in {v["code"] for v in r["violations"]}


def test_monthly_frame_part_time_and_overtime(api, org):
    api.login("admin")
    m = next_month()
    e = next(x for x in org["employees"] if x["employment_pct"] == 50 and x["active"])
    hours = {h["employee_id"]: h for h in api.get(f"/schedule/{m}/hours")}
    full = next(h for h in hours.values() if org["employees"][0]["employment_pct"] == 100)
    h = hours[e["id"]]
    assert h["base"] == len([d for d in month_days(m) if d.weekday() < 5]) * 4 - sum(4 for d in month_days(m) if d.weekday() < 5 and _is_holiday(api, d))
    assert full["base"] > h["base"]
    pos = next(p for p in org["positions"] if p["competency_id"] in e["competencies"] and p["default_max"] >= 2)
    n_allowed = int((h["target"] + h["allowance"]) // 12)
    day = date.fromisoformat(f"{m}-01")
    placed = 0
    while placed < n_allowed:
        api.post("/assignments", {"day": day.isoformat(), "employee_id": e["id"], "position_id": pos["id"], "shift": "N"}, 201)
        placed += 1
        day += timedelta(days=2)
    r = api.post("/assignments", {"day": day.isoformat(), "employee_id": e["id"], "position_id": pos["id"], "shift": "N"}, 409)
    assert r["violations"][0]["code"] == "hours_cap"
    # the employee offers overtime -> the same shift becomes allowed (within the offered amount)
    user = next(a["username"] for a in e["accounts"])
    api.login(user)
    api.put(f"/wishes/{m}", {"days": [], "preference": {"overtime": True, "max_hours": 12}})
    api.login("admin")
    api.post("/assignments", {"day": day.isoformat(), "employee_id": e["id"], "position_id": pos["id"], "shift": "N"}, 201)
    h2 = next(x for x in api.get(f"/schedule/{m}/hours") if x["employee_id"] == e["id"])
    assert h2["overtime"] > 0 and h2["overtime"] <= 12
    # overtime not permitted by the administrator overrides the employee's offer
    emp = next(x for x in api.get("/employees") if x["id"] == e["id"])
    api.put(f"/employees/{e['id']}", {"name": emp["name"], "job": emp["job"], "employment_pct": 50, "overtime_allowed": False, "competencies": emp["competencies"]})
    issues = api.get(f"/schedule/{m}/issues")
    assert any(v["code"] == "hours_cap" and v["employee_id"] == e["id"] for v in issues["violations"])


def _is_holiday(api, d):
    return any(h["day"] == d.isoformat() and h["kind"] == "holiday" for h in api.get("/holidays", year=d.year))


def test_absence_credit_reduces_target(api, org):
    m = next_month()
    api.login("dolgozo")
    me = api.session["employee_id"]
    workdays = [d for d in month_days(m) if d.weekday() < 5 and not _is_holiday(api, d)]
    before = api.get("/my-hours", month=m)
    rid = api.post("/requests", {"kind": "vacation", "day": workdays[0].isoformat(), "end_day": workdays[2].isoformat()}, 201)["id"]
    api.login("admin")
    api.put(f"/requests/{rid}", {"status": "approved"})
    h = next(x for x in api.get(f"/schedule/{m}/hours") if x["employee_id"] == me)
    assert h["credited"] == 24 and h["target"] == before["target"] - 24


def test_inactive_employee_cannot_be_assigned(api, org):
    api.login("admin")
    m = next_month()
    e = employee_with(org, "FEKVO")
    api.put(f"/employees/{e['id']}", {"name": e["name"], "job": e["job"], "active": False, "employment_pct": e["employment_pct"], "competencies": e["competencies"]})
    r = api.post("/assignments", {"day": f"{m}-04", "employee_id": e["id"], "position_id": org["pos"]["F/1"]["id"], "shift": "N"}, 409)
    assert r["violations"][0]["code"] == "inactive"


def test_locked_shift_cannot_be_moved_or_deleted(api, org):
    api.login("admin")
    m = next_month()
    e = employee_with(org, "FEKVO")
    aid = api.post("/assignments", {"day": f"{m}-04", "employee_id": e["id"], "position_id": org["pos"]["F/1"]["id"], "shift": "N", "locked": True}, 201)["id"]
    api.delete(f"/assignments/{aid}", 409)
    api.patch(f"/assignments/{aid}", {"day": f"{m}-06"}, 409)
    api.patch(f"/assignments/{aid}", {"locked": False})
    api.patch(f"/assignments/{aid}", {"day": f"{m}-06"})  # drag & drop move
    row = next(x for x in api.get("/schedule", month=m)["assignments"] if x["id"] == aid)
    assert row["day"] == f"{m}-06"


def test_rule_config_versioning(api):
    api.login("admin")
    v1 = api.get("/config/rules")
    assert v1["data"]["max_consecutive_days"] == 6 and v1["data"]["min_rest_hours"] == 11
    api.put("/config/rules", {"data": {**v1["data"], "preferred_consecutive_days": 9}}, 422)  # pref > max
    api.put("/config/rules", {"data": {**v1["data"], "forbid_overlap": False}}, 422)  # cannot be disabled
    r = api.put("/config/rules", {"data": {**v1["data"], "max_consecutive_days": 5}, "note": "teszt"})
    assert r["version"] == v1["version"] + 1 and "max_consecutive_days" in r["changed"]
    assert [h["version"] for h in api.get("/config/rules/history")][:2] == [r["version"], v1["version"]]
    api.login("vezeto")
    api.put("/config/rules", {"data": v1["data"]}, 403)
