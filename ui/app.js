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
const slash = (codes) => codes.split(",").join("/");
// Sidebar shows "JFK+2" for a metro side so the name fits.
const shortCodes = (codes) => { const c = codes.split(","); return c.length > 1 ? `${c[0]}+${c.length - 1}` : c[0]; };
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
    codes.append(shortCodes(r.origin), el("span", "arrow", "→"), shortCodes(r.dest));
    b.title = `${r.origin_name} to ${r.dest_name}`;
    const best = el("span", "best", r.best ? money(r.best) : "");
    const f = parseDate(r.first_dep), l = parseDate(r.last_dep);
    let sub = `${md(f)} to ${md(l)}`;
    if (r.weekdays) sub += `, ${daysText(r.weekdays)}`;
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
  h.replaceChildren(slash(route.origin), el("span", "arrow", "→"), slash(route.dest));
  const lens = state.grid.lengths;
  const days = route.weekdays ? ` on ${daysText(route.weekdays)}` : "";
  $("rtWindow").textContent =
    `${meta.origin_name || ""} to ${meta.dest_name || ""}, ${travelersText(route)}. ` +
    `Leaving ${md(parseDate(route.first_dep))} to ${md(parseDate(route.last_dep))}${days}, ` +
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
  if (meta.best_ever && meta.best_ever < (meta.best || Infinity)) add("Lowest ever seen", money(meta.best_ever));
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
        const d2 = deal(c);
        if (d2) label += ` ${d2.badge}.`;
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

/* ---------------- deal context ---------------- */
// How the current price compares with every earlier check of the same square.
function deal(c) {
  const ns = state.metric === "nonstop";
  const v = ns ? c.nonstop : c.cheapest;
  const low = ns ? c.ns_low : c.low, avg = ns ? c.ns_avg : c.avg;
  if (v == null || !avg || (c.checks || 0) < 3) return null;
  const pct = Math.round((100 * (v - avg)) / avg);
  const text = `Lowest seen ${money(low)}, average ${money(avg)} over ${c.checks} checks.`;
  if (v <= low && v < avg) return { tone: "good", badge: "Lowest price seen yet", text };
  if (pct <= -5) return { tone: "good", badge: `${-pct}% below average`, text };
  if (pct >= 5) return { tone: "bad", badge: `${pct}% above average`, text };
  return { tone: "flat", badge: "About average", text };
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
  const party = Number(route.adults || 1) + Number(route.children || 0);
  box.append(el("p", "sub", `${slash(route.origin)} to ${slash(route.dest)}, ${n} nights, round trip, ` +
    `${travelersText(route)}${party > 1 ? ". Prices are totals for everyone" : ""}`));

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
    const via = (r) => (r ? ` · ${r.replace("-", " to ")}` : "");
    fare("Cheapest", c.cheapest, (c.cheapest_airlines || "") + stops + via(c.cheapest_route));
    fare("Cheapest nonstop", c.nonstop, c.nonstop ? (c.nonstop_airlines || "") + via(c.nonstop_route) : "No nonstop found");
    const d2 = deal(c);
    if (d2) {
      const box2 = el("div", "deal");
      box2.append(el("span", `badge ${d2.tone}`, d2.badge), el("p", null, d2.text));
      box.append(box2);
    }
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
  const up = $("updateBtn");
  up.hidden = !s.update;
  if (s.update) { up.textContent = `Version ${s.update} is available`; up.dataset.url = s.update_url; }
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

/* ---------------- airports ---------------- */
// The list comes from tracker/airports.py (ui/airports.json, built by
// scripts/build_airports.py from OurAirports data).
const AP = { list: [], byCode: new Map(), alias: new Map(), metros: [], states: {}, loaded: null };

const fold = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const words = (s) => fold(s).split(/[^a-z0-9]+/).filter(Boolean);

function loadAirports() {
  if (!AP.loaded) {
    AP.loaded = api.get_airports().then((raw) => {
      if (!raw) return;
      AP.states = raw.states || {};
      for (const [code, name, city, region, us, size, aliases] of raw.airports) {
        const stateName = us && AP.states[region] ? AP.states[region] : "";
        const a = {
          code, name, city, region, us: !!us, size, aliases,
          where: [city, region].filter(Boolean).join(", "),
          cityF: fold(city), nameW: words(name), cityW: words(city),
          regionF: fold(region), stateF: fold(stateName),
        };
        AP.list.push(a);
        AP.byCode.set(code, a);
        for (const x of aliases) if (!AP.alias.has(x)) AP.alias.set(x, code);
      }
      AP.metros = (raw.metros || []).map((m) => ({
        ...m, nameF: fold(m.name), nameW: words(m.name), akaF: m.aka.map(fold),
      }));
    }).catch(() => { AP.loaded = null; });
  }
  return AP.loaded;
}

const apResolve = (code) => {
  code = String(code || "").toUpperCase();
  return AP.byCode.has(code) ? code : AP.alias.get(code) || null;
};

// "orl", "new york", "MCO", "florida", "o'hare", "san jose ca"
function searchAirports(query, exclude = new Set(), limit = 8) {
  const q = fold(query).trim();
  if (!q) return [];
  const qw = words(q);
  const up = q.toUpperCase();
  const prefixAll = (tokens, hay) => tokens.every((t) => hay.some((w) => w.startsWith(t)));
  const out = [];

  for (const m of AP.metros) {
    let s = 0;
    if (m.akaF.includes(q)) s = 950;
    else if (m.nameF.startsWith(q)) s = 900;
    else if (m.akaF.some((a) => a.startsWith(q)) && q.length >= 2) s = 820;
    else if (qw.length && prefixAll(qw, m.nameW)) s = 780;
    if (s && !m.codes.every((c) => exclude.has(c))) out.push({ kind: "metro", item: m, score: s });
  }

  for (const a of AP.list) {
    if (exclude.has(a.code)) continue;
    let s = 0;
    if (up.length === 3 && a.code === up) s = 1000;
    else if (up.length === 3 && a.aliases.includes(up)) s = 980;
    else if (a.cityF === q) s = 700;
    else if (a.cityF.startsWith(q)) s = 640;
    else if (up.length <= 3 && /^[A-Z]+$/.test(up) && a.code.startsWith(up)) s = 600;
    else if (qw.length && prefixAll(qw, [...a.cityW, ...a.nameW])) s = 480;
    else if (qw.length > 1 && prefixAll(qw, [...a.cityW, ...a.nameW, a.regionF, ...words(a.stateF)])) s = 420;
    else if (q.length >= 4 && a.stateF.startsWith(q)) s = 300;
    else if (q.length === 2 && a.us && a.regionF === q) s = 300;
    else if (q.length >= 4 && a.regionF.startsWith(q)) s = 250;
    if (!s) continue;
    s += (a.us ? 60 : 0) + (2 - a.size) * 25;
    out.push({ kind: "airport", item: a, score: s });
  }
  out.sort((x, y) => y.score - x.score || fold(x.item.code || x.item.name).localeCompare(fold(y.item.code || y.item.name)));
  return out.slice(0, limit);
}

// Readable name for a list of codes: a metro area, or the city.
function placeName(codes) {
  if (codes.length > 1) {
    const m = AP.metros.find((m) => m.codes.length === codes.length && m.codes.every((c) => codes.includes(c)));
    if (m) return m.name;
  }
  const cities = [];
  for (const c of codes) {
    const a = AP.byCode.get(c);
    const t = a ? a.where : c;
    if (!cities.includes(t)) cities.push(t);
  }
  return cities.join(" / ");
}

const MAX_PER_SIDE = 5;

class AirportPicker {
  constructor(root) {
    this.root = root;
    this.box = root.querySelector(".ap-box");
    this.chips = root.querySelector(".ap-chips");
    this.input = root.querySelector(".ap-input");
    this.list = root.querySelector(".ap-list");
    this.hint = root.querySelector(".ap-hint");
    this.hidden = root.querySelector('input[type="hidden"]');
    this.codes = [];
    this.results = [];
    this.active = -1;
    this.disabled = false;
    this.onchange = () => {};

    this.box.addEventListener("mousedown", (e) => {
      if (e.target === this.box || e.target === this.chips) { e.preventDefault(); this.input.focus(); }
    });
    this.input.addEventListener("input", () => this.search());
    this.input.addEventListener("focus", () => { if (this.input.value) this.search(); });
    this.input.addEventListener("blur", () => setTimeout(() => this.commitTyped(true), 120));
    this.input.addEventListener("keydown", (e) => this.key(e));
    this.list.addEventListener("mousedown", (e) => {
      const li = e.target.closest("li[data-i]");
      if (!li) return;
      e.preventDefault();
      this.choose(Number(li.dataset.i));
    });
  }

  set(codes, disabled = false) {
    this.codes = [...codes];
    this.disabled = disabled;
    this.input.value = "";
    this.input.disabled = disabled;
    this.input.hidden = disabled;
    this.box.classList.toggle("disabled", disabled);
    this.close();
    this.render();
  }

  render() {
    this.chips.replaceChildren();
    for (const c of this.codes) {
      const a = AP.byCode.get(c);
      const chip = el("span", "chip", c);
      if (a) chip.title = `${a.name}, ${a.where}`;
      if (!this.disabled) {
        const x = el("button", null, "×");
        x.type = "button";
        x.setAttribute("aria-label", `Remove ${c}`);
        x.addEventListener("click", () => this.remove(c));
        chip.append(x);
      }
      this.chips.append(chip);
    }
    this.hidden.value = this.codes.join(",");
    this.input.placeholder = this.codes.length ? (this.codes.length < MAX_PER_SIDE ? "Add another airport" : "") : "City, airport or code";
    if (!this.codes.length) this.hint.textContent = "";
    else if (this.codes.length === 1) {
      const a = AP.byCode.get(this.codes[0]);
      this.hint.textContent = a ? `${a.name}, ${a.where}` : "";
    } else {
      this.hint.textContent = `${placeName(this.codes)}: tracks the cheapest of ${this.codes.length} airports`;
    }
    this.onchange();
  }

  add(codes) {
    let full = false;
    for (const c of codes) {
      if (this.codes.includes(c)) continue;
      if (this.codes.length >= MAX_PER_SIDE) { full = true; break; }
      this.codes.push(c);
    }
    this.input.value = "";
    this.close();
    this.render();
    if (full) this.hint.textContent = `At most ${MAX_PER_SIDE} airports on each side.`;
  }

  remove(code) {
    this.codes = this.codes.filter((c) => c !== code);
    this.render();
    this.input.focus();
  }

  search() {
    const q = this.input.value;
    this.results = searchAirports(q, new Set(this.codes));
    this.active = this.results.length ? 0 : -1;
    this.list.replaceChildren();
    if (!q.trim()) { this.close(); return; }
    if (!this.results.length) {
      const li = el("li", "empty", AP.list.length ? "No airports match. Try a city or airport name." : "Loading airports…");
      this.list.append(li);
    }
    this.results.forEach((r, i) => {
      const li = el("li", r.kind === "metro" ? "metro" : "");
      li.id = `${this.list.id}-${i}`;
      li.dataset.i = i;
      li.setAttribute("role", "option");
      if (r.kind === "metro") {
        li.append(el("span", "c", "All"), el("span", "n", r.item.name),
          el("span", "w", `${r.item.codes.length} airports: ${r.item.codes.join(", ")}`));
      } else {
        const a = r.item;
        const alias = a.aliases.includes(q.trim().toUpperCase()) ? ` (also ${q.trim().toUpperCase()})` : "";
        li.append(el("span", "c", a.code), el("span", "n", a.name + alias), el("span", "w", a.where));
      }
      this.list.append(li);
    });
    this.list.hidden = false;
    this.input.setAttribute("aria-expanded", "true");
    this.highlight();
  }

  highlight() {
    [...this.list.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === this.active)));
    const cur = this.list.children[this.active];
    if (cur && cur.id) {
      this.input.setAttribute("aria-activedescendant", cur.id);
      cur.scrollIntoView({ block: "nearest" });
    } else this.input.removeAttribute("aria-activedescendant");
  }

  close() {
    this.list.hidden = true;
    this.input.setAttribute("aria-expanded", "false");
    this.input.removeAttribute("aria-activedescendant");
  }

  choose(i) {
    const r = this.results[i];
    if (!r) return;
    this.add(r.kind === "metro" ? r.item.codes : [r.item.code]);
    this.input.focus();
  }

  // A typed code like "mco" counts as picked when the box loses focus or on Enter.
  commitTyped(onBlur) {
    const code = apResolve(this.input.value.trim());
    if (code) { this.add([code]); return true; }
    if (onBlur) this.close();
    return false;
  }

  key(e) {
    const open = !this.list.hidden;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!open) { this.search(); e.preventDefault(); return; }
      const n = this.results.length;
      if (!n) return;
      this.active = (this.active + (e.key === "ArrowDown" ? 1 : n - 1)) % n;
      this.highlight();
      e.preventDefault();
    } else if (e.key === "Enter") {
      if (open && this.active >= 0) { e.preventDefault(); this.choose(this.active); }
      else if (this.input.value.trim()) { e.preventDefault(); this.commitTyped(false); }
    } else if (e.key === "Escape" && open) {
      e.preventDefault();
      e.stopPropagation();
      this.close();
    } else if (e.key === "," || e.key === "Tab") {
      if (this.input.value.trim() && open && this.active >= 0) {
        e.preventDefault();
        this.choose(this.active);
      }
    } else if (e.key === "Backspace" && !this.input.value && this.codes.length) {
      this.remove(this.codes[this.codes.length - 1]);
    }
  }
}

/* ---------------- route dialog ---------------- */
const routeDialog = $("routeDialog");
const routeForm = $("routeForm");
let editingId = null;
const pickers = {
  origin: new AirportPicker(document.querySelector('.ap[data-field="origin"]')),
  dest: new AirportPicker(document.querySelector('.ap[data-field="dest"]')),
};
pickers.origin.onchange = pickers.dest.onchange = () => updateEstimate();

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
  $("lockedNote").hidden = !route;
  for (const n of ["adults", "children", "cabin"]) routeForm[n].disabled = !!route;
  pickers.origin.set(route ? route.origin.split(",") : [], !!route);
  pickers.dest.set(route ? route.dest.split(",") : [], !!route);
  loadAirports().then(() => { pickers.origin.render(); pickers.dest.render(); });
  const today = new Date();
  const days = route && route.weekdays ? route.weekdays.split(",") : null;
  routeForm.querySelectorAll('input[name="weekdays"]').forEach((c) => (c.checked = !days || days.includes(c.value)));
  if (route) {
    routeForm.adults.value = String(route.adults || 1);
    routeForm.children.value = String(route.children || 0);
    routeForm.cabin.value = route.cabin || "economy";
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
  (route ? routeForm.first_dep : pickers.origin.input).focus();
}

const pyWeekday = (d) => (d.getDay() + 6) % 7;      // Mon=0, like Python
const checkedDays = () =>
  [...routeForm.querySelectorAll('input[name="weekdays"]:checked')].map((c) => Number(c.value));

function travelersText(r) {
  const a = Number(r.adults || 1), c = Number(r.children || 0);
  let t = `${a} adult${a > 1 ? "s" : ""}`;
  if (c) t += `, ${c} child${c > 1 ? "ren" : ""}`;
  const cab = { "premium-economy": "premium economy", business: "business", first: "first class" }[r.cabin];
  return cab ? `${t}, ${cab}` : t;
}

function daysText(weekdays) {
  if (!weekdays) return "";
  const names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  return weekdays.split(",").map((d) => names[Number(d)]).join("/");
}

function updateEstimate() {
  const out = $("estimate");
  const f = routeForm.first_dep.value, l = routeForm.last_dep.value;
  const lens = routeForm.lengths.value.split(/[,\s]+/).filter(Boolean);
  if (!f || !l || !lens.length) { out.textContent = ""; return; }
  const want = new Set(checkedDays());
  let days = 0;
  for (let d = parseDate(f); d <= parseDate(l); d = addDays(d, 1)) if (!want.size || want.has(pyWeekday(d))) days++;
  if (days < 1) { out.textContent = "No dates in that window fall on the days you picked."; return; }
  const cells = days * lens.length;
  const pairs = Math.max(1, pickers.origin.codes.length) * Math.max(1, pickers.dest.codes.length);
  const searches = cells * pairs;
  const delay = Number(state.settings?.delay_seconds || 10);
  const mins = Math.max(1, Math.round((searches * (delay + 3)) / 60));
  out.textContent = pairs > 1
    ? `${cells} combinations × ${pairs} airport pairs = ${searches} searches, about ${mins} minutes per full refresh.`
    : `${cells} combinations to check, about ${mins} minutes per full refresh.`;
  $("targetLabel").textContent =
    Number(routeForm.adults.value) + Number(routeForm.children.value) > 1
      ? "Alert at or below, total for everyone ($)" : "Alert me at or below ($)";
}
["first_dep", "last_dep", "lengths", "adults", "children"].forEach((n) => routeForm[n].addEventListener("input", updateEstimate));
routeForm.querySelectorAll('input[name="weekdays"]').forEach((c) => c.addEventListener("change", updateEstimate));
routeDialog.addEventListener("cancel", (e) => {
  // Escape closes an open airport list first, not the whole dialog.
  if (Object.values(pickers).some((p) => !p.list.hidden)) {
    e.preventDefault();
    Object.values(pickers).forEach((p) => p.close());
  }
});

routeForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  // A code typed but not picked from the list still counts.
  Object.values(pickers).forEach((p) => p.input.value.trim() && p.commitTyped(false));
  const data = Object.fromEntries(new FormData(routeForm));
  data.alert_nonstop = routeForm.alert_nonstop.checked;
  data.weekdays = checkedDays();
  if (!data.weekdays.length) { $("routeError").textContent = "Pick at least one day to leave on."; return; }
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
  if (!confirm(`Delete ${slash(r.origin)} to ${slash(r.dest)} and all of its price history?`)) return;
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
  settingsForm.ntfy_topic.value = s.ntfy_topic || "";
  settingsForm.check_updates.checked = s.check_updates !== "0";
  $("updatesRow").hidden = !s.updates_supported;
  $("versionText").textContent = `Version ${s.version}`;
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
  data.check_updates = settingsForm.check_updates.checked;
  try {
    await api.save_settings(data);
    state.settings = await api.get_settings();
    settingsDialog.close();
    toast("Settings saved.");
  } catch (err) {
    $("settingsError").textContent = err.message;
  }
});

$("ntfySuggestBtn").addEventListener("click", () => {
  const bytes = crypto.getRandomValues(new Uint8Array(6));
  const tail = [...bytes].map((b) => "abcdefghjkmnpqrstuvwxyz23456789"[b % 31]).join("");
  settingsForm.ntfy_topic.value = `flights-${tail}`;
  settingsForm.ntfy_topic.focus();
});
$("ntfyTestBtn").addEventListener("click", async () => {
  const topic = settingsForm.ntfy_topic.value.trim();
  $("settingsError").textContent = "";
  if (!topic) { $("settingsError").textContent = "Enter a topic name first."; return; }
  try {
    await api.send_test_alert(topic);
    toast("Test alert sent. It should appear on your phone in a few seconds.");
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
$("updateBtn").addEventListener("click", (e) =>
  api.open_url(e.currentTarget.dataset.url).catch((err) => toast(err.message)));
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
      loadAirports();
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
