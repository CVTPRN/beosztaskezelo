// Requests (absences, day-off, ideas…) and the shift market with approval-based handover.
"use strict";
import { ApiError, get, post, put } from "../api.js";
import { $, $$, h, raw, str, esc, btn, pill, panel, emptyState, icon, table, input, select, textarea, toast, openForm, confirmDialog,
  todayStr, currentMonth, addMonths, daysUntil, parseDate, fmtMonth, fmtDate, fmtDateLong, fmtDateTime, fmtRange, relTime } from "../ui.js";
import { KINDS, APPROVABLE, WEEKDAYS, statusPill, kindLabel, qs, matches, debounce, shiftChip, violationList } from "./common.js";

export function createRequests(ctx) {
  const { state } = ctx;
  const me = () => state.session?.employee_id;
  const isManager = () => ctx.isManager();
  const OPEN = ["pending", "awaiting_approval"];

  function requestActions(r, compact = false) {
    if (!OPEN.includes(r.status)) return r.target_name ? h`<small class="muted">Átvette: ${r.target_name}</small>` : "";
    const out = [];
    if (r.kind === "swap" && r.status === "pending" && r.target_employee === me()) {
      out.push(btn(compact ? "" : "Elfogadom", { action: "swap-accept", data: { id: r.id }, tone: "secondary", small: true, ico: "✓", title: "Csere elfogadása (utána vezetői jóváhagyás)" }));
      out.push(btn(compact ? "" : "Nem fogadom el", { action: "swap-decline", data: { id: r.id }, tone: "danger", small: true, ico: "✕", title: "Csere elutasítása" }));
    }
    if (isManager() && (APPROVABLE.includes(r.kind) || (["offer", "swap"].includes(r.kind) && r.status === "awaiting_approval")))
      out.push(btn(compact ? "" : r.kind === "idea" ? "Megvalósítjuk" : r.kind === "offer" ? "Átadás jóváhagyása" : r.kind === "swap" ? "Csere jóváhagyása" : "Jóváhagyás", { action: "decide", data: { id: r.id, status: "approved" }, tone: "secondary", small: true, ico: "✓", title: "Jóváhagyás" }));
    if (isManager() && r.employee_id !== me()) out.push(btn(compact ? "" : "Elutasítás", { action: "decide", data: { id: r.id, status: "rejected" }, tone: "danger", small: true, ico: "✕", title: "Elutasítás" }));
    if (r.employee_id === me()) out.push(btn("Visszavonás", { action: "decide", data: { id: r.id, status: "cancelled" }, small: true }));
    return h`<div class="actions nowrap">${out}</div>`;
  }
  function requestRows(rs, { compact = false } = {}) {
    const showEmp = isManager();
    const heads = [...(showEmp ? ["Munkatárs"] : []), "Típus", "Időszak", ...(compact ? [] : ["Részletek", "Beadva", "Állapot"]), ""];
    return table(heads, rs.map((r) => h`<tr>
      ${showEmp ? h`<td><b>${r.employee}</b></td>` : ""}<td>${kindLabel(r.kind)}${r.source === "wish" ? h`<br><small class="muted">beosztásigényből</small>` : ""}</td>
      <td>${fmtRange(r.day, r.end_day)}${r.shift ? h`<br><small class="muted">${r.shift} · ${r.position}</small>` : ""}${r.target_shift ? h`<br><small>⇄ ${fmtDate(r.target_shift.day)} · ${r.target_shift.shift} · ${r.target_shift.position}</small>` : ""}${r.target_name ? h`<br><small>${r.kind === "swap" ? "⇄" : "→"} ${r.target_name}</small>` : ""}</td>
      ${compact ? "" : h`<td class="wrap">${r.note || h`<span class="muted">—</span>`}</td><td><small class="muted" title="${fmtDateTime(r.created)}">${relTime(r.created)}</small></td>`}
      ${compact ? "" : h`<td>${statusPill(r.status)}</td>`}<td class="right">${requestActions(r, compact)}</td></tr>`), "requests");
  }

  const reqFilter = { tab: "pending", kind: "", q: "" };
  async function requests() {
    const [all, sum] = await Promise.all([get("/requests"), get("/summary" + qs({ month: state.month }))]);
    const base = all.filter((r) => r.kind !== "idea" && (r.kind !== "offer" || r.employee_id === me() || r.target_employee === me() || r.status === "awaiting_approval" || isManager()));
    const isOpen = (r) => OPEN.includes(r.status);
    const counts = { pending: base.filter(isOpen).length, closed: base.filter((r) => !isOpen(r)).length, all: base.length };
    const dl = sum.upcoming_deadline;
    return {
      html: h`${dl ? h`<div class="notice ${daysUntil(dl.deadline) <= 3 ? "warn" : ""}">⏰ A(z) <b>${fmtMonth(dl.month)}</b> havi beosztásigények leadási határideje: <b>${fmtDateLong(dl.deadline)}</b> (${daysUntil(dl.deadline) === 0 ? "ma" : daysUntil(dl.deadline) + " nap múlva"}).</div>` : ""}
      ${panel({
        title: isManager() ? "Kérelmek" : "Saját kérelmeim", subtitle: isManager() ? "Jóváhagyás után a távollét kötelező korlát. A publikált hónapok műszakátadásait itt hagyod jóvá." : "Itt követheted a beadott kérelmeid állapotát.",
        actions: btn("Új kérelem", { action: "new-request", tone: "primary", ico: "+" }),
        body: h`<div class="toolbar">
          <div class="tabs" role="tablist">${[["pending", "Nyitott"], ["closed", "Lezárt"], ["all", "Összes"]].map(([k, l]) => h`<button role="tab" class="tab ${reqFilter.tab === k ? "active" : ""}" aria-selected="${reqFilter.tab === k}" data-tab="${k}">${l} <span class="count">${counts[k]}</span></button>`)}</div>
          <select id="r-kind" aria-label="Típus szűrő"><option value="">Minden típus</option>${Object.entries(KINDS).filter(([k]) => k !== "idea").map(([k, v]) => h`<option value="${k}" ${raw(reqFilter.kind === k ? "selected" : "")}>${v.label}</option>`)}</select>
          ${isManager() ? h`<label class="search">${icon("🔍")}<input type="search" id="r-q" placeholder="Keresés névre…" value="${reqFilter.q}" aria-label="Keresés névre"></label>` : ""}
          </div><div id="req-list"></div>`,
      })}`,
      mount(root) {
        const draw = () => {
          const rs = base.filter((r) => (reqFilter.tab === "all" || (reqFilter.tab === "pending") === isOpen(r)) && (!reqFilter.kind || r.kind === reqFilter.kind) && matches(r.employee, reqFilter.q));
          $("#req-list", root).innerHTML = str(rs.length ? requestRows(rs) : emptyState({ ico: reqFilter.tab === "pending" ? "🎉" : "🗂️", title: reqFilter.tab === "pending" ? "Nincs nyitott kérelem" : "Nincs találat" }));
        };
        $$("[data-tab]", root).forEach((b) => (b.onclick = () => { reqFilter.tab = b.dataset.tab; $$("[data-tab]", root).forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b); }); draw(); }));
        $("#r-kind", root).onchange = (e) => { reqFilter.kind = e.target.value; draw(); };
        const q = $("#r-q", root); if (q) q.oninput = debounce((e) => { reqFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }

  async function swapAccept({ id }) {
    try { await post(`/swaps/${id}/accept`); toast("Csere elfogadva – vezetői jóváhagyásra vár."); }
    catch (err) { const vs = err.data?.violations; toast(vs?.length ? vs[0].message : err.message, "error", 9000); }
    ctx.refresh();
  }
  async function swapDecline({ id }) {
    const yes = await confirmDialog({ title: "Nem fogadod el a cserét?", message: "A kezdeményező értesítést kap.", confirmLabel: "Elutasítás", danger: true });
    if (!yes) return;
    await post(`/swaps/${id}/decline`);
    toast("Csere elutasítva.");
    ctx.refresh();
  }

  async function decide({ id, status }) {
    let note = "";
    if (status !== "approved") {
      const yes = await confirmDialog(status === "rejected"
        ? { title: "Elutasítod a kérelmet?", message: "A munkatárs értesítést kap a döntésről.", confirmLabel: "Elutasítás", danger: true }
        : { title: "Visszavonod a kérelmet?", message: "A visszavont kérelem nem állítható vissza, de újat bármikor beadhatsz.", confirmLabel: "Visszavonás", danger: true });
      if (!yes) return;
    }
    try {
      const r = await put("/requests/" + id, { status, note });
      toast(r.version ? `Átadás jóváhagyva – új beosztásverzió: v${r.version}.` : { approved: "Kérelem jóváhagyva.", rejected: "Kérelem elutasítva.", cancelled: "Kérelem visszavonva." }[status]);
    } catch (err) {
      const vs = err.data?.violations;
      toast(vs?.length ? vs[0].message : err.message, "error", 9000);
    }
    ctx.refresh();
  }

  async function newRequest({ kind = "vacation", assignment } = {}) {
    if (!me()) throw new ApiError("A fiókhoz nem tartozik munkavállaló, kérelmet nem adhat be.", 409);
    const today = todayStr();
    const from = state.month < currentMonth() ? currentMonth() : state.month;
    const months = [from, addMonths(from, 1)];
    const mine = (await Promise.all(months.map((m) => get("/my-assignments" + qs({ month: m }))))).flat().filter((a) => a.day >= today);
    const kinds = Object.entries(KINDS).filter(([k]) => k !== "idea" && k !== "swap").map(([k, v]) => [k, `${v.ico} ${v.label}`]);
    const defDay = state.month <= currentMonth() ? today : `${state.month}-01`;
    const ok = await openForm({
      title: kind === "offer" ? "Műszak átadása" : "Új kérelem",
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
            const opts = mine.filter((a) => !a.offered);
            shiftSel.innerHTML = opts.map((a) => `<option value="${a.id}"${String(a.id) === String(assignment) ? " selected" : ""}>${esc(`${fmtDate(a.day)} · ${a.shift} · ${a.position}${a.published ? "" : " (tervezet)"}`)}</option>`).join("");
            const empty = $("#shift-empty", form);
            empty.hidden = !!opts.length; shiftSel.disabled = !opts.length;
            empty.textContent = "Nincs olyan jövőbeli, még fel nem ajánlott műszakod, amelyre ez a kérelem beadható.";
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

  /* ---------------------------------------------------------------- market */
  const marketFilter = { claimable: false };
  async function market() {
    const [offers, staff] = await Promise.all([get("/requests" + qs({ kind: "offer" })), ctx.loadStaff()]);
    const myComp = staff.emp.get(me())?.competencies || [];
    const today = todayStr();
    const pos = (id) => staff.pos.get(id);
    const reason = (r) => r.employee_id === me() ? "Saját felajánlás"
      : r.day < today ? "A műszak már elmúlt"
      : r.position_id && !myComp.includes(pos(r.position_id)?.competency_id) ? "Nincs kompetenciád ehhez a pozícióhoz" : "";
    const open = offers.filter((r) => r.status === "pending" && r.employee_id !== me() && r.day >= today).sort((a, b) => !!reason(a) - !!reason(b) || a.day.localeCompare(b.day));
    const mine = offers.filter((r) => r.employee_id === me() || r.target_employee === me()).sort((a, b) => (!OPEN.includes(a.status)) - (!OPEN.includes(b.status)) || b.day.localeCompare(a.day));
    const card = (r) => {
      const why = reason(r), d = parseDate(r.day);
      const st = staff.shift_types.find((s) => s.code === r.shift);
      return h`<article class="offer ${why && r.employee_id !== me() ? "blocked" : ""}">
        <div class="date-badge"><b>${d.getDate()}</b><small>${new Intl.DateTimeFormat("hu-HU", { month: "short" }).format(d)}</small><small>${WEEKDAYS[d.getDay()]}</small></div>
        <div class="offer-body"><div class="offer-title">${st ? shiftChip(st) : ""} <b>${st?.name || "Műszak"}</b> · ${r.position || "ismeretlen pozíció"} ${r.month_published ? pill("publikált hónap", "info") : pill("tervezet", "wait")}</div>
          <small class="muted">${r.employee_id === me() ? "Saját felajánlásod" : "Felajánlotta: " + r.employee} · ${relTime(r.created)}${r.target_name ? ` · átvenné: ${r.target_name}` : ""}</small>
          ${r.note ? h`<p>„${r.note}”</p>` : ""}</div>
        <div class="offer-actions">${!OPEN.includes(r.status) || r.status === "awaiting_approval" ? statusPill(r.status) : r.employee_id === me() ? btn("Visszavonás", { action: "decide", data: { id: r.id, status: "cancelled" }, small: true })
          : btn("Átveszem", { action: "claim", data: { id: r.id }, tone: "primary", disabled: !!why, title: why || "Műszak átvétele", ico: "🤝" })}
          ${why && r.status === "pending" && r.employee_id !== me() ? h`<small class="muted">${why}</small>` : ""}</div>
      </article>`;
    };
    return {
      html: h`<div class="notice">🤝 Átvenni akkor tudsz egy műszakot, ha megvan a pozícióhoz szükséges kompetenciád, és a műszak nem ütközik a beosztásoddal, órakereteddel vagy pihenőidőddel – ezt a szerver ellenőrzi. <b>Tervezet</b> hónapban az átvétel azonnali, <b>publikált</b> hónapban vezetői jóváhagyás után kerül át a műszak (a hónapot nem kell tervezetre visszaállítani).</div>
        ${panel({
          title: "Átvehető műszakok", subtitle: `${open.length} nyitott felajánlás`, actions: h`<label class="check"><input type="checkbox" id="m-claimable" ${raw(marketFilter.claimable ? "checked" : "")}> Csak amit átvehetek</label>`,
          body: h`<div id="offer-list"></div>`,
        })}
        ${panel({ title: "Saját átadásaim és átvételeim", actions: me() ? btn("Műszak felajánlása", { action: "new-request", data: { kind: "offer" }, tone: "primary", ico: "+" }) : "",
          body: mine.length ? h`<div class="offers">${mine.map(card)}</div>` : emptyState({ ico: "🤝", title: "Még nem ajánlottál fel műszakot", text: "Ha valamelyik műszakod nem fér bele, itt átadhatod egy kollégának." }) })}`,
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
    const yes = await confirmDialog({ title: "Átveszed ezt a műszakot?", message: `${fmtDateLong(r.day)} · ${r.shift || ""} · ${r.position || ""}. ${r.month_published ? "A hónap publikált: az átadás vezetői jóváhagyás után válik érvényessé." : "A műszak azonnal a te beosztásodba kerül."}`, confirmLabel: "Átveszem" });
    if (!yes) return;
    try {
      const res = await post(`/offers/${id}/claim`);
      toast(res.status === "awaiting_approval" ? "Jelentkezésed rögzítettük – vezetői jóváhagyásra vár." : "Átvetted a műszakot – megtalálod a beosztásodban.");
    } catch (err) {
      const vs = err.data?.violations;
      if (vs?.length) await openForm({ title: "A műszak nem vehető át", body: violationList(vs), submitLabel: null, cancelLabel: "Bezárás" });
      else throw err;
    }
    ctx.refresh();
  }

  /* ---------------------------------------------------------------- ideas */
  async function ideas() {
    const rs = await get("/requests" + qs({ kind: "idea" }));
    return panel({
      title: "Ötletek és javaslatok", subtitle: isManager() ? "A csapat javaslatai a munka jobbá tételére" : "A saját beküldött ötleteid",
      actions: me() ? btn("Új ötlet", { action: "new-idea", tone: "primary", ico: "💡" }) : "",
      body: rs.length ? h`<div class="cards">${rs.map((r) => h`<article class="idea"><div class="idea-head">${statusPill(r.status)}<small class="muted" title="${fmtDateTime(r.created)}">${relTime(r.created)}</small></div>
        <p>${r.note}</p><div class="idea-foot"><small class="muted">${isManager() ? r.employee : ""}</small>${requestActions(r)}</div></article>`)}</div>`
        : emptyState({ ico: "💡", title: "Még nincs ötlet", text: "Minden jó változás egy ötlettel kezdődik." }),
    });
  }
  async function newIdea() {
    const ok = await openForm({
      title: "Új ötlet", subtitle: "Mi tenné könnyebbé a közös munkát?",
      body: textarea("Az ötleted", "note", { maxlength: 500, rows: 5, required: true, minlength: 5 }),
      submitLabel: "Beküldés", onSubmit: (f) => post("/requests", { kind: "idea", note: f.get("note") }),
    });
    if (ok) { toast("Köszönjük az ötletet! 💡"); ctx.refresh(); }
  }

  return { requests, market, ideas, requestRows, actions: { decide, "new-request": newRequest, claim, "new-idea": newIdea, "swap-accept": swapAccept, "swap-decline": swapDecline } };
}
