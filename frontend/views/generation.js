// Automatic generation (OR-Tools CP-SAT): feasibility, runs with live status, diagnostics, preview, apply.
"use strict";
import { get, post } from "../api.js";
import { $, h, str, btn, pill, panel, emptyState, stat, input, toast, openForm, confirmDialog, fmtMonth, fmtDate, fmtDateTime, relTime } from "../ui.js";
import { shiftChip, bars } from "./common.js";

const TONE = { complete_optimal: "good", complete: "good", incomplete_proven: "bad", incomplete_timeout: "wait", infeasible: "bad", no_solution: "bad", error: "bad", failed: "bad", running: "info" };
const REASONS = { absence: "távollét", working_elsewhere: "aznap máshol dolgozik", rest_time: "pihenőidő / éjszaka utáni szabály", consecutive_days: "egymást követő napok korlátja", hours_exhausted: "elfogyott a havi keret / túlóra", other: "egyéb (pl. maximumlétszám)" };

export function createGeneration(ctx, schedule) {
  const { state } = ctx;
  let poll = null;

  async function page() {
    const [staff, feas, runs, weights, sched] = await Promise.all([ctx.loadStaff(), get(`/generation/${state.month}/feasibility`), get(`/generation/${state.month}/runs`),
      get("/config/weights"), get("/schedule?month=" + state.month)]);
    const running = runs.find((r) => r.status === "running");
    const published = sched.month.published;
    const locked = sched.assignments.filter((a) => a.locked).length;
    const compRows = feas.competencies.map((c) => ({ label: `${c.competency} (${c.holders} fő)`, value: c.required_person_shifts }));
    return {
      html: h`${published ? h`<div class="notice warn">A(z) ${fmtMonth(state.month)} beosztás publikált – generálás csak tervezet hónapra futtatható.</div>` : ""}
        <div class="stats">
          ${stat({ label: "Szükséges munkaóra (minimum)", value: feas.required_hours, detail: "minimumlétszám × műszakhossz", ico: "🧮" })}
          ${stat({ label: "Rendelkezésre álló keret", value: feas.capacity_hours, detail: "keret + túlóra-vállalás, távollétekkel csökkentve", ico: "👥", tone: feas.capacity_ok ? "" : "warn" })}
          ${stat({ label: "Aktív munkatárs", value: feas.active_employees, detail: `${feas.days_short_of_people.length} nap kevés rendelkezésre álló fővel`, ico: "🩺" })}
          ${stat({ label: "Zárolt műszak", value: locked, detail: "ezeket a generálás megtartja", ico: "🔒" })}
        </div>
        <div class="grid-2 wide-left">${panel({
          title: "Új generálás", subtitle: `Google OR-Tools CP-SAT · szabályok v${sched.rules_version} · súlyozás v${weights.version}`,
          body: h`<form id="gen-form" class="gen-form">
              <p class="muted small">Prioritások: 1. kötelező szabályok (soha nem sérülnek) · 2. minimumlétszám · 3. havi munkaidőkeret · 4. dolgozói igények · 5. igazságos terhelés · 6. feltöltés a maximumig. A súlyok az <a href="#/optimalizalas">Optimalizálási beállításoknál</a> módosíthatók.</p>
              <div class="grid-fields">${input("Futási időkorlát (mp)", "time_limit_s", { type: "number", min: 5, max: 900, value: weights.data.time_limit_s, required: true })}${input("Véletlenmag", "random_seed", { type: "number", min: 0, max: 1000000, value: weights.data.random_seed, hint: "Azonos adatok + mag = azonos eredmény (a párhuzamos keresés miatt időkorlátos esetben eltérés lehet)." })}</div>
              <div class="actions">${btn(running ? "Generálás fut…" : "Generálás indítása", { type: "submit", tone: "primary", ico: "✨", disabled: !!running || published })}</div></form>
            ${running ? h`<div class="run-live" id="run-live">${runningBox(running)}</div>` : ""}`,
        })}${panel({
          title: "Megvalósíthatósági ellenőrzés", subtitle: "Szükséges feltételek – ezek teljesülése sem garantálja, hogy minden műszak feltölthető.",
          body: h`<p>${feas.capacity_ok ? pill("A keret elegendő", "good") : pill("A keret kevés a minimumlétszámhoz", "bad")}</p>
            <h4 class="sub">Kompetenciánként szükséges fő-műszak (birtokosok száma)</h4>${bars(compRows)}
            ${feas.days_short_of_people.length ? h`<p class="text-bad small">Kevés elérhető munkatárs: ${feas.days_short_of_people.map((d) => fmtDate(d.day)).join(", ")}</p>` : ""}`,
        })}</div>
        ${panel({ title: "Korábbi futások", subtitle: `${fmtMonth(state.month)} · a legutóbbi 30`, body: runs.length ? runTable(runs) : emptyState({ ico: "✨", title: "Még nem futott generálás erre a hónapra" }) })}
        <div id="run-detail"></div>`,
      mount(root) {
        const form = $("#gen-form", root);
        form.onsubmit = async (e) => {
          e.preventDefault();
          const f = new FormData(form);
          const b = form.querySelector("[type=submit]"); b.disabled = true;
          try {
            const run = await post(`/generation/${state.month}/runs`, { time_limit_s: +f.get("time_limit_s"), random_seed: +f.get("random_seed") });
            toast("Generálás elindítva.", "info");
            watch(run.id);
            ctx.refresh();
          } catch (err) { toast(err.message, "error"); b.disabled = false; }
        };
        if (running) watch(running.id);
      },
    };
  }

  function runningBox(run) {
    const elapsed = Math.round((Date.now() - new Date(run.created).getTime()) / 1000);
    const pct = Math.min(99, Math.round((100 * elapsed) / (run.params.time_limit_s || 60)));
    return h`<div class="preview-box"><h3>⏳ Optimalizálás folyamatban…</h3><div class="progress wait"><div style="width:${pct}%"></div></div><small class="muted">${elapsed} / ${run.params.time_limit_s} mp · #${run.id}</small></div>`;
  }

  function watch(id) {
    clearInterval(poll);
    poll = setInterval(async () => {
      if (state.page !== "generalas") return clearInterval(poll);
      try {
        const r = await get(`/generation/runs/${id}`);
        const live = document.getElementById("run-live");
        if (r.status === "running") { if (live) live.innerHTML = str(runningBox(r)); return; }
        clearInterval(poll);
        toast(`Generálás kész: ${r.status_label}`, r.publishable ? "success" : "info", 8000);
        await ctx.refresh();
        showRun({ id });
      } catch { clearInterval(poll); }
    }, 2000);
  }

  function runTable(runs) {
    return h`<div class="table-wrap"><table><thead><tr><th>#</th><th>Indítva</th><th>Állapot</th><th>Idő</th><th>Műszak</th><th>Hiány (fő-műszak)</th><th>Mag</th><th></th></tr></thead><tbody>${runs.map((r) => h`<tr>
      <td>${r.id}</td><td title="${fmtDateTime(r.created)}">${relTime(r.created)}${r.author ? h`<br><small class="muted">${r.author}</small>` : ""}</td><td>${pill(r.status_label, TONE[r.status] || "")}${r.applied_at ? h` ${pill("alkalmazva", "info")}` : ""}</td>
      <td>${r.duration_s ? r.duration_s + " mp" : "—"}</td><td>${r.summary?.assignments ?? "—"}</td><td>${r.summary?.missing_person_shifts ?? "—"}</td><td>${r.params?.random_seed ?? ""}</td>
      <td class="right">${r.status !== "running" ? btn("Részletek", { action: "run-detail", data: { id: r.id }, small: true }) : ""}</td></tr>`)}</tbody></table></div>`;
  }

  async function showRun({ id }) {
    const [r, staff, sched] = await Promise.all([get(`/generation/runs/${id}`), ctx.loadStaff(), get("/schedule?month=" + state.month)]);
    const box = document.getElementById("run-detail");
    if (!box) return;
    const diag = r.diagnostics || {};
    const shortages = diag.shortages || [];
    const canApply = !r.applied_at && !sched.month.published && (r.publishable || ["incomplete_proven", "incomplete_timeout"].includes(r.status));
    box.innerHTML = str(panel({
      title: `Futás #${r.id} – ${r.status_label}`, subtitle: `${r.duration_s} mp · megoldó: ${r.solver_status} (1. fázis: ${r.summary?.phase1_status || "—"}) · ${r.summary?.variables || 0} döntési változó`,
      actions: h`${canApply ? btn(r.publishable ? "Javaslat alkalmazása" : "Hiányos javaslat alkalmazása tervezetként", { action: "apply-run", data: { id: r.id, ok: r.publishable ? 1 : 0 }, tone: r.publishable ? "primary" : "danger", ico: "✓" }) : ""}
        ${r.proposal?.length ? btn("Előnézet", { action: "run-preview", data: { id: r.id }, ico: "👁" }) : ""}`,
      body: h`${!r.publishable && r.status.startsWith("incomplete") ? h`<div class="notice warn">${r.status === "incomplete_proven" ? "A megoldó bizonyította, hogy a kötelező szabályok és a rendelkezésre álló munkaerő mellett a minimumlétszám nem biztosítható. " : "Az időkorlát alatt nem született teljes megoldás; hosszabb futás segíthet. "}A hiányos beosztás normál módon nem publikálható.</div>` : ""}
        ${r.status === "infeasible" ? h`<div class="notice warn">A zárolt műszakok vagy a kötelező szabályok ellentmondanak egymásnak. Ellenőrizd a zárolt műszakokat.</div>` : ""}
        <div class="stats">${stat({ label: "Javasolt műszak", value: r.summary?.assignments ?? 0, ico: "📅" })}${stat({ label: "Hiányzó fő-műszak", value: r.summary?.missing_person_shifts ?? "—", ico: "⚠️", tone: r.summary?.missing_person_shifts ? "warn" : "" })}
          ${stat({ label: "Megtartott zárolt műszak", value: r.summary?.locked_kept ?? 0, ico: "🔒" })}${stat({ label: "Célfüggvény / korlát", value: r.summary?.objective != null ? Math.round(r.summary.objective / 60) : "—", detail: r.summary?.best_bound != null ? "alsó korlát: " + Math.round(r.summary.best_bound / 60) : "", ico: "🎯" })}</div>
        ${shortages.length ? h`<h4 class="sub">Hiányok és korlátozó tényezők</h4><div class="table-wrap"><table><thead><tr><th>Nap</th><th>Műszak</th><th>Pozíció</th><th>Hiány</th><th>Kompetens aktív</th><th>Miért nem osztható be a többi?</th></tr></thead><tbody>${shortages.slice(0, 200).map((s) => h`<tr><td>${fmtDate(s.day)}</td><td>${shiftChip(staff.st.get(s.shift_type_id))}</td><td>${staff.pos.get(s.position_id)?.name}</td><td><b class="text-bad">${s.missing} fő</b></td><td>${s.competent_active}</td><td class="wrap">${Object.entries(s.reasons || {}).map(([k, n]) => `${REASONS[k] || k}: ${n}`).join(" · ") || "—"}</td></tr>`)}</tbody></table></div>` : ""}
        ${diag.locked_conflicts?.length ? h`<h4 class="sub">Zárolt műszakok ütközései</h4><ul>${diag.locked_conflicts.map((v) => h`<li>${v.message}</li>`)}</ul>` : ""}
        ${(r.summary?.notes || []).length ? h`<ul class="muted small">${r.summary.notes.map((n) => h`<li>${n}</li>`)}</ul>` : ""}
        <p class="muted small">Paraméterek: időkorlát ${r.params.time_limit_s} mp · mag ${r.params.random_seed} · szabályok v${r.rules_version} · súlyozás v${r.weights_version}</p>`,
    }));
    box.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function preview({ id }) {
    const [r, staff, sched] = await Promise.all([get(`/generation/runs/${id}`), ctx.loadStaff(), get("/schedule?month=" + state.month)]);
    await openForm({ title: `Előnézet – futás #${id}`, subtitle: `${r.proposal.length} javasolt műszak (a zárolt műszakok nélkül)`, wide: true,
      body: h`<div class="preview-grid">${schedule.renderPreviewGrid(staff, sched.days, r.proposal)}</div>`, submitLabel: null, cancelLabel: "Bezárás" });
  }

  async function apply({ id, ok }) {
    const incomplete = ok === "0";
    const yes = await confirmDialog({
      title: incomplete ? "Hiányos javaslat alkalmazása?" : "Alkalmazod a javaslatot?",
      message: (incomplete ? "A beosztás hiányos marad, és normál módon nem lesz publikálható. " : "") + "A hónap nem zárolt műszakjai helyére a javaslat kerül; a jelenlegi állapotról automatikus verziómentés készül.",
      confirmLabel: "Alkalmazás", danger: incomplete,
    });
    if (!yes) return;
    const r = await post(`/generation/runs/${id}/apply`, { allow_incomplete: incomplete });
    toast(`${r.created} műszak létrehozva (v${r.version}).`);
    ctx.navigate("beosztas");
  }

  return { page, actions: { "run-detail": showRun, "run-preview": preview, "apply-run": apply } };
}
