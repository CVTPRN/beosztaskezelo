"""CP-SAT generation: full 95-person month, locked shifts, infeasible/incomplete handling, wishes, absences."""
import pytest
from sqlalchemy import update

from backend import db as dbmod
from backend.models import Employee
from backend.services.calendar import month_days
from tests.conftest import next_month


def _run(api, month, seconds, expected=202):
    return api.post(f"/generation/{month}/runs", {"time_limit_s": seconds}, expected, wait="true")


@pytest.mark.slow
def test_full_month_generation_95_employees(api, org):
    m = next_month()
    api.login("admin")
    days = month_days(m)
    # an approved absence and some wishes
    staff = api.login("dolgozo")
    marks = [{"day": d.isoformat(), "kind": "any"} for i, d in enumerate(days) if i not in (3, 4, 5, 9, 10, 11, 12)]  # 3: night before the day off
    api.put(f"/wishes/{m}", {"days": [{"day": days[4].isoformat(), "kind": "off"}, {"day": days[5].isoformat(), "kind": "shift", "shift_type_id": org["shift"]["É"]["id"]}, *marks],
                             "preference": {"overtime": False}, "submit": True})
    rid = api.post("/requests", {"kind": "vacation", "day": days[10].isoformat(), "end_day": days[12].isoformat()}, 201)["id"]
    api.login("admin")
    api.put(f"/requests/{rid}", {"status": "approved"})
    run = _run(api, m, 45)
    assert run["status"] in ("complete", "complete_optimal"), run
    assert run["summary"]["missing_person_shifts"] == 0
    detail = api.get(f"/generation/runs/{run['id']}")
    assert len(detail["proposal"]) > 1000
    applied = api.post(f"/generation/runs/{run['id']}/apply", {})
    assert applied["created"] == len(detail["proposal"])
    issues = api.get(f"/schedule/{m}/issues")
    assert issues["summary"]["hard"] == 0, issues["violations"][:5]
    rows = api.get("/schedule", month=m)["assignments"]
    mine = {a["day"] for a in rows if a["employee_id"] == staff["employee_id"]}
    assert not mine & {days[10].isoformat(), days[11].isoformat(), days[12].isoformat()}  # approved absence = hard
    assert rep_wish_ok(api, m)
    hours = api.get(f"/schedule/{m}/hours")
    assert sum(h["overtime"] for h in hours) == 0  # nobody offered overtime -> none planned
    assert all(h["planned"] <= h["target"] + h["allowance"] for h in hours)
    rep = api.get(f"/reports/{m}")
    assert rep["coverage"]["percent"] == 100.0 and rep["competency_coverage"]["percent"] == 100.0
    assert rep["generation"]["applied_run"]["duration_s"] > 0
    # approve + publish works for a complete plan
    api.post(f"/months/{m}/approve", {})
    api.put(f"/months/{m}", {"published": True})


def rep_wish_ok(api, m):
    """Marked-shift statistics are reported (share of shifts falling on a marked shift)."""
    pref = api.get(f"/reports/{m}")["preferences"]
    return pref["shift_total"] > 0 and 0 <= pref["shift_met"] <= pref["shift_total"]


def _deactivate_all_but(n_keep_ids):
    with dbmod.session_scope() as s:
        s.execute(update(Employee).where(Employee.id.not_in(n_keep_ids)).values(active=False))


def test_incomplete_generation_is_diagnosed_and_not_publishable(api, org):
    m = next_month()
    keep = [e["id"] for e in org["employees"][:25]]
    _deactivate_all_but(keep)
    api.login("admin")
    run = _run(api, m, 15)
    assert run["status"] in ("incomplete_proven", "incomplete_timeout"), run
    assert run["publishable"] is False
    detail = api.get(f"/generation/runs/{run['id']}")
    sh = detail["diagnostics"]["shortages"]
    assert sh and {"missing", "reasons", "competent_active"} <= set(sh[0])
    assert detail["diagnostics"]["feasibility"]["capacity_ok"] is False
    api.post(f"/generation/runs/{run['id']}/apply", {}, 409)  # not without explicit confirmation
    api.post(f"/generation/runs/{run['id']}/apply", {"allow_incomplete": True})
    api.post(f"/months/{m}/approve", {}, 409)  # incomplete: no normal approval
    issues = api.get(f"/schedule/{m}/issues")
    assert issues["summary"]["rule_violations"] == 0 and issues["summary"]["shortages"] > 0


def test_proven_impossible_minimum(api, org):
    """Only one active triage nurse but triage needs 2 per shift: shortage is proven unavoidable."""
    m = next_month()
    triage = org["comp"]["TRIAZS"]["id"]
    keep = [e["id"] for e in org["employees"] if triage not in e["competencies"]]
    keep.append(next(e["id"] for e in org["employees"] if triage in e["competencies"]))
    _deactivate_all_but(keep)
    api.login("admin")
    run = _run(api, m, 60)
    assert run["status"] in ("incomplete_proven", "incomplete_timeout")
    detail = api.get(f"/generation/runs/{run['id']}")
    tr = org["pos"]["TR"]["id"]
    tr_short = [s for s in detail["diagnostics"]["shortages"] if s["position_id"] == tr]
    assert len(tr_short) == len(month_days(m)) * 2  # every shift misses triage staff
    assert all(s["competent_active"] == 1 for s in tr_short)


def test_locked_shifts_survive_regeneration(api, org):
    m = next_month()
    keep = [e["id"] for e in org["employees"][:30]]
    _deactivate_all_but(keep)
    api.login("admin")
    e = next(x for x in org["employees"] if x["id"] in keep and org["comp"]["FEKVO"]["id"] in x["competencies"])
    locked = api.post("/assignments", {"day": f"{m}-07", "employee_id": e["id"], "position_id": org["pos"]["F/3"]["id"], "shift": "É", "locked": True}, 201)["id"]
    loose = api.post("/assignments", {"day": f"{m}-09", "employee_id": e["id"], "position_id": org["pos"]["F/3"]["id"], "shift": "N"}, 201)["id"]
    run = _run(api, m, 10)
    api.post(f"/generation/runs/{run['id']}/apply", {"allow_incomplete": True})
    rows = {a["id"]: a for a in api.get("/schedule", month=m)["assignments"]}
    assert locked in rows and rows[locked]["locked"] and rows[locked]["employee_id"] == e["id"] and rows[locked]["shift"] == "É"
    # unlocked manual shifts are re-planned (SQLite may reuse the freed id for a generated row)
    assert loose not in rows or rows[loose]["source"] == "generator"
    assert not [a for a in rows.values() if a["source"] == "manual" and not a["locked"]]
    versions = api.get(f"/schedule/{m}/versions")
    assert versions[0]["kind"] == "generation"


def test_generation_refused_for_published_month(api):
    m = next_month()
    api.login("admin")
    api.post(f"/months/{m}/approve", {"override_reason": "Teszt: üres hónap publikálása"})
    api.put(f"/months/{m}", {"published": True})
    _run(api, m, 5, expected=409)


def test_weights_are_configurable(api):
    api.login("admin")
    w = api.get("/config/weights")
    keys = {s["key"] for s in w["schema"]}
    assert {"shortage", "hours_under", "wish_off_violated", "night_fairness", "fill_to_max", "time_limit_s", "random_seed"} <= keys
    api.put("/config/weights", {"data": {**w["data"], "time_limit_s": 1}}, 422)
    r = api.put("/config/weights", {"data": {**w["data"], "night_fairness": 99}})
    assert r["changed"] == {"night_fairness": {"from": 40, "to": 99}}


def test_feasibility_report(api):
    m = next_month()
    api.login("vezeto")
    f = api.get(f"/generation/{m}/feasibility")
    assert f["active_employees"] == 95 and f["capacity_ok"] is True
    assert f["required_hours"] == 18 * 2 * len(month_days(m)) * 12
