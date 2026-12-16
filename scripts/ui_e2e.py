"""Browser E2E for the v0.3 features (Playwright, headless Chromium).

Needs `pip install playwright && playwright install chromium` and a running app on a FRESH temporary database:
    BEOSZTAS_DB=/tmp/e2e.sqlite3 python -m uvicorn backend.app:app --port 8765
    python scripts/ui_e2e.py            # screenshots go to $E2E_SHOTS (default: the system temp dir)
Covers: wish calendar (click/unclick, rapid clicks, UI == DB, day off + previous night blocking, auto-delete,
minimum hours, overtime options, all/clear, submit), mobile wish calendar, employee calendar (week/month,
own/full, today, details with colleagues, Google / Apple export), change highlight, mobile agenda, swap via
UI (request -> colleague accepts -> manager approves), role/route smoke test without console errors."""
import os
import sys
import tempfile
from datetime import date, timedelta

import httpx
from playwright.sync_api import sync_playwright, expect

B = "http://127.0.0.1:8765"
PW = "Helyi-demo-2026!"
SHOTS = os.environ.get("E2E_SHOTS", tempfile.gettempdir())
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f" – {detail}" if detail and not cond else ""))


class Api:
    def __init__(self, user):
        self.c = httpx.Client(base_url=B + "/api")
        r = self.c.post("/login", json={"username": user, "password": PW})
        r.raise_for_status()
        self.s = r.json()
        self.h = {"X-CSRF-Token": self.s["csrf"]}

    def get(self, p, **kw):
        r = self.c.get(p, params=kw or None); r.raise_for_status(); return r.json()

    def send(self, m, p, body=None, ok=(200, 201)):
        r = self.c.request(m, p, json=body, headers=self.h)
        assert r.status_code in ok, f"{m} {p}: {r.status_code} {r.text}"
        return r.json()


today = date.today()
cm = today.strftime("%Y-%m")
nm = (today.replace(day=1) + timedelta(days=32)).strftime("%Y-%m")

# ---------- data prep: published current month with shifts for "dolgozo" and colleagues
admin = Api("admin")
org = admin.get("/org")
emps = admin.get("/employees")
pos = {p["code"]: p for p in org["positions"]}
st = {s["code"]: s for s in org["shift_types"]}
dolg = Api("dolgozo")
me = dolg.s["employee_id"]
emp_me = next(e for e in emps if e["id"] == me)
my_pos = next(p for p in org["positions"] if p["competency_id"] in emp_me["competencies"] and p["code"][0] in "FŐJS" and p["default_max"] >= 2)
same_comp = [e for e in emps if e["active"] and e["id"] != me and my_pos["competency_id"] in e["competencies"]
             and set(emp_me["competencies"]) <= set(e["competencies"])]
col1, col2 = same_comp[0], same_comp[1]
d = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
mine_ids = []
# keep everything inside the current month (published together)
plan = [(0, me, "N"), (2, me, "É"), (5, me, "N"), (0, col1["id"], "N"), (8, col1["id"], "N"), (3, col2["id"], "N")]
for off, eid, code in plan:
    if (today + timedelta(days=off)).strftime("%Y-%m") != cm:
        continue
    r = admin.send("POST", "/assignments", {"day": d(off), "employee_id": eid, "position_id": my_pos["id"], "shift": code})
    if eid == me:
        mine_ids.append(r["id"])
admin.send("POST", f"/months/{cm}/approve", {"override_reason": "E2E teszt: részleges beosztás"})
admin.send("PUT", f"/months/{cm}", {"published": True})
print("prep: my shifts", mine_ids, "position", my_pos["code"], "colleagues", col1["name"], col2["name"])

problems = 0
with sync_playwright() as p:
    br = p.chromium.launch()

    def login(user, w=1440, hgt=900):
        page = br.new_page(viewport={"width": w, "height": hgt})
        errs = []
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(B + "/")
        page.fill("#login-form [name=username]", user)
        page.fill("#login-form [name=password]", PW)
        page.click("#login-form button[type=submit]")
        page.wait_for_selector("#app:not([hidden])")
        errs.clear()  # the pre-login GET /session 401 is expected
        page._errs = errs
        return page

    def settle(page):
        page.wait_for_timeout(150)
        page.wait_for_function("!document.querySelector('#content [aria-busy=true]')", timeout=60000)
        page.wait_for_load_state("networkidle")

    # ---------- 1. wish calendar (desktop)
    pg = login("dolgozo")
    pg.goto(f"{B}/#/igenyeim?honap={nm}"); settle(pg)
    N, E = st["N"]["id"], st["É"]["id"]
    b3 = lambda sid, day="03": pg.locator(f'button.wshift[data-day="{nm}-{day}"][data-st="{sid}"]')  # noqa: E731
    marked = lambda: pg.locator(".wm-marked").inner_text()  # noqa: E731
    b3(N).click(); settle(pg)
    check("wish: first click marks", b3(N).get_attribute("aria-pressed") == "true" and marked() == "12 ó", marked())
    b3(N).click(); settle(pg)
    check("wish: second click unmarks", b3(N).get_attribute("aria-pressed") == "false" and marked() == "0 ó", marked())
    for sid, day in [(N, "03"), (E, "03"), (N, "04"), (E, "02")]:
        b3(sid, day).click()       # fast clicks, no waiting
    settle(pg)
    check("wish: rapid clicks counted", marked() == "48 ó", marked())
    server = dolg.get(f"/wishes/{nm}")["hours"]["marked"]
    check("wish: UI counter == DB", server == 48, f"db={server}")
    pg.reload(); settle(pg)
    check("wish: persisted after reload", marked() == "48 ó" and b3(E).get_attribute("aria-pressed") == "true")
    pg.click('label.pal:has(input[value=off])')
    pg.locator(f'.wcal-day[data-day="{nm}-03"] button.wday-hit').click(); settle(pg)
    pg.click('label.pal:has(input[value=shift])'); settle(pg)
    blocked_prev_night = b3(E, "02")
    check("wish: day off removes same-day + previous night", marked() == "12 ó", marked())
    check("wish: blocked shifts disabled with reason", b3(N).is_disabled() and "Tiltott" in (b3(N).get_attribute("title") or "")
          and blocked_prev_night.is_disabled() and "átnyúlik" in (blocked_prev_night.get_attribute("title") or ""))
    check("wish: auto-delete toast shown", pg.locator(".toast", has_text="automatikusan törölve").count() >= 1)
    check("wish: submit disabled below minimum", pg.locator("[data-action=wish-submit]").is_disabled())
    opts = pg.locator("select[name=max_hours] option").all_inner_texts()
    check("wish: overtime options multiples of 12", opts and all(int(o.split()[0]) % 12 == 0 for o in opts), str(opts))
    check("wish: no preferred position field", pg.locator("[name=preferred_position_id]").count() == 0)
    pg.click("[data-action=wish-bulk][data-op=all]"); settle(pg)
    check("wish: 'all shifts' meets minimum", pg.locator(".wish-meter.ok").count() == 1 and not pg.locator("[data-action=wish-submit]").is_disabled())
    pg.click("[data-action=wish-submit]"); settle(pg)
    check("wish: submitted", dolg.get(f"/wishes/{nm}")["preference"]["submitted_at"] is not None)
    pg.screenshot(path=f"{SHOTS}/wish-desktop.png", full_page=True)
    pg.click("[data-action=wish-bulk][data-op=clear]")
    pg.click("#confirm-ok"); settle(pg)
    check("wish: clear all", marked() == "0 ó" and dolg.get(f"/wishes/{nm}")["hours"]["marked"] == 0)
    check("wish: no console errors", not pg._errs, str(pg._errs[:3]))
    pg.close()

    # ---------- 2. wish calendar (mobile)
    pg = login("dolgozo", 390, 844)
    pg.goto(f"{B}/#/igenyeim?honap={nm}"); settle(pg)
    b = pg.locator(f'button.wshift[data-day="{nm}-10"][data-st="{N}"]')
    b.click(); settle(pg)
    ok1 = b.get_attribute("aria-pressed") == "true"
    b.click(); settle(pg)
    check("mobile wish: tap marks then unmarks", ok1 and b.get_attribute("aria-pressed") == "false")
    ov = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    check("mobile wish: no horizontal overflow", ov <= 1, f"overflow={ov}")
    pg.screenshot(path=f"{SHOTS}/wish-mobile.png", full_page=True)
    pg.close()

    # ---------- 3. employee calendar (desktop)
    pg = login("dolgozo")
    pg.goto(f"{B}/#/beosztas"); settle(pg)
    check("calendar: default weekly own view", pg.locator(".eweek").count() == 1 and pg.locator("[data-calscope=mine].active").count() == 1)
    check("calendar: today highlighted", pg.locator(".eday.today").count() == 1)
    check("calendar: own shift card today", pg.locator(".eday.today .ecard").count() >= 1)
    pg.locator(".eday.today .ecard").first.click()
    pg.wait_for_selector("#modal[open] .colleagues")
    txt = pg.inner_text("#modal")
    check("details: time, place, job, colleague", all(x in txt for x in ["Időpont", "Helyszín", "Munkakör", col1["name"]]), txt[:300])
    g = pg.locator('#modal a:has-text("Google Naptár")').get_attribute("href")
    check("details: Google Calendar link", g.startswith("https://calendar.google.com/calendar/render?") and "ctz=Europe%2FBudapest" in g and "location=" in g, g)
    ics = pg.locator('#modal a:has-text("Apple Naptár")').get_attribute("href")
    r = pg.request.get(B + ics)
    check("details: Apple .ics download", r.status == 200 and "BEGIN:VEVENT" in r.text() and "LOCATION:" in r.text())
    pg.click("#modal [data-action=close-modal]")
    pg.click("[data-calscope=all]"); settle(pg)
    check("calendar: full schedule shows colleagues", pg.locator(".eperson", has_text=col1["name"]).count() >= 1)
    pg.click("[data-calview=month]"); settle(pg)
    check("calendar: month view", pg.locator(".emonth .emcell").count() >= 28 and pg.locator(".emcell.today").count() == 1)
    pg.screenshot(path=f"{SHOTS}/calendar-month-all.png", full_page=True)
    pg.click("[data-calscope=mine]"); pg.click("[data-calview=week]"); settle(pg)
    pg.screenshot(path=f"{SHOTS}/calendar-week-mine.png", full_page=True)
    check("calendar: no console errors", not pg._errs, str(pg._errs[:3]))
    pg.close()

    # ---------- 4. changed since last visit: manager reassigns col2's shift to dolgozo
    vez = Api("vezeto")
    col2_shift = next((a for a in vez.get("/schedule", month=cm)["assignments"] if a["employee_id"] == col2["id"]), None)
    if col2_shift:
        vez.send("POST", f"/assignments/{col2_shift['id']}/reassign", {"employee_id": me, "note": "E2E átosztás"}, ok=(200, 409))
        pg = login("dolgozo")
        pg.goto(f"{B}/#/beosztas"); settle(pg)
        pg.click("[data-calview=month]"); settle(pg)
        moved = vez.get("/schedule", month=cm)["assignments"]
        moved_ok = any(a["id"] == col2_shift["id"] and a["employee_id"] == me for a in moved)
        check("changed: reassigned shift highlighted", not moved_ok or pg.locator(".ecard.changed").count() >= 1,
              f"moved={moved_ok}")
        pg.close()

    # ---------- 5. mobile calendar: chronological cards
    pg = login("dolgozo", 390, 844)
    pg.goto(f"{B}/#/beosztas"); settle(pg)
    check("mobile calendar: agenda visible, grid hidden", pg.locator(".eagenda").is_visible() and not pg.locator(".ecal-grid").is_visible())
    days = pg.locator(".aday-head").all_inner_texts()
    check("mobile calendar: cards present", pg.locator(".eagenda .ecard").count() >= 1, str(days))
    ov = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
    check("mobile calendar: no horizontal overflow", ov <= 1, f"overflow={ov}")
    pg.screenshot(path=f"{SHOTS}/calendar-mobile.png", full_page=True)
    pg.locator(".eagenda .ecard").first.click()
    pg.wait_for_selector("#modal[open]")
    pg.screenshot(path=f"{SHOTS}/detail-mobile.png")
    pg.click("#modal [data-action=close-modal]")
    pg.close()

    # ---------- 6. swap via UI: dolgozo -> col1 accepts -> vezeto approves
    future_mine = [a for a in dolg.get("/my-assignments", month=cm) if a["day"] > today.isoformat()]
    if future_mine:
        target_day = future_mine[0]["day"]
        pg = login("dolgozo")
        pg.goto(f"{B}/#/beosztas"); settle(pg)
        pg.click("[data-calview=month]"); settle(pg)
        pg.locator(f'.ecal-grid .ecard[data-id="{future_mine[0]["id"]}"]').click()
        pg.wait_for_selector("#modal[open]")
        if pg.locator("#modal [data-action=swap-start]").count():
            pg.click("#modal [data-action=swap-start]")
            pg.wait_for_selector("#modal[open] select[name=target_assignment_id]")
            n_opts = pg.locator("select[name=target_assignment_id] option").count()
            pg.click("#modal button[type=submit]"); settle(pg)
            reqs = [r for r in dolg.get("/requests") if r["kind"] == "swap"]
            check("swap: request created from calendar", reqs and reqs[0]["status"] == "pending", f"options={n_opts}")
            pg.close()
            target_emp = reqs[0]["target_employee"]
            target_user = next(e for e in emps if e["id"] == target_emp)["accounts"][0]["username"]
            pg = login(target_user)
            pg.goto(f"{B}/#/kerelmek"); settle(pg)
            pg.click("[data-action=swap-accept]"); settle(pg)
            pg.close()
            pg = login("vezeto")
            pg.goto(f"{B}/#/kerelmek"); settle(pg)
            pg.locator("tr", has_text="Műszakcsere").locator("[data-action=decide][data-status=approved]").first.click(); settle(pg)
            final = next(r for r in vez.get("/requests") if r["id"] == reqs[0]["id"])
            check("swap: accepted by colleague and approved by manager", final["status"] == "approved", final["status"])
            check("swap: no console errors", not pg._errs, str(pg._errs[:3]))
            pg.close()
        else:
            check("swap: button available", False, "no swap button")

    # ---------- 7. overview export buttons + role routes smoke
    for user in ["admin", "vezeto", "dolgozo"]:
        pg = login(user)
        for route in ["attekintes", "beosztas", f"beosztas?honap={nm}", "beosztasom", f"igenyeim?honap={nm}", "kerelmek", f"igenyek?honap={nm}",
                      f"igeny?dolgozo=5&honap={nm}", "szabalyok", "optimalizalas", f"generalas?honap={nm}", f"dashboard?honap={cm}"]:
            pg._errs.clear()
            pg.goto(f"{B}/#/{route}"); settle(pg)
            sp = pg.query_selector("#content .special h2")
            sp = sp.text_content() if sp else ""
            if pg._errs or (sp and "jogosultság" not in sp):
                problems += 1
                print(f"  [{user}] {route}: special={sp!r} errs={pg._errs[:2]}")
        if user == "dolgozo":
            pg.goto(f"{B}/#/attekintes"); settle(pg)
            check("overview: Google/Apple export per upcoming shift", pg.locator(".shift-list .export-links a").count() >= 2)
            pg.screenshot(path=f"{SHOTS}/overview-dolgozo.png", full_page=True)
        if user == "vezeto":
            pg.goto(f"{B}/#/beosztas?honap={cm}"); settle(pg)
            check("manager: editor kept on Beosztás", pg.locator("#grid").count() == 1)
            pg.goto(f"{B}/#/beosztasom"); settle(pg)
            check("manager: own calendar on Saját beosztásom", pg.locator(".eweek").count() == 1)
        if user == "admin":
            pg.goto(f"{B}/#/szabalyok"); settle(pg)
            check("admin: multiplier editable", pg.locator("input[name=wish_hours_multiplier]").is_enabled())
        pg.close()
    check("route smoke: no console errors / error pages", problems == 0, f"problems={problems}")
    br.close()

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
