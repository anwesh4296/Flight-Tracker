"use strict";

/* ---------------- bridge to Python ---------------- */
// Browser dev mode (python app.py --browser) loads the page with ?mode=http.
// Anything else is the desktop window, which talks to Python through pywebview.
const HTTP_MODE = new URLSearchParams(location.search).get("mode") === "http";
const bridgeReady = () =>
  !!(window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_status === "function");

const ready = new Promise((resolve) => {
  if (HTTP_MODE || bridgeReady()) return resolve();
  window.addEventListener("pywebviewready", () => bridgeReady() && resolve());
  const t = setInterval(() => { if (bridgeReady()) { clearInterval(t); resolve(); } }, 50);
});

const api = new Proxy({}, {
  get: (_, name) => async (...args) => {
    await ready;
    let res;
    if (!HTTP_MODE) {
      res = await window.pywebview.api[name](...args);
    } else {
      const r = await fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) });
      res = await r.json();
    }
    if (!res || !res.ok) throw new Error((res && res.error) || "No response from the app.");
    return res.data;
  },
});

/* ---------------- state ---------------- */
const state = {
  routes: [],
  routeId: null,
  grid: null,
  metric: "cheapest",
  selected: null,          // "YYYY-MM-DD|n"
  lastProgressKey: "",
  seenNotifIds: new Set(),
  firstStatus: true,
};

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};

/* ---------------- formatting ---------------- */
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const parseDate = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
const md = (d) => `${MON[d.getMonth()]} ${d.getDate()}`;
const dmd = (d) => `${DOW[d.getDay()]}, ${md(d)}`;
const money = (n) => (n == null ? "" : "$" + Number(n).toLocaleString("en-US"));
const listJoin = (a) => a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " or " + a[a.length - 1];

function ago(ts) {
  if (!ts) return "never";
  const t = new Date(ts.replace(" ", "T"));
  const mins = Math.round((Date.now() - t.getTime()) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 24) return `${h} hr ago`;
  return `${Math.round(h / 24)} days ago`;
}

function clock(ts) {
  const t = new Date(ts.replace(" ", "T"));
  return t.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._h);
  toast._h = setTimeout(() => (t.hidden = true), 6000);
}

/* ---------------- heat colors ---------------- */
const STOPS = [[0x17, 0x78, 0x5f], [0xf2, 0xee, 0xdf], [0xb8, 0x43, 0x5a]];
function heat(t) {
  t = Math.max(0, Math.min(1, t));
  const [a, b, u] = t < 0.5 ? [STOPS[0], STOPS[1], t * 2] : [STOPS[1], STOPS[2], (t - 0.5) * 2];
  const c = a.map((v, i) => Math.round(v + (b[i] - v) * u));
  const lum = (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255;
  return { bg: `rgb(${c.join(",")})`, dark: lum < 0.55 };
}

/* ---------------- routes sidebar ---------------- */
async function loadRoutes() {
  state.routes = await api.list_routes();
  const nav = $("routeList");
  nav.replaceChildren();
  for (const r of state.routes) {
    const b = el("button", "route-item" + (r.active && !r.expired ? "" : " off"));
    b.setAttribute("aria-current", String(r.id === state.routeId));
    const codes = el("span", "codes");
    codes.append(r.origin, el("span", "arrow", "→"), r.dest);
    const best = el("span", "best", r.best ? money(r.best) : "");
    const f = parseDate(r.first_dep), l = parseDate(r.last_dep);
    let sub = `${md(f)} to ${md(l)}`;
    if (r.expired) sub += ", dates passed";
    else if (!r.active) sub += ", paused";
    else if (r.priced < r.cells) sub += `, ${r.priced} of ${r.cells} priced`;
    b.append(codes, best, el("span", "sub", sub));
    b.addEventListener("click", () => selectRoute(r.id));
    nav.append(b);
  }
  const has = state.routes.length > 0;
  $("empty").hidden = has;
  $("routeView").hidden = !has;
  if (!has) { state.routeId = null; renderDetail(); return; }
  if (!state.routes.some((r) => r.id === state.routeId)) await selectRoute(state.routes[0].id);
}

async function selectRoute(id) {
  if (state.routeId !== id) state.selected = null;
  state.routeId = id;
  document.querySelectorAll(".route-item").forEach((b, i) => {
    b.setAttribute("aria-current", String(state.routes[i] && state.routes[i].id === id));
  });
  await loadGrid();
}

/* ---------------- grid ---------------- */
async function loadGrid() {
  if (state.routeId == null) return;
  state.grid = await api.get_grid(state.routeId);
  renderHeader();
  renderGrid();
  renderDetail();
}

function renderHeader() {
  const { route } = state.grid;
  const meta = state.routes.find((r) => r.id === route.id) || {};
  const h = $("rtCodes");
  h.replaceChildren(route.origin, el("span", "arrow", "→"), route.dest);
  const lens = state.grid.lengths;
  $("rtWindow").textContent =
    `Leaving ${md(parseDate(route.first_dep))} to ${md(parseDate(route.last_dep))}, ` +
    `staying ${listJoin(lens.map(String))} nights. Checked every ${route.refresh_hours} hours.`;

  const stats = $("stats");
  stats.replaceChildren();
  const add = (k, v, small) => {
    const d = el("div");
    const dd = el("dd", null, v);
    if (small) dd.append(el("small", null, small));
    d.append(el("dt", null, k), dd);
    stats.append(d);
  };
  add("Lowest fare", meta.best ? money(meta.best) : "Not yet");
  add("Lowest nonstop", meta.best_nonstop ? money(meta.best_nonstop) : "Not yet");
  add("Combinations priced", `${meta.priced ?? 0} of ${meta.cells ?? 0}`);
  add("Last full check", ago(route.last_refresh_at));
  if (route.target_price) add("Alert at", money(route.target_price), route.alert_nonstop ? "nonstop" : "");
}

function cellValue(c) {
  return state.metric === "nonstop" ? c.nonstop : c.cheapest;
}

function renderGrid(working) {
  const g = state.grid;
  const table = $("grid");
  table.replaceChildren();
  const today = new Date(); today.setHours(0, 0, 0, 0);

  const thead = el("thead");
  const hr = el("tr");
  hr.append(el("th", null, "Leaving"));
  for (const n of g.lengths) hr.append(el("th", null, `${n} night${n === 1 ? "" : "s"}`));
  thead.append(hr);
  table.append(thead);

  const visible = Object.entries(g.cells).filter(([, c]) => !c.past);
  const vals = visible.map(([, c]) => cellValue(c)).filter((v) => v != null);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const span = hi - lo || 1;

  const tbody = el("tbody");
  let prevMonth = null;
  for (const dep of g.dates) {
    const d = parseDate(dep);
    if (d < today) continue;
    const tr = el("tr");
    if (d.getDay() === 5 || d.getDay() === 6) tr.classList.add("weekend");
    if (prevMonth !== null && d.getMonth() !== prevMonth) tr.classList.add("month-start");
    prevMonth = d.getMonth();
    const th = el("th");
    th.append(el("span", "dow", DOW[d.getDay()]), md(d));
    tr.append(th);

    for (const n of g.lengths) {
      const key = `${dep}|${n}`;
      const c = g.cells[key];
      const v = cellValue(c);
      const td = el("td");
      const b = el("button", "cell");
      b.dataset.key = key;
      const back = addDays(d, n);
      let label = `Leave ${dmd(d)}, return ${dmd(back)}. `;

      if (v != null) {
        const h = heat((v - lo) / span);
        b.style.background = h.bg;
        if (h.dark) b.classList.add("dark");
        b.append(el("span", "p", money(v)));
        const prev = state.metric === "nonstop" ? c.prev_nonstop : c.prev_cheapest;
        if (prev != null && prev !== v) {
          const diff = v - prev;
          b.append(el("span", "t", `${diff < 0 ? "▼" : "▲"} ${money(Math.abs(diff))}`));
          label += `${money(v)}, ${diff < 0 ? "down" : "up"} ${money(Math.abs(diff))} since the last check.`;
        } else {
          const stopsTxt = state.metric === "nonstop" || c.cheapest_stops === 0 ? "nonstop"
            : c.cheapest_stops == null ? "" : `${c.cheapest_stops} stop${c.cheapest_stops > 1 ? "s" : ""}`;
          b.append(el("span", "t", stopsTxt));
          label += money(v) + ".";
        }
        if (v === lo) { b.classList.add("lowest"); label += " Lowest fare in the grid."; }
      } else {
        b.classList.add("none");
        let txt = "waiting";
        if (c.cheapest != null && state.metric === "nonstop") txt = "no nonstop";
        else if (c.status === "empty") txt = "no flights";
        else if (c.status === "blocked") txt = "retry later";
        else if (c.status === "error") txt = "failed";
        b.append(el("span", "p", txt));
        label += txt + ".";
      }
      if (working === key) b.classList.add("working");
      if (state.selected === key) b.classList.add("selected");
      b.setAttribute("aria-label", label);
      b.addEventListener("click", () => selectCell(key));
      td.append(b);
      tr.append(td);
    }
    tbody.append(tr);
  }
  table.append(tbody);
}

function selectCell(key) {
  state.selected = state.selected === key ? null : key;
  document.querySelectorAll(".cell.selected").forEach((c) => c.classList.remove("selected"));
  if (state.selected) {
    const b = document.querySelector(`.cell[data-key="${key}"]`);
    if (b) b.classList.add("selected");
  }
  renderDetail();
}

/* ---------------- detail panel ---------------- */
async function renderDetail() {
  const box = $("detail");
  box.replaceChildren();
  if (!state.grid || state.routeId == null) {
    box.append(el("p", "muted", "Add a route to start tracking prices."));
    return;
  }
  const route = state.grid.route;

  if (!state.selected) {
    box.append(el("h2", null, "Price trend"));
    box.append(el("p", "sub", "Lowest fare anywhere in the grid, by day."));
    const trend = await api.get_route_trend(route.id);
    const pts = trend.filter((t) => t.low != null);
    if (pts.length < 2) {
      box.append(el("p", "muted", "The trend appears after the tracker has checked prices on two different days."));
    } else {
      box.append(chart(pts.map((t) => ({ x: t.day, y: t.low, y2: t.nonstop_low })), route.target_price));
    }
    box.append(el("p", "muted", "Select any price in the grid to see its own history and open it in Google Flights."));
    return;
  }

  const [dep, n] = state.selected.split("|");
  const c = state.grid.cells[state.selected];
  const d = parseDate(dep), back = addDays(d, Number(n));
  box.append(el("h2", null, `${dmd(d)} to ${dmd(back)}`));
  box.append(el("p", "sub", `${route.origin} to ${route.dest}, ${n} nights, round trip for one adult`));

  const fare = (k, v, a) => {
    const f = el("div", "fare");
    f.append(el("span", "k", k), el("span", "v", v == null ? "None" : money(v)), el("span", "a", a || ""));
    box.append(f);
  };
  if (c.cheapest == null) {
    box.append(el("p", "muted", c.status ? "No price for this combination yet." : "This combination hasn't been checked yet."));
  } else {
    const stops = c.cheapest_stops == null ? ""
      : c.cheapest_stops ? `, ${c.cheapest_stops} stop${c.cheapest_stops > 1 ? "s" : ""}` : ", nonstop";
    fare("Cheapest", c.cheapest, (c.cheapest_airlines || "") + stops);
    fare("Cheapest nonstop", c.nonstop, c.nonstop_airlines || "No nonstop found");
    box.append(el("p", "muted", `Checked ${ago(c.checked_at)}`));

    const hist = await api.get_history(route.id, dep, Number(n));
    box.append(el("p", "chart-title", "Price history"));
    if (hist.length < 2) box.append(el("p", "muted", "History builds up with each check."));
    else box.append(chart(hist.map((h) => ({ x: h.checked_at, y: h.cheapest, y2: h.nonstop })), route.target_price));
  }

  const actions = el("div", "actions");
  if (c.url) {
    const open = el("button", "btn primary", "Open in Google Flights");
    open.addEventListener("click", () => api.open_url(c.url).catch((e) => toast(e.message)));
    actions.append(open);
  }
  const close = el("button", "btn", "Back to route trend");
  close.addEventListener("click", () => selectCell(state.selected));
  actions.append(close);
  box.append(actions);
}

function chart(points, target) {
  const W = 280, H = 170, L = 40, R = 8, T = 10, B = 22;
  const ys = points.flatMap((p) => [p.y, p.y2]).filter((v) => v != null);
  if (target) ys.push(target);
  let lo = Math.min(...ys), hi = Math.max(...ys);
  const pad = Math.max(10, (hi - lo) * 0.12);
  lo -= pad; hi += pad;
  const x = (i) => L + (points.length === 1 ? 0 : (i / (points.length - 1)) * (W - L - R));
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("class", "chart");
  svg.setAttribute("role", "img");
  const add = (tag, attrs, text) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    svg.append(e);
    return e;
  };
  for (const v of [hi - pad, (hi + lo) / 2, lo + pad]) {
    add("line", { x1: L, x2: W - R, y1: y(v), y2: y(v), class: "axis" });
    add("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, money(Math.round(v)));
  }
  if (target) add("line", { x1: L, x2: W - R, y1: y(target), y2: y(target), class: "target" });
  const path = (key) => {
    let dstr = "", pen = false;
    points.forEach((p, i) => {
      if (p[key] == null) { pen = false; return; }
      dstr += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(p[key]).toFixed(1)}`;
      pen = true;
    });
    return dstr;
  };
  add("path", { d: path("y2"), class: "l2" });
  add("path", { d: path("y"), class: "l1" });
  const last = points.length - 1;
  add("circle", { cx: x(last), cy: y(points[last].y), r: 3.5 });
  const lbl = (p) => (p.x.length > 10 ? clock(p.x) : md(parseDate(p.x)));
  add("text", { x: L, y: H - 4 }, lbl(points[0]));
  add("text", { x: W - R, y: H - 4, "text-anchor": "end" }, lbl(points[last]));
  svg.setAttribute("aria-label", `Price went from ${money(points[0].y)} to ${money(points[last].y)}.`);

  const wrap = el("div");
  wrap.append(svg);
  const key = el("div", "key");
  const k = (cls, t) => { const s = el("span"); s.append(el("i", cls), t); key.append(s); };
  k("", "Cheapest");
  k("ns", "Nonstop");
  if (target) k("tg", "Your alert price");
  wrap.append(key);
  return wrap;
}

/* ---------------- status polling ---------------- */
async function pollStatus() {
  let s;
  try { s = await api.get_status(); } catch { return; }
  const dot = $("statusDot"), text = $("statusText"), prog = $("progress");
  dot.className = "dot";
  if (s.blocked_until) {
    dot.classList.add("bad");
    text.textContent = `Google is limiting requests. Searches resume around ${clock(s.blocked_until)}.`;
    prog.hidden = true;
  } else if (s.paused) {
    dot.classList.add("warn");
    text.textContent = "Searches paused";
    prog.hidden = true;
  } else if (s.current) {
    dot.classList.add("busy");
    text.textContent = `Checking ${s.current.label}: ${s.current.done} of ${s.current.total}`;
    prog.hidden = false;
    $("progressBar").style.width = `${(100 * s.current.done) / Math.max(1, s.current.total)}%`;
  } else {
    text.textContent = s.message || "Up to date";
    prog.hidden = true;
  }
  $("pauseBtn").textContent = s.paused ? "Resume searches" : "Pause searches";
  $("pauseBtn").dataset.paused = s.paused ? "1" : "";

  // live grid updates while the current route is being checked
  const key = s.current ? `${s.current.route_id}:${s.current.done}` : "";
  if (key !== state.lastProgressKey) {
    const wasRunning = state.lastProgressKey !== "";
    state.lastProgressKey = key;
    if (s.current && s.current.route_id === state.routeId) {
      await loadRoutes(); await loadGrid();
      if (s.current.cell) {
        const [dep, n] = s.current.cell.split(" +");
        renderGrid(`${dep}|${parseInt(n, 10)}`);
      }
    } else if (wasRunning || s.current) {
      await loadRoutes();
      if (state.routeId != null) await loadGrid();
    }
  }

  // alerts
  const count = $("bellCount");
  count.hidden = !s.unseen;
  count.textContent = s.unseen;
  renderAlerts(s.notifications);
  for (const n of s.notifications) {
    if (!state.seenNotifIds.has(n.id)) {
      state.seenNotifIds.add(n.id);
      if (!state.firstStatus && !n.seen) toast(n.message);
    }
  }
  state.firstStatus = false;
}

function renderAlerts(list) {
  const ul = $("alertsList");
  ul.replaceChildren();
  if (!list.length) { ul.append(el("li", null, "No alerts yet. Set an alert price on a route to get one when fares drop.")); return; }
  for (const n of list) {
    const li = el("li", n.seen ? "" : "new", n.message);
    li.append(el("time", null, clock(n.created_at)));
    ul.append(li);
  }
}

/* ---------------- route dialog ---------------- */
const routeDialog = $("routeDialog");
const routeForm = $("routeForm");
let editingId = null;

function isoDate(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function openRouteDialog(route) {
  editingId = route ? route.id : null;
  routeForm.reset();
  $("routeError").textContent = "";
  $("routeDialogTitle").textContent = route ? "Edit route" : "Add a route";
  $("routeSubmit").textContent = route ? "Save changes" : "Start tracking";
  $("deleteRouteBtn").hidden = !route;
  routeForm.origin.disabled = routeForm.dest.disabled = !!route;
  const today = new Date();
  if (route) {
    routeForm.origin.value = route.origin;
    routeForm.dest.value = route.dest;
    routeForm.first_dep.value = route.first_dep;
    routeForm.last_dep.value = route.last_dep;
    routeForm.lengths.value = route.lengths.split(",").join(", ");
    routeForm.refresh_hours.value = String(Math.round(route.refresh_hours));
    routeForm.target_price.value = route.target_price || "";
    routeForm.alert_nonstop.checked = !!route.alert_nonstop;
  } else {
    routeForm.first_dep.value = isoDate(addDays(today, 14));
    routeForm.last_dep.value = isoDate(addDays(today, 27));
    routeForm.lengths.value = "3, 4, 5, 7";
  }
  routeForm.first_dep.min = routeForm.last_dep.min = isoDate(today);
  updateEstimate();
  routeDialog.showModal();
  (route ? routeForm.first_dep : routeForm.origin).focus();
}

function updateEstimate() {
  const f = routeForm.first_dep.value, l = routeForm.last_dep.value;
  const lens = routeForm.lengths.value.split(/[,\s]+/).filter(Boolean);
  if (!f || !l || !lens.length) { $("estimate").textContent = ""; return; }
  const days = Math.round((parseDate(l) - parseDate(f)) / 86400000) + 1;
  if (days < 1) { $("estimate").textContent = ""; return; }
  const cells = days * lens.length;
  const delay = Number(state.settings?.delay_seconds || 10);
  const mins = Math.max(1, Math.round((cells * (delay + 3)) / 60));
  $("estimate").textContent = `${cells} combinations to check, about ${mins} minutes per full refresh.`;
}
["first_dep", "last_dep", "lengths"].forEach((n) => routeForm[n].addEventListener("input", updateEstimate));

routeForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(routeForm));
  data.alert_nonstop = routeForm.alert_nonstop.checked;
  if (editingId) { data.origin = routeForm.origin.value; data.dest = routeForm.dest.value; }
  try {
    if (editingId) {
      await api.update_route(editingId, data);
      toast("Changes saved.");
    } else {
      const id = await api.add_route(data);
      state.routeId = id;
      toast("Tracking started. The first prices appear within a minute.");
    }
    routeDialog.close();
    await loadRoutes();
    await loadGrid();
  } catch (err) {
    $("routeError").textContent = err.message;
  }
});

$("deleteRouteBtn").addEventListener("click", async () => {
  const r = state.routes.find((x) => x.id === editingId);
  if (!confirm(`Delete ${r.origin} to ${r.dest} and all of its price history?`)) return;
  await api.delete_route(editingId);
  routeDialog.close();
  state.routeId = null;
  toast("Route deleted.");
  await loadRoutes();
});

/* ---------------- settings ---------------- */
const settingsDialog = $("settingsDialog");
const settingsForm = $("settingsForm");
async function openSettings() {
  const s = await api.get_settings();
  state.settings = s;
  settingsForm.delay_seconds.value = s.delay_seconds;
  settingsForm.block_backoff_minutes.value = s.block_backoff_minutes;
  settingsForm.proxy.value = s.proxy || "";
  settingsForm.desktop_notifications.checked = s.desktop_notifications === "1";
  settingsForm.keep_in_tray.checked = s.keep_in_tray !== "0";
  settingsForm.start_with_windows.checked = !!s.start_with_windows;
  $("startupRow").hidden = !s.startup_supported;
  if (s.platform === "darwin") {
    $("keepLabel").textContent = "Keep checking prices from the menu bar when I close the window";
    $("startupLabel").textContent = "Start when I log in, hidden in the menu bar";
  }
  $("settingsError").textContent = "";
  settingsDialog.showModal();
}
settingsForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(settingsForm));
  data.desktop_notifications = settingsForm.desktop_notifications.checked;
  data.keep_in_tray = settingsForm.keep_in_tray.checked;
  data.start_with_windows = settingsForm.start_with_windows.checked;
  try {
    await api.save_settings(data);
    state.settings = await api.get_settings();
    settingsDialog.close();
    toast("Settings saved.");
  } catch (err) {
    $("settingsError").textContent = err.message;
  }
});

/* ---------------- wiring ---------------- */
document.querySelectorAll("[data-close]").forEach((b) =>
  b.addEventListener("click", () => b.closest("dialog").close()));
$("addRouteBtn").addEventListener("click", () => openRouteDialog());
document.querySelector('[data-action="add"]').addEventListener("click", () => openRouteDialog());
$("editBtn").addEventListener("click", () => openRouteDialog(state.grid.route));
$("refreshBtn").addEventListener("click", async () => {
  await api.refresh_now(state.routeId);
  toast("Checking every combination now. Prices update as they come in.");
});
$("settingsBtn").addEventListener("click", openSettings);
$("pauseBtn").addEventListener("click", async () => {
  await api.set_paused(!$("pauseBtn").dataset.paused);
  pollStatus();
});
$("bellBtn").addEventListener("click", async () => {
  const p = $("alertsPanel");
  p.hidden = !p.hidden;
  if (!p.hidden) { await api.mark_seen(); pollStatus(); }
});
document.addEventListener("click", (e) => {
  const p = $("alertsPanel");
  if (!p.hidden && !p.contains(e.target) && !$("bellBtn").contains(e.target)) p.hidden = true;
});
document.querySelectorAll(".seg button").forEach((b) =>
  b.addEventListener("click", () => {
    state.metric = b.dataset.metric;
    document.querySelectorAll(".seg button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    renderGrid();
  }));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && state.selected && !document.querySelector("dialog[open]")) selectCell(state.selected);
});

(async function init() {
  for (let attempt = 1; ; attempt++) {
    try {
      state.settings = await api.get_settings();
      await loadRoutes();
      break;
    } catch (e) {
      if (attempt >= 5) { toast(`The app couldn't load your routes: ${e.message}`); break; }
      await new Promise((r) => setTimeout(r, 500 * attempt));
    }
  }
  pollStatus();
  setInterval(pollStatus, 2500);
  setInterval(() => loadRoutes().catch(() => {}), 60000);
})();
