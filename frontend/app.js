// Entry point: session, hash router, navigation, badges and global event handling.
"use strict";
import { get, post, setCsrf, onUnauthorized } from "./api.js";
import { $, h, str, toast, skeleton, closeModal, currentMonth, addMonths, fmtMonth, fmtDateLong, todayStr } from "./ui.js";
import { createViews } from "./views.js";

const state = { session: null, month: currentMonth(), staff: null, summary: null, page: null };
const byId = (list) => new Map(list.map((x) => [x.id, x]));
const ctx = {
  state,
  isAdmin: () => state.session?.role === "admin",
  isManager: () => ["admin", "manager"].includes(state.session?.role),
  refresh: () => render({ keepScroll: true }),
  /** Organisation + employees, cached until invalidated. */
  async loadStaff() {
    if (!state.staff) {
      const [org, employees] = await Promise.all([get("/org"), get("/employees")]);
      state.staff = {
        ...org, employees,
        emp: byId(employees), pos: byId(org.positions), st: byId(org.shift_types), comp: byId(org.competencies), sec: byId(org.sections),
        activeShifts: org.shift_types.filter((s) => s.active), activePositions: org.positions.filter((p) => p.active),
      };
    }
    return state.staff;
  },
  invalidateStaff: () => { state.staff = null; },
  navigate: (page) => navigate(page),
};
const { routes, actions, pages } = createViews(ctx);
const DEFAULT_PAGE = "attekintes";

/* ---------- Routing: #/oldal?honap=2026-12 ---------- */
function parseHash() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  let page = DEFAULT_PAGE;
  try { page = decodeURIComponent(path || DEFAULT_PAGE); } catch { page = path; }
  return { page, params: new URLSearchParams(query) };
}
function hashFor(page, month = state.month) {
  return `#/${page}` + (routes[page]?.monthly && month !== currentMonth() ? `?honap=${month}` : "");
}
function navigate(page) {
  const target = page.includes("?") ? `#/${page}` : hashFor(page);
  if (location.hash === target) render(); else location.hash = target;
}
function setMonth(month) {
  state.month = month;
  const { params } = parseHash();
  params.delete("honap");
  const extra = params.toString();
  let target = hashFor(state.page || DEFAULT_PAGE, month);
  if (extra) target += (target.includes("?") ? "&" : "?") + extra;
  if (location.hash !== target) history.replaceState(null, "", target);
  render({ keepScroll: true });
}

/* ---------- Shell ---------- */
function renderNav(active) {
  const sections = new Map();
  for (const [key, r] of Object.entries(routes)) {
    if (r.hidden || (r.admin && !ctx.isAdmin()) || (r.manager && !ctx.isManager()) || (r.employee && !state.session?.employee_id)) continue;
    if (!sections.has(r.section)) sections.set(r.section, []);
    sections.get(r.section).push([key, r]);
  }
  $("#nav").innerHTML = str([...sections].map(([name, items]) => h`<div class="nav-section"><span class="nav-title">${name}</span>
    ${items.map(([key, r]) => h`<a href="#/${key}" class="${key === active ? "active" : ""}" ${key === active ? h`aria-current="page"` : ""}>
      <span class="ico" aria-hidden="true">${r.ico}</span><span class="label">${r.navTitle || r.title}</span><span class="badge ${r.badgeTone || ""}" data-badge="${key}" hidden></span></a>`)}</div>`));
}
async function updateBadges() {
  try {
    const s = await get("/summary?month=" + encodeURIComponent(state.month));
    state.summary = s;
    for (const [key, r] of Object.entries(routes)) {
      const el = $(`[data-badge="${key}"]`);
      if (!el) continue;
      const n = r.badge ? r.badge(s) || 0 : 0;
      el.hidden = !n; el.textContent = n > 99 ? "99+" : n;
    }
  } catch { /* badges are best-effort */ }
}

let epoch = 0, lastPage = null;
async function render({ keepScroll = false } = {}) {
  if (!state.session) return;
  const { page, params } = parseHash();
  const m = params.get("honap");
  const route = routes[page];
  if (route?.monthly) state.month = m && /^\d{4}-(0[1-9]|1[0-2])$/.test(m) ? m : currentMonth();
  const blocked = (route?.admin && !ctx.isAdmin()) || (route?.manager && !ctx.isManager()) || (route?.employee && !state.session?.employee_id);
  const meta = !route ? { title: "Az oldal nem található", subtitle: "404-es hiba" } : blocked ? { title: "Hozzáférés megtagadva", subtitle: "403-as hiba" } : route;
  const changedPage = page !== lastPage;
  state.page = page; lastPage = page;

  renderNav(page);
  document.body.classList.remove("nav-open");
  $("#page-title").textContent = meta.title;
  $("#page-subtitle").textContent = meta.subtitle || "";
  document.title = `${meta.title} · Beosztáskezelő`;
  $("#month-picker").hidden = !route?.monthly || blocked;
  $("#month-label").textContent = fmtMonth(state.month);
  $("#month-today").hidden = state.month === currentMonth();

  const content = $("#content"), id = ++epoch, y = window.scrollY;
  if (!keepScroll || changedPage) content.innerHTML = str(skeleton());
  try {
    const out = !route ? pages.notFound() : blocked ? pages.forbidden() : await route.view(params);
    if (id !== epoch) return;
    content.innerHTML = str(out?.html ?? out);
    out?.mount?.(content);
    if (keepScroll && !changedPage) window.scrollTo(0, y);
  } catch (err) {
    if (id !== epoch || err.status === 401) return;
    console.error(err);
    content.innerHTML = str(pages.error(err));
  }
  if (changedPage) { window.scrollTo(0, 0); $("#page-title").focus({ preventScroll: true }); }
  updateBadges();
}

/* ---------- Session ---------- */
function loginMessage(text, tone = "error") {
  const box = $("#login-error");
  box.textContent = text; box.hidden = !text; box.className = `login-msg ${tone}`;
}
function showLogin(message = "", tone = "error") {
  state.session = null; state.staff = null; setCsrf(null);
  closeModal();
  $("#app").hidden = true; $("#login").hidden = false;
  loginMessage(message, tone);
  $("#login-form [name=username]").focus();
}
function boot(session) {
  state.session = session; setCsrf(session.csrf); state.calSeen = null;
  $("#login").hidden = true; $("#app").hidden = false;
  const name = session.name || session.username;
  $("#identity").innerHTML = str(h`<span class="avatar" aria-hidden="true">${name.split(" ").map((x) => x[0]).join("").slice(0, 2)}</span><span><b>${name}</b><small>${session.role_label || session.role} · ${session.username}</small></span>`);
  $("#today").textContent = fmtDateLong(todayStr());
  lastPage = null;
  render();
}
onUnauthorized(() => { if (state.session) showLogin("A munkameneted lejárt, kérlek jelentkezz be újra. Utána ugyanide térsz vissza.", "info"); });

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target, btn = form.querySelector("button[type=submit]");
  btn.disabled = true; btn.classList.add("loading"); loginMessage("");
  try {
    const session = await post("/login", Object.fromEntries(new FormData(form)));
    form.reset(); boot(session);
  } catch (err) {
    loginMessage(err.status === 401 ? "Hibás felhasználónév vagy jelszó." : err.message);
    form.querySelector("[name=password]").select();
  } finally { btn.disabled = false; btn.classList.remove("loading"); }
});
$("#toggle-password").addEventListener("click", (e) => {
  const pw = $("#login-form [name=password]"), show = pw.type === "password";
  pw.type = show ? "text" : "password";
  e.currentTarget.setAttribute("aria-pressed", String(show));
  e.currentTarget.textContent = show ? "Elrejt" : "Mutat";
});
$("#logout").addEventListener("click", async () => {
  try { await post("/logout"); } catch { /* the session may already be gone */ }
  history.replaceState(null, "", location.pathname);
  showLogin("Sikeresen kijelentkeztél. Viszlát! 👋", "info");
});

/* ---------- Global events ---------- */
window.addEventListener("hashchange", () => render());
$("#month-prev").onclick = () => setMonth(addMonths(state.month, -1));
$("#month-next").onclick = () => setMonth(addMonths(state.month, 1));
$("#month-today").onclick = () => setMonth(currentMonth());
$("#menu-toggle").onclick = () => document.body.classList.toggle("nav-open");
$("#nav-backdrop").onclick = () => document.body.classList.remove("nav-open");

document.addEventListener("click", async (e) => {
  const nav = e.target.closest("[data-nav]");
  if (nav) { navigate(nav.dataset.nav); return; }
  const el = e.target.closest("[data-action]");
  if (!el || el.disabled) return;
  const name = el.dataset.action;
  if (name === "close-modal") { closeModal(); return; }
  if (name === "go") { closeModal(); navigate(el.dataset.page); return; }
  if (name === "back") { history.length > 1 ? history.back() : navigate(DEFAULT_PAGE); return; }
  if (name === "retry") { render(); return; }
  const fn = actions[name];
  if (!fn) return;
  el.disabled = true;
  try { await fn({ ...el.dataset }, el); }
  catch (err) { if (err.status !== 401) toast(err.message, "error"); }
  finally { el.disabled = false; }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.body.classList.remove("nav-open");
  if (e.altKey && !e.ctrlKey && !e.metaKey && routes[state.page]?.monthly && state.session && !document.querySelector("dialog[open]")) {
    if (e.key === "ArrowLeft") { e.preventDefault(); setMonth(addMonths(state.month, -1)); }
    if (e.key === "ArrowRight") { e.preventDefault(); setMonth(addMonths(state.month, 1)); }
  }
});
window.addEventListener("offline", () => { $("#offline").hidden = false; });
window.addEventListener("online", () => { $("#offline").hidden = true; toast("Újra van kapcsolat.", "info"); if (state.session) render({ keepScroll: true }); });
window.addEventListener("unhandledrejection", (e) => { console.error(e.reason); toast(e.reason?.message || "Váratlan hiba történt.", "error"); });
window.addEventListener("error", (e) => { console.error(e.error || e.message); toast("Váratlan hiba történt a felületen. Ha ismétlődik, frissítsd az oldalt.", "error"); });

/* ---------- Start ---------- */
if (!navigator.onLine) $("#offline").hidden = false;
get("/session").then(boot).catch((err) => showLogin(err.status === 0 ? err.message : ""));
