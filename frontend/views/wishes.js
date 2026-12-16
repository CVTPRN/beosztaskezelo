// Employee monthly wish calendar (beosztásigény) and the managers' submission overview.
"use strict";
import { get, put } from "../api.js";
import { $, $$, h, raw, str, btn, pill, panel, emptyState, icon, input, select, textarea, toggle, toast, parseDate, daysIn, fmtMonth, fmtDate, fmtDateLong, fmtDateTime, relTime, daysUntil } from "../ui.js";
import { WISH_KINDS, KINDS, matches, debounce, shiftCls } from "./common.js";

export function createWishes(ctx) {
  const { state } = ctx;

  /** Calendar editor. `who` = null for own wishes, or an employee id (manager editing on behalf). */
  async function editor(who = null) {
    const staff = await ctx.loadStaff();
    const base = who ? `/wishes/${state.month}/employees/${who}` : `/wishes/${state.month}`;
    const w = await get(base);
    const holidays = await get("/holidays?year=" + state.month.slice(0, 4));
    const hol = new Map(holidays.map((x) => [x.day, x]));
    const editable = who ? true : w.open;
    const picks = new Map(w.days.map((d) => [d.day, d]));
    const absences = new Map();
    for (const a of w.absences) {
      for (let d = parseDate(a.day); d <= parseDate(a.end_day); d.setDate(d.getDate() + 1)) {
        const k = d.toISOString().slice(0, 10);
        if (a.status === "approved" || !absences.has(k)) absences.set(k, a);
      }
    }
    const options = [["", "—", "Nincs igény"], ...staff.activeShifts.map((s) => [`shift:${s.id}`, s.code, `${s.name} műszakot kérek`]), ["any", "✓", WISH_KINDS.any.label], ["off", "✕", WISH_KINDS.off.label], ["leave", "🌴", WISH_KINDS.leave.label]];
    const n = daysIn(state.month);
    const first = parseDate(`${state.month}-01`);
    const lead = (first.getDay() + 6) % 7;
    const valueOf = (day) => { const p = picks.get(day); return !p ? "" : p.kind === "shift" ? `shift:${p.shift_type_id}` : p.kind; };
    const label = (v) => options.find((o) => o[0] === v) || options[0];
    const cell = (day) => {
      const d = parseDate(day), v = valueOf(day), [, short, title] = label(v), abs = absences.get(day), hl = hol.get(day);
      const st = v.startsWith("shift:") ? staff.st.get(+v.slice(6)) : null;
      const approved = abs?.status === "approved";
      return h`<button type="button" class="cal-day ${d.getDay() === 0 || d.getDay() === 6 || hl ? "weekend" : ""} ${v ? "picked " + (st ? shiftCls(st) : v) : ""} ${approved ? "absent" : ""}" data-day="${day}" ${raw(!editable || approved ? "disabled" : "")} title="${approved ? (KINDS[abs.kind]?.label || abs.kind) + " (jóváhagyva)" : title}">
        <span class="cal-num">${d.getDate()}</span>${hl ? h`<span class="cal-hol">${hl.name}</span>` : ""}
        <span class="cal-val">${approved ? KINDS[abs.kind]?.ico || "⛔" : short === "—" ? "" : short}</span>${abs && !approved ? h`<span class="cal-pending" title="Függő kérelem">⏳</span>` : ""}</button>`;
    };
    const days = Array.from({ length: n }, (_, i) => `${state.month}-${String(i + 1).padStart(2, "0")}`);
    const p = w.preference;
    const deadlineInfo = w.deadline ? h`Leadási határidő: <b>${fmtDateLong(w.deadline)}</b>${w.open ? h` (${daysUntil(w.deadline) === 0 ? "ma" : daysUntil(w.deadline) + " nap van hátra"})` : ""}` : "Nincs megadott leadási határidő.";
    return {
      html: h`<div class="notice ${w.open || who ? "" : "warn"}">🗓️ ${deadlineInfo} ${!w.open && !who ? h`<b>Az igények lezárultak:</b> ${w.closed_reason}` : ""}
          ${p.submitted_at ? h` · Leadva: ${fmtDateTime(p.submitted_at)}` : h` · ${pill("még nincs leadva", "wait")}`}</div>
        <div class="grid-2 wide-left">${panel({
          title: `Beosztásigény – ${fmtMonth(state.month)}`, subtitle: editable ? "Válaszd ki az igényt, majd kattints a napokra (újrakattintva törlöd). A szabadságigény függő kérelmet hoz létre, amelyet a vezető bírál el." : "Az igények csak olvashatók.",
          body: h`${editable ? h`<div class="palette" role="radiogroup" aria-label="Igénytípus">${options.slice(1).map(([v, short, title], i) => h`<label class="pal"><input type="radio" name="pal" value="${v}" ${raw(i === 0 ? "checked" : "")}><span>${short ? h`<b>${short}</b>` : ""} ${title}</span></label>`)}
              <label class="pal"><input type="radio" name="pal" value=""><span><b>⌫</b> Törlés</span></label></div>` : ""}
            <div class="cal"><div class="cal-head">${["H", "K", "Sze", "Cs", "P", "Szo", "V"].map((x) => h`<span>${x}</span>`)}</div>
              <div class="cal-grid">${Array.from({ length: lead }, () => h`<span class="cal-blank"></span>`)}${days.map(cell)}</div></div>
            <p class="muted small" id="wish-count"></p>`,
        })}${panel({
          title: "Preferenciák", subtitle: "A jóvá nem hagyott igényeket és preferenciákat az optimalizáló szempontként veszi figyelembe; a jóváhagyott távollét kötelező korlát.",
          body: h`<form id="pref-form" class="pref-form">
            ${toggle("Vállalok túlórát ebben a hónapban", "overtime", !!p.overtime, "A generátor csak a vállalt mennyiségen belül és csak engedélyezett esetben oszt ki túlórát.")}
            ${input("Legfeljebb ennyi túlóra (óra)", "max_hours", { type: "number", min: 0, max: 100, value: p.max_hours || 12 })}
            ${select("Preferált munkahely", "preferred_position_id", [["", "Nincs preferencia"], ...staff.activePositions.map((x) => [x.id, `${x.name} (${staff.sec.get(x.section_id)?.name})`])], { value: p.preferred_position_id || "" })}
            ${toggle("Hosszabb munkablokkokat is vállalok", "prefers_long_blocks", !!p.prefers_long_blocks, "Alapesetben legfeljebb 3 egymást követő munkanap a cél.")}
            ${textarea("Megjegyzés a beosztónak", "note", { value: p.note || "", maxlength: 500, rows: 3 })}
            ${editable ? h`<div class="actions">${btn("Mentés piszkozatként", { type: "button", action: "wish-save", data: { submit: 0 } })}${btn(p.submitted_at ? "Módosítás leadása" : "Igények leadása", { type: "button", action: "wish-save", data: { submit: 1 }, tone: "primary", ico: "📨" })}</div>` : ""}
            </form>`,
        })}</div>`,
      mount(root) {
        const form = $("#pref-form", root), ot = form.elements.overtime, hrs = form.elements.max_hours;
        const syncOt = () => { hrs.disabled = !ot.checked || !editable; hrs.closest(".field").classList.toggle("disabled", !ot.checked); };
        ot.onchange = syncOt; syncOt();
        if (!editable) $$("input,select,textarea", form).forEach((x) => (x.disabled = true));
        const count = () => { $("#wish-count", root).textContent = `${picks.size} napra adtál meg igényt.`; };
        count();
        $$(".cal-day", root).forEach((b) => (b.onclick = () => {
          const v = root.querySelector("[name=pal]:checked")?.value ?? "";
          const day = b.dataset.day, cur = valueOf(day);
          if (!v || cur === v) picks.delete(day);
          else if (v.startsWith("shift:")) picks.set(day, { day, kind: "shift", shift_type_id: +v.slice(6) });
          else picks.set(day, { day, kind: v });
          b.outerHTML = str(cell(day));
          $(`.cal-day[data-day="${day}"]`, root).onclick = b.onclick;
          count();
        }));
        root._wishSave = async (submit) => {
          const f = new FormData(form);
          const body = { days: [...picks.values()].map((x) => ({ day: x.day, kind: x.kind, shift_type_id: x.shift_type_id || null })),
            preference: { overtime: ot.checked, max_hours: ot.checked ? +hrs.value : 0, preferred_position_id: f.get("preferred_position_id") ? +f.get("preferred_position_id") : null,
              prefers_long_blocks: form.elements.prefers_long_blocks.checked, note: f.get("note") || "" }, submit };
          await put(base, body);
          toast(submit ? "Igények leadva. Határidőig még módosíthatod." : "Piszkozat mentve.");
          ctx.refresh();
        };
      },
    };
  }

  async function save({ submit }) {
    const root = document.getElementById("content");
    await root._wishSave?.(submit === "1");
  }

  /* -------------------------------------------------------------- manager overview */
  const statusFilter = { q: "", show: "" };
  async function status() {
    const s = await get(`/wishes/${state.month}/status`);
    return {
      html: h`<div class="stats">
          <div class="stat"><div class="stat-top"><small>Leadta</small></div><div class="metric">${s.submitted}<small> / ${s.total}</small></div><small class="muted">${Math.round((100 * s.submitted) / Math.max(1, s.total))}%</small></div>
          <div class="stat"><div class="stat-top"><small>Hiányzik</small></div><div class="metric">${s.total - s.submitted}</div><small class="muted">aktív munkatárs</small></div>
          <div class="stat"><div class="stat-top"><small>Határidő</small></div><div class="metric">${s.deadline ? fmtDate(s.deadline) : "—"}</div><small class="muted">${s.open ? "nyitott" : s.closed_reason || "lezárva"}</small></div>
          <div class="stat"><div class="stat-top"><small>Túlórát vállal</small></div><div class="metric">${s.employees.filter((e) => e.overtime).length}</div><small class="muted">${s.employees.reduce((a, e) => a + (e.max_hours || 0), 0)} óra összesen</small></div>
        </div>${panel({
        title: `Beosztásigények leadása – ${fmtMonth(state.month)}`, subtitle: "Ki adta le a havi igényeit, és kinél hiányzik még?",
        actions: btn("Határidő", { action: "deadline", ico: "⏰" }),
        body: h`<div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="w-q" placeholder="Keresés névre…" value="${statusFilter.q}"></label>
          <select id="w-show"><option value="">Mindenki</option><option value="missing" ${raw(statusFilter.show === "missing" ? "selected" : "")}>Csak akik még nem adták le</option><option value="done" ${raw(statusFilter.show === "done" ? "selected" : "")}>Csak akik leadták</option></select><span class="muted small" id="w-count"></span></div><div id="w-list"></div>`,
      })}`,
      mount(root) {
        const draw = () => {
          const list = s.employees.filter((e) => matches(e.name, statusFilter.q) && (!statusFilter.show || (statusFilter.show === "done") === !!e.submitted_at));
          $("#w-count", root).textContent = `${list.length} munkatárs`;
          $("#w-list", root).innerHTML = str(list.length ? h`<div class="table-wrap"><table><thead><tr><th>Munkatárs</th><th>Állapot</th><th>Műszakigény</th><th>Nem dolgozna</th><th>Szabadságigény</th><th>Túlóra</th><th></th></tr></thead><tbody>${list.map((e) => h`<tr>
            <td><b>${e.name}</b><br><small class="muted">${e.job}</small></td><td>${e.submitted_at ? pill("Leadva · " + relTime(e.submitted_at), "good") : pill("Hiányzik", "wait")}</td>
            <td>${(e.counts.shift || 0) + (e.counts.any || 0)}</td><td>${e.counts.off || 0}</td><td>${e.counts.leave || 0}</td><td>${e.overtime ? `${e.max_hours} ó` : "—"}</td>
            <td class="right">${btn("Megnyitás", { action: "go", data: { page: `igeny?dolgozo=${e.employee_id}&honap=${state.month}` }, small: true })}</td></tr>`)}</tbody></table></div>` : emptyState({ ico: "🔍", title: "Nincs találat" }));
        };
        $("#w-q", root).oninput = debounce((e) => { statusFilter.q = e.target.value; draw(); });
        $("#w-show", root).onchange = (e) => { statusFilter.show = e.target.value; draw(); };
        draw();
      },
    };
  }

  return { editor, status, actions: { "wish-save": save } };
}
