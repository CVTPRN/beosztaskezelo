// UI helpers: safe HTML templating, formatting, toasts, dialogs and small components.
"use strict";

/* ---------- Safe templating: every interpolation is escaped unless it is already Raw ---------- */
class Raw { constructor(s) { this.s = s; } toString() { return this.s; } }
export const raw = (s) => new Raw(String(s));
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const str = (v) => (v instanceof Raw ? v.s : Array.isArray(v) ? v.map(str).join("") : v == null || v === false ? "" : esc(v));
export const h = (strings, ...values) => raw(strings.reduce((acc, s, i) => acc + s + (i < values.length ? str(values[i]) : ""), ""));
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

/* ---------- Dates ---------- */
const pad = (n) => String(n).padStart(2, "0");
export const toISODate = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
export const todayStr = () => toISODate(new Date());
export const currentMonth = () => todayStr().slice(0, 7);
export const parseDate = (s) => new Date(s + "T12:00:00");
export const addMonths = (month, n) => { const [y, m] = month.split("-").map(Number); const d = new Date(y, m - 1 + n, 1); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`; };
export const daysIn = (month) => { const [y, m] = month.split("-").map(Number); return new Date(y, m, 0).getDate(); };
export const daysUntil = (s) => Math.round((parseDate(s) - parseDate(todayStr())) / 86400000);
const fmt = (opts) => new Intl.DateTimeFormat("hu-HU", opts);
export const fmtMonth = (m) => (m ? fmt({ year: "numeric", month: "long" }).format(parseDate(m + "-01")) : "");
export const fmtDate = (s, weekday = true) => (s ? fmt(weekday ? { month: "short", day: "numeric", weekday: "short" } : { year: "numeric", month: "short", day: "numeric" }).format(parseDate(s.slice(0, 10))) : "");
export const fmtDateLong = (s) => (s ? fmt({ month: "long", day: "numeric", weekday: "long" }).format(parseDate(s.slice(0, 10))) : "");
export const fmtDateTime = (iso) => (iso ? fmt({ year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(iso)) : "");
export const fmtRange = (a, b) => (!b || a === b ? fmtDate(a) : `${fmtDate(a)} – ${fmtDate(b)}`);
export function relTime(iso) {
  if (!iso) return "";
  const diff = (new Date(iso) - new Date()) / 1000, rtf = new Intl.RelativeTimeFormat("hu", { numeric: "auto" });
  for (const [unit, sec] of [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60]])
    if (Math.abs(diff) >= sec) return rtf.format(Math.round(diff / sec), unit);
  return "az imént";
}
export const greeting = () => { const hr = new Date().getHours(); return hr < 9 ? "Jó reggelt" : hr < 18 ? "Szép napot" : "Jó estét"; };
export const firstName = (name) => (name || "").split(" ").slice(1).join(" ") || name || "";

/* ---------- Components ---------- */
export const icon = (name) => h`<span class="ico" aria-hidden="true">${name}</span>`;
export const pill = (text, tone = "") => h`<span class="pill ${tone}">${text}</span>`;
export function btn(label, { action, data = {}, tone = "ghost", ico, title, disabled, type = "button", small } = {}) {
  const attrs = Object.entries(data).map(([k, v]) => ` data-${k}="${esc(v)}"`).join("");
  return h`<button type="${type}" class="btn ${tone}${small ? " sm" : ""}"${raw(action ? ` data-action="${esc(action)}"` : "")}${raw(attrs)}${raw(title ? ` title="${esc(title)}"` : "")}${raw(disabled ? " disabled" : "")}>${ico ? icon(ico) : ""}${label ? h`<span>${label}</span>` : ""}</button>`;
}
export const panel = ({ title, subtitle, actions = "", body, cls = "" }) =>
  h`<section class="panel ${cls}">${title ? h`<div class="panel-head"><div><h2>${title}</h2>${subtitle ? h`<p class="muted small">${subtitle}</p>` : ""}</div><div class="actions">${actions}</div></div>` : ""}${body}</section>`;
export const emptyState = ({ ico = "🗂️", title = "Nincs megjeleníthető adat", text = "", action = "" } = {}) =>
  h`<div class="empty-state"><div class="empty-ico" aria-hidden="true">${ico}</div><h3>${title}</h3>${text ? h`<p>${text}</p>` : ""}${action}</div>`;
export const skeleton = (rows = 4) => h`<div class="panel" aria-busy="true" aria-label="Betöltés">${Array.from({ length: rows }, (_, i) => h`<div class="skeleton" style="width:${90 - i * 12}%"></div>`)}</div>`;
export const table = (heads, rows, cls = "") => h`<div class="table-wrap"><table class="${cls}"><thead><tr>${heads.map((x) => h`<th>${x}</th>`)}</tr></thead><tbody>${rows}</tbody></table></div>`;
export const stat = ({ label, value, detail = "", tone = "", ico = "", action }) =>
  h`<${raw(action ? "button" : "div")} class="stat ${tone}"${raw(action ? ` data-nav="${esc(action)}" type="button"` : "")}><div class="stat-top"><small>${label}</small>${ico ? h`<span class="stat-ico" aria-hidden="true">${ico}</span>` : ""}</div><div class="metric">${value}</div><small class="muted">${detail}</small></${raw(action ? "button" : "div")}>`;
export function progress(value, max, { label = true } = {}) {
  const pct = max ? Math.round((100 * value) / max) : 0, tone = pct > 100 ? "bad" : pct >= 90 ? "wait" : "good";
  return h`<div class="progress ${tone}" title="${value} / ${max} óra (${pct}%)"><div style="width:${Math.min(pct, 100)}%"></div></div>${label ? h`<small class="muted">${value} / ${max} óra</small>` : ""}`;
}
export const stars = (n) => h`<span class="stars" aria-label="${n} az 5-ből">${"★".repeat(n)}<span>${"★".repeat(5 - n)}</span></span>`;

/* ---------- Form fields ---------- */
const attrStr = (attrs = {}) => Object.entries(attrs).filter(([, v]) => v !== false && v != null).map(([k, v]) => (v === true ? ` ${k}` : ` ${k}="${esc(v)}"`)).join("");
export const field = (label, control, hint) => h`<label class="field"><span class="field-label">${label}</span>${control}${hint ? h`<small class="hint">${hint}</small>` : ""}</label>`;
export const input = (label, name, { type = "text", value = "", hint, ...attrs } = {}) =>
  field(label, raw(`<input name="${esc(name)}" type="${esc(type)}" value="${esc(value)}"${attrStr(attrs)}>`), hint);
export const select = (label, name, options, { value, hint, ...attrs } = {}) =>
  field(label, raw(`<select name="${esc(name)}"${attrStr(attrs)}>${options.map(([k, v]) => `<option value="${esc(k)}"${String(k) === String(value) ? " selected" : ""}>${esc(v)}</option>`).join("")}</select>`), hint);
export const textarea = (label, name, { value = "", hint, ...attrs } = {}) =>
  field(label, raw(`<textarea name="${esc(name)}"${attrStr(attrs)}>${esc(value)}</textarea>`), hint);
export const toggle = (label, name, checked, hint) =>
  h`<label class="toggle"><input type="checkbox" name="${name}" ${raw(checked ? "checked" : "")}><span class="track" aria-hidden="true"></span><span><b>${label}</b>${hint ? h`<small class="hint">${hint}</small>` : ""}</span></label>`;

/* ---------- Toasts ---------- */
export function toast(message, type = "success", timeout) {
  const box = $("#toasts"), el = document.createElement("div");
  el.className = `toast ${type}`;
  el.setAttribute("role", type === "error" ? "alert" : "status");
  el.innerHTML = str(h`<span class="toast-ico" aria-hidden="true">${type === "error" ? "⚠️" : type === "info" ? "ℹ️" : "✅"}</span><span>${message}</span><button class="toast-close" aria-label="Bezárás">✕</button>`);
  const close = () => { el.classList.add("leaving"); setTimeout(() => el.remove(), 200); };
  el.querySelector(".toast-close").onclick = close;
  box.append(el);
  while (box.children.length > 4) box.firstElementChild.remove();
  setTimeout(close, timeout ?? (type === "error" ? 8000 : 4000));
}

/* ---------- Dialogs ---------- */
function showFieldErrors(form, err) {
  $$(".field-error", form).forEach((x) => x.remove());
  $$(".invalid", form).forEach((x) => x.classList.remove("invalid"));
  let matched = 0;
  for (const e of err?.errors || []) {
    const ctl = form.querySelector(`[name="${CSS.escape(e.field)}"]`);
    if (!ctl) continue;
    matched++;
    ctl.classList.add("invalid");
    ctl.insertAdjacentHTML("afterend", str(h`<small class="field-error">${e.message}</small>`));
  }
  return matched;
}

/** Form dialog. onSubmit(FormData, form) may throw; field errors from the API are shown next to the inputs. */
export function openForm({ title, subtitle, body, submitLabel = "Mentés", cancelLabel = "Mégse", tone = "primary", wide = false, onSubmit, onMount }) {
  const dlg = $("#modal"), form = $("#modal-form");
  dlg.classList.toggle("wide", wide);
  $("#modal-title").textContent = title;
  $("#modal-subtitle").textContent = subtitle || "";
  form.innerHTML = str(h`${body}<p class="form-error" role="alert" hidden></p><div class="dialog-actions">${btn(cancelLabel, { action: "close-modal" })}${submitLabel ? btn(submitLabel, { tone, type: "submit" }) : ""}</div>`);
  form.oninput = null; form.onchange = null;
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    form.onsubmit = async (e) => {
      e.preventDefault();
      const submit = form.querySelector('[type="submit"]'), errBox = form.querySelector(".form-error");
      submit.disabled = true; submit.classList.add("loading"); errBox.hidden = true;
      try {
        const result = await onSubmit(new FormData(form), form);
        if (result === false) return;      // handler keeps the dialog open (e.g. preview step)
        finish(result ?? true); dlg.close();
      } catch (err) {
        const matched = showFieldErrors(form, err);
        errBox.textContent = matched && err.errors?.length === matched ? "Javítsd a jelölt mezőket." : err.message;
        errBox.hidden = false;
      } finally { submit.disabled = false; submit.classList.remove("loading"); }
    };
    dlg.onclose = () => finish(false);
    dlg.showModal();
    onMount?.(form);
    (form.querySelector("input:not([type=hidden]),select,textarea") || form.querySelector("button"))?.focus();
  });
}
export const closeModal = () => $("#modal").close();

/** Confirmation dialog, resolves true/false. */
export function confirmDialog({ title, message, confirmLabel = "Megerősítés", danger = false }) {
  const dlg = $("#confirm");
  $("#confirm-title").textContent = title;
  $("#confirm-text").textContent = message || "";
  const ok = $("#confirm-ok");
  ok.textContent = confirmLabel;
  ok.className = "btn " + (danger ? "danger-solid" : "primary");
  return new Promise((resolve) => {
    dlg.onclose = () => resolve(dlg.returnValue === "ok");
    dlg.returnValue = "";
    dlg.showModal();
    ok.focus();
  });
}
