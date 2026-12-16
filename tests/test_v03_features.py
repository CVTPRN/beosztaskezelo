"""v0.3: multi-shift wish calendar (sync, blocking, purge, hour minimum, overtime), employee calendar,
shift details and visibility, ICS export, change tracking and the two-sided shift swap."""
from datetime import date, datetime, timedelta

from backend.services.calendar import add_months, month_days
from tests.conftest import employee_with, next_month


def _publish_with(api, m, assignments):
    api.login("admin")
    ids = [api.post("/assignments", a, 201)["id"] for a in assignments]
    api.post(f"/months/{m}/approve", {"override_reason": "Teszt: részleges beosztás publikálása"})
    api.put(f"/months/{m}", {"published": True})
    return ids


def _shift(state, day, sid):
    d = next(x for x in state["days"] if x["date"] == day)
    return next(s for s in d["shifts"] if s["shift_type_id"] == sid)


def _marked(state):
    return sum(s["marked"] for d in state["days"] for s in d["shifts"])


# ---------------------------------------------------------------- wishes
def test_mark_unmark_is_idempotent_and_counter_follows_db(api, org):
    m, N, E = next_month(), org["shift"]["N"]["id"], org["shift"]["É"]["id"]
    d3, d4 = f"{m}-03", f"{m}-04"
    api.login("dolgozo")
    s = api.post(f"/wishes/{m}/shift", {"day": d3, "shift_type_id": N, "marked": True})
    assert _shift(s, d3, N)["marked"] and s["hours"]["marked"] == 12
    s = api.post(f"/wishes/{m}/shift", {"day": d3, "shift_type_id": N, "marked": True})   # double click / retry: no duplicate
    assert s["hours"]["marked"] == 12
    s = api.post(f"/wishes/{m}/shift", {"day": d3, "shift_type_id": N, "marked": False})  # second click removes
    assert not _shift(s, d3, N)["marked"] and s["hours"]["marked"] == 0
    # conflicting marks are allowed: day + night on the same day and a day shift right after a night
    for day, sid in [(d3, N), (d3, E), (d4, N), (d4, E)]:
        s = api.post(f"/wishes/{m}/shift", {"day": day, "shift_type_id": sid, "marked": True})
    assert s["hours"]["marked"] == 48 and _marked(s) == 4
    assert api.get(f"/wishes/{m}")["hours"] == s["hours"]           # what the server stored == what the UI shows
    assert s["hours"]["missing"] == round(s["hours"]["required"] - 48, 1)
    api.post(f"/wishes/{m}/shift", {"day": "2020-01-01", "shift_type_id": N, "marked": True}, 422)
    api.post(f"/wishes/{m}/shift", {"day": d3, "shift_type_id": 9999, "marked": True}, 422)


def test_day_off_blocks_same_day_and_previous_night_and_purges(api, org):
    m, N, E = next_month(), org["shift"]["N"]["id"], org["shift"]["É"]["id"]
    d9, d10, d11 = f"{m}-09", f"{m}-10", f"{m}-11"
    api.login("dolgozo")
    for day, sid in [(d9, N), (d9, E), (d10, N), (d10, E), (d11, N)]:
        s = api.post(f"/wishes/{m}/shift", {"day": day, "shift_type_id": sid, "marked": True})
    assert s["hours"]["marked"] == 60
    s = api.put(f"/wishes/{m}/day", {"day": d10, "kind": "off"})
    # removed: both shifts of the 10th and the night of the 9th that ends on the 10th
    assert s["removed"] == 3 and s["hours"]["marked"] == 24
    assert _shift(s, d9, N)["marked"] and _shift(s, d11, N)["marked"]
    assert "átnyúlik" in _shift(s, d9, E)["forbidden"] and _shift(s, d9, N)["forbidden"] is None
    assert _shift(s, d10, N)["forbidden"] and _shift(s, d10, E)["forbidden"]
    assert api.post(f"/wishes/{m}/shift", {"day": d9, "shift_type_id": E, "marked": True}, 409)["detail"]
    api.post(f"/wishes/{m}/shift", {"day": d10, "shift_type_id": N, "marked": True}, 409)
    s = api.put(f"/wishes/{m}/day", {"day": d10, "kind": None})
    assert _shift(s, d9, E)["forbidden"] is None
    api.post(f"/wishes/{m}/shift", {"day": d9, "shift_type_id": E, "marked": True})
    # "all shifts" skips blocked ones; "leave" blocks the same way and creates a pending vacation request
    s = api.put(f"/wishes/{m}/day", {"day": d11, "kind": "leave"})
    assert any(a["source"] == "wish" and a["day"] == d11 for a in s["absences"])
    s = api.post(f"/wishes/{m}/bulk", {"action": "all"})
    days = len(month_days(m))
    assert _marked(s) == 2 * days - 3     # 11th (2 shifts) + night of the 10th blocked
    s = api.post(f"/wishes/{m}/bulk", {"action": "clear"})
    assert _marked(s) == 0 and s["hours"]["marked"] == 0
    assert next(d for d in s["days"] if d["date"] == d11)["status"] == "leave"   # day statuses survive "clear"


def test_absence_requests_block_and_purge(api, org):
    m, N, E = next_month(), org["shift"]["N"]["id"], org["shift"]["É"]["id"]
    api.login("dolgozo")
    api.post(f"/wishes/{m}/shift", {"day": f"{m}-14", "shift_type_id": E, "marked": True})
    api.post(f"/wishes/{m}/shift", {"day": f"{m}-15", "shift_type_id": N, "marked": True})
    rid = api.post("/requests", {"kind": "vacation", "day": f"{m}-15"}, 201)["id"]
    s = api.get(f"/wishes/{m}")
    assert _marked(s) == 0 and "függő" in _shift(s, f"{m}-15", N)["forbidden"]
    api.login("vezeto")
    api.put(f"/requests/{rid}", {"status": "approved"})
    api.login("dolgozo")
    s = api.get(f"/wishes/{m}")
    assert "jóváhagyott" in _shift(s, f"{m}-15", N)["forbidden"]


def test_month_boundary_night_shift_is_blocked_by_next_months_day_off(api, org):
    m = next_month()
    m2, E = add_months(m, 1), org["shift"]["É"]["id"]
    last = month_days(m)[-1].isoformat()
    api.login("dolgozo")
    api.post(f"/wishes/{m}/shift", {"day": last, "shift_type_id": E, "marked": True})
    s = api.put(f"/wishes/{m2}/day", {"day": f"{m2}-01", "kind": "off"})
    assert s["removed"] == 1
    s = api.get(f"/wishes/{m}")
    assert _marked(s) == 0 and "átnyúlik" in _shift(s, last, E)["forbidden"]


def test_hour_minimum_multiplier_and_submission(api, org):
    m = next_month()
    api.login("admin")
    cfg = api.get("/config/rules")
    assert cfg["data"]["wish_hours_multiplier"] == 1.5
    api.put("/config/rules", {"data": {**cfg["data"], "wish_hours_multiplier": 0.5}}, 422)
    api.put("/config/rules", {"data": {**cfg["data"], "wish_hours_multiplier": 1.25}})
    api.login("dolgozo")
    s = api.get(f"/wishes/{m}")
    h = s["hours"]
    assert h["multiplier"] == 1.25 and h["required"] == round(h["target"] * 1.25, 1) and not h["can_submit"]
    assert "nem véglegesíthetők" in api.post(f"/wishes/{m}/submit", {}, 409)["detail"]
    s = api.post(f"/wishes/{m}/bulk", {"action": "all"})
    assert s["hours"]["can_submit"] and s["hours"]["missing"] == 0
    s = api.post(f"/wishes/{m}/submit", {"preference": {"overtime": True, "max_hours": 24}})
    assert s["preference"]["submitted_at"] and s["preference"]["max_hours"] == 24
    s = api.post(f"/wishes/{m}/bulk", {"action": "clear"})   # falling below the minimum withdraws the submission
    assert s["unsubmitted"] and s["preference"]["submitted_at"] is None


def test_overtime_only_multiples_of_12_and_no_preferred_position(api, org):
    m = next_month()
    api.login("dolgozo")
    for bad in (10, 13, 60):
        api.put(f"/wishes/{m}/preference", {"overtime": True, "max_hours": bad}, 422)
    api.put(f"/wishes/{m}/preference", {"overtime": True, "max_hours": -12}, 422)
    for ok in (0, 12, 36, 48):
        assert api.put(f"/wishes/{m}/preference", {"overtime": True, "max_hours": ok})["preference"]["max_hours"] == ok
    api.put(f"/preferences/{m}", {"overtime": True, "max_hours": 13}, 422)
    api.put(f"/preferences/{m}", {"overtime": True, "max_hours": 24})
    pref = api.get(f"/wishes/{m}")["preference"]
    assert "preferred_position_id" not in pref
    api.login("admin")
    assert "preferred_position" not in api.get("/config/weights")["data"]


def test_wish_permissions(api, org):
    m, N = next_month(), org["shift"]["N"]["id"]
    other = employee_with(org, "SOKK")
    api.login("dolgozo")
    api.get(f"/wishes/{m}/employees/{other['id']}", 403)
    api.post(f"/wishes/{m}/employees/{other['id']}/shift", {"day": f"{m}-02", "shift_type_id": N, "marked": True}, 403)
    api.login("vezeto")
    api.put(f"/months/{m}", {"deadline": (date.today() - timedelta(days=1)).isoformat()})
    api.login("dolgozo")
    api.post(f"/wishes/{m}/shift", {"day": f"{m}-02", "shift_type_id": N, "marked": True}, 409)   # deadline passed
    api.login("vezeto")   # manager may still record on behalf of the employee
    s = api.post(f"/wishes/{m}/employees/{other['id']}/shift", {"day": f"{m}-02", "shift_type_id": N, "marked": True})
    assert s["hours"]["marked"] == 12
    st = api.get(f"/wishes/{m}/status")
    row = next(e for e in st["employees"] if e["employee_id"] == other["id"])
    assert row["hours"]["marked"] == 12 and row["counts"]["shift"] == 1


# ---------------------------------------------------------------- employee calendar, details, export
def test_calendar_visibility_details_and_colleagues(api, org):
    m = next_month()
    a_emp = employee_with(org, "FEKVO")
    b_emp = employee_with(org, "FEKVO", exclude={a_emp["id"]})
    pos = org["pos"]["F/4"]["id"]
    api.login("admin")
    aid = api.post("/assignments", {"day": f"{m}-14", "employee_id": a_emp["id"], "position_id": pos, "shift": "N"}, 201)["id"]
    bid = api.post("/assignments", {"day": f"{m}-14", "employee_id": b_emp["id"], "position_id": org["pos"]["F/1"]["id"], "shift": "N"}, 201)["id"]
    rng = {"start": f"{m}-01", "end": f"{m}-28"}
    api.login(a_emp["accounts"][0]["username"])
    mine = api.get("/calendar", scope="mine", **rng)
    assert [x["id"] for x in mine["assignments"]] == [aid] and mine["assignments"][0]["published"] is False
    full = api.get("/calendar", scope="all", **rng)
    assert [x["id"] for x in full["assignments"]] == [aid] and m in full["hidden_months"]   # draft: colleagues hidden
    api.get(f"/assignments/{bid}/details", 403)
    d = api.get(f"/assignments/{aid}/details")
    assert d["colleagues_visible"] is False and d["colleagues"] == [] and d["can_swap"] is False and d["place"]["section"]
    api.get("/calendar", 422, scope="all", start=f"{m}-01", end=f"{add_months(m, 3)}-01")
    api.login("vezeto")
    assert {x["id"] for x in api.get("/calendar", scope="all", **rng)["assignments"]} >= {aid, bid}
    _publish_with(api, m, [])
    api.login(a_emp["accounts"][0]["username"])
    assert {x["id"] for x in api.get("/calendar", scope="all", **rng)["assignments"]} >= {aid, bid}
    d = api.get(f"/assignments/{aid}/details")
    assert d["colleagues_visible"] and any(c["employee_id"] == b_emp["id"] and c["same_section"] for c in d["colleagues"])
    assert d["location"].startswith(org["pos"]["F/4"]["name"]) and d["can_export"]
    assert api.get(f"/assignments/{bid}/details")["mine"] is False


def test_midnight_shift_in_calendar_and_ics(api, org):
    m = next_month()
    emp = employee_with(org, "FEKVO")
    last = month_days(m)[-1]
    pos = org["pos"]["F/4"]["id"]
    api.login("admin")
    draft_next = api.post("/assignments", {"day": f"{add_months(m, 1)}-05", "employee_id": emp["id"], "position_id": pos, "shift": "N"}, 201)["id"]
    [aid, did] = _publish_with(api, m, [{"day": last.isoformat(), "employee_id": emp["id"], "position_id": pos, "shift": "É"},
                                        {"day": f"{m}-10", "employee_id": emp["id"], "position_id": pos, "shift": "N"}])
    api.login(emp["accounts"][0]["username"])
    cal = api.get("/calendar", scope="mine", start=last.isoformat(), end=(last + timedelta(days=6)).isoformat())
    night = next(x for x in cal["assignments"] if x["id"] == aid)
    nxt = last + timedelta(days=1)
    assert night["start_at"] == f"{last.isoformat()}T19:00:00" and night["end_at"] == f"{nxt.isoformat()}T07:00:00"
    ics = api.get("/my-assignments.ics", id=aid)
    text = ics.text
    assert ics.headers["content-type"].startswith("text/calendar")
    assert f"DTSTART;TZID=Europe/Budapest:{last:%Y%m%d}T190000" in text and f"DTEND;TZID=Europe/Budapest:{nxt:%Y%m%d}T070000" in text
    assert "BEGIN:VTIMEZONE" in text and "LOCATION:" in text and text.count("BEGIN:VEVENT") == 1 and "\r\n" in text
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    allics = api.get("/my-assignments.ics", start=f"{m}-01").text
    assert allics.count("BEGIN:VEVENT") == 2      # the draft shift of the following month is not exported
    api.get("/my-assignments.ics", 409, id=draft_next)
    api.login("dolgozo")
    if api.session["employee_id"] != emp["id"]:
        api.get("/my-assignments.ics", 403, id=aid)


def test_changed_since_last_visit(api, org):
    m = next_month()
    giver = employee_with(org, "FEKVO")
    taker = employee_with(org, "FEKVO", exclude={giver["id"]})
    pos = org["pos"]["F/4"]["id"]
    [aid, other] = _publish_with(api, m, [{"day": f"{m}-14", "employee_id": giver["id"], "position_id": pos, "shift": "N"},
                                          {"day": f"{m}-16", "employee_id": taker["id"], "position_id": pos, "shift": "N"}])
    api.login(taker["accounts"][0]["username"])
    first = api.post("/calendar/seen")
    assert first["previous"] is None
    api.login("vezeto")
    api.post(f"/assignments/{aid}/reassign", {"employee_id": taker["id"], "note": "Átosztás"})
    api.login(taker["accounts"][0]["username"])
    cal = api.get("/calendar", scope="mine", start=f"{m}-01", end=f"{m}-28")
    pub = datetime.fromisoformat(cal["months"][m]["published_at"])
    seen = datetime.fromisoformat(api.post("/calendar/seen")["previous"])
    changed = {x["id"] for x in cal["assignments"] if datetime.fromisoformat(x["updated_at"]) > max(seen, pub)}
    unchanged = next(x for x in cal["assignments"] if x["id"] == other)
    assert aid in changed and datetime.fromisoformat(unchanged["updated_at"]) <= pub


# ---------------------------------------------------------------- swap
def test_two_sided_swap_with_acceptance_and_manager_approval(api, org):
    m = next_month()
    a_emp = employee_with(org, "FEKVO")
    b_emp = employee_with(org, "FEKVO", exclude={a_emp["id"]})
    pos = org["pos"]["F/4"]["id"]
    [aid, bid] = _publish_with(api, m, [{"day": f"{m}-14", "employee_id": a_emp["id"], "position_id": pos, "shift": "N"},
                                        {"day": f"{m}-20", "employee_id": b_emp["id"], "position_id": pos, "shift": "N"}])
    versions_before = len(api.get(f"/schedule/{m}/versions"))
    A, B = a_emp["accounts"][0]["username"], b_emp["accounts"][0]["username"]
    api.login(A)
    cands = api.get(f"/assignments/{aid}/swap-candidates")
    assert any(c["id"] == bid for c in cands["candidates"])
    api.get(f"/assignments/{bid}/swap-candidates", 403)
    api.post("/requests", {"kind": "swap", "day": f"{m}-14", "assignment_id": aid}, 422)   # target shift required
    rid = api.post("/requests", {"kind": "swap", "day": f"{m}-14", "assignment_id": aid, "target_assignment_id": bid, "note": "Csere"}, 201)["id"]
    api.post("/requests", {"kind": "offer", "day": f"{m}-14", "assignment_id": aid}, 409)  # already in a swap
    api.post(f"/swaps/{rid}/accept", None, 409)       # only the colleague can accept
    api.login("vezeto")
    api.put(f"/requests/{rid}", {"status": "approved"}, 409)   # not accepted yet
    api.login(B)
    assert api.get("/summary", month=m)["swap_invites"] == 1
    req = next(r for r in api.get("/requests") if r["id"] == rid)
    assert req["target_shift"]["day"] == f"{m}-20"
    api.put(f"/requests/{rid}", {"status": "approved"}, 403)
    assert api.post(f"/swaps/{rid}/accept")["status"] == "awaiting_approval"
    api.login("vezeto")
    r = api.put(f"/requests/{rid}", {"status": "approved"})
    assert r["version"] == versions_before + 1
    rows = {x["id"]: x for x in api.get("/schedule", month=m)["assignments"]}
    assert rows[aid]["employee_id"] == b_emp["id"] and rows[bid]["employee_id"] == a_emp["id"] and rows[aid]["source"] == "swap"
    assert api.get(f"/schedule/{m}/versions")[0]["kind"] == "swap"
    api.login("admin")
    assert any(x["action"] == "assignment.swap" for x in api.get("/audit"))


def test_swap_validation_and_decline(api, org):
    m = next_month()
    a_emp = employee_with(org, "SOKK")
    jaro = next(e for e in org["employees"] if e["highest_level"] == org["comp"]["JARO"]["id"] and e["active"])
    b_emp = employee_with(org, "SOKK", exclude={a_emp["id"]})
    s_pos, j_pos = org["pos"]["S"]["id"], org["pos"]["J/1"]["id"]
    c_emp = employee_with(org, "SOKK", exclude={a_emp["id"], b_emp["id"]})
    [aid, jid, bid, bnight, cid] = _publish_with(api, m, [
        {"day": f"{m}-14", "employee_id": a_emp["id"], "position_id": s_pos, "shift": "N"},
        {"day": f"{m}-18", "employee_id": jaro["id"], "position_id": j_pos, "shift": "N"},
        {"day": f"{m}-22", "employee_id": b_emp["id"], "position_id": s_pos, "shift": "N"},
        {"day": f"{m}-13", "employee_id": b_emp["id"], "position_id": s_pos, "shift": "É"},
        {"day": f"{m}-24", "employee_id": c_emp["id"], "position_id": s_pos, "shift": "N"}])
    api.login(a_emp["accounts"][0]["username"])
    cands = {c["id"] for c in api.get(f"/assignments/{aid}/swap-candidates")["candidates"]}
    assert jid not in cands            # the Járó colleague cannot work at the Sokktalanító position
    r = api.post("/requests", {"kind": "swap", "day": f"{m}-14", "assignment_id": aid, "target_assignment_id": jid}, 409)
    assert r["violations"][0]["code"] == "competency"
    # B worked the night of the 13th: taking A's day shift on the 14th breaks the rest / night->day rule
    r = api.post("/requests", {"kind": "swap", "day": f"{m}-14", "assignment_id": aid, "target_assignment_id": bid}, 409)
    assert {v["code"] for v in r["violations"]} & {"rest", "night_day"}
    # a valid partner who declines
    api.login(a_emp["accounts"][0]["username"])
    assert cid in {c["id"] for c in api.get(f"/assignments/{aid}/swap-candidates")["candidates"]}
    rid = api.post("/requests", {"kind": "swap", "day": f"{m}-14", "assignment_id": aid, "target_assignment_id": cid}, 201)["id"]
    api.login(c_emp["accounts"][0]["username"])
    assert api.post(f"/swaps/{rid}/decline")["status"] == "rejected"
    api.post(f"/swaps/{rid}/accept", None, 409)
    rows = {x["id"]: x for x in api.get("/schedule", month=m)["assignments"]}
    assert rows[aid]["employee_id"] == a_emp["id"] and rows[cid]["employee_id"] == c_emp["id"]
