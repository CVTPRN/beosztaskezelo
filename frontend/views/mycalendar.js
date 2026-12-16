// Employee schedule calendar: weekly (default) and monthly view, own / full schedule, today highlight,
// colour-coded shifts and absences, shift details with colleagues, swap request, "changed since last
// visit" highlight and Google / Apple calendar export. On narrow screens a chronological card list
// (agenda) replaces the grid. Visibility is enforced by the server (/calendar, /assignments/{id}/details).
"use strict";
import { get, post } from "../api.js";
import { $, $$, h, raw, str, esc, btn, pill, panel, emptyState, toast, openForm, input, select, textarea,
  todayStr, toISODate, parseDate, fmtMonth, fmtDate, fmtDateLong, fmtDateTime } from "../ui.js";
import { shiftCls, KINDS, qs, matches, gcalUrl, icsUrl } from "./common.js";

const WD = ["Hétfő", "Kedd", "Szerda", "Csütörtök", "Péntek", "Szombat", "Vasárnap"];
const WD_SHORT = ["H", "K", "Sze", "Cs", "P", "Szo", "V"];
const ABS = { vacation: ["Szabadság", "🌴", "leave"], day_off: ["Szabadnap", "🛌", "dayoff"], sick: ["Betegszabadság", "🤒", "absence"], absence: ["Távollét", "🧳", "absence"] };
const addDays = (s, n) => { const d = parseDate(s); d.setDate(d.getDate() + n); return toISODate(d); };
const mondayOf = (s) => addDays(s, -((parseDate(s).getDay() + 6) % 7));
const hm = (iso) => iso.slice(11, 16);

export function createMyCalendar(ctx) {
  const { state } = ctx;
  const cal = { view: "week", scope: "mine", anchor: null };
  const me = () => state.session?.employee_id;

  function range() {
    const a = cal.anchor || todayStr();
    if (cal.view === "week") { const s = mondayOf(a); return { start: s, end: addDays(s, 6), first: s, last: addDays(s, 6) }; }
    const first = a.slice(0, 8) + "01", next = parseDate(first); next.setMonth(next.getMonth() + 1); next.setDate(0);
    const last = toISODate(next);
    return { start: mondayOf(first), end: addDays(mondayOf(last), 6), first, last };
  }
  const title = (r) => cal.view === "week"
    ? `${fmtDate(r.start, false)} – ${fmtDate(r.end, false)}`
    : fmtMonth(r.first.slice(0, 7));

  async function page() {
    if (!me() && cal.scope === "mine") cal.scope = "all";
    const staff = await ctx.loadStaff();
    if (!state.calSeen) {
      const s = await post("/calendar/seen").catch(() => ({ previous: null }));
      state.calSeen = { since: s.previous };
    }
    const since = state.calSeen.since;
    const r = range();
    const data = await get("/calendar" + qs({ start: r.start, end: r.end, scope: cal.scope }));
    const st = (id) => staff.st.get(id);
    const days = [];
    for (let d = r.start; d <= r.end; d = addDays(d, 1)) days.push(d);
    const hol = new Map(data.holidays.map((x) => [x.day, x.name]));
    const byDay = new Map(days.map((d) => [d, []]));
    for (const a of data.assignments) byDay.get(a.day)?.push(a);
    const absOn = new Map();
    for (const a of data.absences) for (let d = a.day; d <= a.end_day; d = addDays(d, 1)) if (a.status === "approved" || !absOn.has(d)) absOn.set(d, a);
    const pubAt = (day) => data.months[day.slice(0, 7)]?.published_at;
    const changed = (a) => !!(since && a.published && a.updated_at > since && a.updated_at > (pubAt(a.day) || ""));
    const newlyPublished = since ? Object.entries(data.months).filter(([, m]) => m.published_at && m.published_at > since).map(([m]) => m) : [];
    const today = todayStr();
    const inScope = (d) => d >= r.first && d <= r.last;
    const mineOn = (d) => (byDay.get(d) || []).filter((a) => a.mine);

    // ---------- pieces
    const badges = (a) => h`${a.published ? "" : pill("tervezet", "wait")}${changed(a) ? h`<span class="chg-badge" title="A legutóbbi megtekintésed óta módosult">Módosult</span>` : ""}${a.offered ? pill("csere/átadás folyamatban", "info") : ""}`;
    const shiftCard = (a, compact = false) => {
      const t = st(a.shift_type_id), cross = a.end_at.slice(0, 10) !== a.day;
      return h`<button type="button" class="ecard ${shiftCls(t)} ${changed(a) ? "changed" : ""} ${a.mine ? "mine" : ""}" data-action="cal-detail" data-id="${a.id}" style="--c:${t?.color || "#0b7a76"}"
        aria-label="${fmtDate(a.day)} ${t?.name} műszak, ${hm(a.start_at)}–${hm(a.end_at)}, ${a.position}${changed(a) ? ", módosult" : ""}">
        <span class="ecard-top"><span class="shift-chip ${shiftCls(t)}">${t?.code || "?"}</span><b>${t?.name || a.shift}</b>${compact ? "" : badges(a)}</span>
        <span class="ecard-time">🕒 ${hm(a.start_at)} – ${hm(a.end_at)}${cross ? h` <small>(+1 nap)</small>` : ""}</span>
        ${compact ? "" : h`<span class="ecard-loc">📍 ${a.location}</span>`}
        ${compact && changed(a) ? h`<span class="chg-dot" aria-hidden="true"></span>` : ""}</button>`;
    };
    const absenceChip = (d) => {
      const x = absOn.get(d);
      if (!x) return "";
      const [label, ico, cls] = ABS[x.kind] || [x.kind, "⛔", "absence"];
      return h`<span class="eabs ${cls} ${x.status === "pending" ? "pending" : ""}" title="${label}${x.status === "pending" ? " (függő kérelem)" : " (jóváhagyva)"}">${ico} ${label}${x.status === "pending" ? h` <small>függő</small>` : ""}</span>`;
    };
    const restChip = (d) => {
      const m = data.months[d.slice(0, 7)];
      return m?.published && !mineOn(d).length && !absOn.get(d) && me() ? h`<span class="erest">Pihenőnap</span>` : "";
    };
    const peopleByShift = (d) => {
      const groups = new Map();
      for (const a of byDay.get(d) || []) { if (!groups.has(a.shift_type_id)) groups.set(a.shift_type_id, []); groups.get(a.shift_type_id).push(a); }
      return [...groups].sort((x, y) => (st(x[0])?.sort_order ?? 0) - (st(y[0])?.sort_order ?? 0));
    };
    const allDay = (d, compact) => {
      const groups = peopleByShift(d);
      if (!groups.length) return data.hidden_months.includes(d.slice(0, 7)) ? h`<small class="muted">Még nem publikált</small>` : h`<small class="muted">Nincs beosztás</small>`;
      return groups.map(([sid, list]) => {
        const t = st(sid);
        if (compact) return h`<button type="button" class="ecount ${shiftCls(t)} ${list.some((a) => a.mine) ? "mine" : ""} ${list.some(changed) ? "changed" : ""}" data-action="cal-slot" data-day="${d}" data-st="${sid}" title="${t?.name}: ${list.length} fő – kattints a névsorért">${t?.code} · ${list.length} fő${list.some((a) => a.mine) ? " ★" : ""}</button>`;
        return h`<div class="egroup"><div class="egroup-head ${shiftCls(t)}"><span class="shift-chip ${shiftCls(t)}">${t?.code}</span> ${t?.name} <small>${t?.start_time} · ${list.length} fő</small></div>
          <ul class="epeople">${list.map((a) => h`<li><button type="button" class="eperson ${a.mine ? "mine" : ""} ${changed(a) ? "changed" : ""}" data-action="cal-detail" data-id="${a.id}">${a.employee}${a.mine ? " (én)" : ""}<small>${a.position}${a.station && a.station !== a.position ? " · " + a.station : ""}</small></button></li>`)}</ul></div>`;
      });
    };
    const dayHead = (d, long = false) => h`<span class="eday-num">${parseDate(d).getDate()}</span><span class="eday-wd">${long ? WD[(parseDate(d).getDay() + 6) % 7] : WD_SHORT[(parseDate(d).getDay() + 6) % 7]}</span>${hol.get(d) ? h`<span class="cal-hol" title="${hol.get(d)}">🎉 ${hol.get(d)}</span>` : ""}${d === today ? h`<span class="today-tag">Ma</span>` : ""}`;
    const dayCls = (d) => [d === today ? "today" : "", parseDate(d).getDay() % 6 === 0 || hol.get(d) ? "weekend" : "", inScope(d) ? "" : "outside", absOn.get(d) ? "has-abs " + (ABS[absOn.get(d).kind]?.[2] || "") : ""].join(" ");

    // ---------- desktop grid
    let grid;
    if (cal.view === "week") {
      grid = h`<div class="eweek">${days.map((d) => h`<section class="eday ${dayCls(d)}" aria-label="${fmtDateLong(d)}"><header class="eday-head">${dayHead(d, true)}</header>
        <div class="eday-body">${cal.scope === "mine" ? h`${absenceChip(d)}${mineOn(d).map((a) => shiftCard(a))}${restChip(d)}` : h`${absenceChip(d)}${allDay(d, false)}`}</div></section>`)}</div>`;
    } else {
      grid = h`<div class="emonth"><div class="emonth-head">${WD_SHORT.map((x) => h`<span>${x}</span>`)}</div><div class="emonth-grid">${days.map((d) => h`<section class="emcell ${dayCls(d)}" aria-label="${fmtDateLong(d)}">
        <header class="eday-head">${dayHead(d)}</header>${inScope(d) ? h`${absenceChip(d)}${cal.scope === "mine" ? mineOn(d).map((a) => shiftCard(a, true)) : h`${mineOn(d).map((a) => shiftCard(a, true))}${allDay(d, true)}`}` : ""}</section>`)}</div></div>`;
    }
    // ---------- mobile agenda (chronological cards)
    const agendaDays = days.filter((d) => inScope(d) && (cal.scope === "all" || mineOn(d).length || absOn.get(d) || d === today));
    const agenda = h`<div class="eagenda">${agendaDays.length ? agendaDays.map((d) => h`<section class="aday ${dayCls(d)}"><h3 class="aday-head">${fmtDateLong(d)}${hol.get(d) ? h` · <span class="cal-hol">${hol.get(d)}</span>` : ""}${d === today ? h` <span class="today-tag">Ma</span>` : ""}</h3>
      ${absenceChip(d)}${cal.scope === "mine" ? (mineOn(d).length ? mineOn(d).map((a) => shiftCard(a)) : absOn.get(d) ? "" : h`<p class="muted small">Ma nincs műszakod.</p>`)
        : h`${mineOn(d).map((a) => shiftCard(a))}${peopleByShift(d).length ? peopleByShift(d).map(([sid, list]) => { const t = st(sid); return h`<details class="agroup"><summary><span class="shift-chip ${shiftCls(t)}">${t?.code}</span> ${t?.name} · ${list.length} fő${list.some(changed) ? h` <span class="chg-badge">Módosult</span>` : ""}</summary><ul class="epeople">${list.map((a) => h`<li><button type="button" class="eperson ${a.mine ? "mine" : ""}" data-action="cal-detail" data-id="${a.id}">${a.employee}<small>${a.position}</small></button></li>`)}</ul></details>`; }) : h`<p class="muted small">${data.hidden_months.includes(d.slice(0, 7)) ? "Még nem publikált." : "Nincs beosztás."}</p>`}`}</section>`)
      : emptyState({ ico: "🛋️", title: "Ebben az időszakban nincs műszakod" })}</div>`;

    const mineCount = data.assignments.filter((a) => a.mine && inScope(a.day)).length;
    const changedCount = data.assignments.filter((a) => inScope(a.day) && changed(a)).length;
    const legend = h`<div class="legend">${staff.activeShifts.map((t) => h`<span><span class="shift-chip ${shiftCls(t)}">${t.code}</span> ${t.name} ${t.start_time}</span>`)}
      <span><i class="sw ab-leave"></i> Szabadság</span><span><i class="sw ab-dayoff"></i> Szabadnap</span><span><i class="sw ab-absence"></i> Egyéb távollét</span><span><i class="sw ab-rest"></i> Pihenőnap</span>
      <span><i class="sw today"></i> Mai nap</span><span><span class="chg-badge">Módosult</span> a legutóbbi megtekintésed óta</span></div>`;
    return {
      html: h`${newlyPublished.length ? h`<div class="notice info">📣 Új beosztás jelent meg a legutóbbi látogatásod óta: <b>${newlyPublished.map(fmtMonth).join(", ")}</b>.</div>` : ""}
        ${changedCount ? h`<div class="notice warn">✏️ ${changedCount} műszak módosult ebben az időszakban a legutóbbi megtekintésed óta – kiemelve látod őket.</div>` : ""}
        ${data.hidden_months.length && cal.scope === "all" ? h`<div class="notice">🔒 ${data.hidden_months.map(fmtMonth).join(", ")}: a teljes beosztás a publikálás után látható; addig csak a saját műszakjaidat látod.</div>` : ""}
        ${panel({
          title: cal.scope === "mine" ? "Saját beosztásom" : "Teljes beosztás",
          subtitle: cal.scope === "mine" ? `${title(r)} · ${mineCount} műszak` : `${title(r)} · ${data.assignments.filter((a) => inScope(a.day)).length} műszak`,
          actions: me() ? h`<a class="btn ghost sm" href="${icsUrl({ start: todayStr() })}" download title="Minden jövőbeli publikált műszakod egy .ics fájlban – Apple Naptárba megnyitással, Google Naptárba importálással.">📆 Exportálás (.ics)</a>` : "",
          body: h`<div class="toolbar ecal-toolbar">
            <div class="tabs" role="tablist" aria-label="Nézet">${[["week", "Hét"], ["month", "Hónap"]].map(([k, l]) => h`<button role="tab" class="tab ${cal.view === k ? "active" : ""}" aria-selected="${String(cal.view === k)}" data-calview="${k}">${l}</button>`)}</div>
            ${me() ? h`<div class="tabs" role="tablist" aria-label="Beosztás">${[["mine", "Saját"], ["all", "Teljes"]].map(([k, l]) => h`<button role="tab" class="tab ${cal.scope === k ? "active" : ""}" aria-selected="${String(cal.scope === k)}" data-calscope="${k}">${l}</button>`)}</div>` : ""}
            <div class="month-picker ecal-nav" role="group" aria-label="Időszak">
              <button class="btn ghost icon-only" type="button" data-calnav="-1" aria-label="${cal.view === "week" ? "Előző hét" : "Előző hónap"}">‹</button>
              <span class="month-label" aria-live="polite">${title(r)}</span>
              <button class="btn ghost icon-only" type="button" data-calnav="1" aria-label="${cal.view === "week" ? "Következő hét" : "Következő hónap"}">›</button>
              <button class="btn secondary sm" type="button" data-calnav="0">Ma</button></div></div>
            <div class="ecal-grid">${grid}</div>${agenda}${legend}`,
        })}`,
      mount(root) {
        $$("[data-calview]", root).forEach((b) => (b.onclick = () => { cal.view = b.dataset.calview; ctx.refresh(); }));
        $$("[data-calscope]", root).forEach((b) => (b.onclick = () => { cal.scope = b.dataset.calscope; ctx.refresh(); }));
        $$("[data-calnav]", root).forEach((b) => (b.onclick = () => {
          const n = +b.dataset.calnav, a = cal.anchor || todayStr();
          if (!n) cal.anchor = todayStr();
          else if (cal.view === "week") cal.anchor = addDays(a, 7 * n);
          else { const d = parseDate(a.slice(0, 8) + "01"); d.setMonth(d.getMonth() + n); cal.anchor = toISODate(d); }
          ctx.refresh();
        }));
        root._cal = { data, st };
      },
    };
  }

  /* ------------------------------------------------------------------ dialogs */
  async function detail({ id }) {
    const [d, staff] = await Promise.all([get(`/assignments/${id}/details`), ctx.loadStaff()]);
    const cross = d.end_at.slice(0, 10) !== d.day;
    const ok = await openForm({
      title: `${d.shift_name} műszak`, subtitle: fmtDateLong(d.day) + (d.mine ? " · saját műszak" : ` · ${d.employee}`), wide: true,
      body: h`<dl class="details">
        <dt>Időpont</dt><dd>${fmtDateLong(d.day)} ${hm(d.start_at)} – ${cross ? fmtDateLong(d.end_at) + " " : ""}${hm(d.end_at)} <small class="muted">(${d.hours} óra)</small> ${d.published ? "" : pill("tervezet", "wait")}</dd>
        <dt>Helyszín</dt><dd>${d.place.position}${d.station && d.station !== d.place.position ? " · " + d.station : ""}<br><small class="muted">${[d.place.section, d.place.department, d.place.institution].filter(Boolean).join(" · ")}</small></dd>
        <dt>Munkakör</dt><dd>${d.place.section ? d.place.section + " – " : ""}${d.position}${d.competency ? h` <small class="muted">(szükséges kompetencia: ${d.competency})</small>` : ""}${d.mine ? "" : h`<br><small class="muted">${d.employee} · ${d.job}</small>`}</dd>
        ${d.open_requests.length ? h`<dt>Folyamatban</dt><dd>${d.open_requests.map((r) => pill(`${r.kind === "swap" ? "Műszakcsere" : "Átadás"} #${r.id} – ${r.status === "pending" ? "függő" : "jóváhagyásra vár"}`, "info"))}</dd>` : ""}
        </dl>
        <h3 class="sub">👥 Beosztott kollégák ebben a műszakban</h3>
        ${!d.colleagues_visible ? h`<p class="muted">A kollégák névsora a beosztás publikálása után látható.</p>`
          : d.colleagues.length ? h`<ul class="colleagues">${d.colleagues.map((c) => h`<li class="${c.same_section ? "same" : ""} ${c.mine ? "mine" : ""}"><b>${c.name}${c.mine ? " (én)" : ""}</b><small>${c.position}${c.station && c.station !== c.position ? " · " + c.station : ""} · ${c.section || ""}${c.job ? " · " + c.job : ""}</small></li>`)}</ul>`
          : h`<p class="muted">Ebben a műszakban nincs más beosztott.</p>`}
        ${d.mine ? h`<div class="detail-actions">
          ${d.can_export ? h`<a class="btn ghost sm" href="${gcalUrl(d)}" target="_blank" rel="noopener">📅 Google Naptár</a><a class="btn ghost sm" href="${icsUrl({ id: d.id })}" download>🍎 Apple Naptár (.ics)</a>`
            : h`<small class="muted">Naptárexport a publikálás után érhető el.</small>`}
          ${d.can_swap ? btn("Műszakcsere kezdeményezése", { action: "swap-start", data: { id: d.id }, tone: "secondary", small: true, ico: "⇄" }) : ""}
          ${d.can_swap ? btn("Felajánlom (Műszakpiac)", { action: "new-request", data: { kind: "offer", assignment: d.id }, small: true, ico: "🤝" }) : ""}
          </div>${d.mine && !d.can_swap && !d.open_requests.length && d.day >= todayStr() && !d.published ? h`<p class="muted small">Tervezett hónapban műszakcserét a vezetőtől kérhetsz.</p>` : ""}` : ""}`,
      submitLabel: null, cancelLabel: "Bezárás",
    });
    return ok;
  }

  async function slotList({ day, st: sid }) {
    const c = document.getElementById("content")._cal;
    if (!c) return;
    const list = c.data.assignments.filter((a) => a.day === day && a.shift_type_id === +sid);
    const t = c.st(+sid);
    await openForm({
      title: `${t?.name} műszak · ${list.length} fő`, subtitle: fmtDateLong(day), wide: true,
      body: h`<ul class="colleagues">${list.map((a) => h`<li class="${a.mine ? "mine" : ""}"><button type="button" class="link-row" data-action="cal-detail" data-id="${a.id}"><b>${a.employee}${a.mine ? " (én)" : ""}</b><small>${a.location}</small></button></li>`)}</ul>`,
      submitLabel: null, cancelLabel: "Bezárás",
    });
  }

  async function swapStart({ id }) {
    const [d, c] = await Promise.all([get(`/assignments/${id}/details`), get(`/assignments/${id}/swap-candidates`)]);
    if (!c.candidates.length) { toast("Nincs olyan kolléga-műszak, amelyre a csere a szabályok szerint lehetséges lenne.", "info", 7000); return; }
    const opt = (x) => [x.id, `${fmtDate(x.day)} · ${x.shift} ${hm(x.start_at)}–${hm(x.end_at)} · ${x.employee} · ${x.position}`];
    const ok = await openForm({
      title: "Műszakcsere kezdeményezése", subtitle: `Saját műszak: ${fmtDateLong(d.day)}, ${d.shift_name}, ${d.position}`, wide: true,
      body: h`<p class="hint">Csak olyan kolléga-műszak választható, amelynél a csere után mindkettőtök beosztása megfelel a kompetencia-, pihenőidő- és órakeret-szabályoknak. A kolléga elfogadása után a vezető hagyja jóvá; addig a beosztás nem változik.</p>
        <label class="field"><span class="field-label">Szűrés névre vagy dátumra</span><input type="search" id="swap-q" placeholder="pl. Kovács vagy jan. 20."></label>
        ${select("Kolléga műszakja, amit átvennél", "target_assignment_id", c.candidates.map(opt), { required: true, hint: `${c.total} lehetséges csere` })}
        ${textarea("Üzenet a kollégának és a vezetőnek (opcionális)", "note", { maxlength: 500, rows: 2 })}`,
      submitLabel: "Csere kezdeményezése",
      onMount(form) {
        const sel = form.elements.target_assignment_id;
        $("#swap-q", form).oninput = (e) => {
          const q = e.target.value;
          const list = c.candidates.filter((x) => matches(opt(x)[1], q));
          sel.innerHTML = list.map((x) => `<option value="${x.id}">${esc(opt(x)[1])}</option>`).join("") || `<option value="">Nincs találat</option>`;
        };
      },
      onSubmit: (f) => post("/requests", { kind: "swap", day: d.day, assignment_id: d.id, target_assignment_id: +f.get("target_assignment_id"), note: f.get("note") || "" }),
    });
    if (ok) { toast("Csereigény elküldve – a kolléga értesítést kapott."); ctx.refresh(); }
  }

  return { page, actions: { "cal-detail": detail, "cal-slot": slotList, "swap-start": swapStart } };
}
