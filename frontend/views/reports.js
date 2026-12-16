// Management dashboard: schedule quality, capacity, generation result; Excel / PDF exports.
"use strict";
import { get } from "../api.js";
import { $, h, str, pill, panel, emptyState, table, stat, icon, fmtDate } from "../ui.js";
import { bars, downloadLink, matches, debounce, fmtHours, violationList } from "./common.js";

const RUN_LABELS = {
  complete_optimal: ["Teljes, optimális", "good"], complete: ["Teljes", "good"], incomplete_proven: ["Hiányos (bizonyítottan)", "bad"],
  incomplete_timeout: ["Hiányos (időkorlát)", "wait"], infeasible: ["Megoldhatatlan", "bad"], no_solution: ["Nincs megoldás", "bad"],
  error: ["Hiba", "bad"], running: ["Fut", "info"], queued: ["Sorban", "info"],
};

export function createReports(ctx) {
  const { state } = ctx;
  const hourFilter = { q: "", only: "" };

  async function dashboard() {
    const m = state.month;
    const [r, staff] = await Promise.all([get(`/reports/${m}`), ctx.loadStaff()]);
    const cov = r.coverage, pref = r.preferences, hrs = r.hours, gen = r.generation;
    const run = gen.applied_run || gen.last_run;
    const tone = (ok, warn) => (ok ? "" : warn ? "warn" : "accent");
    const posName = (id) => staff.pos.get(id)?.name || "?";
    const stName = (id) => staff.st.get(id)?.code || "?";

    // shortage aggregation per position and per day
    const byPos = new Map(), byDay = new Map();
    for (const s of r.shortages) {
      const miss = s.missing ?? 1;
      byPos.set(s.position_id, (byPos.get(s.position_id) || 0) + miss);
      byDay.set(s.day, (byDay.get(s.day) || 0) + miss);
    }
    const nightRows = r.nights.per_employee.slice(0, 12).map((x) => ({ label: x.name, value: x.count }));
    const weekendRows = r.weekends.per_employee.slice(0, 12).map((x) => ({ label: x.name, value: x.count }));
    const exports = h`${downloadLink(`/api/reports/${m}/export.xlsx`, "Excel", "📊")}${downloadLink(`/api/reports/${m}/schedule.pdf`, "Beosztás PDF", "📄")}${downloadLink(`/api/reports/${m}/report.pdf`, "Kimutatás PDF", "📄")}`;

    return {
      html: h`<div class="toolbar"><div>${r.published ? pill("Publikálva", "good") : r.approved ? pill("Jóváhagyva", "info") : pill("Tervezet", "wait")}
          <span class="muted small">${r.assignments} műszak · ${fmtHours(r.planned_hours)} tervezett</span></div><div class="toolbar-end">${exports}</div></div>
      <div class="stats">
        ${stat({ label: "Minimumlétszám-lefedettség", value: cov.percent + "%", detail: `${cov.slots_met} / ${cov.slots_with_minimum} pozíció-műszak`, ico: "🛡️", tone: tone(cov.percent >= 100, cov.percent >= 95) })}
        ${stat({ label: "Hiányzó létszám", value: cov.missing_person_shifts, detail: "fő-műszak a minimumhoz képest", ico: "🚨", tone: tone(!cov.missing_person_shifts) })}
        ${stat({ label: "Szabálysértések", value: r.violations.rule_violations, detail: `kötelező · ${r.violations.soft} ajánlás`, ico: "⚖️", tone: tone(!r.violations.rule_violations) })}
        ${stat({ label: "Preferenciák teljesülése", value: pref.percent == null ? "—" : pref.percent + "%", detail: `${pref.met} / ${pref.total} megjelölt nap`, ico: "💚" })}
        ${stat({ label: "Munkaidőkeret", value: fmtHours(hrs.planned_total), detail: `elvárt: ${fmtHours(hrs.target_total)} · átl. eltérés ${hrs.avg_abs_deviation} ó`, ico: "⏱️", tone: tone(hrs.under_target === 0, true) })}
        ${stat({ label: "Összes túlóra", value: fmtHours(r.overtime_total), detail: `${hrs.over_target} dolgozónál`, ico: "➕" })}
        ${stat({ label: "Kompetencia-lefedettség", value: r.competency_coverage.percent + "%", detail: `${r.competency_coverage.competent} / ${r.competency_coverage.assignments} műszak`, ico: "🎓", tone: tone(r.competency_coverage.percent >= 100) })}
        ${stat({ label: "Generálási idő", value: run?.duration_s != null ? `${run.duration_s.toFixed(1)} mp` : "—", detail: run ? (RUN_LABELS[run.status]?.[0] || run.status) + (gen.applied_run ? " · alkalmazva" : "") : "Még nem futott generálás", ico: "🤖", action: "generalas" })}
      </div>
      <div class="grid-2">
        ${panel({ title: "Éjszakai műszakok eloszlása", subtitle: `Teljes munkaidősök: min ${r.nights.min} · átlag ${r.nights.avg} · max ${r.nights.max} · szórás ${r.nights.stdev}`, body: nightRows.length ? bars(nightRows, { tone: "night" }) : emptyState({ ico: "🌙", title: "Nincs éjszakai műszak" }) })}
        ${panel({ title: "Hétvégi műszakok eloszlása", subtitle: `Teljes munkaidősök: min ${r.weekends.min} · átlag ${r.weekends.avg} · max ${r.weekends.max} · szórás ${r.weekends.stdev}`, body: weekendRows.length ? bars(weekendRows, { tone: "accent" }) : emptyState({ ico: "📆", title: "Nincs hétvégi műszak" }) })}
      </div>
      <div class="grid-2">
        ${panel({ title: "Létszámhiány pozíciónként", body: byPos.size ? bars([...byPos].sort((a, b) => b[1] - a[1]).map(([id, v]) => ({ label: posName(id), value: v, tone: "bad" })), { unit: " fő" }) : emptyState({ ico: "🎉", title: "Nincs létszámhiány" }) })}
        ${panel({ title: "Preferenciák részletesen", body: table(["Igény típusa", "Teljesült", "Összes"], [
          ["Kért műszak", pref.shift_met || 0, pref.shift_total || 0], ["Szabadnap-igény", pref.off_met || 0, pref.off_total || 0], ["Szabadságigény", pref.leave_met || 0, pref.leave_total || 0],
        ].map(([l, a, b]) => h`<tr><td>${l}</td><td>${a}</td><td>${b}</td></tr>`)) })}
      </div>
      ${r.shortages.length ? panel({ title: "Hiányzó műszakok", subtitle: `${r.shortages.length} pozíció-műszak a minimum alatt`, body: table(["Nap", "Műszak", "Pozíció", "Leírás"], r.shortages.slice(0, 80).map((s) => h`<tr><td>${fmtDate(s.day)}</td><td>${stName(s.shift_type_id)}</td><td>${posName(s.position_id)}</td><td class="wrap">${s.message}</td></tr>`)) }) : ""}
      ${r.hard_violations.length ? panel({ title: "Kötelező szabályok megsértése", body: violationList(r.hard_violations, { limit: 40 }) }) : ""}
      ${panel({
        title: "Munkaidőkeret dolgozónként", subtitle: "Elvárt = alapkeret − jóváírt távollét − áthozott egyenleg",
        actions: h`<select id="h-only" aria-label="Szűrő"><option value="">Mindenki</option><option value="under">Keret alatt (6 óránál többel)</option><option value="over">Túlórával</option></select>
          <label class="search">${icon("🔍")}<input type="search" id="h-q" placeholder="Keresés…" aria-label="Keresés"></label>`,
        body: h`<div id="h-list"></div>`,
      })}`,
      mount(root) {
        const draw = () => {
          const list = r.hours_by_employee.filter((x) => matches(x.name, hourFilter.q)
            && (!hourFilter.only || (hourFilter.only === "under" ? x.deviation < -6 : x.overtime > 0)));
          $("#h-list", root).innerHTML = str(list.length ? table(["Munkatárs", "Alapkeret", "Jóváírt", "Áthozott", "Elvárt", "Tervezett", "Eltérés", "Túlóra", "Éjszaka", "Hétvége"],
            list.map((x) => h`<tr><td><b>${x.name}</b></td><td>${fmtHours(x.base)}</td><td>${fmtHours(x.credited)}</td><td>${fmtHours(x.carry_in)}</td><td>${fmtHours(x.target)}</td>
              <td>${fmtHours(x.planned)}</td><td class="${x.deviation < -6 ? "neg" : x.deviation > 0 ? "pos" : ""}">${x.deviation > 0 ? "+" : ""}${fmtHours(x.deviation)}</td>
              <td>${x.overtime ? pill(fmtHours(x.overtime), "wait") : "—"}</td><td>${x.nights}</td><td>${x.weekend}</td></tr>`), "compact")
            : emptyState({ ico: "🔍", title: "Nincs találat" }));
        };
        $("#h-only", root).value = hourFilter.only;
        $("#h-q", root).value = hourFilter.q;
        $("#h-only", root).onchange = (e) => { hourFilter.only = e.target.value; draw(); };
        $("#h-q", root).oninput = debounce((e) => { hourFilter.q = e.target.value; draw(); });
        draw();
      },
    };
  }

  return { dashboard, RUN_LABELS };
}
