// Route table, actions and special pages (404, 403, errors). The screens live in ./views/*.js.
"use strict";
import { h, btn } from "./ui.js";
import { createSchedule } from "./views/schedule.js";
import { createGeneration } from "./views/generation.js";
import { createWishes } from "./views/wishes.js";
import { createRequests } from "./views/requests.js";
import { createReports } from "./views/reports.js";
import { createAdmin } from "./views/admin.js";
import { createMisc } from "./views/misc.js";
import { createMyCalendar } from "./views/mycalendar.js";

export function createViews(ctx) {
  const pages = {
    notFound: () => h`<div class="special">
      <div class="special-art" aria-hidden="true"><span class="big-code">4<span class="spin">🩺</span>4</span></div>
      <h2>Ez az oldal ma szabadnapos.</h2>
      <p>Kerestük a beosztásban és a kérelmek között is, de nincs itt. Lehet, hogy elírtad a címet.</p>
      <div class="actions center">${btn("Vissza az áttekintésre", { tone: "primary", action: "go", data: { page: "attekintes" } })}${btn("Vissza", { action: "back" })}</div></div>`,
    forbidden: () => h`<div class="special">
      <div class="special-art" aria-hidden="true"><span class="big-code">4<span>🔒</span>3</span></div>
      <h2>Ehhez nincs jogosultságod.</h2>
      <p>Ez a terület vezetői vagy adminisztrátori szerepkörhöz, illetve munkavállalói fiókhoz kötött. A jogosultságot a szerver is ellenőrzi.</p>
      <div class="actions center">${btn("Vissza az áttekintésre", { tone: "primary", action: "go", data: { page: "attekintes" } })}</div></div>`,
    error: (err) => {
      const offline = err.status === 0, server = err.status >= 500;
      const [art, title, text] = offline
        ? ["📡", "Megszakadt a kapcsolat a szerverrel.", "Ellenőrizd a hálózatot, vagy hogy fut-e az alkalmazás, majd próbáld újra."]
        : err.status === 404 ? ["🔎", "A keresett elem nem található.", err.message]
        : err.status === 403 ? ["🔒", "Ehhez nincs jogosultságod.", err.message]
        : server ? ["🧯", "Szerverhiba történt.", err.message]
        : ["⚠️", "Nem sikerült betölteni az oldalt.", err.message];
      return h`<div class="special">
        <div class="special-art" aria-hidden="true"><span class="big-ico">${art}</span></div>
        <h2>${title}</h2><p>${text}</p>
        ${err.status ? h`<p class="muted small">Hibakód: ${err.status}${err.errorId ? " · azonosító: " + err.errorId : ""}</p>` : ""}
        <div class="actions center">${btn("Újrapróbálás", { tone: "primary", action: "retry", ico: "↻" })}${btn("Áttekintés", { action: "go", data: { page: "attekintes" } })}</div></div>`;
    },
  };

  const schedule = createSchedule(ctx);
  const generation = createGeneration(ctx, schedule);
  const wishes = createWishes(ctx);
  const requests = createRequests(ctx);
  const reports = createReports(ctx);
  const admin = createAdmin(ctx);
  const misc = createMisc(ctx, requests);
  const mycal = createMyCalendar(ctx);
  const isManager = () => ctx.isManager();

  const routes = {
    // Munka
    attekintes: { title: "Áttekintés", subtitle: "A legfontosabb információk egy helyen", ico: "🏠", section: "Munka", monthly: true, view: misc.overview },
    // Staff: personal calendar (week/month, own/full). Managers: the schedule editor; their own calendar is "beosztasom".
    beosztas: {
      title: "Beosztás", ico: "📅", section: "Munka",
      get subtitle() { return isManager() ? "Havi munkarend – havi, heti és napi nézet" : "Saját és teljes beosztás – heti és havi nézet"; },
      get monthly() { return isManager(); },
      view: () => (isManager() ? schedule.page() : mycal.page()),
    },
    beosztasom: { title: "Saját beosztásom", subtitle: "Heti és havi naptár, műszakcsere, naptárexport", ico: "🗓", section: "Munka", manager: true, employee: true, view: mycal.page },
    igenyeim: { title: "Beosztásigényem", subtitle: "Vállalt műszakok, szabadnapok, szabadság és túlóra", ico: "🗓️", section: "Munka", monthly: true, employee: true, view: () => wishes.editor(null) },
    muszakpiac: { title: "Műszakpiac", subtitle: "Műszak felajánlása és átvétele", ico: "🤝", section: "Munka", employee: true, badge: (s) => s.open_offers, view: requests.market },
    kerelmek: {
      title: "Kérelmek", subtitle: "Szabadság, távollét, műszakátadás jóváhagyása", ico: "📝", section: "Munka",
      badge: (s) => (isManager() ? s.pending_requests : s.my_pending + (s.swap_invites || 0)), badgeTone: "accent", view: requests.requests,
    },
    // Vezetés
    dashboard: { title: "Vezetői dashboard", subtitle: "Beosztás minősége, kapacitás, riportok és exportok", ico: "📈", section: "Vezetés", manager: true, monthly: true, view: reports.dashboard },
    generalas: { title: "Beosztásgenerálás", subtitle: "OR-Tools CP-SAT optimalizálás, előnézet és diagnosztika", ico: "🤖", section: "Vezetés", manager: true, monthly: true, view: generation.page },
    igenyek: { title: "Igényleadás állapota", subtitle: "Ki adta le a havi beosztásigényét", ico: "📋", section: "Vezetés", manager: true, monthly: true, view: wishes.status },
    igeny: {
      title: "Dolgozói igény szerkesztése", subtitle: "Vezetői rögzítés a dolgozó nevében", ico: "🗓️", section: "Vezetés", manager: true, monthly: true, hidden: true,
      view: (params) => wishes.editor(+params.get("dolgozo") || null),
    },
    // Csapat
    munkatarsak: { title: "Munkatársak", subtitle: "Csapat és kompetenciák", ico: "👥", section: "Csapat", view: misc.team },
    ertekeles: { title: "Értékelés", subtitle: "Vezetői értékelések és önértékelés", ico: "⭐", section: "Csapat", view: misc.evaluations },
    otletek: { title: "Ötletek", subtitle: "Javaslatok a közös munka jobbá tételére", ico: "💡", section: "Csapat", view: requests.ideas },
    // Információ
    ertesitesek: { title: "Értesítések", subtitle: "Rendszerüzenetek és döntések", ico: "🔔", section: "Információ", employee: true, badge: (s) => s.unread, badgeTone: "accent", view: misc.notifications },
    eljarasrend: { title: "Eljárásrend", subtitle: "Dokumentumok és tudomásulvétel", ico: "📚", section: "Információ", badge: (s) => s.unacknowledged, view: misc.documents },
    eszkozok: { title: "Eszközök", subtitle: "Eszközök állapota", ico: "🧰", section: "Információ", badge: (s) => (isManager() ? s.broken_devices : 0), view: misc.devices },
    // Adminisztráció
    osztalyok: { title: "Osztályok", subtitle: "Szervezeti egységek és részlegek", ico: "🏥", section: "Adminisztráció", admin: true, view: admin.sections },
    poziciok: { title: "Pozíciók", subtitle: "Munkavégzési helyek és alapértelmezett létszám", ico: "📍", section: "Adminisztráció", admin: true, view: admin.positions },
    kompetenciak: { title: "Kompetenciák", subtitle: "Kompetenciák és öröklési szabályok", ico: "🎓", section: "Adminisztráció", admin: true, view: admin.competencies },
    munkavallalok: { title: "Munkavállalók", subtitle: "Dolgozói adatok, foglalkoztatás és kompetenciák", ico: "🧑‍⚕️", section: "Adminisztráció", admin: true, view: admin.employees },
    muszaktipusok: { title: "Műszaktípusok", subtitle: "Műszakok időpontjai, hossza és részlegei", ico: "🕖", section: "Adminisztráció", admin: true, view: admin.shiftTypes },
    letszam: { title: "Létszámkövetelmények", subtitle: "Minimum- és maximumlétszámok, eltérő szabályok", ico: "📏", section: "Adminisztráció", admin: true, view: admin.staffing },
    szabalyok: { title: "Munkarendi szabályok", subtitle: "Kötelező és optimalizálási szabályok, verziókkal", ico: "⚖️", section: "Adminisztráció", manager: true, view: admin.rules },
    munkaidokeretek: { title: "Munkaidőkeretek", subtitle: "Egyéni és havi munkaidőkeretek", ico: "⏱️", section: "Adminisztráció", manager: true, monthly: true, view: admin.frames },
    optimalizalas: { title: "Optimalizálási beállítások", subtitle: "Prioritások, súlyok és futtatási beállítások", ico: "🎛️", section: "Adminisztráció", manager: true, view: admin.weights },
    unnepnapok: { title: "Munkaszüneti napok", subtitle: "Ünnepnapok és áthelyezett munkanapok", ico: "📆", section: "Adminisztráció", admin: true, monthly: true, view: admin.holidays },
    fiokok: { title: "Fiókok", subtitle: "Felhasználói fiókok és szerepkörök", ico: "🔑", section: "Adminisztráció", admin: true, view: admin.accounts },
    naplo: { title: "Auditnapló", subtitle: "Ki, mit, mikor módosított", ico: "📜", section: "Adminisztráció", admin: true, view: admin.auditLog },
  };

  const actions = {
    ...schedule.actions, ...mycal.actions, ...generation.actions, ...wishes.actions, ...requests.actions, ...admin.actions, ...misc.actions,
  };

  return { routes, actions, pages };
}
