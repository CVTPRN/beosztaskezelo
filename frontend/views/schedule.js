// Schedule editor: month / week / day views, employee and position perspectives, drag & drop,
// live validation (server-side rule engine), locking, versions, approval and publication.
"use strict";
import { ApiError, get, post, put, patch, del } from "../api.js";
import {
  $, $$, h, raw, str, esc, btn, pill, panel, emptyState, icon, progress, input, select, textarea, toggle, toast, openForm, confirmDialog,
  todayStr, daysIn, parseDate, fmtMonth, fmtDate, fmtDateLong, fmtDateTime, relTime,
} from "../ui.js";
import {
  WEEKDAYS, shiftChip, shiftCls, qs, matches, debounce, violationList, VIOLATION_LABELS, SEVERITY, WISH_KINDS, KINDS, downloadLink,
} from "./common.js";

const wishIds = (w) => (w?.shift_type_ids?.length ? w.shift_type_ids : w?.shift_type_id ? [w.shift_type_id] : []);
const wishHas = (w, st) => w?.kind === "shift" && wishIds(w).includes(st);
const wishCodes = (w, staff, key) => wishIds(w).map((id) => staff.st.get(id)?.[key] || "?").join(key === "code" ? "/" : ", ");

export function createSchedule(ctx) {
  const { state } = ctx;
  const me = () => state.session?.employee_id;
  const filter = { q: "", comp: "", section: "", mine: false, view: "emp", week: 0, day: null, onlyIssues: false };
  let S = null; // current schedule state

  /* ------------------------------------------------------------------ data */
  async function load() {
    const staff = await ctx.loadStaff();
    const s = await get("/schedule" + qs({ month: state.month }));
    const manager = ctx.isManager();
    const issues = manager ? await get(`/schedule/${state.month}/issues`) : null;
    const byAssign = new Map(), byEmpDay = new Map();
    for (const v of issues?.violations || []) {
      if (v.assignment_id) (byAssign.get(v.assignment_id) || byAssign.set(v.assignment_id, []).get(v.assignment_id)).push(v);
      if (v.employee_id && v.day) { const k = v.employee_id + ":" + v.day; (byEmpDay.get(k) || byEmpDay.set(k, []).get(k)).push(v); }
    }
    const wishes = new Map((s.wishes || []).map((w) => [w.employee_id + ":" + w.day, w]));
    const absences = new Map((s.absences || []).map((a) => [a.employee_id + ":" + a.day, a.kind]));
    const hours = new Map((s.hours_by_employee || []).map((x) => [x.employee_id, x]));
    S = { s, staff, issues, byAssign, byEmpDay, wishes, absences, hours, edit: manager && !s.month.published, manager };
    return S;
  }

  /* ------------------------------------------------------------------ page */
  async function page() {
    await load();
    const { s, staff, manager } = S;
    const published = s.month.published;
    if (!manager && !published) return myDraftShifts();
    const stats = s.month;
    const sum = S.issues?.summary;
    const actions = manager ? h`
      ${S.edit ? h`${btn("Műszak", { action: "add-shift", ico: "+", tone: "secondary" })}` : ""}
      ${btn("Verziók", { action: "versions", ico: "🕘" })}
      ${S.edit ? btn("Zárolás", { action: "lock-menu", ico: "🔒" }) : ""}
      ${btn("Határidő", { action: "deadline", ico: "⏰" })}
      ${!published && !stats.approved ? btn("Jóváhagyás", { action: "approve", ico: "✓", tone: "secondary" }) : ""}
      ${btn(published ? "Visszaállítás tervezetre" : "Publikálás", { action: "publish", tone: published ? "ghost" : "primary", ico: published ? "↩" : "📣", disabled: published && !ctx.isAdmin() })}` : "";
    const statusPills = h`${pill(published ? "Publikálva" : stats.approved ? "Jóváhagyva (publikálásra kész)" : "Tervezet", published ? "good" : stats.approved ? "info" : "wait")}
      ${sum ? h` ${pill(`${sum.rule_violations} szabálysértés`, sum.rule_violations ? "bad" : "good")} ${pill(`${sum.shortages} létszámhiány`, sum.shortages ? "bad" : "good")} ${sum.soft ? pill(`${sum.soft} ajánlás`, "wait") : ""}` : ""}`;
    const views = [["emp", "Munkatársak"], ["pos", "Pozíciók"], ["week", "Hét"], ["day", "Nap"]];
    const days = s.days;
    if (filter.day === null || !days.some((d) => d.date === filter.day)) filter.day = days.find((d) => d.date === todayStr())?.date || days[0].date;
    const weeks = Math.ceil((days.length + ((parseDate(days[0].date).getDay() + 6) % 7)) / 7);
    filter.week = Math.min(filter.week, weeks - 1);
    return {
      html: h`${panel({
        title: `Havi munkarend – ${fmtMonth(state.month)}`,
        subtitle: raw(str(h`${statusPills} · ${s.assignments.length} műszak · ${s.hours} óra${s.month.deadline ? " · igényleadási határidő: " + fmtDate(s.month.deadline) : ""}`)),
        actions,
        body: h`${published && manager ? h`<div class="notice">🔒 A publikált beosztás zárolt. Egyedi műszak a <b>műszak részleteinél</b> jóváhagyott átadással (átosztással) módosítható – ehhez nem kell tervezetre visszaállítani.</div>` : ""}
          ${stats.publish_note ? h`<div class="notice warn">${stats.publish_note}</div>` : ""}
          <div class="toolbar">
            <div class="tabs" role="tablist">${views.map(([k, l]) => h`<button role="tab" class="tab ${filter.view === k ? "active" : ""}" data-view="${k}" aria-selected="${filter.view === k}">${l}</button>`)}</div>
            <label class="search">${icon("🔍")}<input type="search" id="f-q" placeholder="Keresés névre…" value="${filter.q}" aria-label="Keresés névre"></label>
            <select id="f-comp" aria-label="Kompetencia szűrő"><option value="">Minden kompetencia</option>${staff.competencies.map((c) => h`<option value="${c.id}" ${raw(String(c.id) === filter.comp ? "selected" : "")}>${c.name}</option>`)}</select>
            <select id="f-sec" aria-label="Részleg szűrő"><option value="">Minden részleg</option>${staff.sections.map((c) => h`<option value="${c.id}" ${raw(String(c.id) === filter.section ? "selected" : "")}>${c.name}</option>`)}</select>
            ${filter.view === "week" ? h`<select id="f-week" aria-label="Hét">${Array.from({ length: weeks }, (_, i) => h`<option value="${i}" ${raw(i === filter.week ? "selected" : "")}>${i + 1}. hét</option>`)}</select>` : ""}
            ${filter.view === "day" ? h`<select id="f-day" aria-label="Nap">${days.map((d) => h`<option value="${d.date}" ${raw(d.date === filter.day ? "selected" : "")}>${fmtDate(d.date)}${d.holiday ? " · " + d.holiday : ""}</option>`)}</select>` : ""}
            ${me() ? h`<label class="check"><input type="checkbox" id="f-mine" ${raw(filter.mine ? "checked" : "")}> Csak a saját sorom</label>` : ""}
            ${manager ? h`<label class="check"><input type="checkbox" id="f-issues" ${raw(filter.onlyIssues ? "checked" : "")}> Csak hibás sorok</label>` : ""}
            <span class="muted small" id="f-count"></span>
            ${manager ? h`<span class="toolbar-end">${downloadLink(`/api/reports/${state.month}/export.xlsx`, "Excel")}${downloadLink(`/api/reports/${state.month}/schedule.pdf`, "PDF")}</span>` : ""}
          </div>
          <div id="grid-wrap"></div>
          ${legend()}`,
      })}
      ${manager ? issuesPanel() : ""}`,
      mount(root) {
        const draw = () => drawView(root);
        $$("[data-view]", root).forEach((b) => (b.onclick = () => { filter.view = b.dataset.view; ctx.refresh(); }));
        $("#f-q", root).oninput = debounce((e) => { filter.q = e.target.value; draw(); });
        $("#f-comp", root).onchange = (e) => { filter.comp = e.target.value; draw(); };
        $("#f-sec", root).onchange = (e) => { filter.section = e.target.value; draw(); };
        const w = $("#f-week", root); if (w) w.onchange = (e) => { filter.week = +e.target.value; draw(); };
        const d = $("#f-day", root); if (d) d.onchange = (e) => { filter.day = e.target.value; draw(); };
        const mine = $("#f-mine", root); if (mine) mine.onchange = (e) => { filter.mine = e.target.checked; draw(); };
        const iss = $("#f-issues", root); if (iss) iss.onchange = (e) => { filter.onlyIssues = e.target.checked; draw(); };
        const ip = $("#issue-filter", root); if (ip) ip.onchange = () => drawIssues(root);
        draw();
        drawIssues(root);
      },
    };
  }

  function legend() {
    const { staff } = S;
    return h`<div class="legend">${staff.activeShifts.map((st) => h`<span>${shiftChip(st)} ${st.name} · ${st.start_time} · ${st.duration_minutes / 60} óra</span>`)}
      <span><i class="sw today"></i> Mai nap</span><span><i class="sw weekend"></i> Hétvége / ünnep</span><span>🔒 Zárolt műszak</span>
      ${S.manager ? h`<span><i class="sw issue"></i> Szabálysértés</span><span class="wish-mark off">✕</span> nem kér munkát <span class="wish-mark leave">🌴</span> szabadságigény <span class="wish-mark shift">N/É</span> megjelölt műszak(ok)` : ""}
      ${S.edit ? h`<span><b>+</b> üres cellára kattintva új műszak · a műszakok húzással áthelyezhetők</span>` : ""}</div>`;
  }

  async function myDraftShifts() {
    const mine = await get("/my-assignments" + qs({ month: state.month }));
    return h`<div class="notice big"><b>📝 A(z) ${fmtMonth(state.month)} beosztás még tervezet.</b><br>A teljes beosztást a publikálás után látod. Addig a saját tervezett műszakjaidat itt találod.</div>
      ${panel({
        title: "Saját tervezett műszakjaim", subtitle: `${mine.length} műszak · ${mine.reduce((a, x) => a + x.hours, 0)} óra`,
        actions: btn("Beosztásigény leadása", { action: "go", data: { page: "igenyeim" }, tone: "secondary", ico: "🗓️" }),
        body: mine.length ? h`<div class="table-wrap"><table><thead><tr><th>Nap</th><th>Műszak</th><th>Pozíció</th><th></th></tr></thead><tbody>${mine.map((a) => h`<tr><td><b>${fmtDateLong(a.day)}</b></td><td>${shiftChip(S.staff.st.get(a.shift_type_id))} ${S.staff.st.get(a.shift_type_id)?.name}</td><td>${a.position}${a.station ? " · " + a.station : ""}</td><td class="right">${a.offered ? pill("Felajánlva") : a.day >= todayStr() ? btn("Felajánlom", { action: "new-request", data: { kind: "offer", assignment: a.id }, small: true, ico: "🤝" }) : ""}</td></tr>`)}</tbody></table></div>`
          : emptyState({ ico: "🛋️", title: "Ebben a hónapban még nincs tervezett műszakod" }),
      })}`;
  }

  /* ------------------------------------------------------------------ helpers */
  const dayCls = (d) => [d.weekend || d.holiday ? "weekend" : "", d.date === todayStr() ? "today" : ""].join(" ");
  function visibleEmployees() {
    const { s, staff } = S;
    const withShifts = new Set(s.assignments.map((a) => a.employee_id));
    const secComp = filter.section ? new Set(staff.positions.filter((p) => String(p.section_id) === filter.section).map((p) => p.competency_id)) : null;
    const comp = filter.comp ? +filter.comp : null;
    return staff.employees.filter((e) => (e.active || withShifts.has(e.id)) && matches(e.name, filter.q)
        && (!comp || e.competencies.includes(comp)) && (!secComp || e.competencies.some((c) => secComp.has(c)))
        && (!filter.mine || e.id === me())
        && (!filter.onlyIssues || [...S.byEmpDay.keys()].some((k) => k.startsWith(e.id + ":")) || s.assignments.some((a) => a.employee_id === e.id && S.byAssign.has(a.id))))
      .sort((a, b) => (b.id === me()) - (a.id === me()) || a.name.localeCompare(b.name, "hu"));
  }
  function slotCoverage(dayDate) {
    const cov = (S.s.coverage || []).filter((c) => c.day === dayDate && c.min > 0);
    return { met: cov.filter((c) => c.count >= c.min).length, total: cov.length, missing: cov.reduce((a, c) => a + Math.max(0, c.min - c.count), 0) };
  }

  function drawView(root) {
    const wrap = $("#grid-wrap", root), counter = $("#f-count", root);
    if (filter.view === "pos") return drawPositions(wrap, counter);
    if (filter.view === "day") return drawDay(wrap, counter);
    let days = S.s.days;
    if (filter.view === "week") {
      const offset = (parseDate(days[0].date).getDay() + 6) % 7;
      days = days.filter((d, i) => Math.floor((i + offset) / 7) === filter.week);
    }
    drawEmployees(wrap, counter, days, filter.view === "week");
  }

  /* ------------------------------------------------------------------ employee grid */
  function drawEmployees(wrap, counter, days, wide) {
    const { s, staff } = S;
    const list = visibleEmployees();
    counter.textContent = `${list.length} munkatárs`;
    const byKey = new Map(s.assignments.map((a) => [a.employee_id + ":" + a.day, a]));
    const cell = (e, d) => {
      const a = byKey.get(e.id + ":" + d.date);
      const key = e.id + ":" + d.date;
      if (a) {
        const st = staff.st.get(a.shift_type_id);
        const bad = (S.byAssign.get(a.id) || []).filter((v) => v.severity === "hard");
        const soft = (S.byAssign.get(a.id) || []).length && !bad.length;
        const tip = `${fmtDate(a.day)} · ${st?.name} · ${a.position}${a.station ? " (" + a.station + ")" : ""}${a.locked ? " · zárolt" : ""}${bad.length ? " · ⚠ " + bad.map((v) => v.message).join(" | ") : ""}`;
        return h`<td class="${dayCls(d)}" data-emp="${e.id}" data-day="${d.date}"><button class="shift ${shiftCls(st)}${bad.length ? " issue" : soft ? " warnish" : ""}${a.locked ? " locked" : ""}${wide ? " wide" : ""}" data-action="shift-detail" data-id="${a.id}" title="${tip}" ${raw(S.edit && !a.locked ? 'draggable="true"' : "")}>${st?.code}<small>${wide ? a.position : a.position_code}</small></button></td>`;
      }
      const absence = S.absences.get(key);
      const wish = S.wishes.get(key);
      const dayIssue = (S.byEmpDay.get(key) || []).some((v) => v.severity === "hard");
      const mark = absence ? h`<span class="abs-mark" title="${KINDS[absence]?.label || absence} (jóváhagyva)">${KINDS[absence]?.ico || "⛔"}</span>`
        : wish ? h`<span class="wish-mark ${wish.kind}" title="Igény: ${wish.kind === "shift" ? "megjelölt műszak – " + wishCodes(wish, staff, "name") : WISH_KINDS[wish.kind]?.label}">${wish.kind === "shift" ? wishCodes(wish, staff, "code") : WISH_KINDS[wish.kind]?.ico}</span>` : "";
      const add = S.edit && e.active && !absence ? h`<button class="add" data-action="add-shift" data-emp="${e.id}" data-day="${d.date}" aria-label="Műszak hozzáadása: ${e.name}, ${fmtDate(d.date)}">+</button>` : "";
      return h`<td class="${dayCls(d)}${absence ? " absent" : ""}${dayIssue ? " issue-cell" : ""}" data-emp="${e.id}" data-day="${d.date}">${mark}${add}</td>`;
    };
    const hoursCell = (e) => {
      const x = S.hours.get(e.id);
      if (!x) return "";
      return h`<div class="emp-hours" title="Tervezett ${x.planned} / tervezendő ${x.target} óra${x.overtime ? `, túlóra ${x.overtime}` : ""}${x.carry_in ? `, áthozott ${x.carry_in}` : ""}">${progress(x.planned, Math.max(x.target, 1), { label: false })}<span>${x.planned}/${x.target}</span></div>`;
    };
    const body = list.map((e) => h`<tr class="${e.id === me() ? "mine" : ""}${e.active ? "" : " inactive"}">
      <th scope="row"><div class="emp-cell"><div class="emp"><b>${e.name}${e.id === me() ? " (én)" : ""}</b><small>${e.job}${e.active ? "" : " · inaktív"}${e.employment_pct && e.employment_pct < 100 ? ` · ${e.employment_pct}%` : ""}</small>${S.manager ? hoursCell(e) : ""}</div></div></th>
      ${days.map((d) => cell(e, d))}</tr>`);
    const foot = S.manager ? h`<tr class="coverage"><th scope="row">Minimumlétszám teljesülése</th>${days.map((d) => {
      const c = slotCoverage(d.date), pct = c.total ? c.met / c.total : 1;
      return h`<td class="${dayCls(d)}"><span class="cov ${pct >= 1 ? "good" : pct >= 0.85 ? "wait" : "bad"}" title="${c.met}/${c.total} műszak-pozíció teljesíti a minimumot; hiányzó fő: ${c.missing}">${c.missing ? "−" + c.missing : "✓"}</span></td>`;
    })}</tr>` : "";
    wrap.innerHTML = str(list.length ? h`<div class="schedule table-wrap ${wide ? "wide" : ""}" id="grid"><table><thead><tr><th scope="col">Munkatárs ${S.manager ? h`<small class="muted">óra / keret</small>` : ""}</th>${days.map((d) => h`<th scope="col" class="${dayCls(d)}" title="${d.holiday || ""}"><span>${parseDate(d.date).getDate()}</span><small>${WEEKDAYS[parseDate(d.date).getDay()]}${d.holiday ? " 🎉" : ""}</small></th>`)}</tr></thead><tbody>${body}</tbody><tfoot>${foot}</tfoot></table></div>`
      : emptyState({ ico: "🔍", title: "Nincs a szűrésnek megfelelő munkatárs", text: "Próbálj lazítani a szűrőkön." }));
    const grid = $("#grid", wrap);
    if (!grid) return;
    const todayTh = $("th.today", grid);
    if (todayTh && !wide) grid.scrollLeft = Math.max(0, todayTh.offsetLeft - 280);
    if (S.edit) enableDrag(grid);
  }

  function enableDrag(grid) {
    let dragId = null;
    grid.addEventListener("dragstart", (e) => {
      const b = e.target.closest("button.shift[draggable]");
      if (!b) return;
      dragId = +b.dataset.id;
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData("text/plain", String(dragId));
      b.classList.add("dragging");
    });
    grid.addEventListener("dragend", (e) => { e.target.closest?.("button.shift")?.classList.remove("dragging"); $$(".drop-ok", grid).forEach((x) => x.classList.remove("drop-ok")); });
    grid.addEventListener("dragover", (e) => {
      const td = e.target.closest("td[data-emp]");
      if (!td || dragId === null) return;
      e.preventDefault();
      $$(".drop-ok", grid).forEach((x) => x !== td && x.classList.remove("drop-ok"));
      td.classList.add("drop-ok");
    });
    grid.addEventListener("drop", async (e) => {
      const td = e.target.closest("td[data-emp]");
      if (!td || dragId === null) return;
      e.preventDefault();
      const id = dragId; dragId = null;
      const a = S.s.assignments.find((x) => x.id === id);
      if (!a || (String(a.employee_id) === td.dataset.emp && a.day === td.dataset.day)) return;
      try {
        const r = await patch(`/assignments/${id}`, { employee_id: +td.dataset.emp, day: td.dataset.day });
        toast(r.warnings?.length ? `Áthelyezve – figyelmeztetés: ${r.warnings[0].message}` : "Műszak áthelyezve.", r.warnings?.length ? "info" : "success");
        ctx.refresh();
      } catch (err) { showViolation(err); }
    });
  }

  function showViolation(err) {
    const vs = err.data?.violations;
    toast(vs?.length ? `${VIOLATION_LABELS[vs[0].code] || "Szabálysértés"}: ${vs[0].message}` : err.message, "error", 9000);
  }

  /* ------------------------------------------------------------------ position view */
  function drawPositions(wrap, counter) {
    const { s, staff } = S;
    const days = s.days;
    const cov = new Map((s.coverage || []).map((c) => [`${c.day}:${c.shift_type_id}:${c.position_id}`, c]));
    const names = new Map();
    for (const a of s.assignments) { const k = `${a.day}:${a.shift_type_id}:${a.position_id}`; (names.get(k) || names.set(k, []).get(k)).push(a.employee); }
    const positions = staff.activePositions.filter((p) => (!filter.section || String(p.section_id) === filter.section) && (!filter.comp || String(p.competency_id) === filter.comp) && matches(p.name, filter.q));
    counter.textContent = `${positions.length} pozíció`;
    const rows = [];
    for (const p of positions) for (const st of staff.activeShifts) {
      rows.push(h`<tr><th scope="row"><div class="emp"><b>${shiftChip(st)} ${p.name}</b><small>${staff.sec.get(p.section_id)?.name} · min ${p.default_min} / max ${p.default_max}</small></div></th>${days.map((d) => {
        const k = `${d.date}:${st.id}:${p.id}`, c = cov.get(k), n = c?.count || 0;
        if (!c) return h`<td class="${dayCls(d)}">·</td>`;
        const tone = n < c.min ? "bad" : n > c.max ? "bad" : n === c.max ? "good" : "good";
        return h`<td class="${dayCls(d)}"><button class="cov-btn ${tone}" data-action="slot" data-day="${d.date}" data-st="${st.id}" data-pos="${p.id}" title="${(names.get(k) || []).join(", ") || "nincs beosztva"} (min ${c.min}, max ${c.max})">${n}<small>/${c.min}${c.max !== c.min ? "–" + c.max : ""}</small></button></td>`;
      })}</tr>`);
    }
    wrap.innerHTML = str(h`<div class="schedule table-wrap" id="grid"><table><thead><tr><th scope="col">Pozíció / műszak</th>${days.map((d) => h`<th scope="col" class="${dayCls(d)}"><span>${parseDate(d.date).getDate()}</span><small>${WEEKDAYS[parseDate(d.date).getDay()]}</small></th>`)}</tr></thead><tbody>${rows}</tbody></table></div>`);
  }

  /* ------------------------------------------------------------------ day view */
  function drawDay(wrap, counter) {
    const { s, staff } = S;
    const day = filter.day;
    const cov = new Map((s.coverage || []).filter((c) => c.day === day).map((c) => [`${c.shift_type_id}:${c.position_id}`, c]));
    const list = s.assignments.filter((a) => a.day === day);
    counter.textContent = `${list.length} műszak ezen a napon`;
    const di = s.days.find((d) => d.date === day);
    wrap.innerHTML = str(h`<h3 class="day-title">${fmtDateLong(day)}${di?.holiday ? h` ${pill(di.holiday, "info")}` : ""}</h3><div class="day-columns">${staff.activeShifts.map((st) => h`<section class="day-col ${shiftCls(st)}">
      <h4>${shiftChip(st)} ${st.name} <small class="muted">${st.start_time} · ${st.duration_minutes / 60} óra</small></h4>
      ${staff.sections.filter((sec) => sec.active && (!filter.section || String(sec.id) === filter.section)).map((sec) => {
        const ps = staff.activePositions.filter((p) => p.section_id === sec.id);
        if (!ps.length) return "";
        return h`<div class="day-sec"><h5 style="--c:${sec.color}">${sec.name}</h5>${ps.map((p) => {
          const c = cov.get(`${st.id}:${p.id}`);
          if (!c) return "";
          const people = list.filter((a) => a.position_id === p.id && a.shift_type_id === st.id);
          return h`<div class="day-slot ${c.count < c.min ? "short" : ""}"><div class="slot-head"><b>${p.name}</b><span class="cov ${c.count < c.min || c.count > c.max ? "bad" : "good"}">${c.count}/${c.min}${c.max !== c.min ? "–" + c.max : ""}</span></div>
            <div class="slot-people">${people.map((a) => h`<button class="person-chip${a.locked ? " locked" : ""}${(S.byAssign.get(a.id) || []).some((v) => v.severity === "hard") ? " issue" : ""}" data-action="shift-detail" data-id="${a.id}">${a.employee}${a.station && p.stations.length > 1 ? h` <small>${a.station}</small>` : ""}</button>`)}
            ${S.edit && c.count < c.max ? h`<button class="person-chip add-chip" data-action="slot" data-day="${day}" data-st="${st.id}" data-pos="${p.id}">+ beosztás</button>` : ""}</div></div>`;
        })}</div>`;
      })}</section>`)}</div>`);
  }

  /* ------------------------------------------------------------------ issues */
  function issuesPanel() {
    const sum = S.issues.summary;
    return panel({
      title: "Ellenőrzés – szabályok és létszám", subtitle: "A szerveroldali szabálymotor eredménye a jelenlegi beosztásra (minden módosítás után frissül).",
      actions: h`<select id="issue-filter" aria-label="Szűrés"><option value="">Minden probléma (${S.issues.violations.length})</option>${Object.entries(sum.codes).map(([k, n]) => h`<option value="${k}">${VIOLATION_LABELS[k] || k} (${n})</option>`)}</select>`,
      body: h`<div id="issue-list"></div>`, cls: "issues-panel",
    });
  }
  function drawIssues(root) {
    const box = $("#issue-list", root);
    if (!box) return;
    const code = $("#issue-filter", root)?.value || "";
    const vs = S.issues.violations.filter((v) => !code || v.code === code);
    box.innerHTML = str(vs.length ? h`<div class="table-wrap issues"><table><thead><tr><th>Súlyosság</th><th>Típus</th><th>Leírás</th><th></th></tr></thead><tbody>${vs.slice(0, 300).map((v) => h`<tr><td>${pill(...SEVERITY[v.severity])}</td><td>${VIOLATION_LABELS[v.code] || v.code}</td><td class="wrap">${v.message}</td><td class="right">${v.assignment_id ? btn("Megnyitás", { action: "shift-detail", data: { id: v.assignment_id }, small: true }) : v.day && v.position_id ? btn("Kitöltés", { action: "slot", data: { day: v.day, st: v.shift_type_id, pos: v.position_id }, small: true, disabled: !S.edit }) : ""}</td></tr>`)}</tbody></table></div>${vs.length > 300 ? h`<p class="muted small">Az első 300 tétel látható a ${vs.length}-ből.</p>` : ""}`
      : emptyState({ ico: "✅", title: "Nincs probléma", text: "A beosztás minden kötelező szabálynak és minimumlétszámnak megfelel." }));
  }

  /* ------------------------------------------------------------------ dialogs */
  function eligiblePositions(e) {
    return S.staff.activePositions.filter((p) => e?.competencies.includes(p.competency_id));
  }

  async function addShift({ emp, day, pos, st } = {}) {
    if (!S) await load();
    const { staff } = S;
    const active = staff.employees.filter((e) => e.active).sort((a, b) => a.name.localeCompare(b.name, "hu"));
    const first = `${state.month}-01`, last = `${state.month}-${String(daysIn(state.month)).padStart(2, "0")}`;
    const ok = await openForm({
      title: "Új műszak", subtitle: "A szerver ellenőrzi a kompetenciát, létszámot, órakeretet, túlóra-vállalást, távollétet és a pihenőidőt.",
      body: h`<div class="grid-fields">${input("Nap", "day", { type: "date", value: day || first, min: first, max: last, required: true })}
        ${select("Munkatárs", "employee_id", active.map((e) => [e.id, e.name]), { value: emp || active[0]?.id, required: true })}</div>
        <p class="hint" id="emp-hours"></p>
        <div class="grid-fields">${select("Pozíció", "position_id", [], { required: true, hint: "Csak a munkatárs kompetenciáinak megfelelő pozíciók." })}${select("Munkahely", "station", [])}</div>
        <fieldset class="chips"><legend>Műszak</legend>${staff.activeShifts.map((s, i) => h`<label class="chip"><input type="radio" name="shift_type_id" value="${s.id}" ${raw((st ? +st === s.id : i === 0) ? "checked" : "")}><span>${shiftChip(s)} ${s.name} · ${s.duration_minutes / 60} ó</span></label>`)}</fieldset>
        ${toggle("Zárolt műszak", "locked", false, "Az automatikus újragenerálás nem módosítja.")}
        ${textarea("Megjegyzés (opcionális)", "note", { maxlength: 300, rows: 2 })}<div id="check-box"></div>`,
      onMount(form) {
        const empSel = form.elements.employee_id, posSel = form.elements.position_id, stationSel = form.elements.station;
        if (emp) empSel.value = emp;
        const syncStations = () => { const p = staff.pos.get(+posSel.value); stationSel.innerHTML = (p?.stations || []).map((x) => `<option>${esc(x)}</option>`).join(""); stationSel.closest(".field").hidden = !p || p.stations.length < 2; };
        const sync = () => {
          const e = staff.emp.get(+empSel.value);
          const opts = eligiblePositions(e);
          posSel.innerHTML = opts.length ? opts.map((p) => `<option value="${p.id}">${esc(p.name)} (${esc(staff.sec.get(p.section_id)?.name || "")})</option>`).join("") : `<option value="">Nincs megfelelő kompetencia</option>`;
          if (pos && opts.some((p) => p.id === +pos)) posSel.value = pos;
          syncStations();
          const x = S.hours.get(e?.id);
          $("#emp-hours", form).innerHTML = x ? str(h`Ebben a hónapban: <b>${x.planned} / ${x.target}</b> óra tervezve${x.overtime_cap ? ` · vállalt túlóra: ${x.overtime_cap} ó` : " · túlórát nem vállalt"}.`) : "";
        };
        empSel.onchange = sync; posSel.onchange = syncStations; sync();
      },
      onSubmit: async (f) => {
        const r = await post("/assignments", { day: f.get("day"), employee_id: +f.get("employee_id"), position_id: +f.get("position_id"), shift_type_id: +f.get("shift_type_id"), station: f.get("station") || null, note: f.get("note") || "", locked: f.get("locked") === "on" });
        if (r.warnings?.length) toast("Mentve, figyelmeztetéssel: " + r.warnings[0].message, "info", 7000);
        return r;
      },
    });
    if (ok) { toast("Műszak hozzáadva."); ctx.refresh(); }
  }

  async function slot({ day, st, pos }) {
    if (!S) await load();
    const { staff, s } = S;
    const p = staff.pos.get(+pos), shift = staff.st.get(+st);
    const here = s.assignments.filter((a) => a.day === day && a.position_id === +pos && a.shift_type_id === +st);
    const busy = new Set(s.assignments.filter((a) => a.day === day).map((a) => a.employee_id));
    const cands = staff.employees.filter((e) => e.active && e.competencies.includes(p.competency_id) && !busy.has(e.id) && !S.absences.has(e.id + ":" + day))
      .map((e) => ({ e, h: S.hours.get(e.id), wish: S.wishes.get(e.id + ":" + day) }))
      .sort((a, b) => (wishHas(b.wish, +st) - wishHas(a.wish, +st)) || ((a.wish?.kind === "off" || a.wish?.kind === "leave") - (b.wish?.kind === "off" || b.wish?.kind === "leave")) || ((a.h?.planned - a.h?.target) - (b.h?.planned - b.h?.target)));
    const ok = await openForm({
      title: `${p.name} · ${shift.name}`, subtitle: fmtDateLong(day), wide: true,
      body: h`<p><b>Beosztva:</b> ${here.length ? here.map((a) => a.employee).join(", ") : "senki"}</p>
        ${S.edit ? h`${select("Munkatárs hozzáadása", "employee_id", cands.map(({ e, h: x, wish }) => [e.id, `${e.name} – ${x ? `${x.planned}/${x.target} ó` : ""}${wish ? " · igény: " + (wish.kind === "shift" ? wishCodes(wish, staff, "code") : WISH_KINDS[wish.kind].label) : ""}`]), { hint: "Rendezés: megjelölt műszak elöl, a legkevesebb tervezett órával rendelkezők előbb; aki nem kért munkát, hátul." })}
          ${p.stations.length > 1 ? select("Munkahely", "station", p.stations.map((x) => [x, x])) : ""}` : h`<p class="muted">A hónap nem szerkeszthető.</p>`}`,
      submitLabel: S.edit && cands.length ? "Beosztás" : null, cancelLabel: "Bezárás",
      onSubmit: (f) => post("/assignments", { day, employee_id: +f.get("employee_id"), position_id: +pos, shift_type_id: +st, station: f.get("station") || null }),
    });
    if (ok) { toast("Beosztva."); ctx.refresh(); }
  }

  async function shiftDetail({ id }) {
    if (!S) await load();
    const a = S.s.assignments.find((x) => x.id === +id);
    if (!a) return;
    const { staff } = S;
    const st = staff.st.get(a.shift_type_id);
    const vs = S.byAssign.get(a.id) || [];
    const published = S.s.month.published;
    const e = staff.emp.get(a.employee_id);
    const others = staff.employees.filter((x) => x.active && x.id !== a.employee_id && x.competencies.includes(staff.pos.get(a.position_id)?.competency_id));
    const mode = await openForm({
      title: "Műszak részletei", subtitle: fmtDateLong(a.day), wide: true,
      body: h`<dl class="details">
        <dt>Munkatárs</dt><dd>${a.employee}</dd><dt>Műszak</dt><dd>${shiftChip(st)} ${st?.name} · ${fmtDateTime(a.start_at)} – ${fmtDateTime(a.end_at)} (${a.hours} óra)</dd>
        <dt>Pozíció</dt><dd>${a.position}${a.station ? " · " + a.station : ""}</dd><dt>Forrás</dt><dd>${{ manual: "kézi", generator: "automatikus generálás", handover: "műszakátadás", swap: "műszakcsere" }[a.source] || a.source}${a.locked ? " · 🔒 zárolt" : ""}</dd>
        <dt>Megjegyzés</dt><dd>${a.note || "—"}</dd></dl>
        ${vs.length ? h`<div class="notice warn">${violationList(vs)}</div>` : ""}
        ${S.manager ? h`<fieldset class="detail-ops"><legend>Művelet</legend>
          ${S.edit ? h`<label class="check"><input type="radio" name="op" value="lock" checked> ${a.locked ? "Zárolás feloldása" : "Zárolás (újragenerálás nem módosítja)"}</label>
            ${a.locked ? "" : h`<label class="check"><input type="radio" name="op" value="move"> Módosítás (pozíció / műszak)</label>`}
            ${a.locked ? "" : h`<label class="check"><input type="radio" name="op" value="delete"> Törlés</label>`}` : ""}
          <label class="check"><input type="radio" name="op" value="reassign" ${raw(S.edit ? "" : "checked")}> Átosztás másik munkatársnak${published ? " (publikált hónapban jóváhagyott átadásként)" : ""}</label></fieldset>
          <div data-op="move" hidden class="grid-fields">${select("Pozíció", "position_id", eligiblePositions(e).map((p) => [p.id, p.name]), { value: a.position_id })}${select("Műszak", "shift_type_id", staff.activeShifts.map((s) => [s.id, s.name]), { value: a.shift_type_id })}</div>
          <div data-op="reassign" hidden>${select("Új munkatárs", "to_employee", others.map((x) => [x.id, `${x.name}${S.hours.get(x.id) ? ` (${S.hours.get(x.id).planned}/${S.hours.get(x.id).target} ó)` : ""}`]))}${input("Indoklás", "reason", { maxlength: 300, placeholder: "pl. betegség miatti csere" })}</div>` : ""}`,
      submitLabel: S.manager ? "Végrehajtás" : null, cancelLabel: "Bezárás",
      onMount(form) {
        const sync = () => { const op = form.querySelector("[name=op]:checked")?.value; $$("[data-op]", form).forEach((x) => (x.hidden = x.dataset.op !== op)); };
        form.onchange = sync; sync();
      },
      async onSubmit(f) {
        const op = f.get("op");
        if (op === "lock") return patch(`/assignments/${a.id}`, { locked: !a.locked }).then(() => (a.locked ? "Zárolás feloldva." : "Műszak zárolva."));
        if (op === "delete") return del(`/assignments/${a.id}`).then(() => "Műszak törölve.");
        if (op === "move") return patch(`/assignments/${a.id}`, { position_id: +f.get("position_id"), shift_type_id: +f.get("shift_type_id") }).then(() => "Műszak módosítva.");
        if (op === "reassign") return post(`/assignments/${a.id}/reassign`, { employee_id: +f.get("to_employee"), note: f.get("reason") || "" }).then((r) => `Átosztva (új verzió: v${r.version}).`);
        return false;
      },
    });
    if (typeof mode === "string") { toast(mode); ctx.refresh(); }
  }

  async function lockMenu() {
    const ok = await openForm({
      title: "Műszakok zárolása", subtitle: "A zárolt műszakokat az automatikus újragenerálás nem módosítja, kézzel csak feloldás után szerkeszthetők.",
      body: h`<label class="check"><input type="radio" name="mode" value="lock" checked> A hónap összes műszakjának zárolása</label><label class="check"><input type="radio" name="mode" value="unlock"> Minden zárolás feloldása</label>`,
      onSubmit: (f) => post(`/schedule/${state.month}/lock`, { locked: f.get("mode") === "lock" }),
    });
    if (ok) { toast(`${ok.count} műszak ${ok.count && "frissítve"}.`); ctx.refresh(); }
  }

  async function versions() {
    const vs = await get(`/schedule/${state.month}/versions`);
    const KIND = { snapshot: "Mentés", generation: "Generálás", publish: "Publikálás", handover: "Műszakátadás", swap: "Műszakcsere", restore: "Visszaállítás", approval: "Jóváhagyás" };
    const ok = await openForm({
      title: `Beosztásverziók – ${fmtMonth(state.month)}`, subtitle: "Minden generálás, jóváhagyás, publikálás és műszakátadás új verziót hoz létre.", wide: true,
      body: h`${vs.length ? h`<div class="table-wrap versions"><table><thead><tr><th>Verzió</th><th>Típus</th><th>Leírás</th><th>Szerző</th><th>Időpont</th><th></th></tr></thead><tbody>${vs.map((v) => h`<tr><td><b>v${v.number}</b></td><td>${KIND[v.kind] || v.kind}</td><td class="wrap">${v.label} <small class="muted">(${v.assignments} műszak)</small></td><td>${v.author}</td><td title="${fmtDateTime(v.created)}">${relTime(v.created)}</td><td class="right">${btn("Előnézet", { action: "version-view", data: { id: v.id }, small: true })}</td></tr>`)}</tbody></table></div>` : emptyState({ ico: "🕘", title: "Még nincs mentett verzió" })}
        ${S.manager ? input("Új kézi mentés címkéje", "label", { value: "Kézi mentés", maxlength: 200 }) : ""}`,
      submitLabel: S.manager ? "Aktuális állapot mentése" : null, cancelLabel: "Bezárás",
      onSubmit: (f) => post(`/schedule/${state.month}/versions`, { label: f.get("label") || "Kézi mentés" }),
    });
    if (ok) { toast(`Verzió mentve: v${ok.number}.`); ctx.refresh(); }
  }

  async function versionView({ id }) {
    const v = await get(`/versions/${id}`);
    const { staff } = await ctx.loadStaff().then((x) => ({ staff: x }));
    const row = (r) => h`<li>${fmtDate(r.day)} · ${staff.emp.get(r.employee_id)?.name || r.employee_id} · ${staff.st.get(r.shift_type_id)?.code} · ${staff.pos.get(r.position_id)?.name}</li>`;
    const d = v.diff_to_current;
    const ok = await openForm({
      title: `v${v.number} – ${v.label}`, subtitle: `${fmtDateTime(v.created)} · ${v.assignments} műszak`, wide: true,
      body: h`<p class="muted">Eltérés a jelenlegi állapothoz képest: <b>${d.added.length}</b> műszak azóta került be, <b>${d.removed.length}</b> azóta lett törölve/áthelyezve, <b>${d.changed.length}</b> módosult.</p>
        ${d.removed.length ? h`<details><summary>Csak ebben a verzióban (${d.removed.length})</summary><ul class="diff">${d.removed.slice(0, 200).map(row)}</ul></details>` : ""}
        ${d.added.length ? h`<details><summary>Csak a jelenlegi állapotban (${d.added.length})</summary><ul class="diff">${d.added.slice(0, 200).map(row)}</ul></details>` : ""}
        ${S?.edit ? h`<div class="notice warn">Visszaállításkor a jelenlegi állapot előbb automatikusan mentésre kerül, a verziót pedig a szerver a jelenlegi szabályokkal újraellenőrzi.</div>` : ""}`,
      submitLabel: S?.edit ? "Visszaállítás erre a verzióra" : null, cancelLabel: "Bezárás", tone: "danger-solid",
      onSubmit: () => post(`/versions/${id}/restore`),
    });
    if (ok) { toast(`Visszaállítva (új verzió: v${ok.version}).`); ctx.refresh(); }
  }

  async function approve() {
    const ok = await openForm({
      title: `Jóváhagyod a(z) ${fmtMonth(state.month)} beosztást?`, subtitle: "A szerver ellenőrzi, hogy nincs kötelező szabálysértés és minden minimumlétszám teljesül.",
      body: h`${textarea("Megjegyzés (opcionális)", "note", { maxlength: 500, rows: 2 })}
        ${ctx.isAdmin() ? h`<details><summary>Kivételes jóváhagyás hiányos beosztással (csak adminisztrátor)</summary>${textarea("Indoklás (min. 10 karakter)", "override_reason", { maxlength: 500, rows: 2, hint: "Csak létszámhiány engedhető el, kötelező munkarendi szabálysértés soha. Az auditnaplóba kerül." })}</details>` : ""}
        <div id="approve-errors"></div>`,
      submitLabel: "Jóváhagyás",
      onSubmit: async (f, form) => {
        try { return await post(`/months/${state.month}/approve`, { note: f.get("note") || "", override_reason: f.get("override_reason") || null }); }
        catch (err) { $("#approve-errors", form).innerHTML = str(violationList(err.data?.violations || [], { limit: 6 })); throw err; }
      },
    });
    if (ok) { toast("Beosztás jóváhagyva."); ctx.refresh(); }
  }

  async function publish() {
    const s = await get("/schedule" + qs({ month: state.month }));
    const pub = !s.month.published;
    if (!pub) {
      const yes = await confirmDialog({ title: "Visszaállítod tervezetre?", message: "A dolgozók addig nem látják a teljes beosztást, amíg újra nem publikálod. Műszakátadáshoz NEM szükséges visszaállítani.", confirmLabel: "Visszaállítás", danger: true });
      if (!yes) return;
      await put("/months/" + state.month, { published: false });
      toast("A beosztás újra tervezet.");
      return ctx.refresh();
    }
    const ok = await openForm({
      title: `Publikálod a(z) ${fmtMonth(state.month)} beosztást?`,
      subtitle: s.month.approved ? "A jóváhagyott beosztás publikálása." : "Publikáláskor a szerver jóváhagyja és ellenőrzi a beosztást.",
      body: h`<p>A dolgozók látni fogják a teljes beosztást, és értesítést kapnak. Publikálás után a műszakok csak jóváhagyott átadással módosíthatók, a havi óraegyenlegek rögzülnek.</p><div id="pub-errors"></div>`,
      submitLabel: "Publikálás",
      onSubmit: async (f, form) => {
        try { return await put("/months/" + state.month, { published: true }); }
        catch (err) { $("#pub-errors", form).innerHTML = str(violationList(err.data?.violations || [], { limit: 6 })); throw err; }
      },
    });
    if (ok) { toast("Beosztás publikálva, a dolgozók értesítést kaptak."); ctx.refresh(); }
  }

  async function deadline() {
    const s = await get("/schedule" + qs({ month: state.month }));
    const ok = await openForm({
      title: "Beosztásigények leadási határideje", subtitle: fmtMonth(state.month),
      body: input("Határidő", "deadline", { type: "date", value: s.month.deadline || "", hint: "Eddig a napig (bezárólag) adhatják le és módosíthatják a dolgozók a havi igényeiket. Üresen hagyva nincs határidő." }),
      onSubmit: (f) => put("/months/" + state.month, { deadline: f.get("deadline") || null }),
    });
    if (ok) { toast("Határidő mentve."); ctx.refresh(); }
  }

  return {
    page,
    actions: { "add-shift": addShift, "shift-detail": shiftDetail, slot, "lock-menu": lockMenu, versions, "version-view": versionView, approve, publish, deadline },
    renderPreviewGrid: renderPreview,
  };

  /** Read-only grid for a generation proposal (used by the generation page). */
  function renderPreview(staff, days, proposal) {
    const byKey = new Map(proposal.map((p) => [p.employee_id + ":" + p.day, p]));
    const emps = staff.employees.filter((e) => e.active).sort((a, b) => a.name.localeCompare(b.name, "hu"));
    return h`<div class="schedule table-wrap"><table><thead><tr><th>Munkatárs</th>${days.map((d) => h`<th class="${dayCls(d)}"><span>${parseDate(d.date).getDate()}</span><small>${WEEKDAYS[parseDate(d.date).getDay()]}</small></th>`)}</tr></thead>
      <tbody>${emps.map((e) => h`<tr><th scope="row"><div class="emp"><b>${e.name}</b><small>${e.job}</small></div></th>${days.map((d) => { const p = byKey.get(e.id + ":" + d.date); const st = p && staff.st.get(p.shift_type_id); return h`<td class="${dayCls(d)}">${p ? h`<span class="shift ${shiftCls(st)}" title="${staff.pos.get(p.position_id)?.name}">${st?.code}<small>${staff.pos.get(p.position_id)?.code}</small></span>` : ""}</td>`; })}</tr>`)}</tbody></table></div>`;
  }
}

export { ApiError };
