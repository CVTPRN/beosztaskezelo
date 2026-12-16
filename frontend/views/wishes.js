// Employee monthly wish calendar (beosztásigény) and the managers' submission overview.
//
// Sync model: every click is sent to the server as an explicit "set" (marked true/false, day status),
// requests are queued so they apply in click order, and the calendar + hour counter are always
// re-rendered from the state the server returns. The local optimistic update only bridges the
// round-trip; on any error the state is reloaded from the server.
"use strict";
import { get, put, post } from "../api.js";
import { $, $$, h, raw, str, btn, pill, panel, emptyState, icon, select, textarea, toggle, toast, confirmDialog, parseDate, fmtMonth, fmtDate, fmtDateLong, fmtDateTime, relTime, daysUntil, todayStr } from "../ui.js";
import { matches, debounce, shiftCls } from "./common.js";

const MODES = [
  ["shift", "🕒", "Műszak jelölése", "Kattints egy műszakra a kijelöléshez, újra kattintva törlöd."],
  ["off", "🛌", "Szabadnap", "Szabadnap / nem szeretnék dolgozni: az adott napot érintő összes műszak tiltott lesz."],
  ["leave", "🌴", "Szabadság", "Szabadságigény: függő szabadságkérelem lesz belőle, a napot érintő műszakok tiltottak."],
];
const DAY_LABEL = { off: "Szabadnap", leave: "Szabadság" };
const WD = ["H", "K", "Sze", "Cs", "P", "Szo", "V"];

export function createWishes(ctx) {
  const { state } = ctx;
  let mode = "shift";

  /** Calendar editor. `who` = null for own wishes, or an employee id (manager editing on behalf). */
  async function editor(who = null) {
    const staff = await ctx.loadStaff();
    const base = who ? `/wishes/${state.month}/employees/${who}` : `/wishes/${state.month}`;
    let W = await get(base);
    const editable = who ? true : W.open;
    const emp = who ? staff.emp.get(who) : null;
    const p = W.preference;
    const otOptions = [];
    for (let x = 12; x <= Math.max(12, W.overtime_max); x += W.overtime_step) otOptions.push([x, `${x} óra`]);
    const deadlineInfo = W.deadline ? h`Leadási határidő: <b>${fmtDateLong(W.deadline)}</b>${W.open ? h` (${daysUntil(W.deadline) === 0 ? "ma" : daysUntil(W.deadline) + " nap van hátra"})` : ""}` : "Nincs megadott leadási határidő.";

    const stOf = (id) => staff.st.get(id);
    function meter() {
      const hr = W.hours, pct = hr.required ? Math.min(100, Math.round((100 * hr.marked) / hr.required)) : 100;
      return h`<div class="wish-meter ${hr.can_submit ? "ok" : ""}" role="status" aria-live="polite">
        <div class="wm-cell"><small>Kötelezően megjelölendő</small><b>${hr.required} ó</b><span class="muted">${hr.target} ó keret × ${String(hr.multiplier).replace(".", ",")}</span></div>
        <div class="wm-cell"><small>Megjelölve</small><b class="wm-marked">${hr.marked} ó</b><span class="muted">${Math.round(hr.marked / 12)} db 12 órás műszak</span></div>
        <div class="wm-cell"><small>Még hiányzik</small><b class="${hr.missing ? "wm-missing" : "wm-done"}">${hr.missing ? hr.missing + " ó" : "✓ teljesítve"}</b><span class="muted">${hr.missing ? "a véglegesítéshez" : "véglegesíthető"}</span></div>
        <div class="wm-bar" aria-hidden="true"><div style="width:${pct}%"></div></div></div>`;
    }
    function cell(d) {
      const date = parseDate(d.date), wk = d.weekday >= 5 || d.holiday, today = d.date === todayStr();
      const reqBlock = d.block && d.block.source === "request";
      const statusTxt = d.status ? DAY_LABEL[d.status] : reqBlock ? d.block.reason.split(" (")[0] : "";
      return h`<div class="wcal-day ${wk ? "weekend" : ""} ${today ? "today" : ""} ${d.status ? "st-" + d.status : ""} ${reqBlock ? "st-absence" : ""}" data-day="${d.date}">
        <div class="wcal-top"><span class="cal-num">${date.getDate()}</span><span class="wcal-wd">${WD[d.weekday]}</span>${d.holiday ? h`<span class="cal-hol" title="${d.holiday}">${d.holiday}</span>` : ""}</div>
        ${statusTxt ? h`<span class="wcal-status" title="${d.block?.reason || ""}"><span aria-hidden="true">${d.status === "leave" ? "🌴" : d.status === "off" ? "🛌" : "⛔"}</span><span class="wst-text"> ${statusTxt}</span></span>` : ""}
        <div class="wcal-shifts">${d.shifts.map((s) => {
          const st = stOf(s.shift_type_id), blocked = !!s.forbidden;
          const label = `${fmtDate(d.date)} · ${st?.name || "?"} (${st?.start_time}, ${(st?.duration_minutes || 0) / 60} ó)`;
          return h`<button type="button" class="wshift ${shiftCls(st)} ${s.marked ? "on" : ""} ${blocked ? "blocked" : ""}" data-day="${d.date}" data-st="${s.shift_type_id}"
            aria-pressed="${s.marked ? "true" : "false"}" ${raw(!editable || blocked || mode !== "shift" ? "disabled" : "")}
            title="${blocked ? "Tiltott: " + s.forbidden : s.marked ? label + " – megjelölve (kattintásra törlöd)" : label + " – kattints a kijelöléshez"}"
            aria-label="${label}${blocked ? " – tiltott: " + s.forbidden : s.marked ? " – megjelölve" : ""}">${s.marked ? "✓ " : ""}${st?.code || "?"}</button>`;
        })}</div>
        ${editable && mode !== "shift" ? h`<button type="button" class="wday-hit" data-day="${d.date}" ${raw(reqBlock && !d.status ? "disabled" : "")}
          aria-label="${fmtDate(d.date)}: ${d.status === mode ? DAY_LABEL[mode] + " törlése" : DAY_LABEL[mode] + " beállítása"}" title="${reqBlock && !d.status ? d.block.reason : ""}"></button>` : ""}
      </div>`;
    }
    function calendar() {
      const lead = W.days[0].weekday;
      return h`<div class="wcal ${mode !== "shift" ? "mode-day" : ""}" id="wcal"><div class="cal-head">${WD.map((x) => h`<span>${x}</span>`)}</div>
        <div class="wcal-grid">${Array.from({ length: lead }, () => h`<span class="cal-blank"></span>`)}${W.days.map(cell)}</div></div>`;
    }
    function submitState() {
      const hr = W.hours;
      return hr.can_submit ? h`<small class="hint">A minimum teljesült – az igények véglegesíthetők.</small>`
        : h`<small class="hint warn-text">Véglegesítéshez még <b>${hr.missing} óra</b> (kb. ${Math.ceil(hr.missing / 12)} műszak) megjelölése szükséges.</small>`;
    }

    return {
      html: h`<div class="notice ${W.open || who ? "" : "warn"}">🗓️ ${emp ? h`<b>${emp.name}</b> igényei (vezetői rögzítés) · ` : ""}${deadlineInfo} ${!W.open && !who ? h`<b>Az igények lezárultak:</b> ${W.closed_reason}` : ""}
          <span id="wish-submitted">${p.submitted_at ? h` · Véglegesítve: ${fmtDateTime(p.submitted_at)}` : h` · ${pill("még nincs véglegesítve", "wait")}`}</span></div>
        <div class="grid-2 wide-left">${panel({
          title: `Beosztásigény – ${fmtMonth(state.month)}`,
          subtitle: editable ? "Jelöld meg, mely műszakokat vállalnád. Egymással ütköző műszakok is jelölhetők – a munka- és pihenőidő-szabályokat a beosztó a végleges beosztásnál alkalmazza." : "Az igények csak olvashatók.",
          body: h`<div id="wish-meter">${meter()}</div>
            ${editable ? h`<div class="wish-tools"><div class="palette" role="radiogroup" aria-label="Jelölési mód">${MODES.map(([v, ico, label, hint]) => h`<label class="pal" title="${hint}"><input type="radio" name="wmode" value="${v}" ${raw(v === mode ? "checked" : "")}><span><b>${ico}</b> ${label}</span></label>`)}</div>
              <div class="actions">${btn("Mindegyik műszakot vállalom", { action: "wish-bulk", data: { op: "all" }, tone: "secondary", small: true, ico: "✓" })}${btn("Mindet törlöm", { action: "wish-bulk", data: { op: "clear" }, small: true, ico: "⌫", title: "Az összes műszakjelölés törlése (a szabadnap/szabadság jelölések megmaradnak)" })}</div></div>
              <p class="muted small" id="mode-hint">${MODES.find((m) => m[0] === mode)[3]}</p>` : ""}
            <div id="wcal-wrap">${calendar()}</div>
            <div class="legend"><span><span class="wshift day on demo">✓ N</span> megjelölt nappali</span><span><span class="wshift night on demo">✓ É</span> megjelölt éjszakai</span><span><span class="wshift day demo">N</span> nincs jelölve</span><span><span class="wshift blocked demo">N</span> tiltott (ok: rámutatva)</span><span><i class="sw st-off"></i> szabadnap</span><span><i class="sw st-leave"></i> szabadság</span><span><i class="sw st-absence"></i> kérelmezett távollét</span></div>`,
        })}${panel({
          title: "Preferenciák", subtitle: "A jelöléseket és preferenciákat az optimalizáló szempontként veszi figyelembe; a jóváhagyott távollét kötelező korlát.",
          body: h`<form id="pref-form" class="pref-form">
            ${toggle("Vállalok túlórát ebben a hónapban", "overtime", !!p.overtime, "A generátor csak a vállalt mennyiségen belül és csak engedélyezett esetben oszt ki túlórát.")}
            ${select("Legfeljebb ennyi túlóra", "max_hours", otOptions, { value: p.max_hours || 12, hint: `Csak 12 óra többszöröse adható meg (legfeljebb ${W.overtime_max} óra).` })}
            ${toggle("Hosszabb munkablokkokat is vállalok", "prefers_long_blocks", !!p.prefers_long_blocks, "Alapesetben legfeljebb 3 egymást követő munkanap a cél.")}
            ${textarea("Megjegyzés a beosztónak", "note", { value: p.note || "", maxlength: 500, rows: 3 })}
            ${editable ? h`<div class="actions">${btn("Preferenciák mentése", { type: "button", action: "wish-pref" })}${btn(p.submitted_at ? "Módosítás véglegesítése" : "Igények véglegesítése", { type: "button", action: "wish-submit", tone: "primary", ico: "📨", disabled: !W.hours.can_submit })}</div>
              <div id="submit-state">${submitState()}</div>` : ""}
            </form>`,
        })}</div>`,
      mount(root) {
        const form = $("#pref-form", root), ot = form.elements.overtime, hrs = form.elements.max_hours;
        const syncOt = () => { hrs.disabled = !ot.checked || !editable; hrs.closest(".field").classList.toggle("disabled", !ot.checked); };
        ot.onchange = syncOt; syncOt();
        if (!editable) $$("input,select,textarea", form).forEach((x) => (x.disabled = true));
        const prefBody = () => ({ overtime: ot.checked, max_hours: ot.checked ? +hrs.value : 0, prefers_long_blocks: form.elements.prefers_long_blocks.checked, note: form.elements.note.value || "" });

        const redraw = () => {
          $("#wcal-wrap", root).innerHTML = str(calendar());
          $("#wish-meter", root).innerHTML = str(meter());
          const sub = $("[data-action=wish-submit]", root);
          if (sub) sub.disabled = !W.hours.can_submit;
          const ss = $("#submit-state", root); if (ss) ss.innerHTML = str(submitState());
          $("#wish-submitted", root).innerHTML = str(W.preference.submitted_at ? h` · Véglegesítve: ${fmtDateTime(W.preference.submitted_at)}` : h` · ${pill("még nincs véglegesítve", "wait")}`);
        };
        // Serialised queue: requests apply in click order; the newest server state wins.
        let queue = Promise.resolve(), inflight = 0;
        const apply = (res) => {
          if (res.removed) toast(`${res.removed} ütköző műszakjelölés automatikusan törölve.`, "info");
          if (res.unsubmitted) toast("A megjelölt órák a minimum alá csökkentek, ezért a véglegesítés visszavonásra került.", "info", 7000);
        };
        const send = (fn, optimistic) => {
          optimistic?.(); redraw();
          inflight++;
          queue = queue.then(async () => {
            try { const res = await fn(); apply(res); W = res; }
            catch (err) { toast(err.message, "error"); W = await get(base).catch(() => W); }
            finally { if (--inflight === 0) redraw(); }
          });
          return queue;
        };
        root._wish = { send, prefBody, get W() { return W; }, set W(v) { W = v; }, redraw, base };

        const wrap = $("#wcal-wrap", root);
        wrap.addEventListener("click", (e) => {
          if (!editable) return;
          const sb = e.target.closest("button.wshift");
          if (sb && mode === "shift" && !sb.disabled) {
            const day = sb.dataset.day, sid = +sb.dataset.st;
            const d = W.days.find((x) => x.date === day), s = d?.shifts.find((x) => x.shift_type_id === sid);
            if (!s || s.forbidden) return;
            const marked = !s.marked, mins = stOf(sid)?.duration_minutes || 0;
            send(() => post(`${base}/shift`, { day, shift_type_id: sid, marked }), () => {
              s.marked = marked;
              const hr = W.hours;
              hr.marked = Math.round((hr.marked + (marked ? 1 : -1) * mins / 60) * 10) / 10;
              hr.missing = Math.max(0, Math.round((hr.required - hr.marked) * 10) / 10);
              hr.can_submit = hr.marked + 1e-6 >= hr.required;
            });
            return;
          }
          const hit = e.target.closest("button.wday-hit");
          if (hit && mode !== "shift" && !hit.disabled) {
            const day = hit.dataset.day, d = W.days.find((x) => x.date === day);
            const kind = d.status === mode ? null : mode;
            send(() => put(`${base}/day`, { day, kind }), () => { d.status = kind; });
          }
        });
        $$("[name=wmode]", root).forEach((r) => (r.onchange = () => {
          mode = r.value;
          $("#mode-hint", root).textContent = MODES.find((m) => m[0] === mode)[3];
          redraw();
        }));
      },
    };
  }

  async function bulk({ op }) {
    const w = document.getElementById("content")._wish;
    if (!w) return;
    if (op === "clear") {
      const yes = await confirmDialog({ title: "Törlöd az összes műszakjelölést?", message: "A hónap minden megjelölt műszakja törlődik. A szabadnap- és szabadságjelölések megmaradnak.", confirmLabel: "Mindet törlöm", danger: true });
      if (!yes) return;
    }
    await w.send(() => post(`${w.base}/bulk`, { action: op }));
    toast(op === "all" ? "Minden nem tiltott műszak megjelölve." : "Minden műszakjelölés törölve.");
    setTimeout(w.redraw, 0); // after the global click handler re-enabled the button
  }
  async function savePref() {
    const w = document.getElementById("content")._wish;
    if (!w) return;
    await w.send(() => put(`${w.base}/preference`, w.prefBody()));
    toast("Preferenciák mentve.");
    setTimeout(w.redraw, 0);
  }
  async function submit() {
    const w = document.getElementById("content")._wish;
    if (!w) return;
    let ok = true;
    await w.send(() => post(`${w.base}/submit`, { preference: w.prefBody() }).catch((err) => { ok = false; throw err; }));
    if (ok && w.W.preference.submitted_at) toast("Igények véglegesítve. A határidőig még módosíthatod őket.");
    setTimeout(w.redraw, 0); // keeps "Véglegesítés" disabled while the minimum is not met
  }

  /* -------------------------------------------------------------- manager overview */
  const statusFilter = { q: "", show: "" };
  async function status() {
    const s = await get(`/wishes/${state.month}/status`);
    return {
      html: h`<div class="stats">
          <div class="stat"><div class="stat-top"><small>Véglegesítette</small></div><div class="metric">${s.submitted}<small> / ${s.total}</small></div><small class="muted">${Math.round((100 * s.submitted) / Math.max(1, s.total))}%</small></div>
          <div class="stat"><div class="stat-top"><small>Hiányzik</small></div><div class="metric">${s.total - s.submitted}</div><small class="muted">aktív munkatárs</small></div>
          <div class="stat"><div class="stat-top"><small>Határidő</small></div><div class="metric">${s.deadline ? fmtDate(s.deadline) : "—"}</div><small class="muted">${s.open ? "nyitott" : s.closed_reason || "lezárva"}</small></div>
          <div class="stat"><div class="stat-top"><small>Túlórát vállal</small></div><div class="metric">${s.employees.filter((e) => e.overtime).length}</div><small class="muted">${s.employees.reduce((a, e) => a + (e.max_hours || 0), 0)} óra összesen</small></div>
        </div>${panel({
        title: `Beosztásigények leadása – ${fmtMonth(state.month)}`, subtitle: `Ki véglegesítette a havi igényeit? Minimum: a munkaidőkeret ${String(s.multiplier).replace(".", ",")}-szerese megjelölt műszakórában.`,
        actions: btn("Határidő", { action: "deadline", ico: "⏰" }),
        body: h`<div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="w-q" placeholder="Keresés névre…" value="${statusFilter.q}"></label>
          <select id="w-show"><option value="">Mindenki</option><option value="missing" ${raw(statusFilter.show === "missing" ? "selected" : "")}>Csak akik még nem véglegesítették</option><option value="done" ${raw(statusFilter.show === "done" ? "selected" : "")}>Csak akik véglegesítették</option></select><span class="muted small" id="w-count"></span></div><div id="w-list"></div>`,
      })}`,
      mount(root) {
        const draw = () => {
          const list = s.employees.filter((e) => matches(e.name, statusFilter.q) && (!statusFilter.show || (statusFilter.show === "done") === !!e.submitted_at));
          $("#w-count", root).textContent = `${list.length} munkatárs`;
          $("#w-list", root).innerHTML = str(list.length ? h`<div class="table-wrap"><table><thead><tr><th>Munkatárs</th><th>Állapot</th><th>Megjelölt / kötelező óra</th><th>Szabadnap</th><th>Szabadságigény</th><th>Túlóra</th><th></th></tr></thead><tbody>${list.map((e) => h`<tr>
            <td><b>${e.name}</b><br><small class="muted">${e.job}</small></td><td>${e.submitted_at ? pill("Véglegesítve · " + relTime(e.submitted_at), "good") : pill("Hiányzik", "wait")}</td>
            <td>${pill(`${e.hours.marked} / ${e.hours.required} ó`, e.hours.can_submit ? "good" : e.hours.marked ? "wait" : "")} <small class="muted">${e.counts.shift || 0} műszak</small></td><td>${e.counts.off || 0}</td><td>${e.counts.leave || 0}</td><td>${e.overtime ? `${e.max_hours} ó` : "—"}</td>
            <td class="right">${btn("Megnyitás", { action: "go", data: { page: `igeny?dolgozo=${e.employee_id}&honap=${state.month}` }, small: true })}</td></tr>`)}</tbody></table></div>` : emptyState({ ico: "🔍", title: "Nincs találat" }));
        };
        $("#w-q", root).oninput = debounce((e) => { statusFilter.q = e.target.value; draw(); });
        $("#w-show", root).onchange = (e) => { statusFilter.show = e.target.value; draw(); };
        draw();
      },
    };
  }

  return { editor, status, actions: { "wish-bulk": bulk, "wish-pref": savePref, "wish-submit": submit } };
}
