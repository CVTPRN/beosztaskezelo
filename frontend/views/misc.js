// Overview, team list, evaluations, notifications, documents, devices.
"use strict";
import { ApiError, get, post, put } from "../api.js";
import {
  $, $$, h, raw, str, btn, pill, panel, emptyState, table, stat, progress, stars, icon, input, select, textarea, toggle, toast, openForm,
  todayStr, currentMonth, addMonths, daysUntil, fmtMonth, fmtDate, fmtDateLong, fmtDateTime, fmtRange, relTime, greeting, firstName,
} from "../ui.js";
import { KINDS, APPROVABLE, statusPill, qs, matches, debounce, shiftChip, initials, fmtHours, compPill, gcalUrl, icsUrl } from "./common.js";

const SCORES = [[5, "5 – Kiváló"], [4, "4 – Jó"], [3, "3 – Megfelelő"], [2, "2 – Fejlesztendő"], [1, "1 – Nem megfelelő"]];

export function createMisc(ctx, requestsView) {
  const { state } = ctx;
  const me = () => state.session?.employee_id;
  const isManager = () => ctx.isManager();

  /* ---------------------------------------------------------------- overview */
  async function overview() {
    const today = todayStr(), cm = currentMonth();
    const hasEmp = !!me();
    const [sum, staff, mineNow, mineNext, reqs, notes] = await Promise.all([
      get("/summary" + qs({ month: state.month })), ctx.loadStaff(),
      hasEmp ? get("/my-assignments" + qs({ month: cm })) : [], hasEmp ? get("/my-assignments" + qs({ month: addMonths(cm, 1) })) : [],
      get("/requests"), get("/notifications"),
    ]);
    state.summary = sum;
    const stOf = (a) => staff.st.get(a.shift_type_id);
    const upcoming = [...mineNow, ...mineNext].filter((a) => a.day >= today);
    const next = upcoming[0];
    const name = firstName(state.session.name || state.session.username);
    const hero = h`<div class="hero">
      <div><p class="muted">${fmtDateLong(today)}</p><h2>${greeting()}, ${name}! 👋</h2>
      <p>${!hasEmp ? "Adminisztrátori fiókkal vagy bejelentkezve: a konfigurációt a bal oldali Adminisztráció menüben éred el."
        : next ? h`Következő műszakod: <b>${fmtDateLong(next.day)}</b> · ${stOf(next)?.name || next.shift} · ${next.position}${next.published ? "" : h` ${pill("tervezet", "wait")}`}`
        : "Nincs előtted álló műszakod a következő két hónapban."}</p></div>
      ${next ? h`<div class="hero-shift">${shiftChip(stOf(next), "lg")}<div><b>${next.day === today ? "Ma" : daysUntil(next.day) === 1 ? "Holnap" : daysUntil(next.day) + " nap múlva"}</b><small>${next.position}</small></div></div>` : ""}</div>`;

    const link = (label, page, cls = "") => h`<li class="${cls}">${btn(label, { action: "go", data: { page }, tone: "link" })}</li>`;
    const todos = [];
    if (isManager()) {
      if (sum.awaiting_handovers) todos.push(link(`${sum.awaiting_handovers} műszakátadás vár jóváhagyásra`, "kerelmek", "urgent"));
      if (sum.pending_requests) todos.push(link(`${sum.pending_requests} kérelem vár elbírálásra`, "kerelmek", "urgent"));
      if (!sum.month.published) todos.push(h`<li>A(z) ${fmtMonth(state.month)} beosztás ${sum.month.approved ? pill("jóváhagyva", "good") : pill("tervezet", "wait")} – ${btn("megnyitás", { action: "go", data: { page: "beosztas" }, tone: "link" })}</li>`);
      todos.push(link(`${sum.wishes_submitted_count} / ${sum.active_employees} munkatárs adta le a ${fmtMonth(state.month)} havi igényét`, "igenyek"));
      if (sum.broken_devices) todos.push(link(`${sum.broken_devices} eszköz hibás`, "eszkozok"));
    }
    if (hasEmp && !sum.month.published && !sum.wishes_submitted) todos.push(link(`Add le a ${fmtMonth(state.month)} havi beosztásigényedet`, "igenyeim", "urgent"));
    if (sum.unacknowledged) todos.push(link(`${sum.unacknowledged} dokumentum vár tudomásulvételre`, "eljarasrend"));
    if (sum.upcoming_deadline) {
      const d = daysUntil(sum.upcoming_deadline.deadline);
      todos.push(h`<li class="${d <= 3 ? "urgent" : ""}">A(z) <b>${fmtMonth(sum.upcoming_deadline.month)}</b> havi igényleadási határidő: ${fmtDate(sum.upcoming_deadline.deadline)} (${d === 0 ? "ma" : d + " nap múlva"})</li>`);
    }
    if (sum.open_offers && hasEmp) todos.push(link(`${sum.open_offers} felajánlott műszak a Műszakpiacon`, "muszakpiac"));
    if (sum.unread) todos.push(link(`${sum.unread} olvasatlan értesítés`, "ertesitesek"));
    const todoPanel = panel({ title: "Teendők", body: todos.length ? h`<ul class="todo">${todos}</ul>` : emptyState({ ico: "🎉", title: "Minden rendben", text: "Nincs teendőd." }) });
    const shiftsPanel = hasEmp ? panel({
      title: "Következő műszakjaim",
      actions: h`${upcoming.some((a) => a.published) ? h`<a class="btn ghost sm" href="${icsUrl({ start: today })}" download title="Minden következő publikált műszak egy fájlban (Apple Naptár; Google Naptárba importálható)">📆 Összes (.ics)</a>` : ""}${btn("Beosztás", { action: "go", data: { page: isManager() ? "beosztasom" : "beosztas" }, small: true })}`,
      body: upcoming.length ? h`<ul class="shift-list">${upcoming.slice(0, 6).map((a) => h`<li>${shiftChip(stOf(a))}<div><b>${fmtDateLong(a.day)}</b><small class="muted">${stOf(a)?.name || a.shift} · ${a.start_at.slice(11, 16)}–${a.end_at.slice(11, 16)} · ${a.position}</small></div>${a.published ? "" : pill("tervezet", "wait")}${a.offered ? pill("felajánlva", "") : ""}
          ${a.published ? h`<span class="export-links"><a class="btn ghost sm" href="${gcalUrl({ ...a, shift_name: stOf(a)?.name })}" target="_blank" rel="noopener" title="Hozzáadás a Google Naptárhoz" aria-label="${fmtDate(a.day)} műszak hozzáadása a Google Naptárhoz">Google</a><a class="btn ghost sm" href="${icsUrl({ id: a.id })}" download title="Apple Naptár (.ics)" aria-label="${fmtDate(a.day)} műszak letöltése Apple Naptárhoz">Apple</a></span>` : ""}</li>`)}</ul>`
        : emptyState({ ico: "🛋️", title: "Nincs közelgő műszakod" }),
    }) : "";
    const notesPanel = hasEmp ? panel({
      title: "Legutóbbi értesítések", actions: btn("Összes", { action: "go", data: { page: "ertesitesek" }, small: true }),
      body: notes.length ? h`<ul class="feed">${notes.slice(0, 4).map((n) => h`<li class="${n.read ? "" : "unread"}"><span class="dot" aria-hidden="true"></span><div><p>${n.text}</p><small class="muted" title="${fmtDateTime(n.created)}">${relTime(n.created)}</small></div></li>`)}</ul>` : emptyState({ ico: "📭", title: "Nincs értesítésed" }),
    }) : "";
    const f = sum.my_frame;
    const myStats = hasEmp ? h`
      ${stat({ label: "Tervezett óráim", value: raw(`${fmtHours(f.planned).replace(" ó", "")}<small> / ${fmtHours(f.target)}</small>`), detail: progress(f.planned, f.target, { label: false }), ico: "⏱️" })}
      ${stat({ label: "Műszakjaim", value: sum.my_shifts, detail: fmtMonth(state.month) + (sum.month.published ? "" : " · tervezet"), ico: "📅", action: "beosztas" })}
      ${stat({ label: "Beosztásigény", value: sum.wishes_submitted ? "Leadva" : "Hiányzik", detail: fmtMonth(state.month), ico: "🗓️", tone: sum.wishes_submitted ? "" : "accent", action: "igenyeim" })}` : "";

    if (!isManager()) {
      const mine = reqs.filter((r) => r.employee_id === me() && ["pending", "awaiting_approval"].includes(r.status) && r.kind !== "idea");
      return h`${hero}<div class="stats">${myStats}
        ${stat({ label: "Nyitott kérelmeim", value: sum.my_pending, detail: "elbírálásra vár", ico: "📝", action: "kerelmek" })}
      </div><div class="grid-2">${shiftsPanel}${todoPanel}</div><div class="grid-2">${panel({
        title: "Nyitott kérelmeim", actions: btn("Új kérelem", { action: "new-request", tone: "secondary", small: true, ico: "+" }),
        body: mine.length ? h`<ul class="shift-list">${mine.slice(0, 5).map((r) => h`<li><span class="kind-ico">${KINDS[r.kind]?.ico}</span><div><b>${KINDS[r.kind]?.label}</b><small class="muted">${fmtRange(r.day, r.end_day)}</small></div>${statusPill(r.status)}</li>`)}</ul>` : emptyState({ ico: "✨", title: "Nincs nyitott kérelmed" }),
      })}${notesPanel}</div>`;
    }
    const pending = reqs.filter((r) => (r.status === "pending" && APPROVABLE.includes(r.kind) && r.kind !== "idea") || r.status === "awaiting_approval");
    return h`${hero}<div class="stats">
      ${stat({ label: "Aktív munkatársak", value: sum.active_employees, detail: "fiktív tesztadatok", ico: "👥", action: "munkatarsak" })}
      ${stat({ label: "Beosztott műszakok", value: sum.assignments, detail: fmtMonth(state.month), ico: "📅", action: "beosztas" })}
      ${stat({ label: "Elbírálásra vár", value: sum.pending_requests, detail: "kérelem és átadás", ico: "📝", tone: sum.pending_requests ? "accent" : "", action: "kerelmek" })}
      ${stat({ label: "Hónap állapota", value: sum.month.published ? "Publikálva" : sum.month.approved ? "Jóváhagyva" : "Tervezet", detail: sum.month.deadline ? "Igényleadás: " + fmtDate(sum.month.deadline) : "Nincs határidő", ico: sum.month.published ? "✅" : "✏️", action: "dashboard" })}
      ${myStats}
    </div><div class="grid-2 wide-left">${panel({
      title: "Elbírálásra váró kérelmek", subtitle: pending.length > 6 ? `Az első 6 a ${pending.length}-ből` : "", actions: btn("Összes kérelem", { action: "go", data: { page: "kerelmek" }, small: true }),
      body: pending.length ? requestsView.requestRows(pending.slice(0, 6), { compact: true }) : emptyState({ ico: "🎉", title: "Minden kérelem elbírálva" }),
    })}${todoPanel}</div>${hasEmp ? h`<div class="grid-2">${shiftsPanel}${notesPanel}</div>` : ""}`;
  }

  /* ---------------------------------------------------------------- team (read view; editing is in admin) */
  const staffFilter = { q: "", status: "active", comp: "" };
  async function team() {
    const staff = await ctx.loadStaff();
    const { employees } = staff;
    return {
      html: panel({
        title: "Munkatársak", subtitle: `${employees.filter((e) => e.active).length} aktív · ${employees.filter((e) => !e.active).length} inaktív`,
        actions: ctx.isAdmin() ? btn("Kezelés", { action: "go", data: { page: "munkavallalok" }, tone: "secondary", ico: "⚙️" }) : "",
        body: h`<div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="s-q" placeholder="Keresés névre vagy munkakörre…" value="${staffFilter.q}" aria-label="Keresés"></label>
          <select id="s-status" aria-label="Állapot"><option value="active" ${raw(staffFilter.status === "active" ? "selected" : "")}>Aktívak</option><option value="inactive" ${raw(staffFilter.status === "inactive" ? "selected" : "")}>Inaktívak</option><option value="" ${raw(staffFilter.status === "" ? "selected" : "")}>Mindenki</option></select>
          <select id="s-comp" aria-label="Kompetencia"><option value="">Minden kompetencia</option>${staff.competencies.map((c) => h`<option value="${c.id}" ${raw(String(c.id) === staffFilter.comp ? "selected" : "")}>${c.name}</option>`)}</select>
          <span class="muted small" id="s-count"></span></div><div id="s-list"></div>`,
      }),
      mount(root) {
        const draw = () => {
          const list = employees.filter((e) => (matches(e.name, staffFilter.q) || matches(e.job, staffFilter.q)) && (staffFilter.status === "" || (staffFilter.status === "active") === !!e.active) && (!staffFilter.comp || e.competencies.includes(+staffFilter.comp)));
          $("#s-count", root).textContent = `${list.length} találat`;
          $("#s-list", root).innerHTML = str(list.length ? table(["Név", "Azonosító", "Kompetenciák", ...(isManager() ? ["Foglalkoztatás"] : []), "Állapot"], list.map((e) => h`<tr class="${e.active ? "" : "inactive"}">
            <td><div class="person"><span class="avatar" aria-hidden="true">${initials(e.name)}</span><div><b>${e.name}</b><small class="muted">${e.job}</small></div></div></td>
            <td><code>${e.code}</code></td><td class="wrap">${e.competencies.map((c) => compPill(staff.comp.get(c)))}</td>
            ${isManager() ? h`<td>${e.employment_pct}%${e.overtime_allowed ? "" : h` <small class="muted">· túlóra tiltva</small>`}</td>` : ""}
            <td>${pill(e.active ? "Aktív" : "Inaktív", e.active ? "good" : "")}</td></tr>`))
            : emptyState({ ico: "🔍", title: "Nincs találat", text: "Próbálj lazítani a szűrőkön." }));
        };
        $("#s-q", root).oninput = debounce((e) => { staffFilter.q = e.target.value; draw(); });
        $("#s-status", root).onchange = (e) => { staffFilter.status = e.target.value; draw(); };
        $("#s-comp", root).onchange = (e) => { staffFilter.comp = e.target.value; draw(); };
        draw();
      },
    };
  }

  /* ---------------------------------------------------------------- notifications */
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

  /* ---------------------------------------------------------------- documents */
  async function documents() {
    const ds = await get("/documents");
    const groups = new Map();
    ds.forEach((d) => { if (!groups.has(d.title)) groups.set(d.title, []); groups.get(d.title).push(d); });
    groups.forEach((v) => v.sort((a, b) => b.version - a.version));
    return panel({
      title: "Eljárásrendek és tájékoztatók", subtitle: "Az új vagy módosított dokumentumokat olvasd el és vedd tudomásul.",
      actions: isManager() ? btn("Új dokumentum", { action: "document", tone: "primary", ico: "+" }) : "",
      body: groups.size ? h`<div class="docs">${[...groups.values()].map(([d, ...old]) => h`<article class="doc ${d.acknowledged ? "" : "new"}">
        <div class="doc-head"><div><h3>${d.title}</h3><small class="muted">${pill("v" + d.version)} ${fmtDate(d.created, false)}</small></div>
        ${d.acknowledged ? pill("✓ Tudomásul vetted · " + fmtDate(d.acknowledged, false), "good") : btn("Tudomásul veszem", { action: "ack", data: { id: d.id }, tone: "primary", small: true })}</div>
        <p>${d.body}</p>
        <div class="doc-foot">${old.length ? h`<details><summary>${old.length} korábbi verzió</summary>${old.map((o) => h`<div class="old"><b>v${o.version}</b> · ${fmtDate(o.created, false)}<p>${o.body}</p></div>`)}</details>` : h`<span></span>`}
        ${isManager() ? btn("Új verzió", { action: "document", data: { title: d.title }, small: true }) : ""}</div></article>`)}</div>`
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

  /* ---------------------------------------------------------------- devices */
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
            <p>${d.note || h`<span class="muted">Nincs megjegyzés</span>`}</p>${pill(d.working ? "Működik" : "Hibás", d.working ? "good" : "bad")}${isManager() ? btn("Módosítás", { action: "device", data: { id: d.id }, small: true }) : ""}</article>`)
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
      body: h`${toggle("Működik", "working", !!d.working, "Kapcsold ki, ha az eszköz hibás vagy javításra vár.")}${textarea("Megjegyzés", "note", { value: d.note, maxlength: 300, rows: 3 })}`,
      onSubmit: (f) => put("/devices/" + d.id, { working: f.get("working") === "on", note: f.get("note") || "" }),
    });
    if (ok) { toast("Eszközállapot mentve."); ctx.refresh(); }
  }

  /* ---------------------------------------------------------------- evaluations */
  const evalFilter = { month: "", q: "" };
  async function evaluations() {
    const rs = await get("/evaluations");
    if (!isManager()) {
      const received = rs.filter((r) => r.employee_id === me() && r.author_role === "admin"), self = rs.filter((r) => r.self);
      const list = (xs, emptyText) => xs.length ? h`<div class="cards">${xs.map((r) => h`<article class="eval"><div class="eval-head"><b>${fmtMonth(r.month)}</b>${stars(r.score)}</div><p>${r.note || h`<span class="muted">Nincs szöveges értékelés.</span>`}</p>${r.self ? "" : h`<small class="muted">Értékelő: ${r.author}</small>`}</article>`)}</div>` : emptyState({ ico: "⭐", title: emptyText });
      return h`${panel({ title: "Rólam szóló értékelések", subtitle: "Csak a vezető által veled megosztott értékeléseket látod.", body: list(received, "Nincs veled megosztott vezetői értékelés") })}
        ${panel({ title: "Önértékeléseim", actions: me() ? btn("Önértékelés", { action: "evaluation", tone: "primary", ico: "+" }) : "", body: list(self, "Még nem töltöttél ki önértékelést") })}`;
    }
    const months = [...new Set(rs.map((r) => r.month))];
    const row = (r) => h`<tr><td><b>${r.employee}</b></td><td>${fmtMonth(r.month)}</td><td>${stars(r.score)}</td>
      <td>${r.author_role === "admin" ? pill("Vezetői") : pill("Önértékelés", "good")}<br><small class="muted">${r.author}</small></td>
      <td class="wrap">${r.note || h`<span class="muted">—</span>`}</td>
      <td>${r.author_role === "admin" ? h`<label class="check"><input type="checkbox" data-share="${r.id}" ${raw(r.shared ? "checked" : "")}> megosztva a dolgozóval</label>` : h`<span class="muted small">—</span>`}</td></tr>`;
    return {
      html: panel({
        title: "Értékelések", subtitle: `${rs.length} értékelés · a vezetői értékelést a dolgozó csak megosztás után látja`, actions: btn("Értékelés", { action: "evaluation", tone: "primary", ico: "+" }),
        body: h`<div class="toolbar"><select id="e-month" aria-label="Hónap"><option value="">Minden hónap</option>${months.map((m) => h`<option value="${m}" ${raw(evalFilter.month === m ? "selected" : "")}>${fmtMonth(m)}</option>`)}</select>
          <label class="search">${icon("🔍")}<input type="search" id="e-q" placeholder="Keresés névre…" value="${evalFilter.q}" aria-label="Keresés névre"></label></div><div id="e-list"></div>`,
      }),
      mount(root) {
        const draw = () => {
          const list = rs.filter((r) => (!evalFilter.month || r.month === evalFilter.month) && matches(r.employee, evalFilter.q));
          $("#e-list", root).innerHTML = str(list.length ? table(["Munkatárs", "Hónap", "Pontszám", "Típus", "Megjegyzés", "Láthatóság"], list.map(row)) : emptyState({ ico: "⭐", title: "Nincs találat" }));
          $$("[data-share]", root).forEach((cb) => (cb.onchange = async () => {
            try { await put(`/evaluations/${cb.dataset.share}/share`, { shared: cb.checked }); toast(cb.checked ? "Értékelés megosztva a dolgozóval." : "Megosztás visszavonva."); }
            catch (err) { cb.checked = !cb.checked; toast(err.message, "error"); }
          }));
        };
        $("#e-month", root).onchange = (e) => { evalFilter.month = e.target.value; draw(); };
        $("#e-q", root).oninput = debounce((e) => { evalFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }
  async function evaluationForm() {
    const { employees } = await ctx.loadStaff();
    const opts = isManager() ? employees.filter((e) => e.active).map((e) => [e.id, e.name]) : employees.filter((e) => e.id === me()).map((e) => [e.id, e.name + " (önértékelés)"]);
    const ok = await openForm({
      title: isManager() ? "Értékelés rögzítése" : "Önértékelés", subtitle: "Ugyanarra a hónapra újra mentve az előző értékelés frissül.",
      body: h`<div class="grid-fields">${select("Munkatárs", "employee_id", opts)}${input("Hónap", "month", { type: "month", value: addMonths(currentMonth(), -1), required: true })}</div>
        ${select("Pontszám", "score", SCORES, { value: 4 })}${textarea("Szöveges értékelés", "note", { maxlength: 1000, rows: 4 })}
        ${isManager() ? toggle("Megosztás a dolgozóval", "shared", false, "Csak megosztott vezetői értékelést láthat a dolgozó. Más munkatárs soha nem látja.") : ""}`,
      onSubmit: (f) => post("/evaluations", { employee_id: +f.get("employee_id"), month: f.get("month"), score: +f.get("score"), note: f.get("note") || "", shared: f.get("shared") === "on" }),
    });
    if (ok) { toast("Értékelés mentve."); ctx.refresh(); }
  }

  return {
    overview, team, notifications, documents, devices, evaluations,
    actions: {
      ack: async ({ id }) => { await post(`/documents/${id}/ack`); toast("Tudomásul vetted a dokumentumot."); ctx.refresh(); },
      document: documentForm, device: deviceForm, evaluation: evaluationForm,
      "read-all": async () => { await post("/notifications/read"); toast("Minden értesítés olvasott."); ctx.refresh(); },
      "read-one": async ({ id }) => { await post(`/notifications/${id}/read`); ctx.refresh(); },
    },
  };
}
