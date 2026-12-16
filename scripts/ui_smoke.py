"""Browser smoke test (optional, needs `pip install playwright` + `playwright install chromium`).
Start the app on 127.0.0.1:8765 with a temporary DB, then: python scripts/ui_smoke.py
Visits every route as admin, vezeto, dolgozo; reports console errors and error pages."""
import sys
from playwright.sync_api import sync_playwright
B = "http://127.0.0.1:8765"
PW = "Helyi-demo-2026!"
ROUTES = ["attekintes", "beosztas", "beosztasom", "beosztas?honap=2027-01", "igenyeim?honap=2027-01", "muszakpiac", "kerelmek", "dashboard?honap=2027-01", "generalas?honap=2027-01",
          "igenyek?honap=2027-01", "igeny?dolgozo=5&honap=2027-01", "munkatarsak", "ertekeles", "otletek", "ertesitesek", "eljarasrend", "eszkozok",
          "osztalyok", "poziciok", "kompetenciak", "munkavallalok", "muszaktipusok", "letszam", "szabalyok", "munkaidokeretek?honap=2027-01",
          "optimalizalas", "unnepnapok?honap=2027-01", "fiokok", "naplo"]
problems = 0
with sync_playwright() as p:
    br = p.chromium.launch()
    for user in ["admin", "vezeto", "dolgozo"]:
        page = br.new_page(viewport={"width": 1440, "height": 900})
        errs = []
        page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.goto(B + "/")
        page.fill("#login-form [name=username]", user)
        page.fill("#login-form [name=password]", PW)
        page.click("#login-form button[type=submit]")
        page.wait_for_selector("#app:not([hidden])")
        for r in ROUTES:
            errs.clear()
            page.goto(f"{B}/#/{r}")
            page.wait_for_timeout(150)
            page.wait_for_function("!document.querySelector('#content [aria-busy=true]')", timeout=60000)
            title = page.text_content("#page-title")
            special = page.query_selector("#content .special h2")
            sp = special.text_content() if special else ""
            toasts = [t.text_content() for t in page.query_selector_all(".toast.error")]
            if errs or toasts or (sp and "jogosultság" not in sp):
                problems += 1
                print(f"[{user}] {r}: title={title!r} special={sp!r} errs={errs[:3]} toasts={toasts[:2]}")
            if user == "admin" and r.startswith("beosztas"):
                page.screenshot(path=f"/tmp/{user}-beosztas.png")
            if r in ("dashboard?honap=2027-01", "munkavallalok", "igenyeim?honap=2027-01", "szabalyok") :
                page.screenshot(path=f"/tmp/{user}-{r.split('?')[0]}.png", full_page=False)
        nav = [a.text_content().strip() for a in page.query_selector_all("#nav a .label")]
        print(user, "nav:", ", ".join(nav))
        page.close()
    br.close()
print("problems:", problems)
