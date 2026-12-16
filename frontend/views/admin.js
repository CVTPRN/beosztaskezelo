// Administration: organisation, positions, competencies, employees, shift types, staffing, rules,
// optimisation weights, working-time frames, holidays, accounts and the audit log.
"use strict";
import { ApiError, get, post, put, del } from "../api.js";
import {
  $, $$, h, raw, str, btn, pill, panel, emptyState, table, icon, input, select, textarea, toggle, toast, openForm, confirmDialog,
  fmtMonth, fmtDate, fmtDateTime, relTime,
} from "../ui.js";
import { WEEKDAYS_MON, ROLE_LABELS, qs, matches, debounce, initials, fmtHours, compPill, colorDot, shiftChip } from "./common.js";

const AUDIT = {
  "account.create": "Fiók létrehozása", "account.update": "Fiók módosítása", "user.password": "Jelszócsere",
  "assignment.create": "Műszak hozzáadása", "assignment.update": "Műszak módosítása", "assignment.delete": "Műszak törlése", "assignment.handover": "Műszakátadás",
  "assignment.lock_many": "Műszakok zárolása", "schedule.clear": "Tervezet törlése", "schedule.restore": "Verzió visszaállítása", "schedule.version": "Verzió mentése",
  "month.approve": "Beosztás jóváhagyása", "month.publish": "Beosztás publikálása", "month.draft": "Visszaállítás tervezetre", "month.deadline": "Igényleadási határidő",
  "generation.start": "Generálás indítása", "generation.apply": "Generált beosztás alkalmazása",
  "employee.create": "Munkavállaló felvétele", "employee.update": "Munkavállaló módosítása", "employee.deactivate": "Munkavállaló inaktiválása",
  "section.create": "Részleg létrehozása", "section.update": "Részleg módosítása", "department.update": "Osztály módosítása",
  "position.create": "Pozíció létrehozása", "position.update": "Pozíció módosítása", "competency.create": "Kompetencia létrehozása", "competency.update": "Kompetencia módosítása",
  "shift_type.create": "Műszaktípus létrehozása", "shift_type.update": "Műszaktípus módosítása",
  "staffing.create": "Létszámszabály létrehozása", "staffing.update": "Létszámszabály módosítása", "staffing.delete": "Létszámszabály törlése",
  "config.rules": "Munkarendi szabályok új verziója", "config.weights": "Optimalizálási súlyok új verziója",
  "hour_frame.set": "Egyéni munkaidőkeret", "hour_frame.delete": "Egyéni munkaidőkeret törlése", "holiday.create": "Naptárnap felvétele", "holiday.delete": "Naptárnap törlése",
  "request.create": "Kérelem beadása", "request.approved": "Kérelem jóváhagyása", "request.rejected": "Kérelem elutasítása", "request.cancelled": "Kérelem visszavonása",
  "offer.claim": "Műszak átvétele", "swap.accept": "Műszakcsere elfogadása", "swap.decline": "Műszakcsere elutasítása", "assignment.swap": "Műszakcsere végrehajtása", "wishes.day": "Szabadnap/szabadság jelölése", "wishes.bulk": "Műszakjelölések tömeges módosítása", "wishes.submit": "Beosztásigény leadása", "preference.save": "Preferencia mentése",
  "document.publish": "Dokumentum publikálása", "device.update": "Eszközállapot", "evaluation.save": "Értékelés mentése", "evaluation.share": "Értékelés megosztása",
  "report.export": "Riport exportálása",
};
const CATEGORY = { hard: ["Kötelező (hard)", "bad"], soft: ["Optimalizálási (soft)", "wait"], config: ["Konfiguráció", "info"] };
const PRIORITY = { 2: "2. Minimumlétszám", 3: "3. Munkaidőkeret", 4: "4. Dolgozói preferenciák", 5: "5. Igazságos elosztás", 6: "6. Feltöltés a maximumig" };
const HOLIDAY_KINDS = { holiday: "Munkaszüneti nap", workday: "Áthelyezett munkanap", restday: "Áthelyezett pihenőnap" };
const bool = (f, k) => f.get(k) === "on";
const intOrNull = (v) => (v === "" || v == null ? null : +v);
const activePill = (a) => pill(a ? "Aktív" : "Inaktív", a ? "good" : "");

export function createAdmin(ctx) {
  const { state } = ctx;
  const saved = (msg) => { ctx.invalidateStaff(); toast(msg); ctx.refresh(); };

  /* ---------------------------------------------------------------- department & sections */
  async function sections() {
    const s = await ctx.loadStaff();
    const posCount = (id) => s.positions.filter((p) => p.section_id === id && p.active).length;
    return h`${panel({
      title: s.department?.name || "Osztály", subtitle: s.institution?.name || "",
      actions: btn("Szerkesztés", { action: "department", small: true, ico: "✎" }),
      body: h`<p class="muted small">A szervezeti egységek, pozíciók és szabályok nincsenek a kódba égetve: minden itt és a további adminisztrációs menüpontokban módosítható. A változtatások az auditnaplóba kerülnek, és nem módosítják visszamenőleg a publikált beosztásokat.</p>`,
    })}${panel({
      title: "Részlegek", subtitle: `${s.sections.filter((x) => x.active).length} aktív részleg`,
      actions: btn("Új részleg", { action: "section", tone: "primary", ico: "+" }),
      body: table(["Részleg", "Kód", "Aktív pozíciók", "Sorrend", "Állapot", ""], s.sections.map((x) => h`<tr class="${x.active ? "" : "inactive"}">
        <td>${colorDot(x.color)} <b>${x.name}</b></td><td><code>${x.code}</code></td><td>${posCount(x.id)}</td><td>${x.sort_order}</td><td>${activePill(x.active)}</td>
        <td class="right">${btn("Szerkesztés", { action: "section", data: { id: x.id }, small: true })}</td></tr>`)),
    })}`;
  }
  async function departmentForm() {
    const s = await ctx.loadStaff();
    const ok = await openForm({
      title: "Osztály adatai",
      body: h`${input("Intézmény neve", "institution_name", { value: s.institution?.name || "", required: true, minlength: 2, maxlength: 160 })}${input("Osztály neve", "name", { value: s.department?.name || "", required: true, minlength: 2, maxlength: 160 })}`,
      onSubmit: (f) => put("/department", { name: f.get("name"), institution_name: f.get("institution_name") }),
    });
    if (ok) saved("Osztály mentve.");
  }
  async function sectionForm({ id } = {}) {
    const s = await ctx.loadStaff();
    const x = s.sec.get(+id) || { code: "", name: "", color: "#0b7a76", sort_order: (s.sections.length + 1) * 10, active: true };
    const ok = await openForm({
      title: x.id ? x.name : "Új részleg",
      body: h`<div class="grid-fields">${input("Név", "name", { value: x.name, required: true, minlength: 2, maxlength: 120 })}${input("Kód", "code", { value: x.code, required: true, maxlength: 40 })}</div>
        <div class="grid-fields">${input("Szín", "color", { type: "color", value: x.color })}${input("Sorrend", "sort_order", { type: "number", value: x.sort_order, min: 0, max: 1000 })}</div>
        ${toggle("Aktív", "active", x.active, "Inaktív részleg pozícióira nem történik beosztás.")}`,
      onSubmit: (f) => (x.id ? put : post)("/sections" + (x.id ? "/" + x.id : ""), { name: f.get("name"), code: f.get("code"), color: f.get("color"), sort_order: +f.get("sort_order"), active: bool(f, "active") }),
    });
    if (ok) saved("Részleg mentve.");
  }

  /* ---------------------------------------------------------------- positions */
  async function positions() {
    const [s, stats] = await Promise.all([ctx.loadStaff(), get("/org/stats")]);
    const holders = (p) => stats.competency_holders[p.competency_id] || 0;
    const act = s.positions.filter((p) => p.active);
    const sum = (k) => act.reduce((a, p) => a + p[k], 0);
    return panel({
      title: "Pozíciók (munkavégzési helyek)", subtitle: `${act.length} aktív pozíció · alapértelmezett létszám műszakonként: minimum ${sum("default_min")}, maximum ${sum("default_max")} fő`,
      actions: btn("Új pozíció", { action: "position", tone: "primary", ico: "+" }),
      body: s.sections.map((sec) => {
        const ps = s.positions.filter((p) => p.section_id === sec.id);
        if (!ps.length) return "";
        return h`<h3 class="sub">${colorDot(sec.color)} ${sec.name}</h3>${table(["Pozíció", "Munkahelyek", "Szükséges kompetencia", "Min", "Max", "Kompetens aktív dolgozó", "Állapot", ""], ps.map((p) => h`<tr class="${p.active ? "" : "inactive"}">
          <td><b>${p.name}</b> <code>${p.code}</code></td><td>${p.stations.length > 1 ? h`${p.stations.join(" + ")} ${pill("összevont", "info")}` : p.stations.join("")}</td>
          <td>${compPill(s.comp.get(p.competency_id))}</td><td>${p.default_min}</td><td>${p.default_max}</td><td>${holders(p)} fő</td><td>${activePill(p.active)}</td>
          <td class="right">${btn("Szerkesztés", { action: "position", data: { id: p.id }, small: true })}</td></tr>`))}`;
      }),
    });
  }
  async function positionForm({ id } = {}) {
    const s = await ctx.loadStaff();
    const p = s.pos.get(+id) || { section_id: s.sections[0]?.id, code: "", name: "", stations: [], competency_id: s.competencies[0]?.id, default_min: 1, default_max: 1, sort_order: (s.positions.length + 1) * 10, active: true };
    const ok = await openForm({
      title: p.id ? p.name : "Új pozíció", wide: true,
      body: h`<div class="grid-fields">${input("Név", "name", { value: p.name, required: true, maxlength: 120 })}${input("Kód", "code", { value: p.code, required: true, maxlength: 40 })}</div>
        <div class="grid-fields">${select("Részleg", "section_id", s.sections.map((x) => [x.id, x.name]), { value: p.section_id })}${select("Szükséges kompetencia", "competency_id", s.competencies.map((c) => [c.id, c.name]), { value: p.competency_id })}</div>
        ${input("Munkahelyek", "stations", { value: p.stations.join(", "), hint: "Vesszővel elválasztva. Több munkahely esetén összevont egységként kezeljük: a létszám a munkahelyekre együttesen vonatkozik (pl. F/6, F/ül)." })}
        <div class="grid-fields">${input("Alapértelmezett minimum (fő/műszak)", "default_min", { type: "number", value: p.default_min, min: 0, max: 30, required: true })}${input("Alapértelmezett maximum (fő/műszak)", "default_max", { type: "number", value: p.default_max, min: 0, max: 30, required: true })}</div>
        <div class="grid-fields">${input("Sorrend", "sort_order", { type: "number", value: p.sort_order, min: 0, max: 1000 })}<div class="field">${toggle("Aktív", "active", p.active, "Inaktív pozícióra nem lehet beosztani.")}</div></div>
        <p class="hint">Napi, heti, műszakonkénti vagy időszakos eltéréseket a Létszámkövetelmények menüpontban adhatsz meg.</p>`,
      onSubmit(f) {
        if (+f.get("default_max") < +f.get("default_min")) throw new ApiError("A maximum nem lehet kisebb a minimumnál.", 422, { errors: [{ field: "default_max", message: "nem lehet kisebb a minimumnál" }] });
        return (p.id ? put : post)("/positions" + (p.id ? "/" + p.id : ""), {
          name: f.get("name"), code: f.get("code"), section_id: +f.get("section_id"), competency_id: +f.get("competency_id"),
          stations: f.get("stations").split(",").map((x) => x.trim()).filter(Boolean), default_min: +f.get("default_min"), default_max: +f.get("default_max"),
          sort_order: +f.get("sort_order"), active: bool(f, "active"),
        });
      },
    });
    if (ok) saved("Pozíció mentve.");
  }

  /* ---------------------------------------------------------------- competencies */
  async function competencies() {
    const [s, comps, stats] = await Promise.all([ctx.loadStaff(), get("/competencies"), get("/org/stats")]);
    const groups = new Map();
    comps.filter((c) => c.hierarchy_group).forEach((c) => { if (!groups.has(c.hierarchy_group)) groups.set(c.hierarchy_group, []); groups.get(c.hierarchy_group).push(c); });
    groups.forEach((v) => v.sort((a, b) => a.hierarchy_level - b.hierarchy_level));
    const name = (id) => s.comp.get(id)?.name || id;
    return h`${panel({
      title: "Kompetenciahierarchiák", subtitle: "A magasabb szint alapértelmezetten magában foglalja az alacsonyabb szinteket. Dolgozónként kivétel adható.",
      body: groups.size ? [...groups].map(([g, cs]) => h`<div class="ladder"><small class="muted">Csoport: <code>${g}</code></small><div class="ladder-steps">${cs.map((c, i) => h`${i ? h`<span class="ladder-arrow" aria-hidden="true">→</span>` : ""}<span class="ladder-step">${compPill(c)}<small>${c.hierarchy_level}. szint</small></span>`)}</div></div>`)
        : emptyState({ ico: "🪜", title: "Nincs hierarchia megadva" }),
    })}${panel({
      title: "Kompetenciák", subtitle: `${stats.active_employees} aktív munkavállaló`,
      actions: btn("Új kompetencia", { action: "competency", tone: "primary", ico: "+" }),
      body: table(["Kompetencia", "Kód", "Hierarchia", "Magában foglalja", "Aktív birtokos", "Pozíciók", "Állapot", ""], comps.map((c) => h`<tr class="${c.active ? "" : "inactive"}">
        <td>${compPill(c)}${c.description ? h`<br><small class="muted">${c.description}</small>` : ""}</td><td><code>${c.code}</code></td>
        <td>${c.hierarchy_group ? h`${c.hierarchy_group} · ${c.hierarchy_level}. szint` : h`<span class="muted">önálló</span>`}</td>
        <td>${c.implies.length ? c.implies.map(name).join(", ") : h`<span class="muted">—</span>`}</td><td>${stats.competency_holders[c.id] || 0} fő</td>
        <td class="wrap">${s.positions.filter((p) => p.competency_id === c.id && p.active).map((p) => p.code).join(", ") || h`<span class="muted">—</span>`}</td>
        <td>${activePill(c.active)}</td><td class="right">${btn("Szerkesztés", { action: "competency", data: { id: c.id }, small: true })}</td></tr>`)),
    })}`;
  }
  async function competencyForm({ id } = {}) {
    const s = await ctx.loadStaff();
    const c = s.comp.get(+id) || { code: "", name: "", description: "", hierarchy_group: "", hierarchy_level: "", color: "#3b4f8f", sort_order: (s.competencies.length + 1) * 10, active: true };
    const groups = [...new Set(s.competencies.map((x) => x.hierarchy_group).filter(Boolean))];
    const ok = await openForm({
      title: c.id ? c.name : "Új kompetencia",
      body: h`<div class="grid-fields">${input("Név", "name", { value: c.name, required: true, minlength: 2, maxlength: 120 })}${input("Kód", "code", { value: c.code, required: true, maxlength: 40 })}</div>
        ${textarea("Leírás", "description", { value: c.description, maxlength: 500, rows: 2 })}
        <div class="grid-fields">${input("Hierarchiacsoport", "hierarchy_group", { value: c.hierarchy_group || "", list: "hg-list", maxlength: 40, hint: "Üresen hagyva önálló kompetencia (pl. Triázs, Műszakvezető)." })}${input("Szint a csoportban", "hierarchy_level", { type: "number", value: c.hierarchy_level ?? "", min: 1, max: 20, hint: "Magasabb szint magában foglalja az alacsonyabbakat." })}</div>
        <datalist id="hg-list">${groups.map((g) => h`<option value="${g}">`)}</datalist>
        <div class="grid-fields">${input("Szín", "color", { type: "color", value: c.color })}${input("Sorrend", "sort_order", { type: "number", value: c.sort_order, min: 0, max: 1000 })}</div>
        ${toggle("Aktív", "active", c.active)}`,
      onSubmit: (f) => (c.id ? put : post)("/competencies" + (c.id ? "/" + c.id : ""), {
        name: f.get("name"), code: f.get("code"), description: f.get("description") || "", hierarchy_group: f.get("hierarchy_group") || null,
        hierarchy_level: intOrNull(f.get("hierarchy_level")), color: f.get("color"), sort_order: +f.get("sort_order"), active: bool(f, "active"),
      }),
    });
    if (ok) saved("Kompetencia mentve.");
  }

  /* ---------------------------------------------------------------- employees */
  const empFilter = { q: "", status: "active", comp: "", level: "" };
  async function employees() {
    const s = await ctx.loadStaff();
    const ladder = s.competencies.filter((c) => c.hierarchy_group);
    return {
      html: panel({
        title: "Munkavállalók", subtitle: `${s.employees.filter((e) => e.active).length} aktív · ${s.employees.filter((e) => !e.active).length} inaktív · kizárólag fiktív tesztadatok`,
        actions: btn("Új munkavállaló", { action: "employee", tone: "primary", ico: "+" }),
        body: h`<div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="em-q" placeholder="Név, azonosító, munkakör…" value="${empFilter.q}" aria-label="Keresés"></label>
          <select id="em-status" aria-label="Állapot"><option value="active">Aktívak</option><option value="inactive">Inaktívak</option><option value="">Mindenki</option></select>
          <select id="em-level" aria-label="Legmagasabb szint"><option value="">Minden szint</option>${ladder.map((c) => h`<option value="${c.id}">Legmagasabb: ${c.name}</option>`)}</select>
          <select id="em-comp" aria-label="Kompetencia"><option value="">Minden kompetencia</option>${s.competencies.map((c) => h`<option value="${c.id}">${c.name}</option>`)}</select>
          <span class="muted small" id="em-count"></span></div><div id="em-list"></div>`,
      }),
      mount(root) {
        $("#em-status", root).value = empFilter.status; $("#em-level", root).value = empFilter.level; $("#em-comp", root).value = empFilter.comp;
        const draw = () => {
          const list = s.employees.filter((e) => (matches(e.name, empFilter.q) || matches(e.code, empFilter.q) || matches(e.job, empFilter.q))
            && (empFilter.status === "" || (empFilter.status === "active") === !!e.active) && (!empFilter.comp || e.competencies.includes(+empFilter.comp))
            && (!empFilter.level || e.highest_level === +empFilter.level));
          $("#em-count", root).textContent = `${list.length} találat`;
          $("#em-list", root).innerHTML = str(list.length ? table(["Munkavállaló", "Kompetenciák (érvényes)", "Foglalkoztatás", "Túlóra", "Fiók", "Állapot", ""], list.map((e) => h`<tr class="${e.active ? "" : "inactive"}">
            <td><div class="person"><span class="avatar" aria-hidden="true">${initials(e.name)}</span><div><b>${e.name}</b><small class="muted">${e.code} · ${e.job}</small></div></div></td>
            <td class="wrap">${e.competencies.map((c) => compPill(s.comp.get(c)))}${e.exceptions.length ? h` ${pill(`${e.exceptions.length} kivétel`, "wait")}` : ""}</td>
            <td>${e.employment_pct}%${e.individual_monthly_hours ? h`<br><small class="muted">egyéni: ${e.individual_monthly_hours} ó/hó</small>` : ""}</td>
            <td>${e.overtime_allowed ? "engedélyezett" : pill("tiltva", "")}</td><td>${(e.accounts || []).map((a) => h`<code>${a.username}</code> `)}</td>
            <td>${activePill(e.active)}</td><td class="right">${btn("Szerkesztés", { action: "employee", data: { id: e.id }, small: true })}</td></tr>`))
            : emptyState({ ico: "🔍", title: "Nincs találat" }));
        };
        $("#em-q", root).oninput = debounce((e) => { empFilter.q = e.target.value; draw(); });
        $("#em-status", root).onchange = (e) => { empFilter.status = e.target.value; draw(); };
        $("#em-level", root).onchange = (e) => { empFilter.level = e.target.value; draw(); };
        $("#em-comp", root).onchange = (e) => { empFilter.comp = e.target.value; draw(); };
        draw();
      },
    };
  }
  async function employeeForm({ id } = {}) {
    const s = await ctx.loadStaff();
    const e = s.emp.get(+id) || { name: "", job: "Ápoló", code: "", active: true, employment_pct: 100, individual_monthly_hours: null, overtime_allowed: true, competencies: [], exceptions: [] };
    const jobs = [...new Set(s.employees.map((x) => x.job))];
    const groups = new Map();
    s.competencies.forEach((c) => { const g = c.hierarchy_group || ""; if (!groups.has(g)) groups.set(g, []); groups.get(g).push(c); });
    const ok = await openForm({
      title: e.id ? e.name : "Új munkavállaló", subtitle: e.id ? `${e.code} · adatlap` : "Fiktív tesztmunkavállaló felvétele", wide: true,
      body: h`<div class="grid-fields">${input("Név", "name", { value: e.name, required: true, minlength: 2, maxlength: 100 })}${input("Munkakör", "job", { value: e.job, required: true, minlength: 2, maxlength: 80, list: "job-list" })}</div>
        <datalist id="job-list">${jobs.map((j) => h`<option value="${j}">`)}</datalist>
        <div class="grid-fields">${input("Azonosító", "code", { value: e.code, maxlength: 20, hint: e.id ? "" : "Üresen hagyva automatikusan generált." })}${input("Foglalkoztatási arány (%)", "employment_pct", { type: "number", value: e.employment_pct, min: 1, max: 100, required: true, hint: "Részmunkaidő esetén arányosan csökken a havi keret." })}</div>
        <div class="grid-fields">${input("Egyéni havi munkaidőkeret (óra)", "individual_monthly_hours", { type: "number", value: e.individual_monthly_hours ?? "", min: 1, max: 300, hint: "Üresen: munkanapok × napi alapóra × arány." })}
          <div class="field">${toggle("Túlóra engedélyezett", "overtime_allowed", e.overtime_allowed, "Ha tiltva, a dolgozói vállalástól függetlenül nem kaphat túlórát.")}</div></div>
        <fieldset class="checklist comp-select"><legend>Kompetenciák <small class="muted">– magasabb szint kiválasztásakor az alacsonyabbak automatikusan bejelölődnek, de egyenként eltávolíthatók (kivétel).</small></legend>
          ${[...groups].map(([g, cs]) => h`<div class="comp-group">${g ? h`<small class="muted">Hierarchia: ${g}</small>` : h`<small class="muted">Önálló kompetenciák</small>`}
            ${cs.sort((a, b) => (a.hierarchy_level ?? 0) - (b.hierarchy_level ?? 0)).map((c) => h`<label class="${c.active ? "" : "inactive"}"><input type="checkbox" name="competencies" value="${c.id}" data-group="${g}" data-level="${c.hierarchy_level ?? ""}" ${raw(e.competencies.includes(c.id) ? "checked" : "")}> ${compPill(c)}</label>`)}</div>`)}
        </fieldset>
        ${toggle("Aktív munkavállaló", "active", e.active, "Inaktiváláskor a dolgozó munkamenetei azonnal megszűnnek, nem tud bejelentkezni és nem osztható be.")}`,
      onMount(form) {
        $$('input[name="competencies"]', form).forEach((cb) => cb.addEventListener("change", () => {
          if (!cb.checked || !cb.dataset.group) return;
          $$(`input[name="competencies"][data-group="${CSS.escape(cb.dataset.group)}"]`, form).forEach((o) => { if (+o.dataset.level < +cb.dataset.level) o.checked = true; });
        }));
      },
      async onSubmit(f) {
        const body = {
          name: f.get("name"), job: f.get("job"), code: f.get("code") || null, employment_pct: +f.get("employment_pct"),
          individual_monthly_hours: intOrNull(f.get("individual_monthly_hours")), overtime_allowed: bool(f, "overtime_allowed"),
          active: bool(f, "active"), competencies: f.getAll("competencies").map(Number),
        };
        if (e.id && e.active && !body.active && !(await confirmDialog({ title: "Inaktiválod a munkavállalót?", message: "A bejelentkezés tiltásra kerül, az aktív munkamenetek megszűnnek, és nem lesz beosztható. A meglévő jövőbeli műszakjait át kell osztani.", confirmLabel: "Inaktiválás", danger: true }))) return false;
        return (e.id ? put : post)("/employees" + (e.id ? "/" + e.id : ""), body);
      },
    });
    if (ok) {
      if (ok.future_assignments) toast(`Inaktiválva. ${ok.future_assignments} jövőbeli műszakját át kell osztani (a Beosztás nézet hibaként jelzi).`, "info", 9000);
      saved(e.id ? "Munkavállaló mentve." : "Munkavállaló felvéve.");
    }
  }

  /* ---------------------------------------------------------------- shift types */
  async function shiftTypes() {
    const s = await ctx.loadStaff();
    const end = (st) => { const [hh, mm] = st.start_time.split(":").map(Number); const t = hh * 60 + mm + st.duration_minutes; const d = Math.floor(t / 1440); return `${String(Math.floor((t % 1440) / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}${d ? " (másnap)" : ""}`; };
    return panel({
      title: "Műszaktípusok", subtitle: "Az időpontok konfigurálható tesztalapértékek. Módosításuk csak az új beosztásokra hat; a meglévő műszakok megtartják rögzített idejüket.",
      actions: btn("Új műszaktípus", { action: "shift-type", tone: "primary", ico: "+" }),
      body: table(["Műszak", "Kezdés", "Befejezés", "Hossz", "Típus", "Használható részlegek", "Állapot", ""], s.shift_types.map((st) => h`<tr class="${st.active ? "" : "inactive"}">
        <td>${shiftChip(st)} <b>${st.name}</b></td><td>${st.start_time}</td><td>${end(st)}</td><td>${st.duration_minutes / 60} óra</td><td>${st.is_night ? "éjszakai" : "nappali"}</td>
        <td class="wrap">${st.section_ids.length ? st.section_ids.map((id) => s.sec.get(id)?.name).join(", ") : h`<span class="muted">minden részleg</span>`}</td>
        <td>${activePill(st.active)}</td><td class="right">${btn("Szerkesztés", { action: "shift-type", data: { id: st.id }, small: true })}</td></tr>`)),
    });
  }
  async function shiftTypeForm({ id } = {}) {
    const s = await ctx.loadStaff();
    const st = s.st.get(+id) || { code: "", name: "", start_time: "07:00", duration_minutes: 720, is_night: false, color: "#0a6f6b", sort_order: (s.shift_types.length + 1) * 10, active: true, section_ids: [] };
    const ok = await openForm({
      title: st.id ? st.name : "Új műszaktípus",
      body: h`<div class="grid-fields">${input("Név", "name", { value: st.name, required: true, minlength: 2, maxlength: 80 })}${input("Jelölés", "code", { value: st.code, required: true, maxlength: 8 })}</div>
        <div class="grid-fields">${input("Kezdés", "start_time", { type: "time", value: st.start_time, required: true })}${input("Hossz (óra)", "hours", { type: "number", value: st.duration_minutes / 60, min: 1, max: 24, step: 0.25, required: true, hint: "Éjfélen, hónap- és évhatáron átnyúló műszak is megadható." })}</div>
        <div class="grid-fields">${input("Szín", "color", { type: "color", value: st.color })}${input("Sorrend", "sort_order", { type: "number", value: st.sort_order, min: 0, max: 1000 })}</div>
        ${toggle("Éjszakai műszak", "is_night", st.is_night, "Az éjszaka utáni nappali tiltás és az éjszakai méltányos elosztás ehhez igazodik.")}
        <fieldset class="checklist"><legend>Használható részlegek <small class="muted">– üresen hagyva minden részlegen</small></legend>${s.sections.map((x) => h`<label><input type="checkbox" name="section_ids" value="${x.id}" ${raw(st.section_ids.includes(x.id) ? "checked" : "")}> ${x.name}</label>`)}</fieldset>
        ${toggle("Aktív", "active", st.active)}`,
      onSubmit: (f) => (st.id ? put : post)("/shift-types" + (st.id ? "/" + st.id : ""), {
        name: f.get("name"), code: f.get("code"), start_time: f.get("start_time"), duration_minutes: Math.round(+f.get("hours") * 60), is_night: bool(f, "is_night"),
        color: f.get("color"), sort_order: +f.get("sort_order"), active: bool(f, "active"), section_ids: f.getAll("section_ids").map(Number),
      }),
    });
    if (ok) saved("Műszaktípus mentve.");
  }

  /* ---------------------------------------------------------------- staffing requirements */
  const scopeText = (r, s) => [
    r.specific_date ? `dátum: ${fmtDate(r.specific_date, false)}` : "",
    r.holidays_only ? "munkaszüneti napokon" : "",
    r.weekday != null ? WEEKDAYS_MON[r.weekday] : "",
    r.valid_from || r.valid_to ? `${r.valid_from ? fmtDate(r.valid_from, false) : "…"} – ${r.valid_to ? fmtDate(r.valid_to, false) : "…"}` : "",
    r.shift_type_id ? `${s.st.get(r.shift_type_id)?.name || "?"} műszak` : "",
  ].filter(Boolean).join(" · ") || "mindig";
  async function staffing() {
    const [s, rules] = await Promise.all([ctx.loadStaff(), get("/staffing-rules")]);
    const act = s.activePositions;
    return h`${panel({
      title: "Alapértelmezett létszám", subtitle: `Minden műszakra és napra érvényes, ha nincs eltérő szabály. Összesen: minimum ${act.reduce((a, p) => a + p.default_min, 0)}, maximum ${act.reduce((a, p) => a + p.default_max, 0)} fő műszakonként.`,
      body: table(["Részleg", "Pozíció", "Minimum", "Maximum", ""], act.map((p) => h`<tr><td>${s.sec.get(p.section_id)?.name}</td><td><b>${p.name}</b></td><td>${p.default_min}</td><td>${p.default_max}</td><td class="right">${btn("Szerkesztés", { action: "position", data: { id: p.id }, small: true })}</td></tr>`), "compact"),
    })}${panel({
      title: "Eltérő létszámszabályok", subtitle: "A legspecifikusabb szabály érvényes: konkrét dátum > munkaszüneti nap > időszak > a hét napja > műszaktípus.",
      actions: btn("Új szabály", { action: "staffing-rule", tone: "primary", ico: "+" }),
      body: rules.length ? table(["Pozíció", "Hatókör", "Minimum", "Maximum", "Megjegyzés", "Állapot", ""], rules.map((r) => h`<tr class="${r.active ? "" : "inactive"}">
        <td><b>${s.pos.get(r.position_id)?.name || "?"}</b></td><td>${scopeText(r, s)}</td><td>${r.min_staff}</td><td>${r.max_staff}</td><td class="wrap">${r.note || h`<span class="muted">—</span>`}</td>
        <td>${activePill(r.active)}</td><td class="right nowrap">${btn("", { action: "staffing-rule", data: { id: r.id }, small: true, ico: "✎", title: "Szerkesztés" })}${btn("", { action: "staffing-delete", data: { id: r.id }, small: true, ico: "🗑", tone: "danger", title: "Törlés" })}</td></tr>`))
        : emptyState({ ico: "📏", title: "Nincs eltérő szabály", text: "Minden napon az alapértelmezett létszám érvényes." }),
    })}`;
  }
  async function staffingForm({ id } = {}) {
    const [s, rules] = await Promise.all([ctx.loadStaff(), id ? get("/staffing-rules") : []]);
    const r = rules.find((x) => x.id === +id) || { position_id: s.activePositions[0]?.id, shift_type_id: null, weekday: null, specific_date: null, valid_from: null, valid_to: null, holidays_only: false, min_staff: 1, max_staff: 1, note: "", active: true };
    const ok = await openForm({
      title: r.id ? "Létszámszabály szerkesztése" : "Új létszámszabály", wide: true,
      body: h`<div class="grid-fields">${select("Pozíció", "position_id", s.positions.map((p) => [p.id, p.name]), { value: r.position_id })}${select("Műszaktípus", "shift_type_id", [["", "Minden műszak"], ...s.shift_types.map((x) => [x.id, x.name])], { value: r.shift_type_id ?? "" })}</div>
        <div class="grid-fields">${select("A hét napja", "weekday", [["", "Minden nap"], ...WEEKDAYS_MON.map((d, i) => [i, d])], { value: r.weekday ?? "" })}${input("Konkrét dátum", "specific_date", { type: "date", value: r.specific_date || "" })}</div>
        <div class="grid-fields">${input("Időszak kezdete", "valid_from", { type: "date", value: r.valid_from || "" })}${input("Időszak vége", "valid_to", { type: "date", value: r.valid_to || "" })}</div>
        ${toggle("Csak munkaszüneti napokon", "holidays_only", r.holidays_only)}
        <div class="grid-fields">${input("Minimum (fő)", "min_staff", { type: "number", value: r.min_staff, min: 0, max: 30, required: true })}${input("Maximum (fő)", "max_staff", { type: "number", value: r.max_staff, min: 0, max: 30, required: true })}</div>
        ${input("Megjegyzés", "note", { value: r.note, maxlength: 300 })}${toggle("Aktív", "active", r.active)}`,
      onSubmit: (f) => (r.id ? put : post)("/staffing-rules" + (r.id ? "/" + r.id : ""), {
        position_id: +f.get("position_id"), shift_type_id: intOrNull(f.get("shift_type_id")), weekday: intOrNull(f.get("weekday")),
        specific_date: f.get("specific_date") || null, valid_from: f.get("valid_from") || null, valid_to: f.get("valid_to") || null,
        holidays_only: bool(f, "holidays_only"), min_staff: +f.get("min_staff"), max_staff: +f.get("max_staff"), note: f.get("note") || "", active: bool(f, "active"),
      }),
    });
    if (ok) saved("Létszámszabály mentve.");
  }
  async function staffingDelete({ id }) {
    if (!(await confirmDialog({ title: "Törlöd a létszámszabályt?", message: "A törlés az auditnaplóba kerül; a publikált beosztásokat nem módosítja.", confirmLabel: "Törlés", danger: true }))) return;
    await del("/staffing-rules/" + id);
    saved("Létszámszabály törölve.");
  }

  /* ---------------------------------------------------------------- versioned rules / weights */
  function configField(item, value, disabled) {
    if (item.type === "bool") return disabled
      ? h`<div class="cfg-row cfg-static"><b>${item.label}</b> ${pill(value ? "bekapcsolva" : "kikapcsolva", value ? "good" : "")}${item.locked ? h` <small class="muted">· nem kapcsolható ki</small>` : ""}${item.hint ? h`<small class="hint">${item.hint}</small>` : ""}</div>`
      : h`<div class="cfg-row">${toggle(item.label, item.key, value, item.hint)}</div>`;
    return h`<div class="cfg-row">${input(item.label + (item.unit ? ` (${item.unit})` : ""), item.key, { type: "number", value, min: item.min ?? 0, max: item.max, step: item.step ?? 1, required: true, hint: item.hint, disabled })}</div>`;
  }
  async function configPage(kind) {
    const isAdmin = ctx.isAdmin();
    const [cfg, history] = await Promise.all([get(`/config/${kind}`), get(`/config/${kind}/history`)]);
    const groups = new Map();
    for (const it of cfg.schema) {
      const g = kind === "rules" ? it.category : it.group === "solver" ? "solver" : it.priority;
      if (!groups.has(g)) groups.set(g, []);
      groups.get(g).push(it);
    }
    const groupTitle = (g) => kind === "rules" ? CATEGORY[g][0] : g === "solver" ? "Futtatási beállítások" : PRIORITY[g] || `${g}. prioritás`;
    const changed = (v) => Object.keys(v.data).filter((k) => history.find((x) => x.version === v.version - 1)?.data[k] !== v.data[k] && history.some((x) => x.version === v.version - 1));
    const label = (k) => cfg.schema.find((x) => x.key === k)?.label || k;
    return {
      html: h`${panel({
        title: kind === "rules" ? "Munkarendi szabályok" : "Optimalizálási beállítások", subtitle: `Érvényes verzió: v${cfg.version}. Mentéskor új verzió jön létre; a publikált beosztásokat nem módosítja.`,
        body: h`<form id="cfg-form" class="cfg-form">${kind === "rules" ? h`<p class="notice">Ezek a megrendelővel egyeztetett tesztbeállítások. Éles használat előtt HR-es és munkajogi validáció szükséges.</p>`
          : h`<p class="notice">Prioritási sorrend: 1. kötelező szabályok (mindig betartva) → 2. minimumlétszám → 3. munkaidőkeret → 4. preferenciák → 5. igazságos elosztás → 6. feltöltés a maximumig. A súlyok egymáshoz viszonyított nagysága határozza meg a kompromisszumokat; a generátor két fázisban előbb a létszámhiányt minimalizálja.</p>`}
          ${[...groups].map(([g, items]) => h`<fieldset class="cfg-group"><legend>${kind === "rules" ? pill(...CATEGORY[g]) : groupTitle(g)}</legend>${items.map((it) => configField(it, cfg.data[it.key], !isAdmin || it.locked))}</fieldset>`)}
          ${isAdmin ? h`<div class="cfg-actions">${input("Változtatás indoklása", "note", { maxlength: 300, placeholder: "Pl. megrendelői egyeztetés alapján" })}${btn("Mentés új verzióként", { type: "submit", tone: "primary", ico: "💾" })}</div>` : ""}
        </form>`,
      })}${panel({
        title: "Verziótörténet", subtitle: `${history.length} verzió`,
        body: table(["Verzió", "Időpont", "Szerző", "Változások", "Indoklás"], history.map((v) => h`<tr><td>${pill("v" + v.version, v.version === cfg.version ? "good" : "")}</td><td title="${fmtDateTime(v.created)}">${relTime(v.created)}</td><td>${v.author}</td>
          <td class="wrap">${changed(v).length ? changed(v).map((k) => h`<div><small>${label(k)}: <b>${String(history.find((x) => x.version === v.version - 1).data[k])} → ${String(v.data[k])}</b></small></div>`) : h`<span class="muted">${v.version === 1 ? "kezdeti értékek" : "—"}</span>`}</td>
          <td class="wrap">${v.note || h`<span class="muted">—</span>`}</td></tr>`)),
      })}`,
      mount(root) {
        const form = $("#cfg-form", root);
        if (!isAdmin) return;
        form.onsubmit = async (e) => {
          e.preventDefault();
          const f = new FormData(form), data = {};
          for (const it of cfg.schema) data[it.key] = it.type === "bool" ? (it.locked ? cfg.data[it.key] : f.get(it.key) === "on") : it.locked ? cfg.data[it.key] : +f.get(it.key);
          try {
            const res = await put(`/config/${kind}`, { data, note: f.get("note") || "" });
            toast(Object.keys(res.changed).length ? `Új verzió mentve: v${res.version}.` : `Nem volt változás – v${res.version} mentve.`);
            ctx.refresh();
          } catch (err) { toast(err.message, "error"); }
        };
      },
    };
  }

  /* ---------------------------------------------------------------- working-time frames */
  const frameFilter = { q: "", only: "" };
  async function frames() {
    const m = state.month;
    const [s, rows, overrides, rules] = await Promise.all([ctx.loadStaff(), get(`/schedule/${m}/hours`), get("/hour-frames" + qs({ month: m })), get("/config/rules")]);
    const ov = new Map(overrides.map((o) => [o.employee_id, o]));
    const r = rules.data;
    return {
      html: h`${panel({
        title: `Munkaidőkeretek – ${fmtMonth(m)}`,
        subtitle: `Alapkeret = munkanapok × ${r.daily_base_hours} óra × foglalkoztatási arány (munkaszüneti és áthelyezett napokkal). Elvárt = alapkeret − jóváírt távollét − áthozott egyenleg.`,
        body: h`<p class="muted small">Túlórának nem minősülő többlet: ${r.carryover_over_allowance_hours} óra · továbbvitel: ${r.carryover_enabled ? `bekapcsolva (max. ±${r.carryover_max_hours} óra)` : "kikapcsolva"} · havi túlóra felső határa: ${r.max_overtime_hours} óra. A szabályok a Munkarendi szabályok menüben módosíthatók.</p>
          <div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="fr-q" placeholder="Keresés…" aria-label="Keresés" value="${frameFilter.q}"></label>
          <select id="fr-only" aria-label="Szűrő"><option value="">Mindenki</option><option value="override">Egyéni havi kerettel</option><option value="part">Részmunkaidősök</option><option value="credited">Jóváírt távolléttel</option></select></div><div id="fr-list"></div>`,
      })}`,
      mount(root) {
        $("#fr-only", root).value = frameFilter.only;
        const draw = () => {
          const list = rows.map((x) => ({ ...x, e: s.emp.get(x.employee_id) })).filter((x) => x.e && matches(x.e.name, frameFilter.q)
            && (!frameFilter.only || (frameFilter.only === "override" ? ov.has(x.employee_id) : frameFilter.only === "part" ? x.e.employment_pct < 100 : x.credited > 0)));
          $("#fr-list", root).innerHTML = str(list.length ? table(["Munkavállaló", "Arány", "Alapkeret", "Jóváírt", "Áthozott", "Elvárt", "Túlórakorlát", "Tervezett", "Ledolgozott", "Túlóra", "Fennmaradó", ""], list.map((x) => h`<tr class="${x.e.active ? "" : "inactive"}">
            <td><b>${x.e.name}</b><br><small class="muted">${x.e.code}</small></td><td>${x.e.employment_pct}%</td>
            <td>${fmtHours(x.base)}${ov.has(x.employee_id) ? h` ${pill("egyéni", "info")}` : x.e.individual_monthly_hours ? h` ${pill("dolgozói", "info")}` : ""}</td>
            <td>${fmtHours(x.credited)}</td><td>${fmtHours(x.carry_in)}</td><td><b>${fmtHours(x.target)}</b></td><td>${x.overtime_cap ? fmtHours(x.overtime_cap) : h`<span class="muted">nincs vállalás</span>`}</td>
            <td>${fmtHours(x.planned)}</td><td>${fmtHours(x.worked)}</td><td>${x.overtime ? pill(fmtHours(x.overtime), "wait") : "—"}</td><td>${fmtHours(x.remaining)}</td>
            <td class="right">${ctx.isAdmin() ? btn("", { action: "hour-frame", data: { id: x.employee_id }, small: true, ico: "✎", title: "Egyéni havi keret" }) : ""}</td></tr>`), "compact")
            : emptyState({ ico: "🔍", title: "Nincs találat" }));
        };
        $("#fr-q", root).oninput = debounce((e) => { frameFilter.q = e.target.value; draw(); });
        $("#fr-only", root).onchange = (e) => { frameFilter.only = e.target.value; draw(); };
        draw();
      },
    };
  }
  async function hourFrameForm({ id }) {
    const m = state.month;
    const [s, overrides] = await Promise.all([ctx.loadStaff(), get("/hour-frames" + qs({ month: m }))]);
    const e = s.emp.get(+id), cur = overrides.find((o) => o.employee_id === +id);
    const ok = await openForm({
      title: `${e.name} – ${fmtMonth(m)}`, subtitle: "Egyéni havi alapkeret (a számított alapkeret helyett)",
      body: h`${input("Havi alapkeret (óra)", "target_hours", { type: "number", value: cur?.target_hours ?? "", min: 0, max: 400, step: 0.5, required: true })}${input("Megjegyzés", "note", { value: cur?.note || "", maxlength: 300 })}
        ${cur ? h`<label class="check"><input type="checkbox" name="remove"> Egyéni keret törlése (vissza a számított értékre)</label>` : ""}`,
      onSubmit(f) {
        if (f.get("remove") === "on") return del(`/hour-frames/${id}/${m}`);
        return put(`/hour-frames/${id}/${m}`, { target_hours: +f.get("target_hours"), note: f.get("note") || "" });
      },
      onMount(form) { const rm = form.elements.remove; if (rm) rm.onchange = () => { form.elements.target_hours.required = !rm.checked; }; },
    });
    if (ok) saved("Munkaidőkeret mentve.");
  }

  /* ---------------------------------------------------------------- holidays */
  async function holidays() {
    const year = +state.month.slice(0, 4);
    const list = await get("/holidays" + qs({ year }));
    return panel({
      title: `Munkaszüneti és áthelyezett napok – ${year}`, subtitle: "Tesztalapértékek; az éles naptárt az intézménynek kell ellenőriznie. A munkaidőkeret és a hétvégi/ünnepi létszámszabályok ezt használják.",
      actions: btn("Új nap", { action: "holiday", tone: "primary", ico: "+" }),
      body: list.length ? table(["Dátum", "Megnevezés", "Típus", ""], list.map((x) => h`<tr><td>${fmtDate(x.day)}</td><td>${x.name}</td><td>${pill(HOLIDAY_KINDS[x.kind], x.kind === "holiday" ? "accent" : x.kind === "workday" ? "wait" : "info")}</td>
        <td class="right">${btn("", { action: "holiday-delete", data: { id: x.id }, small: true, ico: "🗑", tone: "danger", title: "Törlés" })}</td></tr>`)) : emptyState({ ico: "📆", title: "Nincs bejegyzés erre az évre" }),
    });
  }
  async function holidayForm() {
    const ok = await openForm({
      title: "Új naptárbejegyzés",
      body: h`${input("Dátum", "day", { type: "date", required: true })}${input("Megnevezés", "name", { required: true, minlength: 2, maxlength: 120 })}${select("Típus", "kind", Object.entries(HOLIDAY_KINDS))}`,
      onSubmit: (f) => post("/holidays", { day: f.get("day"), name: f.get("name"), kind: f.get("kind") }),
    });
    if (ok) saved("Naptárbejegyzés mentve.");
  }
  async function holidayDelete({ id }) {
    if (!(await confirmDialog({ title: "Törlöd a naptárbejegyzést?", message: "A munkaidőkeret-számítás a következő betöltéstől a módosított naptárral számol (publikált hónapok lezárt egyenlegét nem írja át).", confirmLabel: "Törlés", danger: true }))) return;
    await del("/holidays/" + id);
    saved("Naptárbejegyzés törölve.");
  }

  /* ---------------------------------------------------------------- accounts */
  const accFilter = { q: "", role: "" };
  async function accounts() {
    const list = await get("/accounts");
    return {
      html: panel({
        title: "Felhasználói fiókok", subtitle: "Szerepkörök: adminisztrátor (teljes konfiguráció), vezető (beosztás, jóváhagyás, riportok), dolgozó (saját adatok).",
        actions: btn("Új fiók", { action: "account", tone: "primary", ico: "+" }),
        body: h`<div class="toolbar"><label class="search">${icon("🔍")}<input type="search" id="ac-q" placeholder="Felhasználónév vagy név…" aria-label="Keresés" value="${accFilter.q}"></label>
          <select id="ac-role" aria-label="Szerepkör"><option value="">Minden szerepkör</option>${Object.entries(ROLE_LABELS).map(([k, v]) => h`<option value="${k}">${v}</option>`)}</select><span class="muted small" id="ac-count"></span></div><div id="ac-list"></div>`,
      }),
      mount(root) {
        $("#ac-role", root).value = accFilter.role;
        const draw = () => {
          const rows = list.filter((a) => (matches(a.username, accFilter.q) || matches(a.employee, accFilter.q)) && (!accFilter.role || a.role === accFilter.role));
          $("#ac-count", root).textContent = `${rows.length} fiók`;
          $("#ac-list", root).innerHTML = str(table(["Felhasználónév", "Szerepkör", "Munkavállaló", "Állapot", ""], rows.slice(0, 300).map((a) => h`<tr class="${a.active ? "" : "inactive"}">
            <td><code>${a.username}</code></td><td>${pill(ROLE_LABELS[a.role], a.role === "admin" ? "accent" : a.role === "manager" ? "info" : "")}</td>
            <td>${a.employee || h`<span class="muted">—</span>`}${a.employee_active === false ? h` ${pill("inaktív dolgozó", "")}` : ""}</td><td>${activePill(a.active)}</td>
            <td class="right">${a.id === state.session.id ? h`<small class="muted">saját fiók</small>` : btn("Szerkesztés", { action: "account", data: { id: a.id }, small: true })}</td></tr>`)));
        };
        $("#ac-q", root).oninput = debounce((e) => { accFilter.q = e.target.value; draw(); });
        $("#ac-role", root).onchange = (e) => { accFilter.role = e.target.value; draw(); };
        draw();
      },
    };
  }
  async function accountForm({ id } = {}) {
    const [list, s] = await Promise.all([get("/accounts"), ctx.loadStaff()]);
    const a = list.find((x) => x.id === +id);
    const roles = Object.entries(ROLE_LABELS);
    const ok = await openForm({
      title: a ? a.username : "Új fiók", subtitle: a ? a.employee || "" : "Jelszó: legalább 10 karakter. Valódi jelszót ne használj a tesztkörnyezetben.",
      body: a ? h`${select("Szerepkör", "role", roles, { value: a.role })}${toggle("Aktív", "active", a.active, "Inaktiváláskor a fiók munkamenetei azonnal megszűnnek.")}${input("Új jelszó", "password", { type: "password", minlength: 10, maxlength: 200, autocomplete: "new-password", hint: "Üresen hagyva nem változik. Jelszócserekor a munkamenetek megszűnnek." })}`
        : h`${input("Felhasználónév", "username", { required: true, minlength: 3, maxlength: 80, pattern: "[a-z0-9._\\-]+", hint: "kisbetű, szám, pont, kötőjel, aláhúzás" })}${select("Szerepkör", "role", roles, { value: "staff" })}
          ${select("Munkavállaló", "employee_id", [["", "— nincs (csak adminisztrátori fiók) —"], ...s.employees.filter((e) => e.active).map((e) => [e.id, `${e.name} (${e.code})`])])}
          ${input("Jelszó", "password", { type: "password", required: true, minlength: 10, maxlength: 200, autocomplete: "new-password" })}`,
      onSubmit: (f) => a ? put("/accounts/" + a.id, { role: f.get("role"), active: bool(f, "active"), password: f.get("password") || null })
        : post("/accounts", { username: f.get("username"), role: f.get("role"), employee_id: intOrNull(f.get("employee_id")), password: f.get("password") }),
    });
    if (ok) saved(ok.revoked_sessions ? `Fiók mentve, ${ok.revoked_sessions} munkamenet megszüntetve.` : "Fiók mentve.");
  }

  /* ---------------------------------------------------------------- audit log */
  const auditFilter = { q: "", action: "" };
  async function auditLog() {
    const rs = await get("/audit" + qs({ limit: 500 }));
    const prefixes = [...new Set(rs.map((r) => r.action.split(".")[0]))].sort();
    return {
      html: panel({
        title: "Auditnapló", subtitle: "Az utolsó 500 művelet: ki, mit, mikor módosított",
        actions: h`<select id="a-act" aria-label="Terület"><option value="">Minden terület</option>${prefixes.map((p) => h`<option value="${p}">${p}</option>`)}</select><label class="search">${icon("🔍")}<input type="search" id="a-q" placeholder="Szűrés…" value="${auditFilter.q}" aria-label="Szűrés"></label>`,
        body: h`<div id="a-list"></div>`,
      }),
      mount(root) {
        $("#a-act", root).value = auditFilter.action;
        const draw = () => {
          const list = rs.filter((r) => (!auditFilter.action || r.action.startsWith(auditFilter.action + ".")) && matches(`${r.username} ${AUDIT[r.action] || r.action} ${r.detail}`, auditFilter.q));
          $("#a-list", root).innerHTML = str(list.length ? table(["Időpont", "Felhasználó", "Művelet", "Részlet", ""], list.map((r) => h`<tr><td title="${fmtDateTime(r.created)}">${fmtDateTime(r.created)}</td><td>${r.username}</td>
            <td>${AUDIT[r.action] || r.action}</td><td class="wrap muted">${r.detail}</td>
            <td>${r.data && Object.keys(r.data).length ? h`<details><summary>adatok</summary><pre class="json">${JSON.stringify(r.data, null, 1)}</pre></details>` : ""}</td></tr>`)) : emptyState({ ico: "📜", title: "Nincs találat" }));
        };
        $("#a-act", root).onchange = (e) => { auditFilter.action = e.target.value; draw(); };
        $("#a-q", root).oninput = debounce((e) => { auditFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }

  return {
    sections, positions, competencies, employees, shiftTypes, staffing, rules: () => configPage("rules"), weights: () => configPage("weights"),
    frames, holidays, accounts, auditLog,
    actions: {
      department: departmentForm, section: sectionForm, position: positionForm, competency: competencyForm, employee: employeeForm,
      "shift-type": shiftTypeForm, "staffing-rule": staffingForm, "staffing-delete": staffingDelete, "hour-frame": hourFrameForm,
      holiday: holidayForm, "holiday-delete": holidayDelete, account: accountForm,
    },
  };
}
