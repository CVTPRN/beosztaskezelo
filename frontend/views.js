// Pages, actions and special screens (404, 403, errors, under construction).
"use strict";
import { ApiError, get, post, put, del } from "./api.js";
import {
  $, $$, h, raw, str, esc, btn, pill, panel, emptyState, table, stat, progress, stars, icon,
  input, select, textarea, toggle, field, toast, openForm, confirmDialog,
  todayStr, currentMonth, addMonths, daysIn, daysUntil, parseDate, fmtMonth, fmtDate, fmtDateLong, fmtDateTime, fmtRange, relTime, greeting, firstName,
} from "./ui.js";

/* ---------- Domain vocabulary ---------- */
export const SHIFTS = {
  N: { label: "Nappal", hours: 12, cls: "day" },
  "É": { label: "Éjszaka", hours: 12, cls: "night" },
  R: { label: "Rövid", hours: 8, cls: "short" },
};
const KINDS = {
  absence: { label: "Távollét", ico: "🧳", hint: "Előre tervezett távollét (pl. továbbképzés, ügyintézés). Jóváhagyás után erre az időszakra nem osztható be műszak." },
  day_off: { label: "Szabadnap", ico: "🌴", hint: "Szabadnap vagy szabadság kérése. A hónap kérelmi határideje után nem adható be." },
  sick: { label: "Betegség", ico: "🤒", hint: "Betegség miatti távollét bejelentése. Jóváhagyás után erre az időre nem osztható be műszak." },
  shift_request: { label: "Műszakigény", ico: "🙋", hint: "Jelezd, mikor dolgoznál szívesen. A hónap kérelmi határidejéig adható be." },
  overtime: { label: "Túlóra", ico: "⏱️", hint: "Túlóra vállalása egy adott időszakra." },
  swap: { label: "Műszakcsere", ico: "🔁", shift: true, hint: "Csereigény rögzítése egy saját műszakodra. A kétoldalú csere jóváhagyása még fejlesztés alatt áll – addig az adminisztrátor egyezteti." },
  offer: { label: "Felajánlás", ico: "🤝", shift: true, hint: "Tervezet hónapban lévő műszakod felajánlása a Műszakpiacon. Ha egy kolléga átveszi, a műszak automatikusan átkerül hozzá." },
  idea: { label: "Ötlet", ico: "💡", hint: "Javaslat a közös munka jobbá tételére." },
};
const APPROVABLE = ["absence", "day_off", "sick", "shift_request", "overtime", "idea"];
const STATUS = { pending: ["Függőben", "wait"], approved: ["Jóváhagyva", "good"], rejected: ["Elutasítva", "bad"], cancelled: ["Visszavonva", ""] };
const AUDIT = {
  "employee.create": "Munkatárs felvétele", "employee.update": "Munkatárs módosítása", "position.create": "Pozíció létrehozása", "position.update": "Pozíció módosítása",
  "assignment.create": "Műszak hozzáadása", "assignment.delete": "Műszak törlése", "schedule.generate": "Tesztgenerálás", "month.publish": "Beosztás publikálása",
  "month.draft": "Visszaállítás tervezetre", "request.create": "Kérelem beadása", "request.approved": "Kérelem jóváhagyása", "request.rejected": "Kérelem elutasítása",
  "request.cancelled": "Kérelem visszavonása", "offer.claim": "Műszak átvétele", "document.publish": "Dokumentum publikálása", "device.update": "Eszközállapot módosítása",
  "evaluation.save": "Értékelés mentése", "seed.fake": "Tesztadatok betöltése",
};
const SCORES = [[5, "5 – Kiváló"], [4, "4 – Jó"], [3, "3 – Megfelelő"], [2, "2 – Fejlesztendő"], [1, "1 – Nem megfelelő"]];
const WEEKDAYS = ["V", "H", "K", "Sze", "Cs", "P", "Szo"];

const shiftChip = (s, extra = "") => h`<span class="shift-chip ${SHIFTS[s]?.cls || ""} ${extra}" title="${SHIFTS[s]?.label || s}">${s}</span>`;
const statusPill = (s) => pill(...(STATUS[s] || [s, ""]));
const kindLabel = (k) => h`<span class="kind">${KINDS[k]?.ico || "•"} ${KINDS[k]?.label || k}</span>`;
const qs = (o) => "?" + new URLSearchParams(o).toString();
const matches = (text, q) => !q || String(text).toLocaleLowerCase("hu").includes(q.toLocaleLowerCase("hu"));
const debounce = (fn, ms = 150) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

export function createViews(ctx) {
  const { state } = ctx;
  const isAdmin = () => ctx.isAdmin();
  const me = () => state.session?.employee_id;

  /* =================== Special pages =================== */
  const pages = {
    notFound: () => h`<div class="special">
      <div class="special-art" aria-hidden="true"><span class="big-code">4<span class="spin">🩺</span>4</span></div>
      <h2>Ez az oldal ma szabadnapos.</h2>
      <p>Kerestük a beosztásban, a kérelmek között, még a gyógyszerkocsi alatt is – de nincs itt. Lehet, hogy elírtad a címet, vagy az oldal közben műszakot cserélt valakivel.</p>
      <div class="actions center">${btn("Vissza az áttekintésre", { tone: "primary", action: "go", data: { page: "attekintes" } })}${btn("Vissza", { action: "back" })}</div></div>`,
    forbidden: () => h`<div class="special">
      <div class="special-art" aria-hidden="true"><span class="big-code">4<span>🔒</span>3</span></div>
      <h2>Ehhez nincs kompetenciád… egyelőre.</h2>
      <p>Ez a terület adminisztrátori jogosultsághoz kötött. Ha szerinted tévedés, szólj a műszakvezetődnek.</p>
      <div class="actions center">${btn("Vissza az áttekintésre", { tone: "primary", action: "go", data: { page: "attekintes" } })}</div></div>`,
    error: (err) => {
      const offline = err.status === 0, server = err.status >= 500;
      const [art, title, text] = offline
        ? ["📡", "Megszakadt a kapcsolat a szerverrel.", "Ellenőrizd a hálózatot, vagy hogy fut-e az alkalmazás, majd próbáld újra."]
        : err.status === 404 ? ["🔎", "A keresett elem nem található.", err.message]
        : err.status === 403 ? ["🔒", "Ehhez nincs jogosultságod.", err.message]
        : server ? ["🧯", "Valami félrecsúszott a műszakátadáson.", err.message]
        : ["⚠️", "Nem sikerült betölteni az oldalt.", err.message];
      return h`<div class="special">
        <div class="special-art" aria-hidden="true"><span class="big-ico">${art}</span></div>
        <h2>${title}</h2><p>${text}</p>
        ${err.status ? h`<p class="muted small">Hibakód: ${err.status}${err.errorId ? " · azonosító: " + err.errorId : ""}</p>` : ""}
        <div class="actions center">${btn("Újrapróbálás", { tone: "primary", action: "retry", ico: "↻" })}${btn("Áttekintés", { action: "go", data: { page: "attekintes" } })}</div></div>`;
    },
  };

  const CONSTRUCTION_LINES = ["Csavarok meghúzása…", "Kódsorok beosztása műszakokba…", "Pixelek kompetenciavizsgálata…", "Kávégép újraindítása…",
    "Hiányzó pontosvesszők felkutatása…", "Gombok egyenként, kézzel lekerekítve…", "Bugok átirányítása a Műszakpiacra…", "Határidő udvarias elhalasztása…"];
  function underConstruction({ title, text, available, progressPct }) {
    return {
      html: h`<div class="construction">
        <div class="construction-art" aria-hidden="true">
          <div class="cone"><span></span><span></span></div><div class="crane">🏗️</div><div class="cone small"><span></span><span></span></div>
        </div>
        <span class="pill wait">🚧 Fejlesztés alatt</span>
        <h2>${title}</h2>
        <p class="lead">${text}</p>
        <div class="build-progress"><div class="progress wait"><div style="width:${progressPct}%"></div></div>
          <div class="build-meta"><small class="muted" id="build-line">${CONSTRUCTION_LINES[0]}</small><small class="muted">Készültség: ${progressPct}% <span title="Már egy ideje.">(már egy ideje)</span></small></div></div>
        ${available ? h`<div class="notice"><b>Addig is:</b> ${available}</div>` : ""}
        <div class="actions center">${btn("Szólj, ha kész!", { tone: "primary", action: "notify-me", ico: "🔔" })}${btn("Vissza az áttekintésre", { action: "go", data: { page: "attekintes" } })}</div>
        <p class="muted small">A fejlesztőcsapat éjszakás műszakban dolgozik rajta. Kávéból jól állunk, határidőből kevésbé.</p>
      </div>`,
      mount(root) {
        let i = 0; const el = $("#build-line", root);
        const t = setInterval(() => { if (!document.body.contains(el)) return clearInterval(t); el.textContent = CONSTRUCTION_LINES[++i % CONSTRUCTION_LINES.length]; }, 2200);
      },
    };
  }

  /* =================== Overview =================== */
  async function overview() {
    const today = todayStr(), cm = currentMonth();
    const [sum, mineNow, mineNext, reqs, notes] = await Promise.all([
      get("/summary" + qs({ month: state.month })), get("/my-assignments" + qs({ month: cm })), get("/my-assignments" + qs({ month: addMonths(cm, 1) })),
      get("/requests"), get("/notifications"),
    ]);
    state.summary = sum;
    const upcoming = [...mineNow, ...mineNext].filter((a) => a.day >= today);
    const next = upcoming[0];
    const name = firstName(state.session.name || state.session.username);
    const hero = h`<div class="hero">
      <div><p class="muted">${fmtDateLong(today)}</p><h2>${greeting()}, ${name}! 👋</h2>
      <p>${next ? h`Következő műszakod: <b>${fmtDateLong(next.day)}</b> · ${SHIFTS[next.shift].label} · ${next.position}${next.published ? "" : h` ${pill("tervezet", "wait")}`}` : "Nincs előtted álló műszakod a következő két hónapban."}</p></div>
      ${next ? h`<div class="hero-shift">${shiftChip(next.shift, "lg")}<div><b>${next.day === today ? "Ma" : daysUntil(next.day) === 1 ? "Holnap" : daysUntil(next.day) + " nap múlva"}</b><small>${next.position}</small></div></div>` : ""}</div>`;

    const todos = [];
    if (sum.unacknowledged) todos.push(h`<li>${btn(`${sum.unacknowledged} dokumentum vár tudomásulvételre`, { action: "go", data: { page: "eljarasrend" }, tone: "link" })}</li>`);
    if (sum.upcoming_deadline) {
      const d = daysUntil(sum.upcoming_deadline.deadline);
      todos.push(h`<li class="${d <= 3 ? "urgent" : ""}">A(z) <b>${fmtMonth(sum.upcoming_deadline.month)}</b> havi kérelmi határidő: ${fmtDate(sum.upcoming_deadline.deadline)} (${d === 0 ? "ma" : d + " nap múlva"})</li>`);
    }
    if (sum.open_offers) todos.push(h`<li>${btn(`${sum.open_offers} felajánlott műszak a Műszakpiacon`, { action: "go", data: { page: "muszakpiac" }, tone: "link" })}</li>`);
    if (sum.unread) todos.push(h`<li>${btn(`${sum.unread} olvasatlan értesítés`, { action: "go", data: { page: "ertesitesek" }, tone: "link" })}</li>`);
    if (isAdmin()) {
      if (sum.pending_requests) todos.unshift(h`<li class="urgent">${btn(`${sum.pending_requests} kérelem vár elbírálásra`, { action: "go", data: { page: "kerelmek" }, tone: "link" })}</li>`);
      if (!sum.month.published) todos.unshift(h`<li>A(z) ${fmtMonth(state.month)} beosztás még ${pill("tervezet", "wait")} – ${btn("megnyitás", { action: "go", data: { page: "beosztas" }, tone: "link" })}</li>`);
      if (sum.broken_devices) todos.push(h`<li>${btn(`${sum.broken_devices} eszköz hibás`, { action: "go", data: { page: "eszkozok" }, tone: "link" })}</li>`);
    }
    const todoPanel = panel({ title: "Teendők", body: todos.length ? h`<ul class="todo">${todos}</ul>` : emptyState({ ico: "🎉", title: "Minden rendben", text: "Nincs teendőd – élvezd a nyugalmat, amíg tart." }) });
    const shiftsPanel = panel({
      title: "Következő műszakjaim", actions: btn("Beosztás", { action: "go", data: { page: "beosztas" }, small: true }),
      body: upcoming.length ? h`<ul class="shift-list">${upcoming.slice(0, 6).map((a) => h`<li>${shiftChip(a.shift)}<div><b>${fmtDateLong(a.day)}</b><small class="muted">${SHIFTS[a.shift].label} · ${a.position}</small></div>${a.published ? "" : pill("tervezet", "wait")}${a.offered ? pill("felajánlva", "") : ""}</li>`)}</ul>`
        : emptyState({ ico: "🛋️", title: "Nincs közelgő műszakod", text: "Ha szeretnél dolgozni, nézz be a Műszakpiacra." }),
    });
    const notesPanel = panel({
      title: "Legutóbbi értesítések", actions: btn("Összes", { action: "go", data: { page: "ertesitesek" }, small: true }),
      body: notes.length ? h`<ul class="feed">${notes.slice(0, 4).map((n) => h`<li class="${n.read ? "" : "unread"}"><span class="dot" aria-hidden="true"></span><div><p>${n.text}</p><small class="muted" title="${fmtDateTime(n.created)}">${relTime(n.created)}</small></div></li>`)}</ul>` : emptyState({ ico: "📭", title: "Nincs értesítésed" }),
    });

    if (!isAdmin()) {
      const mine = reqs.filter((r) => r.employee_id === me() && r.status === "pending" && r.kind !== "idea");
      return h`${hero}<div class="stats">
        ${stat({ label: "Havi óráim", value: raw(`${sum.my_hours}<small> / ${sum.my_limit} ó</small>`), detail: progress(sum.my_hours, sum.my_limit, { label: false }), ico: "⏱️" })}
        ${stat({ label: "Műszakjaim", value: sum.my_shifts, detail: fmtMonth(state.month) + (sum.month.published ? "" : " · tervezet"), ico: "📅", action: "beosztas" })}
        ${stat({ label: "Függő kérelmeim", value: sum.my_pending, detail: "elbírálásra vár", ico: "📝", action: "kerelmek" })}
        ${stat({ label: "Olvasatlan értesítés", value: sum.unread, detail: "az értesítések között", ico: "🔔", action: "ertesitesek", tone: sum.unread ? "accent" : "" })}
      </div><div class="grid-2">${shiftsPanel}${todoPanel}</div><div class="grid-2">${panel({
        title: "Függő kérelmeim", actions: btn("Új kérelem", { action: "new-request", tone: "secondary", small: true, ico: "+" }),
        body: mine.length ? h`<ul class="shift-list">${mine.slice(0, 5).map((r) => h`<li><span class="kind-ico">${KINDS[r.kind]?.ico}</span><div><b>${KINDS[r.kind]?.label}</b><small class="muted">${fmtRange(r.day, r.end_day)}</small></div>${statusPill(r.status)}</li>`)}</ul>` : emptyState({ ico: "✨", title: "Nincs függő kérelmed" }),
      })}${notesPanel}</div>`;
    }
    const pending = reqs.filter((r) => r.status === "pending" && APPROVABLE.includes(r.kind) && r.kind !== "idea");
    return h`${hero}<div class="stats">
      ${stat({ label: "Aktív munkatársak", value: sum.active_employees, detail: "a tesztadatbázisban", ico: "👥", action: "munkatarsak" })}
      ${stat({ label: "Lefedettség", value: sum.coverage + "%", detail: `${sum.gap_days} hiányos nap · ${fmtMonth(state.month)}`, ico: "📊", tone: sum.coverage < 80 ? "warn" : "", action: "beosztas" })}
      ${stat({ label: "Elbírálásra vár", value: sum.pending_requests, detail: "kérelem", ico: "📝", tone: sum.pending_requests ? "accent" : "", action: "kerelmek" })}
      ${stat({ label: "Hónap állapota", value: sum.month.published ? "Publikálva" : "Tervezet", detail: sum.month.deadline ? "Határidő: " + fmtDate(sum.month.deadline) : "Nincs határidő", ico: sum.month.published ? "✅" : "✏️", action: "beosztas" })}
    </div><div class="grid-2 wide-left">${panel({
      title: "Elbírálásra váró kérelmek", subtitle: pending.length > 6 ? `Az első 6 a ${pending.length}-ből` : "", actions: btn("Összes kérelem", { action: "go", data: { page: "kerelmek" }, small: true }),
      body: pending.length ? requestRows(pending.slice(0, 6), { compact: true }) : emptyState({ ico: "🎉", title: "Minden kérelem elbírálva" }),
    })}${todoPanel}</div><div class="grid-2">${shiftsPanel}${notesPanel}</div>`;
  }

  /* =================== Schedule =================== */
  const schedFilter = { q: "", pos: "", job: "", mine: false };
  let sched = null;

  async function schedule() {
    const [{ employees, positions }, s] = await Promise.all([ctx.loadStaff(), get("/schedule" + qs({ month: state.month }))]);
    const published = !!s.month.published;
    if (!isAdmin() && !published) {
      const mine = await get("/my-assignments" + qs({ month: state.month }));
      sched = null;
      return h`<div class="notice big"><b>📝 A(z) ${fmtMonth(state.month)} beosztás még tervezet.</b><br>A teljes beosztást a publikálás után látod. Addig a saját tervezett műszakjaidat itt találod – ezeket fel is ajánlhatod kollégáidnak.</div>
      ${panel({
        title: "Saját tervezett műszakjaim", subtitle: `${mine.length} műszak · ${mine.reduce((a, x) => a + SHIFTS[x.shift].hours, 0)} óra`,
        body: mine.length ? table(["Nap", "Műszak", "Pozíció", ""], mine.map((a) => h`<tr><td><b>${fmtDateLong(a.day)}</b></td><td>${shiftChip(a.shift)} ${SHIFTS[a.shift].label}</td><td>${a.position}</td><td class="right">${a.offered ? pill("Felajánlva") : a.day >= todayStr() ? btn("Felajánlom", { action: "new-request", data: { kind: "offer", assignment: a.id }, small: true, ico: "🤝" }) : ""}</td></tr>`))
          : emptyState({ ico: "🛋️", title: "Ebben a hónapban még nincs tervezett műszakod" }),
      })}`;
    }
    sched = { s, employees, positions, edit: isAdmin() && !published };
    const capTotal = positions.reduce((a, p) => a + p.capacity, 0);
    const jobs = [...new Set(employees.map((e) => e.job))].sort((a, b) => a.localeCompare(b, "hu"));
    const adminActions = isAdmin()
      ? h`${sched.edit ? h`${btn("Műszak", { action: "add-shift", ico: "+", tone: "secondary" })}${btn("Tesztgenerátor", { action: "generate", ico: "✨", tone: "secondary" })}` : ""}
         ${btn("Határidő", { action: "deadline", ico: "⏰" })}
         ${btn(published ? "Visszaállítás tervezetre" : "Publikálás", { action: "publish", tone: published ? "ghost" : "primary", ico: published ? "↩" : "📣" })}`
      : "";
    const filters = h`<div class="toolbar">
      <label class="search">${icon("🔍")}<input type="search" id="f-q" placeholder="Keresés névre…" value="${schedFilter.q}" aria-label="Keresés névre"></label>
      <select id="f-pos" aria-label="Pozíció szűrő"><option value="">Minden pozíció</option>${positions.map((p) => h`<option value="${p.id}" ${raw(String(p.id) === schedFilter.pos ? "selected" : "")}>${p.name}</option>`)}</select>
      <select id="f-job" aria-label="Munkakör szűrő"><option value="">Minden munkakör</option>${jobs.map((j) => h`<option ${raw(j === schedFilter.job ? "selected" : "")}>${j}</option>`)}</select>
      ${me() ? h`<label class="check"><input type="checkbox" id="f-mine" ${raw(schedFilter.mine ? "checked" : "")}> Csak a saját sorom</label>` : ""}
      <span class="muted small" id="f-count"></span></div>`;
    return {
      html: panel({
        title: `Havi munkarend – ${fmtMonth(state.month)}`,
        subtitle: raw(str(h`${pill(published ? "Publikálva" : "Tervezet", published ? "good" : "wait")} ${s.assignments.length} műszak · ${s.hours} óra${s.month.deadline ? " · kérelmi határidő: " + fmtDate(s.month.deadline) : ""}`)),
        actions: adminActions,
        body: h`${sched.edit ? "" : isAdmin() ? h`<div class="notice">🔒 A publikált beosztás zárolt. Módosításhoz állítsd vissza tervezetre.</div>` : ""}
          ${filters}<div class="schedule table-wrap" id="grid"></div>
          <div class="legend"><span>${shiftChip("N")} Nappal · 12 óra</span><span>${shiftChip("É")} Éjszaka · 12 óra</span><span>${shiftChip("R")} Rövid · 8 óra</span>
          <span><i class="sw today"></i> Mai nap</span><span><i class="sw weekend"></i> Hétvége</span>${sched.edit ? h`<span><b>+</b> Kattints egy üres cellára új műszakhoz</span>` : ""}
          <span>Alsó sor: napi létszám (nappal + éjszaka) a ${capTotal * 2} fős kapacitáshoz képest</span></div>`,
      }),
      mount(root) {
        const draw = () => renderGrid($("#grid", root), $("#f-count", root));
        $("#f-q", root).oninput = debounce((e) => { schedFilter.q = e.target.value; draw(); });
        $("#f-pos", root).onchange = (e) => { schedFilter.pos = e.target.value; draw(); };
        $("#f-job", root).onchange = (e) => { schedFilter.job = e.target.value; draw(); };
        const mine = $("#f-mine", root); if (mine) mine.onchange = (e) => { schedFilter.mine = e.target.checked; draw(); };
        draw();
        const todayTh = $("th.today", root);
        if (todayTh) { const wrap = $("#grid", root); wrap.scrollLeft = Math.max(0, todayTh.offsetLeft - 260); }
      },
    };
  }

  function renderGrid(wrap, counter) {
    const { s, employees, positions, edit } = sched;
    const month = state.month, n = daysIn(month), today = todayStr();
    const days = Array.from({ length: n }, (_, i) => i + 1);
    const dayStr = (d) => `${month}-${String(d).padStart(2, "0")}`;
    const wd = (d) => parseDate(dayStr(d)).getDay();
    const byKey = new Map(s.assignments.map((a) => [a.employee_id + ":" + a.day, a]));
    const hours = {}; s.assignments.forEach((a) => { hours[a.employee_id] = (hours[a.employee_id] || 0) + SHIFTS[a.shift].hours; });
    const pos = schedFilter.pos ? +schedFilter.pos : null;
    const list = employees.filter((e) => (e.active || hours[e.id]) && matches(e.name, schedFilter.q) && (!schedFilter.job || e.job === schedFilter.job)
      && (!pos || e.positions.includes(pos) || s.assignments.some((a) => a.employee_id === e.id && a.position_id === pos)) && (!schedFilter.mine || e.id === me()))
      .sort((a, b) => (b.id === me()) - (a.id === me()) || a.name.localeCompare(b.name, "hu"));
    counter.textContent = `${list.length} munkatárs`;
    const cls = (d) => [wd(d) === 0 || wd(d) === 6 ? "weekend" : "", dayStr(d) === today ? "today" : ""].join(" ");
    const slots = 2 * (pos ? positions.find((p) => p.id === pos)?.capacity || 0 : positions.reduce((a, p) => a + p.capacity, 0));
    const perDay = {}; s.assignments.forEach((a) => { if (a.shift !== "R" && (!pos || a.position_id === pos)) perDay[a.day] = (perDay[a.day] || 0) + 1; });
    const body = list.map((e) => h`<tr class="${e.id === me() ? "mine" : ""}${e.active ? "" : " inactive"}">
      <th scope="row"><div class="emp-cell"><div class="emp"><b>${e.name}${e.id === me() ? " (én)" : ""}</b><small>${e.job}${e.active ? "" : " · inaktív"}</small>${progress(hours[e.id] || 0, e.monthly_hours, { label: false })}</div><span class="hours">${hours[e.id] || 0}/${e.monthly_hours}</span></div></th>
      ${days.map((d) => {
        const a = byKey.get(e.id + ":" + dayStr(d));
        const dim = a && pos && a.position_id !== pos ? " dim" : "";
        return h`<td class="${cls(d)}">${a ? h`<button class="shift ${SHIFTS[a.shift].cls}${dim}" data-action="shift-detail" data-id="${a.id}" title="${fmtDate(a.day)} · ${SHIFTS[a.shift].label} · ${a.position}${a.note ? " · " + a.note : ""}">${a.shift}</button>`
          : edit && e.active ? h`<button class="add" data-action="add-shift" data-emp="${e.id}" data-day="${dayStr(d)}" aria-label="Műszak hozzáadása: ${e.name}, ${fmtDate(dayStr(d))}">+</button>` : ""}</td>`;
      })}</tr>`);
    const foot = h`<tr class="coverage"><th scope="row">Napi létszám${pos ? " (szűrt pozíció)" : ""}</th>${days.map((d) => {
      const c = perDay[dayStr(d)] || 0, pct = slots ? c / slots : 0;
      return h`<td class="${cls(d)}"><span class="cov ${pct >= 0.9 ? "good" : pct >= 0.7 ? "wait" : "bad"}" title="${c} / ${slots} fő (${Math.round(pct * 100)}%)">${c}</span></td>`;
    })}</tr>`;
    wrap.innerHTML = str(list.length ? h`<table><thead><tr><th scope="col">Munkatárs <small class="muted">óra / keret</small></th>${days.map((d) => h`<th scope="col" class="${cls(d)}"><span>${d}</span><small>${WEEKDAYS[wd(d)]}</small></th>`)}</tr></thead><tbody>${body}</tbody><tfoot>${foot}</tfoot></table>`
      : emptyState({ ico: "🔍", title: "Nincs a szűrésnek megfelelő munkatárs", text: "Próbálj lazítani a szűrőkön." }));
  }

  async function shiftDetail({ id }) {
    const a = sched?.s.assignments.find((x) => x.id === +id);
    if (!a) return;
    const canDelete = sched.edit;
    const deleted = await openForm({
      title: "Műszak részletei", subtitle: fmtDateLong(a.day),
      body: h`<dl class="details">
        <dt>Munkatárs</dt><dd>${a.employee}</dd><dt>Műszak</dt><dd>${shiftChip(a.shift)} ${SHIFTS[a.shift].label} · ${SHIFTS[a.shift].hours} óra</dd>
        <dt>Pozíció</dt><dd>${a.position}</dd><dt>Megjegyzés</dt><dd>${a.note || "—"}</dd></dl>
        ${canDelete ? "" : h`<p class="muted small">${isAdmin() ? "A publikált beosztás zárolt, a műszak nem törölhető." : ""}</p>`}`,
      submitLabel: canDelete ? "Műszak törlése" : null, cancelLabel: canDelete ? "Mégse" : "Bezárás", tone: "danger-solid",
      onSubmit: () => del("/assignments/" + a.id),
    });
    if (deleted) { toast("A műszak törölve."); ctx.refresh(); }
  }

  async function addShift({ emp, day } = {}) {
    const { employees, positions } = await ctx.loadStaff();
    const active = employees.filter((e) => e.active);
    const hoursOf = (eid) => (sched?.s.assignments || []).filter((a) => a.employee_id === eid).reduce((t, a) => t + SHIFTS[a.shift].hours, 0);
    const first = `${state.month}-01`, last = `${state.month}-${String(daysIn(state.month)).padStart(2, "0")}`;
    const ok = await openForm({
      title: "Új műszak", subtitle: "A szerver ellenőrzi a kompetenciát, kapacitást, órakeretet, távollétet és a pihenőidőt.",
      body: h`<div class="grid-fields">
        ${input("Nap", "day", { type: "date", value: day || first, min: first, max: last, required: true })}
        ${select("Munkatárs", "employee_id", active.map((e) => [e.id, e.name]), { value: emp || active[0]?.id, required: true })}
        </div><p class="hint" id="emp-hours"></p>
        ${select("Pozíció", "position_id", [], { required: true, hint: "Csak azok a pozíciók, amelyekhez a munkatársnak kompetenciája van." })}
        <fieldset class="chips"><legend>Műszak</legend>${Object.entries(SHIFTS).map(([k, v], i) => h`<label class="chip"><input type="radio" name="shift" value="${k}" ${raw(i === 0 ? "checked" : "")}><span>${shiftChip(k)} ${v.label} · ${v.hours} ó</span></label>`)}</fieldset>
        ${textarea("Megjegyzés (opcionális)", "note", { maxlength: 300, rows: 2 })}`,
      onMount(form) {
        const empSel = form.elements.employee_id, posSel = form.elements.position_id;
        const sync = () => {
          const e = employees.find((x) => x.id === +empSel.value);
          const opts = positions.filter((p) => e?.positions.includes(p.id));
          posSel.innerHTML = opts.length ? opts.map((p) => `<option value="${p.id}">${esc(p.name)} (kapacitás: ${p.capacity})</option>`).join("") : `<option value="">Nincs kompetenciája egy pozícióhoz sem</option>`;
          $("#emp-hours", form).innerHTML = e ? str(h`Ebben a hónapban eddig <b>${hoursOf(e.id)} / ${e.monthly_hours}</b> óra.`) : "";
        };
        empSel.onchange = sync; sync();
      },
      onSubmit: (f) => post("/assignments", { day: f.get("day"), employee_id: +f.get("employee_id"), position_id: +f.get("position_id"), shift: f.get("shift"), note: f.get("note") || "" }),
    });
    if (ok) { toast("Műszak hozzáadva."); ctx.refresh(); }
  }

  async function generate() {
    const { positions } = await ctx.loadStaff();
    const n = daysIn(state.month);
    let previewed = false;
    const payload = (f) => ({ month: state.month, position_id: +f.get("position_id"), shift: f.get("shift"), first_day: +f.get("first_day"), last_day: +f.get("last_day"), per_day: +f.get("per_day") });
    const ok = await openForm({
      title: "Tesztgenerátor", subtitle: `${fmtMonth(state.month)} · egyszerű, kompetencia- és terhelésalapú kitöltés`, wide: true, submitLabel: "Előnézet",
      body: h`<div class="notice">Nem éles optimalizáló: a meglévő műszakokat nem módosítja, csak a hiányzó helyeket tölti fel a legkevésbé terhelt, alkalmas munkatársakkal.</div>
        <div class="grid-fields">${select("Pozíció", "position_id", positions.map((p) => [p.id, `${p.name} (kapacitás: ${p.capacity})`]))}${select("Műszak", "shift", Object.entries(SHIFTS).map(([k, v]) => [k, v.label]))}</div>
        <div class="grid-fields three">${input("Első nap", "first_day", { type: "number", value: 1, min: 1, max: n, required: true })}${input("Utolsó nap", "last_day", { type: "number", value: n, min: 1, max: n, required: true })}${input("Létszám / nap", "per_day", { type: "number", value: 1, min: 1, max: 10, required: true })}</div>
        <div id="gen-preview"></div>`,
      onMount(form) { form.oninput = (() => { if (previewed) { previewed = false; $("#gen-preview", form).innerHTML = ""; form.querySelector("[type=submit] span").textContent = "Előnézet"; } }); },
      async onSubmit(f, form) {
        if (+f.get("first_day") > +f.get("last_day")) throw new ApiError("Az első nap nem lehet későbbi az utolsónál.", 422, { errors: [{ field: "last_day", message: "nem lehet korábbi az első napnál" }] });
        if (!previewed) {
          const r = await post("/schedule/generate", { ...payload(f), preview: true });
          $("#gen-preview", form).innerHTML = str(h`<div class="preview-box"><h3>Előnézet</h3>
            <p><b>${r.created}</b> új műszak jönne létre${r.gaps.length ? h`, <b class="text-bad">${r.gaps.length}</b> napon maradna hiány` : " – minden nap lefedve 🎉"}.</p>
            ${r.gaps.length ? h`<p class="small muted">Hiányos napok: ${r.gaps.map((g) => `${fmtDate(g.day)} (−${g.missing})`).join(", ")}</p>` : ""}</div>`);
          form.querySelector("[type=submit] span").textContent = r.created ? `${r.created} műszak mentése` : "Rendben";
          previewed = true;
          return false;
        }
        const r = await post("/schedule/generate", { ...payload(f), preview: false });
        return r;
      },
    });
    if (ok) { toast(`${ok.created} műszak létrehozva.`); ctx.refresh(); }
  }

  async function publish() {
    const s = await get("/schedule" + qs({ month: state.month }));
    const pub = !s.month.published;
    const yes = await confirmDialog(pub
      ? { title: `Publikálod a(z) ${fmtMonth(state.month)} beosztást?`, message: "A dolgozók látni fogják a teljes beosztást, és értesítést kapnak. A beosztás zárolódik: műszak nem adható hozzá és nem törölhető, felajánlás nem vehető át.", confirmLabel: "Publikálás" }
      : { title: "Visszaállítod tervezetre?", message: "A dolgozók addig nem látják a teljes beosztást, amíg újra nem publikálod.", confirmLabel: "Visszaállítás", danger: true });
    if (!yes) return;
    await put("/months/" + state.month, { published: pub });
    toast(pub ? "Beosztás publikálva, a dolgozók értesítést kaptak." : "A beosztás újra tervezet.");
    ctx.refresh();
  }

  async function deadline() {
    const s = await get("/schedule" + qs({ month: state.month }));
    const ok = await openForm({
      title: "Kérelmi határidő", subtitle: fmtMonth(state.month),
      body: input("Határidő", "deadline", { type: "date", value: s.month.deadline || "", hint: "Ezután a hónapra szabadnap- és műszakigény nem adható be. Hagyd üresen a határidő törléséhez." }),
      onSubmit: (f) => put("/months/" + state.month, { published: !!s.month.published, deadline: f.get("deadline") || null }),
    });
    if (ok) { toast("Határidő mentve."); ctx.refresh(); }
  }

  /* =================== Requests =================== */
  const reqFilter = { tab: "pending", kind: "", q: "" };

  function requestActions(r, compact = false) {
    if (r.status !== "pending") return r.target_name ? h`<small class="muted">Átvette: ${r.target_name}</small>` : "";
    const out = [];
    if (isAdmin() && APPROVABLE.includes(r.kind)) out.push(btn(compact ? "" : r.kind === "idea" ? "Megvalósítjuk" : "Jóváhagyás", { action: "decide", data: { id: r.id, status: "approved" }, tone: "secondary", small: true, ico: "✓", title: "Jóváhagyás" }));
    if (isAdmin() && r.employee_id !== me()) out.push(btn(compact ? "" : "Elutasítás", { action: "decide", data: { id: r.id, status: "rejected" }, tone: "danger", small: true, ico: "✕", title: "Elutasítás" }));
    if (r.employee_id === me()) out.push(btn("Visszavonás", { action: "decide", data: { id: r.id, status: "cancelled" }, small: true }));
    if (["offer", "swap"].includes(r.kind) && isAdmin() && !out.length) out.push(h`<small class="muted">Adminisztrátori egyeztetés</small>`);
    return h`<div class="actions nowrap">${out}</div>`;
  }
  function requestRows(rs, { compact = false } = {}) {
    const showEmp = isAdmin();
    const heads = [...(showEmp ? ["Munkatárs"] : []), "Típus", "Időszak", ...(compact ? [] : ["Részletek", "Beadva", "Állapot"]), ""];
    return table(heads, rs.map((r) => h`<tr>
      ${showEmp ? h`<td><b>${r.employee}</b></td>` : ""}<td>${kindLabel(r.kind)}</td>
      <td>${fmtRange(r.day, r.end_day)}${r.shift ? h`<br><small class="muted">${shiftChip(r.shift)} ${r.position}</small>` : ""}</td>
      ${compact ? "" : h`<td class="wrap">${r.note || h`<span class="muted">—</span>`}</td><td><small class="muted" title="${fmtDateTime(r.created)}">${relTime(r.created)}</small></td>`}
      ${compact ? "" : h`<td>${statusPill(r.status)}</td>`}<td class="right">${requestActions(r, compact)}</td></tr>`), "requests");
  }

  async function requests() {
    const [all, sum] = await Promise.all([get("/requests"), get("/summary" + qs({ month: state.month }))]);
    const base = all.filter((r) => !["idea", "offer"].includes(r.kind));
    const counts = { pending: base.filter((r) => r.status === "pending").length, closed: base.filter((r) => r.status !== "pending").length, all: base.length };
    const dl = sum.upcoming_deadline;
    return {
      html: h`${dl ? h`<div class="notice ${daysUntil(dl.deadline) <= 3 ? "warn" : ""}">⏰ A(z) <b>${fmtMonth(dl.month)}</b> havi szabadnap- és műszakigény-határidő: <b>${fmtDateLong(dl.deadline)}</b> (${daysUntil(dl.deadline) === 0 ? "ma" : daysUntil(dl.deadline) + " nap múlva"}).</div>` : ""}
      ${panel({
        title: isAdmin() ? "Kérelmek" : "Saját kérelmeim", subtitle: isAdmin() ? "Jóváhagyás után a távollét napjaira nem osztható be műszak." : "Itt követheted a beadott kérelmeid állapotát.",
        actions: btn("Új kérelem", { action: "new-request", tone: "primary", ico: "+" }),
        body: h`<div class="toolbar">
          <div class="tabs" role="tablist">${[["pending", "Függőben"], ["closed", "Lezárt"], ["all", "Összes"]].map(([k, l]) => h`<button role="tab" class="tab ${reqFilter.tab === k ? "active" : ""}" aria-selected="${reqFilter.tab === k}" data-tab="${k}">${l} <span class="count">${counts[k]}</span></button>`)}</div>
          <select id="r-kind" aria-label="Típus szűrő"><option value="">Minden típus</option>${Object.entries(KINDS).filter(([k]) => !["idea", "offer"].includes(k)).map(([k, v]) => h`<option value="${k}" ${raw(reqFilter.kind === k ? "selected" : "")}>${v.label}</option>`)}</select>
          ${isAdmin() ? h`<label class="search">${icon("🔍")}<input type="search" id="r-q" placeholder="Keresés névre…" value="${reqFilter.q}" aria-label="Keresés névre"></label>` : ""}
          </div><div id="req-list"></div>`,
      })}`,
      mount(root) {
        const draw = () => {
          const rs = base.filter((r) => (reqFilter.tab === "all" || (reqFilter.tab === "pending") === (r.status === "pending")) && (!reqFilter.kind || r.kind === reqFilter.kind) && matches(r.employee, reqFilter.q));
          $("#req-list", root).innerHTML = str(rs.length ? requestRows(rs) : emptyState({ ico: reqFilter.tab === "pending" ? "🎉" : "🗂️", title: reqFilter.tab === "pending" ? "Nincs függőben lévő kérelem" : "Nincs találat", text: reqFilter.kind || reqFilter.q ? "Próbálj lazítani a szűrőkön." : "" }));
        };
        $$("[data-tab]", root).forEach((b) => (b.onclick = () => { reqFilter.tab = b.dataset.tab; $$("[data-tab]", root).forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b); }); draw(); }));
        $("#r-kind", root).onchange = (e) => { reqFilter.kind = e.target.value; draw(); };
        const q = $("#r-q", root); if (q) q.oninput = debounce((e) => { reqFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }

  async function decide({ id, status }) {
    if (status !== "approved") {
      const yes = await confirmDialog(status === "rejected"
        ? { title: "Elutasítod a kérelmet?", message: "A munkatárs értesítést kap a döntésről. Ez nem vonható vissza.", confirmLabel: "Elutasítás", danger: true }
        : { title: "Visszavonod a kérelmet?", message: "A visszavont kérelem nem állítható vissza, de újat bármikor beadhatsz.", confirmLabel: "Visszavonás", danger: true });
      if (!yes) return;
    }
    await put("/requests/" + id, { status });
    toast({ approved: "Kérelem jóváhagyva.", rejected: "Kérelem elutasítva.", cancelled: "Kérelem visszavonva." }[status]);
    ctx.refresh();
  }

  async function newRequest({ kind = "absence", assignment } = {}) {
    const today = todayStr();
    const months = [...new Set([state.month < currentMonth() ? currentMonth() : state.month, addMonths(state.month < currentMonth() ? currentMonth() : state.month, 1)])];
    const mine = (await Promise.all(months.map((m) => get("/my-assignments" + qs({ month: m }))))).flat().filter((a) => a.day >= today);
    const kinds = Object.entries(KINDS).filter(([k]) => k !== "idea").map(([k, v]) => [k, `${v.ico} ${v.label}`]);
    const defDay = state.month === currentMonth() || state.month < currentMonth() ? today : `${state.month}-01`;
    const ok = await openForm({
      title: kind === "offer" ? "Műszak felajánlása" : "Új kérelem",
      body: h`${select("Típus", "kind", kinds, { value: kind })}<p class="kind-hint" id="kind-hint"></p>
        <div data-group="range" class="grid-fields">${input("Kezdőnap", "day", { type: "date", value: defDay, required: true })}${input("Befejező nap", "end_day", { type: "date", hint: "Egynapos kérelemnél hagyd üresen." })}</div>
        <div data-group="shift">${select("Saját műszak", "assignment_id", [], { required: true })}<p class="hint" id="shift-empty" hidden></p></div>
        ${textarea("Megjegyzés", "note", { maxlength: 500, rows: 3, placeholder: "Röviden indokold vagy pontosítsd a kérelmet (opcionális)." })}`,
      submitLabel: "Beküldés",
      onMount(form) {
        const kindSel = form.elements.kind, shiftSel = form.elements.assignment_id;
        const sync = () => {
          const k = kindSel.value, isShift = !!KINDS[k].shift;
          $("#kind-hint", form).textContent = KINDS[k].hint;
          $$("[data-group]", form).forEach((g) => { const show = (g.dataset.group === "shift") === isShift; g.hidden = !show; $$("input,select", g).forEach((x) => (x.disabled = !show)); });
          if (isShift) {
            const opts = mine.filter((a) => !a.offered && (k !== "offer" || !a.published));
            shiftSel.innerHTML = opts.map((a) => `<option value="${a.id}"${String(a.id) === String(assignment) ? " selected" : ""}>${esc(`${fmtDate(a.day)} · ${SHIFTS[a.shift].label} · ${a.position}${a.published ? "" : " (tervezet)"}`)}</option>`).join("");
            const empty = $("#shift-empty", form);
            empty.hidden = !!opts.length; shiftSel.disabled = !opts.length;
            empty.textContent = k === "offer" ? "Nincs felajánlható műszakod: csak tervezet hónapban lévő, jövőbeli és még fel nem ajánlott műszak ajánlható fel." : "Nincs olyan jövőbeli műszakod, amire csereigényt adhatnál be.";
          }
        };
        kindSel.onchange = sync; sync();
      },
      onSubmit(f) {
        const k = f.get("kind");
        if (KINDS[k].shift) {
          const a = mine.find((x) => x.id === +f.get("assignment_id"));
          if (!a) throw new ApiError("Válassz egy saját műszakot.", 422, { errors: [{ field: "assignment_id", message: "kötelező mező" }] });
          return post("/requests", { kind: k, day: a.day, assignment_id: a.id, note: f.get("note") || "" });
        }
        const day = f.get("day"), end = f.get("end_day") || null;
        if (end && end < day) throw new ApiError("A befejező nap nem lehet korábbi a kezdőnapnál.", 422, { errors: [{ field: "end_day", message: "nem lehet korábbi a kezdőnapnál" }] });
        return post("/requests", { kind: k, day, end_day: end, note: f.get("note") || "" });
      },
    });
    if (ok) { toast("Kérelem beküldve."); ctx.refresh(); }
  }

  /* =================== Market =================== */
  const marketFilter = { claimable: false };
  async function market() {
    const [offers, { employees }] = await Promise.all([get("/requests" + qs({ kind: "offer" })), ctx.loadStaff()]);
    const myComp = employees.find((e) => e.id === me())?.positions || [];
    const today = todayStr();
    const reason = (r) => r.employee_id === me() ? "Saját felajánlás"
      : r.month_published ? "Publikált hónap – adminisztrátori egyeztetés szükséges"
      : r.day < today ? "A műszak már elmúlt"
      : r.position_id && !myComp.includes(r.position_id) ? "Nincs kompetenciád ehhez a pozícióhoz" : "";
    const open = offers.filter((r) => r.status === "pending" && r.employee_id !== me() && r.day >= today).sort((a, b) => !!reason(a) - !!reason(b) || a.day.localeCompare(b.day));
    const mine = offers.filter((r) => r.employee_id === me()).sort((a, b) => (a.status !== "pending") - (b.status !== "pending") || b.day.localeCompare(a.day));
    const card = (r) => {
      const why = reason(r), d = parseDate(r.day);
      return h`<article class="offer ${why && r.employee_id !== me() ? "blocked" : ""}">
        <div class="date-badge"><b>${d.getDate()}</b><small>${new Intl.DateTimeFormat("hu-HU", { month: "short" }).format(d)}</small><small>${WEEKDAYS[d.getDay()]}</small></div>
        <div class="offer-body"><div class="offer-title">${r.shift ? shiftChip(r.shift) : ""} <b>${r.shift ? SHIFTS[r.shift].label : "Műszak"}</b> · ${r.position || "ismeretlen pozíció"}</div>
          <small class="muted">${r.employee_id === me() ? "Saját felajánlásod" : "Felajánlotta: " + r.employee} · ${relTime(r.created)}</small>
          ${r.note ? h`<p>„${r.note}”</p>` : ""}</div>
        <div class="offer-actions">${r.status !== "pending" ? statusPill(r.status) : r.employee_id === me() ? btn("Visszavonás", { action: "decide", data: { id: r.id, status: "cancelled" }, small: true })
          : btn("Átveszem", { action: "claim", data: { id: r.id }, tone: "primary", disabled: !!why, title: why || "Műszak átvétele", ico: "🤝" })}
          ${why && r.status === "pending" && r.employee_id !== me() ? h`<small class="muted">${why}</small>` : ""}${isAdmin() && r.status === "pending" && r.employee_id !== me() ? btn("Elutasítás", { action: "decide", data: { id: r.id, status: "rejected" }, tone: "danger", small: true }) : ""}</div>
      </article>`;
    };
    return {
      html: h`<div class="notice">🤝 Átvenni csak <b>tervezet</b> hónap műszakját lehet, ha megvan a pozícióhoz szükséges kompetenciád, és a műszak nem ütközik a beosztásoddal, órakereteddel vagy pihenőidőddel. Átvétel után a műszak azonnal hozzád kerül.</div>
        ${panel({
          title: "Átvehető műszakok", subtitle: `${open.length} nyitott felajánlás`, actions: h`<label class="check"><input type="checkbox" id="m-claimable" ${raw(marketFilter.claimable ? "checked" : "")}> Csak amit átvehetek</label>`,
          body: h`<div id="offer-list"></div>`,
        })}
        ${panel({ title: "Saját felajánlásaim", actions: btn("Felajánlás", { action: "new-request", data: { kind: "offer" }, tone: "primary", ico: "+" }),
          body: mine.length ? h`<div class="offers">${mine.map(card)}</div>` : emptyState({ ico: "🤝", title: "Még nem ajánlottál fel műszakot", text: "Ha valamelyik tervezett műszakod nem fér bele, itt átadhatod egy kollégának." }) })}`,
      mount(root) {
        const draw = () => {
          const list = open.filter((r) => !marketFilter.claimable || !reason(r));
          $("#offer-list", root).innerHTML = str(list.length ? h`<div class="offers">${list.map(card)}</div>` : emptyState({ ico: "🛒", title: marketFilter.claimable ? "Nincs olyan felajánlás, amit most átvehetnél" : "Jelenleg nincs felajánlott műszak", text: "Nézz vissza később!" }));
        };
        $("#m-claimable", root).onchange = (e) => { marketFilter.claimable = e.target.checked; draw(); };
        draw();
      },
    };
  }
  async function claim({ id }) {
    const r = (await get("/requests" + qs({ kind: "offer" }))).find((x) => x.id === +id);
    if (!r) throw new ApiError("A felajánlás már nem elérhető.", 404);
    const yes = await confirmDialog({ title: "Átveszed ezt a műszakot?", message: `${fmtDateLong(r.day)} · ${SHIFTS[r.shift]?.label || ""} · ${r.position || ""}. A műszak a te beosztásodba kerül, ${r.employee} pedig értesítést kap.`, confirmLabel: "Átveszem" });
    if (!yes) return;
    await post(`/offers/${id}/claim`);
    toast("Átvetted a műszakot – megtalálod a beosztásodban.");
    ctx.refresh();
  }

  /* =================== Ideas =================== */
  async function ideas() {
    const rs = await get("/requests" + qs({ kind: "idea" }));
    return panel({
      title: "Ötletek és javaslatok", subtitle: isAdmin() ? "A csapat javaslatai a munka jobbá tételére" : "A saját beküldött ötleteid",
      actions: btn("Új ötlet", { action: "new-idea", tone: "primary", ico: "💡" }),
      body: rs.length ? h`<div class="cards">${rs.map((r) => h`<article class="idea"><div class="idea-head">${statusPill(r.status)}<small class="muted" title="${fmtDateTime(r.created)}">${relTime(r.created)}</small></div>
        <p>${r.note}</p><div class="idea-foot"><small class="muted">${isAdmin() ? r.employee : ""}</small>${requestActions(r)}</div></article>`)}</div>`
        : emptyState({ ico: "💡", title: "Még nincs ötlet", text: "Minden jó változás egy ötlettel kezdődik. Legyél te az első!", action: btn("Ötlet beküldése", { action: "new-idea", tone: "primary" }) }),
    });
  }
  async function newIdea() {
    const ok = await openForm({
      title: "Új ötlet", subtitle: "Mi tenné könnyebbé a közös munkát?",
      body: textarea("Az ötleted", "note", { maxlength: 500, rows: 5, required: true, minlength: 5, placeholder: "Pl. közös naptár a cserékhez, átrendezett gyógyszerkocsi…" }),
      submitLabel: "Beküldés",
      onSubmit: (f) => post("/requests", { kind: "idea", note: f.get("note") }),
    });
    if (ok) { toast("Köszönjük az ötletet! 💡"); ctx.refresh(); }
  }

  /* =================== Preferences =================== */
  async function preferences() {
    const p = await get("/preferences/" + state.month);
    return {
      html: panel({
        title: `Túlórapreferencia – ${fmtMonth(state.month)}`, subtitle: "Jelezd, ha vállalnál túlórát. Ez tájékoztató adat, nem automatikus túlóra-engedély.",
        body: h`<form id="pref-form" class="pref-form">
          ${toggle("Vállalok túlórát ebben a hónapban", "overtime", !!p.overtime, "Az adminisztrátor ez alapján kereshet meg plusz műszakkal.")}
          ${input("Legfeljebb ennyi plusz óra", "max_hours", { type: "number", value: p.max_hours || 12, min: 1, max: 60, required: true, hint: "1–60 óra között" })}
          <div class="actions">${btn("Mentés", { type: "submit", tone: "primary" })}<span class="muted small" id="pref-status"></span></div></form>`,
      }),
      mount(root) {
        const form = $("#pref-form", root), hrs = form.elements.max_hours, ot = form.elements.overtime;
        const sync = () => { hrs.disabled = !ot.checked; hrs.closest(".field").classList.toggle("disabled", !ot.checked); };
        ot.onchange = sync; sync();
        form.onsubmit = async (e) => {
          e.preventDefault();
          const b = form.querySelector("[type=submit]"); b.disabled = true;
          try { await put("/preferences/" + state.month, { overtime: ot.checked, max_hours: ot.checked ? +hrs.value : 0 }); toast("Preferencia mentve."); $("#pref-status", root).textContent = "Mentve " + new Date().toLocaleTimeString("hu-HU", { hour: "2-digit", minute: "2-digit" }); }
          catch (err) { toast(err.message, "error"); } finally { b.disabled = false; }
        };
      },
    };
  }

  /* =================== Notifications =================== */
  const noteFilter = { unread: false };
  async function notifications() {
    const rs = await get("/notifications");
    const unread = rs.filter((r) => !r.read).length;
    return {
      html: panel({
        title: "Értesítések", subtitle: unread ? `${unread} olvasatlan` : "Minden értesítést elolvastál",
        actions: h`<label class="check"><input type="checkbox" id="n-unread" ${raw(noteFilter.unread ? "checked" : "")}> Csak olvasatlanok</label>${btn("Mind olvasott", { action: "read-all", tone: "secondary", ico: "✓", disabled: !unread })}`,
        body: h`<ul class="feed big" id="n-list"></ul>`,
      }),
      mount(root) {
        const draw = () => {
          const list = rs.filter((r) => !noteFilter.unread || !r.read);
          $("#n-list", root).innerHTML = str(list.length ? list.map((n) => h`<li class="${n.read ? "" : "unread"}">${n.read ? h`<span class="dot" aria-hidden="true"></span>` : h`<button class="dot" data-action="read-one" data-id="${n.id}" title="Megjelölés olvasottként" aria-label="Megjelölés olvasottként"></button>`}<div><p>${n.text}</p><small class="muted" title="${fmtDateTime(n.created)}">${relTime(n.created)}</small></div></li>`)
            : emptyState({ ico: "📭", title: noteFilter.unread ? "Nincs olvasatlan értesítés" : "Nincs értesítésed" }));
        };
        $("#n-unread", root).onchange = (e) => { noteFilter.unread = e.target.checked; draw(); };
        draw();
      },
    };
  }

  /* =================== Documents =================== */
  async function documents() {
    const ds = await get("/documents");
    const groups = new Map();
    ds.forEach((d) => { if (!groups.has(d.title)) groups.set(d.title, []); groups.get(d.title).push(d); });
    groups.forEach((v) => v.sort((a, b) => b.version - a.version));
    return panel({
      title: "Eljárásrendek és tájékoztatók", subtitle: "Az új vagy módosított dokumentumokat kérjük, olvasd el és vedd tudomásul.",
      actions: isAdmin() ? btn("Új dokumentum", { action: "document", tone: "primary", ico: "+" }) : "",
      body: groups.size ? h`<div class="docs">${[...groups.values()].map(([d, ...old]) => h`<article class="doc ${d.acknowledged ? "" : "new"}">
        <div class="doc-head"><div><h3>${d.title}</h3><small class="muted">${pill("v" + d.version)} ${fmtDate(d.created, false)}</small></div>
        ${d.acknowledged ? pill("✓ Tudomásul vetted · " + fmtDate(d.acknowledged, false), "good") : btn("Tudomásul veszem", { action: "ack", data: { id: d.id }, tone: "primary", small: true })}</div>
        <p>${d.body}</p>
        <div class="doc-foot">${old.length ? h`<details><summary>${old.length} korábbi verzió</summary>${old.map((o) => h`<div class="old"><b>v${o.version}</b> · ${fmtDate(o.created, false)}<p>${o.body}</p></div>`)}</details>` : h`<span></span>`}
        ${isAdmin() ? btn("Új verzió", { action: "document", data: { title: d.title }, small: true }) : ""}</div></article>`)}</div>`
        : emptyState({ ico: "📚", title: "Még nincs dokumentum" }),
    });
  }
  async function documentForm({ title = "" } = {}) {
    const ds = title ? await get("/documents") : [];
    const prev = ds.filter((d) => d.title === title).sort((a, b) => b.version - a.version)[0];
    const ok = await openForm({
      title: title ? "Új verzió publikálása" : "Új dokumentum", subtitle: title ? `${title} · jelenleg v${prev?.version}` : "Azonos címmel új verzió jön létre.", wide: true,
      body: h`${input("Cím", "title", { value: title, required: true, minlength: 2, maxlength: 120, readonly: !!title })}${textarea("Tartalom", "body", { value: prev?.body || "", required: true, minlength: 2, maxlength: 10000, rows: 8 })}`,
      submitLabel: "Publikálás",
      onSubmit: (f) => post("/documents", { title: f.get("title"), body: f.get("body") }),
    });
    if (ok) { toast("Dokumentum publikálva."); ctx.refresh(); }
  }

  /* =================== Devices =================== */
  const devFilter = { show: "all" };
  async function devices() {
    const ds = await get("/devices");
    const broken = ds.filter((d) => !d.working).length;
    return {
      html: panel({
        title: "Eszközállapotok", subtitle: broken ? `${broken} eszköz hibás a ${ds.length}-ből` : `Mind a ${ds.length} eszköz működik`,
        actions: h`<div class="tabs">${[["all", "Mind"], ["ok", "Működik"], ["bad", "Hibás"]].map(([k, l]) => h`<button class="tab ${devFilter.show === k ? "active" : ""}" data-dev="${k}">${l}</button>`)}</div>`,
        body: h`<div class="cards" id="dev-list"></div>`,
      }),
      mount(root) {
        const draw = () => {
          const list = ds.filter((d) => devFilter.show === "all" || (devFilter.show === "ok") === !!d.working);
          $("#dev-list", root).innerHTML = str(list.length ? list.map((d) => h`<article class="device ${d.working ? "ok" : "bad"}"><div class="device-head"><span class="device-ico" aria-hidden="true">${d.working ? "🟢" : "🔴"}</span><div><b>${d.name}</b><small class="muted">Frissítve ${relTime(d.changed)}</small></div></div>
            <p>${d.note || h`<span class="muted">Nincs megjegyzés</span>`}</p>${pill(d.working ? "Működik" : "Hibás", d.working ? "good" : "bad")}${isAdmin() ? btn("Módosítás", { action: "device", data: { id: d.id }, small: true }) : ""}</article>`)
            : emptyState({ ico: "🧰", title: "Nincs ilyen eszköz" }));
        };
        $$("[data-dev]", root).forEach((b) => (b.onclick = () => { devFilter.show = b.dataset.dev; $$("[data-dev]", root).forEach((x) => x.classList.toggle("active", x === b)); draw(); }));
        draw();
      },
    };
  }
  async function deviceForm({ id }) {
    const d = (await get("/devices")).find((x) => x.id === +id);
    if (!d) throw new ApiError("Az eszköz nem található.", 404);
    const ok = await openForm({
      title: d.name, subtitle: "Eszközállapot módosítása",
      body: h`${toggle("Működik", "working", !!d.working, "Kapcsold ki, ha az eszköz hibás vagy javításra vár.")}${textarea("Megjegyzés", "note", { value: d.note, maxlength: 300, rows: 3, placeholder: "Pl. kalibrálás esedékes, akkumulátor gyenge…" })}`,
      onSubmit: (f) => put("/devices/" + d.id, { working: f.get("working") === "on", note: f.get("note") || "" }),
    });
    if (ok) { toast("Eszközállapot mentve."); ctx.refresh(); }
  }

  /* =================== Evaluations =================== */
  const evalFilter = { month: "", q: "" };
  async function evaluations() {
    const rs = await get("/evaluations");
    const row = (r) => h`<tr><td><b>${r.employee}</b></td><td>${fmtMonth(r.month)}</td><td>${stars(r.score)}</td><td>${r.author_role === "admin" ? pill("Vezetői") : pill("Önértékelés", "good")}</td><td class="wrap">${r.note || h`<span class="muted">—</span>`}</td></tr>`;
    if (!isAdmin()) {
      const received = rs.filter((r) => r.employee_id === me() && r.author_role === "admin"), self = rs.filter((r) => r.author_id === state.session.id);
      const list = (xs, emptyText) => xs.length ? h`<div class="cards">${xs.map((r) => h`<article class="eval"><div class="eval-head"><b>${fmtMonth(r.month)}</b>${stars(r.score)}</div><p>${r.note || h`<span class="muted">Nincs szöveges értékelés.</span>`}</p></article>`)}</div>` : emptyState({ ico: "⭐", title: emptyText });
      return h`${panel({ title: "Rólam szóló értékelések", subtitle: "Vezetői visszajelzések", body: list(received, "Még nem kaptál értékelést") })}
        ${panel({ title: "Önértékeléseim", actions: btn("Önértékelés", { action: "evaluation", tone: "primary", ico: "+" }), body: list(self, "Még nem töltöttél ki önértékelést") })}`;
    }
    const months = [...new Set(rs.map((r) => r.month))];
    return {
      html: panel({
        title: "Értékelések", subtitle: `${rs.length} értékelés`, actions: btn("Értékelés", { action: "evaluation", tone: "primary", ico: "+" }),
        body: h`<div class="toolbar"><select id="e-month" aria-label="Hónap"><option value="">Minden hónap</option>${months.map((m) => h`<option value="${m}" ${raw(evalFilter.month === m ? "selected" : "")}>${fmtMonth(m)}</option>`)}</select>
          <label class="search">${icon("🔍")}<input type="search" id="e-q" placeholder="Keresés névre…" value="${evalFilter.q}" aria-label="Keresés névre"></label></div><div id="e-list"></div>`,
      }),
      mount(root) {
        const draw = () => {
          const list = rs.filter((r) => (!evalFilter.month || r.month === evalFilter.month) && matches(r.employee, evalFilter.q));
          $("#e-list", root).innerHTML = str(list.length ? table(["Munkatárs", "Hónap", "Pontszám", "Típus", "Megjegyzés"], list.map(row)) : emptyState({ ico: "⭐", title: "Nincs találat" }));
        };
        $("#e-month", root).onchange = (e) => { evalFilter.month = e.target.value; draw(); };
        $("#e-q", root).oninput = debounce((e) => { evalFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }
  async function evaluationForm() {
    const { employees } = await ctx.loadStaff();
    const opts = isAdmin() ? employees.filter((e) => e.active).map((e) => [e.id, e.name]) : employees.filter((e) => e.id === me()).map((e) => [e.id, e.name + " (önértékelés)"]);
    const ok = await openForm({
      title: isAdmin() ? "Értékelés rögzítése" : "Önértékelés", subtitle: "Ugyanarra a hónapra újra mentve az előző értékelés frissül.",
      body: h`<div class="grid-fields">${select("Munkatárs", "employee_id", opts)}${input("Hónap", "month", { type: "month", value: addMonths(currentMonth(), -1), required: true })}</div>
        ${select("Pontszám", "score", SCORES, { value: 4 })}${textarea("Szöveges értékelés", "note", { maxlength: 1000, rows: 4, placeholder: "Erősségek, fejlesztendő területek…" })}`,
      onSubmit: (f) => post("/evaluations", { employee_id: +f.get("employee_id"), month: f.get("month"), score: +f.get("score"), note: f.get("note") || "" }),
    });
    if (ok) { toast("Értékelés mentve."); ctx.refresh(); }
  }

  /* =================== Staff =================== */
  const staffFilter = { q: "", status: "active", pos: "" };
  async function staff() {
    const { employees, positions } = await ctx.loadStaff();
    const posName = (id) => positions.find((p) => p.id === id)?.name || id;
    const perPos = (id) => employees.filter((e) => e.active && e.positions.includes(id)).length;
    return {
      html: h`${panel({
        title: "Munkatársak", subtitle: `${employees.filter((e) => e.active).length} aktív · ${employees.filter((e) => !e.active).length} inaktív`,
        actions: isAdmin() ? btn("Munkatárs", { action: "employee", tone: "primary", ico: "+" }) : "",
        body: h`<div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="s-q" placeholder="Keresés névre vagy munkakörre…" value="${staffFilter.q}" aria-label="Keresés"></label>
          <select id="s-status" aria-label="Állapot"><option value="active" ${raw(staffFilter.status === "active" ? "selected" : "")}>Aktívak</option><option value="inactive" ${raw(staffFilter.status === "inactive" ? "selected" : "")}>Inaktívak</option><option value="" ${raw(staffFilter.status === "" ? "selected" : "")}>Mindenki</option></select>
          <select id="s-pos" aria-label="Kompetencia"><option value="">Minden kompetencia</option>${positions.map((p) => h`<option value="${p.id}" ${raw(String(p.id) === staffFilter.pos ? "selected" : "")}>${p.name}</option>`)}</select>
          <span class="muted small" id="s-count"></span></div><div id="s-list"></div>`,
      })}${panel({
        title: "Pozíciókatalógus", subtitle: "A kapacitás egy műszakban egyszerre beosztható létszám.",
        actions: isAdmin() ? btn("Pozíció", { action: "position", tone: "secondary", ico: "+" }) : "",
        body: table(["Pozíció", "Kapacitás / műszak", "Kompetens aktív munkatárs", ""], positions.map((p) => h`<tr><td><b>${p.name}</b></td><td>${p.capacity} fő</td><td>${perPos(p.id)} fő</td><td class="right">${isAdmin() ? btn("Szerkesztés", { action: "position", data: { id: p.id }, small: true }) : ""}</td></tr>`)),
      })}`,
      mount(root) {
        const draw = () => {
          const list = employees.filter((e) => (matches(e.name, staffFilter.q) || matches(e.job, staffFilter.q)) && (staffFilter.status === "" || (staffFilter.status === "active") === !!e.active) && (!staffFilter.pos || e.positions.includes(+staffFilter.pos)));
          $("#s-count", root).textContent = `${list.length} találat`;
          $("#s-list", root).innerHTML = str(list.length ? table(["Név", "Havi keret", "Kompetenciák", "Állapot", ""], list.map((e) => h`<tr class="${e.active ? "" : "inactive"}">
            <td><div class="person"><span class="avatar" aria-hidden="true">${e.name.split(" ").map((x) => x[0]).join("").slice(0, 2)}</span><div><b>${e.name}</b><small class="muted">${e.job}</small></div></div></td>
            <td>${e.monthly_hours} óra</td><td class="wrap">${e.positions.length ? e.positions.map((p) => pill(posName(p))) : h`<span class="muted">—</span>`}</td>
            <td>${pill(e.active ? "Aktív" : "Inaktív", e.active ? "good" : "")}</td><td class="right">${isAdmin() ? btn("Szerkesztés", { action: "employee", data: { id: e.id }, small: true }) : ""}</td></tr>`))
            : emptyState({ ico: "🔍", title: "Nincs találat", text: "Próbálj lazítani a szűrőkön." }));
        };
        $("#s-q", root).oninput = debounce((e) => { staffFilter.q = e.target.value; draw(); });
        $("#s-status", root).onchange = (e) => { staffFilter.status = e.target.value; draw(); };
        $("#s-pos", root).onchange = (e) => { staffFilter.pos = e.target.value; draw(); };
        draw();
      },
    };
  }
  async function employeeForm({ id } = {}) {
    const { employees, positions } = await ctx.loadStaff();
    const e = employees.find((x) => x.id === +id) || { name: "", job: "", monthly_hours: 168, active: 1, positions: [] };
    const jobs = [...new Set(employees.map((x) => x.job))];
    const ok = await openForm({
      title: e.id ? e.name : "Új munkatárs", subtitle: e.id ? "Munkatárs adatainak módosítása" : "", wide: true,
      body: h`<div class="grid-fields">${input("Név", "name", { value: e.name, required: true, minlength: 2, maxlength: 100 })}${input("Munkakör", "job", { value: e.job, required: true, minlength: 2, maxlength: 80, list: "job-list" })}</div>
        <datalist id="job-list">${jobs.map((j) => h`<option value="${j}">`)}</datalist>
        <div class="grid-fields">${input("Havi órakeret", "monthly_hours", { type: "number", value: e.monthly_hours, min: 1, max: 300, required: true, hint: "Ennél több órára nem osztható be egy hónapban." })}
        <div class="field">${toggle("Aktív munkatárs", "active", !!e.active, "Inaktív munkatárs nem osztható be.")}</div></div>
        <fieldset class="checklist"><legend>Kompetenciák <small class="muted">– mely pozíciókra osztható be</small></legend>${positions.map((p) => h`<label><input type="checkbox" name="positions" value="${p.id}" ${raw(e.positions.includes(p.id) ? "checked" : "")}> ${p.name}</label>`)}</fieldset>`,
      onSubmit: (f) => (e.id ? put : post)("/employees" + (e.id ? "/" + e.id : ""), { name: f.get("name"), job: f.get("job"), monthly_hours: +f.get("monthly_hours"), active: f.get("active") === "on", positions: f.getAll("positions").map(Number) }),
    });
    if (ok) { ctx.invalidateStaff(); toast(e.id ? "Munkatárs mentve." : "Munkatárs felvéve."); ctx.refresh(); }
  }
  async function positionForm({ id } = {}) {
    const { positions } = await ctx.loadStaff();
    const p = positions.find((x) => x.id === +id) || { name: "", capacity: 2 };
    const ok = await openForm({
      title: p.id ? "Pozíció szerkesztése" : "Új pozíció",
      body: h`${input("Név", "name", { value: p.name, required: true, minlength: 2, maxlength: 80 })}${input("Kapacitás műszakonként", "capacity", { type: "number", value: p.capacity, min: 1, max: 30, required: true, hint: "Ennyi fő osztható be egyszerre egy műszakba ezen a pozíción." })}`,
      onSubmit: (f) => (p.id ? put : post)("/positions" + (p.id ? "/" + p.id : ""), { name: f.get("name"), capacity: +f.get("capacity") }),
    });
    if (ok) { ctx.invalidateStaff(); toast("Pozíció mentve."); ctx.refresh(); }
  }

  /* =================== Audit =================== */
  const auditFilter = { q: "" };
  async function audit() {
    const rs = await get("/audit");
    return {
      html: panel({
        title: "Műveleti napló", subtitle: "Az utolsó 100 művelet",
        actions: h`<label class="search">${icon("🔍")}<input type="search" id="a-q" placeholder="Szűrés…" value="${auditFilter.q}" aria-label="Szűrés"></label>`,
        body: h`<div id="a-list"></div>`,
      }),
      mount(root) {
        const draw = () => {
          const list = rs.filter((r) => matches(`${r.username} ${AUDIT[r.action] || r.action} ${r.detail}`, auditFilter.q));
          $("#a-list", root).innerHTML = str(list.length ? table(["Időpont", "Felhasználó", "Művelet", "Részlet"], list.map((r) => h`<tr><td title="${fmtDateTime(r.created)}">${relTime(r.created)}</td><td>${r.username}</td><td>${AUDIT[r.action] || r.action}</td><td class="muted">${r.detail}</td></tr>`)) : emptyState({ ico: "📜", title: "Nincs találat" }));
        };
        $("#a-q", root).oninput = debounce((e) => { auditFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }

  /* =================== Routes & actions =================== */
  const routes = {
    attekintes: { title: "Áttekintés", subtitle: "A legfontosabb információk egy helyen", ico: "🏠", section: "Munka", monthly: true, view: overview },
    beosztas: { title: "Beosztás", subtitle: "Havi munkarend", ico: "📅", section: "Munka", monthly: true, view: schedule },
    muszakpiac: { title: "Műszakpiac", subtitle: "Felajánlott műszakok átvétele és saját műszak felajánlása", ico: "🤝", section: "Munka", badge: (s) => s.open_offers, view: market },
    kerelmek: { title: "Kérelmek", subtitle: "Szabadnap, távollét, betegség, műszakigény és túlóra", ico: "📝", section: "Munka", badge: (s) => (isAdmin() ? s.pending_requests : s.my_pending), badgeTone: "accent", view: requests },
    preferenciak: { title: "Preferenciák", subtitle: "Havi túlóravállalás", ico: "⚙️", section: "Munka", monthly: true, view: preferences },
    munkatarsak: { title: "Munkatársak", subtitle: "Csapat, kompetenciák és pozíciók", ico: "👥", section: "Csapat", view: staff },
    ertekeles: { title: "Értékelés", subtitle: "Vezetői értékelések és önértékelés", ico: "⭐", section: "Csapat", view: evaluations },
    otletek: { title: "Ötletek", subtitle: "Javaslatok a közös munka jobbá tételére", ico: "💡", section: "Csapat", view: ideas },
    ertesitesek: { title: "Értesítések", subtitle: "Rendszerüzenetek és döntések", ico: "🔔", section: "Információ", badge: (s) => s.unread, badgeTone: "accent", view: notifications },
    eljarasrend: { title: "Eljárásrend", subtitle: "Dokumentumok és tudomásulvétel", ico: "📚", section: "Információ", badge: (s) => s.unacknowledged, view: documents },
    eszkozok: { title: "Eszközök", subtitle: "Eszközök állapota", ico: "🧰", section: "Információ", badge: (s) => (isAdmin() ? s.broken_devices : 0), view: devices },
    muszakcsere: {
      title: "Műszakcsere", subtitle: "Kétoldalú cserefolyamat", ico: "🔁", section: "Hamarosan", soon: true,
      view: () => underConstruction({ title: "A kétoldalú műszakcsere még épül", progressPct: 87, text: "Hamarosan két kolléga közvetlenül elcserélheti egymással a műszakját, adminisztrátori jóváhagyással. Jelenleg a csapat a cserepartnerek kompetenciavizsgálatát tanítja – a pixelek még ellenállnak.", available: raw(str(h`csereigényt már most is rögzíthetsz a ${btn("Kérelmek", { action: "new-request", data: { kind: "swap" }, tone: "link" })} között, felajánlani pedig a ${btn("Műszakpiacon", { action: "go", data: { page: "muszakpiac" }, tone: "link" })} tudsz.`)) }),
    },
    riportok: {
      title: "Riportok", subtitle: "Statisztikák és kimutatások", ico: "📈", section: "Hamarosan", soon: true,
      view: () => underConstruction({ title: "A riportok még a rajztáblán vannak", progressPct: 42, text: "Itt lesznek majd a havi óraösszesítők, lefedettségi grafikonok és túlórakimutatások. A diagramok egyelőre csak a fejlesztők fejében léteznek – és ott is elég kuszák.", available: raw(str(h`a havi lefedettséget és a hiányos napokat az ${btn("Áttekintésen", { action: "go", data: { page: "attekintes" }, tone: "link" })} és a ${btn("Beosztás", { action: "go", data: { page: "beosztas" }, tone: "link" })} alsó sorában látod.`)) }),
    },
    naplo: { title: "Napló", subtitle: "Ki, mit, mikor módosított", ico: "📜", section: "Adminisztráció", admin: true, view: audit },
  };

  const actions = {
    "add-shift": addShift, "shift-detail": shiftDetail, generate, publish, deadline,
    decide, "new-request": newRequest, claim, "new-idea": newIdea,
    ack: async ({ id }) => { await post(`/documents/${id}/ack`); toast("Tudomásul vetted a dokumentumot."); ctx.refresh(); },
    document: documentForm, device: deviceForm, evaluation: evaluationForm, employee: employeeForm, position: positionForm,
    "read-all": async () => { await post("/notifications/read"); toast("Minden értesítés olvasott."); ctx.refresh(); },
    "read-one": async ({ id }) => { await post(`/notifications/${id}/read`); ctx.refresh(); },
    "notify-me": () => toast("Feljegyeztük! (Valójában nem, de jólesik a lelkesedésed.) 🙂", "info", 6000),
  };

  return { routes, actions, pages };
}
