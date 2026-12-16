// Shared vocabulary and small view helpers.
"use strict";
import { h, raw, pill, esc } from "../ui.js";

export const WEEKDAYS = ["V", "H", "K", "Sze", "Cs", "P", "Szo"];          // JS getDay() order
export const WEEKDAYS_MON = ["Hétfő", "Kedd", "Szerda", "Csütörtök", "Péntek", "Szombat", "Vasárnap"]; // backend weekday order

export const KINDS = {
  vacation: { label: "Szabadság", ico: "🌴", hint: "Fizetett szabadság kérése. Jóváhagyás után kötelező korlát: erre az időre nem osztható be műszak, és jóváírt órának számít." },
  day_off: { label: "Szabadnap", ico: "🛌", hint: "Szabadnap kérése (nem jóváírt). A hónap leadási határideje után nem adható be." },
  sick: { label: "Betegszabadság", ico: "🤒", hint: "Betegség miatti távollét. Jóváhagyás után erre az időre nem osztható be műszak." },
  absence: { label: "Egyéb távollét", ico: "🧳", hint: "Tervezett távollét (pl. továbbképzés). Jóváhagyás után kötelező korlát." },
  shift_request: { label: "Műszakigény", ico: "🙋", hint: "Szöveges műszakigény. A napi igényeket a Beosztásigény naptárban add meg." },
  overtime: { label: "Túlóra", ico: "⏱️", hint: "Túlóra-vállalás jelzése egy időszakra. A havi vállalást a Beosztásigény oldalon add meg." },
  swap: { label: "Műszakcsere", ico: "🔁", shift: true, hint: "Kétoldalú műszakcsere: a Beosztás oldalon a saját műszakodra kattintva kezdeményezheted. A kolléga elfogadása után a vezető hagyja jóvá." },
  offer: { label: "Műszakátadás", ico: "🤝", shift: true, hint: "Saját műszakod felajánlása a Műszakpiacon. Publikált hónapban az átvételt vezető hagyja jóvá." },
  idea: { label: "Ötlet", ico: "💡", hint: "Javaslat a közös munka jobbá tételére." },
};
export const ABSENCE_KINDS = ["vacation", "day_off", "sick", "absence"];
export const APPROVABLE = ["vacation", "day_off", "sick", "absence", "shift_request", "overtime", "idea"];
export const STATUS = { pending: ["Függőben", "wait"], awaiting_approval: ["Jóváhagyásra vár", "info"], approved: ["Jóváhagyva", "good"], rejected: ["Elutasítva", "bad"], cancelled: ["Visszavonva", ""] };
export const ROLE_LABELS = { admin: "Adminisztrátor", manager: "Vezető", staff: "Dolgozó" };
export const WISH_KINDS = {
  shift: { label: "Műszak", short: "", ico: "" },
  any: { label: "Bármelyik műszak", short: "B", ico: "✓" },
  off: { label: "Nem szeretnék dolgozni", short: "X", ico: "✕" },
  leave: { label: "Szabadságot kérek", short: "Sz", ico: "🌴" },
};
export const VIOLATION_LABELS = {
  competency: "Kompetenciahiány", inactive: "Inaktív munkavállaló", absence: "Távollét alatt", overlap: "Műszakütközés", double_shift: "Két műszak egy napon",
  rest: "Pihenőidő", night_day: "Éjszaka után nappal", consecutive_max: "Túl sok egymást követő nap", consecutive_pref: "Hosszú munkablokk",
  hours_cap: "Órakeret túllépése", overtime: "Vállalt túlóra", max_staff: "Maximumlétszám felett", shortage: "Létszámhiány",
  station: "Érvénytelen munkahely", shift_not_allowed: "Nem engedélyezett műszak", position_inactive: "Inaktív pozíció",
};
export const SEVERITY = { hard: ["Kötelező", "bad"], soft: ["Ajánlás", "wait"], info: ["Információ", "info"] };

export const shiftCls = (st) => (st?.is_night ? "night" : "day");
export function shiftChip(st, extra = "") {
  if (!st) return h`<span class="shift-chip ${extra}">?</span>`;
  return h`<span class="shift-chip ${shiftCls(st)} ${extra}" title="${st.name} (${st.start_time}, ${st.duration_minutes / 60} óra)">${st.code}</span>`;
}
export const statusPill = (s) => pill(...(STATUS[s] || [s, ""]));
export const kindLabel = (k) => h`<span class="kind">${KINDS[k]?.ico || "•"} ${KINDS[k]?.label || k}</span>`;
export const qs = (o) => "?" + new URLSearchParams(o).toString();
export const matches = (text, q) => !q || String(text ?? "").toLocaleLowerCase("hu").includes(q.toLocaleLowerCase("hu"));
export const debounce = (fn, ms = 150) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };
export const initials = (name) => (name || "?").split(" ").map((x) => x[0]).join("").slice(0, 2);
export const fmtHours = (x) => (x == null ? "—" : `${Math.round(x * 10) / 10} ó`);
export const compPill = (c) => (c ? h`<span class="comp-pill" style="--c:${c.color}">${c.name}</span>` : "");
export const colorDot = (color) => h`<i class="dot-color" style="background:${color}"></i>`;

/** Hungarian list of violations (rule engine output). */
export function violationList(vs, { limit = 8 } = {}) {
  if (!vs?.length) return "";
  const rest = vs.length - limit;
  return h`<ul class="violations">${vs.slice(0, limit).map((v) => h`<li class="${v.severity}"><b>${VIOLATION_LABELS[v.code] || v.code}:</b> ${v.message}</li>`)}${rest > 0 ? h`<li class="muted">… és további ${rest}</li>` : ""}</ul>`;
}

/** Simple horizontal bar chart rows (value relative to max). */
export function bars(rows, { max, unit = "", tone = "" } = {}) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.value));
  return h`<div class="bars">${rows.map((r) => h`<div class="bar-row" title="${r.label}: ${r.value}${unit}"><span class="bar-label">${r.label}</span><span class="bar-track"><span class="bar ${r.tone || tone}" style="width:${Math.max(2, (100 * r.value) / top)}%"></span></span><span class="bar-value">${r.value}${unit}</span></div>`)}</div>`;
}

export const downloadLink = (href, label, ico = "⬇") => h`<a class="btn ghost sm" href="${href}" download>${ico} ${label}</a>`;
export const rawHtml = (s) => raw(s);
export { esc };

/* ---------- Calendar export ---------- */
export const CAL_TZ = "Europe/Budapest";
const gdate = (iso) => iso.slice(0, 19).replace(/[-:]/g, "");
/** Google Calendar "add event" link for one shift (times are department-local, hence ctz). */
export function gcalUrl(a) {
  const name = a.shift_name || a.shift || "Műszak";
  const p = new URLSearchParams({
    action: "TEMPLATE", text: `${name} műszak – ${a.position}`, dates: `${gdate(a.start_at)}/${gdate(a.end_at)}`, ctz: CAL_TZ,
    location: a.location || a.position, details: `${name} műszak (${a.hours} óra)\nHely: ${a.location || a.position}`,
  });
  return "https://calendar.google.com/calendar/render?" + p.toString();
}
/** .ics download (Apple Calendar opens it directly; Google Calendar can import it). */
export const icsUrl = (params) => "/api/my-assignments.ics" + qs(params);
