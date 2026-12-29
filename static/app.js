// Raxxla Hunter — frontend

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

// HTML-escape for anything interpolated into innerHTML markup. Every value that
// came from the journals, EDSM/Spansh/Canonn, or another commander (names, ship
// names, body/station/faction text) goes through this — those are not ours to
// trust. Covers attribute values too ("…" and '…'), so data-system="${esc(x)}"
// is safe, and dataset reads decode it back to the original string.
const ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ESC_MAP[c]); }

// Coalesce a burst of calls into one, `ms` after the last of them. Typing a
// nine-letter system name fired nine full filter-sort-rebuild passes over the
// table, eight of which were thrown away before a frame ever painted; only the
// last query is one anybody wanted to see. Kept short enough that a search
// still feels live.
function debounce(fn, ms = 150) {
  let t = null;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

// Plotly is ~3.5 MB and draws exactly two things: the Frontier coverage
// heatmap and the Routes map. It used to be a blocking <script> in <head>, so
// every tab — the front page included — waited on a CDN round-trip before the page
// could paint at all, and on a machine with no internet the app hung there for
// the whole connect timeout. Now nothing fetches it until you open one of
// those two views, and the rest of the app never pays for it.
let _plotlyPromise = null;
const PLOTLY_SRC = "https://cdn.plot.ly/plotly-2.35.2.min.js";
// The browser refuses the file if it isn't byte-for-byte this release. Change
// it together with the version above.
const PLOTLY_SRI = "sha384-cCVCZkAjYNxaYKbM8lsArLznDF/SvMFr1jcZrvOpSTCa0W40ZAdLzHCEulnUa5i7";
function ensurePlotly() {
  if (window.Plotly) return Promise.resolve(window.Plotly);
  if (_plotlyPromise) return _plotlyPromise;
  _plotlyPromise = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = PLOTLY_SRC;
    s.integrity = PLOTLY_SRI;
    s.crossOrigin = "anonymous";
    s.charset = "utf-8";
    s.onload = () => resolve(window.Plotly);
    s.onerror = () => {
      // Let a later attempt retry rather than caching the failure forever —
      // this is the one part of the app that genuinely needs the network, and
      // "no map" should not be permanent because a tab opened while offline.
      _plotlyPromise = null;
      reject(new Error("Plotly failed to load — the map needs an internet connection."));
    };
    document.head.appendChild(s);
  });
  return _plotlyPromise;
}

// Standard treatment for a map container whose library isn't there.
function plotlyFailed(selector, e) {
  const el = $(selector);
  if (el) {
    el.classList.remove("hidden");
    el.innerHTML = `<p class="muted" style="padding:1rem">${
      esc(e && e.message ? e.message : "Couldn't load the plotting library.")
    }</p>`;
  }
}

// Generic replacement for <select> filters with a small option set: a
// .pill-group container whose .pill children carry the value in data-value.
function pillGroupValue(id) {
  const el = $(id);
  return el ? (el.querySelector(".pill.on")?.dataset.value ?? "all") : "all";
}
function renderPillGroup(id, options, current) {
  const el = $(id);
  if (!el) return;
  el.innerHTML = options.map((o) =>
    `<button class="pill${o.value === current ? " on" : ""}" data-value="${esc(o.value)}"${o.title ? ` title="${esc(o.title)}"` : ""} type="button">${esc(o.label)}</button>`
  ).join("");
}
function wirePillGroup(id, onChange) {
  const el = $(id);
  if (!el) return;
  el.addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    el.querySelectorAll(".pill").forEach((p) => p.classList.remove("on"));
    btn.classList.add("on");
    onChange(btn.dataset.value);
  });
}

// Tri-state facet variant: each pill cycles off -> include -> exclude -> off
// independently (a facet filter, not a mode switch). Click once for "must
// have this", again for "must NOT have this", again to clear. Empty/no state
// conventionally means "no filter" on that value.
function multiPillGroupValues(id) {
  const el = $(id);
  if (!el) return { include: [], exclude: [] };
  return {
    include: $$(`${id} .pill.on`).map((p) => p.dataset.value),
    exclude: $$(`${id} .pill.off-not`).map((p) => p.dataset.value),
  };
}
function renderMultiPillGroup(id, options, state = {}) {
  const el = $(id);
  if (!el) return;
  const include = state.include || [];
  const exclude = state.exclude || [];
  el.innerHTML = options.map((o) => {
    const cls = include.includes(o.value) ? " on" : exclude.includes(o.value) ? " off-not" : "";
    return `<button class="pill${esc(cls)}" data-value="${esc(o.value)}"${o.title ? ` title="${esc(o.title)}"` : ""} type="button">${esc(o.label)}</button>`;
  }).join("");
}
function wireMultiPillGroup(id, onChange) {
  const el = $(id);
  if (!el) return;
  el.addEventListener("click", (e) => {
    const btn = e.target.closest(".pill");
    if (!btn) return;
    if (btn.classList.contains("on")) {
      btn.classList.remove("on");
      btn.classList.add("off-not");
    } else if (btn.classList.contains("off-not")) {
      btn.classList.remove("off-not");
    } else {
      btn.classList.add("on");
    }
    onChange(multiPillGroupValues(id));
  });
}

const state = {
  summary: null,
  jumps: null,
  systems: null,
  notes: null,
  lore: null,
};

async function api(path, options) {
  const r = await fetch(path, options);
  if (!r.ok) throw new Error(`${path} ${r.status}`);
  return r.json();
}

// ---------------------------------------------------------------------------
// Sortable lists
// ---------------------------------------------------------------------------
// One implementation shared by every list, replacing a growing pile of ad-hoc
// .sort() calls. Each list declares which keys make sense for its own data
// rather than being forced to offer all of them — "engine name" is meaningless
// for a candidate system, and "score" is meaningless for a hand-placed name.

// Your ship's current position, for distance-to-me sorting. Null before the
// first summary load, or if the journals have no position yet — callers must
// treat a null distance as "unknown" and sort it last, never as zero.
function youPos() {
  const y = state.summary && state.summary.you;
  return y && Array.isArray(y.star_pos) && y.star_pos.length === 3 ? y.star_pos : null;
}

function distTo(pos, from) {
  if (!from || !Array.isArray(pos) || pos.length !== 3) return null;
  return Math.hypot(pos[0] - from[0], pos[1] - from[1], pos[2] - from[2]);
}

// ---------------------------------------------------------------------------
// Distance reference frame
// ---------------------------------------------------------------------------
// Every list measures distance from your current position. Sol is not a
// travel-worthiness gauge — the one place it still applies is the Raxxla
// lore pages (lore.py), which are explicitly about "how far into the black",
// plus the galaxy-scale maps (Galaxy Map, Frontier) that are visualizing
// coverage across the whole galaxy rather than ranking "worth flying to".

// A row's distance from you. Null (unknown position, or the row has no
// star_pos) sorts last rather than as zero — see SORT_KEYS below.
function rowDistance(r) {
  return distTo(r.star_pos, youPos());
}
function frameLabel() {
  return "you";
}

// key -> {label, get(row), numeric, desc}
const SORT_KEYS = {
  name:     { label: "Name",            get: (r) => r.name || r.system || "", numeric: false },
  engine:   { label: "Engine name",     get: (r) => r.underlay || "",         numeric: false },
  found:    { label: "Found first",     get: (r) => (r.visited ? 1 : 0),      numeric: true, desc: true },
  distance: { label: "Distance",        get: (r) => rowDistance(r),           numeric: true },
  score:    { label: "Score",           get: (r) => r.score,                  numeric: true, desc: true },
  visits:   { label: "Visits",          get: (r) => r.visits,                 numeric: true, desc: true },
  threat:   { label: "Threat",          get: (r) => r.max_threat,             numeric: true, desc: true },
  // Catalogued POI table. `rating` is the community's own verdict and is the
  // whole point of the catalogue, so it sorts high-first; 3,520 of 4,146 POIs
  // carry no rating and sortRows puts unknowns last in BOTH directions, which
  // is what keeps an unrated beacon from leading a "best rated" sort.
  system:   { label: "System",          get: (r) => r.system || "",           numeric: false },
  kind:     { label: "Type",            get: (r) => r.kind_label || "",       numeric: false },
  rating:   { label: "Rating",          get: (r) => r.stars,                  numeric: true, desc: true },
  what:     { label: "Description",     get: (r) => r.detail || r.label || "", numeric: false },
  updated:  { label: "Most recently noted", get: (r) => r.updated_at || "", numeric: false, desc: true },
};

function sortRows(rows, key) {
  const spec = SORT_KEYS[key];
  if (!spec) return rows;
  const dir = spec.desc ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = spec.get(a), y = spec.get(b);
    // Unknown sorts last in BOTH directions — a missing distance is not zero,
    // and a system with no score should never lead the list.
    const xn = x === null || x === undefined || x === "";
    const yn = y === null || y === undefined || y === "";
    if (xn && yn) return 0;
    if (xn) return 1;
    if (yn) return -1;
    if (!spec.numeric) return String(x).localeCompare(String(y)) * dir;
    return (x - y) * dir;
  });
}

// Click-to-sort column headers — the pattern the POI table proved out (the author:
// "drop-down selector filtering is not doing it for me… this is a giant list
// of unorganized chaos"), generalized so any div-based list (Sweep, Radius
// Scan, Candidates — none of them a literal <table>) can use it too, in place
// of a per-list dropdown. `cols` is [{key, label}]; clicking a column just
// picks it as the current sort key — each key already has one fixed direction
// (see SORT_KEYS.desc, or a view's own comparator), so there's no separate
// ascending/descending toggle to get out of sync with anything else.
function sortHeaderHtml(cols, sortKey) {
  return cols.map((c) =>
    `<span data-sortkey="${esc(c.key)}" class="sort-head-col${sortKey === c.key ? " on" : ""}">${esc(c.label)}${
      sortKey === c.key ? " ▾" : ""}</span>`).join("");
}
function wireSortHeader(containerSel, onPick) {
  $$(`${containerSel} [data-sortkey]`).forEach((el) =>
    el.addEventListener("click", () => onPick(el.dataset.sortkey)));
}

// Show the distance you actually sorted on. Sorting by "distance · you" while
// still printing distance-from-Sol makes the order look arbitrary — the numbers
// visibly don't ascend. The Biology tab already did this correctly.
function distLabel(row) {
  const d = rowDistance(row);
  if (d === null || d === undefined) return "";
  return `${Math.round(d).toLocaleString()} LY from ${frameLabel()}`;
}

// Remembers the choice per list across reloads, like the sweep filters do.
function sortPref(listId, fallback) {
  return store.get(`sort_${listId}`) || fallback;
}
function setSortPref(listId, key) {
  store.set(`sort_${listId}`, key);
}

function fmt(n, digits = 2) {
  if (n == null) return "—";
  return Number(n).toFixed(digits);
}

function tsShort(s) {
  if (!s) return "";
  return s.replace("T", " ").replace("Z", "").slice(0, 16);
}

function tag(text, kind = "") {
  const span = document.createElement("span");
  span.className = `tag ${kind}`;
  span.textContent = text;
  return span;
}

let activeTab = "lighthouse";

// --- tabs ---
function switchTab(target) {
  // Wings is a view inside Operations now; old links and saved tabs land there.
  if (target === "wings") { operationsState.mode = "wings"; target = "operations"; }
  const btn = $(`.tab[data-tab="${target}"]`);
  if (!btn) return;
  $$(".tab").forEach((b) => b.classList.toggle("active", b === btn));
  // Lists now run full length in the one page scroller, so a new tab has to
  // start at its top, not wherever the last tab was left.
  if (target !== activeTab) $("main").scrollTop = 0;
  activeTab = target;
  store.set("active_tab", target);
  $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${target}`));
  if (target === "map") drawMap();
  if (target === "boxel3d") activateBoxel3dTab();
  if (target === "frontier") loadFrontier();
  if (target === "mining") activateMiningTab();
  if (target === "combat") activateCombatTab();
  if (target === "crime") activateCrimeTab();
  if (target === "cg") loadCommunityGoals();
  if (target === "colonisation") activateColonisationTab();
  if (target === "loadouts") activateLoadoutsTab();
  if (target === "trading") activateTradingTab();
  if (target === "carrier") loadCarrier();
  if (target === "missions") activateMissionsTab();
  if (target === "operations") activateOperationsTab();
  if (target === "raxxla") activateRaxxlaTab();
  if (target === "superlatives") loadSuperlatives();
  if (target === "stellar") loadStellar();
  if (target === "nonhuman") activateNonhumanTab();
  if (target === "codex") activateCodexTab();
  if (target === "poi") activatePoiTab();
  if (target === "canon") loadCanon();
  if (target === "collection") loadDashboard();
  if (target === "profile") loadProfile();
  if (target === "fleet") loadFleet();
  if (target === "biolog") loadBioLog();
  if (target === "sweep") activateSweepTab();
  if (target === "routes") activateRoutesTab();
  if (target === "jumplog") activateJumpLogTab();
  if (target === "system") activateSystemTab();
  if (target === "settings") loadCacheStatus();
  if (target === "notes") loadNotes();
  if (target === "contacts") loadContacts();
  if (target === "lighthouse") loadLighthouse();
}

function initTabs() {
  $("#poi-credits").addEventListener("click", () => switchTab("credits"));
  $$(".tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
}

// A side rail (.cr-rail) pins beside its list only while it fits in the page
// viewport. A taller rail stays in the normal flow and scrolls with the page,
// so nothing on the page ever needs a scrollbar of its own.
function initRailFit() {
  const main = $("main");
  const fit = () => {
    const room = main.clientHeight;
    $$(".cr-rail").forEach((r) => {
      if (!r.offsetParent) return;   // its tab is hidden; checked when shown
      r.classList.toggle("cr-fits", r.scrollHeight <= room);
    });
  };
  const ro = new ResizeObserver(fit);
  ro.observe(main);
  $$(".cr-rail").forEach((r) => ro.observe(r));
}

// Sidebar: whole-nav collapse (hidden + a reopen tab pinned to the edge) and
// per-group accordion collapse, both persisted the same way every other UI
// preference is (see `store`).
function initSidebar() {
  const collapseBtn = $("#sidebar-toggle");
  const reopenBtn = $("#sidebar-reopen");
  const sidebar = $("#sidebar");
  const setCollapsed = (on) => {
    sidebar.classList.toggle("collapsed", on);
    document.body.classList.toggle("sidebar-collapsed", on);
    store.set("sidebar_collapsed", on ? "1" : "");
  };
  collapseBtn.addEventListener("click", () => setCollapsed(true));
  reopenBtn.addEventListener("click", () => setCollapsed(false));
  setCollapsed(store.get("sidebar_collapsed", "") === "1");

  $$(".nav-group-head").forEach((head) => {
    const group = head.closest(".nav-group");
    const key = head.dataset.group;
    const collapsed = store.get(`nav_group_${key}`, "") === "1";
    group.classList.toggle("collapsed", collapsed);
    head.addEventListener("click", () => {
      const on = !group.classList.contains("collapsed");
      group.classList.toggle("collapsed", on);
      store.set(`nav_group_${key}`, on ? "1" : "");
    });
  });
}

// Avatar shows a bare initial — the popout (and the Profile page) carry the
// actual name, so this stays legible collapsed or expanded.
// Commander names come from the journal exactly as typed in-game (often all
// lowercase) — capitalized here for display only, never touching the
// underlying data other lookups (first-discovery joins etc.) rely on.
function capName(name) {
  if (!name) return name;
  return name.charAt(0).toUpperCase() + name.slice(1);
}

function updateAvatar(commander) {
  const initial = (commander || "?").trim().charAt(0).toUpperCase() || "?";
  const el = $("#avatar-initial");
  if (el) el.textContent = initial;
  const btn = $("#profile-avatar");
  if (btn) btn.title = commander ? `CMDR ${capName(commander)} — open the Commander page` : "Commander page";
  const label = $("#avatar-label");
  if (label) label.textContent = commander ? `CMDR ${capName(commander)}` : "Commander";
}

// The header identity bar: commander, ship, system, carrier, liquid credits.
// Everything comes from /api/summary, which is local and cheap, and every
// place that fetches it goes through applySummary(), so the bar is as fresh as
// whatever tab you are on.
function renderIdentityBar(sm) {
  const bar = $("#idbar");
  if (!bar || !sm) return;
  const item = (key, label, value, sub, title) =>
    `<div class="idb-item idb-${key}"${title ? ` title="${esc(title)}"` : ""}>
      <span class="idb-k">${esc(label)}</span>
      <span class="idb-v">${value}${sub ? ` <span class="idb-sub">${sub}</span>` : ""}</span>
    </div>`;
  const ship = sm.ship;
  const car = sm.carrier;
  const here = sm.you && sm.you.star_pos;
  const carDist = car && car.star_pos && here ? distTo(car.star_pos, here) : null;
  const carWhere = !car ? "" : carDist == null ? ""
    : car.system && sm.current_system && car.system === sm.current_system ? "here"
    : `${Math.round(carDist).toLocaleString()} ly`;
  bar.innerHTML = [
    item("cmdr", "CMDR",
      `<button type="button" class="idb-link" data-goto="profile">${esc(capName(sm.commander) || "—")}</button>`,
      "", "Open the Commander page"),
    item("ship", "Ship",
      ship ? `<button type="button" class="idb-link" data-goto="fleet">${esc(ship.name || ship.type_name || "—")}</button>` : `<span class="muted">—</span>`,
      ship && ship.name ? esc(ship.type_name || "") : "",
      ship ? shipSummaryLine(ship) : "No Loadout event seen yet — dock or load in to pick one up"),
    item("sys", "System",
      sm.current_system
        ? `<span class="system" data-system="${esc(sm.current_system)}">${esc(sm.current_system)}</span>`
        : `<span class="warn-text">unknown</span>`,
      "", sm.current_system ? "" : "No current position in the journals yet"),
    item("carrier", "Carrier",
      car ? (car.system ? `<span class="system" data-system="${esc(car.system)}">${esc(car.system)}</span>` : "—") : `<span class="muted">none</span>`,
      carWhere ? esc(carWhere) : "",
      car ? `${car.name || ""}${car.callsign ? ` (${car.callsign})` : ""}` : "No fleet carrier in your journals"),
    item("cr", "Liquid",
      sm.credits_liquid_total != null ? `${esc(abbrevNum(sm.credits_liquid_total))} <span class="idb-sub">Cr</span>` : "—",
      "", "Wallet + carrier bank, as of the last balance the journals reported"),
  ].join("");
  bar.querySelectorAll(".idb-link").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.goto)));
  wireSystemClicks(bar);
}

function applySummary(sm) {
  if (!sm) return;
  updateAvatar(sm.commander);
  renderIdentityBar(sm);
}

// Probes /avatar.png once at load — an optional per-install file (see
// app.py's /avatar.png route) — and swaps in the real image wherever the
// initial-letter placeholder was, or leaves the placeholder alone if it 404s.
function initAvatarImage() {
  const imgs = [$("#avatar-img")].filter(Boolean);
  if (!imgs.length) return;
  const probe = new Image();
  probe.onload = () => {
    imgs.forEach((img) => { img.src = "/avatar.png"; img.classList.remove("hidden"); });
    $("#avatar-initial")?.classList.add("hidden");
  };
  probe.src = "/avatar.png";
}

// The sidebar footer's avatar opens the Commander page. It used to open a
// pop-out repeating name/credits/location/ship/carrier; the header identity
// bar shows those on every tab now.
function initProfilePopout() {
  const footer = $(".sidebar-footer");
  if (footer) footer.addEventListener("click", () => switchTab("profile"));
}

async function refreshActiveTab() {
  state.jumps = state.systems = state.biology = state.lore = state.galaxy = state.systemIndex = null;
  state.biolog = state.nonhuman = state.codex = null;
  // Refresh the summary FIRST so current_system is fresh for "you are here"
  // highlights before Sweep/Routes/System re-render.
  if (activeTab !== "collection") {
    try {
      state.summary = await api("/api/summary");
      applySummary(state.summary);
    } catch {}
  }
  if (activeTab === "collection") await loadDashboard();
  else if (activeTab === "lighthouse") await refreshLighthouseLive();
  else if (activeTab === "profile") await loadProfile();
  else if (activeTab === "fleet") await loadFleet();
  else if (activeTab === "nonhuman") await loadNonhuman();
  else if (activeTab === "poi") {
    poiState.data = null; poiState.xeno = null;
    poiState.mode === "known" ? await loadCanonnXeno() : await loadPoi();
  }
  else if (activeTab === "codex") await loadCodex();
  else if (activeTab === "biolog") await loadBioLog();
  else if (activeTab === "map") await drawMap();
  else if (activeTab === "boxel3d") await refreshBoxel3dLive();
  else if (activeTab === "frontier") { state.codex = null; await loadFrontier(); }
  else if (activeTab === "mining") {
    miningState.log = null; miningState.hotspots = null; miningState.sessions = {}; miningState.bodies = null;
    if (miningState.mode === "systems") await loadMiningSystems();
    if (miningState.mode === "bodies") await loadMiningBodies();
    if (miningState.mode === "deposits") await loadMiningDeposits();
    if (miningState.mode === "sessions") await loadMiningSessions();
    if (miningState.mode === "hotspots") await loadMiningHotspots();
  }
  else if (activeTab === "combat") {
    combatState.data = null; combatState.contacts = null; czState.data = null;
    await loadCombat();
    if (combatState.mode === "contacts") await loadCombatContacts();
    if (combatState.mode === "cz") await loadConflictZones();
  }
  else if (activeTab === "crime") { crimeState.data = null; await loadCrime(); }
  else if (activeTab === "contacts") { contactsState.list = null; contactsState.detail = null; await loadContacts(); }
  else if (activeTab === "cg") await loadCommunityGoals();
  else if (activeTab === "colonisation") {
    colState.data = null; await loadColonisation();
    if (colState.mode === "candidates") { colState.cand = null; await loadColCandidates(); }
    if (colState.mode === "planner" && colState.plan) {
      try { colState.plan = await api(`/api/colonisation/plan/${encodeURIComponent(colState.plan.plan.system)}`); renderColPlanner(); } catch { /* keep last */ }
    }
  }
  else if (activeTab === "loadouts") {
    loadoutsState.state = null; loadoutsState.log = null;
    if (loadoutsState.mode === "log") await loadLoadoutsLog();
    else await loadLoadoutsState();
  }
  else if (activeTab === "trading") {
    tradingState.data = null; tradingState.routes = null;
    tradingState.ores = null; tradingState.oresAll = null;
    await loadTrading();
    if (tradingState.mode === "ores") await loadTradingOres();
    if (tradingState.mode === "routes") await loadTradingRoutes();
  }
  // Carrier is pure journal + your own baseline, so a live refresh is free —
  // it picks up hops made while you were off flying something else.
  else if (activeTab === "carrier") { carrierState.data = null; await loadCarrier(); }
  else if (activeTab === "missions") { missionsState.data = null; await loadMissions(); }
  else if (activeTab === "operations") {
    if (operationsState.mode === "wings") { wingsState.data = null; await loadWings(); }
    else { operationsState.data = null; await loadOperations(); }
  }
  // Sweep & Routes re-cross-reference your journal against already-cached
  // EDSM/Spansh data — live progress as you fly, with zero new network calls.
  else if (activeTab === "sweep") await refreshSweepLive();
  else if (activeTab === "routes") await refreshRoutesLive();
  else if (activeTab === "jumplog") await loadJumpLog();
  else if (activeTab === "system") await refreshSystemLive();
  else if (activeTab === "canon") { canonState.data = null; await loadCanon(); }
  // Pure journal census — a star you scan while the tab is open should appear
  // in its class card and its region row without a manual reload.
  else if (activeTab === "stellar") { stellarState.data = null; await loadStellar(); }
  else if (activeTab === "raxxla") await refreshRaxxla();
}

// --- live status (SSE) ---
let eventSource = null;
let liveBumpTimer = null;

function setLiveStatus(cls, label) {
  const el = $("#live-status");
  el.classList.remove("live", "error");
  if (cls) el.classList.add(cls);
  el.querySelector(".live-label").textContent = label;
}

function bumpLiveIndicator() {
  const el = $("#live-status");
  el.classList.add("bump");
  clearTimeout(liveBumpTimer);
  liveBumpTimer = setTimeout(() => el.classList.remove("bump"), 700);
}

// The parse version whose data is currently on screen. The stream always
// announces its current version to a newly-opened connection, so a raw
// "change" is not proof anything changed: on boot it arrives alongside the
// fetches the page is already making for that very version, and it used to
// double every request on every page load. Comparing versions keeps the part
// that matters — a reconnect that finds the journals moved on while we were
// disconnected still refreshes, because the version really is different.
let liveVersion = null;

function connectLive() {
  if (eventSource) eventSource.close();
  setLiveStatus("", "connecting…");
  eventSource = new EventSource("/api/events");
  eventSource.addEventListener("hello", () => setLiveStatus("live", "live"));
  eventSource.addEventListener("change", (e) => {
    if (folderState.info && !folderState.info.files) loadFolder();
    setLiveStatus("live", `live · v${e.data}`);
    const seen = liveVersion;
    liveVersion = e.data;
    // First version of the session: the boot fetches are already loading it.
    if (seen === null) return;
    if (e.data === seen) return;   // reconnected, nothing moved while we were away
    bumpLiveIndicator();
    refreshActiveTab();
    checkContactAlerts();
  });
  eventSource.onerror = () => {
    setLiveStatus("error", "disconnected");
    // EventSource will auto-reconnect; just wait.
  };
  eventSource.onopen = () => setLiveStatus("live", "live");
}

// --- overview ---
// --- dashboard (collection ledger) ---
// Replaces the old Overview. The organising idea: the to-do list IS the gap in
// the collection, so found and unfound live in one place and cannot drift.
$("#dash-jumps-full").addEventListener("click", () => switchTab("jumplog"));
async function loadDashboard() {
  const s = (state.summary = await api("/api/summary"));
  applySummary(s);

  const d = await api("/api/dashboard");
  const o = d.origin;

  // --- status strip: what's unbanked. Where you and your carrier are lives
  // in the header identity bar now, on every tab. ---
  const firsts = d.cards.find((c) => c.key === "firsts") || { detail: {} };
  const bio = d.cards.find((c) => c.key === "biology") || { detail: {} };
  const statBox = (label, value, sub) =>
    `<div class="ds-box"><div class="ds-label">${esc(label)}</div>
       <div class="ds-value">${value}</div>${sub ? `<div class="ds-sub">${sub}</div>` : ""}</div>`;
  $("#dash-status").innerHTML =
    statBox("Exploration carrying", crShort(firsts.detail.unsold_value || 0),
            `${(firsts.detail.unsold_first_scan_bodies || 0).toLocaleString()} first-scan · ${(firsts.detail.unsold_first_mapped_bodies || 0).toLocaleString()} first-mapped unsold`) +
    statBox("Bio carrying", crShort(bio.detail.unsold_value || 0),
            `${esc(crShort(bio.detail.unclaimed_value || 0))} Cr left unanalysed`);

  $("#dash-cards").innerHTML = d.cards.map((c) => {
    // Three cases, and conflating them would misrepresent your progress:
    //   complete  — the set is finite and fully known; a percentage is real
    //   reported  — a community floor. Years of finds were never submitted and
    //               that data sits with Frontier alone, so a percentage of it
    //               would overstate how much is actually out there
    //   none      — no denominator at all
    const bar = c.denominator === "complete"
      ? `<div class="dash-bar"><span style="width:${Math.min(100, c.pct)}%"></span></div>`
      : "";
    const of = c.denominator === "complete"
      ? `<span class="dash-of">of ${c.total.toLocaleString()}</span>`
      : c.denominator === "reported"
        ? `<span class="dash-of" title="${c.note || ""}">of ${c.total.toLocaleString()} <em>reported</em></span>`
        : `<span class="dash-of muted" title="${c.note || ""}">no published total</span>`;
    const nm = c.nearest_missing;
    const next = nm
      ? `<div class="dash-next">next: <span class="system" data-system="${esc(nm.system)}">${esc(nm.name)}</span>
           <span class="muted">${nm.approx ? "≈" : ""}${nm.distance.toLocaleString()} ly ${esc(nm.basis)}</span></div>`
      : "";
    // An empty array is truthy in JS, so [] would render as a bare label with
    // nothing after it ("still to find" — still to find what?). Drop those, and
    // join real lists readably rather than letting Array.toString use commas.
    const detailVal = (v) =>
      Array.isArray(v) ? v.join(" · ") : typeof v === "number" ? v.toLocaleString() : v;
    const detail = Object.entries(c.detail || {})
      .filter(([, v]) => (Array.isArray(v) ? v.length : v))
      .map(([k, v]) => `<span class="ps">${esc(k.replace(/_/g, " "))} ${esc(detailVal(v))}</span>`)
      .join(" ");
    return `<div class="dash-card" data-key="${esc(c.key)}" data-label="${esc(c.label)}" title="${c.note || ""}">
      <div class="dash-head"><span class="dash-label">${esc(c.label)}</span>${c.pct !== null ? `<span class="dash-pct">${esc(c.pct)}%</span>` : ""}</div>
      <div class="dash-nums"><span class="dash-have">${c.have.toLocaleString()}</span> ${of}</div>
      ${bar}${next}
      ${detail ? `<div class="dash-detail">${detail}</div>` : ""}
    </div>`;
  }).join("");

  $$("#dash-cards .dash-card").forEach((el) =>
    el.addEventListener("click", (ev) => {
      if (ev.target.closest(".system")) return;   // let the modal open instead
      openDashDetail(el.dataset.key, el.dataset.label);
    }));

  // --- nearest unfound across every category, one list ---
  const nexts = d.cards
    .filter((c) => c.nearest_missing)
    .map((c) => ({ label: c.label, key: c.key, ...c.nearest_missing }))
    .sort((a, b) => a.distance - b.distance);
  $("#dash-next").innerHTML = nexts.length
    ? nexts.map((n) => `<div class="dn-row" data-key="${esc(n.key)}">
        <span class="dn-cat muted">${esc(n.label)}</span>
        <span class="system" data-system="${esc(String(n.system))}">${esc(n.name)}</span>
        <span class="dn-dist muted">${n.approx ? "≈" : ""}${n.distance.toLocaleString()} ly <span class="dn-basis">${esc(n.basis)}</span></span>
      </div>`).join("")
    : `<p class="muted">Nothing catalogued is unfound — or nothing has a position yet.</p>`;
  $$("#dash-next .dn-row").forEach((el) => el.addEventListener("click", (ev) => {
    if (ev.target.closest(".system")) return;
    const card = d.cards.find((c) => c.key === el.dataset.key);
    openDashDetail(el.dataset.key, card ? card.label : el.dataset.key);
  }));

  // --- what's in the system you're standing in ---
  const hereRec = o.is_current ? await api(`/api/system/${encodeURIComponent(o.name)}`).catch(() => null) : null;
  $("#dash-here").innerHTML = hereRec
    ? `<div class="dh-grid">
         <span class="muted">Visits</span><span>${esc(hereRec.visits ?? "—")}</span>
         <span class="muted">FSS</span><span>${hereRec.fully_fss ? "fully scanned" : (hereRec.honked ? "honked" : "untouched")}</span>
         <span class="muted">Bodies</span><span>${(hereRec.scanned_bodies || []).length} scanned${hereRec.body_count ? ` / ${esc(hereRec.body_count)}` : ""}</span>
         <span class="muted">Biology</span><span>${esc(hereRec.bio_analysed ?? 0)} / ${esc(hereRec.bio_total ?? 0)} analysed</span>
         <span class="muted">First discovery</span><span>${hereRec.first_discovery === true ? "yours" : hereRec.first_discovery === false ? "someone else's" : "unknown"}</span>
         <span class="muted">POIs</span><span>${(hereRec.canonn_sites || []).length || "none catalogued"}</span>
       </div>`
    : `<p class="muted">No current system in the journals yet.</p>`;

  state.jumps = await api("/api/jumps");
  await ensureSystemIndexLoaded();
  const recent = state.jumps.slice(-5).reverse();
  $("#recent-jumps").innerHTML = recent.length
    ? `<table class="data-table"><thead><tr>
        <th>Time</th><th>System</th><th class="num">Distance</th><th class="num">Unclaimed</th><th class="num">Jump</th><th>Status</th>
      </tr></thead><tbody>${recent.map((j) => jumpRowHtml(j, 1)).join("")}</tbody></table>`
    : `<p class="muted" style="padding:0.6rem">No jumps recorded yet.</p>`;
  wireSystemClicks();
}

// --- jump log: the full chronological history behind the Collection tab's Recent Jumps ---
// One master per-system model (state.systemIndex, /api/system-index) filtered
// four ways at once — this is what used to be three separate tabs (Jump Log,
// Anomalies' "My anomalies" mode, Leftovers) before the author pointed out they were
// all just different narrow views of the same underlying facts.
// Feature facets — the literal "click AW, see every ammonia world" ask.
// Split into the three questions "AW"/"NS"/"BIO" etc. actually answer (what
// KIND of star, what KIND of body, what's been FOUND there), each its own
// small pill-group instead of one 14-wide undifferentiated row. Derived from
// FEATURE_CHIP/FEATURE_LEGEND_TEXT (both defined further down the file) so
// the vocabulary and its hover text can never drift from what the row chips
// actually render — computed lazily, not as a top-level const, since those
// aren't defined yet at this point in load order.
const JUMPLOG_STAR_FEATURES = ["neutron", "blackhole", "whitedwarf"];
const JUMPLOG_BODY_FEATURES = ["elw", "water", "ammonia", "terraform"];
const JUMPLOG_FOUND_FEATURES = ["bio", "geo", "g4", "harvest", "thargoid", "guardian", "phenomena"];
function jumplogFeatureOpts(keys) {
  return keys.map((f) => ({ value: `feat:${f}`, label: FEATURE_CHIP[f][0], title: FEATURE_LEGEND_TEXT[f] }));
}
// "No community record" was dropped — First discovery already covers that
// case clearly enough on its own.
const JUMPLOG_MISC_OPTS = [
  { value: "notable", label: "✦ Notable" },
  { value: "codex", label: "Codex entry" },
  { value: "firstdisc", label: "First discovery" },
];
// Folded in from the old Anomalies tab's "My anomalies" mode — same 9
// categories, same system_channels.py taxonomy, now a facet instead of a
// separate page. Also lazy — ANOMALY_CATEGORY_CHIP is defined further down.
function jumplogAnomalyOpts() {
  return Object.keys(ANOMALY_CATEGORY_CHIP).map((cat) => ({
    value: `anom:${cat}`, label: ANOMALY_CATEGORY_CHIP[cat],
  }));
}
// Folded in from the old Leftovers tab. "Unhonked" is a granularity change
// from Leftovers' old one-row-per-event view to a per-system boolean here,
// matching Jump Log's one-row-per-system model. "Unresolved USS" was dropped
// — any populated system has USS signals popping constantly, so the facet
// was mostly just "every inhabited system," not a useful filter.
const JUMPLOG_LEFTOVER_OPTS = [
  { value: "unclaimed", label: "Has unclaimed bonus" },
  { value: "unhonked", label: "Unhonked" },
  { value: "partial_fss", label: "Partial FSS" },
  { value: "pre_log_survey", label: "Pre-log survey gap" },
];
function jumpMatchesFilter(rec, key) {
  if (!rec) return false;
  if (key.startsWith("feat:")) return (rec.features || []).includes(key.slice(5));
  if (key.startsWith("anom:")) return (rec.anomaly_categories || []).includes(key.slice(5));
  switch (key) {
    case "notable": return !!rec.notable_score;
    case "codex": return !!rec.codex_count;
    case "firstdisc": return !!rec.first_discovery;
    case "unclaimed": return (rec.unmapped_bodies || 0) > 0;
    // Mirrors parser.unhonked_anomalies: never honked, and not a station
    // system (honking one earns no first-discovery credit either way).
    case "unhonked": return !rec.honked && (rec.population || 0) === 0;
    case "partial_fss": return rec.status === "partial_fss";
    case "pre_log_survey": return !!rec.pre_log_survey;
    default: return false;
  }
}
const JUMPLOG_FILTER_GROUPS = ["#jumplog-filter-star", "#jumplog-filter-body", "#jumplog-filter-found", "#jumplog-filter-misc", "#jumplog-filter-anomaly", "#jumplog-filter-leftover"];
const JUMPLOG_MATCH_OPTS = [
  { value: "all", label: "Match ALL" },
  { value: "any", label: "Match ANY" },
];
// Click a pill once to require it, again to exclude it, again to clear.
// Excluded values always narrow (a jump is dropped if it has ANY excluded
// chip) — required values combine per the Match ALL/ANY toggle, since "must
// have every one of these" and "must have at least one of these" are both
// real questions (e.g. ALL for "Ammonia world" + "Guardian" cross-referencing,
// ANY for "show me anything notable, water OR ammonia OR terraformable").
function activeJumplogFilters() {
  const include = [], exclude = [];
  JUMPLOG_FILTER_GROUPS.forEach((id) => {
    const v = multiPillGroupValues(id);
    include.push(...v.include);
    exclude.push(...v.exclude);
  });
  return { include, exclude };
}
// Composite ranking, not a literal Cr total: unseen biology can't be honestly
// priced without a scan (species value is unknown until then), so it's
// weighted far above the Cr figure rather than added to it — same heuristic
// Leftovers used for its "unseen biology" sort before folding into this
// filter. The displayed Unclaimed column stays the real, honest Cr amount;
// only the SORT order blends the two "what's left here" questions together.
function jumplogUnclaimedScore(rec) {
  if (!rec) return 0;
  return (rec.bio_signals || 0) * 1e7 + (rec.unmapped_value || 0);
}
const JUMPLOG_SORT_COLS = [
  { key: "date", label: "Time" },
  { key: "system", label: "System" },
  { key: "distance", label: "Distance", num: true },
  { key: "unclaimed", label: "Unclaimed", num: true },
];
const jumplogState = { wired: false, sort: { key: "date", dir: "desc" } };
function jumplogSortValue(key, j, rec) {
  if (key === "date") return j.timestamp;
  if (key === "system") return j.system;
  if (key === "distance") return rowDistance(rec || j);
  if (key === "unclaimed") return jumplogUnclaimedScore(rec);
  return null;
}
function jumplogSortHeadHtml() {
  const { key, dir } = jumplogState.sort;
  return JUMPLOG_SORT_COLS.map((c) => {
    const on = c.key === key;
    const arrow = on ? (dir === "asc" ? " ▴" : " ▾") : "";
    return `<th data-jlsort="${esc(c.key)}" class="${c.num ? "num " : ""}${on ? "on" : ""}">${esc(c.label)}${esc(arrow)}</th>`;
  }).join("");
}
async function loadJumpLog() {
  if (!state.jumps) { try { state.jumps = await api("/api/jumps"); } catch { state.jumps = []; } }
  await ensureSystemIndexLoaded();
  if (!$("#jumplog-match-mode").children.length) renderPillGroup("#jumplog-match-mode", JUMPLOG_MATCH_OPTS, "all");
  if (!$("#jumplog-filter-star").children.length) renderMultiPillGroup("#jumplog-filter-star", jumplogFeatureOpts(JUMPLOG_STAR_FEATURES), {});
  if (!$("#jumplog-filter-body").children.length) renderMultiPillGroup("#jumplog-filter-body", jumplogFeatureOpts(JUMPLOG_BODY_FEATURES), {});
  if (!$("#jumplog-filter-found").children.length) renderMultiPillGroup("#jumplog-filter-found", jumplogFeatureOpts(JUMPLOG_FOUND_FEATURES), {});
  if (!$("#jumplog-filter-misc").children.length) renderMultiPillGroup("#jumplog-filter-misc", JUMPLOG_MISC_OPTS, {});
  if (!$("#jumplog-filter-anomaly").children.length) renderMultiPillGroup("#jumplog-filter-anomaly", jumplogAnomalyOpts(), {});
  if (!$("#jumplog-filter-leftover").children.length) renderMultiPillGroup("#jumplog-filter-leftover", JUMPLOG_LEFTOVER_OPTS, {});

  const dedupe = $("#jumplog-dedupe").checked;
  const matchMode = pillGroupValue("#jumplog-match-mode");
  const { include, exclude } = activeJumplogFilters();
  const idx = systemIndexByName();
  let rows = state.jumps;

  if (include.length || exclude.length) {
    rows = rows.filter((j) => {
      const rec = idx?.get(j.system);
      if (exclude.some((key) => jumpMatchesFilter(rec, key))) return false;
      if (!include.length) return true;
      return matchMode === "any"
        ? include.some((key) => jumpMatchesFilter(rec, key))
        : include.every((key) => jumpMatchesFilter(rec, key));
    });
  }

  const { key: sortKey, dir } = jumplogState.sort;
  const mul = dir === "asc" ? 1 : -1;
  rows = [...rows].sort((a, b) => {
    const av = jumplogSortValue(sortKey, a, idx?.get(a.system));
    const bv = jumplogSortValue(sortKey, b, idx?.get(b.system));
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === "string") return av.localeCompare(bv) * mul;
    return (av - bv) * mul;
  });

  const countsBySystem = new Map();
  rows.forEach((j) => countsBySystem.set(j.system, (countsBySystem.get(j.system) || 0) + 1));

  let shown = rows;
  if (dedupe) {
    const seen = new Set();
    shown = rows.filter((j) => {
      if (seen.has(j.system)) return false;
      seen.add(j.system);
      return true;
    });
  }

  const uniqueSystems = countsBySystem.size;
  $("#jumplog-count").textContent =
    `${shown.length.toLocaleString()} of ${rows.length.toLocaleString()} jumps shown · ${uniqueSystems.toLocaleString()} unique systems`;

  const CAP = 2000;
  $("#jumplog-table").innerHTML = shown.length
    ? `<table class="data-table"><thead><tr>
        ${jumplogSortHeadHtml()}<th class="num">Jump</th><th>Status</th>
      </tr></thead><tbody>${shown.slice(0, CAP).map((j) =>
        jumpRowHtml(j, dedupe ? countsBySystem.get(j.system) : 1)).join("")}</tbody></table>` +
      (shown.length > CAP ? `<p class="muted" style="padding:0.5rem">Showing the first ${CAP.toLocaleString()} — narrow with "Hide duplicate systems" or click a column to re-sort.</p>` : "")
    : `<p class="muted" style="padding:0.6rem">No jumps match this filter.</p>`;
  $$("#jumplog-table th[data-jlsort]").forEach((th) => th.addEventListener("click", () => {
    const key = th.dataset.jlsort;
    if (jumplogState.sort.key === key) jumplogState.sort.dir = jumplogState.sort.dir === "asc" ? "desc" : "asc";
    else jumplogState.sort = { key, dir: key === "system" ? "asc" : "desc" };
    loadJumpLog();
  }));
  wireSystemClicks();
}
function activateJumpLogTab() {
  if (!jumplogState.wired) {
    jumplogState.wired = true;
    wirePillGroup("#jumplog-match-mode", () => loadJumpLog());
    $("#jumplog-dedupe").addEventListener("change", () => loadJumpLog());
    JUMPLOG_FILTER_GROUPS.forEach((id) => wireMultiPillGroup(id, () => loadJumpLog()));
  }
  loadJumpLog();
}

// Expand a ledger card into its actual rows. Several categories (green gas
// giants, first discoveries) exist nowhere else in the app, so navigating to
// "the nearest plausible tab" showed data the card never promised.
const dashDetail = { key: null, rows: [], sort: "distance", have: "all" };

async function openDashDetail(key, label) {
  const panel = $("#dash-detail");
  if (dashDetail.key === key) {         // second click closes it
    dashDetail.key = null;
    panel.innerHTML = "";
    panel.classList.add("hidden");
    return;
  }
  dashDetail.key = key;
  panel.classList.remove("hidden");
  panel.innerHTML = `<p class="muted">Loading ${esc(label)}…</p>`;
  try {
    const d = await api(`/api/dashboard/${key}`);
    if (dashDetail.key !== key) return;   // a later click already moved on
    dashDetail.rows = d.rows;
    dashDetail.matrix = d.matrix || null;
    dashDetail.brief = d.brief || null;
    dashDetail.frontier = d.frontier || null;
    dashDetail.blindSpot = d.blind_spot || null;
    dashDetail.predicted = d.predicted || null;
    dashDetail.distMeans = d.dist_means || null;
    dashDetail.label = label;
    renderDashDetail();
  } catch {
    if (dashDetail.key !== key) return;
    panel.innerHTML = `<p class="muted">Couldn't load ${esc(label)}.</p>`;
  }
}

// The Biology card answers two questions in place — what's left where I am, and
// what did I just cash in — instead of expanding into all 100 species. The tab
// does full breakdowns and has a search; duplicating it here was the overload.
function renderBiologyBrief(b, label) {
  const missing = (b.missing_here || []).map((s) =>
    `<span class="ps warnps">${esc(s)}</span>`).join(" ");
  const sales = (b.recent_sales || []).map((s) => {
    const when = (s.timestamp || "").slice(0, 10);
    return `<div class="bb-sale"><span class="tag ${s.kind === "organic" ? "good" : ""}">${esc(s.kind)}</span>
      <span class="bb-cr">${esc(crShort(s.earnings || 0))} Cr</span>
      <span class="muted">${esc(when)}</span></div>`;
  }).join("");
  const regionTag = b.region
    ? `<span class="tag">${esc(b.region)}</span>` +
      (b.region_source === "codex"
        ? ` <span class="muted" title="Elite named this region itself">game-named</span>`
        : ` <span class="muted" title="From the galactic region map, by boxel">from map</span>`)
    : `<span class="muted">region unknown</span>`;
  return `<div class="dash-detail-head">
      <strong>${esc(label)}</strong> <span class="muted">where you are right now</span>
      <button class="link-btn" id="dd-to-tab">full breakdown →</button>
      <button class="link-btn" id="dd-close">close</button>
    </div>
    <div class="bio-brief">
      <div class="bb-block">
        <div class="bb-head">In this region ${regionTag}</div>
        <div class="bb-stats">
          <span class="tag good">${esc(b.logged_here)} species logged</span>
          ${b.left_behind_here ? `<span class="tag warn">${esc(b.left_behind_here)} bodies left behind</span>` : ""}
          ${b.unclaimed_here ? `<span class="tag high">${esc(crShort(b.unclaimed_here))} Cr unclaimed</span>` : ""}
        </div>
        ${b.missing_here_count
          ? `<div class="bb-sub"><strong>${esc(b.missing_here_count)}</strong> known species not logged here</div>
             <div class="bio-chips">${missing}</div>
             <p class="muted bb-note">${b.note}</p>`
          : `<p class="muted bb-note">You've logged every known species in this region.</p>`}
      </div>
      <div class="bb-block">
        <div class="bb-head">Recent turn-ins</div>
        ${sales || `<p class="muted">No exploration or exobiology sales in your journals yet.</p>`}
      </div>
    </div>`;
}

// The Catalogued POI card used to expand into all 1,929 systems — a weaker copy
// of the tab, which sorts by any column and shows each site's own rating and
// description. So the card answers what the table's default view doesn't:
// of the highly-rated places, which are near me and still unvisited?
function renderPoiBrief(b, label) {
  const rows = (b.nearest_rated || []).map((r) => `<div class="pb-row">
      <span class="system" data-system="${esc(String(r.system))}">${esc(r.system)}</span>
      <span class="ps ps-star">★ ${r.stars.toFixed(1)}</span>
      ${r.rare ? `<span class="ps ps-rare">rare</span>` : ""}
      <span class="pb-what muted">${esc(r.label || "")}${r.detail ? ` — ${esc(r.detail)}` : ""}</span>
      <span class="pb-dist muted">${r.approx ? "≈" : ""}${r.distance.toLocaleString()} ly</span>
    </div>`).join("");
  return `<div class="dash-detail-head">
      <strong>${esc(label)}</strong>
      <span class="muted">best-rated, unvisited, nearest ${esc(b.origin || "you")}</span>
      <button class="link-btn" id="dd-to-tab">full table →</button>
      <button class="link-btn" id="dd-close">close</button>
    </div>
    <div class="poi-brief">
      ${rows || `<p class="muted">Nothing rated and unvisited within reach.</p>`}
      <p class="muted pb-note">${b.rated_total.toLocaleString()} community-rated sites you haven't visited. ${b.note}</p>
    </div>`;
}

// The codex is region x category rather than a flat list: in-game you can only
// see one region at a time, so seeing every region at once is the whole point.
// The archive is built from journals and is a floor — the pre-journal era is
// missing. Rather than say so in prose, put Frontier's own lifetime counters
// (the journal `Statistics` dump) beside what this app can actually see, and
// let the gap speak. Nothing is scaled or estimated: the left column is the
// game's number, the right is what the journals cover.
function renderLifetimeCoverage(d) {
  const el = $("#codex-lifetime");
  if (!el) return;
  const L = d.lifetime || {};
  const rows = [
    ["Systems visited", L.systems_visited, (state.summary || {}).systems],
    ["First footfalls", L.first_footfalls, null],
    ["Organic data registered", L.organic_data, null],
    ["First logged", L.first_logged, null],
  ].filter((r) => r[1] != null);
  if (!rows.length) { el.innerHTML = ""; return; }
  el.innerHTML = `<div class="lifetime-row">` + rows.map(([k, life, mine]) => {
    // The app can legitimately hold MORE than the counter: VisitedStarsCache.dat
    // is already 52 systems ahead of the in-game "systems visited" stat, two
    // Frontier sources disagreeing with each other. Never print "102%".
    const cov = (mine == null || !life) ? ""
      : mine > life ? ` <span class="muted" title="Frontier's VisitedStarsCache holds more than its own counter reports.">· ${mine.toLocaleString()} known here</span>`
      : ` <span class="muted">· ${Math.round(100 * mine / life)}% in journals</span>`;
    return `<div><span class="lt-num">${life.toLocaleString()}</span><span class="lt-cap">${esc(k)}${cov}</span></div>`;
  }).join("") + `</div>
    <p class="muted lt-note">Frontier's lifetime counters, from the journal <code>Statistics</code> dump —
    not estimated. Everything below is what the journals themselves can show, which begins
    ${(d.firsts || []).length ? "when journal collection started" : "later"}; the pre-journal era exists
    only in these totals.</p>`;
}

function renderCodexMatrix(m) {
  const cats = m.categories;
  const head = `<div class="cx-row cx-head"><span>Region</span>${
    cats.map((c) => `<span>${esc(c)}</span>`).join("")}<span>Total</span></div>`;
  const body = m.regions.map((r) =>
    `<div class="cx-row"><span class="cx-region">${esc(r.region)}</span>${
      cats.map((c) => `<span class="${r.counts[c] ? "" : "cx-zero"}">${esc(r.counts[c] || "·")}</span>`).join("")
    }<span class="cx-total">${esc(r.total)}</span></div>`).join("");
  const totals = cats.map((c) => m.regions.reduce((a, r) => a + (r.counts[c] || 0), 0));
  const foot = `<div class="cx-row cx-foot"><span>All regions</span>${
    totals.map((v) => `<span>${esc(v)}</span>`).join("")}<span class="cx-total">${esc(m.total)}</span></div>`;
  return `<div class="cx-grid" style="--cx-cols:${cats.length}">${head}${body}${foot}</div>` +
    `<p class="muted cx-note">${m.note}</p>`;
}

function renderDashDetail() {
  const panel = $("#dash-detail");
  if (!dashDetail.key) return;
  if (dashDetail.brief) {
    const isPoi = dashDetail.key === "poi";
    panel.innerHTML = isPoi
      ? renderPoiBrief(dashDetail.brief, dashDetail.label)
      : renderBiologyBrief(dashDetail.brief, dashDetail.label);
    $("#dd-close").addEventListener("click", () => {
      dashDetail.key = null; dashDetail.brief = null;
      panel.innerHTML = ""; panel.classList.add("hidden");
    });
    $("#dd-to-tab").addEventListener("click", () => switchTab(isPoi ? "poi" : "biolog"));
    wireSystemClicks();
    return;
  }
  if (dashDetail.matrix) {
    panel.innerHTML =
      `<div class="dash-detail-head"><strong>${esc(dashDetail.label)}</strong>
         <span class="muted">every region at once — the game shows one</span>
         <button class="link-btn" id="dd-close">close</button></div>
       <div class="dd-table scroll-area">${renderCodexMatrix(dashDetail.matrix)}</div>`;
    $("#dd-close").addEventListener("click", () => {
      dashDetail.key = null; dashDetail.matrix = null;
      panel.innerHTML = ""; panel.classList.add("hidden");
    });
    return;
  }
  const you = youPos();
  let rows = dashDetail.rows.map((r) => ({
    ...r, _me: distTo(r.star_pos, you),
  }));
  if (dashDetail.have === "missing") rows = rows.filter((r) => !r.have);
  else if (dashDetail.have === "have") rows = rows.filter((r) => r.have);

  const key = dashDetail.sort;
  rows.sort((a, b) => {
    if (key === "name") return String(a.name || "").localeCompare(String(b.name || ""));
    if (key === "have") return (b.have ? 1 : 0) - (a.have ? 1 : 0);
    // Distance in whichever frame the global toggle selects; unknown last.
    const av = rowDistance(a);
    const bv = rowDistance(b);
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    return av - bv;
  });

  const total = dashDetail.rows.length;
  const missing = dashDetail.rows.filter((r) => !r.have).length;
  // If nothing currently shown has a distance, the distance sort is a dead
  // control — say so rather than letting it look broken. Biology hits this
  // whenever you filter to "missing only": an unfound species has no location.
  const sortingByDistance = key === "distance";
  const anyDistance = rows.some((r) => rowDistance(r) != null);
  const sortWarning = sortingByDistance && rows.length && !anyDistance
    ? `<div class="dd-warn">Nothing shown here has a distance, so this sort has no effect.` +
      (dashDetail.distMeans ? ` <span class="muted">Distance means: ${esc(dashDetail.distMeans)}.</span>` : "") +
      `</div>`
    : "";
  // A class with no catalogued green example means nobody has ever found one —
  // a materially bigger prize than a personal first, so call it out separately.
  const fr = dashDetail.frontier;
  // The one class whose green variant fires no codex entry — so these are the
  // only bodies your own journals cannot rule out. NOT candidates: nothing in
  // scan data indicates green.
  const bs = dashDetail.blindSpot;
  const blindHtml = bs && bs.count
    ? `<details class="dd-blind"><summary>
         <strong>${esc(bs.count)}</strong> of your own gas giants the codex can't rule out
         <span class="muted">— water-based-life fires no codex entry when green</span>
       </summary>
       <div class="muted dd-blind-note">${bs.note}</div>
       ${bs.bodies.map((b) => `<div class="dd-row">
          <span class="dd-mark">?</span>
          <span class="dd-name">${esc(b.body)}</span>
          <span class="dd-sys"><span class="system" data-system="${esc(String(b.system))}">${esc(b.system)}</span></span>
          <span class="dd-note muted">${esc((b.scanned_at || "").slice(0, 10))}${b.first_discovery ? " · your 1st disc" : ""}</span>
          <span class="dd-dist muted">${esc(b.temperature_k ? Math.round(b.temperature_k) + " K" : "")}</span>
          <span class="dd-extra">${b.mapped ? '<span class="ps">mapped</span>' : ""}</span>
        </div>`).join("")}
     </details>`
    : "";
  // Your own giants the cloud-ladder model (ggg_predict.py) says render green.
  // One not in the catalogue is a possible rediscovery, so it opens by default.
  const pr = dashDetail.predicted;
  const predictedHtml = pr
    ? `<details class="dd-blind"${pr.new ? " open" : ""}><summary>
         <strong>${esc(pr.predicted)}</strong> of your gas giants predicted green${
           pr.listed && pr.new ? ` · <span class="ps high">${esc(pr.new)} not in the catalogue</span>` : ""}
         <span class="muted">— ${pr.checked.toLocaleString()} checked, ${pr.unpredictable.toLocaleString()} can't be predicted</span>
       </summary>
       <div class="muted dd-blind-note">${pr.note}</div>
       ${pr.rows.map((r) => `<div class="dd-row${r.catalogue_number != null ? " has" : ""}">
          <span class="dd-mark">${r.catalogue_number != null ? "✓" : "★"}</span>
          <span class="dd-name">${esc(r.body)}</span>
          <span class="dd-sys"><span class="system" data-system="${esc(String(r.system))}">${esc(r.system)}</span></span>
          <span class="dd-note muted" title="${esc(String(r.reason))}">${esc(r.planet_class)} · ${esc(r.temperature_k)} K${
            r.density ? ` · ${Math.round(r.density).toLocaleString()} kg/m³` : ""}</span>
          <span class="dd-dist muted">${r.rung ? `rung ${esc(r.rung)} → ${esc(r.border)} K`
            : r.confidence === "unpredictable" ? "nudged · can't predict" : `${esc(r.border)} K listed`}</span>
          <span class="dd-extra">${r.catalogue_number != null
            ? `<span class="ps">GGG #${esc(r.catalogue_number)}${r.catalogue_name ? ` ${esc(r.catalogue_name)}` : ""}</span>`
            : `<span class="ps high">${r.confidence !== "predicted" ? "unconfirmed class" : pr.listed ? "possible rediscovery" : "worth a look"}</span>`}</span>
        </div>`).join("")}
     </details>`
    : "";
  const frontierHtml = fr && fr.unclaimed.length
    ? `<div class="dd-frontier"><strong>Never reported by anyone:</strong> ` +
      fr.classes.filter((c) => !c.green_known).map((c) =>
        `<span class="ps high">${esc(c.class)}${c.you_scanned ? ` · you've scanned ${esc(c.you_scanned)}` : ""}</span>`).join(" ") +
      `<div class="muted">${fr.note}</div></div>`
    : "";
  panel.innerHTML =
    `<div class="dash-detail-head">
       <strong>${esc(dashDetail.label)}</strong>
       <span class="muted">${rows.length} shown of ${esc(total)} · ${esc(missing)} still missing</span>
       <label class="sort-ctl">Show <select id="dd-have">
         <option value="all"${dashDetail.have === "all" ? " selected" : ""}>All</option>
         <option value="missing"${dashDetail.have === "missing" ? " selected" : ""}>Missing only</option>
         <option value="have"${dashDetail.have === "have" ? " selected" : ""}>Found only</option>
       </select></label>
       <label class="sort-ctl">Sort <select id="dd-sort">
         <option value="distance"${key === "distance" ? " selected" : ""}>Distance · ${esc(frameLabel())}</option>
         <option value="name"${key === "name" ? " selected" : ""}>Name</option>
         <option value="have"${key === "have" ? " selected" : ""}>Found first</option>
       </select></label>
       <button class="link-btn" id="dd-close">close</button>
     </div>
     ${sortWarning}${frontierHtml}${predictedHtml}${blindHtml}
     <div class="dd-table scroll-area">` +
    rows.map((r) => {
      const distTitle = dashDetail.distMeans ? ` title="${esc(dashDetail.distMeans)}"` : "";
      const dv = rowDistance(r);
      const dist = dv != null
        ? `${Math.round(dv).toLocaleString()} ly from ${frameLabel()}${r.approx ? " ≈" : ""}`
        : "";
      // Community rating renders as a star chip, not a raw "stars 4.9" pair;
      // the GEC "rare" flag as its own badge. Everything else is a plain chip.
      const ex = r.extra || {};
      const extraChips = [];
      if (ex.stars) extraChips.push(`<span class="ps ps-star" title="GEC community rating">★ ${ex.stars.toFixed(1)}</span>`);
      if (ex.rare) extraChips.push(`<span class="ps ps-rare" title="GEC staff: genuinely rare">rare</span>`);
      Object.entries(ex)
        .filter(([k, v]) => !["stars", "rare"].includes(k) && v !== null && v !== undefined && v !== "" && v !== 0)
        .forEach(([k, v]) => extraChips.push(`<span class="ps">${esc(k.replace(/_/g, " "))} ${esc(v)}</span>`));
      const extras = extraChips.join(" ");
      // For POI, lore and first-discovery rows the "item" IS the system, so
      // printing both columns showed the same name twice and threw the grid out
      // of alignment. Collapse to one clickable cell in that case.
      const sysAttr = esc(r.system || "");
      const sysChip = r.system ? `<span class="system" data-system="${sysAttr}">${esc(r.system)}</span>` : "";
      const sameName = r.system && r.name === r.system;
      return `<div class="dd-row${r.have ? " has" : ""}">
        <span class="dd-mark">${r.have ? "✓" : "○"}</span>
        <span class="dd-name">${sameName ? sysChip : (esc(r.name) || "?")}</span>
        <span class="dd-sys">${sameName ? "" : sysChip}</span>
        <span class="dd-note muted">${r.note || ""}</span>
        <span class="dd-dist muted"${distTitle}>${esc(dist)}</span>
        <span class="dd-extra">${extras}</span>
      </div>`;
    }).join("") + `</div>`;

  $("#dd-sort").addEventListener("change", (e) => { dashDetail.sort = e.target.value; renderDashDetail(); });
  $("#dd-have").addEventListener("change", (e) => { dashDetail.have = e.target.value; renderDashDetail(); });
  $("#dd-close").addEventListener("click", () => {
    dashDetail.key = null; panel.innerHTML = ""; panel.classList.add("hidden");
  });
  wireSystemClicks();
}

// --- Raxxla: hand-placed names (formerly Anomalies tab's "Uncharted leads" mode) ---
// A galaxy-wide name-pattern scan, not a travel-history view — includes
// systems never visited — so it lives here rather than as a Jump Log filter
// (Jump Log only knows about systems actually jumped to). The ◈ Raxxla-
// relevant channel itself (system_channels.py) folded into Jump Log's
// "Anomaly channel" filter group; ANOMALY_CATEGORY_CHIP stays as the shared
// category-label source for that filter.
// "phenomena" is deliberately absent here — it's the exact same
// signals.system_notables() signal as the "Found there: NSP" feature pill
// (body_features.py's phenomena tag), so having it in both groups was a
// literal duplicate filter, not two different questions.
const ANOMALY_CATEGORY_CHIP = {
  hand_placed: "◈ hand-placed",
  nonhuman: "◈ non-human",
  wanderer: "◈ wandering orbit", eccentric_orbit: "◈ eccentric orbit",
  listening_post: "◈ listening post", ancient_probe: "◈ ancient probe",
  ceremonial: "◈ ceremonial comms",
};
const NAMING_FILTER_OPTS = [
  { value: "deep", label: "Deep only (>2000 ly)" },
  { value: "unvisited", label: "Unvisited" },
  { value: "all", label: "All hand-placed" },
];
const namingState = { names: null };
async function loadNamingAnomalies() {
  let d = namingState.names;
  if (!d) {
    try { d = namingState.names = await api("/api/naming-anomalies"); }
    catch { $("#names-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't run the scan.</p>`; return; }
  }
  const filter = pillGroupValue("#naming-filter");
  let rows = d.systems;
  if (filter === "deep") rows = rows.filter((s) => s.dist_from_sol > 2000);
  else if (filter === "unvisited") rows = rows.filter((s) => !s.visited);

  const NAMING_SORTS = ["distance", "name", "engine", "found"];
  const sortKey = sortPref("naming", "distance");
  rows = sortRows(rows, sortKey);
  $("#naming-count").innerHTML =
    `${rows.length} hand-placed names · ${esc(d.deep)} deep (&gt;2000 ly) ` +
    `<span class="pill-label">Sort</span><span id="naming-sort" class="pill-group"></span>`;
  renderPillGroup("#naming-sort", NAMING_SORTS.map((k) => ({ value: k, label: SORT_KEYS[k].label })), sortKey);
  $("#names-list").innerHTML = rows.length ? rows.map((s) => `
    <div class="nh-row">
      <div class="nh-head">
        <span class="system" data-system="${esc(s.name)}">${esc(s.name)}</span>
        ${s.visited ? '<span class="syschip sc-you">visited</span>' : ""}
        ${s.in_dump !== false ? "" : '<span class="syschip sc-info" title="This id64 is not in the local id64_names.json harvest (2,910 entries). That index is partial, so this is NOT evidence the community lacks a record — these systems have curated names, which means somebody named them.">not in local index</span>'}
        <span class="muted"${s.dist_approx ? ' title="Approximate — derived from the id64 boxel centre, not a real StarPos"' : ""}>${esc(distLabel(s))}${s.dist_approx ? " ≈" : ""}</span>
      </div>
      <div class="nh-evidence"><span class="muted">engine name:</span> <span class="syschip sc-info">${esc(s.underlay || "?")}</span></div>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">No hand-placed names match this filter.</p>`;
  // The control is rebuilt with the count line each render, so re-bind it.
  wirePillGroup("#naming-sort", (key) => {
    setSortPref("naming", key);
    loadNamingAnomalies();
  });
  wireSystemClicks();
}

// --- commander stats ---
// Abbreviate big credit figures: 5811120308 -> "5.81 B".
function abbrevNum(n) {
  if (n == null) return "—";
  const a = Math.abs(n);
  if (a >= 1e12) return (n / 1e12).toFixed(2) + " T";
  if (a >= 1e9) return (n / 1e9).toFixed(2) + " B";
  if (a >= 1e6) return (n / 1e6).toFixed(1) + " M";
  return n.toLocaleString();
}
const fullCr = (n) => (n == null ? "—" : n.toLocaleString() + " CR");

// Rank name tables. Pilots' Federation ranks (Combat/Trade/…) share the Elite
// tiers at index 8+; superpower ranks (Federation/Empire) have their own ladders.
const ELITE_TIERS = ["Elite", "Elite I", "Elite II", "Elite III", "Elite IV", "Elite V"];
const RANK_NAMES = {
  Combat: ["Harmless", "Mostly Harmless", "Novice", "Competent", "Expert", "Master", "Dangerous", "Deadly"],
  Trade: ["Penniless", "Mostly Penniless", "Peddler", "Dealer", "Merchant", "Broker", "Entrepreneur", "Tycoon"],
  Explore: ["Aimless", "Mostly Aimless", "Scout", "Surveyor", "Trailblazer", "Pathfinder", "Ranger", "Pioneer"],
  Exobiologist: ["Directionless", "Mostly Directionless", "Compiler", "Collector", "Cataloguer", "Taxonomist", "Ecologist", "Geneticist"],
  Soldier: ["Defenceless", "Mostly Defenceless", "Rookie", "Soldier", "Gunslinger", "Warrior", "Gladiator", "Deadeye"],
  CQC: ["Helpless", "Mostly Helpless", "Amateur", "Semi Professional", "Professional", "Champion", "Hero", "Legend"],
  Federation: ["None", "Recruit", "Cadet", "Midshipman", "Petty Officer", "Chief Petty Officer", "Warrant Officer", "Ensign", "Lieutenant", "Lieutenant Commander", "Post Commander", "Post Captain", "Rear Admiral", "Vice Admiral", "Admiral"],
  Empire: ["None", "Outsider", "Serf", "Master", "Squire", "Knight", "Lord", "Baron", "Viscount", "Count", "Earl", "Marquis", "Duke", "Prince", "King"],
};
const RANK_LABEL = { Explore: "Exploration", Exobiologist: "Exobiologist", Combat: "Combat", Trade: "Trade", Soldier: "Mercenary", CQC: "CQC", Federation: "Federation", Empire: "Empire" };
const RANK_ORDER = ["Explore", "Exobiologist", "Combat", "Trade", "Soldier", "CQC", "Federation", "Empire"];
// Cumulative credit thresholds per tier (index = tier index, 0-13: the 8 named
// tiers then Elite through Elite V). These 4 ranks are purely profit-tracked
// by Frontier (Universal Cartographics sales, Vista Genomics sales, trade
// profit, on-foot bounty/bond credits) so the thresholds are fixed constants,
// not something the journal ever sends directly — sourced from the
// community-compiled table, not derived from any of the author's own data.
// Combat/CQC (XP- or kill-based) and Federation/Empire (reputation-based)
// have no such published credit ladder, so they're deliberately left out.
const RANK_THRESHOLDS = {
  Trade: [0, 5000, 100000, 800000, 3700000, 30000000, 140000000, 390000000, 1000000000, 2000000000, 3000000000, 4000000000, 5000000000, 6000000000],
  Explore: [0, 40000, 270000, 1140000, 4200000, 10000000, 35000000, 116000000, 320000000, 640000000, 945000000, 1255000000, 1600000000, 1920000000],
  Soldier: [0, 10000000, 30000000, 60000000, 125000000, 350000000, 465000000, 880000000, 1550000000, 2605000000, 4003000000, 5364000000, 6734000000, 8118000000],
  Exobiologist: [0, 22500000, 84475000, 210560000, 532800000, 1144000000, 2262600000, 3996000000, 8426300000, 12969000000, 17425000000, 21560000000, 26070000000, 30553600000],
};
function rankName(key, idx) {
  const arr = RANK_NAMES[key] || [];
  if (key === "Federation" || key === "Empire") return arr[idx] ?? `#${idx}`;
  return idx < 8 ? (arr[idx] ?? `#${idx}`) : (ELITE_TIERS[idx - 8] ?? "Elite");
}
// The highest tier index for a rank category — Pilots' Federation ranks run
// 0-7 named tiers then 6 more Elite tiers (idx 8-13, Elite through Elite V);
// Federation/Empire have their own flat 15-tier ladder (idx 0-14) with no
// Elite tier concept at all.
function rankMaxIdx(key) {
  const superpower = key === "Federation" || key === "Empire";
  return superpower ? (RANK_NAMES[key] || []).length - 1 : 8 + ELITE_TIERS.length - 1;
}
// Given a rank's cumulative profit total, find the highest tier whose
// threshold it's already crossed — independent of whatever Frontier's own
// Rank/Progress fields currently report.
// A segmented 0%-to-top progress bar per rank category. Where the underlying
// credit thresholds are known (Trade/Explore/Mercenary/Exobiologist —
// RANK_THRESHOLDS above), an estimated "X to next tier" is shown alongside
// Frontier's own raw %. Combat/CQC/Federation/Empire have no published
// threshold table, so they stay percentage-only, same as before.
function renderRankBars(ranks, prog) {
  const topLabel = (k) => (k === "Federation" || k === "Empire")
    ? (RANK_NAMES[k] || [])[rankMaxIdx(k)] : "Elite V";
  const rows = RANK_ORDER.filter((k) => ranks[k] != null).map((k) => {
    const superpower = k === "Federation" || k === "Empire";
    const idx = ranks[k];
    const maxIdx = rankMaxIdx(k);
    const atTop = idx >= maxIdx;
    // `pct` is Frontier's own "progress toward next tier" figure — the ONLY
    // rank number the journal exposes. It is not a credit/point amount and
    // there's no way to derive one (the underlying thresholds for most rank
    // types, Combat/CQC/Federation/Empire included, are never sent to the
    // client) — shown as a tooltip rather than guessed at.
    const pct = prog[k];
    const overallPct = Math.max(0, Math.min(100, ((idx + (!atTop && pct != null ? pct / 100 : 0)) / maxIdx) * 100));
    const elite = !superpower && idx >= 8;
    const ticks = Array.from({ length: maxIdx + 1 }, (_, i) =>
      `<span class="rank-tick" style="left:${(i / maxIdx) * 100}%"></span>`).join("");
    // Frontier's % is a rounded whole number, so this is a close estimate of
    // credits remaining, not an exact live figure — the tier thresholds
    // themselves are exact, the rounding error is Frontier's, not ours.
    const th = RANK_THRESHOLDS[k];
    const toNext = !atTop && pct != null && th && th[idx + 1] != null
      ? (th[idx + 1] - th[idx]) * (1 - pct / 100) : null;
    // One short line on the page; the full reading lives in the tooltip.
    const tierText = atTop
      ? `${esc(rankName(k, idx))} <span class="muted">· top rank</span>`
      : `${esc(rankName(k, idx))}${pct != null ? ` <span class="muted">${esc(pct)}%</span>` : ""}`;
    const detail = atTop ? "Top rank."
      : `${overallPct.toFixed(0)}% of the way to ${topLabel(k)}${pct != null ? `; ${pct}% into this tier${toNext != null ? `, ~${abbrevNum(toNext)} Cr to next (estimate: Frontier only sends a rounded %)` : " (the game never exposes this rank's thresholds, so no amount-remaining figure)"}` : ""}.`;
    return `<div class="rank-bar-row">
      <div class="rank-bar-head">
        <span class="rank-bar-label">${esc(RANK_LABEL[k])}</span>
        <span class="rank-bar-tier ${elite ? "rank-elite" : ""}" title="${esc(detail)}">${tierText}</span>
      </div>
      <div class="rank-bar-track">
        <div class="rank-bar-fill${elite ? " rank-bar-fill-elite" : ""}" style="width:${overallPct.toFixed(1)}%"></div>
        ${ticks}
      </div>
    </div>`;
  });
  return rows.length ? `<div class="rank-bars">${rows.join("")}</div>` : `<p class="muted">No ranks recorded yet.</p>`;
}
// Local time from an ISO timestamp, for the snapshot note.
function tsLocal(iso) {
  if (!iso) return "—";
  try { return new Date(iso).toLocaleString(); } catch { return iso; }
}

// Commander/ship/location cards shared by the Profile page header and the
// avatar popout — same three facts, the popout just shows less of each.
function shipLabel(ship) {
  return ship.name ? `${ship.name} (${ship.type_name})` : ship.type_name || "Unknown ship";
}
function shipSummaryLine(ship) {
  if (!ship) return "No Loadout event seen yet — dock or load in to pick one up";
  const label = shipLabel(ship);
  return ship.ident ? `${label} · ${ship.ident}` : label;
}

// --- Commander page (tab id "profile") ---
// One screen of who you are: worth, earnings split, ranks, and three tiles
// that open the long lists (fleet, deaths, lifetime counters) folded below.
// It used to be a 4,000px stack that repeated the dashboard's location/ship
// strip and the per-tab parsed counts; those live on their own tabs now.

// Lifetime profit per playstyle. Exploration and exobiology are brought live
// (snapshot + sales since); Statistics only rewrites the rest on game load,
// so those three stay snapshot figures and the tooltip says so.
function cmdrEarnings(s) {
  const ex = s.exploration || {}, eb = s.exobiology || {}, since = s.since_snapshot || {};
  const cb = s.combat || {}, tr = s.trading || {}, mi = s.mining || {};
  return [
    { key: "exploration", label: "Exploration", tab: "frontier", color: "var(--cyan)",
      value: (ex.Exploration_Profits || 0) + (since.exploration || 0),
      note: since.exploration ? `${abbrevNum(ex.Exploration_Profits || 0)} at last load + ${abbrevNum(since.exploration)} sold since` : "selling scan data" },
    { key: "exobiology", label: "Exobiology", tab: "biolog", color: "var(--green)",
      value: (eb.Organic_Data_Profits || 0) + (since.organic || 0),
      note: `incl. ${abbrevNum(eb.First_Logged_Profits || 0)} first-logged bonuses${since.organic ? ` · ${abbrevNum(since.organic)} sold since last load` : ""}` },
    { key: "combat", label: "Combat", tab: "combat", color: "var(--red)",
      value: (cb.Bounty_Hunting_Profit || 0) + (cb.Combat_Bond_Profits || 0),
      note: `bounties ${abbrevNum(cb.Bounty_Hunting_Profit || 0)} + bonds ${abbrevNum(cb.Combat_Bond_Profits || 0)} · at last load` },
    { key: "trading", label: "Trading", tab: "trading", color: "var(--orange)",
      value: tr.Market_Profits || 0,
      note: `${(tr.Markets_Traded_With || 0).toLocaleString()} markets · at last load` },
    { key: "mining", label: "Mining", tab: "mining", color: "#c9a0ff",
      value: mi.Mining_Profits || 0,
      note: `${(mi.Quantity_Mined || 0).toLocaleString()} t mined · at last load` },
  ];
}

function cmdrEarningsHtml(rows) {
  const total = rows.reduce((a, r) => a + r.value, 0);
  if (!total) return `<p class="muted">No playstyle profit in your Statistics yet.</p>`;
  const pct = (v) => (v / total) * 100;
  const bar = rows.filter((r) => r.value > 0).map((r) =>
    `<span class="cmdr-seg" style="width:${pct(r.value).toFixed(2)}%;background:${r.color}" title="${esc(r.label)}: ${esc(fullCr(r.value))}"></span>`).join("");
  const legend = rows.map((r) => `<button type="button" class="cmdr-leg" data-goto="${esc(r.tab)}" title="${esc(r.note)} — open ${esc(r.label)}">
      <span class="cmdr-dot" style="background:${r.color}"></span>
      <span class="cmdr-leg-label">${esc(r.label)}</span>
      <span class="cmdr-leg-val">${esc(abbrevNum(r.value))}</span>
      <span class="cmdr-leg-pct muted">${pct(r.value).toFixed(1)}%</span>
    </button>`).join("");
  return `<div class="cmdr-earn-head"><span class="cmdr-kicker">Earnings by playstyle</span>
      <span class="cmdr-earn-total">${esc(abbrevNum(total))} <span class="muted">Cr lifetime</span></span></div>
    <div class="cmdr-bar">${bar}</div>
    <div class="cmdr-legend">${legend}</div>`;
}

// What the current ship is worth. hull_value/modules_value are null (not 0)
// when the journal's Loadout omitted them — seen for at least one real ship
// type — so a missing part is called out rather than summed as zero.
function cmdrShipValue(ship) {
  if (!ship) return { value: null, sub: "" };
  const hasHull = ship.hull_value != null, hasModules = ship.modules_value != null;
  const value = hasHull || hasModules ? (ship.hull_value || 0) + (ship.modules_value || 0) : null;
  const rebuy = ship.rebuy != null ? `rebuy ${abbrevNum(ship.rebuy)}` : "";
  const sub = value == null ? (rebuy || "value not reported")
    : !hasHull ? `hull value not reported${rebuy ? ` · ${rebuy}` : ""}`
    : !hasModules ? "modules value not reported"
    : rebuy;
  return { value, sub };
}

// A tile either opens a folded section below (`id`) or, given `goto`, a tab
// of its own — the Fleet has one now.
function cmdrTile(id, kicker, big, lines, action, goto) {
  return `<button type="button" class="cmdr-tile" ${goto ? `data-goto="${esc(goto)}"` : `data-open="${esc(id)}"`}>
    <span class="cmdr-kicker">${esc(kicker)}</span>
    <span class="cmdr-tile-big">${big}</span>
    ${lines.filter(Boolean).map((l) => `<span class="cmdr-tile-line">${l}</span>`).join("")}
    <span class="cmdr-tile-go">${esc(action)} ${goto ? "→" : "↓"}</span>
  </button>`;
}

async function loadProfile() {
  let s, sm;
  try { [s, sm] = await Promise.all([api("/api/stats"), api("/api/summary")]); }
  catch { $("#cmdr-body").innerHTML = `<p class="muted">Couldn't load your commander data.</p>`; return; }
  state.summary = sm;
  applySummary(sm);

  const ship = sm.ship;
  const ex = s.exploration || {}, eb = s.exobiology || {};
  const name = capName(sm.commander);
  $("#cmdr-head").innerHTML = `
    <h2 class="cmdr-name">${name ? `CMDR ${esc(name)}` : "Commander"}</h2>
    ${s.statistics_at ? `<span class="cmdr-asof muted" title="Lifetime totals come from the Statistics event the game writes each time you load in, so they refresh on your next load. Exploration and exobiology profit are brought live from sales logged since.">totals as of ${esc(tsLocal(s.statistics_at))} ⓘ</span>` : ""}`;

  if (!s.has_statistics) {
    $("#cmdr-body").innerHTML = `<p class="muted">No <code>Statistics</code> event in your journals yet — load into the game once and it'll appear.</p>`;
    wireSystemClicks();
    return;
  }

  // Liquid = wallet + carrier bank: a carrier balance transfers back any time.
  const hasPersonal = s.credits != null, hasCarrierCr = s.carrier_balance != null;
  const liquid = hasPersonal || hasCarrierCr ? (s.credits || 0) + (s.carrier_balance || 0) : null;
  const hours = ex.Time_Played ? Math.round(ex.Time_Played / 3600) : null;
  const sv = cmdrShipValue(ship);
  const kpi = (label, big, sub, cls = "") =>
    `<div class="cmdr-kpi ${cls}"><span class="cmdr-kicker">${esc(label)}</span><span class="cmdr-big">${big}</span><span class="cmdr-sub muted">${sub || ""}</span></div>`;
  const kpis = [
    kpi("Net worth", esc(abbrevNum(s.wealth)), "ships, modules, carrier &amp; credits"),
    kpi("Liquid credits", esc(abbrevNum(liquid)),
      hasCarrierCr ? `${esc(abbrevNum(s.credits || 0))} personal + ${esc(abbrevNum(s.carrier_balance))} on carrier` : "personal wallet"),
    kpi("Time played", hours != null ? `${hours.toLocaleString()} h` : "—",
      `${(ex.Total_Hyperspace_Jumps ?? 0).toLocaleString()} jumps · ${abbrevNum(ex.Total_Hyperspace_Distance ?? 0)} ly`),
    kpi("Flying", ship ? esc(ship.name || ship.type_name || "—") : "—",
      ship ? `${esc(ship.type_name || "")}${ship.ident ? ` · ${esc(ship.ident)}` : ""}${sv.value != null ? ` · ${esc(abbrevNum(sv.value))}` : ""}${ship.jump_range ? ` · ${ship.jump_range.toFixed(1)} ly` : ""}` : "no Loadout seen yet", "cmdr-kpi-ship"),
  ].join("");

  // Tiles that open the folded detail sections below.
  const stored = s.fleet || [];
  const fleetCount = stored.length + (ship && !stored.some((f) => f.ship_id === ship.ship_id) ? 1 : 0);
  const fleetValue = stored.reduce((a, f) => a + (f.value || 0), 0)
    + (ship && !stored.some((f) => f.ship_id === ship.ship_id) ? (sv.value || 0) : 0);
  const deaths = s.death_records || [];
  const lastDeath = deaths[0];
  const killer = lastDeath && lastDeath.killer ? lastDeath.killer.map((k) => k.ship_name || k.name).filter(Boolean).join(", ") : "";
  const tiles = [
    cmdrTile("cmdr-fleet", "Fleet", s.fleet == null ? "—" : `${fleetCount} ships`,
      s.fleet == null ? ["open a shipyard to record your fleet"]
        : [`${esc(abbrevNum(fleetValue))} Cr in hulls &amp; modules`,
           ship ? `<span class="muted">flying</span> ${esc(ship.name || ship.type_name)}` : ""],
      "open the Fleet", "fleet"),
    cmdrTile("cmdr-deaths", "Deaths", `${deaths.length}`,
      lastDeath ? [`<span class="muted">last</span> ${esc(new Date(lastDeath.timestamp).toLocaleDateString())}${lastDeath.ship ? ` · ${esc(lastDeath.ship)}` : ""}`,
                   killer ? `<span class="muted">by</span> ${esc(killer)}` : ""] : ["none recorded — fly safe"],
      "death log"),
    cmdrTile("cmdr-lifetime", "Lifetime", `${(ex.Systems_Visited ?? 0).toLocaleString()} <small>systems</small>`,
      [`${(ex.First_Footfalls ?? 0).toLocaleString()} first footfalls · ${(eb.First_Logged ?? 0).toLocaleString()} first logged`,
       ex.Greatest_Distance_From_Start != null ? `furthest ${Math.round(ex.Greatest_Distance_From_Start).toLocaleString()} ly from start` : ""],
      "all counters"),
  ].join("");

  const kv = (pairs) => `<div class="kv">${pairs.map(([k, v]) => `<div class="k">${esc(k)}</div><div class="v">${esc(v)}</div>`).join("")}</div>`;
  const lifetime = `<div class="cmdr-two-col">
      <div><h3>Exploration</h3>${kv([
        ["Systems visited", (ex.Systems_Visited ?? 0).toLocaleString()],
        ["Bodies scanned", (ex.Planets_Scanned_To_Level_3 ?? ex.Planets_Scanned_To_Level_2 ?? 0).toLocaleString()],
        ["Hyperspace jumps", (ex.Total_Hyperspace_Jumps ?? 0).toLocaleString() + ` · ${(ex.Total_Hyperspace_Distance ?? 0).toLocaleString()} LY`],
        ["First footfalls", (ex.First_Footfalls ?? 0).toLocaleString() + ` of ${(ex.Planet_Footfalls ?? 0).toLocaleString()} total`],
        ["Highest single payout", fullCr(ex.Highest_Payout)],
        ["Furthest from start", ex.Greatest_Distance_From_Start != null ? `${Math.round(ex.Greatest_Distance_From_Start).toLocaleString()} LY` : "—"],
        ["Time played", hours != null ? `${hours.toLocaleString()} h (~${Math.round(hours / 24)} days)` : "—"],
      ])}</div>
      <div><h3>Exobiology</h3>${kv([
        ["Organic data profit", fullCr(eb.Organic_Data_Profits)],
        ["First-logged", `${(eb.First_Logged ?? 0).toLocaleString()} · ${fullCr(eb.First_Logged_Profits)}`],
        ["Species encountered", `${eb.Organic_Genus_Encountered ?? 0} genera · ${eb.Organic_Species_Encountered ?? 0} species · ${eb.Organic_Variant_Encountered ?? 0} variants`],
        ["Sampled on", `${(eb.Organic_Planets ?? 0).toLocaleString()} planets · ${(eb.Organic_Systems ?? 0).toLocaleString()} systems`],
      ])}
        <p class="muted cmdr-footnote">"First-logged" = first commander in the <strong>galaxy</strong> to log that species+variant to the Codex — a global first, not a first footfall (per-body, your own scans).</p>
      </div>
    </div>`;

  // Keep whichever detail sections were open across a live refresh.
  const wasOpen = new Set($$("#cmdr-body details[open]").map((d) => d.id));
  const fold = (id, title, count, body) =>
    `<details id="${id}" class="section-card cmdr-fold"${wasOpen.has(id) ? " open" : ""}>
      <summary><h2>${esc(title)}</h2>${count != null ? `<span class="muted">${esc(count)}</span>` : ""}</summary>${body}</details>`;

  $("#cmdr-body").innerHTML = `
    <div class="cmdr-kpis">${kpis}</div>
    <div class="section-card cmdr-earn">${cmdrEarningsHtml(cmdrEarnings(s))}</div>
    <div class="section-card cmdr-ranks"><span class="cmdr-kicker">Ranks</span>${renderRankBars(s.ranks || {}, s.rank_progress || {})}</div>
    <div class="cmdr-tiles">${tiles}</div>
    ${fold("cmdr-deaths", "Death log", `${deaths.length}`, renderDeathLogSection(deaths))}
    ${fold("cmdr-lifetime", "Lifetime statistics", "from the game's Statistics", lifetime)}`;

  $$("#cmdr-body .cmdr-leg").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.goto)));
  $$("#cmdr-body .cmdr-tile").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.goto) { switchTab(b.dataset.goto); return; }
    const d = $(`#${b.dataset.open}`);
    if (!d) return;
    d.open = true;
    d.scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  wireSystemClicks();
}

// Loadout's fitted (non-cosmetic) modules, grouped the way the game's own
// outfitting screen does — with an engineered badge on modified ones.
// `category`/`slot_label`/`engineered` etc. all come pre-computed from
// parser.py; this just lays them out. Hardpoint/Utility/Other are stacked
// into one column (all "external mount" categories, and Other's usually
// just cosmetics-adjacent leftovers) so Core internal and Optional internal
// each keep a full column to themselves.
const GEAR_COLUMN_1 = ["Hardpoint", "Utility", "Other"];
// Shared by every ship's expandable Gear detail (current or stored) — one
// consistent module layout regardless of which ship's row it's rendering.
// Hangars aren't drawn here: they're stats in the Fleet header (hangarStatsHtml).
function renderModuleGroups(modules) {
  const groups = {};
  modules.forEach((m) => (groups[m.category] || (groups[m.category] = [])).push(m));
  const section = (cat) => {
    const rows = groups[cat];
    if (!rows || !rows.length) return "";
    return `<div class="gear-group">
      <div class="gear-group-head">${esc(cat)}</div>
      ${rows.map((m) => {
        const badges = `${
          m.engineered ? sc("lore", `${m.blueprint_name || m.blueprint || "engineered"}${m.level ? ` G${m.level}` : ""}`,
                            m.experimental ? `Experimental effect: ${m.experimental}` : "") : ""
        }${m.experimental ? sc("notable", m.experimental) : ""}${m.on === false ? sc("warn", "off") : ""}`;
        return `<div class="gear-row${m.on === false ? " gear-off" : ""}">
        <div class="gear-row-main">
          <span class="gear-slot muted">${esc(m.slot_label || m.slot)}</span>
          <span class="gear-item">${esc(m.item_name || m.item)}</span>
        </div>
        ${badges ? `<div class="gear-badges">${badges}</div>` : ""}
      </div>`;
      }).join("")}
    </div>`;
  };
  const col1 = GEAR_COLUMN_1.map(section).join("");
  const cols = [
    col1 ? `<div class="gear-col">${col1}</div>` : "",
    section("Core internal"),
    section("Optional internal"),
  ].filter(Boolean).join("");
  return `<div class="gear-list">${cols}</div>`;
}

// One header stat per hangar the ship actually has — no hangar, no stat.
// Loadout lists the hangar modules but never what's in them, and choosing a
// vehicle on the livery screen writes nothing, so the vehicle is named only
// from evidence in *this* ship: a launch, dock or restock since its hangar was
// last refitted (parser.finish_ship_vehicles). Without that it's a "?" icon,
// never a vehicle borrowed from another ship.
const HANGAR_SEEN = { launched: "launched from this ship", docked: "docked back aboard", restocked: "restocked here" };
const HANGAR_LABEL = { planetary: "SRV hangar", fighter: "Vessel hangar" };
function hangarKind(item) {
  const t = (item || "").toLowerCase();
  return t.includes("fighterbay") ? "fighter" : t.includes("buggybay") ? "planetary" : null;
}
function hangarStatsHtml(modules, vehicles) {
  const kinds = [...new Set((modules || []).map((m) => hangarKind(m.item)).filter(Boolean))]
    .sort((a, b) => (a === "planetary" ? -1 : 1));
  return kinds.map((k) => {
    const v = (vehicles || {})[k];
    const name = v && (v.type_name || v.type);
    const tip = v
      ? `${name || "A fighter (hull not named)"} — ${HANGAR_SEEN[v.how] || v.how} ${tsShort(v.ts)}${v.loadout ? ` · loadout ${v.loadout}` : ""}`
      : "Not known yet. The journal never lists what's in a hangar; a vehicle shows here once this ship launches, docks or restocks one, and is forgotten when the hangar is refitted.";
    const val = v
      ? (name ? esc(name) : `<span class="fl-unknown">?</span>`)
      : `<span class="fl-unknown">?</span>`;
    return `<div class="fl-stat" title="${esc(tip)}"><span class="fl-k">${esc(HANGAR_LABEL[k])}</span><span class="fl-v fl-veh">${val}</span></div>`;
  }).join("");
}

// The Fleet tab's export row. Fit detail comes from `ship_loadouts`, keyed by
// ShipID (parser.py tracks the latest Loadout per ship), so only ships that
// have actually been flown have one; ships bought but never sat in stay
// summary-only, honestly.
// The raw journal Loadout event (parser.py's `raw`) is exactly what EDSY's
// own paste-import expects — internal item/blueprint names, not our
// humanized display strings. No one-click encoded-URL export (EDSY's exact
// encoding scheme isn't public/stable enough to trust), so this is
// copy-then-paste. Coriolis was tried too but its paste-import rejected the
// same JSON with a decompression error ("incorrect header check") —
// confirmed against a real ship, not a guess — so it's dropped here in
// favor of EDSY, which the author confirmed works.
function renderExportRow(shipId) {
  return `<div class="gear-export">
    <button type="button" class="gear-export-copy" data-ship-id="${esc(shipId)}">⧉ Copy loadout JSON</button>
    <a href="https://edsy.org/" target="_blank" rel="noopener">EDSY ↗</a>
    <span class="muted gear-export-hint">paste via their Import Loadout option</span>
  </div>`;
}

// --- Fleet tab ---
// Roster on the left, the picked ship's fit on the right. It used to be a
// folded list at the bottom of the Commander page; it's big enough to be a
// tab of its own, next to the on-foot Loadouts under Commander in the nav.
const fleetState = { stats: null, ship: null, here: null, sel: null, sort: null };

// StoredShips lists only ships *in storage*, never the one you're sat in, so the
// current ship normally isn't in `fleet` and gets prepended below. It can still
// match an existing row when the snapshot predates the swap that parked it (the
// parser's reconciliation pass usually resolves that first), so flag-in-place is
// tried before prepending — it never appears twice.
function fleetRows(fleet, currentShip, here) {
  let rows = fleet || [];
  let matchedCurrent = false;
  if (currentShip && currentShip.ship_id != null) {
    rows = rows.map((s) => {
      if (s.ship_id === currentShip.ship_id) { matchedCurrent = true; return { ...currentShip, ...s, current: true }; }
      return s;
    });
  }
  if (currentShip && !matchedCurrent) rows = [{ ...currentShip, current: true }, ...rows];
  // The ship you're in has no snapshot value or location of its own: it's
  // where you are, worth its Loadout's hull + modules.
  return rows.map((r) => {
    if (!r.current) return r;
    const sv = cmdrShipValue(r);
    return { ...r, system: r.system || here || null, value: r.value != null ? r.value : sv.value };
  });
}

// Per-ship numbers. The Loadout event (kept raw for the EDSY export) carries
// jump range, cargo, rebuy and the rest; ships never flown have only what the
// StoredShips snapshot says — type, name, value, where.
function fleetShipInfo(row, loadout) {
  const raw = (loadout && loadout.raw) || {};
  const mods = (loadout && loadout.modules) || [];
  return {
    ident: raw.ShipIdent || row.ident || null,
    jump: raw.MaxJumpRange != null ? raw.MaxJumpRange : row.jump_range,
    cargo: raw.CargoCapacity != null ? raw.CargoCapacity : row.cargo_capacity,
    rebuy: raw.Rebuy != null ? raw.Rebuy : row.rebuy,
    fuel: raw.FuelCapacity ? raw.FuelCapacity.Main : null,
    mass: raw.UnladenMass,
    hull: raw.HullHealth,
    modules: mods.length,
    eng: mods.filter((m) => m.engineered).length,
  };
}

async function loadFleet() {
  let s, sm;
  try { [s, sm] = await Promise.all([api("/api/stats"), api("/api/summary")]); }
  catch {
    if (!fleetState.stats) $("#fleet-roster").innerHTML = `<p class="muted cr-note">Couldn't load your fleet right now — will retry on the next journal update.</p>`;
    return;
  }
  state.summary = sm;
  applySummary(sm);
  fleetState.stats = s;
  fleetState.ship = sm.ship;
  fleetState.here = sm.current_system;
  if (fleetState.sort == null) fleetState.sort = store.get("fleet_sort", "value");
  renderFleet();
}

function renderFleet() {
  const s = fleetState.stats || {};
  if (s.fleet == null && !fleetState.ship) {
    $("#fleet-summary").innerHTML = "";
    $("#fleet-filters").innerHTML = "";
    $("#fleet-roster").innerHTML = `<p class="muted cr-note">No StoredShips snapshot seen yet — open a shipyard to populate this.</p>`;
    $("#fleet-detail").innerHTML = "";
    return;
  }
  const loadouts = s.ship_loadouts || {};
  const rows = fleetRows(s.fleet, fleetState.ship, fleetState.here);
  const ids = rows.map((r) => String(r.ship_id));
  if (fleetState.sel == null) fleetState.sel = store.get("fleet_sel", null);
  if (fleetState.sel == null || !ids.includes(String(fleetState.sel))) {
    const cur = rows.find((r) => r.current) || rows[0];
    fleetState.sel = cur ? String(cur.ship_id) : null;
  }
  renderFleetSummary(rows, loadouts);
  renderFleetFilters();
  renderFleetRoster(rows, loadouts);
  renderFleetDetail(rows.find((r) => String(r.ship_id) === String(fleetState.sel)), loadouts, s);
}

function renderFleetSummary(rows, loadouts) {
  const cur = rows.find((r) => r.current);
  const curInfo = cur ? fleetShipInfo(cur, loadouts[cur.ship_id]) : null;
  const value = rows.reduce((a, r) => a + (r.value || 0), 0);
  const systems = new Set(rows.map((r) => r.system).filter(Boolean));
  const fitted = rows.filter((r) => loadouts[r.ship_id]);
  const eng = fitted.reduce((a, r) => a + fleetShipInfo(r, loadouts[r.ship_id]).eng, 0);
  const hot = rows.filter((r) => r.hot).length;
  const transit = rows.filter((r) => r.in_transit).length;
  $("#fleet-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(cur ? cur.name || cur.type_name || "—" : "—")}</span><span class="sb-cap">${cur ? `flying now · ${esc(cur.type_name || "")}${curInfo.jump ? ` · ${esc(curInfo.jump.toFixed(1))} ly` : ""}` : "not in a ship"}</span></div>
    <div><span class="sb-big">${esc(rows.length)}</span><span class="sb-cap">ships · parked in ${esc(systems.size)} system${systems.size === 1 ? "" : "s"}${transit ? ` · ${esc(transit)} in transit` : ""}</span></div>
    <div><span class="sb-big">${esc(abbrevNum(value))}</span><span class="sb-cap">Cr in hulls &amp; modules${curInfo && curInfo.rebuy != null ? ` · rebuy now ${esc(abbrevNum(curInfo.rebuy))}` : ""}</span></div>
    <div><span class="sb-big">${esc(eng)}</span><span class="sb-cap">engineered modules across ${esc(fitted.length)} fitted ship${fitted.length === 1 ? "" : "s"}${rows.length > fitted.length ? ` · ${esc(rows.length - fitted.length)} never flown here` : ""}</span></div>
    ${hot ? `<div><span class="sb-big sb-neg">${esc(hot)}</span><span class="sb-cap">hot ship${hot === 1 ? "" : "s"}</span></div>` : ""}
  </div>`;
}

const FLEET_SORTS = [["value", "Value"], ["location", "Location"], ["type", "Type"]];
function renderFleetFilters() {
  $("#fleet-filters").innerHTML = `<div class="route-modes">${FLEET_SORTS.map(([v, label]) =>
    `<button type="button" class="rmode${fleetState.sort === v ? " on" : ""}" data-flsort="${v}">${esc(label)}</button>`).join("")}</div>`;
  $$("#fleet-filters [data-flsort]").forEach((b) => b.addEventListener("click", () => {
    fleetState.sort = b.dataset.flsort;
    store.set("fleet_sort", fleetState.sort);
    renderFleet();
  }));
}

function fleetCardHtml(r, loadouts, showSystem) {
  const lo = loadouts[r.ship_id];
  const info = fleetShipInfo(r, lo);
  const name = r.name || r.type_name || "—";
  const sub = [
    r.name ? esc(r.type_name || "") : "",
    showSystem ? (r.in_transit ? "in transit" : esc(r.system || "—")) : "",
    lo ? (info.eng ? `<span class="fl-eng">${esc(info.eng)} engineered</span>` : "stock") : `<span class="fl-nofit">no fit recorded</span>`,
  ].filter(Boolean).join(" · ");
  return `<div class="cr-card fl-card${String(r.ship_id) === String(fleetState.sel) ? " cr-sel" : ""}${r.current ? " fl-current" : ""}" data-ship-id="${esc(r.ship_id)}" tabindex="0" role="button">
    <div class="cr-head"><span class="cr-place">${esc(name)}</span>${r.current ? sc("ok", "flying") : ""}${r.hot ? sc("warn", "hot") : ""}<span class="cr-pill fl-val">${esc(r.value != null ? abbrevNum(r.value) : "—")}</span></div>
    <div class="cr-sub">${sub}</div>
  </div>`;
}

function renderFleetRoster(rows, loadouts) {
  const byValue = (a, b) => (b.current - a.current) || ((b.value || 0) - (a.value || 0));
  let html;
  if (fleetState.sort === "location") {
    const groups = new Map();
    rows.forEach((r) => {
      const k = r.in_transit ? "In transit" : r.system || "Unknown";
      (groups.get(k) || groups.set(k, []).get(k)).push(r);
    });
    // Where you are first, then the biggest hangars.
    const keys = [...groups.keys()].sort((a, b) =>
      (b === fleetState.here) - (a === fleetState.here) || groups.get(b).length - groups.get(a).length || a.localeCompare(b));
    html = keys.map((k) => `<div class="fl-group">${k === "In transit" || k === "Unknown" ? esc(k)
        : `<span class="system" data-system="${esc(k)}">${esc(k)}</span>`}${k === fleetState.here ? ` <span class="muted">· here</span>` : ""}<span class="muted fl-group-n">${esc(groups.get(k).length)}</span></div>
      ${groups.get(k).sort(byValue).map((r) => fleetCardHtml(r, loadouts, false)).join("")}`).join("");
  } else {
    const sorted = [...rows].sort(fleetState.sort === "type"
      ? (a, b) => (a.type_name || "").localeCompare(b.type_name || "") || byValue(a, b)
      : byValue);
    html = sorted.map((r) => fleetCardHtml(r, loadouts, true)).join("");
  }
  const roster = $("#fleet-roster");
  roster.innerHTML = html;
  wireSystemClicks(roster);
  $$("#fleet-roster .fl-card").forEach((card) => {
    const pick = () => {
      fleetState.sel = card.dataset.shipId;
      store.set("fleet_sel", fleetState.sel);
      renderFleet();
      const d = $("#fleet-detail");
      if (d.getBoundingClientRect().top < $("main").getBoundingClientRect().top) d.scrollIntoView({ block: "start" });
    };
    card.addEventListener("click", (e) => { if (!e.target.closest(".system")) pick(); });
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
    });
  });
}

function renderFleetDetail(r, loadouts, s) {
  const el = $("#fleet-detail");
  if (!r) { el.innerHTML = ""; return; }
  const lo = loadouts[r.ship_id];
  const info = fleetShipInfo(r, lo);
  const stat = (k, v) => v == null || v === "" ? "" : `<div class="fl-stat"><span class="fl-k">${esc(k)}</span><span class="fl-v">${v}</span></div>`;
  const stats = [
    stat("Value", r.value != null ? esc(abbrevNum(r.value)) + ` <small>Cr</small>` : null),
    stat("Rebuy", info.rebuy != null ? esc(abbrevNum(info.rebuy)) + ` <small>Cr</small>` : null),
    stat("Jump range", info.jump ? esc(info.jump.toFixed(2)) + ` <small>ly</small>` : null),
    stat("Cargo", info.cargo != null ? esc(info.cargo) + ` <small>t</small>` : null),
    stat("Fuel", info.fuel != null ? esc(info.fuel) + ` <small>t</small>` : null),
    stat("Unladen", info.mass != null ? esc(Math.round(info.mass)) + ` <small>t</small>` : null),
    stat("Hull", info.hull != null ? esc(Math.round(info.hull * 100)) + `<small>%</small>` : null),
    stat("Engineered", lo ? `${esc(info.eng)} <small>of ${esc(info.modules)}</small>` : null),
    lo ? hangarStatsHtml(lo.modules, (s.ship_vehicles || {})[r.ship_id]) : "",
  ].join("");
  const where = r.in_transit ? `<span class="muted">in transit</span>`
    : r.system ? `<span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>` : "";
  const body = lo
    ? renderModuleGroups(lo.modules)
    : `<p class="muted fleet-detail-empty">No Loadout recorded for this ship yet — fly it, or dock and undock in it, and its fit shows up here.</p>`;
  el.innerHTML = `<div class="cr-panel fl-head${r.current ? " fl-head-current" : ""}">
      <div class="fl-title"><span class="fl-name">${esc(r.name || r.type_name || "—")}</span>${info.ident ? `<span class="fl-ident">${esc(info.ident)}</span>` : ""}${r.current ? sc("ok", "flying") : ""}${r.hot ? sc("warn", "hot") : ""}</div>
      <div class="fl-sub muted">${esc(r.type_name || "")}${where ? ` · ${where}` : ""}${lo && lo.ts ? ` · fit as of ${esc(tsShort(lo.ts))}` : ""}</div>
      ${stats ? `<div class="fl-stats">${stats}</div>` : ""}
      ${lo ? renderExportRow(r.ship_id) : ""}
    </div>
    ${body}`;
  wireSystemClicks(el);
  $$("#fleet-detail .gear-export-copy").forEach((btn) => btn.addEventListener("click", () => {
    const entry = loadouts[btn.dataset.shipId];
    if (entry && entry.raw) copyLoadoutJson(entry.raw, btn);
  }));
}

async function copyLoadoutJson(raw, btn) {
  const text = JSON.stringify(raw, null, 2);
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch {}
    ta.remove();
  }
  const original = btn.textContent;
  btn.textContent = "✓ Copied";
  setTimeout(() => { btn.textContent = original; }, 1200);
}


// Thargoid ship keys get called out distinctly — that's Raxxla-relevant, not
// just flavor text. Scouts are the small ones; every other Thargoid key
// (unknownsaucer_* and the named interceptor classes) is an Interceptor —
// bigger, deadlier, worth knowing apart from a scout kill.
const THARGOID_SCOUT_PREFIXES = ["scout"];
const THARGOID_INTERCEPTOR_PREFIXES = ["basilisk", "cyclops", "hydra", "medusa", "orthrus", "banshee", "unknownsaucer"];
function thargoidKind(shipKey) {
  if (!shipKey) return null;
  if (THARGOID_SCOUT_PREFIXES.some((p) => shipKey.startsWith(p))) return "Scout";
  if (THARGOID_INTERCEPTOR_PREFIXES.some((p) => shipKey.startsWith(p))) return "Interceptor";
  return null;
}
function renderDeathLogSection(records) {
  if (!records || !records.length) return `<p class="muted">No deaths recorded. Fly safe.</p>`;
  return `<div class="death-list">${records.map((r) => {
      const sysHtml = r.system
        ? `<span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>`
        : `<span class="muted">unknown system</span>`;
      const causeHtml = !r.killer
        ? `<span class="muted">cause not recorded</span>`
        : r.killer.map((k) => {
            const label = k.ship_name || k.name || "unknown attacker";
            const tgKind = thargoidKind(k.ship);
            return tgKind
              ? sc("gap", `◈ Thargoid ${tgKind} — ${label}`, `Thargoid ${tgKind.toLowerCase()} kill`)
              : `${label}${k.rank ? ` (${k.rank})` : ""}`;
          }).join(", ");
      return `<div class="death-row">
        <span class="death-time muted">${esc(tsLocal(r.timestamp))}</span>
        ${sysHtml}
        <span class="death-ship muted">${esc(r.ship || "")}</span>
        <span class="death-cause">${causeHtml}</span>
      </div>`;
    }).join("")}</div>`;
}

// What your trade log says you actually hauled into a CG — the same
// system+station+window match the Trading tab's "CG:" tags use, rolled up per
// goal (see community_goal_scoring.trade_totals).
//
// Tonnage and revenue are gross and complete. Profit is not, and must never be
// shown as though it were: it's FIFO-matched against purchases, so cargo you
// mined, salvaged, or bought before this journal starts has no cost to net off
// and contributes revenue with no profit line. When the coverage is partial
// the cell says which slice the number covers instead of quietly under-
// reporting.
function cgTradeCell(cg) {
  const t = cg.trade_match;
  if (!t) return `<span class="muted" title="Nothing in your log at this CG's system + station inside its active window — no market sales, voucher cash-ins, or missions taken there">—</span>`;

  const attrs = cg.cgid != null
    ? `data-cgid="${esc(cg.cgid)}" data-cgname="${stripEsc(cg.name || "Unknown CG")}"` : "";
  const commodities = t.commodities && t.commodities.length ? t.commodities.join(", ") : "cargo";

  // When our matched tonnage lands exactly on the journal's own
  // PlayerContribution, the location+time match stops being an inference and
  // becomes confirmed against Frontier's tally. Deliberately one-directional:
  // the journal never states what unit PlayerContribution is in (credits, tons,
  // kills — it varies by CG type), so a *mismatch* usually means "different
  // unit", not "wrong". Confirming agreement is sound; flagging disagreement
  // would cry wolf on every combat and exploration CG.
  const confirmed = cg.player_contribution != null && t.units === cg.player_contribution
    ? `<span class="tag good" title="Matches the journal's own PlayerContribution of ${cg.player_contribution.toLocaleString()} exactly — this CG counts tonnes, and every one is accounted for">✓ matches journal tally</span>`
    : "";
  const profitHtml = t.profit_complete
    ? `<span class="tag good" title="Buy-to-delivery profit across every tonne — your log has a purchase for all of it">${esc(abbrevNum(t.profit))} Cr profit</span>`
    : t.profit_units
      ? `<span class="tag" title="Profit is only knowable for cargo this log also saw you buy. The other ${(t.units - t.profit_units).toLocaleString()} t was mined, salvaged, or bought before your journal history starts — it earned revenue with no cost to net off.">${esc(abbrevNum(t.profit))} Cr profit on ${t.profit_units.toLocaleString()} of ${t.units.toLocaleString()} t</span>`
      : `<span class="tag" title="No purchase in your log for any of this cargo — mined, salvaged, or bought before your journal history starts. Revenue is exact; profit is unknowable.">profit unknown — nothing bought</span>`;

  return `<span class="cg-trade" ${attrs} title="View these trades in Trading">
    <span class="cg-trade-main">${t.units.toLocaleString()} t · ${esc(abbrevNum(t.revenue))} Cr</span>
    <span class="muted">${t.delivery_count.toLocaleString()} deliver${t.delivery_count === 1 ? "y" : "ies"} · ${esc(commodities)}</span>
    ${confirmed}
    ${profitHtml}
  </span>`;
}

// Combat CG cash-ins: RedeemVoucher at the CG's station inside its window
// (community_goal_scoring.voucher_totals), one line per voucher type. A CG
// counts one type and ignores the other, and the journal never says which —
// so when one type's total lands exactly on PlayerContribution, that type is
// confirmed and the rest are marked as not counted.
const CG_VOUCHER_LABEL = { bounty: "bounty voucher", combatbond: "combat bond" };
function cgVoucherCell(cg) {
  const v = cg.voucher_match;
  if (!v || !v.by_type) return "";
  const types = Object.keys(v.by_type).sort((a, b) => v.by_type[b].amount - v.by_type[a].amount);
  const counted = types.find((k) => cg.player_contribution != null && v.by_type[k].amount === cg.player_contribution);
  return types.map((k) => {
    const t = v.by_type[k];
    const label = CG_VOUCHER_LABEL[k] || `${k} voucher`;
    const line = `${t.count.toLocaleString()} ${label}${t.count === 1 ? "" : "s"} · ${abbrevNum(t.amount)} Cr`;
    if (counted && k !== counted) {
      return `<span class="muted" title="Cashed in at this CG's station during its window, but your contribution equals the ${esc(CG_VOUCHER_LABEL[counted] || counted)} total alone — this CG doesn't count these">${esc(line)} · not counted</span>`;
    }
    return `<span class="cg-trade">
      <span class="cg-trade-main">${esc(line)}</span>
      ${k === counted ? `<span class="tag good" title="Matches the journal's own PlayerContribution of ${cg.player_contribution.toLocaleString()} exactly — this CG counts ${esc(label)} credits, and every one is accounted for">✓ matches journal tally</span>` : ""}
    </span>`;
  }).join("");
}

// Mission CG work: missions accepted at the CG's station and completed inside
// its window (community_goal_scoring.mission_totals). The CG credits the
// larger of offered and paid — a late cut trims the payout, not the
// contribution — so `credited` is what's checked against the tally.
function cgMissionCell(cg) {
  const m = cg.mission_match;
  if (!m) return "";
  const pc = cg.player_contribution;
  const confirmed = pc != null && (m.credited === pc || (m.passengers && m.passengers === pc))
    ? `<span class="tag good" title="Matches the journal's own PlayerContribution of ${pc.toLocaleString()} exactly — every mission behind it is accounted for">✓ matches journal tally</span>`
    : "";
  const paid = m.paid !== m.credited
    ? ` · <span title="What MissionCompleted actually paid you — less than the CG credited when a delivery ran late and the payout was cut">${esc(abbrevNum(m.paid))} Cr paid</span>` : "";
  const pax = m.passengers ? ` · ${m.passengers.toLocaleString()} passengers` : "";
  return `<span class="cg-trade">
    <span class="cg-trade-main">${m.mission_count.toLocaleString()} mission${m.mission_count === 1 ? "" : "s"} · ${esc(abbrevNum(m.credited))} Cr</span>
    <span class="muted">${esc((m.categories || []).join(", ") || "missions")}${esc(pax)}${paid}</span>
    ${confirmed}
  </span>`;
}

// The "Turned in" column: whichever of trades, vouchers and missions your log
// places at this CG. Usually one; stacked when a goal drew on more than one.
function cgContributionCell(cg) {
  const parts = [];
  if (cg.trade_match) parts.push(cgTradeCell(cg));
  const vouchers = cgVoucherCell(cg);
  if (vouchers) parts.push(vouchers);
  const missions = cgMissionCell(cg);
  if (missions) parts.push(missions);
  return parts.length ? `<span class="cg-contrib">${parts.join("")}</span>` : cgTradeCell(cg);
}

// Community Goals: which you joined (CommunityGoalJoin), your contribution
// and rank while they were active (CommunityGoal — periodic snapshots,
// parser.py keeps the latest per CGID), and what you got for it
// (CommunityGoalReward). No assumed unit on "contribution" — the journal
// never says whether a given CG counts credits, tons, kills, etc.
// Its own Playstyles tab (moved off the profile page, 2026-12-14).
async function loadCommunityGoals() {
  const el = $("#cg-body");
  if (!el.innerHTML.trim()) el.innerHTML = `<p class="muted">Loading…</p>`;
  try {
    const s = await api("/api/stats");
    el.innerHTML = renderCommunityGoalsSection(s.community_goals);
    wireSystemClicks(el);
  } catch {
    el.innerHTML = `<p class="muted">Couldn't load right now. It'll retry on the next journal update.</p>`;
  }
}

function renderCommunityGoalsSection(goals) {
  if (!goals || !goals.length) {
    return `<h3>Community Goals</h3><p class="muted">None recorded yet — the journal only reports these while a CG is active, or when you join or get rewarded for one.</p>`;
  }
  const rows = goals.map((cg) => {
    const statusHtml = cg.is_complete === true ? sc("ok", "complete")
      : cg.is_complete === false ? sc("warn", "active") : "";
    const parts = [];
    if (cg.joined_at) parts.push(`joined ${esc(tsLocal(cg.joined_at))}`);
    if (cg.player_contribution != null) parts.push(`contribution ${cg.player_contribution.toLocaleString()}`);
    if (cg.tier_reached) parts.push(`${esc(cg.tier_reached)}${cg.top_tier_name ? ` of ${esc(cg.top_tier_name)}` : ""}`);
    if (cg.player_percentile_band != null) parts.push(`top ${esc(cg.player_percentile_band)}% band`);
    if (cg.player_in_top_rank != null) {
      parts.push(cg.player_in_top_rank
        ? sc("ok", `top rank (top ${cg.top_rank_size ?? "?"})`)
        : "not in top rank");
    }
    const rewardHtml = cg.reward != null ? fullCr(cg.reward)
      : cg.is_complete === false ? `<span class="muted">pending</span>` : `<span class="muted">none recorded</span>`;
    // Only a goal with trades behind it links to Trading — a combat or
    // mission CG would land on an empty, filtered trade log.
    const nameAttrs = cg.cgid != null && cg.trade_match
      ? `data-cgid="${esc(cg.cgid)}" data-cgname="${stripEsc(cg.name || "Unknown CG")}" title="View matching trades in Trading"`
      : "";
    const bio = cg.bio_match;
    const bioHtml = bio
      ? `<span class="tag good" title="Exobiology sales at this CG's system+station, within its active window — the journal never marks a sale as 'for this CG', so this is a location+time match, same as trades">${bio.sale_count.toLocaleString()} bio sale${bio.sale_count === 1 ? "" : "s"} matched · ${esc(fullCr(bio.total_earnings))}</span>`
      : "";
    return `<tr>
      <td><span class="cg-name" ${nameAttrs}>${esc(cg.name || "Unknown CG")}</span></td>
      <td class="muted">${esc(cg.system || "—")}</td>
      <td>${statusHtml}</td>
      <td class="muted">${parts.join(" · ")}${bioHtml ? `<br>${bioHtml}` : ""}</td>
      <td>${cgContributionCell(cg)}</td>
      <td class="num">${rewardHtml}</td>
    </tr>`;
  }).join("");
  return `<h3>Community Goals <span class="muted">(${goals.length})</span></h3>
    <p class="muted">Turned in is matched from your own log — market sales, bounty / combat-bond cash-ins, and missions taken — by system + station + active window; the journal never stamps any of them "for this CG". Click a goal to see the trades behind it.</p>
    <table class="data-table"><thead><tr>
      <th>Goal</th><th>System</th><th>Status</th><th>Details</th><th>Turned in</th><th class="num">Reward</th>
    </tr></thead><tbody>${rows}</tbody></table>`;
}

// Journal-derived leaderboards (Stats tab).
function statsRecords(r) {
  if (!r) return "";
  const rowsTable = (rows, cols) =>
    `<table class="rec-table"><tbody>${rows.map((row) =>
      `<tr>${cols.map((c) => `<td class="${esc(c.cls || "")}">${c.fn(row)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;

  const bio = r.top_bio_systems || [];
  const bioTable = bio.length ? rowsTable(bio, [
    { fn: (b) => `<span class="system" data-system="${esc(b.system)}">${esc(b.system)}</span>` },
    { fn: (b) => `<span class="muted">${esc(b.genera)}g · ${esc(b.bodies)}b</span>`, cls: "muted" },
    { fn: (b) => `<span class="rec-val">${esc(crShort(b.value_base))}</span> <span class="muted">/ ${esc(crShort(b.value_ff))} FF</span>`, cls: "rec-num" },
  ]) : `<p class="muted sb-empty">No biology scanned yet.</p>`;

  const genusTable = (r.genus_ranked || []).length ? rowsTable(r.genus_ranked, [
    { fn: (g) => g.genus },
    { fn: (g) => `<span class="muted">${esc(g.bodies)} bodies</span>`, cls: "muted" },
    { fn: (g) => `<span class="muted">${esc(crShort(g.value))}+ ea</span>`, cls: "rec-num" },
  ]) : "";

  return `
    <h3>Records <span class="muted">— from your journals, top 5</span></h3>
    <div class="rec-grid">
      <div class="rec-card"><h4>💰 Highest-payout bio systems <span class="muted">(base / ×5 first-footfall)</span></h4>${bioTable}</div>
      <div class="rec-card"><h4>🧬 Most-found genera</h4>${genusTable}</div>
      <div class="rec-card"><h4>🌱 Most variety <span class="muted">(distinct genera in one system)</span></h4>${
        (r.most_variety || []).length ? rowsTable(r.most_variety, [
          { fn: (b) => `<span class="system" data-system="${esc(b.system)}">${esc(b.system)}</span>` },
          { fn: (b) => `<span class="rec-val">${esc(b.genera)} genera</span> <span class="muted">· ${esc(b.bodies)} bodies</span>`, cls: "rec-num" },
        ]) : `<p class="muted sb-empty">—</p>`}</div>
    </div>`;
}

// --- full exobiology log ---
// Stable pastel tint per sector so bodies from one region read as a group.
function sectorColor(sector) {
  let h = 0; const s = sector || "?";
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return `hsl(${h % 360}, 45%, 22%)`;
}
const crShort = (n) => n >= 1e6 ? (n / 1e6).toFixed(2) + "M" : n >= 1e3 ? (n / 1e3).toFixed(0) + "k" : String(n);
// The exobiology ×5 is the FIRST FOOTFALL bonus (base + 4× bonus), and it is
// per BODY, not per species.
//
// This comment used to claim the opposite — "awarded to whoever first SELLS each
// species at Vista Genomics, not tied to footfall" — and the commander's own
// 511 sale lines disprove it outright. A galaxy-first-to-sell bonus can fire
// once per species, ever; Bacterium Aurasus collected it more than twenty times,
// interleaved with base-only sales of the same species. Every bonus is exactly
// 4× the base, 200 rows, no exceptions.
//
// What actually predicts it, from 186 sales attributed to a single body:
//
//     nobody had probed the body      40 of 40    100%
//     someone had already mapped it   13 of 117    11%
//     populated (bubble) systems       0 of 17      0%
//
// So an unprobed body is not a hedge, it is the strong case: genera are only
// revealed by a DSS scan, so if no probe has ever been fired nobody has seen
// what grows there. `open` is that test (claims.probe_open / probeOpen).
function ffValueTag(base, ff, open) {
  if (open) return `<span class="tag good" title="No probe has ever been fired at this body, so nobody has seen what grows here. On 40 such bodies in your own logs, Vista paid the ×5 every single time.">${esc(crShort(base))} · ★ ${esc(crShort(ff))} first-log</span>`;
  return `<span class="tag high" title="Someone has already probed this body, so the ×5 first-footfall bonus is probably claimed — it still paid on 13 of 117 such bodies in your logs, because mapping from orbit is not landing. Base is guaranteed.">${esc(crShort(base))} · up to ${esc(crShort(ff))} first-log</span>`;
}

const BIOLOG_GROUP_OPTS = [
  { value: "regions", label: "Regions" },
  { value: "bodies", label: "Bodies" },
  { value: "species", label: "Species" },
  { value: "genera", label: "Genera" },
];
const BIOLOG_SORT_OPTS = [
  { value: "near", label: "Closest to me" },
  { value: "value", label: "Highest value" },
  { value: "total", label: "Most biologicals" },
  { value: "analysed", label: "Most analysed" },
];
async function loadBioLog() {
  await ensureBioValues();
  let d = state.biolog;
  if (!d) {
    try { d = state.biolog = await api("/api/biology/log"); }
    catch { $("#biolog-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const recordsHost = $("#biolog-records");
  if (recordsHost) recordsHost.innerHTML = statsRecords(d.records);
  if (!$("#biolog-group").children.length) renderPillGroup("#biolog-group", BIOLOG_GROUP_OPTS, "regions");
  if (!$("#biolog-sort").children.length) renderPillGroup("#biolog-sort", BIOLOG_SORT_OPTS, "near");
  const groupBy = pillGroupValue("#biolog-group");
  const sortBy = pillGroupValue("#biolog-sort");
  const t = d.totals || {};
  const near = d.has_current_pos;
  const gIcon = { analysed: "✓", partial: "●", detected: "○" };

  // Region filter is populated from the data, so it only ever offers regions
  // you actually have biology in. Preserve the selection across re-renders.
  const regionSel = $("#biolog-region");
  const wanted = regionSel.value || "all";
  const regionList = (d.by_region || []).map((r) => r.region);
  const opts = ["all", ...regionList];
  if (regionSel.dataset.built !== opts.join("|")) {
    regionSel.innerHTML =
      `<option value="all">All regions</option>` +
      regionList.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
    regionSel.dataset.built = opts.join("|");
  }
  regionSel.value = opts.includes(wanted) ? wanted : "all";
  const region = regionSel.value;
  const inRegion = (r) => region === "all" || r.region === region;

  // ---- Regions view: the per-region repository ----
  if (groupBy === "regions") {
    let list = (d.by_region || []).filter(inRegion);
    list = [...list].sort((a, b) => {
      if (sortBy === "analysed") return b.analysed - a.analysed;
      if (sortBy === "value") return b.value_unclaimed - a.value_unclaimed;
      return b.species_count - a.species_count;
    });
    $("#biolog-count").textContent =
      `${list.length} regions · ${t.species || 0} species galaxy-wide · ` +
      `${crShort(t.value_unclaimed || 0)} Cr unclaimed`;

    // The full known zoo (bio_conditions.py's conditions-of-occurrence table),
    // galaxy-wide — species aren't region-locked, so unlike the per-region gap
    // below this isn't scoped to one region. Shown once, above the per-region
    // cards, rather than repeated identically on every one of them.
    const zoo = d.known_zoo;
    const zooHtml = zoo
      ? `<div class="bio-row bio-zoo">
           <div class="bio-head">
             <span class="body-name">Known exobiology zoo</span>
             <span class="tag high">${esc(zoo.found)}/${esc(zoo.total)} species logged anywhere</span>
           </div>
           ${zoo.never_found.length
             ? `<div class="bio-gap"><strong>Never logged, any region (${zoo.never_found.length})</strong>
                  <span class="muted">— confirmed to exist in the game; you have no record of these at all yet</span>
                  <div class="bio-chips">${zoo.never_found.map((s) =>
                    `<button type="button" class="ps warnps bio-find" data-species="${esc(s)}" data-bioregion="__galaxy__"
                             title="Ask Canonn where commanders have recorded ${esc(s)}">${esc(s)}</button>`).join(" ")}</div>
                  <div class="bio-found" data-for="__galaxy__"></div>
                </div>`
             : `<div class="bio-gap muted">Every known species has been logged at least once.</div>`}
         </div>`
      : "";

    $("#biolog-list").innerHTML = zooHtml + list.map((r) => {
      const here = r.species.map((s) => `<span class="ps">${esc(s)}</span>`).join(" ")
        || `<span class="muted">no species identified here yet</span>`;
      // Checked against the FULL known zoo (bio_conditions.py), not just what
      // you've found in other regions — species aren't region-locked, so any
      // of these could turn up here; this is what's still unconfirmed by you
      // specifically in this region.
      const gap = r.not_found_here.length
        ? `<div class="bio-gap"><strong>Known, not logged here (${esc(r.not_found_here_count)})</strong>
             <span class="muted">— confirmed to exist in the game; you have no record of these in this region yet</span>
             <div class="bio-chips">${r.not_found_here.map((s) =>
               `<button type="button" class="ps warnps bio-find" data-species="${esc(s)}" data-bioregion="${esc(r.region)}"
                        title="Ask Canonn where commanders have recorded ${esc(s)} — this is the one lookup that leaves your machine">${esc(s)}</button>`).join(" ")}</div>
             <div class="bio-found" data-for="${esc(r.region)}"></div>
           </div>`
        : `<div class="bio-gap muted">Every known species has been logged in this region.</div>`;
      const src = r.region_stated
        ? `<span class="tag good" title="Elite named this region itself in a codex entry">game-named</span>`
        : `<span class="tag" title="No codex entry named this region — placed from the galactic region map by boxel, which matched the game on all 128 systems it did name">from map</span>`;
      return `<div class="bio-row">
        <div class="bio-head">
          <span class="body-name">${esc(r.region)}</span>${src}
          <span class="tag high">${esc(r.species_count)} species · ${esc(r.genera_count)} genera</span>
        </div>
        <div class="bio-stats">
          <span class="tag ${r.left_behind ? "warn" : "good"}">${esc(r.analysed)} analysed${r.left_behind ? ` · ${esc(r.left_behind)} left behind` : ""}</span>
          <span class="tag">${esc(r.bodies)} bodies · ${esc(r.systems)} systems</span>
          ${r.value_unclaimed ? `<span class="tag high">${esc(crShort(r.value_unclaimed))} Cr unclaimed</span>` : ""}
        </div>
        <div class="bio-chips">${here}</div>
        ${gap}
      </div>`;
    }).join("");
    wireBioFind();
    return;
  }

  // ---- Species / Genera roll-up views (plan by target, not by body) ----
  if (groupBy === "species" || groupBy === "genera") {
    let list = (groupBy === "species" ? d.by_species : d.by_genus) || [];
    // Only species carry a per-region breakdown; a genus row has no region
    // dimension, so the filter would silently lie about it — say so instead.
    if (region !== "all" && groupBy === "species") {
      list = list.filter((r) => (r.regions || []).some((x) => x.region === region));
    }
    list = [...list].sort((a, b) => {
      if (sortBy === "near") return (a.nearest_dist ?? 9e18) - (b.nearest_dist ?? 9e18);
      const av = groupBy === "species" ? a.value : a.value_max, bv = groupBy === "species" ? b.value : b.value_max;
      if (sortBy === "analysed") return (b.analysed || 0) - (a.analysed || 0);
      return bv - av;   // value / total default to value
    });
    $("#biolog-count").textContent =
      `${list.length} ${groupBy} · ${t.species || 0} species · ${t.genera || 0} genera · ${crShort(t.value_unclaimed || 0)} Cr unclaimed` +
      (region !== "all"
        ? (groupBy === "species" ? ` · in ${region}` : ` · region filter doesn't apply to genera`)
        : "");
    $("#biolog-list").innerHTML = list.map((r) => {
      const isSp = groupBy === "species";
      const val = isSp ? r.value : r.value_max;
      const nn = r.nearest ? `<span class="system" data-system="${esc(r.nearest)}">${esc(r.nearest)}</span>${r.nearest_dist != null ? ` · ${r.nearest_dist.toFixed(1)} LY` : ""}` : "—";
      const left = (r.bodies || 0) - (r.analysed || 0);
      // Where this species has actually turned up, and how often — the thing
      // the galaxy-wide count alone can't tell you.
      const regs = isSp && (r.regions || []).length
        ? `<div class="bio-chips">${r.regions.map((x) =>
            `<span class="ps${x.region === region ? " warnps" : ""}">${esc(x.region)}${x.bodies ? ` ×${esc(x.bodies)}` : ""}</span>`).join(" ")}</div>`
        : "";
      return `<div class="bio-row">
        <div class="bio-head">
          <span class="body-name">${esc(isSp ? r.species : r.genus)}</span>
          ${isSp ? `<span class="planet-class">${esc(r.genus)}</span>` : `<span class="muted">${esc(r.species_count)} species</span>`}
          ${isSp && r.region_count ? `<span class="tag" title="galactic regions you've logged this species in">${esc(r.region_count)} region${r.region_count === 1 ? "" : "s"}</span>` : ""}
          <span class="tag high" title="base · up to ×5 if you're first to log it at Vista Genomics">${esc(crShort(val))} Cr${isSp ? "" : "+"} · ${esc(crShort(val * bioFFMult()))} first-log</span>
        </div>
        <div class="bio-stats">
          <span class="tag ${left ? "warn" : "good"}">${esc(r.analysed)}/${esc(r.bodies)} bodies analysed${left ? ` · ${esc(left)} left` : ""}</span>
          <span> · nearest ${near ? "to you" : "unknown"}: ${nn}</span>
        </div>${regs}</div>`;
    }).join("");
    wireSystemClicks();
    return;
  }

  // ---- Bodies view ----
  let rows = (d.bodies || []).filter(inRegion);
  rows = [...rows].sort((a, b) => {
    if (sortBy === "near") return (a.dist_from_current ?? 9e18) - (b.dist_from_current ?? 9e18);
    if (sortBy === "value") return (b.value_base || 0) - (a.value_base || 0);
    if (sortBy === "analysed") return b.analysed - a.analysed;
    return (b.bio_total || 0) - (a.bio_total || 0);
  });
  $("#biolog-count").textContent =
    `${rows.length} bodies · ${t.species || 0} species · ${t.genera || 0} genera · ${t.systems || 0} systems · ${crShort(t.value_unclaimed || 0)} Cr unclaimed` +
    (region !== "all" ? ` · in ${region}` : "");
  $("#biolog-list").innerHTML = rows.map((b) => {
    const genera = b.genera.map((g) => {
      const sp = g.species && g.species.length ? ` — ${g.species.join(", ")}` : "";
      return `<div class="biolog-genus g-${esc(g.status)}"><span class="genus-tag">${esc(gIcon[g.status] || "○")} ${esc(g.genus)}</span>` +
        `<span class="muted">${esc(crShort(g.value))} Cr · ${g.status === "analysed" ? "analysed" : g.status === "partial" ? `logged/sampled (${esc(g.log)}L ${esc(g.sample)}S)` : "detected"}${esc(sp)}</span></div>`;
    }).join("");
    const complete = b.left_behind === 0 && b.genera.length > 0;
    const distTxt = (near && b.dist_from_current != null) ? `${b.dist_from_current.toFixed(1)} LY from you` : "?";
    return `<div class="bio-row" style="border-left:3px solid ${esc(sectorColor(b.sector))}">
      <div class="bio-head">
        <span class="system" data-system="${esc(b.system)}">${esc(b.system)}</span>
        <span class="body-name">${esc(b.body || "?")}</span>
        <span class="planet-class">${esc(b.planet_class || "")}</span>
        <span class="muted sector-tag">${esc(b.sector)}</span>
        ${b.region ? `<span class="muted region-tag" title="${b.region_source === "codex"
          ? "Region named by Elite itself in a codex entry"
          : "From the galactic region map, looked up by boxel — the same way the game assigns it"}">${esc(b.region)}</span>` : ""}
        ${b.footfall ? `<span class="tag good">👣</span>` : ""}
        ${b.mapped ? `<span class="tag">mapped</span>` : ""}
      </div>
      <div class="bio-stats">
        <span class="tag ${complete ? "good" : "warn"}">${esc(b.analysed)}/${b.genera.length} analysed</span>
        <span class="tag high">✿ ${esc(b.bio_total || b.genera.length)} bio</span>
        ${ffValueTag(b.value_base, b.value_ff, b.first_footfall_open)}
        <span> · ${esc(distTxt)}</span>
      </div>
      <div class="biolog-genera">${genera}</div>
    </div>`;
  }).join("");
  wireSystemClicks();
}
// "Where has anyone found this?" — the single lookup on the Biology tab that
// leaves the machine, and only ever on this click. `fetch=1` is the frugality
// opt-in (see _network_intent); without it the route answers from cache alone.
function wireBioFind() {
  $$("#biolog-list .bio-find").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const species = btn.dataset.species;
      const region = btn.dataset.bioregion;
      const galaxyWide = region === "__galaxy__";
      const box = $(`#biolog-list .bio-found[data-for="${region}"]`);
      if (!box) return;
      box.innerHTML = `<span class="muted">Asking Canonn about ${esc(species)}…</span>`;
      let d;
      try {
        d = await api(`/api/biology/where?species=${encodeURIComponent(species)}` +
                      (galaxyWide ? "" : `&region=${encodeURIComponent(region)}`) +
                      `&limit=5&fetch=1`);
      } catch {
        box.innerHTML = `<span class="muted">Couldn't reach Canonn just now.</span>`;
        return;
      }
      if (!d.found) {
        box.innerHTML = `<span class="muted">${d.note || "Canonn has no record of that species."}</span>`;
        return;
      }
      // in_region is the honest headline: a species with thousands of galaxy-wide
      // finds and zero here is a real answer, not an empty list.
      const here = d.in_region || 0;
      // Own row class, not the dashboard's `.dd-row` grid — that grid is sized
      // for the detail panel's columns and squeezed these names to one
      // character per line inside the Biology tab.
      const rows = (d.nearest || []).map((n) =>
        `<div class="bio-found-row"><span class="system" data-system="${esc(n.system)}">${esc(n.system)}</span>` +
        `<span class="muted">${esc(n.dist != null ? Math.round(n.dist).toLocaleString() + " ly" : "")}</span></div>`).join("");
      const headline = galaxyWide
        ? `${d.total.toLocaleString()} recorded galaxy-wide across ${d.by_region.length} regions`
        : `${here.toLocaleString()} recorded in ${esc(region)},
           <span class="muted">${d.total.toLocaleString()} galaxy-wide across ${d.by_region.length} regions</span>`;
      box.innerHTML =
        `<div class="bio-found-head"><strong>${esc(species)}</strong> — ${headline}
           ${d.origin ? `<span class="muted">· nearest to ${esc(d.origin)}</span>` : ""}</div>` +
        (rows || `<span class="muted">Nobody has reported it${galaxyWide ? "" : " in this region"} — it may not occur here.</span>`);
      wireSystemClicks();
    }));
}

wirePillGroup("#biolog-group", () => loadBioLog());
$("#biolog-region").addEventListener("change", () => loadBioLog());
wirePillGroup("#biolog-sort", () => loadBioLog());

// --- non-human & Guardian catalogue ---
const NONHUMAN_SORT_OPTS = [
  { value: "distance", label: "Distance" },
  { value: "name", label: "Name" },
  { value: "materials", label: "Most materials" },
  { value: "threat", label: "Highest threat" },
];
const XENO_SORT_OPTS = [
  { value: "distance", label: "Closest" },
  { value: "unvisited", label: "Unvisited first" },
  { value: "sites", label: "Most structures" },
  { value: "system", label: "System name" },
];
const NONHUMAN_KIND_OPTS = [
  { value: "all", label: "All" },
  { value: "Thargoid", label: "Thargoid only" },
  { value: "Guardian", label: "Guardian only" },
];

async function loadNonhuman() {
  let list = state.nonhuman;
  if (!list) {
    try { list = state.nonhuman = await api("/api/nonhuman"); }
    catch { $("#nonhuman-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const sortBy = pillGroupValue("#nonhuman-sort");
  const kindFilter = pillGroupValue("#nonhuman-kind");
  let rows = kindFilter === "all" ? list : list.filter((r) => r.kinds.includes(kindFilter));
  // "materials" has no shared-key equivalent (it is specific to this list);
  // everything else routes through the common sorter.
  rows = sortBy === "materials"
    ? [...rows].sort((a, b) => (b.material_total || 0) - (a.material_total || 0))
    : sortRows(rows, sortBy);
  $("#nonhuman-count").textContent = `${rows.length} systems`;
  const kindBadge = (k) => `<span class="tag ${k === "Guardian" ? "" : "high"}">${k === "Guardian" ? "◈" : "☣"} ${esc(k)}</span>`;
  $("#nonhuman-list").innerHTML = rows.length ? `<table class="data-table"><thead><tr>
      <th>System</th><th>Type</th><th>Evidence</th><th>Sites</th><th class="num">Distance</th>
    </tr></thead><tbody>` +
    rows.map((r) => {
      const ev = [];
      if (r.uss.length) ev.push(`<span class="tag warn">${r.uss.length} USS${r.max_threat != null ? ` · threat ${esc(r.max_threat)}` : ""}</span>`);
      if (r.material_total) ev.push(`<span class="tag">${esc(r.material_total)} materials</span>`);
      if (r.body_signals.length) ev.push(`<span class="tag">${r.body_signals.length} body signal${r.body_signals.length > 1 ? "s" : ""}</span>`);
      const sites = r.surface_pois.map((p) => {
        const coords = (p.lat != null && p.lon != null) ? `<span class="poi-coords">lat/lon ${p.lat.toFixed(2)}, ${p.lon.toFixed(2)}</span>` : "";
        return `<div class="nh-site"><span class="tag ${p.kind === "guardian" ? "" : "high"}">${p.kind === "guardian" ? "◈" : "☣"} ${esc(p.label || "site")}</span> <span class="muted">${esc(p.body || "?")}</span> ${coords}</div>`;
      }).join("");
      return `<tr>
        <td><span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span></td>
        <td>${r.kinds.map(kindBadge).join(" ")}</td>
        <td>${ev.join(" ") || '<span class="muted">—</span>'}</td>
        <td>${sites || '<span class="muted">—</span>'}</td>
        <td class="num">${esc(distLabel(r))}</td>
      </tr>`;
    }).join("") + `</tbody></table>`
    : `<p class="muted" style="padding:0.6rem">No non-human or Guardian sites recorded yet. Drop into a non-human USS or land at a surface site and it'll appear here.</p>`;
  wireSystemClicks();
}

// Non-human tab: your own journal traces. The community catalogue of known
// sites moved to the POI tab ("Non-human by system"), next to every other
// catalogued site.
const nonhumanState = { wired: false };
function activateNonhumanTab() {
  if (!nonhumanState.wired) {
    nonhumanState.wired = true;
    renderPillGroup("#nonhuman-sort", NONHUMAN_SORT_OPTS, "distance");
    renderPillGroup("#nonhuman-kind", NONHUMAN_KIND_OPTS, "all");
    wirePillGroup("#nonhuman-sort", () => loadNonhuman());
    wirePillGroup("#nonhuman-kind", () => loadNonhuman());
  }
  loadNonhuman();
}
async function loadCanonnXeno() {
  let d = poiState.xeno;
  if (!d) {
    try { d = poiState.xeno = await api("/api/canonn/xeno"); }
    catch { $("#xeno-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load the catalogue.</p>`; return; }
  }
  const kindFilter = pillGroupValue("#xeno-kind");
  const sortBy = pillGroupValue("#xeno-sort");
  // One row per SYSTEM. 2,454 structures across 554 systems — a Guardian system
  // holding three ruins was three near-identical rows that read as duplication.
  let rows = [...(d.system_rows || [])];
  if (kindFilter !== "all") rows = rows.filter((r) => (r.categories || []).includes(kindFilter));
  rows = rows.sort((a, b) => {
    if (sortBy === "system") return a.system.localeCompare(b.system);
    if (sortBy === "unvisited") return (a.visited - b.visited) || (rowDistance(a) ?? 9e18) - (rowDistance(b) ?? 9e18);
    if (sortBy === "sites") return b.site_count - a.site_count;
    return (rowDistance(a) ?? 9e18) - (rowDistance(b) ?? 9e18);
  });

  const shownSites = rows.reduce((n, r) => n + r.site_count, 0);
  $("#xeno-count").textContent =
    `${rows.length} systems · ${shownSites.toLocaleString()} structures · ` +
    `${d.systems_visited} systems visited of ${d.systems}` +
    (d.unplaced ? ` · ${d.unplaced} unplaceable` : "");

  const badge = (c) => `<span class="tag ${c === "Guardian" ? "" : "high"}">${c === "Guardian" ? "◈" : "☣"} ${esc(c)}</span>`;
  $("#xeno-list").innerHTML = rows.length ? `<table class="data-table"><thead><tr>
      <th>System</th><th>Type</th><th>Status</th><th class="num">Structures</th><th>Sites</th><th class="num">Distance</th>
    </tr></thead><tbody>` +
    rows.map((r) => {
      const dv = rowDistance(r);
      // Guardian coordinates come from the procedural NAME (boxel centre), so
      // they carry the same ~20 ly uncertainty as an id64 decode. Say so with ≈
      // rather than implying a precision we don't have.
      const dist = dv != null
        ? `${r.pos_approx ? "≈" : ""}${Math.round(dv).toLocaleString()} ly from ${frameLabel()}`
        : "loc unknown";
      const sites = (r.sites || []).map((s) =>
        `<span class="tag">${esc(s.label)}${s.count > 1 ? ` ×${esc(s.count)}` : ""}</span>`).join(" ");
      const bodies = (r.bodies || []).length
        ? `<div class="nh-bodies muted">${esc(r.bodies.slice(0, 4).join(" · "))}${r.bodies.length > 4 ? ` +${r.bodies.length - 4} more` : ""}</div>`
        : "";
      return `<tr>
        <td><span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span></td>
        <td>${(r.categories || []).map(badge).join(" ")}</td>
        <td>${r.visited ? '<span class="syschip sc-you">visited</span>' : '<span class="syschip sc-warn">go find</span>'}</td>
        <td class="num">${esc(r.site_count)}</td>
        <td>${sites}${bodies}</td>
        <td class="num" title="${r.pos_approx ? "Boxel-centre position (~20 ly) — decoded from the system's procedural name, since the catalogue carries no coordinates" : "Exact position"}">${esc(dist)}</td>
      </tr>`;
    }).join("") + `</tbody></table>`
    : `<p class="muted" style="padding:0.6rem">No systems match this filter.</p>`;
  wireSystemClicks();
}


// --- codex / lore archive ---
const CODEX_CAT_CLASS = { "Xenological": "high", "Astronomical Bodies": "", "Biological and Geological": "warn" };
// --- Codex: the record of what you found -----------------------------------
// Three things belong together and were scattered: the codex archive, your first
// discoveries (which had a dashboard card pointing nowhere useful), and the
// tourist beacons. The tab leads with the region x category matrix because
// that's the view the game itself refuses to give you.
const CODEX_CATEGORY_OPTS = [
  { value: "all", label: "All" },
  { value: "Xenological", label: "Xenological / Guardian" },
  { value: "Astronomical Bodies", label: "Astronomical" },
  { value: "Biological and Geological", label: "Biological & Geological" },
];
const CODEX_GROUP_OPTS = [
  { value: "region", label: "By region" },
  { value: "flat", label: "Flat list" },
];
const CODEX_SORT_OPTS = [
  { value: "newest", label: "Newest first" },
  { value: "distance", label: "Distance" },
  { value: "name", label: "Name" },
];
const CODEX_FIRSTS_SORT_OPTS = [
  { value: "distance", label: "Distance" },
  { value: "bodies", label: "Most bodies" },
  { value: "unsold", label: "Unsold first" },
  { value: "name", label: "Name" },
];
const codexState = { wired: false };

async function loadCodex() {
  let d = state.codex;
  if (!d) {
    try { d = state.codex = await api("/api/codex"); }
    catch { $("#codex-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  renderLifetimeCoverage(d);
  if (d.matrix) $("#codex-matrix").innerHTML = renderCodexMatrix(d.matrix);

  if (!$("#codex-category").children.length) renderPillGroup("#codex-category", CODEX_CATEGORY_OPTS, "all");
  if (!$("#codex-group").children.length) renderPillGroup("#codex-group", CODEX_GROUP_OPTS, "region");
  if (!$("#codex-sort").children.length) renderPillGroup("#codex-sort", CODEX_SORT_OPTS, "newest");
  const q = ($("#codex-search").value || "").trim().toLowerCase();
  const cat = pillGroupValue("#codex-category");
  const newOnly = $("#codex-new").checked;
  const hideBio = $("#codex-hide-bio").checked;
  const group = pillGroupValue("#codex-group");
  const sort = pillGroupValue("#codex-sort");

  let rows = d.entries || [];
  if (cat !== "all") rows = rows.filter((e) => e.category === cat);
  // Biological & Geological first-sightings are the same fact the Biology tab
  // already shows richer (value, genus status, sector) — hidden here by
  // default so a find doesn't read as two different, less complete things.
  else if (hideBio) rows = rows.filter((e) => e.category !== "Biological and Geological");
  if (newOnly) rows = rows.filter((e) => e.is_new);
  if (q) rows = rows.filter((e) =>
    (e.name || "").toLowerCase().includes(q) ||
    (e.system || "").toLowerCase().includes(q) ||
    (e.region || "").toLowerCase().includes(q) ||
    (e.subcategory || "").toLowerCase().includes(q));

  rows = [...rows].sort((a, b) => {
    if (sort === "name") return (a.name || "").localeCompare(b.name || "");
    if (sort === "distance") return (rowDistance(a) ?? 9e18) - (rowDistance(b) ?? 9e18);
    return String(b.timestamp || "").localeCompare(String(a.timestamp || ""));
  });

  const t = d.totals || {};
  $("#codex-count").textContent =
    `${rows.length} of ${t.entries || 0} · ${t.new || 0} NEW · ${t.guardian || 0} Xenological · ` +
    `${t.systems || 0} systems · ${t.regions || 0} regions`;

  const html = !rows.length
    ? `<p class="muted" style="padding:0.6rem">No codex entries match.</p>`
    : group === "region"
      ? groupBy(rows, (e) => e.region || "Region unknown")
          .map(([region, items]) =>
            `<details class="cx-group" open><summary><strong>${esc(region)}</strong>
               <span class="muted">${items.length} entr${items.length === 1 ? "y" : "ies"}</span></summary>
             ${items.map(codexRowHtml).join("")}</details>`).join("")
      : rows.map(codexRowHtml).join("");
  $("#codex-list").innerHTML = html;
  wireSystemClicks();
}

// Stable grouping that keeps the sort order inside each group.
function groupBy(rows, keyOf) {
  const map = new Map();
  rows.forEach((r) => {
    const k = keyOf(r);
    if (!map.has(k)) map.set(k, []);
    map.get(k).push(r);
  });
  return [...map.entries()].sort((a, b) => b[1].length - a[1].length);
}

function codexRowHtml(e) {
  const cls = CODEX_CAT_CLASS[e.category] ?? "";
  const coords = (e.lat != null && e.lon != null)
    ? ` · <span class="poi-coords">lat/lon ${e.lat.toFixed(2)}, ${e.lon.toFixed(2)}</span>` : "";
  const dv = rowDistance(e);
  const dist = dv != null ? ` · ${Math.round(dv).toLocaleString()} ly` : "";
  const when = (e.timestamp || "").slice(0, 10);
  return `<div class="row codex-row ${e.guardian ? "codex-guardian" : ""}">
    <span class="codex-tags">
      ${e.is_new ? `<span class="tag high">NEW</span>` : ""}
      ${e.guardian ? `<span class="tag high">◈ Xeno</span>` : `<span class="tag ${esc(cls)}">${esc((e.subcategory || e.category || "").replace(/ and /g, " & "))}</span>`}
    </span>
    <span class="detail"><strong>${esc(e.name || "?")}</strong> <span class="muted">· <span class="system" data-system="${esc(e.system)}">${esc(e.system || "?")}</span>${esc(e.region ? " · " + e.region : "")}${esc(dist)}${coords}</span></span>
    <span class="muted codex-when">${esc(when)}</span>
  </div>`;
}

function activateCodexTab() {
  if (!codexState.wired) {
    codexState.wired = true;
    // Only the free-text box needs debouncing — a checkbox fires once.
    $("#codex-search").addEventListener("input", debounce(() => loadCodex()));
    ["#codex-new", "#codex-hide-bio"].forEach((id) =>
      $(id).addEventListener("input", () => loadCodex()));
    ["#codex-category", "#codex-group", "#codex-sort"].forEach((id) =>
      wirePillGroup(id, () => loadCodex()));
  }
  loadCodex();
}

// --- candidates ---
// Candidate records (/api/systems) are thinner than a journal system record —
// no community/first-discovery/POI data, just what scoring.rank_systems needs
// — so only the generic (visited/honked/FSS/codex) part of the shared model
// applies. The Dark Wheel breadcrumb-specific tags (below) are candidate-only
// and don't fit systemChips' vocabulary, so they're appended the same way
// Boxel appends its own unvisited/beyond chips on top of the shared model.
function candidateChipModel(c) {
  return {
    visited: c.visits > 0, honked: c.honked,
    fssState: c.fully_fss ? "full" : (c.honked ? "partial" : null),
    codex: c.codex_count || 0,
  };
}

const CAND_SORTS = ["score", "distance", "name", "visits"];

async function loadCandidates() {
  const list = (state.systems = await api("/api/systems?limit=100"));
  const sortKey = sortPref("candidates", "score");
  const rows = sortRows(list, sortKey);
  $("#candidate-count").textContent = `${rows.length} candidates`;
  $("#candidate-sort-head").innerHTML =
    sortHeaderHtml(CAND_SORTS.map((k) => ({ key: k, label: SORT_KEYS[k].label })), sortKey);
  wireSortHeader("#candidate-sort-head", (key) => {
    setSortPref("candidates", key);
    loadCandidates();
  });
  $("#candidate-list").innerHTML = rows
    .map((c) => {
      const extra = [];
      if (c.neutron_count >= 2) extra.push(sc("gap", "binary neutron"));
      else if (c.neutron_count) extra.push(sc("warn", "neutron"));
      if (c.black_hole_count) extra.push(sc("warn", "black hole"));
      if (c.earthlike_count) extra.push(sc("warn", "ELW"));
      if (c.ammonia_count) extra.push(sc("info", "ammonia"));
      if (c.unresolved_uss) extra.push(sc("info", `USS×${c.unresolved_uss}`));
      if (c.hits.includes("old_worlds")) extra.push(sc("gap", "OLD WORLDS"));
      // Dark Wheel configuration combos.
      if (c.hits.includes("bh_elw")) extra.push(sc("gap", "◉ BH+ELW", "Black hole + Earth-like world — 'doorway' + habitable"));
      if (c.hits.includes("bh_neutron")) extra.push(sc("warn", "◉ BH+NS", "Black hole + neutron star"));
      if (c.hits.includes("star_wheel")) extra.push(sc("info", "✦ star wheel", "4+ stars — a stellar 'wheel'"));
      // Galaxy-wide anchor proximity (skip when it just restates Old Worlds membership).
      if (c.anchor && !(c.anchor.key === "old_worlds" && c.hits.includes("old_worlds"))) {
        extra.push(sc("lore", `◎ ${c.anchor.name} · ${Math.round(c.anchor.dist).toLocaleString()} LY`, c.anchor.note));
      }
      if (c.manually_resolved) extra.push(sc("ok", "✓ resolved", "Manually marked as investigated"));

      return renderSystemRow({
        name: c.name, lead: distLabel(c), model: candidateChipModel(c),
        nameExtra: ` ${starBtnHtml(c.name)}`,
        sub: `visits ${c.visits} · ${c.scanned_bodies}/${c.body_count || "?"} bodies`,
        chipsHtml: systemChips(candidateChipModel(c), { includeYou: false }) + extra.join(" "),
        rightHtml: c.score ? "★ " + c.score : "",
      });
    })
    .join("");
  wireSystemClicks();
  updateStarButtons();
}

// --- map ---
// ============================================================
// Galaxy map — custom Canvas-2D renderer. No WebGL (works in Brave), no Plotly,
// lightweight, and the projection is ours so the galactic PLANE is correct:
// top-down looks straight down the thin Y axis onto the X–Z disk, with the
// galactic core toward +Z. Drag rotates, scroll zooms, shift-drag pans.
// ============================================================
// `drop` pushes the centre (Sol) toward the lower third so the trail fills up
// toward the core. Tilted is the default: stand at the bubble, look at Sgr A*.
const VIEW_PRESETS = {
  topdown: { yaw: Math.PI, pitch: 0 },
  tilted: { yaw: Math.PI, pitch: -0.82 },   // negative pitch = look DOWN at the plane from above
  edge: { yaw: Math.PI, pitch: -(Math.PI / 2 - 0.04) },
};
const SAG_A = [25.2, -20.9, 25899.0];  // galactic centre, LY from Sol
// Zoom is relative to the fit-the-trail framing (core → your systems, ~26k LY):
// 0.6 keeps the galaxy filling the view, 2000 gets in to a few LY.
const ZOOM_MIN = 0.6, ZOOM_MAX = 2000;

const galaxyMap = {
  cv: null, ctx: null, dpr: 1, w: 0, h: 0,
  pts: [], refs: [], pivot: SAG_A.slice(), scale: 1, viewName: "tilted",
  yaw: Math.PI, pitch: -0.82, zoom: 1, flip: -1,   // flip = 180° screen roll (Sol up, core down)
  colorMode: "status", hover: null, drag: null, moved: false, raf: 0,

  mount() {
    const host = $("#galaxy-map");
    if (this.cv && this.cv.parentNode === host) return;
    host.innerHTML = "";
    const cv = this.cv = document.createElement("canvas");
    cv.className = "galaxy-canvas";
    host.appendChild(cv);
    this.ctx = cv.getContext("2d");
    cv.addEventListener("pointerdown", (e) => this._down(e));
    window.addEventListener("pointermove", (e) => this._move(e));
    window.addEventListener("pointerup", (e) => this._up(e));
    cv.addEventListener("wheel", (e) => this._wheel(e), { passive: false });
    cv.addEventListener("pointerleave", () => { this.hover = null; this.schedule(); });
    window.addEventListener("keydown", (e) => this._key(e, true));
    window.addEventListener("keyup", (e) => this._key(e, false));
    new ResizeObserver(() => this._resize()).observe(host);
  },
  // Elite galaxy-map keyboard controls: Q/E yaw · T/G pitch · WASD pan · Z/X zoom.
  keys: new Set(), kloop: 0,
  _key(e, down) {
    if (activeTab !== "map" || /input|select|textarea/i.test(e.target.tagName)) return;
    const k = e.key.toLowerCase();
    if (!"qetgwasdzx".includes(k) || k.length !== 1) return;
    e.preventDefault();
    down ? this.keys.add(k) : this.keys.delete(k);
    if (down && !this.kloop) this._kstep();
  },
  _kstep() {
    if (!this.keys.size) { this.kloop = 0; return; }
    const r = 0.03, pn = 18, zf = 1.035, K = this.keys;
    if (K.has("q")) this.yaw -= r; if (K.has("e")) this.yaw += r;
    if (K.has("t")) this.pitch -= r; if (K.has("g")) this.pitch += r;
    if (K.has("a")) this._pan(pn, 0); if (K.has("d")) this._pan(-pn, 0);
    if (K.has("w")) this._pan(0, pn); if (K.has("s")) this._pan(0, -pn);
    if (K.has("z")) this.zoom = Math.min(ZOOM_MAX, this.zoom * zf);
    if (K.has("x")) this.zoom = Math.max(ZOOM_MIN, this.zoom / zf);
    this.draw();
    this.kloop = requestAnimationFrame(() => this._kstep());
  },
  setData(systems, anchors, range, colorMode, preserve) {
    this.colorMode = colorMode;
    const pts = systems.filter((s) => s.star_pos && (s.dist_from_sol ?? 9e9) <= range);
    this.pts = pts;
    // Default the orbit pivot to Sgr A* (the galactic core). Panning moves it.
    // On a preserved (live-refresh) update, keep the commander's current pivot.
    if (!preserve) this.pivot = SAG_A.slice();
    // Fit scale to the spread around the pivot (core → your systems) so the whole
    // trail is visible with the core centred.
    let ext = 1;
    pts.forEach((s) => { ext = Math.max(ext, Math.hypot(s.star_pos[0] - SAG_A[0], s.star_pos[2] - SAG_A[2])); });
    this.worldExt = ext;
    this.refs = [{ name: "Sol", coords: [0, 0, 0], color: "#ffe000", star: true }];
    if (Math.hypot(...SAG_A) <= range * 1.05) this.refs.push({ name: "Sgr A*", coords: SAG_A, color: "#ff5c9e", core: true });
    (anchors || []).forEach((a) => { if (Math.hypot(...a.coords) <= range * 1.05) this.refs.push({ name: a.name.replace(/\s*\(.*\)/, ""), coords: a.coords, color: "#c79bff" }); });
    this._resize(preserve);
  },
  _resize(preserve) {
    if (!this.cv) return;
    const host = this.cv.parentNode, r = host.getBoundingClientRect();
    this.dpr = window.devicePixelRatio || 1;
    this.w = r.width; this.h = r.height || 520;
    this.cv.width = this.w * this.dpr; this.cv.height = this.h * this.dpr;
    this.cv.style.width = this.w + "px"; this.cv.style.height = this.h + "px";
    // Reframe (fit) only when NOT preserving — or the first time (no scale yet).
    // A live data refresh keeps the commander's zoom; window resize still refits.
    if (!preserve || !this.scale) this.scale = 0.52 * Math.min(this.w, this.h) / (this.worldExt || 1);
    this.schedule();
  },
  // Orbit projection: everything is relative to the pivot, which sits at the
  // canvas centre — so rotation orbits the pivot, and panning (which moves the
  // pivot) makes the rotation point follow the new centre of view.
  project(p) {
    const dx = p[0] - this.pivot[0], dy = p[1] - this.pivot[1], dz = p[2] - this.pivot[2];
    const cy2 = Math.cos(this.yaw), sy2 = Math.sin(this.yaw);
    const x1 = dx * cy2 + dz * sy2, z1 = -dx * sy2 + dz * cy2, y1 = dy;
    const cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    const sx = x1, syv = z1 * cp - y1 * sp, depth = z1 * sp + y1 * cp;
    const s = this.scale * this.zoom * this.flip;   // flip bakes in the 180° roll
    return [this.w / 2 + sx * s, this.h / 2 + syv * s, depth];
  },
  // Fixed dim starfield in screen space — generated once.
  _ensureStars() {
    if (this._stars) return;
    this._stars = [];
    for (let i = 0; i < 240; i++) this._stars.push({ x: Math.random(), y: Math.random(), r: Math.random() < 0.85 ? 1 : 2, a: 0.06 + Math.random() * 0.28 });
  },
  // Concentric distance rings from Sol on the galactic plane (Y = 0), projected —
  // so they tilt and rotate with the view and give an honest sense of scale.
  _drawRings(ctx) {
    ctx.save();
    ctx.lineWidth = 1;
    ctx.font = "10px ui-monospace, monospace";
    for (const R of [5000, 10000, 15000, 20000, 25000]) {
      ctx.beginPath();
      let top = null;
      for (let a = 0; a <= 64; a++) {
        const th = (a / 64) * 6.28318;
        const p = this.project([R * Math.cos(th), 0, R * Math.sin(th)]);
        a === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1]);
        if (!top || p[1] < top[1]) top = p;
      }
      ctx.strokeStyle = "rgba(90,120,150,0.22)"; ctx.stroke();
      if (top && top[1] > 4 && top[1] < this.h) { ctx.fillStyle = "rgba(120,150,180,0.5)"; ctx.fillText(`${R / 1000}k ly`, top[0] + 3, top[1] - 2); }
    }
    ctx.restore();
  },
  // Slide the pivot in the current view plane by a screen-pixel delta (the
  // screen basis is orthonormal, so this maps 1:1). Content follows the drag.
  _pan(dsx, dsy) {
    const s = this.scale * this.zoom * this.flip, cy2 = Math.cos(this.yaw), sy2 = Math.sin(this.yaw), cp = Math.cos(this.pitch), sp = Math.sin(this.pitch);
    const rx = [cy2, 0, sy2], dv = [-sy2 * cp, -sp, cy2 * cp];
    for (let i = 0; i < 3; i++) this.pivot[i] -= (dsx / s) * rx[i] + (dsy / s) * dv[i];
  },
  colorFor(s) {
    const m = this.colorMode;
    if (m === "status") {
      if (s.first_discovery) return "#ffd479";
      if (s.generated_name && s.in_dump !== null) return "#ff8c1a"; // uncharted
      if (s.in_dump) return "#4dd0e1";               // known
      if (s.cache_only) return "#5f7f92";            // unknown (visited, no record here)
      return "#7fd8e6";
    }
    if (m === "first") return s.first_discovery ? "#ffd479" : "#3a4a7a";
    if (m === "distance") {
      const t = Math.min(1, (s.dist_from_sol || 0) / 26000);
      const r = Math.round(40 + t * 40), g = Math.round(80 + t * 120), b = Math.round(180 - t * 60);
      return `rgb(${r},${g},${b})`;
    }
    const t = Math.min(1, (s.score || 0) / 60);       // score
    if (t < 0.3) return "#3a6a9a"; if (t < 0.5) return "#4dd0e1"; if (t < 0.75) return "#ff8c1a"; return "#ff3838";
  },
  draw() {
    const ctx = this.ctx; if (!ctx) return;
    ctx.save(); ctx.scale(this.dpr, this.dpr);
    ctx.clearRect(0, 0, this.w, this.h);
    // backdrop
    const bg = ctx.createRadialGradient(this.w / 2, this.h / 2, 0, this.w / 2, this.h / 2, Math.max(this.w, this.h) * 0.7);
    bg.addColorStop(0, "#0c1220"); bg.addColorStop(1, "#070a12");
    ctx.fillStyle = bg; ctx.fillRect(0, 0, this.w, this.h);
    // static starfield (screen-space so it reads as deep space behind the disk)
    this._ensureStars();
    for (const st of this._stars) { ctx.globalAlpha = st.a; ctx.fillStyle = "#cdd8ee"; ctx.fillRect(st.x * this.w, st.y * this.h, st.r, st.r); }
    ctx.globalAlpha = 1;
    // faint galactic-centre glow at Sgr A*'s projected spot
    const core = this.project(SAG_A);
    const g2 = ctx.createRadialGradient(core[0], core[1], 0, core[0], core[1], 260);
    g2.addColorStop(0, "rgba(255,180,120,0.13)"); g2.addColorStop(1, "rgba(255,180,120,0)");
    ctx.fillStyle = g2; ctx.fillRect(0, 0, this.w, this.h);
    // distance rings from Sol on the galactic plane (scale reference)
    this._drawRings(ctx);
    // points (sorted back-to-front for the tilted view)
    const proj = this.pts.map((s) => ({ s, p: this.project(s.star_pos) }));
    proj.sort((a, b) => a.p[2] - b.p[2]);
    for (const { s, p } of proj) {
      if (p[0] < -20 || p[0] > this.w + 20 || p[1] < -20 || p[1] > this.h + 20) continue;
      const sz = Math.max(1.3, Math.min(6, 1.6 + (s.score || 0) / 10));
      ctx.beginPath(); ctx.arc(p[0], p[1], sz, 0, 6.283);
      ctx.fillStyle = this.colorFor(s); ctx.globalAlpha = 0.9; ctx.fill();
      if ((s.score || 0) >= 40) { ctx.globalAlpha = 0.25; ctx.beginPath(); ctx.arc(p[0], p[1], sz + 3, 0, 6.283); ctx.fill(); }
    }
    ctx.globalAlpha = 1;
    // reference markers (Sol + core first so their labels win; anchor labels
    // that would overlap an already-drawn label are dropped to cut clutter)
    ctx.font = "11px ui-monospace, monospace";
    const drawn = [];
    for (const r of this.refs) {
      const p = this.project(r.coords);
      ctx.beginPath();
      if (r.star || r.core) { ctx.arc(p[0], p[1], r.core ? 6 : 5, 0, 6.283); ctx.fillStyle = r.color; ctx.fill(); ctx.globalAlpha = 0.3; ctx.beginPath(); ctx.arc(p[0], p[1], r.core ? 14 : 10, 0, 6.283); ctx.fill(); ctx.globalAlpha = 1; }
      else { ctx.save(); ctx.translate(p[0], p[1]); ctx.rotate(Math.PI / 4); ctx.strokeStyle = r.color; ctx.lineWidth = 1.5; ctx.strokeRect(-4, -4, 8, 8); ctx.restore(); }
      const tw = ctx.measureText(r.name).width, bx = p[0] + 8, by = p[1] - 6, box = [bx, by, tw, 13];
      const clash = drawn.some((b) => box[0] < b[0] + b[2] && box[0] + box[2] > b[0] && box[1] < b[1] + b[3] && box[1] + box[3] > b[1]);
      if (r.star || r.core || !clash) { ctx.fillStyle = r.color; ctx.fillText(r.name, bx, p[1] + 3); drawn.push(box); }
    }
    // YOUR SHIP + FLEET CARRIER — always drawn on top of everything, and a
    // faint tether between them so you can see how far apart they are. Two
    // separate problems, deliberately kept apart:
    //   docked  — you're genuinely in the carrier's system, so the hexagon
    //             grows to enclose the ship chevron. Tested on system NAME,
    //             never on pixels: framed on the whole galaxy 14px is well
    //             over a thousand LY, and a nesting hexagon there would claim
    //             you're parked at the carrier from a different region.
    //   crowded — the markers merely land close enough that the two labels
    //             would print over each other, so they stack instead and the
    //             stub of a tether is dropped.
    const you = this.you && this.you.star_pos ? this.project(this.you.star_pos) : null;
    const car = this.carrier && this.carrier.star_pos ? this.project(this.carrier.star_pos) : null;
    const docked = !!(you && car) && !!this.carrier.system && this.carrier.system === this.you.name;
    const crowded = !!(you && car) && Math.hypot(car[0] - you[0], car[1] - you[1]) < 14;
    if (you && car && !crowded) {
      ctx.save(); ctx.strokeStyle = "rgba(255,212,121,0.35)"; ctx.setLineDash([4, 4]); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(you[0], you[1]); ctx.lineTo(car[0], car[1]); ctx.stroke(); ctx.restore();
    }
    if (car) {
      const rad = docked ? 12 : 7, lx = car[0] + rad + 3;
      ctx.save(); ctx.strokeStyle = "#ffd479"; ctx.fillStyle = "#ffd479"; ctx.lineWidth = 1.5;
      ctx.beginPath();
      for (let i = 0; i < 6; i++) { const a = Math.PI / 6 + i * Math.PI / 3, x = car[0] + rad * Math.cos(a), y = car[1] + rad * Math.sin(a); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
      ctx.closePath(); ctx.globalAlpha = 0.22; ctx.fill(); ctx.globalAlpha = 1; ctx.stroke();
      if (!docked) { ctx.beginPath(); ctx.arc(car[0], car[1], 2, 0, 6.283); ctx.fill(); }
      ctx.fillStyle = "#ffe6a8"; ctx.font = "bold 11px ui-monospace, monospace";
      ctx.fillText("⬡ " + (this.carrier.callsign || "CARRIER") + (this.carrier.name ? " · " + this.carrier.name : ""), lx, car[1] + (crowded ? -4 : 3));
      ctx.restore();
    }
    if (you) {
      ctx.save();
      ctx.globalAlpha = 0.25; ctx.fillStyle = "#00e5ff";
      ctx.beginPath(); ctx.arc(you[0], you[1], 11, 0, 6.283); ctx.fill(); ctx.globalAlpha = 1;
      ctx.fillStyle = "#00e5ff";
      ctx.beginPath(); ctx.moveTo(you[0], you[1] - 7); ctx.lineTo(you[0] - 6, you[1] + 5); ctx.lineTo(you[0] + 6, you[1] + 5); ctx.closePath(); ctx.fill();
      ctx.fillStyle = "#bff6ff"; ctx.font = "bold 11px ui-monospace, monospace";
      ctx.fillText("◄ YOU" + (this.you.name ? " · " + this.you.name : ""), you[0] + (docked ? 18 : 9), you[1] + (crowded ? 11 : 3));
      ctx.restore();
    }
    // hover tooltip
    if (this.hover) {
      const { s, p } = this.hover;
      const label = `${s.name}  ·  ${Math.round(s.dist_from_sol || 0).toLocaleString()} LY${s.score ? "  ·  ★" + s.score : ""}`;
      ctx.font = "12px ui-sans-serif, system-ui"; const tw = ctx.measureText(label).width;
      ctx.beginPath(); ctx.arc(p[0], p[1], 5, 0, 6.283); ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.5; ctx.stroke();
      const bx = Math.min(p[0] + 10, this.w - tw - 16), by = Math.max(p[1] - 28, 4);
      ctx.fillStyle = "rgba(10,14,26,0.92)"; ctx.strokeStyle = "#2a3553";
      ctx.fillRect(bx, by, tw + 12, 22); ctx.strokeRect(bx, by, tw + 12, 22);
      ctx.fillStyle = "#d8e1f2"; ctx.fillText(label, bx + 6, by + 15);
    }
    // HUD
    ctx.fillStyle = "#ff8c1a"; ctx.font = "12px ui-monospace, monospace";
    ctx.fillText(`${this.pts.length.toLocaleString()} systems`, 12, 20);
    ctx.restore();
  },
  schedule() { if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this.draw(); }); },
  _down(e) { this.drag = { x: e.clientX, y: e.clientY, pan: e.shiftKey }; this.moved = false; this.cv.setPointerCapture?.(e.pointerId); },
  _move(e) {
    if (this.drag) {
      const dx = e.clientX - this.drag.x, dy = e.clientY - this.drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) this.moved = true;
      if (this.drag.pan) { this._pan(dx, dy); }
      else { this.yaw -= dx * 0.006; this.pitch -= dy * 0.006; }  // grab-the-galaxy feel
      this.drag.x = e.clientX; this.drag.y = e.clientY; this.schedule(); return;
    }
    if (!this.cv) return;
    const r = this.cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
    if (mx < 0 || my < 0 || mx > this.w || my > this.h) return;
    let best = null, bd = 100;
    for (const s of this.pts) { const p = this.project(s.star_pos); const d = (p[0] - mx) ** 2 + (p[1] - my) ** 2; if (d < bd) { bd = d; best = { s, p }; } }
    if ((best && !this.hover) || (best && this.hover && best.s !== this.hover.s) || (!best && this.hover)) { this.hover = best; this.schedule(); }
  },
  _up(e) {
    if (this.drag && !this.moved && this.hover) showSystem(this.hover.s.name);
    this.drag = null;
  },
  _wheel(e) { e.preventDefault(); this.zoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, this.zoom * Math.exp(-e.deltaY * 0.0012))); this.schedule(); },
  applyView(name) { this.viewName = VIEW_PRESETS[name] ? name : "tilted"; const v = VIEW_PRESETS[this.viewName]; this.yaw = v.yaw; this.pitch = v.pitch; this.zoom = 1; this.pivot = SAG_A.slice(); this.schedule(); },
};

// opts.reframe:true forces a fresh framing (view preset / explicit). Otherwise
// the FIRST draw frames and every later draw — live journal refresh, returning
// to the tab, colour/range/anchor toggles — PRESERVES your current camera.
const MAP_VIEW_OPTS = [
  { value: "topdown", label: "Top-down (galactic plane)" },
  { value: "tilted", label: "Tilted 3D" },
  { value: "edge", label: "Edge-on (the disk)" },
];
const MAP_RANGE_OPTS = [
  { value: "200", label: "Within 200 LY" },
  { value: "500", label: "Within 500 LY" },
  { value: "1000", label: "Within 1000 LY" },
  { value: "5000", label: "Within 5000 LY" },
  { value: "999999", label: "All (full trail)" },
];
const MAP_COLOR_OPTS = [
  { value: "status", label: "Discovery status" },
  { value: "score", label: "Candidate score" },
  { value: "first", label: "First discovery" },
  { value: "distance", label: "Distance from Sol" },
];

async function drawMap(opts = {}) {
  if (!state.galaxy) state.galaxy = await api("/api/galaxy");
  if (!state.anchors) { try { state.anchors = (await api("/api/lore")).anchors || []; } catch { state.anchors = []; } }
  if (!state.summary) { try { state.summary = await api("/api/summary"); } catch {} }
  galaxyMap.you = state.summary && state.summary.you;         // your ship
  galaxyMap.carrier = state.summary && state.summary.carrier; // your fleet carrier
  galaxyMap.mount();
  if (!$("#map-view").children.length) {
    renderPillGroup("#map-view", MAP_VIEW_OPTS, "tilted");
    renderPillGroup("#map-range", MAP_RANGE_OPTS, "999999");
    renderPillGroup("#map-color", MAP_COLOR_OPTS, "status");
  }
  const range = Number(pillGroupValue("#map-range"));
  const colorBy = pillGroupValue("#map-color");
  const anchors = $("#map-anchors").checked ? state.anchors : [];
  const preserve = galaxyMap._inited && !opts.reframe;
  galaxyMap.setData(state.galaxy, anchors, range, colorBy, preserve);  // sizes the canvas first
  if (!preserve) galaxyMap.applyView(pillGroupValue("#map-view"));     // frame (needs height)
  galaxyMap._inited = true;
}

// Data/appearance toggles keep your view; only the view preset + reset reframe.
wirePillGroup("#map-range", () => drawMap());
wirePillGroup("#map-color", () => drawMap());
$("#map-anchors").addEventListener("change", () => drawMap());
wirePillGroup("#map-view", (v) => { galaxyMap.applyView(v); });
$("#map-reset").addEventListener("click", () => galaxyMap.applyView(pillGroupValue("#map-view")));

// --- combat: engagements dashboard (combat_sessions.py) ---
//
// One card per engagement instead of a 5,000-row log: a hunt at a RES, a
// conflict zone, a ground raid, an Operations site. Newest first; anything
// older than a month before the newest folds into its month. A card's kill
// strip has one tick per kill in order, a tall red one where you died. The
// rail ranks place types, factions and ships by your own Cr/h. Raw events
// appear only inside an expanded card, compacted into runs.
const combatState = {
  data: null, contacts: null, mode: "sessions", open: new Set(), months: new Set(),
  filter: { kind: "all", ship: "", place: "" }, factionsAll: false, placesAll: false,
};

// Ship vs on-foot, purely for the glyph — combat_events.py already tells the
// two apart from Bounty's raw Target.
const SHIP_ICON = "🚀";
const ON_FOOT_ICON = "🥾";

// --- pure helpers (tests/test_combat_session_render.js) ---
const COMBAT_RECENT_DAYS = 30;

// kind -> [label, tag class]
const COMBAT_KIND = {
  hunt: ["Bounty hunting", "good"], cz: ["Conflict zone", "warn"], ax: ["AX", "high"],
  ground: ["On foot", "muted-tag"], ops: ["Operations", "warn"], death: ["Died", "high"],
};

const COMBAT_KIND_LABEL = {
  bounty: "Bounty", combat_bond: "Combat bond", pvp_kill: "PvP kill",
  interdicted: "Interdicted", interdiction: "You interdicted", died: "Died",
};

function combatFilterActive(f) {
  return f.kind !== "all" || !!f.ship || !!f.place;
}

// Every filter chip a fight belongs under: an on-foot conflict zone is both,
// and so is on-foot fighting during an operation.
function combatKinds(s) {
  const kinds = new Set([s.kind]);
  if (s.foot_cz) kinds.add("cz");
  if (s.operation) kinds.add("ops");
  if (s.operation && s.foot_kills) kinds.add("ground");
  return [...kinds];
}

function combatFilterSessions(sessions, f) {
  return (sessions || []).filter((s) => {
    if (f.kind === "deaths") { if (!s.deaths) return false; }
    else if (f.kind !== "all" && !combatKinds(s).includes(f.kind)) return false;
    if (f.ship && s.ship !== f.ship) return false;
    if (f.place && s.place_type !== f.place) return false;
    return true;
  });
}

// Recent sessions stay out; anything older than COMBAT_RECENT_DAYS before
// the newest folds into its month. With a filter on, nothing folds.
function combatFoldMonths(sessions, filtered) {
  if (filtered || !sessions.length) return { recent: sessions, months: [] };
  const newest = new Date(sessions[0].start);
  if (!Number.isFinite(newest.getTime())) return { recent: sessions, months: [] };
  const cut = new Date(newest.getTime() - COMBAT_RECENT_DAYS * 86400000).toISOString().replace(".000Z", "Z");
  const recent = [], months = new Map();
  for (const s of sessions) {
    if ((s.start || "") >= cut) { recent.push(s); continue; }
    const m = (s.start || "unknown").slice(0, 7);
    if (!months.has(m)) months.set(m, []);
    months.get(m).push(s);
  }
  return {
    recent,
    months: [...months.entries()].map(([month, list]) => ({
      month, sessions: list,
      kills: list.reduce((n, s) => n + (s.kills || 0), 0),
      cr: list.reduce((n, s) => n + (s.total_cr || 0), 0),
      deaths: list.reduce((n, s) => n + (s.deaths || 0), 0),
    })),
  };
}

function combatDur(secs) {
  if (!secs || secs < 60) return "<1m";
  const m = Math.round(secs / 60);
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

function combatIsFoot(r) {
  if (r.kind === "bounty") return !!r.on_foot;
  return !!(r.on_foot_state || (r.kind === "combat_bond" && r.settlement));
}

function combatRowDetail(r) {
  if (r.kind === "bounty") return `${r.on_foot ? ON_FOOT_ICON : SHIP_ICON} ${r.target || "unknown target"} · ${(r.total_reward || 0).toLocaleString()} Cr`;
  if (r.kind === "combat_bond") return `${r.thargoid ? `◈ ${r.thargoid}` : r.victim_faction || "unknown faction"} · ${(r.reward || 0).toLocaleString()} Cr`;
  if (r.kind === "pvp_kill") return `${r.victim || "unknown"}${r.combat_rank != null ? ` · rank ${r.combat_rank}` : ""}`;
  if (r.kind === "interdicted") return `by ${r.interdictor || "unknown"}${r.is_player ? " (CMDR)" : ""} · ${r.submitted ? "submitted" : "fought"}`;
  if (r.kind === "interdiction") return `on ${r.interdicted || "unknown"} · ${r.success ? "successful" : "failed"}`;
  if (r.kind === "died") {
    const killers = (r.killer || [])
      .map((k) => k.own_carrier ? "YOUR OWN DAMN CARRIER" : k.name)
      .filter(Boolean).join(", ");
    return [r.ship, killers ? `killed by ${killers}` : ""].filter(Boolean).join(" · ");
  }
  return "";
}

// One tick per event in order: a kill (on foot green, PvP gold), a tall red
// tick for a death, a short amber one for an interdiction. Order, not time:
// a quiet ten minutes would squash a whole fight into one pixel.
const COMBAT_STRIP_MAX = 240;

function combatKillStrip(s) {
  const ev = s.events || [];
  const ticks = [];
  for (const r of ev.slice(0, COMBAT_STRIP_MAX)) {
    let cls;
    if (r.kind === "died") cls = "cb-death";
    else if (r.kind === "interdicted" || r.kind === "interdiction") cls = "cb-int";
    else if (r.kind === "pvp_kill") cls = "cb-pvp";
    // An interceptor kill stands taller than a scout in an AX fight.
    else cls = combatIsFoot(r) ? "cb-foot" : r.thargoid && r.thargoid !== "Scout" ? "cb-kill cb-ix" : "cb-kill";
    const tip = [tsShort(r.timestamp), COMBAT_KIND_LABEL[r.kind] || r.kind, combatRowDetail(r)].filter(Boolean).join(" · ");
    ticks.push(`<span class="cb-tick ${cls}" title="${esc(tip)}"></span>`);
  }
  const more = ev.length > COMBAT_STRIP_MAX ? `<span class="muted cr-notes">+${ev.length - COMBAT_STRIP_MAX} more</span>` : "";
  return `<div class="cr-barcode cb-strip">${ticks.join("")}${more}</div>`;
}

// Consecutive events of the same kind collapse into one line: a 120-kill
// zone reads as a handful of runs, not 120 rows.
function combatEventRuns(events) {
  const runs = [];
  for (const r of events || []) {
    const key = `${r.kind}|${combatIsFoot(r) ? "f" : "s"}`;
    const last = runs[runs.length - 1];
    const cr = r.kind === "bounty" ? (r.total_reward || 0) : r.kind === "combat_bond" ? (r.reward || 0) : 0;
    const what = r.kind === "bounty" ? r.target : r.kind === "combat_bond" ? (r.thargoid ? `◈ ${r.thargoid}` : r.victim_faction) : null;
    if (last && last.key === key && (r.kind === "bounty" || r.kind === "combat_bond")) {
      last.to = r.timestamp; last.count++; last.cr += cr;
      if (what) last.what[what] = (last.what[what] || 0) + 1;
      continue;
    }
    runs.push({ key, kind: r.kind, foot: combatIsFoot(r), from: r.timestamp, to: r.timestamp, count: 1, cr,
      what: what ? { [what]: 1 } : {}, row: r });
  }
  return runs;
}

function combatRunLine(run) {
  const time = run.from === run.to ? tsShort(run.from).slice(11) : `${tsShort(run.from).slice(11)}–${tsShort(run.to).slice(11)}`;
  const label = COMBAT_KIND_LABEL[run.kind] || run.kind;
  if (run.count === 1 && !(run.kind === "bounty" || run.kind === "combat_bond")) {
    return `<div class="mn-run"><span class="muted mn-time">${esc(time)}</span><span class="tag${run.kind === "died" ? " high" : ""}">${esc(label)}</span><span class="muted">${esc(combatRowDetail(run.row))}</span></div>`;
  }
  const what = Object.entries(run.what).sort((a, b) => b[1] - a[1]);
  const top = what.slice(0, 4).map(([k, n]) => (n > 1 ? `${k} ×${n}` : k)).join(", ") + (what.length > 4 ? `, +${what.length - 4} more` : "");
  return `<div class="mn-run"><span class="muted mn-time">${esc(time)}</span><span class="tag">${esc(run.foot ? ON_FOOT_ICON + " " : "")}${esc(label)} ×${esc(run.count)}</span><span class="muted">${esc(top)}${run.cr ? ` · ${esc(crShort(run.cr))} Cr` : ""}</span></div>`;
}

function combatPill(s) {
  if (s.kind === "death") return ["Died", "high"];
  if (s.total_cr) return [`${crShort(s.total_cr)} Cr`, s.deaths ? "warn" : "good"];
  return [`${s.kills} kill${s.kills === 1 ? "" : "s"}`, "muted-tag"];
}

function combatSessionCard(s, open, selected) {
  const [pill, pcls] = combatPill(s);
  if (s.kind === "death") {
    const d = (s.events || [])[0] || {};
    return `<div class="cr-card cb-card cb-died" data-sid="${esc(s.id)}">
      <div class="cr-head">
        <span class="muted">${esc(tsShort(s.start))}</span>
        <span class="cr-place">Died${d.on_foot ? " on foot" : ""}</span>
        ${s.system ? `<span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span>` : ""}
        <span class="tag high cr-pill">${esc(pill)}</span>
      </div>
      <div class="cr-sub">${esc(combatRowDetail(d))}</div>
    </div>`;
  }
  const [kind, kcls] = COMBAT_KIND[s.kind] || [s.kind, ""];
  const kills = [s.ship_kills ? `${s.ship_kills} ship` : "", s.foot_kills ? `${s.foot_kills} on foot` : "",
    s.pvp_kills ? `${s.pvp_kills} CMDR` : ""].filter(Boolean).join(" · ");
  const rate = s.cr_per_h != null ? `${crShort(s.cr_per_h)} Cr/h` : "";
  const bondText = s.turned_in_cr != null ? `${crShort(s.bond_cr)} turned in (${crShort(s.bond_logged_cr)} logged as kill bonds)`
    : `${crShort(s.bond_cr)} ${s.foot_cz ? "logged as kill bonds" : "bonds"}`;
  const money = [s.bounty_cr ? `${crShort(s.bounty_cr)} bounties` : "", s.bond_cr ? bondText : ""].filter(Boolean).join(" + ");
  const zoneTags = s.foot_cz ? ` <span class="tag warn">${esc(COMBAT_KIND.cz[0])}</span>${s.intensity ? ` <span class="tag${s.intensity === "High" ? " warn" : ""}">${esc(s.intensity)} intensity</span>` : ""}` : "";
  const op = s.operation;
  const opTags = op ? `${s.kind === "ops" ? "" : ` <span class="tag warn">${esc(COMBAT_KIND.ops[0])}</span>`}${(op.types || []).map((t) => ` <span class="tag good">${esc(t)}</span>`).join("")}` : "";
  const where = (s.places || []).length > 1 ? ` <span class="muted">+${s.places.length - 1} more</span>` : "";
  const vs = s.side && (s.kind === "cz" || s.kind === "ground")
    ? `for ${s.side}${s.enemy ? ` vs ${s.enemy}` : ""}`
    : (s.thargoids || []).length ? `vs ${s.thargoids.map((t) => `${t.kills} ${t.type}${t.kills === 1 ? "" : "s"}`).join(", ")}`
    : (s.victim_factions || []).length ? `vs ${s.victim_factions.slice(0, 2).map((v) => v.faction).join(", ")}` : "";
  const paid = (s.factions_paid || []).slice(0, 3).map((f) => `${f.faction} ${crShort(f.cr)}`).join(" · ");
  const extras = [s.deaths ? `<span class="cr-owed">died ×${esc(s.deaths)}</span>` : "",
    s.interdicted ? `interdicted ×${esc(s.interdicted)}` : "", s.interdictions ? `you interdicted ×${esc(s.interdictions)}` : ""].filter(Boolean).join(" · ");
  const detail = !open ? "" : `<div class="ms-detail">
      ${(s.targets || []).length ? `<div class="cr-sub">Targets: ${esc(s.targets.map((t) => `${t.target} ×${t.kills}`).join(", "))}</div>` : ""}
      ${(s.places || []).length > 1 ? `<div class="cr-sub">Places: ${esc(s.places.map((p) => `${p.place} ×${p.kills}`).join(", "))}</div>` : ""}
      ${(s.factions_paid || []).length > 3 ? `<div class="cr-sub">Paid by: ${esc(s.factions_paid.map((f) => `${f.faction} ${crShort(f.cr)}`).join(" · "))}</div>` : ""}
      <div class="mn-timeline">${combatEventRuns(s.events).map(combatRunLine).join("")}</div>
      <details class="mn-raw"><summary>All ${esc((s.events || []).length)} events</summary>
        ${(s.events || []).map((r) => `<div class="mn-run"><span class="muted mn-time">${esc(tsShort(r.timestamp).slice(11))}</span><span class="tag${r.kind === "died" ? " high" : ""}">${esc(COMBAT_KIND_LABEL[r.kind] || r.kind)}</span><span class="muted">${esc(combatRowDetail(r))}</span></div>`).join("")}
      </details>
    </div>`;
  return `<div class="cr-card cb-card${selected ? " cr-sel" : ""}" data-sid="${esc(s.id)}">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(s.start))}</span>
      <span class="cr-place">${esc(s.place || "In space")}</span>${where}
      ${s.system ? `<span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span>` : ""}
      <span class="tag ${pcls} cr-pill">${esc(pill)}</span>
    </div>
    <div class="cr-sub"><span class="tag ${kcls}">${esc(kind)}</span>${zoneTags}${opTags} ${esc(combatDur(s.duration_s))} · ${esc(s.kills)} kill${s.kills === 1 ? "" : "s"}${kills && kills !== `${s.kills} ship` ? ` (${esc(kills)})` : ""}${rate ? ` · <b class="cb-rate">${esc(rate)}</b>` : ""}${s.ship ? ` · ${esc(s.ship)}` : ""}</div>
    ${combatKillStrip(s)}
    <div class="cr-sub">${esc([vs, money].filter(Boolean).join(" · "))}${extras ? ` · ${extras}` : ""}</div>
    ${paid && s.kind !== "cz" && !s.foot_cz ? `<div class="cr-sub">Paid by ${esc(paid)}${(s.factions_paid || []).length > 3 ? " …" : ""}</div>` : ""}
    ${detail}
  </div>`;
}

function combatMonthRow(m, open) {
  return `<div class="cr-month" data-month="${esc(m.month)}"><span>${open ? "▾" : "▸"}</span> ${esc(m.month)} · ${esc(m.sessions.length)} engagement${m.sessions.length === 1 ? "" : "s"} · ${esc(m.kills.toLocaleString())} kills${m.cr ? ` · ${esc(crShort(m.cr))} Cr` : ""}${m.deaths ? ` · ${esc(m.deaths)} death${m.deaths === 1 ? "" : "s"}` : ""}</div>`;
}

function combatRateRow(label, sub, rate, top, place = null, on = false) {
  const pct = rate && top ? Math.max(2, Math.round((rate / top) * 100)) : 0;
  return `<div class="cr-place-row${place != null ? ` mn-place${on ? " on" : ""}` : ""}"${place != null ? ` data-place="${esc(place)}"` : ""}>
    <span class="cr-place">${esc(label)}</span>
    <div class="muted">${sub}</div>
    ${rate != null ? `<div class="mn-rate"><span class="mn-ratebar"><span style="width:${pct}%"></span></span><span>${esc(crShort(rate))} Cr/h</span></div>` : ""}
  </div>`;
}
// --- end combat pure helpers ---

function setCombatMode(mode) {
  if (!$(`#combat-modes .nhmode[data-cmode="${mode}"]`)) mode = "sessions";
  combatState.mode = mode;
  $$("#combat-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.cmode === mode));
  $$(".combat-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.cmode !== mode));
  if (mode === "contacts") loadCombatContacts();
  if (mode === "cz") loadConflictZones();
}

function activateCombatTab() {
  if (!activateCombatTab._inited) {
    $$("#combat-modes .nhmode").forEach((b) => b.addEventListener("click", () => setCombatMode(b.dataset.cmode)));
    activateCombatTab._inited = true;
  }
  loadCombat();
  if (combatState.mode === "contacts") loadCombatContacts();
  if (combatState.mode === "cz") loadConflictZones();
}

const COMBAT_CONTACT_KIND_LABEL = {
  pvp_kill: "You killed them", interdicted: "They interdicted you", interdiction: "You interdicted them",
};

async function loadCombatContacts() {
  if (!combatState.contacts) {
    try { combatState.contacts = await api("/api/combat/contacts"); }
    catch { $("#combat-contacts-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const rows = combatState.contacts || [];
  $("#combat-contacts-count").textContent = `${rows.length.toLocaleString()} commanders logged`;
  $("#combat-contacts-list").innerHTML = rows.length ? rows.map((c) => `
    <div class="bio-row">
      <div class="bio-head">
        <span class="system">${esc(c.name)}</span>
        <span class="muted">last seen ${esc(tsShort(c.last_seen))}</span>
      </div>
      <div class="bio-stats">
        <span class="tag">${esc(c.encounter_count)} encounter${c.encounter_count === 1 ? "" : "s"}</span>
        ${c.kills ? `<span class="tag good">${esc(c.kills)} kill${c.kills === 1 ? "" : "s"}</span>` : ""}
        ${c.times_interdicted_you ? `<span class="tag warn">interdicted you ×${esc(c.times_interdicted_you)}</span>` : ""}
        ${c.times_you_interdicted ? `<span class="tag">you interdicted ×${esc(c.times_you_interdicted)}</span>` : ""}
      </div>
      <div class="bio-stats">${c.encounters.map((e) =>
          `<span class="muted">${esc(tsShort(e.timestamp))} — ${esc(COMBAT_CONTACT_KIND_LABEL[e.kind] || e.kind)}</span>`).join("<br>")}</div>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">No confirmed player encounters in your journals yet.</p>`;
}

function renderCombatSummary(d) {
  const k = d.kpis || {};
  const ledgerTip = "Bounty vouchers only, as a running balance per faction: + each bounty, − each cash-in (broker cash-ins grossed back up), and everything you carry is lost when your ship is destroyed. An estimate: the journal never lists the vouchers you hold. Combat bonds can't be tracked this way, since bond cash-ins also pay for zones that log no per-kill bond.";
  $("#combat-summary").innerHTML = `<div class="lo-summary">
    <div title="Bounty vouchers earned, all time. Cr/h is over engagements of 10 minutes or more, bonds included, from the drop into the site (or first kill) to the last event."><span class="sb-big sb-first">${esc(crShort(k.bounty_cr || 0))}</span><span class="sb-cap">Cr in bounties${k.cr_per_h ? ` · ${esc(crShort(k.cr_per_h))} Cr/h overall` : ""}</span></div>
    <div title="Kill bonds from your journals, Thargoid ones included. On-foot conflict zones count what you turned in, where a turn-in can be matched to the zone."><span class="sb-big">${esc(crShort(k.bond_cr || 0))}</span><span class="sb-cap">Cr in combat bonds</span></div>
    <div title="${esc(ledgerTip)}"><span class="sb-big">~${esc(crShort(k.bounty_unclaimed || 0))}</span><span class="sb-cap">Cr bounties still unclaimed · ${esc(crShort(k.bounty_cashed || 0))} cashed${k.bounty_lost_at_death ? ` · ~${esc(crShort(k.bounty_lost_at_death))} lost at death` : ""}</span></div>
    <div title="Bounties, combat bonds and PvP kills: the events the journal writes per kill you're credited for."><span class="sb-big">${esc((k.kills || 0).toLocaleString())}</span><span class="sb-cap">kills · ${esc((k.ship_kills || 0).toLocaleString())} ship · ${esc((k.foot_kills || 0).toLocaleString())} on foot${k.pvp_kills ? ` · ${esc(k.pvp_kills)} CMDR` : ""} · ${esc(k.sessions || 0)} engagements, ${esc(k.hours || 0)} h</span></div>
    <div><span class="sb-big${k.deaths ? " cr-owed" : ""}">${esc(k.deaths || 0)}</span><span class="sb-cap">deaths${k.kd ? ` · ${esc(k.kd)} kills per death` : ""}</span></div>
  </div>
  <div class="mining-commodities">
    ${k.interdicted ? `<span class="tag warn" title="The journal has no 'you escaped' event: this is how often you submitted, not a win/loss record">Interdicted ${esc(k.interdicted)}× · submitted ${esc(k.submitted)}</span>` : ""}
    ${k.interdictions ? `<span class="tag">You interdicted ${esc(k.interdictions)}× · ${esc(k.interdictions_won)} pulled out</span>` : ""}
  </div>`;
}

function renderCombatFilters() {
  const f = combatState.filter;
  const d = combatState.data || {};
  const chip = (value, label) => `<button type="button" class="rmode${f.kind === value ? " on" : ""}" data-cbk="${esc(value)}">${esc(label)}</button>`;
  const present = new Set((d.sessions || []).flatMap(combatKinds));
  const kinds = ["hunt", "cz", "ground", "ops", "ax"].filter((k) => present.has(k));
  const ships = (d.ships || []).map((s) => `<option value="${esc(s.ship)}"${f.ship === s.ship ? " selected" : ""}>${esc(s.ship)} (${esc(s.sessions)})</option>`).join("");
  $("#combat-filters").innerHTML = `
    <div class="route-modes">${chip("all", "All")}${kinds.map((k) => chip(k, k === "ops" ? "Operation fights" : COMBAT_KIND[k][0])).join("")}${present.has("death") || (d.kpis || {}).deaths ? chip("deaths", "Deaths") : ""}</div>
    <select id="combat-ship-filter" class="cr-select"><option value="">Any ship</option>${ships}</select>
    ${f.place ? `<button type="button" class="cr-fchip" id="combat-place-clear">${esc(f.place)} ✕</button>` : ""}`;
  $$("#combat-filters [data-cbk]").forEach((b) => b.addEventListener("click", () => {
    combatState.filter.kind = b.dataset.cbk;
    renderCombatFilters();
    renderCombatSessions();
  }));
  $("#combat-ship-filter").addEventListener("change", (e) => {
    combatState.filter.ship = e.target.value;
    renderCombatSessions();
  });
  const clear = $("#combat-place-clear");
  if (clear) clear.addEventListener("click", () => {
    combatState.filter.place = "";
    renderCombatFilters(); renderCombatSessions(); renderCombatRail();
  });
}

function renderCombatSessions() {
  const all = (combatState.data || {}).sessions || [];
  const filtered = combatFilterActive(combatState.filter);
  const list = combatFilterSessions(all, combatState.filter);
  const { recent, months } = combatFoldMonths(list, filtered);
  const card = (s) => combatSessionCard(s, combatState.open.has(s.id), !!combatState.filter.place && s.place_type === combatState.filter.place);
  const monthHtml = months.map((m) => {
    const open = combatState.months.has(m.month);
    return combatMonthRow(m, open) + (open ? m.sessions.map(card).join("") : "");
  }).join("");
  $("#combat-sessions").innerHTML = list.length ? recent.map(card).join("") + monthHtml
    : `<p class="muted cr-note">${all.length ? "Nothing matches these filters." : "No combat in your journals yet."}</p>`;
  $$("#combat-sessions .cb-card").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system") || e.target.closest("details")) return;
    const id = el.dataset.sid;
    if (combatState.open.has(id)) combatState.open.delete(id); else combatState.open.add(id);
    renderCombatSessions();
  }));
  $$("#combat-sessions .cr-month").forEach((el) => el.addEventListener("click", () => {
    const m = el.dataset.month;
    if (combatState.months.has(m)) combatState.months.delete(m); else combatState.months.add(m);
    renderCombatSessions();
  }));
  wireSystemClicks($("#combat-sessions"));
}

function renderCombatRail() {
  const d = combatState.data || {};
  const places = d.places || [];
  const shownPlaces = combatState.placesAll ? places : places.slice(0, 8);
  const topPlace = Math.max(0, ...places.map((p) => p.cr_per_h || 0));
  const placeHtml = shownPlaces.map((p) => combatRateRow(p.place_type,
    `${esc(p.sessions)} engagement${p.sessions === 1 ? "" : "s"} · ${esc(p.kills.toLocaleString())} kills · ${esc(crShort(p.cr))} Cr · ${esc(p.hours)} h${p.best_system ? ` · best <span class="system" data-system="${esc(p.best_system)}">${esc(p.best_system)}</span>` : ""}${p.cr_per_h == null ? " · not ranked" : ""}`,
    p.cr_per_h, topPlace, p.place_type, combatState.filter.place === p.place_type)).join("");
  const facs = d.factions || [];
  const shownFacs = combatState.factionsAll ? facs : facs.slice(0, 8);
  const topFac = Math.max(0, ...facs.map((f) => f.cr || 0));
  const facHtml = shownFacs.map((f) => `<div class="cr-place-row">
      <span class="cr-place">${esc(f.faction)}</span>
      <div class="muted">${esc(crShort(f.cr))} Cr over ${esc(f.sessions)} engagement${f.sessions === 1 ? "" : "s"}${f.cr_per_h != null ? ` · ${esc(crShort(f.cr_per_h))} Cr/h while they paid` : ""}</div>
      <div class="mn-rate"><span class="mn-ratebar"><span style="width:${topFac ? Math.max(2, Math.round((f.cr / topFac) * 100)) : 0}%"></span></span></div>
    </div>`).join("");
  const ships = d.ships || [];
  const topShip = Math.max(0, ...ships.map((s) => s.cr_per_h || 0));
  const shipHtml = ships.map((s) => combatRateRow(s.ship,
    `${esc(s.kills.toLocaleString())} kills · ${esc(crShort(s.cr))} Cr · ${esc(s.hours)} h${s.deaths ? ` · <span class="cr-owed">${esc(s.deaths)} lost</span>` : ""}`,
    s.cr_per_h, topShip)).join("");
  const lone = d.lone_interdictions || [];
  const cqc = d.cqc || {};
  const cqcRankNames = ["Helpless", "Mostly Helpless", "Amateur", "Semi Professional", "Professional", "Champion", "Hero", "Legend", "Elite"];
  $("#combat-rail").innerHTML = `<div class="cr-panel">
      <div class="cr-ftitle">Best places</div>
      <p class="muted cr-note">Your own Cr/h by kind of place, over engagements of 10 minutes or more. Click one to see only its engagements.</p>
      ${placeHtml || `<p class="muted cr-note">Nothing yet.</p>`}
      ${places.length > 8 ? `<button type="button" class="cr-more" id="combat-places-more">${combatState.placesAll ? "Show fewer" : `Show all ${places.length}`}</button>` : ""}
    </div>
    <div class="cr-panel">
      <div class="cr-ftitle">Who paid you</div>
      <p class="muted cr-note">Bounty shares and combat bonds, by paying faction.</p>
      ${facHtml || `<p class="muted cr-note">Nothing yet.</p>`}
      ${facs.length > 8 ? `<button type="button" class="cr-more" id="combat-facs-more">${combatState.factionsAll ? "Show fewer" : `Show all ${facs.length}`}</button>` : ""}
    </div>
    <div class="cr-panel">
      <div class="cr-ftitle">Ships</div>
      <p class="muted cr-note">The ship you flew for most of each engagement's kills. Lost counts deaths in it during combat.</p>
      ${shipHtml || `<p class="muted cr-note">Nothing yet.</p>`}
    </div>
    ${lone.length ? `<div class="cr-panel">
      <div class="cr-ftitle">Interdictions on the road</div>
      <p class="muted cr-note">Not near any fight you logged.</p>
      ${lone.slice(0, 8).map((r) => `<div class="cr-place-row"><span class="muted">${esc(tsShort(r.timestamp))}</span> <span class="system" data-system="${esc(r.system || "")}">${esc(r.system || "")}</span>
        <div class="muted">${esc(COMBAT_KIND_LABEL[r.kind] || r.kind)} · ${esc(combatRowDetail(r))}</div></div>`).join("")}
    </div>` : ""}
    ${cqc.rank != null ? `<div class="cr-panel">
      <div class="cr-ftitle">CQC</div>
      <div class="muted" title="The journal has no per-match CQC event: a lifetime snapshot, not a history">${esc(cqcRankNames[cqc.rank] || cqc.rank)}${cqc.rank_progress_pct != null ? ` (${esc(cqc.rank_progress_pct)}% to next)` : ""}${cqc.kills != null ? ` · ${esc(cqc.kills)} kills` : ""}${cqc.kd != null ? ` · ${esc(Number(cqc.kd).toFixed(2))} K/D` : ""}${cqc.time_played_s ? ` · ${esc(Math.round(cqc.time_played_s / 60))}m played` : ""}</div>
    </div>` : ""}`;
  $$("#combat-rail .mn-place").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system")) return;
    combatState.filter.place = combatState.filter.place === el.dataset.place ? "" : el.dataset.place;
    renderCombatFilters(); renderCombatSessions(); renderCombatRail();
  }));
  const pm = $("#combat-places-more");
  if (pm) pm.addEventListener("click", () => { combatState.placesAll = !combatState.placesAll; renderCombatRail(); });
  const fm = $("#combat-facs-more");
  if (fm) fm.addEventListener("click", () => { combatState.factionsAll = !combatState.factionsAll; renderCombatRail(); });
  wireSystemClicks($("#combat-rail"));
}

async function loadCombat() {
  if (!combatState.data) {
    try { combatState.data = await api("/api/combat/sessions"); }
    catch { $("#combat-sessions").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`; return; }
  }
  const d = combatState.data;
  renderCombatSummary(d);
  renderCombatFilters();
  renderCombatSessions();
  renderCombatRail();
}

// --- crime: raids, smuggling runs, factions (crime_raids.py) ---
//
// One dashboard instead of a 400-row list: every raid and smuggling run is a
// card, newest first, with anything older than a month folded into its
// month. A raid's barcode shows each crime in order — grey unconfirmed, red
// confirmed — with a line where it went loud. The rail follows the selected
// raid's faction: reputation and influence as sampled on your visits.
const crimeState = {
  data: null, open: new Set(), months: new Set(), faction: null, placesAll: false,
  filter: { kind: "all", outcome: "any", faction: "", era: "all" },
};

const CRIME_TYPE_LABEL = {
  murder: "Murder", assault: "Assault", onFoot_murder: "Murder (on foot)", onFoot_assault: "Assault (on foot)",
  fireInNoFireZone: "Firing in no-fire zone", recklessWeaponsDischarge: "Reckless weapons discharge",
  collidedAtSpeedInNoFireZone: "Collision", collidedAtSpeedInNoFireZone_hulldamage: "Collision (hull damage)",
  dockingMinorTresspass: "Trespass", dockingMajorTresspass: "Trespass (major)",
  interdiction: "Interdiction", dumpingDangerous: "Dumping dangerous cargo",
  onFoot_identityTheft: "Identity theft (profile scan)", onFoot_arcCutterUse: "Arc cutter use",
};

// Fallback for the long tail of types: split the camelCase key into words.
function crimeTypeLabel(t) {
  if (CRIME_TYPE_LABEL[t]) return CRIME_TYPE_LABEL[t];
  const s = (t || "crime").replace(/^onFoot_/, "").replace(/_/g, " ").replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase();
  return (t || "").startsWith("onFoot_") ? `${s} (on foot)` : s;
}

const CRIME_KILLS = new Set(["murder", "onFoot_murder"]);
const CRIME_VICTIM_TAG = {
  cmdr: `<span class="tag high" title="The game marked this victim as a real player">CMDR</span>`,
  authority: `<span class="tag warn" title="System police or ATR">Authority</span>`,
  npc: `<span class="tag muted-tag">NPC</span>`,
};

// Outcome -> [label, tag class, filter group]. "Busted" covers every raid a
// faction confirmed, however it was settled afterwards.
const CRIME_OUTCOME = {
  clean: ["Clean getaway", "good", "clean"],
  busted: ["Busted, still owed", "high", "busted"],
  paid: ["Busted, paid", "warn", "busted"],
  handed_in: ["Handed in", "warn", "busted"],
  died: ["Died", "high", "busted"],
  unverified: ["Session ended", "muted-tag", "other"],
  open: ["Still pending", "muted-tag", "other"],
  legacy: ["Pre-4.5", "muted-tag", "other"],
};

// --- pure helpers (tests/test_crime_render.js) ---
const CRIME_RECENT_DAYS = 30;

function crimeJobs(data) {
  const raids = (data.raids || []).map((r) => ({ ...r, kind: "raid", sort: r.start }));
  const runs = (data.smuggling || []).map((r) => ({ ...r, kind: "smuggling", sort: r.end }));
  return raids.concat(runs).sort((a, b) => (b.sort || "").localeCompare(a.sort || ""));
}

function crimeJobOutcomeGroup(job) {
  if (job.kind === "smuggling") return job.scans ? "busted" : "clean";
  return (CRIME_OUTCOME[job.outcome] || CRIME_OUTCOME.open)[2];
}

function crimeFilterActive(f) {
  return f.kind !== "all" || f.outcome !== "any" || !!f.faction || f.era !== "all";
}

function crimeFilterJobs(jobs, f) {
  return jobs.filter((j) => {
    if (f.kind !== "all" && j.kind !== f.kind) return false;
    if (f.outcome !== "any" && crimeJobOutcomeGroup(j) !== f.outcome) return false;
    if (f.faction && !(j.kind === "raid" && (j.factions || []).includes(f.faction))) return false;
    if (f.era === "45" && j.kind === "raid" && j.era !== "4.5") return false;
    return true;
  });
}

// Recent jobs stay out; anything older than CRIME_RECENT_DAYS before the
// newest one folds into its month. With a filter on, nothing folds.
function crimeGroupJobs(jobs, filtered) {
  if (filtered || !jobs.length) return { recent: jobs, months: [] };
  const newest = new Date(jobs[0].sort);
  if (!Number.isFinite(newest.getTime())) return { recent: jobs, months: [] };
  const cut = new Date(newest.getTime() - CRIME_RECENT_DAYS * 86400000).toISOString();
  const recent = [], months = new Map();
  for (const j of jobs) {
    if ((j.sort || "") >= cut) { recent.push(j); continue; }
    const m = (j.sort || "unknown").slice(0, 7);
    if (!months.has(m)) months.set(m, []);
    months.get(m).push(j);
  }
  return { recent, months: [...months.entries()].map(([month, list]) => ({ month, jobs: list })) };
}

function crimeSecs(s) {
  if (s == null) return "";
  if (s < 90) return `+${Math.round(s)}s`;
  if (s < 5400) return `+${Math.round(s / 60)}m`;
  return `+${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`;
}

// One tick per crime, in journal order. Status is per faction; a crime is
// red if any faction confirmed it.
function crimeTickStatus(c) {
  const st = (c.parts || []).map((p) => p.status);
  if (st.includes("confirmed")) return "confirmed";
  if (st.includes("legacy")) return "legacy";
  if (st.includes("cleared")) return "cleared";
  if (st.includes("lost")) return "lost";
  return "pending";
}

const CRIME_EXIT_LABEL = { supercruise: "supercruise", jump: "jumped out", died: "died", resurrect: "detained",
  session: "logged off", docked: "docked", gap: "went quiet" };

function crimeBarcode(r) {
  const ticks = [];
  (r.crimes || []).forEach((c, i) => {
    if (r.confirmed_at && i === r.confirm_after) {
      ticks.push(`<span class="cr-loud" title="${esc(r.already_wanted ? "Already wanted by this faction: an unpaid bounty from earlier" : r.on_the_spot ? "Confirmed the moment it happened (witnessed)" : `Confirmed ${tsShort(r.confirmed_at)}`)}"></span>`);
    }
    const st = crimeTickStatus(c);
    const cost = (c.bounty || 0) + (c.fine || 0);
    const tip = [tsShort(c.timestamp), crimeTypeLabel(c.crime_type), c.victim, cost ? `${cost.toLocaleString()} Cr` : "", st].filter(Boolean).join(" · ");
    ticks.push(`<span class="cr-tick cr-${st}${CRIME_KILLS.has(c.crime_type) ? " cr-kill" : ""}" title="${esc(tip)}"></span>`);
  });
  if (r.confirmed_at && r.confirm_after >= (r.crimes || []).length) ticks.push(`<span class="cr-loud"></span>`);
  const notes = [];
  if (r.already_wanted) notes.push("already wanted");
  else if (r.on_the_spot) notes.push("confirmed on the spot");
  else if (r.confirmed_at) notes.push(`confirmed ${crimeSecs(r.confirm_s)}`);
  if (r.exit) notes.push(`${CRIME_EXIT_LABEL[r.exit.kind] || r.exit.kind}${r.exit.station ? ` at ${r.exit.station}` : ""} ${crimeSecs(r.exit_s)}`.trim());
  return `<div class="cr-barcode">${ticks.join("")}<span class="muted cr-notes">${esc(notes.join(" · "))}</span></div>`;
}

// What you carried out: the only trace a kill nobody saw leaves.
function crimeLootLine(loot) {
  if (!loot) return "";
  const what = [loot.items ? `${loot.items} stolen item${loot.items === 1 ? "" : "s"}` : "",
    loot.data ? `${loot.data} data` : ""].filter(Boolean).join(" · ");
  const top = (loot.top || []).slice(0, 6).map((t) => `${t.name} ×${t.count}`).join(", ");
  const more = (loot.top || []).length > 6 ? `, +${loot.top.length - 6} more` : "";
  const all = (loot.top || []).map((t) => `${t.name} ×${t.count}${t.data ? " (data)" : ""}`).join("\n");
  return `<div class="cr-sub cr-loot" title="${esc(all)}">Loot: <b>${esc(what)}</b> · ${esc(top + more)}</div>`;
}

function crimeRaidPill(r) {
  const [label, cls] = CRIME_OUTCOME[r.outcome] || CRIME_OUTCOME.open;
  const s = r.settled;
  const pre = r.era === "legacy" && r.outcome !== "legacy" ? "Pre-4.5 · " : "";
  if (!(r.crimes || []).length && r.outcome === "clean") return ["Unseen heist", "good"];
  if (s && (r.outcome === "paid" || r.outcome === "handed_in")) {
    // A payoff covering several raids: show this raid's share; the total is on the settled line.
    const own = s.raids > 1 ? (r.bounty_total || 0) + (r.fine_total || 0) : s.amount;
    return [`${pre}${r.era === "legacy" && r.outcome === "paid" ? "paid" : label} ${crShort(own)}`, cls];
  }
  return [`${pre}${label}`, cls];
}

function crimeRaidCard(r) {
  const [pill, cls] = crimeRaidPill(r);
  const s = r.settled;
  const place = r.settlement || r.station || r.body || "In space";
  const counts = [r.murders ? `${r.murders} murder${r.murders === 1 ? "" : "s"}` : "",
    r.assaults ? `${r.assaults} assault${r.assaults === 1 ? "" : "s"}` : "", r.other ? `${r.other} other` : ""].filter(Boolean).join(" · ");
  const money = [r.bounty_total ? `${r.bounty_total.toLocaleString()} Cr bounty` : "", r.fine_total ? `${r.fine_total.toLocaleString()} Cr fines` : ""].filter(Boolean).join(" + ");
  const lootLine = crimeLootLine(r.loot);
  const versus = (r.crimes || []).length
    ? `vs ${esc((r.factions || []).join(", ") || "unknown")}`
    : `No crimes logged: nobody saw a thing${r.owner ? ` · ${esc(r.owner)}` : ""}`;
  const settled = s ? `${s.how} ${tsShort(s.timestamp)}${s.station ? ` at ${s.station}` : ""}${s.raids > 1 ? ` (covered ${s.raids} raids, ${s.amount.toLocaleString()} Cr)` : ""}` : "";
  const open = crimeState.open.has(r.id);
  return `<div class="cr-card${crimeState.faction && (r.factions || []).includes(crimeState.faction) ? " cr-sel" : ""}" data-job-id="${esc(r.id)}">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(r.start))}</span>
      <span class="cr-place">${esc(place)}</span>
      ${r.system ? `<span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>` : ""}
      <span class="tag ${cls} cr-pill">${esc(pill)}</span>
    </div>
    <div class="cr-sub">${versus}${counts ? ` · ${esc(counts)}` : ""}${money ? ` · ${esc(money)}` : ""}${r.escaped ? ` · <span class="cr-escaped">${esc(r.escaped.toLocaleString())} Cr cleared</span>` : ""}</div>
    ${crimeBarcode(r)}
    ${lootLine}
    ${settled ? `<div class="cr-sub">${esc(settled)}</div>` : ""}
    ${open ? `<div class="ms-detail">${(r.crimes || []).map(crimeRow).join("")}</div>` : ""}
  </div>`;
}

function crimeSmuggleCard(run) {
  const pill = run.scans == null ? ["Scans unknown", "muted-tag"] : run.scans ? [`Scanned ${run.scans}×`, "high"] : ["Unscanned", "good"];
  const kind = [run.black_market ? "black market" : "", run.illegal ? "illegal" : "", run.stolen ? "stolen" : ""].filter(Boolean).join(", ");
  const route = `${run.bought_at && run.bought_at.length ? run.bought_at.join(", ") : "bought: unknown"} → ${run.sold_at || "?"}`;
  return `<div class="cr-card cr-smuggle" data-job-id="${esc(run.id)}">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(run.end))}</span>
      <span class="cr-place">Smuggling · ${esc(run.commodity || "cargo")}</span>
      ${run.sold_system ? `<span class="system" data-system="${esc(run.sold_system)}">${esc(run.sold_system)}</span>` : ""}
      <span class="tag ${pill[1]} cr-pill">${esc(pill[0])}</span>
    </div>
    <div class="cr-sub">${esc((run.count || 0).toLocaleString())} t · ${esc(route)}${kind ? ` · ${esc(kind)}` : ""}</div>
    <div class="cr-sub">sold ${esc(crShort(run.revenue))} − bought ${esc(crShort(run.cost))} = <span class="cr-net">${esc(crShort(run.net))} net</span></div>
  </div>`;
}

function crimeRow(c) {
  const isKill = CRIME_KILLS.has(c.crime_type);
  const victim = c.victim ? `<span class="system">${esc(c.victim)}</span>` : "";
  const who = [c.victim_ship, c.victim_rank, c.victim_faction].filter(Boolean).map(esc).join(" · ");
  const legal = c.victim_legal_status && c.victim_legal_status !== "Clean"
    ? `<span class="tag warn">${esc(c.victim_legal_status)}</span>` : "";
  const cost = [c.bounty ? `${c.bounty.toLocaleString()} Cr bounty` : "", c.fine ? `${c.fine.toLocaleString()} Cr fine` : ""].filter(Boolean).join(" · ");
  const st = crimeTickStatus(c);
  return `<div class="ms-detail-row">
    <span class="muted">${esc(tsShort(c.timestamp))}</span>
    <span class="tag${isKill ? " high" : ""}">${esc(crimeTypeLabel(c.crime_type))}</span>
    ${CRIME_VICTIM_TAG[c.victim_kind] || ""}${victim}${legal}
    ${who ? `<span class="muted">${who}</span>` : ""}
    ${cost ? `<span class="muted">· ${esc(cost)}</span>` : ""}
    <span class="cr-tick cr-${st} cr-inline"></span><span class="muted">${esc(st)}</span>
  </div>`;
}

// Dots where you actually visited, a solid run while a value held across
// visits, faint dashes between changes, and a break where you were away more
// than a week — never a smooth fake trend.
const CRIME_SPARK_DAYS = 30;

function crimeSparkline(points, valueKey, raidTimes, fmt) {
  // The last month of visits (plus the reading before it, as a baseline):
  // a whole year squashes this week's raids into the right-hand edge.
  let pts = (points || []).filter((p) => p[valueKey] != null);
  if (pts.length > 2) {
    const lastT = new Date(pts[pts.length - 1].last_seen || pts[pts.length - 1].timestamp).getTime();
    const cut = lastT - CRIME_SPARK_DAYS * 86400000;
    const i = pts.findIndex((p) => new Date(p.last_seen || p.timestamp).getTime() >= cut);
    pts = pts.slice(Math.max(0, i - 1));
  }
  if (pts.length < 2) {
    const p = pts[0];
    return p ? `<p class="muted cr-note">${esc(fmt(p[valueKey]))} as of ${esc(tsShort(p.last_seen || p.timestamp))}. Visit again to see it move.</p>` : "";
  }
  const W = 260, H = 54, pad = 6;
  const t0 = new Date(pts[0].timestamp).getTime();
  const t1 = Math.max(new Date(pts[pts.length - 1].last_seen || pts[pts.length - 1].timestamp).getTime(), t0 + 1);
  const vals = pts.map((p) => p[valueKey]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (hi - lo < 1) { lo -= 0.5; hi += 0.5; }
  const x = (iso) => (pad + ((new Date(iso).getTime() - t0) / (t1 - t0)) * (W - 2 * pad)).toFixed(1);
  const y = (v) => (pad + (1 - (v - lo) / (hi - lo)) * (H - 2 * pad - 10)).toFixed(1);
  let lines = "", dots = "";
  pts.forEach((p, i) => {
    const px = x(p.timestamp), py = y(p[valueKey]);
    const end = p.last_seen && p.last_seen !== p.timestamp ? x(p.last_seen) : px;
    if (+end > +px) lines += `<line x1="${px}" y1="${py}" x2="${end}" y2="${py}" class="cr-hold"/>`;
    const next = pts[i + 1];
    if (next && (new Date(next.timestamp) - new Date(p.last_seen || p.timestamp)) < 7 * 86400000) {
      lines += `<line x1="${end}" y1="${py}" x2="${x(next.timestamp)}" y2="${y(next[valueKey])}" class="cr-gap"/>`;
    }
    dots += `<circle cx="${px}" cy="${py}" r="2.6" class="cr-dot"><title>${esc(`${tsShort(p.timestamp)}: ${fmt(p[valueKey])}`)}</title></circle>`;
  });
  const marks = (raidTimes || []).filter((t) => t >= pts[0].timestamp)
    .map((t) => `<path d="M${Math.min(+x(t), W - pad)} ${H - 1} l-3 -6 h6 z" class="cr-raidmark"><title>${esc(`Raid ${tsShort(t)}`)}</title></path>`).join("");
  const last = pts[pts.length - 1];
  return `<svg viewBox="0 0 ${W} ${H}" class="cr-spark" role="img"><title>${esc(`${fmt(vals[0])} to ${fmt(vals[vals.length - 1])}`)}</title>${lines}${dots}${marks}</svg>
    <div class="cr-axis muted"><span>${esc(fmt(vals[0]))} · ${esc(tsShort(pts[0].timestamp).slice(0, 10))}</span><span>${esc(fmt(vals[vals.length - 1]))} · ${esc(tsShort(last.last_seen || last.timestamp).slice(0, 10))}</span></div>`;
}

function crimeRepLabel(v) {
  if (v == null) return "unknown";
  if (v >= 90) return "Allied";
  if (v >= 35) return "Friendly";
  if (v >= 4) return "Cordial";
  if (v > -35) return "Neutral";
  if (v > -90) return "Unfriendly";
  return "Hostile";
}

function renderCrimeFaction() {
  const d = crimeState.data || {};
  const facs = d.factions || [];
  const f = facs.find((x) => x.faction === crimeState.faction) || facs[0];
  if (!f) { $("#crime-faction").innerHTML = `<p class="muted cr-note">No faction has a grudge against you yet.</p>`; return; }
  crimeState.faction = f.faction;
  const raidTimes = (d.raids || []).filter((r) => (r.factions || []).includes(f.faction)).map((r) => r.start);
  const rep = f.reputation;
  const repBar = rep == null ? "" : `<div class="cr-repbar"><span class="cr-repzero"></span><span class="cr-repfill ${rep < 0 ? "neg" : ""}" style="${rep < 0 ? `right:50%;width:${-rep / 2}%` : `left:50%;width:${rep / 2}%`}"></span></div>`;
  const inf = (f.influence || []).map((s) => {
    const last = s.points[s.points.length - 1] || {};
    const states = [...(last.active || []).map((x) => `<span class="tag warn">${esc(x)}</span>`),
      ...(last.pending || []).map((x) => `<span class="tag muted-tag" title="Pending">${esc(x)} (pending)</span>`)].join("");
    return `<div class="cr-inf"><div class="muted">Influence in <span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span> ${states}</div>
      ${crimeSparkline(s.points, "influence", raidTimes, (v) => `${v.toFixed(1)}%`)}</div>`;
  }).join("");
  const others = facs.filter((x) => x.faction !== f.faction).slice(0, 10)
    .map((x) => `<button type="button" class="cr-fchip" data-faction="${esc(x.faction)}">${esc(x.faction)} <span class="muted">${esc(x.raids)}</span></button>`).join("");
  $("#crime-faction").innerHTML = `<div class="cr-panel">
    <div class="cr-ftitle">${esc(f.faction)}</div>
    <div class="muted">${esc(f.government || "")}${f.reputation_as_of ? ` · as of ${esc(tsShort(f.reputation_as_of))}` : ""}</div>
    <div class="cr-replabel">Reputation <b>${rep == null ? "?" : esc(Math.round(rep))}</b> · ${esc(crimeRepLabel(rep))}</div>
    ${repBar}
    ${crimeSparkline(f.reputation_history, "value", raidTimes, (v) => `${Math.round(v)}`)}
    ${inf || `<p class="muted cr-note">No influence readings in the systems you raided.</p>`}
    <p class="muted cr-note">Dots are your visits, not BGS ticks; influence moves at the daily tick. ▼ marks a raid.</p>
    <div class="cr-fstats">${esc(f.raids)} raid${f.raids === 1 ? "" : "s"} · ${esc(f.clean)} clean · ${esc(f.busted)} busted since 4.5${f.escaped ? ` · ${esc(crShort(f.escaped))} cleared` : ""}${f.owed ? ` · <span class="cr-owed">${esc(f.owed.toLocaleString())} Cr owed</span>` : ""}</div>
  </div>
  ${others ? `<div class="cr-others"><div class="muted cr-note">Other factions you've crossed</div>${others}</div>` : ""}`;
  wireSystemClicks($("#crime-faction"));
  $$("#crime-faction .cr-fchip").forEach((b) => b.addEventListener("click", () => {
    crimeState.faction = b.dataset.faction;
    renderCrimeFaction();
    renderCrimeJobs();
  }));
}

function renderCrimePlaces() {
  const rows = (crimeState.data || {}).places || [];
  const shown = crimeState.placesAll ? rows : rows.slice(0, 10);
  const day = (iso) => esc(tsShort(iso).slice(0, 10));
  $("#crime-places").innerHTML = `<div class="cr-panel"><div class="cr-ftitle">Places</div>
    ${shown.map((p) => p.kind === "market"
      ? `<div class="cr-place-row"><span class="cr-place">${esc(p.place || "?")}</span> <span class="system" data-system="${esc(p.system)}">${esc(p.system || "")}</span>
          <div class="muted">${esc(p.sales)} smuggling sale${p.sales === 1 ? "" : "s"} · ${esc(crShort(p.net))} net · last ${day(p.last)}</div></div>`
      : `<div class="cr-place-row"><span class="cr-place">${esc(p.place)}</span> <span class="system" data-system="${esc(p.system)}">${esc(p.system || "")}</span>
          <div class="muted">${esc(p.raids)} raid${p.raids === 1 ? "" : "s"}${p.clean ? ` · ${esc(p.clean)} clean` : ""}${p.busted ? ` · ${esc(p.busted)} busted` : ""} · last ${day(p.last)}${p.reputation != null ? ` · ${esc(p.faction)} ${esc(Math.round(p.reputation))}` : ""}${p.owed ? ` · <span class="cr-owed">${esc(p.owed.toLocaleString())} owed</span>` : ""}${(p.states || []).length ? ` · ${esc(p.states.join(", "))}` : ""}</div></div>`).join("")}
    ${rows.length > 10 ? `<button type="button" class="cr-more" id="crime-places-more">${crimeState.placesAll ? "Show fewer" : `Show all ${rows.length}`}</button>` : ""}
  </div>`;
  wireSystemClicks($("#crime-places"));
  const more = $("#crime-places-more");
  if (more) more.addEventListener("click", () => { crimeState.placesAll = !crimeState.placesAll; renderCrimePlaces(); });
}

function renderCrimeSummary(d) {
  const k = d.kpis || {}, t = d.totals || {}, life = d.lifetime;
  const owedBy = Object.entries(k.owed_by_faction || {}).map(([f, v]) => `${f}: ${(v.bounty + v.fine).toLocaleString()} Cr`).join("\n");
  const game = life && life.escaped_crimes != null
    ? `The game's own count, as of ${tsShort(life.as_of)} login: ${life.escaped_crimes} crimes${life.escaped_bounties != null ? `, ${life.escaped_bounties.toLocaleString()} Cr` : ""}.` : "";
  $("#crime-summary").innerHTML = `<div class="lo-summary">
    <div title="${esc(owedBy || "Confirmed since 4.5 and not yet paid off. Older bounties expired without a journal event, so they're not counted.")}"><span class="sb-big${k.owed ? " cr-owed" : ""}">${esc(crShort(k.owed || 0))}</span><span class="sb-cap">Cr owed now (tracked since 4.5)</span></div>
    <div title="${esc(`Unconfirmed when you left. The clear itself isn't journalled, so this is worked out. ${game}`)}"><span class="sb-big sb-first">${esc(crShort(k.escaped || 0))}</span><span class="sb-cap">Cr got away with · ${esc(k.escaped_count || 0)} crimes · ${esc(k.clean_raids || 0)} of ${esc(k.raids_45 || 0)} raids clean</span></div>
    ${life && life.escaped_crimes != null ? `<div title="From the game's lifetime Statistics, written at login: unconfirmed crimes you left the scene with. It only updates when you log in."><span class="sb-big">${esc(life.escaped_crimes)}</span><span class="sb-cap">game's own got-away count · ${esc(life.escaped_bounties != null ? crShort(life.escaped_bounties) + " Cr · " : "")}as of ${esc(tsShort(life.as_of))} login</span></div>` : ""}
    <div><span class="sb-big">${esc(crShort(k.paid || 0))}</span><span class="sb-cap">Cr paid since 4.5 · ${esc(k.paid_count || 0)} payoff${k.paid_count === 1 ? "" : "s"}</span></div>
    <div><span class="sb-big">${esc(crShort(k.smuggling_net || 0))}</span><span class="sb-cap">Cr smuggling net · ${esc(k.smuggling_runs || 0)} runs · ${esc(k.smuggling_scanned || 0)} scanned</span></div>
    <div><span class="sb-big">${(t.count || 0).toLocaleString()}</span><span class="sb-cap">crimes all time · ${(t.murders || 0).toLocaleString()} murders${t.pvp_murders ? ` (${esc(t.pvp_murders)} CMDR)` : ""} · ${esc(crShort(t.bounty_total || 0))} Cr bounties</span></div>
  </div>`;
}

function renderCrimeFilters() {
  const f = crimeState.filter;
  const chip = (group, value, label) => `<button type="button" class="rmode${f[group] === value ? " on" : ""}" data-crf="${group}" data-crv="${esc(value)}">${esc(label)}</button>`;
  const facs = ((crimeState.data || {}).factions || []).map((x) => `<option value="${esc(x.faction)}"${f.faction === x.faction ? " selected" : ""}>${esc(x.faction)} (${esc(x.raids)})</option>`).join("");
  $("#crime-filters").innerHTML = `
    <div class="route-modes">${chip("kind", "all", "All")}${chip("kind", "raid", "Raids")}${chip("kind", "smuggling", "Smuggling")}</div>
    <div class="route-modes">${chip("outcome", "any", "Any outcome")}${chip("outcome", "clean", "Clean")}${chip("outcome", "busted", "Busted")}</div>
    <div class="route-modes">${chip("era", "all", "All time")}${chip("era", "45", "Since 4.5")}</div>
    <select id="crime-faction-filter" class="cr-select"><option value="">Any faction</option>${facs}</select>`;
  $$("#crime-filters [data-crf]").forEach((b) => b.addEventListener("click", () => {
    crimeState.filter[b.dataset.crf] = b.dataset.crv;
    renderCrimeFilters();
    renderCrimeJobs();
  }));
  $("#crime-faction-filter").addEventListener("change", (e) => {
    crimeState.filter.faction = e.target.value;
    if (e.target.value) { crimeState.faction = e.target.value; renderCrimeFaction(); }
    renderCrimeJobs();
  });
}

function renderCrimeJobs() {
  const all = crimeJobs(crimeState.data || {});
  const filtered = crimeFilterActive(crimeState.filter);
  const jobs = crimeFilterJobs(all, crimeState.filter);
  const { recent, months } = crimeGroupJobs(jobs, filtered);
  const card = (j) => (j.kind === "smuggling" ? crimeSmuggleCard(j) : crimeRaidCard(j));
  const monthHtml = months.map(({ month, jobs: list }) => {
    const open = crimeState.months.has(month);
    const bounty = list.filter((j) => j.kind === "raid").reduce((s, r) => s + (r.bounty_total || 0) + (r.fine_total || 0), 0);
    return `<div class="cr-month" data-month="${esc(month)}"><span>${open ? "▾" : "▸"}</span> ${esc(month)} · ${esc(list.length)} job${list.length === 1 ? "" : "s"}${bounty ? ` · ${esc(crShort(bounty))} Cr` : ""}</div>
      ${open ? list.map(card).join("") : ""}`;
  }).join("");
  $("#crime-jobs").innerHTML = jobs.length ? recent.map(card).join("") + monthHtml
    : `<p class="muted cr-note">${all.length ? "Nothing matches these filters." : "A clean record. No crimes or smuggling in your journals."}</p>`;
  $$("#crime-jobs .cr-card").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system")) return;
    const job = all.find((j) => j.id === el.dataset.jobId);
    if (!job || job.kind !== "raid") return;
    if (crimeState.open.has(job.id)) crimeState.open.delete(job.id); else crimeState.open.add(job.id);
    if (job.factions && job.factions.length) { crimeState.faction = job.factions[0]; renderCrimeFaction(); }
    renderCrimeJobs();
  }));
  $$("#crime-jobs .cr-month").forEach((el) => el.addEventListener("click", () => {
    const m = el.dataset.month;
    if (crimeState.months.has(m)) crimeState.months.delete(m); else crimeState.months.add(m);
    renderCrimeJobs();
  }));
  wireSystemClicks($("#crime-jobs"));
}

function activateCrimeTab() {
  loadCrime();
}

async function loadCrime() {
  if (!crimeState.data) {
    try { crimeState.data = await api("/api/crime"); }
    catch { $("#crime-jobs").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`; return; }
  }
  const d = crimeState.data;
  if (!crimeState.faction) {
    const newest = (d.raids || [])[0];
    crimeState.faction = (newest && newest.factions && newest.factions[0]) || null;
  }
  renderCrimeSummary(d);
  renderCrimeFilters();
  renderCrimeJobs();
  renderCrimeFaction();
  renderCrimePlaces();
}

// --- colonisation: construction depots, your deliveries, your claims ---
//
// colonisation_scoring.py does the sums; this only lays them out. A project
// is one depot (MarketID) — renamed depots keep their old names as aliases.
const colState = { data: null, cand: null, plan: null, planNotes: [], slotsOpen: false, catalogue: null, mode: "builds", open: new Set(),
  planView: (() => { try { return localStorage.getItem("col-plan-view") || "system"; } catch { return "system"; } })() };

const colEsc = esc;
const COL_SITE_LABEL = { primary: "Primary port", orbital: "Orbital", surface: "Surface", station: "Station", unknown: "" };

function colLoads(tonnes, cap) {
  if (!cap || !tonnes) return "";
  const n = Math.ceil(tonnes / cap);
  return `${n.toLocaleString()} load${n === 1 ? "" : "s"}`;
}

function colBar(frac) {
  const pct = Math.max(0, Math.min(1, frac || 0)) * 100;
  return `<div class="rank-bar-track col-bar"><div class="rank-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>`;
}

function colResourceTable(p, cap) {
  if (!p.resources.length) return `<p class="muted">No depot snapshot — open the construction screen once to log what it needs.</p>`;
  const rows = p.resources.map((r) => `<tr>
    <td>${colEsc(r.name)}</td>
    <td class="num">${r.required == null ? "–" : r.required.toLocaleString()}</td>
    <td class="num">${r.remaining == null ? "–" : (r.remaining ? `<b>${r.remaining.toLocaleString()}</b>` : "✓")}</td>
    <td class="num muted">${esc(r.remaining ? colLoads(r.remaining, cap) : "")}</td>
    <td class="num">${r.mine ? r.mine.toLocaleString() : ""}</td>
  </tr>`).join("");
  return `<table class="data-table col-res"><thead><tr>
    <th>Commodity</th><th class="num">Required</th><th class="num">Remaining</th><th class="num">${cap ? `@ ${esc(cap)} t` : ""}</th><th class="num">You delivered</th>
  </tr></thead><tbody>${rows}</tbody></table>`;
}

function colProjectRow(p, cap) {
  const open = colState.open.has(p.market_id);
  const statusTag = p.status === "complete" ? `<span class="tag">Complete</span>`
    : p.status === "failed" ? `<span class="tag warn">Failed</span>` : `<span class="tag high">In progress</span>`;
  return `<div class="bio-row ms-row" data-col-market="${esc(p.market_id)}">
    <div class="bio-head">
      <span class="system">${colEsc(p.name)}</span>
      ${p.system ? `<span class="system region-tag" data-system="${colEsc(p.system)}">${colEsc(p.system)}</span>` : ""}
      ${COL_SITE_LABEL[p.site_kind] ? `<span class="tag">${esc(COL_SITE_LABEL[p.site_kind])}</span>` : ""}
      ${p.guess ? `<span class="tag" title="From the depot's total tonnage${p.guess.exact ? " (exact match)" : " (near match)"}${esc(p.guess.facilities.length > 1 ? ": one of " + p.guess.facilities.length + " facilities that weigh the same" : "")}">${colEsc(p.guess.label)}</span>` : ""}
      ${statusTag}
    </div>
    ${p.progress != null ? colBar(p.progress) : ""}
    <div class="bio-stats">
      ${p.progress != null ? `<span>${(p.progress * 100).toFixed(1)}%</span>` : ""}
      ${p.remaining ? `<span class="tag warn">${p.remaining.toLocaleString()} t to go${cap ? ` · ${esc(colLoads(p.remaining, cap))}` : ""}</span>` : ""}
      ${p.mine ? `<span class="muted">you: ${p.mine.toLocaleString()} t${p.share != null ? ` (${(p.share * 100).toFixed(0)}% of delivered)` : ""} in ${esc(p.deliveries)} deliver${p.deliveries === 1 ? "y" : "ies"}</span>` : ""}
      ${p.others ? `<span class="muted" title="The depot's delivered total less your own drop-offs, as of the last time you opened its screen. Your journal can't say who — only how much.">others (squad etc.): ${p.others.toLocaleString()} t</span>` : ""}
      ${p.earned ? `<span class="muted">${p.earned.toLocaleString()} Cr paid</span>` : ""}
      ${p.became && p.became.station_type ? `<span class="muted">built as ${colEsc(p.became.station_type)}</span>` : ""}
      ${p.aliases.length ? `<span class="muted">was ${p.aliases.map(colEsc).join(", ")}</span>` : ""}
      <span class="muted">last ${esc(tsShort(p.last_seen))}</span>
    </div>
    ${open ? `<div class="ms-detail">${colResourceTable(p, cap)}</div>` : ""}
  </div>`;
}

function renderColSummary(d) {
  const t = d.totals || {};
  const top = (d.commodities || []).slice(0, 4).map((c) => `${colEsc(c.name)} ${c.amount.toLocaleString()} t`).join(" · ");
  $("#col-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${(t.delivered || 0).toLocaleString()} t</span><span class="sb-cap">delivered in ${(t.deliveries || 0).toLocaleString()} drop-offs</span></div>
    <div><span class="sb-big">${esc(t.projects || 0)}</span><span class="sb-cap">builds supplied · ${esc(t.completed || 0)} complete · ${esc(t.active || 0)} in progress</span></div>
    <div><span class="sb-big">${(t.earned || 0).toLocaleString()}</span><span class="sb-cap">Cr paid for deliveries</span></div>
    ${top ? `<div><span class="sb-cap col-top">Most hauled: ${top}</span></div>` : ""}
  </div>`;
}

// Trade dividends: your cut of trade at your colonies' markets, cashed with
// the Local Administrative Contact (colonisation_markets.dividends).
function colDividends(d) {
  const dv = d.dividends;
  if (!dv || !dv.count) return "";
  const last = dv.payouts[0];
  const tip = dv.payouts.map((p) => `${tsShort(p.timestamp)}: ${p.amount.toLocaleString()} Cr${p.station ? ` at ${p.station}` : ""}`).join("\n");
  return `<div class="lo-summary"><div title="${colEsc(tip)}"><span class="sb-big sb-first">${dv.total.toLocaleString()}</span><span class="sb-cap">Cr trade dividends cashed since ${esc(tsShort(dv.since))} · ${esc(dv.count)} payout${dv.count === 1 ? "" : "s"} · last ${last.amount.toLocaleString()} Cr ${esc(tsShort(last.timestamp))}</span></div></div>`;
}

function renderColClaims(d) {
  const claims = d.claims || [];
  $("#col-claims").innerHTML = colDividends(d) + (claims.length ? `<h3>Your claims</h3>` + claims.map((c) => `<div class="bio-row">
    <div class="bio-head">
      <span class="system region-tag" data-system="${colEsc(c.system)}">${colEsc(c.system)}</span>
      <span class="tag${c.status === "active" ? " high" : c.status === "expired" ? " warn" : ""}">${colEsc(c.status)}</span>
      <span class="muted">claimed ${esc(tsShort(c.claimed_at))}</span>
      ${c.beacon_at ? `<span class="muted">beacon ${esc(tsShort(c.beacon_at))}</span>` : `<span class="muted">no beacon logged</span>`}
      ${c.status === "active" && c.days_left != null ? `<span class="tag warn">${c.days_left.toFixed(1)} days left for the primary port</span>` : ""}
    </div></div>`).join("") : "");
}

function renderColBuilds() {
  const d = colState.data || {};
  const cap = d.cargo_capacity;
  const projs = d.projects || [];
  $("#col-builds").innerHTML = projs.length
    ? `<h3>Builds you've supplied</h3>` + projs.map((p) => colProjectRow(p, cap)).join("")
    : `<p class="muted" style="padding:0.6rem">No construction depots in your journals yet — dock at a Colonisation Ship or construction site and open its screen.</p>`;
  $$("#col-builds .ms-row").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".region-tag")) return;
    const id = Number(el.dataset.colMarket);
    if (colState.open.has(id)) colState.open.delete(id);
    else colState.open.add(id);
    renderColBuilds();
  }));
}

// Candidates: colonisation_finder.rank() over your own scans. Checks are
// one EDSM sphere + one Spansh dump each, and only ever from the button.
const COL_CHECK_LABEL = {
  claimable: ["Claimable", " good"], claimed: ["Claimed / building", " warn"],
  populated: ["Populated", " warn"], "out-of-range": ["Out of range", " warn"],
  unknown: ["Unknown", ""], unchecked: ["Not checked", ""],
};
const COL_CAND_LIMIT = 150;

function colCandFiltered() {
  const d = colState.cand || {};
  const range = $("#col-f-range").checked, key = $("#col-f-key").checked, land = $("#col-f-land").checked;
  const maxDist = parseFloat($("#col-f-dist").value);
  return (d.candidates || []).filter((c) => {
    if (range && !c.near_populated) return false;
    if (key && !c.tags.some((t) => /ELW|Water|Ammonia/.test(t))) return false;
    if (land && !c.tags.some((t) => /landable/.test(t))) return false;
    if (!Number.isNaN(maxDist) && (c.dist == null || c.dist > maxDist)) return false;
    return true;
  });
}

function colCheckBadge(chk) {
  if (!chk) return "";
  const [label, cls] = COL_CHECK_LABEL[chk.status] || [chk.status, ""];
  const near = chk.nearest_populated ? ` — ${chk.nearest_populated.system} ${(+chk.nearest_populated.dist).toFixed(1)} ly` : "";
  return `<span class="tag${esc(cls)}" title="Checked ${esc(tsShort(chk.checked_at))}${colEsc(near)}">${esc(label)}</span>`;
}

function colCandRow(c, idx) {
  const open = colState.open.has(`cand:${c.system}`);
  const chk = (colState.cand.checks || {})[c.system];
  const detail = !open ? "" : `<div class="ms-detail">
    <div class="ms-detail-row"><span class="muted">Score:</span> ${c.breakdown.map((b) => `<span class="tag${b.points < 0 ? " warn" : ""}">${colEsc(b.label)} ${b.points > 0 ? "+" : ""}${esc(b.points)}</span>`).join(" ")}</div>
    ${c.economies.length ? `<div class="ms-detail-row"><span class="muted">Economies a colony port could take on:</span> ${c.economies.map((e) => `<span class="tag">${colEsc(e)}</span>`).join(" ")}</div>` : ""}
    ${c.highlights.length ? `<div class="ms-detail-row"><span class="muted">Strong-link spots:</span> ${c.highlights.map((h) => `${colEsc(h.body)} <span class="muted">(${colEsc(h.note)})</span>`).join(", ")}</div>` : ""}
    ${c.flags.length ? `<div class="ms-detail-row"><span class="muted">Watch out:</span> ${c.flags.map((f) => `<span class="tag warn">${colEsc(f)}</span>`).join(" ")}</div>` : ""}
    ${chk && chk.stations && chk.stations.length ? `<div class="ms-detail-row"><span class="muted">Already there:</span> ${chk.stations.map((s) => `${colEsc(s.name)} <span class="muted">(${colEsc(s.type)})</span>`).join(", ")}</div>` : ""}
    ${chk && chk.nearest_populated ? `<div class="ms-detail-row"><span class="muted">Nearest populated (EDSM):</span> ${colEsc(chk.nearest_populated.system)} ${(+chk.nearest_populated.dist).toFixed(2)} ly · ${esc(chk.populated_in_range)} populated within 15 ly</div>` : ""}
  </div>`;
  return `<div class="bio-row ms-row" data-col-cand="${colEsc(c.system)}">
    <div class="bio-head">
      <span class="sb-big col-score">${Math.round(c.score)}</span>
      <span class="system region-tag" data-system="${colEsc(c.system)}">${colEsc(c.system)}</span>
      ${c.dist != null ? `<span class="muted">${c.dist.toLocaleString()} ly</span>` : ""}
      ${c.tags.map((t) => `<span class="tag">${colEsc(t)}</span>`).join("")}
      ${colCheckBadge(chk)}
      <span class="col-actions">
        <button type="button" class="btn-link col-plan" data-col-plan="${colEsc(c.system)}" title="Lay out a colony here">Plan</button>
        <button type="button" class="btn-link col-check" data-col-check="${colEsc(c.system)}" title="Ask EDSM + Spansh: populated? claimed? anything populated within 15 ly?">${chk ? "Re-check" : "Check"}</button>
      </span>
    </div>
    <div class="bio-stats">
      ${c.near_populated ? `<span>near ${colEsc(c.near_populated.system)} (${esc(c.near_populated.dist)} ly)</span>` : `<span class="muted">no populated system you've visited within 15 ly</span>`}
      <span class="muted">${esc(c.body_count)} bodies${c.fully_fss ? "" : " · partial scan"}</span>
      ${c.region ? `<span class="muted">${colEsc(c.region)}</span>` : ""}
    </div>
    ${detail}
  </div>`;
}

function renderColCandidates() {
  if (!colState.cand) return;
  const rows = colCandFiltered();
  $("#col-cand-count").textContent = `${rows.length.toLocaleString()} of ${(colState.cand.candidates || []).length.toLocaleString()} systems${rows.length > COL_CAND_LIMIT ? ` · showing top ${COL_CAND_LIMIT}` : ""}`;
  $("#col-candidates").innerHTML = rows.length
    ? rows.slice(0, COL_CAND_LIMIT).map(colCandRow).join("")
    : `<p class="muted" style="padding:0.6rem">Nothing matches — try clearing a filter. Only unpopulated systems you've scanned at least one planet in are listed.</p>`;
  $$("#col-candidates .ms-row").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".region-tag, button")) return;
    const k = `cand:${el.dataset.colCand}`;
    if (colState.open.has(k)) colState.open.delete(k);
    else colState.open.add(k);
    renderColCandidates();
  }));
  $$("#col-candidates .col-check").forEach((b) => b.addEventListener("click", () => colRunCheck(b.dataset.colCheck, b)));
  $$("#col-candidates .col-plan").forEach((b) => b.addEventListener("click", () => colOpenPlan(b.dataset.colPlan)));
}

async function colRunCheck(system, btn) {
  const had = (colState.cand.checks || {})[system];
  btn.disabled = true;
  btn.textContent = "Checking…";
  try {
    const r = await api(`/api/colonisation/check?system=${encodeURIComponent(system)}&${had ? "refresh" : "fetch"}=1`);
    colState.cand.checks = { ...(colState.cand.checks || {}), [system]: r };
  } catch {
    btn.textContent = "Failed — retry";
    btn.disabled = false;
    return;
  }
  colState.open.add(`cand:${system}`);
  renderColCandidates();
}

async function loadColCandidates() {
  if (!colState.cand) {
    try { colState.cand = await api("/api/colonisation/candidates"); }
    catch { $("#col-candidates").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  renderColCandidates();
}

// Planner: one saved plan per system (colonisation_plans.py); every edit is
// a PUT and the server sends back the whole forecast (colonisation_model.py).
// Sites tick themselves off from your journal (tracked builds in the system)
// or the "built" box; the materials tally is what's still to deliver.
const COL_SCORE_LABEL = { pop: "Population", mpop: "Max pop", sec: "Security", tech: "Tech", wealth: "Wealth", sol: "Standard of living", dev: "Development" };
const COL_EFFECT_SHORT = { pop: "Pop", mpop: "Max pop", sec: "Security", tech: "Tech", wealth: "Wealth", sol: "SoL", dev: "Dev" };
const COL_CAT_LABEL = { port: "Ports", installation: "Orbital installations", settlement: "Settlements", hub: "Surface hubs" };
const COL_GOALS = { max: "Max the system (population, bulk goods, services)", balanced: "Balanced", population: "Population", wealth: "Wealth", tech: "Tech", security: "Security", markets: "Markets (most commodities)" };
const COL_PRIMARY = { t3: "Ocellus (T3, ~243k t — squad)", t2: "Coriolis (T2, ~70k t)", outpost: "Outpost (T1, ~22k t)" };

async function colLoadCatalogue() {
  if (!colState.catalogue) colState.catalogue = await api("/api/colonisation/facilities");
  return colState.catalogue;
}

// Saved plans: every plan with its progress, plus deleted ones (restorable
// from history). Plans live in userdata/ with per-change history and daily
// backups — colonisation_plans.py.
function colRenderPlans(rows) {
  const live = rows.filter((r) => !r.deleted), gone = rows.filter((r) => r.deleted);
  const row = (r) => `<div class="bio-row col-plan-card">
    <div class="bio-head">
      <span class="system">${colEsc(r.system)}</span>
      <span class="tag">${esc(r.built)} of ${esc(r.sites)} built</span>
      ${r.ports.length ? `<span class="muted">${r.ports.map(colEsc).join(" · ")}</span>` : ""}
      <span class="col-actions">
        <button type="button" class="btn-link" data-col-open="${colEsc(r.system)}">Open</button>
        <button type="button" class="btn-link" data-col-export="${colEsc(r.system)}" title="Download this plan as a JSON file">Export</button>
        <button type="button" class="btn-link" data-col-delete="${colEsc(r.system)}" title="Delete — it stays in history and can be restored">Delete</button>
      </span>
    </div>
    ${colBar(r.sites ? r.built / r.sites : 0)}
    <div class="bio-stats">
      ${r.next ? `<span>Next: <b>${colEsc(r.next.facility_name)}</b>${r.next.body ? ` on ${colEsc(r.next.body)}` : ""}</span>` : `<span class="tag good">complete</span>`}
      <span class="muted">${(r.remaining || 0).toLocaleString()} t to haul</span>
      <span class="muted">saved ${esc(tsShort(r.updated_at))} · ${esc(r.history)} earlier version${r.history === 1 ? "" : "s"}${r.snapshots ? ` · ${esc(r.snapshots)} snapshot${r.snapshots === 1 ? "" : "s"}` : ""}</span>
    </div>
  </div>`;
  $("#col-plans").innerHTML = `<div class="col-plans-head">
      <h3>Saved plans</h3>
      <span class="col-actions">
        <a class="btn-link" href="/api/colonisation/plans/export" title="Every plan and its history in one file">Export all</a>
        <label class="btn-link col-import" title="Load plans from an export file">Import… <input type="file" id="col-import-file" accept=".json,application/json" hidden></label>
      </span>
    </div>
    <p class="muted col-plans-note">Kept in <code>raxxla-hunter/userdata/</code> (git-ignored): every change saves the version it replaces, so generating, reordering, restoring and deleting can all be undone — open a plan and use <b>History</b>. The file is also backed up daily.</p>
    ${live.length ? live.map(row).join("") : `<p class="muted">No plans yet — pick a system below, or Plan one from Candidates.</p>`}
    ${gone.length ? `<details class="col-deleted"><summary>Deleted plans (${gone.length})</summary>${gone.map((r) => `<div class="ms-detail-row">
        <span class="system">${colEsc(r.system)}</span> <span class="muted">${esc(r.sites)} sites · deleted ${esc(tsShort(r.deleted_at))}</span>
        <button type="button" class="btn-link" data-col-undelete="${colEsc(r.system)}">Restore</button></div>`).join("")}</details>` : ""}`;

  $$("#col-plans [data-col-open]").forEach((b) => b.addEventListener("click", () => colOpenPlan(b.dataset.colOpen)));
  $$("#col-plans [data-col-export]").forEach((b) => b.addEventListener("click", async () => {
    const d = await api(`/api/colonisation/plan/${encodeURIComponent(b.dataset.colExport)}`);
    const blob = new Blob([JSON.stringify({ kind: "raxxla-hunter colonisation plans", exported_at: new Date().toISOString(), plans: { [d.plan.system]: d.plan } }, null, 1)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `colonisation-plan-${d.plan.system.replace(/[^\w-]+/g, "_")}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  }));
  $$("#col-plans [data-col-delete]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(`Delete the plan for ${b.dataset.colDelete}? It's kept in history — Restore it from "Deleted plans".`)) return;
    await api(`/api/colonisation/plan/${encodeURIComponent(b.dataset.colDelete)}`, { method: "DELETE" });
    if (colState.plan && colState.plan.plan.system === b.dataset.colDelete) { colState.plan = null; $("#col-planner").innerHTML = ""; }
    colFillPlanSystems();
  }));
  $$("#col-plans [data-col-undelete]").forEach((b) => b.addEventListener("click", async () => {
    const hist = await api(`/api/colonisation/plan/${encodeURIComponent(b.dataset.colUndelete)}/history`);
    if (!hist.length) return;
    await api(`/api/colonisation/plan/${encodeURIComponent(b.dataset.colUndelete)}/restore`, colJson("POST", { id: hist[0].id }));
    colOpenPlan(b.dataset.colUndelete);
  }));
  const file = $("#col-import-file");
  if (file) file.addEventListener("change", async () => {
    const f = file.files[0];
    if (!f) return;
    let doc;
    try { doc = JSON.parse(await f.text()); } catch { alert("That file isn't JSON."); return; }
    const systems = Object.keys(doc.plans || (doc.system ? { [doc.system]: 1 } : {}));
    if (!systems.length) { alert("That file has no colonisation plans in it."); return; }
    if (!confirm(`Import ${systems.length} plan${systems.length === 1 ? "" : "s"} (${systems.join(", ")})? Any plan it replaces is kept in that system's history.`)) return;
    try {
      const r = await api("/api/colonisation/plans/import", colJson("POST", doc));
      colFillPlanSystems();
      if (r.imported.length === 1) colOpenPlan(r.imported[0]);
    } catch (e) { alert(`Import failed: ${e.message}`); }
  });
}

async function colRenderHistory(system) {
  const box = $("#col-history-list");
  if (!box) return;
  let hist = [];
  try { hist = await api(`/api/colonisation/plan/${encodeURIComponent(system)}/history`); } catch { /* none */ }
  box.innerHTML = hist.length ? hist.map((h) => `<div class="ms-detail-row">
      ${h.label ? `<span class="tag good">📌 ${colEsc(h.label)}</span>` : `<span class="muted">${h.reason === "deleted" ? "deleted" : `before ${colEsc(h.reason)}`}</span>`}
      <span class="muted">${esc(tsShort(h.at))} · ${esc(h.sites)} sites</span>
      <button type="button" class="btn-link" data-col-restore="${esc(h.id)}">Restore</button>
    </div>`).join("") : `<p class="muted">No earlier versions yet — every change from now on is kept here.</p>`;
  $$("#col-history-list [data-col-restore]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Make this version current? The current plan is kept in history too.")) return;
    try {
      colState.plan = await api(`/api/colonisation/plan/${encodeURIComponent(system)}/restore`, colJson("POST", { id: +b.dataset.colRestore }));
    } catch (e) { alert(`Restore failed: ${e.message}`); return; }
    renderColPlanner();
    colFillPlanSystems();
  }));
}

async function colFillPlanSystems() {
  const opts = new Set();
  try {
    const rows = await api("/api/colonisation/plans");
    rows.filter((p) => !p.deleted).forEach((p) => opts.add(p.system));
    colRenderPlans(rows);
  } catch { /* none yet */ }
  ((colState.data || {}).projects || []).forEach((p) => p.system && opts.add(p.system));
  ((colState.cand || {}).candidates || []).filter((c) => c.near_populated).slice(0, 60).forEach((c) => opts.add(c.system));
  $("#col-plan-systems").innerHTML = [...opts].map((s) => `<option value="${colEsc(s)}"></option>`).join("");
}

// ---------------------------------------------------------------------------
// Architect pay — the weekly SYSTEM ARCHITECT PAYMENT, learned from your own
// systems (colonisation_architect.py). The game never journals it, so each
// week's message is typed in as a reading; the score only moves at the weekly
// tick, so each reading prices what finished since the last one.
// ---------------------------------------------------------------------------
async function colLoadArchitect(system) {
  try {
    colState.architect = await api(`/api/colonisation/architect/${encodeURIComponent(system)}`);
  } catch { colState.architect = null; }
  renderColArchitect();
}

function colLastThursday() {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 3) % 7));   // Thursday = 4
  return d.toISOString().slice(0, 10);
}

function colArchitectEstimate(est, label) {
  if (!est) return "";
  const unk = est.unknown || [];
  const pay = est.weekly_cr != null ? `≈ ${est.weekly_cr.toLocaleString()} Cr/week` : "";
  const more = unk.length
    ? ` <span class="muted" title="${esc(unk.join("\n"))}">+ ${unk.length} facility type${unk.length === 1 ? "" : "s"} not priced yet</span>`
    : "";
  return `<div><span class="sb-big">${esc(est.score)}${unk.length ? "+" : ""}</span><span class="sb-cap">${esc(label)} ${esc(pay)}${more}</span></div>`;
}

function renderColArchitect() {
  const host = $("#col-architect");
  const a = colState.architect;
  const st = colState.plan;
  if (!host || !a || !st || a.system !== st.plan.system) { if (host) host.innerHTML = ""; return; }
  // Live refreshes (every journal write while you play) re-render the whole
  // planner; the form's draft lives in colState so a half-typed payment survives.
  const draft = colState.archDraft && colState.archDraft.system === a.system ? colState.archDraft : null;
  const latest = a.latest, rate = a.rate, L = a.learned || { types: {}, combos: [], conflicts: [], equations: 0 };
  const pinned = Object.values(L.types).filter((t) => t.points != null).sort((x, y) => y.points - x.points);
  const happy = rate && rate.happiness_seen.length && rate.happiness_seen.every((h) => h === 0)
    ? " · every reading so far at 0% happiness" : "";
  const summary = latest ? `<div class="lo-summary">
      <div><span class="sb-big sb-first">${esc(latest.score)}</span><span class="sb-cap">score at the ${esc(latest.date)} tick</span></div>
      <div><span class="sb-big">${a.weekly_cr != null ? esc(a.weekly_cr.toLocaleString()) : "—"}</span><span class="sb-cap">Cr per week</span></div>
      ${rate ? `<div><span class="sb-big">${esc(Math.round(rate.cr_per_point).toLocaleString())}</span><span class="sb-cap">Cr per point (${esc(rate.readings)} reading${rate.readings === 1 ? "" : "s"}${esc(happy)})</span></div>` : ""}
      ${colArchitectEstimate(a.next, `at the next tick (${a.next_tick})`)}
      ${colArchitectEstimate(a.plan, `when the plan's finished (${(a.plan || {}).sites_left || 0} sites left)`)}
      <div><span class="sb-big">${esc((a.paid_to_date || 0).toLocaleString())}</span><span class="sb-cap">Cr logged so far</span></div>
    </div>` : `<p class="muted">No payments logged for this system yet. Copy this system's line from the weekly <b>SYSTEM ARCHITECT PAYMENT</b> inbox message (or its Score from My Colonies) below.</p>`;
  const pending = a.pending.length
    ? `<div class="ms-detail-row"><span class="muted">Finished since the last tick, not in the score yet:</span> ${a.pending.map((p) => `<span class="tag" title="${esc(p.name)} · finished ${esc(tsShort(p.completed_at))}">${esc(p.label)}</span>`).join(" ")}</div>` : "";
  const near = a.near_tick.length
    ? `<div class="ms-detail-row col-site-warn">Finished within 6 h of a tick, so it may have landed either side: ${a.near_tick.map((p) => esc(p.name || p.label)).join(", ")}</div>` : "";
  const learned = pinned.length || L.combos.length
    ? `<div class="ms-detail-row"><span class="muted">Points learned (${esc(L.equations)} reading${L.equations === 1 ? "" : "s"}):</span>
        ${pinned.map((t) => `<span class="tag good">${esc(t.label)} ${esc(t.points)}</span>`).join(" ")}
        ${L.combos.map((c) => `<span class="tag" title="Known together, not yet apart">${esc(c.labels.join(" + "))} = ${esc(c.points)}</span>`).join(" ")}</div>`
    : latest ? `<div class="ms-detail-row muted">No facility priced on its own yet — each Thursday's reading prices whatever finished that week, so a few weeks of mixed builds fill this in.</div>` : "";
  const conflicts = L.conflicts.length
    ? `<div class="ms-detail-row col-site-warn">${L.conflicts.map(esc).join("; ")} — check the readings (or a site ticked built that isn't).</div>` : "";
  const readings = a.readings.length
    ? `<div class="ms-detail-row"><span class="muted">Readings:</span> ${a.readings.slice().reverse().map((r) => `<span class="tag">${esc(r.date)} · ${esc(r.score)}${r.payout != null ? ` · ${esc(r.payout.toLocaleString())} Cr` : ""}${r.happiness != null ? ` · ${esc(r.happiness)}%` : ""} <button type="button" class="btn-link" data-arch-del="${esc(r.date)}" title="Delete this reading">×</button></span>`).join(" ")}</div>` : "";
  host.innerHTML = `<div class="col-architect">
    <h3>Architect pay <span class="muted" style="font-weight:normal;font-size:0.8em">— weekly, from the payment message; the game doesn't log it</span></h3>
    ${summary}${pending}${near}${learned}${conflicts}${readings}
    <div class="filter-row">
      <label title="The Thursday tick this payment is for. The message itself is dated the day you first log in after the tick, so it can be later.">Tick (Thursday) <input type="date" id="arch-date" value="${esc(colLastThursday())}"></label>
      <label>Score <input type="number" id="arch-score" step="0.01" min="0" style="width:6em"></label>
      <label>Happiness % <input type="number" id="arch-happy" step="1" min="0" max="100" style="width:4.5em" value="0"></label>
      <label>Cr <input type="text" id="arch-pay" placeholder="991,817" style="width:8em"></label>
      <button type="button" class="btn-link" id="arch-add">Log payment</button>
      <span class="muted" id="arch-msg"></span>
    </div>
  </div>`;
  const fields = ["arch-date", "arch-score", "arch-happy", "arch-pay"];
  if (draft) {
    fields.forEach((id) => { if (draft[id] != null) $(`#${id}`).value = draft[id]; });
    $("#arch-msg").textContent = draft.msg || "";
  }
  const saveDraft = () => {
    colState.archDraft = { system: a.system, msg: $("#arch-msg").textContent };
    fields.forEach((id) => { colState.archDraft[id] = $(`#${id}`).value; });
  };
  fields.forEach((id) => $(`#${id}`).addEventListener("input", saveDraft));
  $("#arch-add").addEventListener("click", async () => {
    const body = { date: $("#arch-date").value, score: $("#arch-score").value,
                   happiness: $("#arch-happy").value, payout: $("#arch-pay").value };
    const r = await fetch(`/api/colonisation/architect/${encodeURIComponent(a.system)}/reading`, colJson("POST", body));
    const d = await r.json().catch(() => ({}));
    if (!r.ok) { $("#arch-msg").textContent = d.error || `HTTP ${r.status}`; saveDraft(); return; }
    colState.architect = d;
    colState.archDraft = { system: a.system, msg: `Logged the ${body.date} reading.` };   // fresh form
    renderColArchitect();
  });
  host.querySelectorAll("[data-arch-del]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(`Delete the ${b.dataset.archDel} reading?`)) return;
    const r = await fetch(`/api/colonisation/architect/${encodeURIComponent(a.system)}/reading/${encodeURIComponent(b.dataset.archDel)}`, { method: "DELETE" });
    if (r.ok) { colState.architect = await r.json(); renderColArchitect(); }
  }));
}

async function colOpenPlan(system) {
  system = (system || "").trim();
  if (!system) return;
  setColMode("planner");
  $("#col-plan-system").value = system;
  colState.planNotes = [];
  await colLoadCatalogue();
  try { colState.plan = await api(`/api/colonisation/plan/${encodeURIComponent(system)}`); }
  catch { $("#col-planner").innerHTML = `<p class="muted">Couldn't load that plan.</p>`; return; }
  // The server answers with the journal's spelling ("hip 14480" -> "HIP 14480").
  system = colState.plan.plan.system;
  $("#col-plan-system").value = system;
  renderColPlanner();
  colLoadArchitect(system);
}

const colJson = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

async function colSavePlan(changes, suggest = false) {
  const p = colState.plan;
  const body = { sites: p.plan.sites, slots: p.plan.slots || {}, slot_totals: p.plan.slot_totals || {}, options: p.plan.options, ...changes };
  if (suggest) body._reason = "suggest order";
  const path = `/api/colonisation/plan/${encodeURIComponent(p.plan.system)}`;
  try {
    if (suggest) body.sites = (await api(`${path}/suggest`, colJson("POST", body))).plan.sites;
    colState.plan = await api(path, colJson("PUT", body));
    colFillPlanSystems();
  } catch (e) {
    $("#col-plan-saved").textContent = `Save failed: ${e.message}`;
    return;
  }
  renderColPlanner();
}

async function colGenerate() {
  const st = colState.plan;
  const keeping = $("#col-gen-keep") && $("#col-gen-keep").checked;
  if (st.plan.sites.length && !confirm(keeping
      ? `Re-plan ${st.plan.system} around the sites already built or under way? Everything else is replaced (the current plan goes to History).`
      : `Replace the ${st.plan.sites.length}-site plan for ${st.plan.system} with a generated layout? The current plan goes to History; journal builds re-match by themselves.`)) return;
  const options = {
    goal: $("#col-gen-goal").value, primary: $("#col-gen-primary").value,
    extra_t3: +$("#col-gen-t3").value, max_sites: +$("#col-gen-max").value, dodec: $("#col-gen-dodec").checked,
    asteroid: $("#col-gen-asteroid").checked, large_pads: $("#col-gen-lpad").checked, keep_ports: $("#col-gen-keepports").checked,
  };
  const btn = $("#col-gen");
  btn.disabled = true; btn.textContent = "Working…";
  try {
    const keep_built = !!($("#col-gen-keep") && $("#col-gen-keep").checked);
    const g = await api(`/api/colonisation/plan/${encodeURIComponent(st.plan.system)}/generate`, colJson("POST", { options, keep_built }));
    colState.planNotes = g.notes || [];
    await colSavePlan({ sites: g.plan.sites, options: g.plan.options, _reason: "generate" });
  } catch (e) {
    btn.disabled = false; btn.textContent = "Generate layout";
    $("#col-plan-saved").textContent = `Generate failed: ${e.message}`;
  }
}

// The site limit to offer: what you last generated with, else every
// construction site the game says the system has, else 30.
function colDefaultMaxSites(plan) {
  const t = plan.slot_totals || {};
  const all = (t.orbital || 0) + (t.surface || 0);
  if ((plan.options || {}).max_sites && !(all && plan.options.max_sites === 30)) return plan.options.max_sites;
  return all ? Math.min(80, all) : 30;
}

function colBodyLabel(b) {
  const bits = [b.class, b.landable ? (b.too_hot ? `landable but too hot (${Math.round(b.temperature_k)} K)` : "landable") : "", b.rings ? (b.reserve ? `rings (${b.reserve.replace("Resources", "")})` : "rings") : "",
    b.bio ? `bio ${b.bio}` : "", b.geo ? `geo ${b.geo}` : "", b.terraformable ? "terraformable" : "", b.volcanism ? "volcanic" : ""].filter(Boolean);
  return `${b.short} — ${bits.join(", ")}${b.dist_ls != null ? ` · ${Math.round(b.dist_ls).toLocaleString()} ls` : ""}`;
}

function colFacilityOptions(primaryOnly) {
  const facs = colState.catalogue.facilities.filter((f) => !primaryOnly || f.primary_ok);
  return Object.entries(COL_CAT_LABEL).map(([cat, label]) => {
    const opts = facs.filter((f) => f.category === cat).map((f) =>
      `<option value="${esc(f.id)}">T${esc(f.tier)} · ${colEsc(f.name)} (${esc(f.location)}${f.needs.t2 ? `, −${esc(f.needs.t2)} T2` : ""}${f.needs.t3 ? `, −${esc(f.needs.t3)} T3` : ""}${f.gives.t2 ? `, +${esc(f.gives.t2)} T2` : ""}${f.gives.t3 ? `, +${esc(f.gives.t3)} T3` : ""})</option>`).join("");
    return opts ? `<optgroup label="${esc(label)}">${opts}</optgroup>` : "";
  }).join("");
}

function colPts(c) {
  return [c.t2 ? `${c.t2} T2` : "", c.t3 ? `${c.t3} T3` : ""].filter(Boolean).join(" + ") || "—";
}

function colEffectChips(eff) {
  return Object.entries(eff).map(([k, v]) => `<span class="tag${v < 0 ? " warn" : " good"}">${v > 0 ? "+" : ""}${+v.toFixed(2)} ${esc(COL_EFFECT_SHORT[k] || k)}</span>`).join(" ");
}

function colStateCell(r) {
  if (r.state === "built") {
    const j = r.journal;
    const where = j ? (j.became ? `${colEsc(j.became.name)}` : colEsc(j.name)) : "";
    return `<span class="tag good" title="${j ? "From your journal" : "Ticked by hand"}">✓ Built</span>${where ? ` <span class="muted">${where}</span>` : ""}`;
  }
  if (r.state === "building") {
    const j = r.journal;
    const split = j.mine || j.others ? `<div class="muted col-split">you ${(j.mine || 0).toLocaleString()} t${j.others ? ` · others ${j.others.toLocaleString()} t` : ""}</div>` : "";
    return `<span class="tag high">Building ${Math.round((j.progress || 0) * 100)}%</span> <span class="muted">${colEsc(j.name)}</span>${split}`;
  }
  return `<span class="muted">planned</span>`;
}

// One material for a site: green once what you hold covers it, amber with
// have / need while part-collected (holdings are shared down the build
// order server-side, so earlier sites claim them first).
function colNeedChip(c) {
  const have = c.have || 0;
  if (have >= c.amount) return `<span class="tag good" title="Collected">✓ ${colEsc(c.name)} ${c.amount.toLocaleString()}</span>`;
  if (have > 0) return `<span class="tag warn" title="${(c.amount - have).toLocaleString()} t still to collect">${colEsc(c.name)} ${have.toLocaleString()} / ${c.amount.toLocaleString()}</span>`;
  return `<span class="tag col-need-none">${colEsc(c.name)} ${c.amount.toLocaleString()}</span>`;
}

// One build-order row on one line: icons for what it is, its points and its
// effects; the reasoning and the bill sit in the hover box and the click-open
// detail. Bodies are moved in the System view.
function colSiteRows(r, i, n) {
  const open = colState.open.has(`site:${r.uid}`);
  const bal = (v) => `<span class="${v < 0 ? "col-neg" : ""}">${esc(v)}</span>`;
  const main = `<tr class="col-site-row ${r.warnings.length ? "col-warn" : ""} ${r.state === "built" ? "col-done" : ""}" data-col-site="${colEsc(r.uid)}" data-col-tip="${colEsc(r.uid)}">
    <td class="num">${esc(i + 1)}</td>
    <td><div class="col-o-fac">${colGlyph(r.category, r.location, r.tier, colGlyphColor(r.category, r.economy))}
      <span class="col-o-name">${colEconDot(r)}${r.primary ? `<span class="tag high">Primary</span>` : ""}<span>${colEsc(r.facility_name)}</span>${r.warnings.length ? `<span class="col-o-warn" title="${colEsc(r.warnings.join("\n"))}">⚠</span>` : ""}</span></div></td>
    <td>${r.body_short ? `<span class="col-o-body">${colEsc(r.body_short)}</span>` : `<span class="muted">—</span>`}</td>
    <td>${colStateCell(r)}</td>
    <td><span class="col-o-pts">${r.primary ? `<span class="muted">free</span>` : ""}${colCoins(r.cost, r.gives)}${r.escalated ? `<span class="tag warn" title="Escalated: each T2/T3 port after your first two non-primary ones costs more">↑</span>` : ""}</span></td>
    <td class="col-o-bal" title="Points left after this site: T2 / T3">${bal(r.balance.t2)} / ${bal(r.balance.t3)}</td>
    <td><span class="col-o-fx">${colFxIcons(r.effects, 4)}</span></td>
    <td class="num">${r.arx ? `<span class="tag good">ARX</span>` : r.remaining ? r.remaining.toLocaleString() : "—"}</td>
    <td class="col-site-ctl">
      <label title="Tick when built (journal builds tick themselves)"><input type="checkbox" data-col-built="${esc(i)}" ${r.status === "built" ? "checked" : ""}> built</label>
      ${r.facility === "dodec" ? `<label title="Bought with ARX instead of hauled — takes it off the haul. Its tier points still count: the ARX ticket replaces the haul, not the T3."><input type="checkbox" data-col-arx="${esc(i)}" ${r.arx ? "checked" : ""}> ARX</label>` : ""}
      <button type="button" class="btn-link" data-col-up="${esc(i)}" ${i === 0 ? "disabled" : ""} title="Move earlier">↑</button>
      <button type="button" class="btn-link" data-col-down="${esc(i)}" ${i === n - 1 ? "disabled" : ""} title="Move later">↓</button>
      <button type="button" class="btn-link" data-col-del="${esc(i)}" title="Remove">✕</button>
    </td>
  </tr>`;
  if (!open) return main;
  return main + `<tr class="col-site-detail"><td></td><td colspan="8">
    ${r.why ? `<div class="ms-detail-row col-why">${colEsc(r.why)}</div>` : ""}
    ${r.warnings.length ? `<div class="ms-detail-row col-site-warn">${r.warnings.map(colEsc).join("<br>")}</div>` : ""}
    <div class="ms-detail-row"><span class="muted">Adds:</span> ${colEffectChips(r.effects) || `<span class="muted">no score effect</span>`}
      ${r.economy && r.economy !== "colony" ? `<span class="muted">· economy</span> <span class="tag">${colEsc(r.economy)}</span>` : r.economy === "colony" ? `<span class="muted">· economy from its body</span>` : ""}</div>
    ${r.unlocks.length ? `<div class="ms-detail-row"><span class="muted">Unlocks:</span> ${r.unlocks.map((u) => `<span class="tag">${colEsc(u)}</span>`).join(" ")}</div>` : ""}
    ${r.strong_unlocks && r.strong_unlocks.length && !r.strong_linked ? `<div class="ms-detail-row"><span class="muted">Would unlock with a port on the same body:</span> ${r.strong_unlocks.map((u) => `<span class="tag col-need-none">${colEsc(u)}</span>`).join(" ")}</div>` : ""}
    ${r.enables && r.enables.length ? `<div class="ms-detail-row"><span class="muted">Lets you build:</span> ${r.enables.map(colEsc).join(", ")}</div>` : ""}
    ${r.need.length ? `<div class="ms-detail-row col-need"><span class="muted">${r.state === "building" ? "Still needed (from the depot):" : "Materials:"}</span>
      ${r.remaining ? `<span class="muted">collected ${(r.collected || 0).toLocaleString()} of ${r.remaining.toLocaleString()} t</span>` : ""}
      ${r.need.map(colNeedChip).join(" ")}</div>` : ""}
  </td></tr>`;
}

// Materials: what the next unbuilt site needs, what you're already holding
// for it (ship exact; carriers counted from your starting point — see
// colonisation_stock.py), and everything still to deliver after it.
function colMaterials(fc) {
  const haul = fc.haul, stock = fc.stock || { carriers: [] };
  if (!haul.buy_list.length) return "";
  const since = stock.counting_since;
  const pct = haul.next_needed ? haul.next_collected / haul.next_needed : 0;
  const carriers = stock.carriers.map((c) => {
    return `<span class="muted" title="${colEsc(c.name || "")}. The game's CarrierStats cargo figure (${esc(tsShort(c.reported_at))}) is one lump: tritium, other goods and anything else stored aboard all count, so it's an upper bound, not a check on these numbers.">${colEsc(c.callsign)} (${c.kind === "own" ? "yours" : "squadron"}): ${c.tracked_total.toLocaleString()} t of construction goods counted${c.reported_total != null ? ` · ${c.reported_total.toLocaleString()} t aboard in all` : ""}</span>`;
  }).join(" · ");
  const sellers = (fc.local_markets || {}).sellers || {};
  const rows = haul.buy_list.map((c) => {
    const by = (c.have_by || []).map((b) => `${b.where}: ${b.count.toLocaleString()}`).join("\n") || "none held";
    const here = sellers[c.key] || [];
    const hereTag = here.length ? ` <span class="tag ${here[0].freshness === "fresh" ? "good" : "warn"}" title="${colEsc(here.map((s) => `${s.station}: ${s.supply.toLocaleString()} @ ${(s.buy || 0).toLocaleString()} Cr (${s.freshness})`).join("\n"))}">buy here</span>` : "";
    const done = c.next && c.have >= c.next;
    return `<tr class="${done ? "col-have-done" : ""}">
      <td>${colEsc(c.name)}${hereTag}</td>
      <td class="num">${c.next ? c.next.toLocaleString() : ""}</td>
      <td class="num col-have" title="${colEsc(by)}">${c.have ? c.have.toLocaleString() : "—"}${c.have_by && c.have_by.length > 1 ? ` <span class="muted">(${c.have_by.length})</span>` : ""}</td>
      <td class="num">${c.next ? (done ? "✓" : `<b>${c.short_next.toLocaleString()}</b>`) : ""}</td>
      <td class="num">${c.amount.toLocaleString()}</td>
      <td class="num muted">${esc(c.short_next ? colLoads(c.short_next, haul.cargo_capacity) : "")}</td>
      <td>${stock.carriers.length && since ? `<button type="button" class="btn-link col-setcount" data-col-count="${colEsc(c.key)}" title="Correct what a carrier holds right now (read it off the game)">✎</button>` : ""}</td>
    </tr>${colState.countEdit === c.key ? colCountEditor(c, stock.carriers) : ""}`;
  }).join("");
  return `<h3>Materials</h3>
    <div class="col-milestones">
      <div class="rank-bar-head"><span>Collected for <b>${colEsc(haul.next_site || "the next site")}</b>: ${haul.next_collected.toLocaleString()} of ${haul.next_needed.toLocaleString()} t (${Math.round(pct * 100)}%)</span>
      <span class="muted">${since ? `counting carrier moves since ${esc(tsShort(since))}` : "carriers not counted yet"}</span></div>
      ${colBar(pct)}
      <div class="filter-row col-stock-ctl">
        ${since ? `<button type="button" class="btn-link" id="col-stock-restart" title="Treat every carrier as empty of these commodities from now on">Restart count</button><button type="button" class="btn-link" id="col-stock-stop">Stop counting</button>`
                : `<button type="button" class="btn-link" id="col-stock-start" title="Every carrier counts as empty of these commodities now; your transfers and trades there are added from here on">Start counting carrier deliveries</button>`}
        ${carriers}
      </div>
      <p class="muted col-stock-note">Ship hold is exact. Carriers only see <em>your</em> transfers and trades — another commander buying from or selling into a carrier never reaches your journal — so they count from your starting point; ✎ sets what a carrier really holds of a commodity (read it off the game) and counting carries on from there. Hover <b>Have</b> for where it is.</p>
    </div>
    <table class="data-table col-res"><thead><tr><th>Commodity</th><th class="num">Next site needs</th><th class="num">Have</th><th class="num">Still short</th><th class="num">All remaining</th><th class="num">${haul.cargo_capacity ? `@ ${esc(haul.cargo_capacity)} t` : ""}</th><th></th></tr></thead><tbody>${rows}</tbody></table>`;
}

// One labelled box per carrier, pre-filled with its current count; Save only
// sends the boxes you changed. (It used to prompt carrier after carrier, and
// a number typed for one landed on the squadron carrier too.)
function colCountEditor(c, carriers) {
  const cur = (where) => ((c.have_by || []).find((b) => b.where === where) || {}).count || 0;
  return `<tr class="col-count-edit"><td colspan="7">
    <span class="muted">What's aboard right now — ${colEsc(c.name)}:</span>
    ${carriers.map((k) => `<label class="col-count-box">${colEsc(k.callsign)} <span class="muted">(${k.kind === "own" ? "yours" : "squadron"})</span>
      <input type="number" min="0" max="100000" data-col-count-carrier="${esc(k.id)}" data-col-count-was="${esc(cur(k.callsign))}" value="${esc(cur(k.callsign))}"></label>`).join("")}
    <button type="button" class="btn-link" id="col-count-save" data-col-count-key="${colEsc(c.key)}">Save</button>
    <button type="button" class="btn-link" id="col-count-cancel">Cancel</button>
  </td></tr>`;
}

async function colStock(path, opts) {
  try { await api(path, opts); } catch (e) { $("#col-plan-saved").textContent = `Couldn't update the count: ${e.message}`; return; }
  colOpenPlan(colState.plan.plan.system);
}

// Market forecast: which construction commodities each port should sell,
// from its estimated economies (shares at or above the catalogue's
// market_min in the calibrated economy_model) and DaftMav's produced-by table.
// Market forecast: each port's construction goods from its estimated economy
// mix, in bulk (producing weight 1.0+: on sale at ~95% of real colony ports,
// deep) or as a trickle (below it: on sale at 15-30%, ~30x shallower), with
// stock estimated from the producing weight and the system's population —
// all learned from real stations (data/market_model.json).
const colTons = (n) => n == null ? "" : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : `${n}`;

function colMarketsPanel(fc) {
  const mk = fc.markets;
  if (!mk || !fc.economies.ports.length) return "";
  const nm = (k) => colEsc((fc.commodity_names || {})[k] || k);
  const open = colState.marketsOpen ? "open" : "";
  const best = mk.best || {};
  // Bulk goods with their expected stock; trickles only counted (hover for them).
  const stockTags = (p) => {
    const all = Object.entries(p.stock || {});
    const bulk = all.filter(([, s]) => s.kind === "bulk").sort((a, b) => (b[1].est || 0) - (a[1].est || 0));
    const trickle = all.filter(([, s]) => s.kind !== "bulk").map(([k]) => (fc.commodity_names || {})[k] || k);
    return bulk.map(([k, s]) => `<span class="tag ${best[k] && best[k].port === p.name && best[k].body === p.body ? "good" : ""}" title="In bulk · producing weight ${esc(s.w)}${s.est != null ? ` · ~${s.est.toLocaleString()} t expected` : ""}${best[k] && best[k].port === p.name && best[k].body === p.body ? " · the best place in the system to buy it" : ""}">${esc(nm(k))}${s.est != null ? ` ~${esc(colTons(s.est))}` : ""}</span>`).join(" ")
      + (trickle.length ? ` <span class="muted" title="${colEsc(trickle.join(", "))}">+ ${trickle.length} as a trickle</span>` : "");
  };
  return `<details class="col-markets" ${esc(open)}><summary>Markets (estimate): <b>${esc(mk.count)} of ${esc(mk.of)}</b> construction commodities in bulk · <b>${(mk.bulk_orbital || []).length}</b> at orbital large-pad ports${(mk.trickle || []).length ? ` · ${mk.trickle.length} only as a trickle` : ""}${mk.haul_covered_pct != null ? ` · <b>${esc(mk.haul_covered_pct)}%</b> of the tonnage still to haul` : ""}</summary>
    <p class="muted col-plans-note">Learned from ${colEsc(((fc.market_model || {})._source) || "real colony ports")}: a good is sold <b>in bulk</b> once its producing economies reach 1.0 in a port's mix (95% of real stations), and only as a <b>trickle</b> below that (15–30% of stations, about 30× less). Stock grows with the producing weight and, more slowly, with population. Estimates use this system's population; hover a good for its numbers. <span class="tag good">Green</span> marks the best place in the system to buy that good (bulk, orbital large pad first). Compare with <b>Your markets</b> for what's really there.</p>
    ${fc.economies.ports.map((p) => `<div class="ms-detail-row"><span class="muted">${colEsc(p.name)}${p.body ? ` @ ${colEsc(p.body)}` : ""} ${colPadBadge(p.pad)} ${p.location === "orbital" ? "orbital" : "surface"}:</span>
      ${Object.keys(p.stock || {}).length ? stockTags(p) : `<span class="muted">none of the construction goods</span>`}</div>`).join("")}
    ${mk.missing.length ? `<div class="ms-detail-row"><span class="muted">Not in bulk anywhere here:</span> ${mk.missing.map((m) => `<span class="tag col-need-none" title="Made by ${colEsc(m.made_by.join(", "))}${(mk.trickle || []).includes(m.key) ? " — a trickle only" : ""}">${colEsc(m.name)}</span>`).join(" ")}</div>` : `<div class="ms-detail-row"><span class="tag good">Every construction commodity is in bulk somewhere in this system</span></div>`}
    ${mk.conditional.length ? `<p class="muted col-plans-note">${esc(mk.conditional.map(nm).join(", "))} only appear under some faction governments: real stations with the right economy sell them in bulk only 15–22% of the time.</p>` : ""}
  </details>`;
}

// Your colony faction's state at your last dock: Boom / Expansion lift what
// stations pay for mined goods (real stations: platinum's best prices under
// Boom run ~4.5x its median). Quiet when the state lifts nothing.
function colFactionAlert(fc) {
  const f = fc.faction_state;
  if (!f) return "";
  if (!f.lifts.length) return `<div class="ms-detail-row muted">${colEsc(f.faction)}: ${f.state === "None" ? "no state" : colEsc(f.state)} at your last dock (${esc(tsShort(f.at))}) — mined-goods prices normal.</div>`;
  return `<div class="col-faction-alert"><b>${colEsc(f.faction)} is in ${colEsc(f.state)}</b> <span class="muted">(seen ${esc(tsShort(f.at))} at ${colEsc(f.station)})</span> — stations under ${colEsc(f.state)} pay up to:
    ${f.lifts.slice(0, 8).map((h) => `<span class="tag good" title="Top-10% price under ${colEsc(f.state)} on real colony ports: ${esc(h.mult)}× the usual median">${colEsc(h.name)} ~${esc(colTons(h.price))} cr</span>`).join(" ")}</div>`;
}

// The "Max the system" scorecard: what the plan does for the things known to
// matter in game, live as you edit (colonisation_model.goal_score).
function colScorecard(fc) {
  const g = fc.goal_score;
  if (!g || !fc.sites.length) return "";
  const p = g.parts;
  const below = g.security < g.security_floor;
  return `<div class="col-scorecard" title="Max the system: population ×1, bulk goods ×3 (orbital large pad 1, planetary 0.7 unless the good is planetary-only, trickle 0.15), services ×2, other scores ×0.1, and a penalty below ${esc(g.security_floor)} security">
    <div class="sc-total"><span class="sb-big">${esc(g.total)}</span><span class="sb-cap">overall score</span></div>
    <div><span class="sb-big">${esc(g.population)} / ${esc(g.max_population)}</span><span class="sb-cap">population / max pop · ${p.pop}</span></div>
    <div><span class="sb-big">${esc(g.bulk_orbital)}<span class="muted"> + ${esc(g.bulk_surface)}</span></span><span class="sb-cap">goods in bulk at orbital large-pad ports + elsewhere${g.trickle ? ` · ${esc(g.trickle)} trickle` : ""}${g.missing ? ` · ${esc(g.missing)} missing` : ""} (of ${esc(g.of)}) · ${esc(p.bulk)}</span></div>
    <div><span class="sb-big">${esc(g.services)}</span><span class="sb-cap">services · ${esc(p.services)}</span></div>
    <div><span class="sb-big ${below ? "sb-neg" : ""}">${esc(g.security)}</span><span class="sb-cap">security (floor ${esc(g.security_floor)})${below ? ` · ${esc(p.security)}` : ""}</span></div>
  </div>`;
}

// Your own stations' real markets (colonisation_markets.py): Spansh's dump
// plus your Market.json snapshots, newest per station, each with its age —
// the ground truth to hold the estimate above against.
const COL_FRESH_TAG = { fresh: "good", aging: "warn", stale: "high", unknown: "" };
const COL_PAD_RANK = { L: 3, M: 2, S: 1 };
const COL_PAD_TIP = { L: "Large pad: any ship lands", M: "Medium pads at most: no large ships", S: "Small pads only" };
// "Station [L]: 4,000 @ 1,200 Cr" — the pad says what ship can fetch it.
const colSellerLine = (s) => `${s.station}${s.pad ? ` [${s.pad}]` : ""}: ${s.supply.toLocaleString()} @ ${(s.buy || 0).toLocaleString()} Cr${s.freshness !== "fresh" ? ` (${s.freshness})` : ""}`;
// Biggest pad among a good's sellers; a tag suffix only when no large pad sells it.
const colBestPad = (ss) => ss.reduce((b, s) => (COL_PAD_RANK[s.pad] || 0) > (COL_PAD_RANK[b] || 0) ? s.pad : b, null);
const colPadSuffix = (ss) => { const p = colBestPad(ss); return p && p !== "L" ? ` <b title="${esc(COL_PAD_TIP[p])}">· ${esc(p)}</b>` : ""; };

function colLocalMarketsPanel(fc) {
  const lm = fc.local_markets;
  if (!lm) return "";
  const names = fc.commodity_names || {};
  const nm = (k) => colEsc(names[k] || k);
  const age = (s) => s.age_days == null ? "age unknown" : s.age_days < 1 ? "today" : `${s.age_days.toFixed(1)} d old`;
  const stale = lm.stations.filter((s) => s.freshness === "stale" || s.freshness === "aging");
  const open = colState.localMarketsOpen ? "open" : "";
  const stations = lm.stations.map((s) => `<div class="ms-detail-row">
      <span class="tag ${esc(COL_FRESH_TAG[s.freshness])}" title="Market as of ${colEsc(s.updated || "?")} (${s.source === "journal" ? "your Market.json" : "Spansh"}). Fresh up to ${esc(lm.fresh_days)} days; over ${esc(lm.stale_days)} needs a refly.">${esc(age(s))}</span>
      ${s.pad ? `<span class="tag ${s.pad === "L" ? "good" : "warn"}" title="${esc(COL_PAD_TIP[s.pad])}${s.pads ? ` (L ${esc(s.pads.L)} · M ${esc(s.pads.M)} · S ${esc(s.pads.S)})` : ""}">${esc(s.pad)} pad</span>` : `<span class="tag" title="Pad sizes unknown: dock there once, or Refresh from Spansh">? pad</span>`}
      ${s.boom ? `<span class="tag good" title="${s.state === "Boom" ? `${colEsc(s.faction || "Controlling faction")} in Boom` : `Platinum at a Boom price while the game shows ${colEsc(s.state || "no state")}: a Boom running alongside it (the game names only one state)`} (${s.state_source === "journal" ? "your dock" : "Spansh"}, ${esc(tsShort(s.state_at))}). Boom stations pay ~4.5x the usual for platinum: Trading → Colony prices lists what every station pays.">Boom${s.state !== "Boom" ? " prices" : ""}</span>` : ""}${s.state && s.state !== "None" && s.state !== "Boom" ? ` <span class="tag" title="${colEsc(s.faction || "")} (${s.state_source === "journal" ? "your dock" : "Spansh"}, ${esc(tsShort(s.state_at))})">${colEsc(s.state)}</span>` : ""}
      <span>${colEsc(s.station)}</span> <span class="muted">${colEsc(s.type || "")}${esc(Object.keys(s.economies).length ? " · " + Object.entries(s.economies).map(([e, v]) => `${colEsc(e)} ${(v / 100).toFixed(2)}`).join(", ") : "")}</span>
      <span class="muted">— ${s.construction.length} construction good${s.construction.length === 1 ? "" : "s"}${s.goods > s.construction.length ? ` + ${s.goods - s.construction.length} other` : ""}</span></div>`).join("");
  const covered = Object.entries(lm.sellers).sort(([a], [b]) => (names[a] || a).localeCompare(names[b] || b)).map(([k, ss]) => {
    const tip = ss.map(colSellerLine).join("\n");
    return `<span class="tag ${ss.every((s) => s.freshness === "stale") ? "warn" : "good"}" title="${colEsc(tip)}">${esc(nm(k))} ${ss[0].supply.toLocaleString()}${colPadSuffix(ss)}</span>`;
  }).join(" ");
  // The rest of the shelves, by market category.
  const otherTag = (o) => {
    const tip = o.sellers.map(colSellerLine).join("\n");
    return `<span class="tag ${o.sellers.every((s) => s.freshness === "stale") ? "warn" : ""}" title="${colEsc(tip)}">${colEsc(o.name)} ${o.sellers[0].supply.toLocaleString()}${colPadSuffix(o.sellers)}</span>`;
  };
  const byCat = {};
  Object.values(lm.other || {}).forEach((o) => (byCat[o.category] = byCat[o.category] || []).push(o));
  const otherCount = Object.keys(lm.other || {}).length;
  const others = Object.keys(byCat).sort((a, b) => (a === "Other") - (b === "Other") || a.localeCompare(b))
    .map((c) => `<div class="ms-detail-row"><span class="muted">${colEsc(c)}:</span> ${byCat[c].sort((a, b) => a.name.localeCompare(b.name)).map(otherTag).join(" ")}</div>`).join("");
  return `<details class="col-local-markets" ${esc(open)}><summary>Your markets: <b>${esc(lm.covered)} of ${esc(lm.of)}</b> construction commodities on sale here${otherCount ? ` (+ ${esc(otherCount)} other goods)` : ""}${lm.haul_t ? ` · <b>${Math.round(100 * lm.haul_local_t / lm.haul_t)}%</b> of the tonnage still to haul` : ""}${stale.length ? ` · <span class="tag warn">${stale.length} market${stale.length === 1 ? "" : "s"} to refly</span>` : ""}</summary>
    <p class="muted col-plans-note">What your stations actually sell, from Spansh and the markets you've opened in game (newest wins). Fresh up to ${esc(lm.fresh_days)} days, amber to ${esc(lm.stale_days)}, red after — open that station's market to update it. An <span class="tag warn">amber</span> good is only on sale at markets over ${esc(lm.stale_days)} days old. A good marked <b>· M</b> or <b>· S</b> has no large-pad seller here; hover any good for each seller's pad.
      <button type="button" class="btn-link" id="col-markets-refresh" title="Re-download this system's markets from Spansh">Refresh from Spansh</button></p>
    ${stations || `<div class="ms-detail-row muted">No market data yet — open a market here in game, or Refresh from Spansh.</div>`}
    ${covered ? `<div class="ms-detail-row"><span class="muted">On sale (top stock; hover for every seller):</span> ${covered}</div>` : ""}
    ${lm.missing.length ? `<div class="ms-detail-row"><span class="muted">Not sold here yet:</span> ${lm.missing.map((k) => `<span class="tag col-need-none">${esc(nm(k))}</span>`).join(" ")}</div>` : `<div class="ms-detail-row"><span class="tag good">Every construction commodity is on sale in this system</span></div>`}
    ${others ? `<div class="ms-detail-row"><b>Also on sale</b> <span class="muted">(${esc(otherCount)} goods outside construction; hover for every seller)</span></div>${others}` : ""}
  </details>`;
}

// Facilities already in the system that no plan site accounts for — other
// commanders' builds never reach your journal as depots, only as docks and
// FSS signals. Pick the type (guessed where the journal allows), the body,
// and add each as a built site; "Keep built sites" then replans around them.
function colExistingPanel(fc) {
  const ex = fc.existing || [];
  if (!ex.length) return "";
  const facs = Object.fromEntries((colState.catalogue || { facilities: [] }).facilities.map((f) => [f.id, f]));
  const bodies = fc.bodies || [];
  const rows = ex.map((e, i) => {
    const opts = e.candidates.map((id) => `<option value="${esc(id)}" ${id === e.guess ? "selected" : ""}>${colEsc((facs[id] || {}).name || id)}</option>`).join("");
    const okBodies = bodies.filter((b) => e.location !== "surface" || b.landable);
    return `<tr>
      <td><b>${colEsc(e.name)}</b><div class="col-why">${colEsc(e.evidence)}</div></td>
      <td><select data-col-ex-fac="${esc(i)}"><option value="">— what is it? —</option>${opts}</select></td>
      <td><select data-col-ex-body="${esc(i)}"><option value="">— body —</option>${okBodies.map((b) => `<option value="${colEsc(b.name)}">${colEsc(b.short)}</option>`).join("")}</select></td>
      <td><button type="button" class="btn-link" data-col-ex-add="${esc(i)}">Add as built</button></td>
    </tr>`;
  }).join("");
  return `<details class="col-existing" open><summary><b>${ex.length}</b> already in this system but not in your plan</summary>
    <p class="muted col-plans-note">Builds by other commanders never show up as construction depots in your journal — only as stations you've docked at or signals your FSS picked up. Settlements you've docked at are identified from their economy (type and size); installations only have a name, so check their type in the system map. Add each as a built site, then <b>Generate</b> with <b>Keep built sites</b> to re-plan around what's really there.</p>
    <table class="data-table col-res"><thead><tr><th>Facility</th><th>Type</th><th>Body</th><th></th></tr></thead><tbody>${rows}</tbody></table>
  </details>`;
}

function colPhaseHeader(phases, i) {
  const ph = (phases || []).find((p) => p.start === i);
  if (!ph) return "";
  const done = ph.built === ph.sites;
  return `<tr class="col-phase${done ? " col-phase-done" : ""}"><td colspan="9">
    <span class="col-phase-n">Phase ${esc(ph.n)}</span> <b>${colEsc(ph.title)}</b>
    <span class="muted">· ${esc(ph.sites)} site${ph.sites === 1 ? "" : "s"} · ${ph.tonnage.toLocaleString()} t · ${done ? "✓ done" : `${esc(ph.built)} of ${esc(ph.sites)} built${ph.remaining ? ` · ${ph.remaining.toLocaleString()} t to go` : ""}`}</span>
  </td></tr>`;
}

function colSlotsTable(bodies, sites, totals = {}, usedTotals = {}) {
  const used = {};
  sites.forEach((r) => { if (r.body) used[`${r.body}|${r.location}`] = (used[`${r.body}|${r.location}`] || 0) + 1; });
  const rows = bodies.map((b) => {
    const uo = used[`${b.name}|orbital`] || 0, us = used[`${b.name}|surface`] || 0;
    return `<tr>
      <td>${colEsc(b.short)}</td><td class="muted">${colEsc(colBodyLabel(b).split(" — ")[1] || "")}</td>
      <td class="num ${uo > b.slots.orbital ? "col-neg" : ""}">${esc(uo)} / <input type="number" min="0" max="20" class="col-slot" data-col-slot-body="${colEsc(b.name)}" data-col-slot-loc="orbital" value="${esc(b.slots.orbital)}"></td>
      <td class="num ${us > b.slots.surface ? "col-neg" : ""}">${esc(us)} / <input type="number" min="0" max="20" class="col-slot" data-col-slot-body="${colEsc(b.name)}" data-col-slot-loc="surface" value="${esc(b.slots.surface)}" ${b.landable ? "" : "disabled"}></td>
      <td>${b.slots_set ? `<span class="tag good">set</span>` : b.slots_from_totals ? `<span class="muted" title="Your system totals, shared out by body size and type">from totals</span>` : `<span class="muted">guess</span>`}</td>
      <td>${b.rings ? `<label title="Tick when the system map shows an asteroid construction site in this body's ring or belt — only there can an Asteroid Base go. A ring alone doesn't promise one."><input type="checkbox" class="col-ast" data-col-ast-body="${colEsc(b.name)}" ${b.asteroid_site ? "checked" : ""}> asteroid site</label>` : ""}</td>
    </tr>`;
  }).join("");
  return `<details class="col-slots" ${colState.slotsOpen ? "open" : ""}><summary>Bodies &amp; build slots (${bodies.filter((b) => b.slots_set).length} of ${bodies.length} set from the game)</summary>
    <p class="muted">The journal never says how many build slots a body has. The colonisation contact's system map shows the <b>system totals</b> (Orbital / Surface Construction Sites) — enter those and the slots are shared out by body size and type. Set a body's own numbers whenever you see them; they're kept as entered.</p>
    <div class="filter-row">
      <span class="pill-label">System totals from the game:</span>
      <label>Orbital <input type="number" min="0" max="200" class="col-total" data-col-total="orbital" value="${esc(totals.orbital ?? "")}" placeholder="?" style="width:4em"></label>
      <label>Surface <input type="number" min="0" max="200" class="col-total" data-col-total="surface" value="${esc(totals.surface ?? "")}" placeholder="?" style="width:4em"></label>
      <span class="muted">planned: ${esc(usedTotals.orbital || 0)} orbital · ${esc(usedTotals.surface || 0)} surface · bodies sum to ${esc(bodies.reduce((a, b) => a + b.slots.orbital, 0))} / ${esc(bodies.reduce((a, b) => a + b.slots.surface, 0))}</span>
    </div>
    <table class="data-table col-res"><thead><tr><th>Body</th><th>What it is</th><th class="num">Orbital used / slots</th><th class="num">Surface used / slots</th><th></th><th></th></tr></thead><tbody>${rows}</tbody></table>
  </details>`;
}

// ---- Icons shared by the System view and the build order ----------------
// Shape = class (hexagon port, house settlement, diamond installation,
// outlined hexagon hub); dashed ring = orbital, ground line = surface;
// corner = tier. Economy colours follow the game's market-link bar.
const COL_ECON_VAR = { "Military": "--e-military", "Agriculture": "--e-agriculture", "High Tech": "--e-hightech", "Industrial": "--e-industrial",
  "Extraction": "--e-extraction", "Refinery": "--e-refinery", "Tourism": "--e-tourism", "Terraforming": "--e-terraforming",
  "Contraband": "--e-contraband", "Colony": "--e-colony", "Service": "--e-service" };
const colEcol = (e) => `var(${COL_ECON_VAR[e] || "--e-colony"})`;
const colHasEcon = (e) => !!e && e !== "colony" && e !== "None";
const COL_FX_ORDER = ["sec", "tech", "wealth", "sol", "dev", "pop", "mpop"];
const COL_FX_PATH = {
  sec: `<path d="M8 1.5 13.5 3.5v4.2c0 3.4-2.4 5.9-5.5 6.8-3.1-.9-5.5-3.4-5.5-6.8V3.5Z" fill="none" stroke="currentColor" stroke-width="1.6"/>`,
  tech: `<rect x="4" y="4" width="8" height="8" rx="1" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M6 1.5v2.5M10 1.5v2.5M6 12v2.5M10 12v2.5M1.5 6H4M1.5 10H4M12 6h2.5M12 10h2.5" stroke="currentColor" stroke-width="1.4"/>`,
  wealth: `<path d="M8 1.8 13.6 6 8 14.2 2.4 6Z M2.4 6h11.2" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>`,
  sol: `<path d="M8 13.8S2 10.2 2 6a3 3 0 0 1 6-.9A3 3 0 0 1 14 6c0 4.2-6 7.8-6 7.8Z" fill="none" stroke="currentColor" stroke-width="1.6"/>`,
  dev: `<path d="M2 14h12M4 14V8h3v6M9 14V4h3v10" fill="none" stroke="currentColor" stroke-width="1.6"/>`,
  pop: `<circle cx="6" cy="5" r="2.3" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M1.8 14c.3-2.8 2-4.3 4.2-4.3s3.9 1.5 4.2 4.3" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M11 4v5M8.5 6.5h5" stroke="currentColor" stroke-width="1.5"/>`,
  mpop: `<circle cx="5.5" cy="5" r="2.2" fill="none" stroke="currentColor" stroke-width="1.5"/><circle cx="11" cy="5.5" r="1.8" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M1.5 14c.3-2.8 1.9-4.2 4-4.2s3.7 1.4 4 4.2M10 9.6c2.3-.4 4 1 4.4 4.4" fill="none" stroke="currentColor" stroke-width="1.4"/>`,
};

function colGlyph(cat, loc, tier, color = "currentColor") {
  let shape;
  if (cat === "port") shape = `<path d="M15 4.5 24 9.7v10.6L15 25.5 6 20.3V9.7Z" fill="${esc(color)}" fill-opacity=".22" stroke="${esc(color)}" stroke-width="1.8"/>`;
  else if (cat === "settlement") shape = `<path d="M8.5 14 15 8.5l6.5 5.5v8h-13Z" fill="${esc(color)}" fill-opacity=".18" stroke="${esc(color)}" stroke-width="1.7" stroke-linejoin="round"/>`;
  else if (cat === "hub") shape = `<path d="M15 7.5 21.5 11.2v7.6L15 22.5l-6.5-3.7v-7.6Z" fill="none" stroke="${esc(color)}" stroke-width="1.7"/><circle cx="15" cy="15" r="2" fill="${esc(color)}"/>`;
  else shape = `<path d="M15 8 22 15l-7 7-7-7Z" fill="${esc(color)}" fill-opacity=".18" stroke="${esc(color)}" stroke-width="1.7"/>`;
  const where = loc === "orbital"
    ? `<ellipse cx="15" cy="15" rx="13.5" ry="5" fill="none" stroke="var(--muted)" stroke-width="1" stroke-dasharray="2 2" transform="rotate(-18 15 15)"/>`
    : `<path d="M3 27.5h24" stroke="var(--muted)" stroke-width="1.6"/>`;
  return `<svg class="col-glyph" viewBox="0 0 30 30" aria-hidden="true">${where}${shape}<text x="28.5" y="7.5" text-anchor="end" font-family="ui-monospace, monospace" font-size="7.5" font-weight="700" fill="var(--muted)">T${esc(tier)}</text></svg>`;
}
const colGlyphColor = (cat, econ) => colHasEcon(econ) ? colEcol(econ) : cat === "port" ? "var(--orange)" : "var(--muted)";
const colCoin = (n, t, cost) => `<span class="col-coin ${esc(cost ? "c" : "g" + t)}"><svg viewBox="0 0 12 12"><circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>${cost ? "−" : "+"}${esc(n)} T${esc(t)}</span>`;
function colCoins(cost, gives) {
  return [cost.t2 && colCoin(cost.t2, 2, true), cost.t3 && colCoin(cost.t3, 3, true),
          gives.t2 && colCoin(gives.t2, 2), gives.t3 && colCoin(gives.t3, 3)].filter(Boolean).join("");
}
function colFxIcons(fx, max = 7) {
  const chev = (v) => { const a = Math.abs(v); return a < 2 ? 1 : a < 5 ? 2 : a < 9 ? 3 : 4; };
  return COL_FX_ORDER.filter((k) => fx[k]).sort((a, b) => Math.abs(fx[b]) - Math.abs(fx[a])).slice(0, max)
    .map((k) => `<span class="col-fx ${fx[k] < 0 ? "neg" : ""}" title="${esc(COL_SCORE_LABEL[k])} ${fx[k] > 0 ? "+" : ""}${+fx[k].toFixed(2)}"><svg viewBox="0 0 16 16">${esc(COL_FX_PATH[k])}</svg><span class="chev">${esc((fx[k] < 0 ? "▼" : "▲").repeat(chev(fx[k])))}</span></span>`).join("");
}
function colStateIcon(state, prog) {
  if (state === "built") return `<svg class="col-ring" viewBox="0 0 16 16" style="color:var(--green)" aria-label="built"><rect x="3" y="7" width="10" height="7.5" rx="1.2" fill="currentColor"/><path d="M5.2 7V5a2.8 2.8 0 0 1 5.6 0v2" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>`;
  if (state === "building") {
    const p = prog || 0, r = 6.5, C = 2 * Math.PI * r;
    return `<svg class="col-ring" viewBox="0 0 18 18" aria-label="${Math.round(p * 100)}% delivered"><circle cx="9" cy="9" r="${esc(r)}" fill="none" stroke="var(--bg-3)" stroke-width="3"/><circle cx="9" cy="9" r="${esc(r)}" fill="none" stroke="var(--orange)" stroke-width="3" stroke-dasharray="${(C * p).toFixed(1)} ${C.toFixed(1)}" transform="rotate(-90 9 9)"/></svg>`;
  }
  return "";
}
const colEconDot = (r) => colHasEcon(r.economy) && r.category !== "port"
  ? `<span class="col-dot ${r.strong_linked ? "" : "weak"}" style="--c:${esc(colEcol(r.economy))}" title="${colEsc(r.economy)} — ${r.strong_linked ? "strong link to its body's port" : "weak links only (no port on its body)"}"></span>` : "";
// Landing pad size of a port facility ("L" / "M"), from the catalogue.
function colPad(fid) {
  const f = ((colState.catalogue || {}).facilities || []).find((x) => x.id === fid);
  return f && f.port ? f.pad : "";
}
const colPadBadge = (pad) => pad ? `<span class="col-pad ${pad === "L" ? "lg" : ""}" title="${pad === "L" ? "Large landing pads" : "Medium pads at most — no large ships"}">${esc(pad)} pad</span>` : "";
const colShortFac = (n) => n.replace(" Settlement", "").replace(" Starport", "").replace(" Station", " Stn").replace(" Installation", " Inst.");
const colSvcShort = (u) => u.includes("Cartographics") ? "UC" : u.includes("Genomics") ? "VG" : u.includes("Commodities") ? "MKT"
  : u.includes("Shipyard") ? "SHIP" : u.includes("Outfitting") ? "OUTF" : u.includes("Black") ? "BM" : u.slice(0, 4).toUpperCase();
function colStationName(r) {
  const j = r.journal;
  return (j && j.became && j.became.name) || r.name || (j && j.name) || "";
}

// ---- System view ---------------------------------------------------------
// The plan laid out on the body tree. Built sites are locked; planned ones
// swap or go, and an empty slot takes a new one — each edit saves the plan
// and the forecast (links, points, economies) comes back recomputed.
function colSystemView(fc) {
  const bodies = fc.bodies || [];
  if (!bodies.length) return `<p class="muted">No scanned bodies here yet — the System view needs a scan of the system.</p>`;
  const byName = Object.fromEntries(bodies.map((b) => [b.name, b]));
  const isStar = (b) => b.kind === "star" || b.kind === "exotic_star";
  const kids = {};
  const top = [];
  bodies.forEach((b) => {
    const p = b.parent && byName[b.parent];
    if (p && !isStar(p)) (kids[p.name] = kids[p.name] || []).push(b);
    else top.push(b);
  });
  top.sort((a, b) => (isStar(b) - isStar(a)) || ((a.dist_ls || 0) - (b.dist_ls || 0)));
  const loose = fc.sites.filter((r) => !r.body || !byName[r.body]);
  return `<div class="col-sv">${top.map((b) => colSvBody(fc, b, kids, false)).join("")}
    ${loose.length ? `<article class="col-sv-body"><div class="col-sv-bhead"><span class="col-sv-bname">No body</span><span class="col-sv-bcls">sites in the plan without a body — swap them here, or set one in the slots table</span></div>
      <div class="col-sv-bbody"><div class="col-sv-tiles">${loose.map((r) => colSvTile(r)).join("")}</div></div></article>` : ""}
  </div>`;
}

function colSvPortOf(fc, body) {
  return fc.sites.filter((r) => r.body === body && r.category === "port").sort((a, b) => b.tier - a.tier)[0];
}

function colSvBody(fc, b, kids, moon) {
  const port = colSvPortOf(fc, b.name);
  const feats = [b.terraformable && "terraformable", b.volcanism && "volcanic", b.bio && `bio ${b.bio}`, b.geo && `geo ${b.geo}`,
    b.rings && `${(b.ring_classes || []).join("/").toLowerCase() || ""} rings${b.reserve ? ` · ${b.reserve.replace("Resources", "").toLowerCase()}` : ""}`.trim()].filter(Boolean)
    .map((f) => `<span class="col-sv-feat">${colEsc(f)}</span>`).join("")
    + (b.asteroid_site ? `<span class="col-sv-feat">asteroid site</span>` : "")
    + (b.landable && b.too_hot ? `<span class="col-sv-feat warn" title="${Math.round(b.temperature_k)} K">too hot to land</span>` : "")
    + (b.landable && !b.too_hot ? `<span class="col-sv-feat plain">landable</span>` : "");
  const slotDots = (loc) => {
    const total = b.slots[loc] || 0;
    const used = fc.sites.filter((r) => r.body === b.name && r.location === loc).length;
    if (!total && !used) return "";
    return `<span class="col-sv-slots ${loc === "orbital" ? "orb" : ""} ${used > total ? "over" : ""}" title="${esc(loc)}: ${esc(used)} used of ${esc(total)} slots${b.slots_set ? "" : " (slots guessed — set them in the slots table)"}">${Array.from({ length: Math.max(total, used) }, (_, i) => `<i class="${i < used ? "on" : ""}"></i>`).join("")}</span>`;
  };
  const lanes = colSvLane(fc, b, "orbital", port) + colSvLane(fc, b, "surface", port);
  const children = (kids[b.name] || []).map((k) => colSvBody(fc, k, kids, true)).join("");
  const any = port || lanes;
  return `<article class="col-sv-body ${moon ? "moon" : ""} ${any || children ? "" : "empty"}">
    <div class="col-sv-bhead"><span class="col-sv-bname">${colEsc(b.short)}</span><span class="col-sv-bcls">${colEsc(b.class || b.kind)}${b.dist_ls != null ? ` · ${Math.round(b.dist_ls).toLocaleString()} ls` : ""}</span>${feats}
      <span class="col-sv-meta">${slotDots("orbital")}${slotDots("surface")}</span></div>
    ${any ? `<div class="col-sv-bbody">${port ? colSvPort(fc, port) : ""}${lanes}</div>` : ""}
    ${children ? `<div class="col-sv-kids">${children}</div>` : ""}
  </article>`;
}

function colSvBar(entries, est) {
  const tot = entries.reduce((a, [, v]) => a + v, 0) || 1;
  return `<div class="col-sv-ebar ${est ? "est" : ""}">${entries.map(([e, v]) => `<span data-col-econ="${colEsc(e)}" style="width:${(100 * v / tot).toFixed(2)}%;background:${esc(colEcol(e))}" title="${colEsc(e)} ${v.toFixed(2)}"></span>`).join("")}</div>`;
}

function colSvPort(fc, r) {
  const station = colStationName(r);
  const live = ((fc.local_markets || {}).stations || []).find((s) => s.station === station);
  const realE = live && Object.keys(live.economies || {}).length
    ? Object.entries(live.economies).map(([e, v]) => [e, v / 100]).sort((a, b) => b[1] - a[1]) : null;
  const est = ((fc.economies.ports.find((p) => p.uid === r.uid) || {}).mix || []).map((m) => [m.economy, m.weight]);
  const labels = (realE || est).map(([e, v]) => `<span><span class="col-dot" style="--c:${esc(colEcol(e))}"></span> <b>${colEsc(e)}</b> ${v.toFixed(2)}</span>`).join("");
  const age = live ? `<span class="col-sv-age ${esc(live.freshness)}">${live.age_days == null ? "?" : live.age_days < 1 ? "today" : `${live.age_days.toFixed(1)} d`}</span>` : "";
  return `<div class="col-sv-port ${esc(r.state)}" data-col-tip="${colEsc(r.uid)}" data-col-body="${colEsc(r.body)}" ${r.state === "planned" ? `tabindex="0" data-col-sv-pick="${colEsc(r.uid)}"` : ""}>
    <div class="who">${colGlyph("port", r.location, r.tier, "var(--orange)")}
      <div><div class="col-sv-pname">${colEsc(r.facility_name)} ${colPadBadge(colPad(r.facility))}${r.primary ? ` <span class="tag high">Primary</span>` : ""}</div>
      <div class="col-sv-pst">${station ? colEsc(station) : r.state === "planned" ? "planned · click to swap" : ""}${r.state === "building" ? ` · ${Math.round((r.journal.progress || 0) * 100)}% delivered` : ""}</div></div>
      ${colStateIcon(r.state, r.journal && r.journal.progress)}</div>
    <div class="col-sv-pright">
      ${realE ? colSvBar(realE) + colSvBar(est, true) : colSvBar(est)}
      <div class="col-sv-elabels">${labels}</div>
      <div class="col-sv-cap">${realE ? `Top bar: its market now ${age} · thin bar: the planner's estimate` : `The planner's estimate${r.state !== "built" ? " (not built yet)" : ""}`} · hover a colour to see what feeds it</div>
    </div></div>`;
}

function colSvLane(fc, b, loc, port) {
  const total = b.slots[loc] || 0;
  const here = fc.sites.filter((r) => r.body === b.name && r.location === loc && r !== port);
  const used = here.length + (port && port.location === loc ? 1 : 0);
  if (!total && !here.length) return "";
  if (loc === "surface" && !b.landable && !here.length) return "";
  const free = Math.max(0, total - used);
  const label = loc === "orbital" ? "Orbit" : "Surface";
  const sockets = Array.from({ length: free }, () => `<button type="button" class="col-sv-socket" data-col-sv-add="${colEsc(b.name)}" data-col-sv-loc="${esc(loc)}"><span class="plus">+</span><span class="sl">Empty ${label.toLowerCase()} slot</span></button>`).join("");
  return `<div class="col-sv-lane"><div class="col-sv-lanehead">${esc(label)}<em class="${used > total ? "over" : ""}">${esc(used)} of ${esc(total)} slots${used > total ? " · more than the body has" : ""}</em></div>
    <div class="col-sv-tiles">${here.map((r) => colSvTile(r)).join("")}${sockets}</div></div>`;
}

function colSvTile(r) {
  const station = colStationName(r);
  const svc = (r.strong_unlocks || []).slice(0, 2).map((u) => `<span class="col-svc ${r.strong_linked ? "" : "off"}" title="${colEsc(u)}${r.strong_linked ? "" : " — needs a port on this body"}">${esc(colSvcShort(u))}</span>`).join("");
  return `<div class="col-sv-tile ${esc(r.state)} ${r.warnings.length ? "warned" : ""}" tabindex="0" data-col-tip="${colEsc(r.uid)}" data-col-econ="${colEsc(colHasEcon(r.economy) ? r.economy : "")}" data-col-body="${colEsc(r.body || "")}" ${r.state === "planned" ? `data-col-sv-pick="${colEsc(r.uid)}"` : ""}>
    ${colGlyph(r.category, r.location, r.tier, colGlyphColor(r.category, r.economy))}
    <div class="col-sv-tname">${colEconDot(r)}<span>${colEsc(colShortFac(r.facility_name))}</span></div>
    <div class="col-sv-tst">${station ? colEsc(station) : r.state === "planned" ? "planned · click to swap" : ""}</div>
    <div class="col-sv-tfoot">${colPadBadge(colPad(r.facility))}${colCoins(r.cost, r.gives)}${colFxIcons(r.effects, 3)}${svc}</div>
    <span class="col-sv-state">${colStateIcon(r.state, r.journal && r.journal.progress)}</span>
  </div>`;
}

// Hover detail for a site (tiles, ports and build-order rows).
function colTipHtml(r) {
  const fx = COL_FX_ORDER.filter((k) => r.effects[k]).map((k) => `<span>${esc(COL_SCORE_LABEL[k])}</span><b style="color:${r.effects[k] < 0 ? "var(--red)" : "var(--fg)"}">${r.effects[k] > 0 ? "+" : ""}${+r.effects[k].toFixed(2)}</b>`).join("");
  const pts = [r.primary ? "primary: free" : "", r.cost.t2 && `costs ${r.cost.t2} T2`, r.cost.t3 && `costs ${r.cost.t3} T3`, r.gives.t2 && `earns ${r.gives.t2} T2`, r.gives.t3 && `earns ${r.gives.t3} T3`].filter(Boolean).join(", ");
  const station = colStationName(r);
  const econ = r.economy === "colony" ? "from its body" : colHasEcon(r.economy) ? r.economy + (r.category !== "port" ? (r.strong_linked ? " · strong link" : " · weak links only") : "") : "";
  return `<h5>${colEsc(r.facility_name)}${station ? ` · ${colEsc(station)}` : ""}</h5>
    <div class="kv"><span>State</span><b>${esc(r.state)}${r.state === "building" ? ` ${Math.round((r.journal.progress || 0) * 100)}%` : ""}</b>
    <span>Body</span><b>${colEsc(r.body_short || "none")} (${esc(r.location)})</b>
    ${econ ? `<span>Economy</span><b>${colEsc(econ)}</b>` : ""}
    ${pts ? `<span>Points</span><b>${esc(pts)}${r.escalated ? " (escalated)" : ""}</b>` : ""}
    <span>After it</span><b>${esc(r.balance.t2)} T2 / ${esc(r.balance.t3)} T3</b>
    ${fx}<span>Materials</span><b>${r.arx ? "ARX" : `${(r.tonnage || 0).toLocaleString()} t${r.state === "building" ? ` (${(r.remaining || 0).toLocaleString()} t to go)` : ""}`}</b></div>
    ${r.why ? `<p>${colEsc(r.why)}</p>` : ""}
    ${r.unlocks.length ? `<p>Unlocks: ${r.unlocks.map(colEsc).join("; ")}</p>` : ""}
    ${r.warnings.length ? `<p class="warn">${r.warnings.map(colEsc).join("<br>")}</p>` : ""}`;
}

// Why a facility can't go in this slot ("" when it can).
function colPickReason(f, body, loc, uid, fc) {
  const b = (fc.bodies || []).find((x) => x.name === body);
  if (f.location !== loc) return "wrong slot type";
  if (!b) return "";
  if (loc === "surface" && !b.landable) return "body isn't landable";
  if (loc === "surface" && b.too_hot) return "too hot to land";
  if (f.id === "asteroid" && !b.rings) return "needs a ring or belt with an asteroid site";
  if (f.id === "asteroid" && !b.asteroid_site) return "no asteroid site ticked for this ring (slots table)";
  if (f.port && f.tier >= 2) {
    const other = fc.sites.find((r) => r.body === body && r.category === "port" && r.tier >= 2 && r.uid !== uid);
    if (other) return `body already has its big port (${other.facility_name})`;
  }
  if (f.prereq) {
    const has = fc.sites.some((r) => r.uid !== uid && (r.facility === f.prereq || r.facility.startsWith(f.prereq + "_")));
    if (!has) {
      const p = colState.catalogue.facilities.find((x) => x.id === f.prereq || x.id.startsWith(f.prereq + "_"));
      return `needs a ${(p ? p.name : f.prereq).replace(/ \((Small|Medium|Large)\)/, "")} first`;
    }
  }
  return "";
}

function colPickerOpen(anchor, body, loc, uid) {
  const st = colState.plan, fc = st.forecast;
  const cur = uid ? fc.sites.find((r) => r.uid === uid) : null;
  const facs = colState.catalogue.facilities.filter((f) => f.location === loc);
  const bshort = ((fc.bodies || []).find((b) => b.name === body) || {}).short || body || "no body";
  const pk = $("#col-picker");
  $("#col-tip").hidden = true;
  pk.innerHTML = `<div class="ph"><b>${cur ? `Swap ${colEsc(colShortFac(cur.facility_name))}` : `Fill ${loc === "orbital" ? "an orbit" : "a surface"} slot`} · ${colEsc(bshort)}</b><button type="button" class="btn-link" id="col-pk-close">Close</button></div>
    ${Object.entries(COL_CAT_LABEL).map(([cat, label]) => {
      const list = facs.filter((f) => f.category === cat);
      if (!list.length) return "";
      return `<div class="grp">${esc(label)}</div>` + list.map((f) => {
        const why = colPickReason(f, body, loc, uid, fc);
        return `<button type="button" class="opt ${cur && cur.facility === f.id ? "cur" : ""}" data-col-pk="${esc(f.id)}" ${why || (cur && cur.facility === f.id) ? "disabled" : ""}>
          ${colGlyph(f.category, f.location, f.tier, colGlyphColor(f.category, f.economy))}
          <span>${colEsc(f.name)} ${f.port ? colPadBadge(f.pad) : ""}${why ? `<span class="why">${colEsc(why)}</span>` : ""}</span>
          <span class="pts">${colCoins(f.needs, f.gives)}</span></button>`;
      }).join("");
    }).join("")}
    <div class="pfoot"><span class="muted">${cur ? "Swapping keeps its place in the build order." : "New sites go to the end of the build order — Suggest order re-sequences."}</span>
      ${cur ? `<button type="button" class="btn-link" id="col-pk-remove">Remove from plan</button>` : ""}</div>`;
  pk.hidden = false;
  const r = anchor.getBoundingClientRect();
  const w = pk.offsetWidth, h = pk.offsetHeight;
  pk.style.left = `${Math.max(16, Math.min(r.left, innerWidth - w - 16))}px`;
  pk.style.top = `${r.bottom + h + 8 < innerHeight ? r.bottom + 6 : Math.max(8, r.top - h - 6)}px`;
  const sites = () => st.plan.sites.map((s) => ({ ...s }));
  pk.querySelectorAll("[data-col-pk]:not([disabled])").forEach((btn) => btn.addEventListener("click", () => {
    const next = sites();
    if (cur) next.find((s) => s.uid === uid).facility = btn.dataset.colPk;
    else next.push({ uid: `v${Date.now().toString(36)}`, facility: btn.dataset.colPk, body, status: "plan", name: "" });
    pk.hidden = true;
    colSavePlan({ sites: next, _reason: "system view" });
  }));
  $("#col-pk-close").addEventListener("click", () => { pk.hidden = true; });
  const rm = $("#col-pk-remove");
  if (rm) rm.addEventListener("click", () => { pk.hidden = true; colSavePlan({ sites: sites().filter((s) => s.uid !== uid), _reason: "system view" }); });
  const first = pk.querySelector("[data-col-pk]:not([disabled])");
  if (first) first.focus();
}

// The tooltip, the economy-colour highlight and the picker's dismissal are
// document-level and bound once; renders only replace #col-planner's content.
function colSvBindOnce() {
  if (colState.svBound) return;
  colState.svBound = true;
  const tip = document.createElement("div");
  tip.id = "col-tip"; tip.hidden = true;
  const pk = document.createElement("div");
  pk.id = "col-picker"; pk.hidden = true;
  document.body.append(tip, pk);
  const clearHl = () => $$("#col-planner .col-sv-tile.dim, #col-planner .col-sv-tile.hl, #col-planner .col-sv-tile.hlw")
    .forEach((t) => t.classList.remove("dim", "hl", "hlw"));
  document.addEventListener("mousemove", (e) => {
    const seg = e.target.closest && e.target.closest("#col-planner .col-sv-ebar span");
    clearHl();
    if (seg) {
      // Strong links: same body as the port, bright; weak: everywhere else, faint.
      const econ = seg.dataset.colEcon, body = seg.closest("[data-col-body]").dataset.colBody;
      $$("#col-planner .col-sv-tile").forEach((t) => {
        if (t.dataset.colEcon !== econ) { t.classList.add("dim"); return; }
        t.style.setProperty("--hl", colEcol(econ));
        t.classList.add(t.dataset.colBody === body ? "hl" : "hlw");
      });
      tip.hidden = true;
      return;
    }
    const el = e.target.closest && e.target.closest("#col-planner [data-col-tip]");
    const r = el && colState.plan && colState.plan.forecast.sites.find((x) => x.uid === el.dataset.colTip);
    if (!r || !pk.hidden) { tip.hidden = true; return; }
    tip.innerHTML = colTipHtml(r);
    tip.hidden = false;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    let x = e.clientX + 14, y = e.clientY + 14;
    if (x + w > innerWidth - 8) x = e.clientX - w - 14;
    if (y + h > innerHeight - 8) y = innerHeight - h - 8;
    tip.style.left = `${Math.max(8, x)}px`; tip.style.top = `${Math.max(8, y)}px`;
  });
  document.addEventListener("click", (e) => {
    if (pk.hidden || pk.contains(e.target) || e.target.closest("[data-col-sv-pick], [data-col-sv-add]")) return;
    pk.hidden = true;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") pk.hidden = true;
    if (e.key === "Enter" && e.target.matches && e.target.matches("#col-planner [data-col-sv-pick]")) e.target.click();
  });
}

function renderColPlanner() {
  const st = colState.plan;
  if (!st) return;
  colSvBindOnce();
  if ($("#col-picker")) $("#col-picker").hidden = true;
  if ($("#col-tip")) $("#col-tip").hidden = true;
  const fc = st.forecast, sites = st.plan.sites, opts = st.plan.options || {};
  $("#col-plan-saved").textContent = st.saved ? `saved ${tsShort(st.plan.updated_at)}` : "not saved yet";
  const bodies = fc.bodies || [];
  const sc = fc.scores, haul = fc.haul, ms = fc.milestones;
  const noBodies = !bodies.length ? `<p class="muted">No scanned bodies here in your journals — you can still plan by hand, but the generator, body checks and economies need a scan.</p>` : "";
  const next = ms.next;
  $("#col-planner").innerHTML = `${noBodies}
    <div class="filter-row col-gen">
      <span class="pill-label">Generate a layout:</span>
      <label>Goal <select id="col-gen-goal">${Object.entries(COL_GOALS).map(([k, v]) => `<option value="${esc(k)}" ${opts.goal === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label>Primary <select id="col-gen-primary">${Object.entries(COL_PRIMARY).map(([k, v]) => `<option value="${esc(k)}" ${(opts.primary || "t3") === k ? "selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
      <label>Extra T3 ports <select id="col-gen-t3">${[0, 1, 2, 3, 4].map((n) => `<option ${(opts.extra_t3 ?? 2) === n ? "selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
      <label title="Keep every site already built or under construction (ticked, or matched from your journal), in order, and plan the rest around them"><input type="checkbox" id="col-gen-keep" ${sites.some((s) => s.status === "built") || (fc.milestones && fc.milestones.built) ? "checked" : ""}> Keep built sites</label>
      <label title="The Dodec is the only way a colony gets a tech broker"><input type="checkbox" id="col-gen-dodec" ${opts.dodec ? "checked" : ""}> Dodec (tech broker)</label>
      <label title="Keep the T2/T3 ports already in this plan — their bodies and their order — and plan everything else around them. Set them in the System view first."><input type="checkbox" id="col-gen-keepports" ${opts.keep_ports ? "checked" : ""}> Keep my ports</label>
      <label title="Every port gets large pads: planetary outposts, never the medium-pad orbital ones"><input type="checkbox" id="col-gen-lpad" ${opts.large_pads ? "checked" : ""}> Large pads</label>
      <label title="An Asteroid Base on a ringed body (icy rings first); the plan saves T2 points for it. Check the ring has an asteroid site in game."><input type="checkbox" id="col-gen-asteroid" ${opts.asteroid ? "checked" : ""}> Asteroid base</label>
      <label title="Defaults to the system's construction-site totals once you've entered them">Max sites <input type="number" id="col-gen-max" min="3" max="80" value="${esc(colDefaultMaxSites(st.plan))}" style="width:4.5em"></label>
      <button type="button" class="btn-link" id="col-gen" ${bodies.length ? "" : "disabled"}>Generate layout</button>
    </div>
    ${(colState.planNotes || []).length ? `<div class="ms-detail-row col-notes">${colState.planNotes.map((n) => `<span class="muted">${colEsc(n)}</span>`).join("<br>")}</div>` : ""}
    ${sites.length ? `<div class="col-milestones">
      <div class="rank-bar-head"><span>${ms.complete ? "<b>System complete</b> — every planned site is built" : `<b>${esc(ms.built)}</b> of ${esc(ms.total)} built${ms.building ? ` · ${esc(ms.building)} under construction` : ""}`}</span>
      ${next ? `<span class="muted">Next: <b>${colEsc(next.facility_name)}</b>${next.body ? ` on ${colEsc(next.body)}` : ""} — ${next.remaining.toLocaleString()} t${next.short.length ? ` · <span class="col-neg">${colEsc(next.short[0])}</span>` : ""}</span>` : ""}</div>
      ${colBar(ms.total ? ms.built / ms.total : 0)}
    </div>` : ""}
    <div class="lo-summary">
      <div><span class="sb-big ${fc.points.t2 < 0 ? "sb-neg" : ""}">${esc(fc.points.t2)}</span><span class="sb-cap">T2 points left</span></div>
      <div><span class="sb-big ${fc.points.t3 < 0 ? "sb-neg" : ""}">${esc(fc.points.t3)}</span><span class="sb-cap">T3 points left</span></div>
      ${Object.keys(COL_SCORE_LABEL).map((k) => `<div><span class="sb-big ${sc[k] < 0 ? "sb-neg" : ""}">${esc(sc[k])}</span><span class="sb-cap">${esc(COL_SCORE_LABEL[k])}</span></div>`).join("")}
      <div><span class="sb-big">${(haul.remaining || 0).toLocaleString()} t</span><span class="sb-cap">still to haul${haul.trips ? ` · ${haul.trips.toLocaleString()} trips @ ${esc(haul.cargo_capacity)} t` : ""}</span></div>
    </div>
    ${colFactionAlert(fc)}
    ${colScorecard(fc)}
    <div id="col-architect"></div>
    ${fc.economies.system.length ? `<div class="ms-detail-row"><span class="muted">System economy (estimate):</span> ${fc.economies.system.map((e) => `<span class="tag">${colEsc(e.economy)} ${esc(e.pct)}%</span>`).join(" ")}</div>` : ""}
    ${fc.economies.ports.map((p) => `<div class="ms-detail-row"><span class="muted">${colEsc(p.name)}${p.body ? ` @ ${colEsc(p.body)}` : ""}:</span> ${p.mix.map((e) => `<span class="tag">${colEsc(e.economy)} ${esc(e.pct)}%</span>`).join(" ")}
      ${p.mining_missions ? `<span class="tag good" title="No Extraction or Refinery anywhere in its mix — the community rule for wing mining missions appearing">⛏ mining missions possible</span>` : ""}</div>`).join("")}
    ${colMarketsPanel(fc)}
    ${colLocalMarketsPanel(fc)}
    ${colExistingPanel(fc)}
    ${fc.unlocks.length ? `<div class="ms-detail-row"><span class="muted">Services unlocked:</span> ${fc.unlocks.map((u) => `<span class="tag good">${colEsc(u)}</span>`).join(" ")}</div>` : ""}
    <div class="col-viewtabs" role="tablist">
      <button type="button" class="nhmode" role="tab" data-col-view="system" aria-selected="${colState.planView !== "order"}">System</button>
      <button type="button" class="nhmode" role="tab" data-col-view="order" aria-selected="${colState.planView === "order"}">Build order</button>
      <span class="muted">${colState.planView === "order" ? "click a row for its buffs and materials · hover for the detail" : "built sites are locked · click a planned site or an empty slot to change it · hover for the detail"}</span>
    </div>
    <div class="filter-row">
      ${colState.planView === "order" ? `<select id="col-add-fac">${colFacilityOptions(sites.length === 0)}</select>
      <select id="col-add-body"><option value="">— no body —</option>${bodies.map((b) => `<option value="${colEsc(b.name)}">${colEsc(colBodyLabel(b))}</option>`).join("")}</select>
      <button type="button" class="btn-link" id="col-add">Add</button>` : ""}
      <button type="button" class="btn-link" id="col-suggest" ${sites.length < 3 ? "disabled" : ""} title="Reorder to reach your T3 ports as early as the points allow">Suggest order</button>
      <button type="button" class="btn-link" id="col-clear" ${st.saved ? "" : "disabled"}>Delete plan</button>
    </div>
    ${colState.planView !== "order" ? colSystemView(fc)
    : sites.length ? `<table class="data-table col-sites"><thead><tr>
      <th class="num">#</th><th>Facility</th><th>Body</th><th>State</th><th>Points</th><th>After</th><th>Effects</th><th class="num">To haul</th><th></th>
    </tr></thead><tbody>${fc.sites.map((r, i) => colPhaseHeader(fc.phases, i) + colSiteRows(r, i, fc.sites.length)).join("")}</tbody></table>`
    : `<p class="muted">Generate a layout above, or start by hand with the primary port — an orbital outpost or starport.</p>`}
    ${colMaterials(fc)}
    ${bodies.length ? colSlotsTable(bodies, fc.sites, fc.slot_totals, fc.slots_used) : ""}
    ${st.saved ? `<details class="col-history" ${colState.historyOpen ? "open" : ""}><summary>History &amp; snapshots</summary>
      <div class="filter-row"><button type="button" class="btn-link" id="col-snapshot">Save snapshot…</button>
      <span class="muted">Name the plan as it stands (e.g. "before Dodec") — snapshots are never pruned.</span></div>
      <div id="col-history-list"><p class="muted">Loading…</p></div>
    </details>` : ""}`;

  const cur = () => sites.map((s) => ({ ...s }));
  $("#col-gen") && $("#col-gen").addEventListener("click", colGenerate);
  $$("#col-planner [data-col-view]").forEach((b) => b.addEventListener("click", () => {
    colState.planView = b.dataset.colView;
    try { localStorage.setItem("col-plan-view", colState.planView); } catch {}
    renderColPlanner();
  }));
  $$("#col-planner [data-col-sv-pick]").forEach((el) => el.addEventListener("click", (e) => {
    const r = fc.sites.find((x) => x.uid === el.dataset.colSvPick);
    if (r) colPickerOpen(el, r.body, r.location, r.uid);
    e.stopPropagation();
  }));
  $$("#col-planner [data-col-sv-add]").forEach((el) => el.addEventListener("click", (e) => {
    colPickerOpen(el, el.dataset.colSvAdd, el.dataset.colSvLoc, null);
    e.stopPropagation();
  }));
  $("#col-add") && $("#col-add").addEventListener("click", () => {
    const next = cur();
    next.push({ uid: `s${Date.now().toString(36)}`, facility: $("#col-add-fac").value, body: $("#col-add-body").value || null, status: "plan", name: "" });
    colSavePlan({ sites: next });
  });
  $("#col-suggest").addEventListener("click", () => colSavePlan({ sites: cur() }, true));
  $("#col-clear").addEventListener("click", async () => {
    if (!confirm(`Delete the plan for ${st.plan.system}?`)) return;
    await api(`/api/colonisation/plan/${encodeURIComponent(st.plan.system)}`, { method: "DELETE" });
    colOpenPlan(st.plan.system);
  });
  const move = (i, d) => { const next = cur(); const [s] = next.splice(i, 1); next.splice(i + d, 0, s); colSavePlan({ sites: next }); };
  $$("#col-planner [data-col-up]").forEach((b) => b.addEventListener("click", () => move(+b.dataset.colUp, -1)));
  $$("#col-planner [data-col-down]").forEach((b) => b.addEventListener("click", () => move(+b.dataset.colDown, 1)));
  $$("#col-planner [data-col-del]").forEach((b) => b.addEventListener("click", () => { const next = cur(); next.splice(+b.dataset.colDel, 1); colSavePlan({ sites: next }); }));
  $$("#col-planner [data-col-arx]").forEach((c) => c.addEventListener("change", () => {
    const next = cur(); next[+c.dataset.colArx].arx = c.checked; colSavePlan({ sites: next });
  }));
  $$("#col-planner [data-col-built]").forEach((c) => c.addEventListener("change", () => {
    const next = cur(); next[+c.dataset.colBuilt].status = c.checked ? "built" : "plan"; colSavePlan({ sites: next });
  }));
  $$("#col-planner .col-site-row").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest("button, input, label, select")) return;
    // A drag to highlight text ends in a click too — leave the row as it is.
    if (String(window.getSelection() || "").trim()) return;
    const k = `site:${tr.dataset.colSite}`;
    if (colState.open.has(k)) colState.open.delete(k); else colState.open.add(k);
    renderColPlanner();
  }));
  const startBtn = $("#col-stock-start") || $("#col-stock-restart");
  if (startBtn) startBtn.addEventListener("click", () => {
    if (startBtn.id === "col-stock-restart" && !confirm("Restart counting? Every carrier counts as empty of these commodities from now, and counts you've typed in are cleared.")) return;
    colStock("/api/colonisation/stock/start", { method: "POST" });
  });
  $("#col-stock-stop") && $("#col-stock-stop").addEventListener("click", () => {
    if (confirm("Stop counting carrier deliveries? Only your ship hold will be counted.")) colStock("/api/colonisation/stock", { method: "DELETE" });
  });
  $$("#col-planner .col-setcount").forEach((b) => b.addEventListener("click", () => {
    colState.countEdit = colState.countEdit === b.dataset.colCount ? null : b.dataset.colCount;
    renderColPlanner();
  }));
  $("#col-count-cancel") && $("#col-count-cancel").addEventListener("click", () => { colState.countEdit = null; renderColPlanner(); });
  $("#col-count-save") && $("#col-count-save").addEventListener("click", async () => {
    const key = $("#col-count-save").dataset.colCountKey;
    try {
      for (const inp of $$("#col-planner [data-col-count-carrier]")) {
        if (inp.value === "" || +inp.value === +inp.dataset.colCountWas) continue;   // untouched
        await api("/api/colonisation/stock/count", colJson("POST", { carrier: +inp.dataset.colCountCarrier, commodity: key, count: Math.max(0, +inp.value) }));
      }
    } catch (e) { $("#col-plan-saved").textContent = `Couldn't save the count: ${e.message}`; }
    colState.countEdit = null;
    colOpenPlan(st.plan.system);
  });
  $$("#col-planner [data-col-ex-add]").forEach((b) => b.addEventListener("click", () => {
    const i = b.dataset.colExAdd, e = (fc.existing || [])[+i];
    const fac = $(`#col-planner [data-col-ex-fac="${i}"]`).value;
    if (!fac) { alert(`Pick what ${e.name} is first (the system map shows it when you select it).`); return; }
    const body = $(`#col-planner [data-col-ex-body="${i}"]`).value || null;
    const next = cur();
    next.push({ uid: `x${Date.now().toString(36)}${i}`, facility: fac, body, status: "built", name: e.name });
    colSavePlan({ sites: next, _reason: "add existing facility" });
  }));
  const mdet = $("#col-planner details.col-markets");
  if (mdet) mdet.addEventListener("toggle", () => { colState.marketsOpen = mdet.open; });
  const ldet = $("#col-planner details.col-local-markets");
  if (ldet) ldet.addEventListener("toggle", () => { colState.localMarketsOpen = ldet.open; });
  const lref = $("#col-markets-refresh");
  if (lref) lref.addEventListener("click", async () => {
    lref.disabled = true; lref.textContent = "Refreshing…";
    try { colState.plan = await api(`/api/colonisation/plan/${encodeURIComponent(st.plan.system)}/markets/refresh`, { method: "POST" }); }
    catch (e) { lref.disabled = false; lref.textContent = `Refresh failed: ${e.message}`; return; }
    renderColPlanner();
  });
  const hdet = $("#col-planner details.col-history");
  if (hdet) {
    hdet.addEventListener("toggle", () => { colState.historyOpen = hdet.open; if (hdet.open) colRenderHistory(st.plan.system); });
    if (hdet.open) colRenderHistory(st.plan.system);
  }
  $("#col-snapshot") && $("#col-snapshot").addEventListener("click", async () => {
    const label = prompt("Name this snapshot:", "");
    if (!label || !label.trim()) return;
    try { await api(`/api/colonisation/plan/${encodeURIComponent(st.plan.system)}/snapshot`, colJson("POST", { label })); }
    catch (e) { alert(`Snapshot failed: ${e.message}`); return; }
    colRenderHistory(st.plan.system);
  });
  const det = $("#col-planner details.col-slots");
  if (det) det.addEventListener("toggle", () => { colState.slotsOpen = det.open; });
  $$("#col-planner .col-total").forEach((inp) => inp.addEventListener("change", () => {
    const totals = { ...(st.plan.slot_totals || {}) };
    if (inp.value === "") delete totals[inp.dataset.colTotal];
    else totals[inp.dataset.colTotal] = Math.max(0, Math.min(200, +inp.value || 0));
    colSavePlan({ slot_totals: totals });
  }));
  $$("#col-planner .col-slot").forEach((inp) => inp.addEventListener("change", () => {
    const slots = { ...(st.plan.slots || {}) };
    const name = inp.dataset.colSlotBody;
    slots[name] = { ...(slots[name] || {}), [inp.dataset.colSlotLoc]: Math.max(0, Math.min(20, +inp.value || 0)) };
    colSavePlan({ slots });
  }));
  $$("#col-planner .col-ast").forEach((c) => c.addEventListener("change", () => {
    const slots = { ...(st.plan.slots || {}) };
    const name = c.dataset.colAstBody;
    const cur = { ...(slots[name] || {}) };
    if (c.checked) cur.asteroid = true; else delete cur.asteroid;
    slots[name] = cur;
    colSavePlan({ slots });
  }));
  renderColArchitect();
}

function setColMode(mode) {
  colState.mode = mode;
  $$("#col-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.colmode === mode));
  $$(".col-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.colmode !== mode));
  if (mode === "candidates") loadColCandidates();
  if (mode === "planner") colFillPlanSystems();
}

function activateColonisationTab() {
  if (!activateColonisationTab._inited) {
    $$("#col-modes .nhmode").forEach((b) => b.addEventListener("click", () => setColMode(b.dataset.colmode)));
    ["#col-f-range", "#col-f-key", "#col-f-land"].forEach((s) => $(s).addEventListener("change", renderColCandidates));
    $("#col-f-dist").addEventListener("input", renderColCandidates);
    $("#col-plan-open").addEventListener("click", () => colOpenPlan($("#col-plan-system").value));
    $("#col-plan-system").addEventListener("keydown", (e) => { if (e.key === "Enter") colOpenPlan(e.target.value); });
    activateColonisationTab._inited = true;
  }
  loadColonisation();
  if (colState.mode === "candidates") loadColCandidates();
}

async function loadColonisation() {
  if (!colState.data) {
    try { colState.data = await api("/api/colonisation"); }
    catch { $("#col-builds").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  renderColSummary(colState.data);
  renderColClaims(colState.data);
  renderColBuilds();
}

// --- combat: conflict zones, as a receipt a squad can be paid against ---
//
// One record per space CZ drop or on-foot dropship deploy (conflict_zones.py):
// intensity (on foot: from what the bonds paid), the side that
// paid the bonds, kills, time in zone. No win/loss — the journal has none.
// A drop with zero kills (in and straight back out) is listed but left out
// of the totals and the copied receipt.
const czState = { data: null, open: new Set() };

function czFilter(zones, { system = "", from = "", to = "" } = {}) {
  return zones.filter((z) => {
    const day = (z.start || "").slice(0, 10);
    if (system && z.system !== system) return false;
    if (from && day < from) return false;
    if (to && day > to) return false;
    return true;
  });
}

function czMinutes(z) {
  if (!z.start || !z.end) return 0;
  const ms = new Date(z.end) - new Date(z.start);
  return ms > 0 ? ms / 60000 : 0;
}

function czFmtMinutes(mins) {
  const m = Math.round(mins);
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}m`;
}

// What the zone counts as in totals: its intensity, or "On foot".
function czKind(z) {
  return z.ground ? "On foot" : z.intensity;
}

// "Medium intensity", "High intensity (game counter says Medium)", or "" when unknown.
function czIntensityLabel(z) {
  return z.intensity ? `${z.intensity} intensity${z.counter_intensity ? ` (game counter says ${z.counter_intensity})` : ""}` : "";
}

function czTotals(zones) {
  const fought = zones.filter((z) => z.kills > 0);
  const byIntensity = {};
  for (const z of fought) byIntensity[czKind(z)] = (byIntensity[czKind(z)] || 0) + 1;
  return {
    zones: fought.length,
    byIntensity,
    kills: fought.reduce((n, z) => n + z.kills, 0),
    bonds: fought.reduce((n, z) => n + (z.bond_total || 0), 0),
    minutes: fought.reduce((n, z) => n + czMinutes(z), 0),
    sides: [...new Set(fought.map((z) => z.side).filter(Boolean))],
  };
}

const CZ_INTENSITY_ORDER = ["High", "Medium", "Low", "Unknown", "On foot"];

function czIntensityText(byIntensity) {
  return CZ_INTENSITY_ORDER.filter((k) => byIntensity[k]).map((k) => `${byIntensity[k]} ${k}`).join(", ");
}

// Cash-ins paid by a side you fought for, inside the same date filter and
// never before the first zone shown — an older cash-in to the same faction
// belongs to some earlier fight.
function czRedemptions(redemptions, sides, { from = "", to = "" } = {}, zones = []) {
  const first = zones.map((z) => (z.start || "").slice(0, 10)).filter(Boolean).sort()[0] || "";
  if (first > from) from = first;
  return redemptions.filter((r) => {
    const day = (r.timestamp || "").slice(0, 10);
    if (from && day < from) return false;
    if (to && day > to) return false;
    return (r.factions || []).some((f) => sides.includes(f.faction));
  });
}

function czZoneLine(z) {
  const end = z.end ? z.end.slice(11, 16) : "still in zone";
  return `${tsShort(z.start)}–${end}  ${(czKind(z) || "").padEnd(7)}  ${z.system || "unknown system"}${z.settlement ? `, ${z.settlement}` : ""}${z.ground && z.intensity ? ` (${czIntensityLabel(z)})` : ""}` +
    `  for ${z.side || "?"} vs ${z.enemy || "?"} · ${z.kills} kills · ${(z.bond_total || 0).toLocaleString()} Cr${z.turned_in != null ? ` in kill bonds, ${z.turned_in.toLocaleString()} Cr turned in` : ""}` +
    `${z.died ? " · died" : ""}`;
}

// Plain text in a code fence so it stays aligned when pasted into Discord.
function czReceiptText(zones, redemptions, filter = {}, commander = "") {
  const fought = zones.filter((z) => z.kills > 0)
    .sort((a, b) => (a.start || "").localeCompare(b.start || ""));
  const t = czTotals(fought);
  const days = fought.map((z) => (z.start || "").slice(0, 10));
  const range = days.length ? (days[0] === days[days.length - 1] ? days[0] : `${days[0]} to ${days[days.length - 1]}`) : "";
  const systems = [...new Set(fought.map((z) => z.system).filter(Boolean))];
  const cashed = czRedemptions(redemptions, t.sides, filter, fought);
  const lines = [
    `Conflict zone receipt${commander ? `: CMDR ${commander}` : ""}`,
    `${systems.join(", ") || "unknown system"} · ${range} (UTC)`,
    `${t.zones} zone${t.zones === 1 ? "" : "s"}${t.zones ? ` (${czIntensityText(t.byIntensity)})` : ""} · ${t.kills} kills · ${t.bonds.toLocaleString()} Cr in bonds · ${czFmtMinutes(t.minutes)} in zones`,
    "",
    ...fought.map(czZoneLine),
  ];
  if (cashed.length) {
    lines.push("");
    for (const r of cashed.slice().reverse()) {
      const who = (r.factions || []).map((f) => f.faction).filter(Boolean).join(", ");
      lines.push(`Bonds cashed in: ${(r.amount || 0).toLocaleString()} Cr (${who}, ${tsShort(r.timestamp)})`);
    }
  }
  lines.push("", "Source: Elite Dangerous journal (SupercruiseDestinationDrop / DropshipDeploy + FactionKillBond), via Raxxla Hunter");
  return "```\n" + lines.join("\n") + "\n```";
}

function renderCzZone(z, idx, open) {
  const detail = !open ? "" : `<div class="ms-detail">
    ${(z.bonds || []).map((b) => `
      <div class="ms-detail-row">
        <span class="muted">${esc(tsShort(b.timestamp))}</span>
        <span class="tag">Combat bond</span>
        <span class="muted">${esc(b.victim_faction || "unknown faction")} · ${(b.reward || 0).toLocaleString()} Cr</span>
      </div>`).join("") || `<span class="muted">No kills in this zone.</span>`}
  </div>`;
  return `<div class="bio-row ms-row${z.kills ? "" : " muted"}" data-cz-idx="${esc(idx)}">
    <div class="bio-head">
      <span class="muted">${esc(tsShort(z.start))}</span>
      ${z.system ? `<span class="system region-tag" data-system="${esc(z.system)}">${esc(z.system)}</span>` : `<span class="muted">unknown system</span>`}
      ${z.settlement ? `<span>${esc(z.settlement)}</span>` : ""}
      ${z.ground ? `<span class="tag">On foot</span>` : ""}
      ${z.intensity ? `<span class="tag${z.intensity === "High" ? " warn" : ""}">${esc(czIntensityLabel(z))}</span>` : ""}
      ${z.died ? `<span class="tag warn">died</span>` : ""}
      ${z.end ? "" : `<span class="tag">still in zone</span>`}
      <button type="button" class="btn-link cz-copy-one" data-cz-idx="${esc(idx)}" title="Copy a receipt for just this zone">⧉</button>
    </div>
    <div class="bio-stats">
      ${z.side ? `<span class="tag good">for ${esc(z.side)}</span>` : ""}
      ${z.enemy ? `<span class="muted">vs ${esc(z.enemy)}</span>` : ""}
      <span class="tag${z.kills ? " good" : ""}">${esc(z.kills)} kill${z.kills === 1 ? "" : "s"}</span>
      ${z.turned_in != null ? `<span class="tag good">${z.turned_in.toLocaleString()} Cr turned in</span> <span class="muted">${(z.bond_total || 0).toLocaleString()} Cr logged as kill bonds</span>`
        : z.kills ? `<span class="tag good">${(z.bond_total || 0).toLocaleString()} Cr</span>` : ""}
      ${z.end ? `<span class="muted">${esc(czFmtMinutes(czMinutes(z)))} in zone</span>` : ""}
    </div>
    ${detail}
  </div>`;
}

function czCurrentFilter() {
  return { system: $("#cz-system").value, from: $("#cz-from").value, to: $("#cz-to").value };
}

async function czCopy(text, statusEl) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch {}
    ta.remove();
  }
  if (statusEl) {
    statusEl.textContent = "copied — paste into Discord";
    setTimeout(() => { statusEl.textContent = ""; }, 2500);
  }
}

function czCommander() {
  const c = state.summary && state.summary.commander;
  return c ? capName(c) : "";
}

async function loadConflictZones() {
  if (!loadConflictZones._inited) {
    ["#cz-system", "#cz-from", "#cz-to"].forEach((sel) => $(sel).addEventListener("change", () => { czState.open.clear(); renderConflictZones(); }));
    $("#cz-copy").addEventListener("click", () => {
      const f = czCurrentFilter();
      czCopy(czReceiptText(czFilter(czState.data.zones, f), czState.data.redemptions, f, czCommander()), $("#cz-copy-status"));
    });
    loadConflictZones._inited = true;
  }
  if (!czState.data) {
    try { czState.data = await api("/api/combat/conflict-zones"); }
    catch { $("#cz-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const sel = $("#cz-system");
  const keep = sel.value;
  const systems = [...new Set(czState.data.zones.map((z) => z.system).filter(Boolean))].sort();
  sel.innerHTML = `<option value="">All</option>` + systems.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
  if (systems.includes(keep)) sel.value = keep;
  renderConflictZones();
}

function renderConflictZones() {
  const f = czCurrentFilter();
  const zones = czFilter(czState.data.zones, f);
  const t = czTotals(zones);
  const cashed = czRedemptions(czState.data.redemptions, t.sides, f, zones.filter((z) => z.kills > 0));
  const cashedTotal = cashed.reduce((n, r) => n + (r.amount || 0), 0);
  $("#cz-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(t.zones)}</span><span class="sb-cap">zones fought${t.zones ? ` — ${esc(czIntensityText(t.byIntensity))}` : ""}</span></div>
    <div><span class="sb-big">${esc(t.kills)}</span><span class="sb-cap">kills</span></div>
    <div title="Only the bonds the journal writes per kill. Cash-ins are usually bigger: victory rewards and more are never logged."><span class="sb-big">${esc(crShort(t.bonds))}</span><span class="sb-cap">Cr logged as kill bonds</span></div>
    <div><span class="sb-big">${esc(czFmtMinutes(t.minutes))}</span><span class="sb-cap">in zones</span></div>
    ${cashed.length ? `<div><span class="sb-big">${esc(crShort(cashedTotal))}</span><span class="sb-cap">Cr bonds cashed in (${cashed.length}×)</span></div>` : ""}
  </div>`;
  $("#cz-list").innerHTML = zones.length
    ? zones.map((z, i) => renderCzZone(z, i, czState.open.has(i))).join("")
    : `<p class="muted" style="padding:0.6rem">No conflict zones${f.system || f.from || f.to ? " match this filter" : " in your journals yet"}.</p>`;
  $$("#cz-list .ms-row").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system")) return;
    const copyBtn = e.target.closest(".cz-copy-one");
    const idx = Number(el.dataset.czIdx);
    if (copyBtn) {
      // Bonds from several zones are often redeemed together, so a one-zone
      // receipt lists no cash-ins; its own line has turned_in where that's sure.
      czCopy(czReceiptText([zones[idx]], [], f, czCommander()), $("#cz-copy-status"));
      return;
    }
    if (czState.open.has(idx)) czState.open.delete(idx); else czState.open.add(idx);
    renderConflictZones();
  }));
  wireSystemClicks();
}

// --- loadouts: on-foot suits, weapons, and saved loadout profiles ---
//
// Same dashboard shape as Crime: a KPI row, filter chips, one card per saved
// profile (last worn first), and a rail for the gear no profile uses. Weapon
// kind and damage come from the internal name; mods get their in-game names.
const loadoutsState = { state: null, log: null, mode: "current", suit: "all" };

// --- pure helpers (tests/test_loadouts_render.js) ---
const LO_MOD_LABEL = {
  suit_nightvision: "Night vision",
  suit_quieterfootsteps: "Quieter footsteps",
  suit_improvedradar: "Enhanced tracking",
  suit_improvedarmourrating: "Damage resistance",
  suit_increasedshieldregen: "Faster shield regen",
  suit_increasedammoreserves: "Extra ammo capacity",
  suit_increasedbatterycapacity: "Improved battery capacity",
  suit_backpackcapacity: "Extra backpack capacity",
  suit_increasedsprintduration: "Increased sprint duration",
  suit_improvedjumpassist: "Improved jump assist",
  suit_increasedo2capacity: "Increased air reserves",
  suit_increasedairreserves: "Increased air reserves",
  suit_increasedmeleedamage: "Added melee damage",
  suit_improvedmeleedamage: "Added melee damage",
  suit_reducedtoolbatteryconsumption: "Reduced tool battery consumption",
  suit_adsmovementspeed: "Combat movement speed",
  weapon_headshotdamage: "Headshot damage",
  weapon_clipsize: "Magazine size",
  weapon_reloadspeed: "Faster reload",
  weapon_suppression_pressurised: "Noise suppressor",
  weapon_suppression_unpressurised: "Audio masking",
  weapon_backpackreloading: "Stowed reloading",
  weapon_handling: "Faster handling",
  weapon_stability: "Stability",
  weapon_accuracy: "Improved hip fire accuracy",
  weapon_range: "Greater range",
  weapon_scope: "Scope",
};

// Unknown mods: drop the prefix, split underscores and camelCase, sentence case.
function loModLabel(id) {
  if (!id) return "";
  const key = String(id);
  if (LO_MOD_LABEL[key.toLowerCase()]) return LO_MOD_LABEL[key.toLowerCase()];
  const s = key.replace(/^(suit|weapon)_/i, "").replace(/([a-z])([A-Z])/g, "$1 $2").replace(/_/g, " ").toLowerCase().trim();
  return s ? s[0].toUpperCase() + s.slice(1) : key;
}

const LO_WEAPON_KIND = [
  ["launcher_rocket", "Rocket launcher"], ["assaultrifle", "Assault rifle"], ["submachinegun", "SMG"],
  ["sniper", "Sniper rifle"], ["shotgun", "Shotgun"], ["pistol", "Pistol"], ["launcher", "Launcher"],
];
const LO_DAMAGE = { kinetic: "Kinetic", laser: "Thermal", plasma: "Plasma" };

// "wpn_m_sniper_plasma_charged" -> { kind: "Sniper rifle", damage: "plasma", damageLabel: "Plasma" }.
// Rockets carry no damage word: they're explosive.
function loWeaponInfo(internal) {
  const s = String(internal || "").toLowerCase();
  const kind = (LO_WEAPON_KIND.find(([k]) => s.includes(`_${k}`)) || [null, ""])[1];
  let damage = Object.keys(LO_DAMAGE).find((d) => s.includes(`_${d}`)) || "";
  if (!damage && s.includes("_launcher")) damage = "explosive";
  return { kind, damage, damageLabel: damage === "explosive" ? "Explosive" : (LO_DAMAGE[damage] || "") };
}

// Which slots a suit actually has: only the Dominator carries two primaries,
// the Flight Suit only a sidearm. Unknown suits get all three.
const LO_SLOT_LABEL = { PrimaryWeapon1: "Primary", PrimaryWeapon2: "Primary 2", SecondaryWeapon: "Secondary" };
const LO_SUIT_SLOTS = {
  Dominator: ["PrimaryWeapon1", "PrimaryWeapon2", "SecondaryWeapon"],
  Artemis: ["PrimaryWeapon1", "SecondaryWeapon"],
  Maverick: ["PrimaryWeapon1", "SecondaryWeapon"],
  Flight: ["SecondaryWeapon"],
};

function loSuitType(suitName) {
  const m = String(suitName || "").match(/^(\w+) Suit$/);
  return m ? m[1] : (suitName || "Unknown");
}

function loSlots(profile) {
  const want = LO_SUIT_SLOTS[loSuitType(profile.suit_name)] || ["PrimaryWeapon1", "PrimaryWeapon2", "SecondaryWeapon"];
  const mods = profile.modules || [];
  const extra = mods.map((m) => m.slot).filter((s) => s && !want.includes(s));
  return [...want, ...extra].map((slot) => ({
    slot, label: LO_SLOT_LABEL[slot] || slot, weapon: mods.find((m) => m.slot === slot) || null,
  }));
}

// Profiles, last worn first (never-worn ones last, by name), tagged current.
function loProfiles(state) {
  const cur = state.current_loadout_id;
  return (state.loadouts || []).map((p) => ({ ...p, current: cur != null && p.loadout_id === cur }))
    .sort((a, b) => (b.last_used || "").localeCompare(a.last_used || "") ||
      (a.loadout_name || "").localeCompare(b.loadout_name || ""));
}

function loFilterProfiles(profiles, suitType) {
  return suitType && suitType !== "all" ? profiles.filter((p) => loSuitType(p.suit_name) === suitType) : profiles;
}

function loSuitTypes(profiles) {
  return [...new Set(profiles.map((p) => loSuitType(p.suit_name)))].sort();
}

// Owned weapons in no saved profile.
function loSpareWeapons(state) {
  const used = new Set((state.loadouts || []).flatMap((p) => (p.modules || []).map((m) => m.suit_module_id)));
  return (state.weapons || []).filter((w) => !used.has(w.suit_module_id));
}

// Every owned suit with the profiles that wear it.
function loSuitUse(state) {
  return (state.suits || []).map((s) => ({
    ...s, profiles: (state.loadouts || []).filter((p) => p.suit_id === s.suit_id).map((p) => p.loadout_name || "Unnamed"),
  }));
}

function loKpis(state) {
  const profiles = loProfiles(state);
  const most = profiles.slice().sort((a, b) => (b.switches || 0) - (a.switches || 0))[0];
  return {
    current: profiles.find((p) => p.current) || null,
    profiles: profiles.length,
    most: most && most.switches ? most : null,
    suits: (state.suits || []).length,
    suitsMax: (state.suits || []).filter((s) => s.class === 5).length,
    weapons: (state.weapons || []).length,
    weaponsMax: (state.weapons || []).filter((w) => w.class === 5).length,
    spare: loSpareWeapons(state).length,
  };
}

function loClassPill(cls) {
  if (cls == null) return "";
  return `<span class="tag${cls >= 5 ? " good" : ""}" title="Class ${esc(cls)} of 5">G${esc(cls)}</span>`;
}

// "Plasma sniper rifle" in muted text, the damage word tinted: the weapon
// model already fixes both, so they shouldn't shout over the mods.
function loWeaponKindText(info) {
  if (!info.damage && !info.kind) return "";
  const kind = info.kind ? (info.damage ? info.kind.replace(/^[A-Z](?=[a-z])/, (c) => c.toLowerCase()) : info.kind) : "";
  return `<span class="lo-kind">${info.damage ? `<span class="lo-${esc(info.damage)}">${esc(info.damageLabel)}</span>` : ""}${info.damage && kind ? " " : ""}${esc(kind)}</span>`;
}

function loModChips(mods) {
  return (mods || []).map((m) => `<span class="lo-mod" title="${esc(m)}">${esc(loModLabel(m))}</span>`).join("");
}

function loWeaponRow(label, w) {
  if (!w) return `<div class="lo-slot lo-empty"><span class="lo-slotname">${esc(label)}</span><span class="muted">empty</span></div>`;
  const info = loWeaponInfo(w.internal);
  return `<div class="lo-slot">
    <span class="lo-slotname">${esc(label)}</span>
    <span class="lo-wname">${esc(w.name || w.internal || "Unknown weapon")}</span>
    ${loClassPill(w.class)}
    ${loWeaponKindText(info)}
    <span class="lo-mods">${loModChips(w.mods)}</span>
  </div>`;
}

function loProfileCard(p) {
  const used = p.last_used ? `worn ${tsShort(p.last_used)}` : "never worn in your journals";
  const sw = p.switches ? ` · ${p.switches} switch${p.switches === 1 ? "" : "es"}` : "";
  return `<div class="cr-card lo-card${p.current ? " cr-sel" : ""}">
    <div class="cr-head">
      <span class="cr-place">${esc(p.loadout_name || "Unnamed loadout")}</span>
      <span class="lo-suit">${esc(p.suit_name || "")}</span>
      ${loClassPill(p.suit_class)}
      ${p.current ? `<span class="tag warn">Wearing now</span>` : ""}
      <span class="muted cr-pill lo-used">${esc(used + sw)}</span>
    </div>
    <div class="lo-slots">${loSlots(p).map((s) => loWeaponRow(s.label, s.weapon)).join("")}</div>
    ${(p.suit_mods || []).length ? `<div class="lo-suitmods"><span class="lo-slotname">Suit</span><span class="lo-mods">${loModChips(p.suit_mods)}</span></div>` : ""}
  </div>`;
}

function renderLoadoutsSummary(state) {
  const k = loKpis(state);
  $("#loadouts-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(k.current ? k.current.loadout_name || "Unnamed" : "—")}</span><span class="sb-cap">${k.current ? `wearing now · ${esc(k.current.suit_name || "")}${k.current.last_used ? ` · since ${esc(tsShort(k.current.last_used))}` : ""}` : "no loadout worn yet"}</span></div>
    <div><span class="sb-big">${esc(k.profiles)}</span><span class="sb-cap">saved profiles${k.most ? ` · most worn: ${esc(k.most.loadout_name || "")} (${esc(k.most.switches)}×)` : ""}</span></div>
    <div><span class="sb-big">${esc(k.suits)}</span><span class="sb-cap">suits owned · ${esc(k.suitsMax)} at G5</span></div>
    <div><span class="sb-big">${esc(k.weapons)}</span><span class="sb-cap">weapons owned · ${esc(k.weaponsMax)} at G5 · ${esc(k.spare)} in no profile</span></div>
  </div>`;
}

function renderLoadoutsChips() {
  const profiles = loProfiles(loadoutsState.state || {});
  const types = loSuitTypes(profiles);
  const mode = (v, label) => `<button type="button" class="rmode${loadoutsState.mode === v ? " on" : ""}" data-lomode="${v}">${esc(label)}</button>`;
  const suit = (v, label) => `<button type="button" class="rmode${loadoutsState.suit === v ? " on" : ""}" data-losuit="${esc(v)}">${esc(label)}</button>`;
  $("#loadouts-filters").innerHTML = `
    <div class="route-modes">${mode("current", "Profiles")}${mode("log", "Log")}</div>
    ${loadoutsState.mode === "current" && types.length > 1 ? `<div class="route-modes">${suit("all", "All suits")}${types.map((t) => suit(t, t)).join("")}</div>` : ""}`;
  $$("#loadouts-filters [data-lomode]").forEach((b) => b.addEventListener("click", () => setLoadoutsMode(b.dataset.lomode)));
  $$("#loadouts-filters [data-losuit]").forEach((b) => b.addEventListener("click", () => {
    loadoutsState.suit = b.dataset.losuit;
    renderLoadoutsChips();
    renderLoadoutsProfiles();
  }));
}

function renderLoadoutsProfiles() {
  const all = loProfiles(loadoutsState.state || {});
  const shown = loFilterProfiles(all, loadoutsState.suit);
  $("#loadouts-profiles").innerHTML = shown.length ? shown.map(loProfileCard).join("")
    : `<p class="muted cr-note">${all.length ? "No profile uses that suit." : "No saved loadout profiles in your journals yet."}</p>`;
}

function renderLoadoutsRail(state) {
  const suits = loSuitUse(state);
  const spare = loSpareWeapons(state);
  const recent = (loadoutsState.log || []).filter((r) => r.kind !== "suit_loadout" && r.kind !== "switch_suit_loadout").slice(-6).reverse();
  $("#loadouts-suits").innerHTML = `<div class="cr-panel"><div class="cr-ftitle">Suits</div>
    ${suits.length ? suits.map((s) => `<div class="cr-place-row">
      <span class="cr-place">${esc(s.name)}</span> ${loClassPill(s.class)}
      ${s.profiles.length ? `<span class="muted">· ${esc(s.profiles.join(", "))}</span>` : `<span class="tag muted-tag">in no profile</span>`}
      ${(s.mods || []).length ? `<div class="lo-mods">${loModChips(s.mods)}</div>` : ""}
    </div>`).join("") : `<p class="muted cr-note">No suits owned, per your journal history.</p>`}
  </div>`;
  $("#loadouts-weapons").innerHTML = `<div class="cr-panel"><div class="cr-ftitle">In the locker <span class="muted">· ${esc(spare.length)} weapon${spare.length === 1 ? "" : "s"} in no profile</span></div>
    ${spare.length ? spare.map((w) => {
      const info = loWeaponInfo(w.internal);
      return `<div class="cr-place-row">
        <span class="cr-place">${esc(w.name || w.internal)}</span> ${loClassPill(w.class)}
        ${loWeaponKindText(info)}
        ${(w.mods || []).length ? `<div class="lo-mods">${loModChips(w.mods)}</div>` : ""}
      </div>`;
    }).join("") : `<p class="muted cr-note">Every weapon you own is in a profile.</p>`}
  </div>`;
  $("#loadouts-recent").innerHTML = recent.length ? `<div class="cr-panel"><div class="cr-ftitle">Recent gear changes</div>
    ${recent.map((r) => `<div class="cr-place-row"><span class="tag${r.kind && (r.kind.startsWith("sell") || r.kind === "loadout_deleted") ? " warn" : ""}">${esc(LOADOUTS_LOG_KIND_LABEL[r.kind] || r.kind)}</span>
      <span>${esc(loadoutLogRowDetail(r))}</span> <div class="muted">${esc(tsShort(r.timestamp))}</div></div>`).join("")}
  </div>` : "";
}

function setLoadoutsMode(mode) {
  loadoutsState.mode = mode;
  $$(".loadouts-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.lomode !== mode));
  renderLoadoutsChips();
  if (mode === "log") loadLoadoutsLog();
  else loadLoadoutsState();
}

function activateLoadoutsTab() {
  setLoadoutsMode(loadoutsState.mode);
}

async function loadLoadoutsState() {
  if (!loadoutsState.state) {
    try { loadoutsState.state = await api("/api/loadouts/state"); }
    catch {
      $("#loadouts-profiles").innerHTML = `<p class="muted cr-note">Couldn't load right now — will retry on the next journal update.</p>`;
      return;
    }
  }
  // The log feeds the rail's "recent changes"; a failure just leaves it out.
  if (!loadoutsState.log) { try { loadoutsState.log = await api("/api/loadouts/log"); } catch { /* rail only */ } }
  const s = loadoutsState.state || { loadouts: [], suits: [], weapons: [] };
  renderLoadoutsSummary(s);
  renderLoadoutsChips();
  renderLoadoutsProfiles();
  renderLoadoutsRail(s);
}

const LOADOUTS_LOG_KIND_LABEL = {
  suit_loadout: "Loadout saved", switch_suit_loadout: "Loadout switched",
  loadout_created: "Loadout created", loadout_deleted: "Loadout deleted",
  loadout_equip_module: "Weapon swapped",
  buy_suit: "Bought suit", sell_suit: "Sold suit",
  buy_weapon: "Bought weapon", sell_weapon: "Sold weapon",
  upgrade_suit: "Upgraded suit", upgrade_weapon: "Upgraded weapon",
};

function loadoutLogRowDetail(r) {
  if (r.kind === "suit_loadout" || r.kind === "switch_suit_loadout" || r.kind === "loadout_created") {
    return `${r.loadout_name || ""} — ${r.suit_name || ""}${r.suit_class != null ? ` G${r.suit_class}` : ""}`;
  }
  if (r.kind === "loadout_deleted") {
    return `${r.loadout_name || ""} — ${r.suit_name || ""}`;
  }
  if (r.kind === "loadout_equip_module") {
    return `${r.loadout_name || ""} — ${LO_SLOT_LABEL[r.slot] || r.slot || ""}: ${r.weapon_name || ""}${r.weapon_class != null ? ` G${r.weapon_class}` : ""}`;
  }
  if (r.kind === "buy_suit" || r.kind === "sell_suit") {
    return `${r.suit_name || ""}${(r.price != null) ? ` · ${r.price.toLocaleString()} Cr` : ""}`;
  }
  if (r.kind === "buy_weapon" || r.kind === "sell_weapon") {
    return `${r.weapon_name || ""}${r.weapon_class != null ? ` G${r.weapon_class}` : ""}${(r.price != null) ? ` · ${r.price.toLocaleString()} Cr` : ""}`;
  }
  if (r.kind === "upgrade_suit") {
    return `${r.suit_name || ""} → G${r.suit_class}${(r.cost != null) ? ` · ${r.cost.toLocaleString()} Cr` : ""}`;
  }
  if (r.kind === "upgrade_weapon") {
    return `${r.weapon_name || ""} → G${r.weapon_class}${(r.cost != null) ? ` · ${r.cost.toLocaleString()} Cr` : ""}`;
  }
  return "";
}

async function loadLoadoutsLog() {
  if (!loadoutsState.log) {
    try { loadoutsState.log = await api("/api/loadouts/log"); }
    catch { $("#loadouts-log-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const rows = loadoutsState.log || [];
  $("#loadouts-log-count").textContent = `${rows.length.toLocaleString()} events`;
  $("#loadouts-log-list").innerHTML = rows.length ? rows.slice().reverse().map((r) => `
    <div class="bio-row">
      <div class="bio-head">
        <span class="muted">${esc(tsShort(r.timestamp))}</span>
        <span class="tag${r.kind && (r.kind.startsWith("sell") || r.kind === "loadout_deleted") ? " warn" : ""}">${esc(LOADOUTS_LOG_KIND_LABEL[r.kind] || r.kind)}</span>
        ${r.system ? `<span class="system region-tag" data-system="${esc(r.system)}">${esc(r.system)}</span>` : ""}
      </div>
      <div class="bio-stats"><span class="muted">${esc(loadoutLogRowDetail(r))}</span></div>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">No suit/weapon activity in your journals yet.</p>`;
  wireSystemClicks();
}

// --- trading: your own buy/sell log ---
//
// Phase 8 of the Trading tab — a
// raw chronological log only. Derived stats and routes-from-history are
// separate later phases.
const tradingState = {
  data: null, stats: null, routes: null, mode: "log", cgFilter: null,
  months: new Set(), commodity: "", cgOnly: "all", comsAll: false,
  // Two separately-cached responses, not one — the ?all=1 view is a different
  // query, and toggling back and forth shouldn't refetch either one.
  ores: null, oresAll: null, oresShowAll: false, oresExpanded: new Set(),
  colony: null, colonyLargeOnly: false, colonyFreshOnly: false, colonyQuery: "", colonySort: "price",
  colonyOpen: new Set(),
};

function setTradingMode(mode) {
  if (!$(`#trading-modes .nhmode[data-tmode="${mode}"]`)) mode = "log";
  tradingState.mode = mode;
  $$("#trading-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.tmode === mode));
  $$(".trading-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.tmode !== mode));
  if (mode === "ores") loadTradingOres();
  if (mode === "routes") loadTradingRoutes();
  if (mode === "colony") loadTradingColony();
}

function activateTradingTab() {
  if (!activateTradingTab._inited) {
    $$("#trading-modes .nhmode").forEach((b) => b.addEventListener("click", () => setTradingMode(b.dataset.tmode)));
    $("#trading-ores-all").addEventListener("change", (e) => {
      tradingState.oresShowAll = e.target.checked;
      loadTradingOres();
    });
    $("#trading-colony-large").addEventListener("change", (e) => {
      tradingState.colonyLargeOnly = e.target.checked;
      if (tradingState.colony) renderTradingColony(tradingState.colony);
    });
    $("#trading-colony-fresh").addEventListener("change", (e) => {
      tradingState.colonyFreshOnly = e.target.checked;
      if (tradingState.colony) renderTradingColony(tradingState.colony);
    });
    $("#trading-colony-sort").addEventListener("change", (e) => {
      tradingState.colonySort = e.target.value;
      if (tradingState.colony) renderTradingColony(tradingState.colony);
    });
    $("#trading-colony-q").addEventListener("input", (e) => {
      tradingState.colonyQuery = e.target.value;
      if (tradingState.colony) renderTradingColony(tradingState.colony);
    });
    $("#trading-colony-expand").addEventListener("click", () => {
      if (!tradingState.colony) return;
      if (tradingState.colonyOpen.size) tradingState.colonyOpen.clear();
      else colonyGoodsView(tradingState.colony.goods, colonyViewOpts()).forEach((g) => tradingState.colonyOpen.add(g.key));
      renderTradingColony(tradingState.colony);
    });
    activateTradingTab._inited = true;
  }
  loadTrading();
  if (tradingState.mode === "ores") loadTradingOres();
  if (tradingState.mode === "routes") loadTradingRoutes();
  if (tradingState.mode === "colony") loadTradingColony(true);
}

// --- trading: what your colony stations pay for mined goods ---

async function loadTradingColony(force) {
  if (!tradingState.colony || force) {
    try { tradingState.colony = await api("/api/trading/colony-prices"); }
    catch { $("#trading-colony-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now.</p>`; return; }
  }
  renderTradingColony(tradingState.colony);
}

// Rhino update (4.4.1.0) goods: tagged so the new surface-mined ores stand out.
const COLONY_RHINO_GOODS = new Set(["bastnasite", "deuterium", "diamond", "helium", "helium3", "iridium",
  "magnesite", "olivine", "periclasedunite", "quartzpyroxenite", "ruby", "sapphire", "thortveitite"]);

// One good per row, folded to its best offer; click to see every station.
// Pure (tests/test_trading_colony_render.js): goods in, sorted/filtered goods out.
function colonyGoodsView(goods, opts) {
  const q = (opts.q || "").trim().toLowerCase();
  const demand = (g) => g.stations.reduce((n, r) => n + (r.demand || 0), 0);
  const out = (goods || [])
    .map((g) => ({ ...g, stations: g.stations.filter((r) => (!opts.large || r.pad === "L") && (!opts.fresh || r.freshness !== "stale")) }))
    .filter((g) => g.stations.length && (!q || g.name.toLowerCase().includes(q) || g.stations.some((r) => (r.system || "").toLowerCase().includes(q))))
    .map((g) => ({ ...g, top: g.stations[0], best: g.stations[0].price || 0, hot: g.stations.some((r) => r.hot),
                   rhino: COLONY_RHINO_GOODS.has(g.key) }));
  const by = {
    price: (a, b) => b.best - a.best,
    name: (a, b) => a.name.localeCompare(b.name),
    x: (a, b) => ((b.top.x || 0) - (a.top.x || 0)) || (b.best - a.best),
    demand: (a, b) => demand(b) - demand(a),
  }[opts.sort] || ((a, b) => b.best - a.best);
  return out.sort(by);
}

function colonyStationCells(r) {
  const PAD = { L: "good", M: "warn", S: "warn" };
  const age = r.age_days == null ? "?" : r.age_days < 1 ? "today" : `${r.age_days.toFixed(1)} d`;
  return `<td><span class="system" data-system="${stripEsc(r.system)}">${esc(r.system)}</span></td>
      <td>${r.pad ? `<span class="tag ${esc(PAD[r.pad])}">${esc(r.pad)}</span>` : `<span class="muted">?</span>`}</td>
      <td>${r.boom ? `<span class="tag good" title="${r.state === "Boom" ? "Faction in Boom" : `Boom-level platinum price while the game shows ${esc(r.state || "no state")}`}">Boom</span>` : ""}${r.state && r.state !== "None" && r.state !== "Boom" ? ` <span class="tag">${esc(r.state)}</span>` : ""}</td>
      <td class="num">${r.hot ? "<b>" : ""}${(r.price || 0).toLocaleString()}${r.hot ? "</b>" : ""}</td>
      <td class="num muted" title="Price over the usual median on real colony ports">${r.x != null ? `${esc(r.x)}×` : "—"}</td>
      <td class="num muted" title="Demand ${esc((r.demand || 0).toLocaleString())} t · market as of ${esc(r.updated || "?")}">${esc((r.demand || 0).toLocaleString())} t · <span class="tag ${esc(COL_FRESH_TAG[r.freshness] || "")}">${esc(age)}</span></td>`;
}

function colonyGoodRows(g, open) {
  const n = g.stations.length;
  const head = `<tr class="col-good${g.top.hot ? " col-hot" : ""}" data-colgood="${esc(g.key)}">
      <td><span class="col-caret">${open ? "▾" : "▸"}</span> <b>${esc(g.name)}</b>${g.rhino ? ` <span class="tag mining-tag" title="Added by the Rhino surface-mining update">Rhino</span>` : ""}${g.hot ? ` <span class="tag good">hot</span>` : ""}
        <div class="muted col-sub">best at ${esc(g.top.station)}${n > 1 ? ` · ${n} stations` : ""}</div></td>
      ${colonyStationCells(g.top)}</tr>`;
  if (!open) return head;
  return head + g.stations.map((r) => `<tr class="col-st${r.hot ? " col-hot" : ""}">
      <td>${esc(r.station)} <span class="muted">${esc(r.type || "")}</span></td>${colonyStationCells(r)}</tr>`).join("");
}

function colonyViewOpts() {
  const st = tradingState;
  return { large: st.colonyLargeOnly, fresh: st.colonyFreshOnly, q: st.colonyQuery, sort: st.colonySort };
}

function renderTradingColony(d) {
  const st = tradingState;
  const goods = colonyGoodsView(d.goods, colonyViewOpts());
  $("#trading-colony-count").textContent = d.systems && d.systems.length
    ? `${goods.length} mined goods bought across ${d.systems.length} colony system${d.systems.length === 1 ? "" : "s"} (${d.systems.join(", ")}) · click a good for every station`
    : "";
  if (!goods.length) {
    $("#trading-colony-list").innerHTML = `<p class="muted" style="padding:0.6rem">${d.systems && d.systems.length
      ? ((st.colonyLargeOnly || st.colonyFreshOnly || st.colonyQuery) ? "Nothing matches these filters." : "No mined-goods prices yet: open a market in your colonies, or Refresh from Spansh on the Colonisation tab.")
      : "No colony plans yet: plan a system on the Colonisation tab."}</p>`;
    return;
  }
  const body = goods.map((g) => colonyGoodRows(g, st.colonyOpen.has(g.key))).join("");
  $("#trading-colony-list").innerHTML = `<table class="data-table col-prices">
    <thead><tr><th>Good · station</th><th>System</th><th title="Largest landing pad">Pad</th><th>State</th>
      <th class="num">Pays (Cr/t)</th><th class="num">vs usual</th><th class="num">Demand · age</th></tr></thead>
    <tbody>${body}</tbody></table>`;
  $$("#trading-colony-list tr.col-good").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.closest(".system")) return;
    const k = tr.dataset.colgood;
    if (st.colonyOpen.has(k)) st.colonyOpen.delete(k); else st.colonyOpen.add(k);
    renderTradingColony(d);
  }));
  wireSystemClicks();
}

// --- trading: high-value ore ledger (gross bought/sold, not round trips) ---

function oreVenueList(venues, kind) {
  if (!venues.length) return "";
  const label = kind === "buy" ? "Bought at" : "Sold at";
  const priceWord = kind === "buy" ? "cheapest" : "best";
  return `<div class="ore-venues"><span class="ore-venue-label">${esc(label)}</span>${venues.map((v) => `
    <span class="ore-venue">
      <span class="system" data-system="${stripEsc(v.system)}">${esc(v.system || "unknown system")}</span>
      ${v.station ? `<span class="ore-venue-stn">${esc(v.station)}</span>` : ""}
      <span class="ore-venue-num">${v.units.toLocaleString()} t · ${esc(abbrevNum(v.total))} Cr</span>
      <span class="ore-venue-num muted" title="${esc(priceWord)} unit price seen here">@ ${v.best_price.toLocaleString()}</span>
    </span>`).join("")}</div>`;
}

function oreDetailRow(r, colspan) {
  return `<tr class="ore-detail"><td colspan="${esc(colspan)}">
    ${oreVenueList(r.buy_venues, "buy")}
    ${oreVenueList(r.sell_venues, "sell")}
    ${!r.buy_venues.length && !r.sell_venues.length ? `<span class="muted">No venue recorded.</span>` : ""}
  </td></tr>`;
}

// The imbalance between bought and sold is the interesting column, not a
// rounding error — it's the difference between "I mined this" and "I'm still
// carrying it". Never presented as profit.
function oreBalanceCell(r) {
  if (r.unbought_units) {
    return `<span class="tag good" title="Sold ${r.unbought_units.toLocaleString()} t you never bought at a market — mined, salvaged, or from a mission. Its revenue is in Net with no cost against it.">+${r.unbought_units.toLocaleString()} t unbought</span>`;
  }
  if (r.unsold_units) {
    return `<span class="tag" title="Bought ${r.unsold_units.toLocaleString()} t you haven't sold back — still in the hold, on the carrier, or burnt as fuel.">${r.unsold_units.toLocaleString()} t not resold</span>`;
  }
  return `<span class="muted">balanced</span>`;
}

async function loadTradingOres() {
  const showAll = tradingState.oresShowAll;
  const cacheKey = showAll ? "oresAll" : "ores";
  if (!tradingState[cacheKey]) {
    try { tradingState[cacheKey] = await api(`/api/trading/ores${showAll ? "?all=1" : ""}`); }
    catch { $("#trading-ores-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  renderTradingOres(tradingState[cacheKey]);
}

function renderTradingOres(d) {
  const rows = (d && d.rows) || [];
  const t = (d && d.totals) || {};

  $("#trading-ores-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${(t.bought_units || 0).toLocaleString()}</span><span class="sb-cap" title="${(t.buy_trades || 0).toLocaleString()} MarketBuy events">t bought · ${esc(abbrevNum(t.bought_cost || 0))} Cr</span></div>
    <div><span class="sb-big">${(t.sold_units || 0).toLocaleString()}</span><span class="sb-cap" title="${(t.sell_trades || 0).toLocaleString()} MarketSell events">t sold · ${esc(abbrevNum(t.sold_revenue || 0))} Cr</span></div>
    <div><span class="sb-big${(t.net_cr || 0) >= 0 ? "" : " sb-neg"}">${esc(abbrevNum(t.net_cr || 0))}</span><span class="sb-cap" title="Sale revenue minus purchase spend across every commodity below — not a margin, since mined ore has no cost and fuel has no sale">Cr net</span></div>
    <div><span class="sb-big">${(t.commodities || 0).toLocaleString()}</span><span class="sb-cap">commodities traded</span></div>
  </div>`;

  $("#trading-ores-count").textContent = rows.length
    ? `${rows.length.toLocaleString()} ${d.include_all ? "commodities" : "high-value ores"} traded — click a row for the markets`
    : "";

  if (!rows.length) {
    $("#trading-ores-list").innerHTML = `<p class="muted" style="padding:0.6rem">${d.include_all
      ? "No market trades in your journals yet."
      : "No high-value ores bought or sold in your journals yet — tick the box above to see everything you have traded."}</p>`;
    return;
  }

  // Group headers in catalog category order, but only for categories that
  // actually have rows — an empty "Core minerals" heading is noise.
  const order = (d.category_order || []).concat("Other");
  const seen = [];
  for (const cat of order) if (rows.some((r) => r.category === cat)) seen.push(cat);
  for (const r of rows) if (!seen.includes(r.category)) seen.push(r.category);

  const COLSPAN = 9;
  const body = seen.map((cat) => {
    const catRows = rows.filter((r) => r.category === cat);
    return `<tr class="rec-group"><th colspan="${esc(COLSPAN)}">${esc(cat)}</th></tr>` + catRows.map((r) => {
      const open = tradingState.oresExpanded.has(r.commodity);
      return `<tr class="ore-row" data-ore="${stripEsc(r.commodity)}">
        <td class="ore-name">${open ? "▾" : "▸"} ${esc(r.commodity)}${r.high_value === false ? ` <span class="muted" title="Not in the high-value catalog">·</span>` : ""}</td>
        <td class="num">${r.bought_units ? r.bought_units.toLocaleString() : "—"}</td>
        <td class="num">${r.avg_buy_price != null ? Math.round(r.avg_buy_price).toLocaleString() : "—"}</td>
        <td class="num">${esc(r.bought_cost ? abbrevNum(r.bought_cost) : "—")}</td>
        <td class="num">${r.sold_units ? r.sold_units.toLocaleString() : "—"}</td>
        <td class="num">${r.avg_sell_price != null ? Math.round(r.avg_sell_price).toLocaleString() : "—"}</td>
        <td class="num">${esc(r.sold_revenue ? abbrevNum(r.sold_revenue) : "—")}</td>
        <td class="num ${r.net_cr >= 0 ? "ore-pos" : "ore-neg"}">${esc(abbrevNum(r.net_cr))}</td>
        <td>${oreBalanceCell(r)}</td>
      </tr>` + (open ? oreDetailRow(r, COLSPAN) : "");
    }).join("");
  }).join("");

  $("#trading-ores-list").innerHTML = `<table class="data-table ore-table">
    <thead><tr>
      <th>Commodity</th>
      <th class="num" title="Total tonnes bought at markets">Bought</th>
      <th class="num" title="Spend divided by tonnes — weighted, not a mean of prices">Avg buy</th>
      <th class="num">Spend</th>
      <th class="num" title="Total tonnes sold at markets">Sold</th>
      <th class="num" title="Revenue divided by tonnes — weighted, not a mean of prices">Avg sell</th>
      <th class="num">Revenue</th>
      <th class="num" title="Revenue minus spend. Not a margin — see the note above.">Net</th>
      <th>Balance</th>
    </tr></thead>
    <tbody>${body}</tbody>
  </table>`;

  $$("#trading-ores-list .ore-row").forEach((tr) => tr.addEventListener("click", (e) => {
    // A system chip inside the detail row has its own click handler; don't
    // collapse the row out from under it.
    if (e.target.closest(".system")) return;
    const name = tr.dataset.ore;
    if (tradingState.oresExpanded.has(name)) tradingState.oresExpanded.delete(name);
    else tradingState.oresExpanded.add(name);
    renderTradingOres(d);
  }));
  wireSystemClicks();
}

async function loadTradingRoutes() {
  if (!tradingState.routes) {
    try { tradingState.routes = await api("/api/trading/routes"); }
    catch { $("#trading-routes-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const rows = tradingState.routes || [];
  $("#trading-routes-count").textContent = `${rows.length.toLocaleString()} known-good routes`;
  $("#trading-routes-list").innerHTML = rows.length ? rows.map((r) => `
    <div class="cr-card cr-flat">
      <div class="cr-head">
        <span class="system" data-system="${esc(r.buy_system)}">${esc(r.buy_system)}</span><span class="muted">→</span><span class="system" data-system="${esc(r.sell_system)}">${esc(r.sell_system)}</span>
        <span class="tag good cr-pill">${esc(crShort(r.total_profit))} Cr</span>
      </div>
      <div class="cr-sub">${esc(r.trips)}× flown · ${esc(r.total_quantity.toLocaleString())} t${r.avg_margin_per_unit != null ? ` · ${esc(crShort(r.avg_margin_per_unit))} Cr/t average margin` : ""} · ${esc(r.commodities.join(", "))}</div>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">No repeated profitable routes in your journals yet — trade the same pair more than once to see one here.</p>`;
  wireSystemClicks();
}

function renderTradingSummary(stats) {
  const el = $("#trading-summary");
  if (!stats) { el.innerHTML = ""; return; }
  const trips = stats.round_trips || [];
  const cg = trips.reduce((n, t) => n + (t.community_goal ? t.profit : 0), 0);
  const best = trips.reduce((b, t) => (!b || t.profit > b.profit ? t : b), null);
  el.innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(crShort(stats.total_profit || 0))}</span><span class="sb-cap" title="FIFO-matched buy/sell pairs per commodity: a buy still sitting in your hold isn't counted yet">Cr trading profit · ${esc((stats.total_quantity || 0).toLocaleString())} t moved</span></div>
    <div><span class="sb-big">${esc((stats.trip_count || 0).toLocaleString())}</span><span class="sb-cap">round trips · ${esc(stats.avg_margin_per_unit != null ? crShort(stats.avg_margin_per_unit) : "—")} Cr/t average margin</span></div>
    ${cg ? `<div title="Sales that matched a Community Goal you joined, at its system and station, inside its window"><span class="sb-big">${esc(Math.round(cg / (stats.total_profit || 1) * 100))}%</span><span class="sb-cap">of it from Community Goals · ${esc(crShort(cg))} Cr</span></div>` : ""}
    ${best ? `<div><span class="sb-big">${esc(crShort(best.profit))}</span><span class="sb-cap">best trip · ${esc(best.commodity)} to ${esc(best.sell_system)}</span></div>` : ""}
  </div>`;
}

function tradingTripDetail(t) {
  const buy = `Bought ×${t.quantity} @ ${t.buy_unit_price.toLocaleString()} Cr/unit${t.buy_station ? ` (${t.buy_station})` : ""}`;
  const sell = `Sold @ ${t.sell_unit_price.toLocaleString()} Cr/unit${t.sell_station ? ` (${t.sell_station})` : ""}`;
  return `${buy} · ${sell}`;
}

function clearTradingCgFilter() {
  tradingState.cgFilter = null;
  renderTradingAll();
}

async function openCommunityGoalInTrading(cgid, name) {
  switchTab("trading");
  setTradingMode("log");
  tradingState.cgFilter = { cgid: String(cgid), name };
  await loadTrading();
}

async function loadTrading() {
  if (!tradingState.data) {
    try { tradingState.stats = await api("/api/trading/stats"); }
    catch { $("#trading-list").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`; return; }
    tradingState.data = (tradingState.stats && tradingState.stats.round_trips) || [];
  }
  renderTradingSummary(tradingState.stats);
  renderTradingAll();
}

function tradingFiltered(all, st) {
  const cg = st.cgFilter;
  return all.filter((t) => {
    if (cg && !(t.community_goal && String(t.community_goal.cgid) === cg.cgid)) return false;
    if (st.commodity && t.commodity !== st.commodity) return false;
    if (st.cgOnly === "cg" && !t.community_goal) return false;
    if (st.cgOnly === "open" && t.community_goal) return false;
    return true;
  });
}

// Back-to-back trips hauling the same thing on the same route are one run:
// a Community Goal haul reads as "×12 trips", not twelve identical cards.
// `rows` is newest first; each run keeps its newest trip's fields.
function tradingRuns(rows) {
  const runs = [];
  for (const t of rows) {
    const key = `${t.commodity}|${t.buy_system}|${t.sell_system}|${t.community_goal ? t.community_goal.cgid : ""}`;
    const last = runs[runs.length - 1];
    if (last && last.key === key) {
      last.trips++; last.first = t.sold_at;
      last.quantity += t.quantity; last.profit += t.profit;
      last.buy_total += t.buy_unit_price * t.quantity; last.sell_total += t.sell_unit_price * t.quantity;
      continue;
    }
    runs.push({ ...t, key, trips: 1, first: t.sold_at,
      buy_total: t.buy_unit_price * t.quantity, sell_total: t.sell_unit_price * t.quantity });
  }
  for (const r of runs) {
    if (r.trips > 1) {
      r.buy_unit_price = Math.round(r.buy_total / r.quantity);
      r.sell_unit_price = Math.round(r.sell_total / r.quantity);
    }
  }
  return runs;
}

function tradingCard(t) {
  const margin = t.sell_unit_price - t.buy_unit_price;
  const many = (t.trips || 1) > 1;
  return `<div class="cr-card cr-flat">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(t.sold_at))}</span>
      <span class="cr-place">${esc(t.commodity)} ×${esc(t.quantity.toLocaleString())}</span>
      ${many ? `<span class="tag" title="${esc(`${t.trips} trips back to back, ${tsShort(t.first)} to ${tsShort(t.sold_at)}; prices are averages`)}">${esc(t.trips)} trips</span>` : ""}
      <span class="system" data-system="${esc(t.buy_system)}">${esc(t.buy_system)}</span><span class="muted">→</span><span class="system" data-system="${esc(t.sell_system)}">${esc(t.sell_system)}</span>
      <span class="tag cr-pill${t.profit >= 0 ? " good" : " warn"}">${esc(crShort(t.profit))} Cr</span>
    </div>
    <div class="cr-sub"${many ? "" : ` title="${esc(tradingTripDetail(t))}"`}>${many ? "avg " : ""}${esc(t.buy_unit_price.toLocaleString())} → ${esc(t.sell_unit_price.toLocaleString())} Cr/t · ${margin >= 0 ? "+" : ""}${esc(crShort(margin))} margin${t.sell_station ? ` · sold at ${esc(t.sell_station)}` : ""}
      ${t.community_goal ? ` <span class="tag good" title="This sale matched a Community Goal you joined at that system+station, within its active window">CG: ${esc(t.community_goal.name)}</span>` : ""}</div>
  </div>`;
}

function tradingMonthText(list) {
  const cr = list.reduce((n, t) => n + t.profit, 0);
  const qty = list.reduce((n, t) => n + t.quantity, 0);
  const trips = list.reduce((n, t) => n + (t.trips || 1), 0);
  return `${esc(trips)} trip${trips === 1 ? "" : "s"} · ${esc(qty.toLocaleString())} t · ${esc(crShort(cr))} Cr`;
}

function renderTradingFilters() {
  const st = tradingState;
  const all = st.data || [];
  const coms = [...new Set(all.map((t) => t.commodity))].sort();
  const chip = (v, label) => `<button type="button" class="rmode${(st.cgOnly || "all") === v ? " on" : ""}" data-tcg="${esc(v)}">${esc(label)}</button>`;
  $("#trading-filters").innerHTML = `<div class="route-modes">${chip("all", "All")}${chip("cg", "Community Goals")}${chip("open", "Open market")}</div>
    <select id="trading-commodity" class="cr-select"><option value="">Any commodity</option>${coms.map((c) => `<option${st.commodity === c ? " selected" : ""}>${esc(c)}</option>`).join("")}</select>
    ${st.cgFilter ? `<button type="button" class="cr-fchip" id="trading-cg-filter-clear">CG: ${esc(st.cgFilter.name)} ✕</button>` : ""}`;
  $$("#trading-filters [data-tcg]").forEach((b) => b.addEventListener("click", () => { st.cgOnly = b.dataset.tcg; renderTradingAll(); }));
  $("#trading-commodity").addEventListener("change", (e) => { st.commodity = e.target.value; renderTradingAll(); });
  const clear = $("#trading-cg-filter-clear");
  if (clear) clear.addEventListener("click", clearTradingCgFilter);
}

function renderTradingList() {
  const st = tradingState;
  const all = st.data || [];
  const rows = tradingRuns(tradingFiltered(all, st).slice().reverse());
  renderFolded($("#trading-list"), rows, (t) => t.sold_at, !!(st.cgFilter || st.commodity || (st.cgOnly && st.cgOnly !== "all")),
    st.months, tradingCard, tradingMonthText, renderTradingList,
    all.length ? "Nothing matches these filters." : "No matched buy/sell round trips in your journals yet.");
}

function renderTradingRail() {
  const st = tradingState;
  const rows = tradingFiltered(st.data || [], { ...st, commodity: "" });
  const by = new Map();
  for (const t of rows) {
    const r = by.get(t.commodity) || { name: t.commodity, cr: 0, qty: 0, trips: 0 };
    r.cr += t.profit; r.qty += t.quantity; r.trips++;
    by.set(t.commodity, r);
  }
  const coms = [...by.values()].sort((a, b) => b.cr - a.cr);
  const shown = st.comsAll ? coms : coms.slice(0, 8);
  const topC = coms.length ? Math.max(0, coms[0].cr) : 0;
  const cgs = Object.entries((st.stats || {}).community_goal_totals || {})
    .map(([cgid, g]) => ({ cgid, ...g })).sort((a, b) => b.profit - a.profit);
  const topG = cgs.length ? cgs[0].profit : 0;
  $("#trading-rail").innerHTML = `<div class="cr-panel">
      <div class="cr-ftitle">What paid</div>
      <p class="muted cr-note">Profit by commodity${st.cgFilter || st.cgOnly !== "all" && st.cgOnly ? ", within the filter" : ""}. Click one to see only its trips.</p>
      ${shown.map((c) => `<div class="cr-place-row mn-place${st.commodity === c.name ? " on" : ""}" data-tcom="${esc(c.name)}">
        <span class="cr-place">${esc(c.name)}</span>
        <div class="muted">${esc(crShort(c.cr))} Cr · ${esc(c.trips)} trip${c.trips === 1 ? "" : "s"} · ${esc(c.qty.toLocaleString())} t · ${esc(crShort(c.cr / (c.qty || 1)))} Cr/t</div>
        ${railBar(Math.max(0, c.cr), topC)}
      </div>`).join("") || `<p class="muted cr-note">Nothing yet.</p>`}
      ${coms.length > 8 ? `<button type="button" class="cr-more" id="trading-coms-more">${st.comsAll ? "Show fewer" : `Show all ${coms.length}`}</button>` : ""}
    </div>
    ${cgs.length ? `<div class="cr-panel">
      <div class="cr-ftitle">Community Goals</div>
      <p class="muted cr-note">Your trading profit delivered into each goal. Click one to see its trips.</p>
      ${cgs.map((g) => `<div class="cr-place-row mn-place${st.cgFilter && st.cgFilter.cgid === g.cgid ? " on" : ""}" data-tcgid="${esc(g.cgid)}" data-tcgname="${esc(g.name)}">
        <span class="cr-place">${esc(g.name)}</span>
        <div class="muted">${esc(crShort(g.profit))} Cr · ${esc((g.quantity || 0).toLocaleString())} t</div>
        ${railBar(g.profit, topG)}
      </div>`).join("")}
    </div>` : ""}`;
  $$("#trading-rail [data-tcom]").forEach((el) => el.addEventListener("click", () => {
    st.commodity = st.commodity === el.dataset.tcom ? "" : el.dataset.tcom; renderTradingAll();
  }));
  $$("#trading-rail [data-tcgid]").forEach((el) => el.addEventListener("click", () => {
    st.cgFilter = st.cgFilter && st.cgFilter.cgid === el.dataset.tcgid ? null : { cgid: el.dataset.tcgid, name: el.dataset.tcgname };
    renderTradingAll();
  }));
  const more = $("#trading-coms-more");
  if (more) more.addEventListener("click", () => { st.comsAll = !st.comsAll; renderTradingRail(); });
}

function renderTradingAll() {
  renderTradingFilters(); renderTradingList(); renderTradingRail();
}

// --- shared: recent items stay out, older ones fold into their month ---
// Same read as Combat and Crime: the last FOLD_RECENT_DAYS before the newest
// item are cards, everything older is one line per month until opened. With
// a filter on, nothing folds: a filtered list is short enough to read whole.
const FOLD_RECENT_DAYS = 30;

function foldMonths(items, dateOf, filtered) {
  if (filtered || !items.length) return { recent: items, months: [] };
  const newest = new Date(dateOf(items[0]));
  if (!Number.isFinite(newest.getTime())) return { recent: items, months: [] };
  const cut = new Date(newest.getTime() - FOLD_RECENT_DAYS * 86400000).toISOString().replace(".000Z", "Z");
  const recent = [], months = new Map();
  for (const it of items) {
    const d = dateOf(it) || "";
    if (d >= cut) { recent.push(it); continue; }
    const m = d.slice(0, 7) || "unknown";
    if (!months.has(m)) months.set(m, []);
    months.get(m).push(it);
  }
  return { recent, months: [...months.entries()].map(([month, list]) => ({ month, items: list })) };
}

function foldMonthRow(month, open, text) {
  return `<div class="cr-month" data-month="${esc(month)}"><span>${open ? "▾" : "▸"}</span> ${esc(month)} · ${text}</div>`;
}

// Render recent cards + month folds into `el`, wiring the fold toggles.
function renderFolded(el, items, dateOf, filtered, openMonths, card, monthText, rerender, empty) {
  const { recent, months } = foldMonths(items, dateOf, filtered);
  el.innerHTML = items.length
    ? recent.map((it) => card(it)).join("") + months.map((m) => {
      const open = openMonths.has(m.month);
      return foldMonthRow(m.month, open, monthText(m.items)) + (open ? m.items.map((it) => card(it)).join("") : "");
    }).join("")
    : `<p class="muted cr-note">${esc(empty)}</p>`;
  el.querySelectorAll(".cr-month").forEach((row) => row.addEventListener("click", () => {
    const m = row.dataset.month;
    if (openMonths.has(m)) openMonths.delete(m); else openMonths.add(m);
    rerender();
  }));
  wireSystemClicks(el);
}

function railBar(value, top) {
  const pct = value && top ? Math.max(2, Math.round((value / top) * 100)) : 0;
  return `<div class="mn-rate"><span class="mn-ratebar"><span style="width:${pct}%"></span></span></div>`;
}

function hoursText(mins) {
  const h = (mins || 0) / 60;
  return h >= 10 ? `${Math.round(h)} h` : `${h.toFixed(1)} h`;
}

function minutesBetween(a, b) {
  const ms = new Date(b) - new Date(a);
  return ms > 0 ? ms / 60000 : 0;
}

// --- wings: who you've flown with, grouped into sessions ---
const wingsState = { data: null, months: new Set(), filter: { mate: "", who: "all" }, matesAll: false };

const WING_END_REASON_LABEL = {
  left: "", superseded: "ended by next join", logged_off: "ended by logout",
};

function fmtDuration(startIso, endIso) {
  // No end at all means no Leave, no superseding join, AND no Shutdown
  // after this session started — genuinely still open, not a guess.
  if (!startIso || !endIso) return "still open";
  const ms = new Date(endIso) - new Date(startIso);
  if (!(ms > 0)) return "—";
  const mins = Math.round(ms / 60000);
  if (mins < 60) return `${mins}m`;
  return `${Math.floor(mins / 60)}h ${mins % 60}m`;
}

function wingsFiltered(sessions, f) {
  return sessions.filter((s) => {
    if (f.mate && !s.members.includes(f.mate)) return false;
    if (f.who === "with" && !s.members.length) return false;
    if (f.who === "alone" && s.members.length) return false;
    return true;
  });
}

function wingCard(s) {
  const endTip = s.end_reason === "superseded" ? "No WingLeave was logged: end time is inferred from your next wing join"
    : s.end_reason === "logged_off" ? "No WingLeave was logged: end time is when you next quit the game" : "";
  const sel = wingsState.filter.mate;
  const mates = s.members.length
    ? s.members.map((m) => `<span class="tag${m === sel ? " good" : ""}">${esc(m)}</span>`).join("")
    : `<span class="muted">nobody else joined</span>`;
  return `<div class="cr-card cr-flat">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(s.start))}</span>
      <span class="cr-place">${s.members.length ? `${esc(s.members.length)} wingmate${s.members.length === 1 ? "" : "s"}` : "Empty wing"}</span>
      <span class="tag cr-pill${s.end ? "" : " warn"}"${endTip ? ` title="${esc(endTip)}"` : ""}>${esc(fmtDuration(s.start, s.end))}${WING_END_REASON_LABEL[s.end_reason] ? ` · ${esc(WING_END_REASON_LABEL[s.end_reason])}` : ""}</span>
    </div>
    <div class="cr-sub wg-mates">${mates}</div>
  </div>`;
}

function wingsMonthText(list) {
  const mins = list.reduce((n, s) => n + (s.end ? minutesBetween(s.start, s.end) : 0), 0);
  const names = new Map();
  for (const s of list) for (const m of s.members) names.set(m, (names.get(m) || 0) + 1);
  const top = [...names.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([m]) => esc(m)).join(", ");
  return `${esc(list.length)} session${list.length === 1 ? "" : "s"} · ${esc(hoursText(mins))}${top ? ` · most with ${top}` : ""}`;
}

function renderWingsSummary(d) {
  const mates = d.wingmates || [];
  const regulars = mates.filter((w) => w.sessions >= 3).length;
  const best = mates[0];
  $("#wings-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc((d.session_count || 0).toLocaleString())}</span><span class="sb-cap">wing sessions · ${esc(hoursText(d.minutes))} in a wing</span></div>
    <div title="Wingmates you've flown with three times or more"><span class="sb-big">${esc(regulars)}</span><span class="sb-cap">regulars, of ${esc((d.unique_wingmates || 0).toLocaleString())} wingmates</span></div>
    ${best ? `<div><span class="sb-big">${esc(best.name)}</span><span class="sb-cap">flown with most · ${esc(best.sessions)} sessions, ${esc(hoursText(best.minutes))}</span></div>` : ""}
  </div>`;
}

function renderWingsFilters() {
  const f = wingsState.filter;
  const chip = (v, label) => `<button type="button" class="rmode${f.who === v ? " on" : ""}" data-wgw="${esc(v)}">${esc(label)}</button>`;
  $("#wings-filters").innerHTML = `<div class="route-modes">${chip("all", "All")}${chip("with", "With wingmates")}${chip("alone", "Empty wings")}</div>
    ${f.mate ? `<button type="button" class="cr-fchip" id="wings-mate-clear">${esc(f.mate)} ✕</button>` : ""}`;
  $$("#wings-filters [data-wgw]").forEach((b) => b.addEventListener("click", () => {
    wingsState.filter.who = b.dataset.wgw; renderWingsFilters(); renderWingsList();
  }));
  const clear = $("#wings-mate-clear");
  if (clear) clear.addEventListener("click", () => { wingsState.filter.mate = ""; renderWingsAll(); });
}

function renderWingsList() {
  const all = (wingsState.data || {}).sessions || [];
  const f = wingsState.filter;
  const list = wingsFiltered(all, f).slice().reverse();
  renderFolded($("#wings-list"), list, (s) => s.start, !!f.mate || f.who !== "all", wingsState.months,
    wingCard, wingsMonthText, renderWingsList,
    all.length ? "Nothing matches these filters." : "No wing activity in your journals yet.");
}

function renderWingsRail() {
  const mates = (wingsState.data || {}).wingmates || [];
  const shown = wingsState.matesAll ? mates : mates.slice(0, 12);
  const top = mates.length ? mates[0].sessions : 0;
  $("#wings-rail").innerHTML = `<div class="cr-panel">
      <div class="cr-ftitle">Who you fly with</div>
      <p class="muted cr-note">Sessions together and time in the wing. Click a name to see only those sessions.</p>
      ${shown.map((w) => `<div class="cr-place-row mn-place${wingsState.filter.mate === w.name ? " on" : ""}" data-mate="${esc(w.name)}">
        <span class="cr-place">${esc(w.name)}</span>
        <div class="muted">${esc(w.sessions)} session${w.sessions === 1 ? "" : "s"} · ${esc(hoursText(w.minutes))} · last ${esc(tsShort(w.last).slice(0, 10))}</div>
        ${railBar(w.sessions, top)}
      </div>`).join("") || `<p class="muted cr-note">Nobody yet.</p>`}
      ${mates.length > 12 ? `<button type="button" class="cr-more" id="wings-mates-more">${wingsState.matesAll ? "Show fewer" : `Show all ${mates.length}`}</button>` : ""}
    </div>`;
  $$("#wings-rail [data-mate]").forEach((el) => el.addEventListener("click", () => {
    wingsState.filter.mate = wingsState.filter.mate === el.dataset.mate ? "" : el.dataset.mate;
    renderWingsAll();
  }));
  const more = $("#wings-mates-more");
  if (more) more.addEventListener("click", () => { wingsState.matesAll = !wingsState.matesAll; renderWingsRail(); });
}

function renderWingsAll() {
  renderWingsFilters(); renderWingsList(); renderWingsRail();
}

async function loadWings() {
  if (!wingsState.data) {
    try { wingsState.data = await api("/api/wings"); }
    catch { $("#wings-list").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`; return; }
  }
  renderWingsSummary(wingsState.data);
  renderWingsAll();
}

// --- operations: runs, names and rewards from operations_runs.py ---
const operationsState = { data: null, mode: "runs", months: new Set(), filter: { type: "", mate: "" } };

// Frontline Solutions' own text calls it the "Operation Runner": every squad
// is transported here first and it "anchors the flow of the Operation" — it's
// the staging hub, not the objective. Confirmed by the author's logs too: it's the
// most common site name by far and almost always paired with a second, real
// site. Demoted to a muted "via" tag so the actual objective (Hijacked
// Megaship, Compromised Cargo Depot, Research Vessel, …) reads first.
const OPERATIONS_HUB_SITES = new Set(["Frontline Runner"]);
const OPERATIONS_UNTYPED = "Unconfirmed type";

function operationsType(s) {
  return (s.operation_types || [])[0] || OPERATIONS_UNTYPED;
}

// Bounties plus the payout, the same sum everywhere on the page.
function operationsEarned(s) {
  return (s.bounty_total || 0) + ((s.reward || {}).credits || 0);
}

function operationsMaterialsLine(label, list) {
  if (!list || !list.length) return "";
  const text = (l) => l.map((m) => `${m.count} ${m.name}`).join(" · ");
  const more = list.length - 5;
  return `<div class="cr-sub muted" title="${esc(text(list))}">${esc(label)}: ${esc(text(list.slice(0, 5)))}${more > 0 ? ` · +${esc(more)} more` : ""}</div>`;
}

function operationsRewardHtml(s) {
  const r = s.reward;
  if (!r) return "";
  if (r.paid === false) return `<div class="cr-sub muted">No payout: no credits, materials or merits arrived.</div>`;
  if (r.paid == null) return `<div class="cr-sub muted">Payout not recorded yet: it's read from your next login after the run.</div>`;
  const parts = [r.credits ? `${crShort(r.credits)} Cr payout` : "", r.merits ? `${r.merits.toLocaleString()} merits` : "",
    s.bounty_total ? `${crShort(s.bounty_total)} Cr bounties` : ""].filter(Boolean);
  return (parts.length ? `<div class="cr-sub">${esc(parts.join(" · "))}</div>` : "")
    + operationsMaterialsLine("Ship materials", r.materials) + operationsMaterialsLine("On-foot materials", r.locker);
}

function renderOperationsSession(s, sel = "") {
  const duration = s.duration_minutes != null ? fmtDuration(s.start, s.end) : "—";
  const allSites = s.sites || [];
  const objectiveSites = allSites.filter((site) => !OPERATIONS_HUB_SITES.has(site));
  const viaHub = allSites.some((site) => OPERATIONS_HUB_SITES.has(site));
  const sites = objectiveSites.map((site) => `<span class="tag">${esc(site)}</span>`).join("")
    + (s.clue ? `<span class="tag"${s.clue.why ? ` title="How this run was named: ${esc(s.clue.why)}"` : ""}>${esc(s.clue.site)}</span>` : "")
    + (viaHub ? `<span class="tag muted" title="The staging/deployment hub every squad launches from — not the mission objective itself">via Frontline Runner</span>` : "");
  // Only a confirmed type is a headline; an unmapped site never gets a guess.
  const types = (s.operation_types || []).map((t) => `<span class="tag good">${esc(t)}</span>`).join("");
  const members = s.members || [];
  const squad = s.mode === "squad" && members.length
    ? members.slice(0, 6).map((m) => `<span class="tag${m === sel ? " good" : ""}">${esc(m)}</span>`).join("")
      + (members.length > 6 ? `<span class="muted">+${esc(members.length - 6)}</span>` : "")
    : s.mode === "solo" ? `<span class="tag muted">solo</span>` : "";
  const earned = operationsEarned(s);
  const rate = earned && s.duration_minutes >= 10 ? ` · ${esc(crShort(earned / s.duration_minutes * 60))} Cr/h` : "";
  const sys = (s.systems || [])[0];
  return `<div class="cr-card cr-flat">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(s.start))}</span>
      ${types || `<span class="cr-place muted">${esc(OPERATIONS_UNTYPED)}</span>`}
      ${sys ? `<span class="system" data-system="${esc(sys)}">${esc(sys)}</span>` : ""}
      <span class="tag cr-pill${earned ? " good" : " muted-tag"}">${earned ? `${esc(crShort(earned))} Cr` : `${esc(s.kills || 0)} kills`}</span>
    </div>
    <div class="cr-sub">${esc(duration)} · ${esc(s.kills || 0)} kill${s.kills === 1 ? "" : "s"}${rate}${s.crimes ? ` · <span class="cr-owed">${esc(s.crimes)} crime${s.crimes === 1 ? "" : "s"}</span>` : ""}</div>
    ${operationsRewardHtml(s)}
    <div class="cr-sub wg-mates">${sites}${squad}</div>
  </div>`;
}

function operationsFiltered(sessions, f) {
  return sessions.filter((s) => (!f.type || operationsType(s) === f.type) && (!f.mate || (s.members || []).includes(f.mate)));
}

function operationsByType(sessions) {
  const by = new Map();
  for (const s of sessions) {
    const t = operationsType(s);
    const r = by.get(t) || { type: t, sessions: 0, kills: 0, cr: 0, mins: 0, payout: 0, merits: 0, materials: 0, locker: 0, paid: 0, judged: 0 };
    const w = s.reward || {}, count = (l) => (l || []).reduce((n, m) => n + m.count, 0);
    r.sessions++; r.kills += s.kills || 0; r.cr += operationsEarned(s); r.mins += s.duration_minutes || 0;
    r.payout += w.credits || 0; r.merits += w.merits || 0; r.materials += count(w.materials); r.locker += count(w.locker);
    if (w.paid != null) { r.judged++; if (w.paid) r.paid++; }
    by.set(t, r);
  }
  return [...by.values()].map((r) => ({ ...r, cr_per_h: r.mins >= 10 ? r.cr / r.mins * 60 : null }))
    .sort((a, b) => (b.cr_per_h || 0) - (a.cr_per_h || 0));
}

function operationsSquadmates(sessions) {
  const by = new Map();
  for (const s of sessions) for (const m of s.members || []) {
    const r = by.get(m) || { name: m, sessions: 0, cr: 0, last: "" };
    r.sessions++; r.cr += operationsEarned(s); if ((s.start || "") > r.last) r.last = s.start;
    by.set(m, r);
  }
  return [...by.values()].sort((a, b) => b.sessions - a.sessions || b.cr - a.cr);
}

function operationsMonthText(list) {
  const cr = list.reduce((n, s) => n + operationsEarned(s), 0);
  const kills = list.reduce((n, s) => n + (s.kills || 0), 0);
  return `${esc(list.length)} operation${list.length === 1 ? "" : "s"} · ${esc(kills.toLocaleString())} kills${cr ? ` · ${esc(crShort(cr))} Cr` : ""}`;
}

function renderOperationsSummary(d) {
  const sessions = d.sessions || [];
  const mc = d.merccoins || {};
  const mins = sessions.reduce((n, s) => n + (s.duration_minutes || 0), 0);
  const earned = (d.bounty_total || 0) + (d.payout_total || 0);
  const rate = mins >= 10 ? earned / mins * 60 : null;
  const judged = (d.paid_sessions || 0) + (d.unpaid_sessions || 0);
  const mcTip = mc.total_spent != null ? `Lifetime: ${mc.total_spent.toLocaleString()} spent (${(mc.spent_on_gear || 0).toLocaleString()} on gear, ${(mc.spent_on_engineering || 0).toLocaleString()} on engineering). A snapshot from your statistics: the journal never ties a Merc Coin change to one operation.` : "";
  $("#operations-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(crShort(earned))}</span><span class="sb-cap">Cr earned${rate ? ` · ${esc(crShort(rate))} Cr/h` : ""} · ${esc(crShort(d.payout_total || 0))} payouts + ${esc(crShort(d.bounty_total || 0))} bounties</span></div>
    ${judged ? `<div title="A payout is any credits, materials or merits"><span class="sb-big">${esc(d.paid_sessions)}</span><span class="sb-cap">of ${esc(judged)} runs paid out${d.merits_total ? ` · ${esc(d.merits_total.toLocaleString())} merits` : ""}</span></div>` : ""}
    <div><span class="sb-big">${esc((d.session_count || 0).toLocaleString())}</span><span class="sb-cap">operations · ${esc(d.squad_sessions || 0)} squad, ${esc(d.solo_sessions || 0)} solo · ${esc(hoursText(mins))}</span></div>
    <div><span class="sb-big">${esc((d.kills || 0).toLocaleString())}</span><span class="sb-cap">kills${d.session_count ? ` · ${esc(Math.round((d.kills || 0) / d.session_count))} per operation` : ""}</span></div>
    ${mc.current != null ? `<div title="${esc(mcTip)}"><span class="sb-big">${esc(mc.current.toLocaleString())}</span><span class="sb-cap">Merc Coins now${mc.total_spent != null ? ` · ${esc(mc.total_spent.toLocaleString())} spent all time` : ""}</span></div>` : ""}
  </div>`;
}

function renderOperationsFilters() {
  const f = operationsState.filter;
  const types = operationsByType((operationsState.data || {}).sessions || []).map((t) => t.type);
  const chip = (v, label) => `<button type="button" class="rmode${f.type === v ? " on" : ""}" data-opt="${esc(v)}">${esc(label)}</button>`;
  $("#operations-filters").innerHTML = `<div class="route-modes">${chip("", "All")}${types.map((t) => chip(t, t)).join("")}</div>
    ${f.mate ? `<button type="button" class="cr-fchip" id="operations-mate-clear">with ${esc(f.mate)} ✕</button>` : ""}`;
  $$("#operations-filters [data-opt]").forEach((b) => b.addEventListener("click", () => {
    operationsState.filter.type = b.dataset.opt; renderOperationsAll();
  }));
  const clear = $("#operations-mate-clear");
  if (clear) clear.addEventListener("click", () => { operationsState.filter.mate = ""; renderOperationsAll(); });
}

function renderOperationsList() {
  const all = (operationsState.data || {}).sessions || [];
  const f = operationsState.filter;
  renderFolded($("#operations-list"), operationsFiltered(all, f), (s) => s.start, !!(f.type || f.mate),
    operationsState.months, (s) => renderOperationsSession(s, f.mate), operationsMonthText, renderOperationsList,
    all.length ? "Nothing matches these filters." : "No Operations activity in your journals yet.");
}

function renderOperationsRail() {
  const sessions = (operationsState.data || {}).sessions || [];
  const f = operationsState.filter;
  const types = operationsByType(sessions);
  const topRate = Math.max(0, ...types.map((t) => t.cr_per_h || 0));
  const mates = operationsSquadmates(f.type ? sessions.filter((s) => operationsType(s) === f.type) : sessions).slice(0, 10);
  const topMate = mates.length ? mates[0].sessions : 0;
  $("#operations-rail").innerHTML = `<div class="cr-panel">
      <div class="cr-ftitle">By operation</div>
      <p class="muted cr-note">Payouts plus bounties per hour in each kind, unpaid runs included. Click one to see only those.</p>
      ${types.map((t) => `<div class="cr-place-row mn-place${f.type === t.type ? " on" : ""}" data-opt="${esc(t.type)}">
        <span class="cr-place">${esc(t.type)}</span>
        <div class="muted">${esc(t.sessions)} run${t.sessions === 1 ? "" : "s"}${t.judged ? ` · ${esc(t.paid)} paid out` : ""} · ${esc(t.kills.toLocaleString())} kills · ${esc(crShort(t.cr))} Cr · ${esc(hoursText(t.mins))}</div>
        ${t.paid ? `<div class="muted" title="Averages over the runs that paid out">Per payout: ${esc(crShort(t.payout / t.paid))} Cr · ${esc(Math.round(t.materials / t.paid))} ship / ${esc(Math.round(t.locker / t.paid))} on-foot materials${t.merits ? ` · ${esc(Math.round(t.merits / t.paid).toLocaleString())} merits` : ""}</div>` : ""}
        ${t.cr_per_h != null ? `<div class="mn-rate"><span class="mn-ratebar"><span style="width:${topRate ? Math.max(2, Math.round(t.cr_per_h / topRate * 100)) : 0}%"></span></span><span>${esc(crShort(t.cr_per_h))} Cr/h</span></div>` : ""}
      </div>`).join("") || `<p class="muted cr-note">Nothing yet.</p>`}
    </div>
    <div class="cr-panel">
      <div class="cr-ftitle">Squadmates${f.type ? ` · ${esc(f.type)}` : ""}</div>
      <p class="muted cr-note">The squad is whoever was in your wing. Click a name to see your runs together.</p>
      ${mates.map((m) => `<div class="cr-place-row mn-place${f.mate === m.name ? " on" : ""}" data-opm="${esc(m.name)}">
        <span class="cr-place">${esc(m.name)}</span>
        <div class="muted">${esc(m.sessions)} run${m.sessions === 1 ? "" : "s"} together · ${esc(crShort(m.cr))} Cr · last ${esc(tsShort(m.last).slice(0, 10))}</div>
        ${railBar(m.sessions, topMate)}
      </div>`).join("") || `<p class="muted cr-note">No squad runs yet.</p>`}
    </div>`;
  $$("#operations-rail [data-opt]").forEach((el) => el.addEventListener("click", () => {
    operationsState.filter.type = f.type === el.dataset.opt ? "" : el.dataset.opt; renderOperationsAll();
  }));
  $$("#operations-rail [data-opm]").forEach((el) => el.addEventListener("click", () => {
    operationsState.filter.mate = f.mate === el.dataset.opm ? "" : el.dataset.opm; renderOperationsAll();
  }));
}

function renderOperationsAll() {
  renderOperationsFilters(); renderOperationsList(); renderOperationsRail();
}

async function loadOperations() {
  if (!operationsState.data) {
    try { operationsState.data = await api("/api/operations"); }
    catch { $("#operations-list").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`; return; }
  }
  renderOperationsSummary(operationsState.data);
  renderOperationsAll();
}

// Runs and Wings share one tab: a squad run's boundaries come from the same
// wing sessions, so they're two reads of one activity.
function setOperationsMode(mode) {
  if (!$(`#operations-modes .nhmode[data-omode="${mode}"]`)) mode = "runs";
  operationsState.mode = mode;
  $$("#operations-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.omode === mode));
  $$(".operations-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.omode !== mode));
  if (mode === "wings") loadWings(); else loadOperations();
}

function activateOperationsTab() {
  if (!activateOperationsTab._inited) {
    $$("#operations-modes .nhmode").forEach((b) => b.addEventListener("click", () => setOperationsMode(b.dataset.omode)));
    activateOperationsTab._inited = true;
  }
  setOperationsMode(operationsState.mode || "runs");
}

// --- carrier: what it holds, and everywhere it's been ---
//
// The hop log comes from position reports rather than CarrierJump events, so it
// includes the hops the commander sat out (see carrier_log.py). Those hops have
// no exact coordinates — the distance is derived from an offline id64 decode to
// the boxel origin — so they're marked rather than presented as measured.
const carrierState = { data: null, hopMonths: new Set(), winMonths: new Set() };

// Table version of renderFolded: the last FOLD_RECENT_DAYS stay as rows, older
// months collapse into one clickable row each. Same read as the card tabs.
function foldTableBody(items, dateOf, openMonths, row, monthText, cols) {
  const { recent, months } = foldMonths(items, dateOf, false);
  return recent.map((it) => row(it)).join("") + months.map((m) => {
    const open = openMonths.has(m.month);
    return `<tr class="cr-month-tr" data-month="${esc(m.month)}"><td colspan="${cols}">${open ? "▾" : "▸"} ${esc(m.month)} · ${monthText(m.items)}</td></tr>`
      + (open ? m.items.map((it) => row(it)).join("") : "");
  }).join("");
}

function wireTableFolds(el, openMonths, rerender) {
  el.querySelectorAll(".cr-month-tr").forEach((tr) => tr.addEventListener("click", () => {
    const m = tr.dataset.month;
    if (openMonths.has(m)) openMonths.delete(m); else openMonths.add(m);
    rerender();
  }));
  wireSystemClicks(el);
}

function carrierTankBar(t) {
  const cap = t.tank_capacity || 1000;
  const pct = Math.max(0, Math.min(100, ((t.tank || 0) / cap) * 100));
  return `<div class="rank-bar-track" title="${esc(t.tank || 0)} t of ${esc(cap)} t">
    <div class="rank-bar-fill" style="width:${pct.toFixed(1)}%"></div>
  </div>`;
}

function renderCarrierTritium(t) {
  // The reserve is the one number the journal genuinely cannot derive, so it's
  // never rendered as a confident 0 — unknown says unknown, and asks.
  const known = t.reserve_known;
  const aboard = t.aboard != null
    ? `${t.aboard.toLocaleString()} t`
    : `<span class="muted">unknown</span>`;
  return `<h3>Tritium</h3>
    <div class="lo-summary">
      <div><span class="sb-big sb-first">${(t.tank || 0).toLocaleString()} t</span><span class="sb-cap">in tank, of ${(t.tank_capacity || 1000).toLocaleString()}</span></div>
      <div><span class="sb-big">${esc(known ? t.reserve.toLocaleString() + " t" : "—")}</span><span class="sb-cap">${known ? "in reserve" : "reserve not stated"}</span></div>
      <div><span class="sb-big">${aboard}</span><span class="sb-cap">total aboard</span></div>
    </div>
    ${carrierTankBar(t)}
    <p class="muted" style="margin-top:0.6rem">
      The <strong>tank</strong> is stated outright by the journal, so it's always right.
      The <strong>reserve</strong> isn't derivable at all — when someone sells into your buy
      order your journal records nothing — so it takes one number from you and tracks every
      movement after it exactly.
      ${t.tank_at ? `<br>Tank last confirmed ${esc(tsShort(t.tank_at))}.` : ""}
      ${known && t.baseline ? `Reserve baselined at ${t.baseline.reserve.toLocaleString()} t on ${esc(tsShort(t.baseline.timestamp))}.` : ""}
    </p>
    <div class="routes-controls" style="margin-top:0.4rem">
      <label>Reserve now: <input type="number" id="carrier-reserve-input" min="0" step="1"
        placeholder="tonnes" value="${esc(known ? t.reserve : "")}" style="width:8rem"></label>
      <button id="carrier-reserve-set" type="button">Set baseline</button>
      ${known ? `<button id="carrier-reserve-clear" type="button">Clear</button>` : ""}
      <span id="carrier-reserve-msg" class="muted"></span>
    </div>`;
}

// The journal reports a carrier *balance*, never a cashflow: upkeep and market
// income are both entirely unlogged. So this renders observation windows, not
// transactions, and is explicit about which parts are fact and which are a band.
const crSigned = (n) => (n == null ? "—" : (n > 0 ? "+" : "") + n.toLocaleString());

// Why selling a fortune at your own carrier never shows up as carrier income:
// cartographics and genomics pay *you*, and the carrier levies no tariff on them
// (the journal prices tariffs for shipyard/rearm/refuel/repair/pioneer supplies
// only). Service spend is the half that actually feeds the carrier's till.
function renderCarrierActivity(f) {
  const a = f.activity || {};
  if (!(a.earned || []).length && !(a.spent || []).length) return "";
  const rows = (list) => list.map((r) =>
    `<tr><td>${esc(r.label)}</td><td class="num">${r.count.toLocaleString()}</td><td class="num">${esc(fullCr(r.value))}</td></tr>`).join("");
  return `<h3 style="margin-top:1rem">At your carrier</h3>
    <p class="muted">What you actually transacted aboard. <strong>Selling data pays you, not the
      carrier</strong> — there's no tariff on Universal Cartographics or Vista Genomics, so
      ${esc(fullCr(a.earned_total))} of sales moved your personal balance and left the carrier's untouched.
      Only service spend feeds the carrier, via its tariff cut${f.held_in_services
        ? `, and ${esc(fullCr(f.held_in_services))} of that is sitting in its service tills right now
           (balance minus available — the game splits it across Commodity Trading, Concourse Bar and
           Secure Warehouse)` : ""}.</p>
    <div style="display:flex;gap:1.4rem;flex-wrap:wrap">
      <div style="flex:1;min-width:16rem">
        <table class="data-table"><thead><tr><th>Sold aboard → your credits</th><th class="num">#</th><th class="num">Value</th></tr></thead>
        <tbody>${rows(a.earned || [])}</tbody></table>
      </div>
      <div style="flex:1;min-width:16rem">
        <table class="data-table"><thead><tr><th>Services used aboard</th><th class="num">#</th><th class="num">Cost</th></tr></thead>
        <tbody>${rows(a.spent || [])}</tbody></table>
      </div>
    </div>`;
}

function renderCarrierFinance(f) {
  if (!f || f.balance == null) return `<h3>Finances</h3><p class="muted">No carrier finance data in your journals yet.</p>`;
  const up = f.upkeep || {};
  const sug = f.suggested_upkeep;
  const windows = f.windows || [];
  const t = f.totals || {};
  const flagged = windows.filter((w) => w.beyond_upkeep).length;

  return `<h3>Finances</h3>
    <div class="lo-summary">
      <div><span class="sb-big sb-first">${esc(fullCr(f.balance))}</span><span class="sb-cap">carrier balance</span></div>
      <div><span class="sb-big">${esc(fullCr(f.available))}</span><span class="sb-cap">available to spend</span></div>
      <div><span class="sb-big">${esc(f.upkeep_known ? fullCr(up.weekly) : "—")}</span><span class="sb-cap">${f.upkeep_known ? "weekly upkeep" : "upkeep not stated"}</span></div>
      <div><span class="sb-big">${esc(f.weeks_of_runway != null ? f.weeks_of_runway.toLocaleString() + " wk" : "—")}</span><span class="sb-cap">runway at that rate</span></div>
    </div>
    <p class="muted">
      <strong>The journal reports a balance, not a cashflow.</strong> Upkeep is charged weekly with no
      journal event at all, and when someone trades at your carrier your journal records nothing — the same
      blind spot that makes the tritium reserve underivable. So each row below is an <em>observation
      window</em> between two times you opened the carrier panel, not a transaction.
      Across ${(t.windows || 0).toLocaleString()} windows only
      <strong>${(t.attributed_events || 0).toLocaleString()}</strong> money event${t.attributed_events === 1 ? " was" : "s were"}
      individually logged${t.deposited ? ` (your deposits total ${esc(fullCr(t.deposited))})` : ""}.
      Jumping and running services bill on top of the flat weekly upkeep and aren't logged either, so the
      <strong>Jumps</strong> column is there to tell an expensive window from a suspicious one.
    </p>
    <div class="routes-controls" style="margin-top:0.4rem">
      <label>Weekly upkeep: <input type="number" id="carrier-upkeep-input" min="0" step="1"
        placeholder="credits" value="${esc(f.upkeep_known ? up.weekly : (sug ? sug.weekly : ""))}" style="width:11rem"></label>
      <button id="carrier-upkeep-set" type="button">Set</button>
      ${f.upkeep_known ? `<button id="carrier-upkeep-clear" type="button">Clear</button>` : ""}
      <span id="carrier-upkeep-msg" class="muted"></span>
    </div>
    ${renderCarrierActivity(f)}
    ${sug ? `<p class="muted">Inferred from your own history: <strong>${esc(fullCr(sug.weekly))}</strong> —
      the rate that best explains ${esc(sug.explained)} of ${esc(sug.windows_used)} windows with no logged activity
      (mean ${esc(fullCr(sug.fit))} left over). It's evidence, not a statement; the real figure is on the game's
      carrier finance panel.</p>` : ""}
    ${f.upkeep_known && flagged ? `<p class="muted">${sc("warn", flagged + " window" + (flagged === 1 ? "" : "s") + " beyond upkeep")}
      — money missing even after assuming the <em>most</em> weekly charges the calendar allows. Worth a look:
      the Operations update shipped a spell of double carrier charging, and this is its signature.</p>` : ""}
    <div id="carrier-windows"></div>`;
}

function carrierWindowRow(w, known) {
  const res = w.residual;
  return `<tr${w.beyond_upkeep ? ` class="fleet-current"` : ""}>
    <td>${esc(tsShort(w.from))} → ${esc(tsShort(w.to))}</td>
    <td class="num">${esc(w.weeks != null ? w.weeks.toFixed(2) + " wk" : "—")}</td>
    <td class="num">${w.hops != null ? w.hops.toLocaleString() : "—"}</td>
    <td class="num">${esc(crSigned(w.net))}</td>
    <td>${w.entries.length
        ? w.entries.map((e) => `${sc("ok", e.label)} ${crSigned(e.amount)}`).join(" ")
        : `<span class="muted">nothing logged</span>`}</td>
    <td class="num">${esc(crSigned(w.unexplained))}</td>
    ${known ? `<td class="num" title="${esc(w.upkeep_charges ? w.upkeep_charges[0] + "-" + w.upkeep_charges[1] + " weekly charges possible in this span" : "")}">${
      res ? `${esc(crSigned(res[0]))} … ${esc(crSigned(res[1]))}` : "—"}</td>` : ""}
  </tr>`;
}

// Observation windows, newest first; older months fold to one line carrying
// the month's net and how many windows in it were flagged.
function renderCarrierWindows() {
  const el = $("#carrier-windows");
  const f = (carrierState.data || {}).finance;
  if (!el || !f || f.balance == null) return;
  const known = f.upkeep_known;
  const windows = (f.windows || []).slice().reverse();
  const monthText = (list) => {
    const net = list.reduce((a, w) => a + (w.net || 0), 0);
    const flagged = list.filter((w) => w.beyond_upkeep).length;
    return `${list.length} window${list.length === 1 ? "" : "s"} · net ${esc((net < 0 ? "−" : net > 0 ? "+" : "") + crShort(Math.abs(Math.round(net))))}`
      + (known && flagged ? ` · ${sc("warn", flagged + " flagged")}` : "");
  };
  el.innerHTML = windows.length
    ? `<table class="data-table"><thead><tr>
        <th>Window</th><th class="num">Span</th><th class="num">Jumps</th><th class="num">Net</th>
        <th>Logged</th><th class="num">Unexplained</th>${known ? `<th class="num">After upkeep</th>` : ""}
      </tr></thead><tbody>${foldTableBody(windows, (w) => w.to, carrierState.winMonths,
        (w) => carrierWindowRow(w, known), monthText, known ? 7 : 6)}</tbody></table>`
    : "";
  wireTableFolds(el, carrierState.winMonths, renderCarrierWindows);
}

function renderCarrierHead(c) {
  if (!c) return `<p class="muted">No fleet carrier seen in your journals yet.</p>`;
  const sys = esc(c.system || "");
  return `<h3>${esc(c.name || "Fleet carrier")} ${c.callsign ? `<span class="muted">${esc(c.callsign)}</span>` : ""}</h3>
    <div class="lo-summary">
      <div><span class="sb-big sb-first">${c.system ? `<span class="system" data-system="${sys}">${esc(c.system)}</span>` : "—"}</span><span class="sb-cap">parked in</span></div>
      <div><span class="sb-big">${esc(c.dist_from_sol != null ? Math.round(c.dist_from_sol).toLocaleString() + " ly" : "—")}</span><span class="sb-cap">from Sol</span></div>
      <div><span class="sb-big">${esc(c.balance != null ? fullCr(c.balance) : "—")}</span><span class="sb-cap">carrier balance</span></div>
    </div>
    ${c.timestamp ? `<p class="muted">Position last reported ${esc(tsShort(c.timestamp))}.</p>` : ""}`;
}

async function loadCarrier() {
  if (!carrierState.data) {
    try { carrierState.data = await api("/api/carrier"); }
    catch { $("#carrier-hops").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const d = carrierState.data || {};
  const tot = d.totals || {};
  $("#carrier-head").innerHTML = renderCarrierHead(d.carrier);
  $("#carrier-tritium").innerHTML = renderCarrierTritium(d.tritium || {});
  wireCarrierReserve();
  $("#carrier-finance").innerHTML = renderCarrierFinance(d.finance);
  wireCarrierUpkeep();
  renderCarrierWindows();

  $("#carrier-hop-count").textContent = tot.hops
    ? `(${tot.hops.toLocaleString()} hops · ${Math.round(tot.distance || 0).toLocaleString()} ly · ${(tot.systems || 0).toLocaleString()} systems)`
    : "";
  $("#carrier-hop-note").innerHTML = tot.hops
    ? `${(tot.aboard || 0).toLocaleString()} with you aboard, <strong>${(tot.off_board || 0).toLocaleString()}</strong> while you were elsewhere.
       Arrivals are dated by the jump request's departure time — when the carrier actually
       goes — since a position report can trail the real arrival by hours; the few without a
       matching request are marked <span class="muted">·seen</span> and show when it was
       reported instead.
       ${(tot.exact_hops || 0).toLocaleString()} of ${tot.hops.toLocaleString()} distances are exact.
       The rest are marked <span class="muted">≈</span>: a system neither you nor the carrier
       reported a position for falls back to an offline id64 decode to its boxel origin, which
       runs 8–45 ly out — enough to push a real 499 ly hop over a carrier's 500 ly maximum.
       ${d.cancelled_requests ? `${esc(d.cancelled_requests)} cancelled jump request${d.cancelled_requests === 1 ? "" : "s"} — never counted as movement, and never used to date an arrival.` : ""}`
    : "";

  renderCarrierHops();
  foldIntros($("#tab-carrier"), true);
}

function carrierHopRow(h) {
  const sys = esc(h.system || "");
  // A distance is only exact when BOTH ends are — one boxel-decoded
  // endpoint is enough to push a real 499 ly hop over the 500 ly ceiling.
  const dist = h.distance == null
    ? `<span class="muted">—</span>`
    : `${Math.round(h.distance).toLocaleString()} ly${h.distance_exact ? "" : ` <span class="muted" title="One or both ends came from an offline id64 decode to the boxel origin rather than an exact position, so this is approximate — 8-45 ly out on real data">≈</span>`}`;
  return `<tr>
    <td>${esc(tsShort(h.arrived_at))}${h.arrival_from_departure ? "" : ` <span class="muted" title="No jump request named this system, so this is when the position was reported, not when the carrier arrived">·seen</span>`}</td>
    <td><span class="system" data-system="${sys}">${esc(h.system || "?")}</span></td>
    <td class="num">${dist}</td>
    <td>${h.aboard ? sc("ok", "aboard") : `<span class="muted">off-board</span>`}</td>
  </tr>`;
}

// Hop log, newest first; older months fold to one line: hops, distance, and
// how many happened while you were elsewhere.
function renderCarrierHops() {
  const el = $("#carrier-hops");
  const hops = ((carrierState.data || {}).hops || []).slice().reverse();
  const monthText = (list) => {
    const ly = list.reduce((a, h) => a + (h.distance || 0), 0);
    const off = list.filter((h) => !h.aboard).length;
    return `${list.length} hop${list.length === 1 ? "" : "s"} · ${Math.round(ly).toLocaleString()} ly`
      + (off ? ` · ${off} off-board` : "");
  };
  el.innerHTML = hops.length
    ? `<table class="data-table"><thead><tr>
        <th>Arrived</th><th>System</th><th class="num">Distance</th><th>Aboard</th>
      </tr></thead><tbody>${foldTableBody(hops, (h) => h.arrived_at, carrierState.hopMonths, carrierHopRow, monthText, 4)}</tbody></table>`
    : `<p class="muted" style="padding:0.6rem">No carrier movement in your journals yet.</p>`;
  wireTableFolds(el, carrierState.hopMonths, renderCarrierHops);
}

function wireCarrierReserve() {
  const msg = $("#carrier-reserve-msg");
  const post = async (body, note) => {
    try {
      const t = await api("/api/carrier/tritium", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      carrierState.data.tritium = t;
      $("#carrier-tritium").innerHTML = renderCarrierTritium(t);
      foldIntros($("#carrier-tritium"), true);
      wireCarrierReserve();
      $("#carrier-reserve-msg").textContent = note;
    } catch { msg.textContent = "Couldn't save that."; }
  };
  const setBtn = $("#carrier-reserve-set");
  if (setBtn) setBtn.addEventListener("click", () => {
    const v = Number($("#carrier-reserve-input").value);
    if (!Number.isFinite(v) || v < 0) { msg.textContent = "Enter a number of tonnes."; return; }
    post({ reserve: Math.round(v) }, "Baseline set.");
  });
  const clearBtn = $("#carrier-reserve-clear");
  if (clearBtn) clearBtn.addEventListener("click", () => post({ reserve: null }, "Baseline cleared."));
}

function wireCarrierUpkeep() {
  const msg = $("#carrier-upkeep-msg");
  const post = async (body, note) => {
    try {
      const f = await api("/api/carrier/upkeep", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      carrierState.data.finance = f;
      $("#carrier-finance").innerHTML = renderCarrierFinance(f);
      foldIntros($("#carrier-finance"), true);
      wireCarrierUpkeep();
      renderCarrierWindows();
      $("#carrier-upkeep-msg").textContent = note;
    } catch { if (msg) msg.textContent = "Couldn't save that."; }
  };
  const setBtn = $("#carrier-upkeep-set");
  if (setBtn) setBtn.addEventListener("click", () => {
    const v = Number($("#carrier-upkeep-input").value);
    if (!Number.isFinite(v) || v < 0) { msg.textContent = "Enter a number of credits."; return; }
    post({ weekly: Math.round(v) }, "Upkeep set.");
  });
  const clearBtn = $("#carrier-upkeep-clear");
  if (clearBtn) clearBtn.addEventListener("click", () => post({ weekly: null }, "Upkeep cleared."));
}

// --- missions: accept/complete/fail/abandon, every playstyle ---
// --- missions: what's open now, and everything you've finished --------------
//
// mission_scoring.board() does the work; this lays it out in the Crime tab's
// style. Open: every mission still on your panel, grouped by where it sends
// you, soonest to expire first, with a live countdown. History: every
// finished mission newest first, last 30 days open and older months folded.
const missionsState = {
  data: null, mode: "open", open: new Set(), months: new Set(), go: "",
  filter: { outcome: "all", category: "", donations: false, q: "" },
};

const MISSION_CATEGORY_LABEL = {
  combat: "Combat", courier: "Courier", trade: "Trade", passenger: "Passenger", mining: "Mining",
  salvage: "Salvage", donation: "Donation", exploration: "Exploration", smuggling: "Smuggling",
  on_foot: "On foot", other: "Other",
};
const MISSION_OUTCOME = {
  completed: ["Completed", "good"], failed: ["Failed", "high"], abandoned: ["Abandoned", "warn"],
  lapsed: ["Ran out", "muted-tag"],
};
const MISSION_RECENT_DAYS = 30;

const misCr = (n) => n == null ? "" : n >= 1e9 ? `${(n / 1e9).toFixed(2)}B` : crShort(n);
const misCat = (c) => MISSION_CATEGORY_LABEL[c] || c || "Other";

function misLeft(expiry, now = Date.now()) {
  if (!expiry) return { text: "no time limit", cls: "muted-tag" };
  const s = (new Date(expiry) - now) / 1000;
  if (s <= 0) return { text: "Expired", cls: "high" };
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  const text = d ? `${d}d ${h}h left` : h ? `${h}h ${m}m left` : `${m}m left`;
  return { text, cls: s < 3600 ? "high" : s < 6 * 3600 ? "warn" : "muted-tag" };
}

function misPlace(p, fallback = "") {
  if (!p) return esc(fallback);
  const where = p.settlement || p.station;
  const sys = p.system ? `<span class="system" data-system="${esc(p.system)}">${esc(p.system)}</span>` : "";
  return where ? `${esc(where)}${sys ? ` · ${sys}` : ""}` : sys || esc(fallback);
}

// What the mission asks of you, in a line.
function misTask(c) {
  const bits = [];
  if (c.donation) bits.push(`Donate ${c.donation.toLocaleString()} Cr`);
  if (c.commodity) bits.push(`${c.count ? `${c.count.toLocaleString()} × ` : ""}${c.commodity}`);
  if (c.kill_count) bits.push(`Kill ${c.kill_count}${c.target_type ? ` ${c.target_type}` : ""}${c.target_faction ? ` of ${c.target_faction}` : ""}`);
  else if (c.target_faction && c.category === "combat") bits.push(`vs ${c.target_faction}`);
  if (c.target) bits.push(`Target: ${c.target}${c.target_type && !c.kill_count ? ` (${c.target_type})` : ""}`);
  if (c.passengers) bits.push(`${c.passengers} passenger${c.passengers === 1 ? "" : "s"}${c.passenger_type ? ` (${c.passenger_type})` : ""}${c.passenger_vips ? " · VIP" : ""}${c.passenger_wanted ? " · wanted" : ""}`);
  if (c.wing) bits.push("Wing");
  return bits.map(esc).join(" · ");
}

function misStanding(c) {
  const bits = [c.influence ? `Inf ${c.influence}` : "", c.reputation ? `Rep ${c.reputation}` : ""].filter(Boolean);
  return bits.length ? `<span class="mis-standing" title="Influence and reputation the mission promises its faction">${esc(bits.join(" · "))}</span>` : "";
}

// How far through its time a mission is: accept -> expiry.
function misTimeBar(c, now = Date.now()) {
  if (!c.expiry || !c.accepted_at) return "";
  const a = new Date(c.accepted_at).getTime(), e = new Date(c.expiry).getTime();
  if (!(e > a)) return "";
  const pct = Math.max(0, Math.min(100, ((now - a) / (e - a)) * 100));
  const cls = misLeft(c.expiry, now).cls;
  return `<div class="mis-time" title="${esc(`Taken ${tsShort(c.accepted_at)} · expires ${tsShort(c.expiry)} UTC`)}"><span class="mis-time-fill ${cls}" style="width:${pct.toFixed(1)}%"></span></div>`;
}

// Massacre progress (mission_events._KillCounter): counted per mission from
// your bounties / kill bonds, a pool of on-foot murders, or not countable.
function misKills(c) {
  const k = c.kills;
  if (!k) return "";
  if (!k.mode) return `<div class="cr-sub mis-kills"><span class="muted">Kill progress can't be counted: these kills are murders, and ship murders don't name the victim's faction. You'll see it go ready to hand in when it's done.</span></div>`;
  const pct = Math.min(100, (k.counted / k.need) * 100);
  const done = c.ready;
  const approx = k.mode === "pool"
    ? `${k.raw} ${esc(c.target_faction || "target")} murder${k.raw === 1 ? "" : "s"} on foot since you took it. The journal doesn't say who was a ${esc((c.target_type || "target").toLowerCase().replace(/s$/, ""))}, so this counts every one: the mission may need more.`
    : k.approx === "wing" ? "Counted from your bounties. Past wing massacres needed up to 10 more kills than counted here."
    : k.approx === "type" ? `Counted from your bounties. The game only counts ${esc((c.target_type || "the right type").toLowerCase())}, which bounties don't record, so this can run ahead.`
    : "Counted from your bounties: each kill counts for your oldest unfinished massacre from each issuing faction. Matched the game exactly on 16 of 18 past massacres.";
  const label = done ? `${k.need} / ${k.need} kills · done`
    : `${k.mode === "pool" || k.approx ? "≈ " : ""}${k.counted} / ${k.need} kills${k.mode === "pool" ? " (pool)" : ""}`;
  return `<div class="mis-kills" title="${esc(approx.replace(/<[^>]+>/g, ""))}">
    <div class="mis-kills-head"><span class="${done ? "mis-up" : ""}">${esc(label)}</span>${!done && k.need > k.counted ? ` <span class="muted">· ${esc(k.need - k.counted)} to go</span>` : ""}${k.last_kill && !done ? ` <span class="muted">· last ${esc(tsShort(k.last_kill).slice(11))}</span>` : ""}</div>
    <div class="mis-killbar${k.mode === "pool" || k.approx ? " approx" : ""}"><span style="width:${(done ? 100 : pct).toFixed(1)}%"></span></div>
  </div>`;
}

function misCargo(c) {
  const g = c.cargo;
  if (!g) return "";
  const what = esc(c.commodity || "cargo");
  const n = (v) => esc(Number(v || 0).toLocaleString());
  const done = c.ready;
  const dPct = Math.min(100, (g.delivered / g.need) * 100);
  const aPct = Math.min(100 - dPct, (g.aboard / g.need) * 100);
  const short = g.need - g.delivered - g.aboard;
  const bits = [];
  if (g.delivered) bits.push(`${n(g.delivered)} delivered`);
  if (g.aboard) bits.push(`${n(g.aboard)} aboard`);
  const label = done ? `${n(g.need)} / ${n(g.need)} t ${what} · done`
    : `${n(g.delivered + g.aboard)} / ${n(g.need)} t ${what}`;
  const tail = done ? ""
    : g.enough ? ` <span class="mis-up">· enough to hand in</span>`
    : !g.known ? ` <span class="muted">· hold unknown until the game writes your cargo</span>`
    : g.mode === "delivery" && !g.aboard ? ` <span class="muted">· not aboard: collect it first</span>`
    : ` <span class="muted">· ${n(short)} t to go</span>`;
  const away = (g.elsewhere || []).map((e) => `${n(e.count)} t on ${esc(e.where)}`).join(", ");
  const tip = g.mode === "collect"
    ? "Aboard = loose cargo of this commodity in your ship's hold, shared soonest-expiry first between jobs that want it. Only wing jobs report part-deliveries; a solo job goes in whole when you hand it in."
    : "Aboard = cargo tagged with this mission in your hold. Delivered comes from the game's cargo depot reports.";
  return `<div class="mis-kills mis-cargo" title="${esc(tip)}">
    <div class="mis-kills-head"><span class="${done || g.enough ? "mis-up" : ""}">${label}</span>${!done && bits.length ? ` <span class="muted">(${bits.join(", ")})</span>` : ""}${tail}${!done && g.last_hand_in ? ` <span class="muted">· last hand-in ${esc(tsShort(g.last_hand_in).slice(11))}</span>` : ""}</div>
    <div class="mis-cargobar"><span class="dlv" style="width:${(done ? 100 : dPct).toFixed(1)}%"></span><span class="abd" style="width:${(done ? 0 : aPct).toFixed(1)}%"></span></div>
    ${away && !done ? `<div class="muted">Also ${away}.</div>` : ""}
  </div>`;
}

function misTrip(c) {
  const t = c.trip;
  if (!t) return "";
  const who = `${esc(t.passengers ?? "?")} ${esc((t.type || "passenger").toLowerCase())}${t.passengers === 1 ? "" : "s"} aboard`;
  const flags = [t.vips ? `<span class="tag muted-tag">VIP</span>` : "", t.wanted ? `<span class="tag high">wanted</span>` : ""].join(" ");
  const ly = (v) => `${esc(Number(v).toLocaleString(undefined, { maximumFractionDigits: 1 }))} ly`;
  let head, pct = null;
  if (c.ready || t.arrived) {
    head = `<span class="mis-up">${who} · in ${esc(c.destination.system || "the destination")}: dock to drop them off</span>`;
    pct = 100;
  } else if (t.total_ly != null && t.left_ly != null) {
    pct = t.total_ly > 0 ? Math.min(100, (t.covered_ly / t.total_ly) * 100) : 0;
    head = `${who} · ${ly(t.covered_ly)} of ${ly(t.total_ly)} <span class="muted">· ${ly(t.left_ly)} to go${t.left_ly > t.total_ly ? " (further away than where you took it)" : ""}</span>`;
  } else {
    head = `${who}${t.from_start_ly != null ? ` <span class="muted">· ${ly(t.from_start_ly)} from where you took it; destination not visited, so distance left is unknown</span>` : ""}`;
  }
  const tip = "Passengers board when you accept and leave when you hand in; the journal writes nothing in between. Distance is straight-line from the system you took it in to the destination, measured from where you are now.";
  return `<div class="mis-kills mis-trip" title="${esc(tip)}">
    <div class="mis-kills-head">${head} ${flags}</div>
    ${pct != null ? `<div class="mis-tripbar${c.ready || t.arrived ? " done" : ""}"><span style="width:${pct.toFixed(1)}%"></span></div>` : ""}
  </div>`;
}

function misStackPanel(stacks) {
  if (!stacks || !stacks.length) return "";
  return `<div class="cr-panel"><div class="cr-ftitle">Massacre stacks</div>
    ${stacks.map((s) => `<div class="cr-place-row"><span class="cr-place">${esc(s.target_faction)}</span>${s.system ? ` <span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span>` : ""}
      <div class="muted">${esc(s.missions)} mission${s.missions === 1 ? "" : "s"} · ${esc(s.reward.toLocaleString())} Cr${s.issuers ? ` · <b class="mis-reward">${esc(s.kills_left)}</b> kills to clear (${esc(s.issuers)} issuer${s.issuers === 1 ? "" : "s"})` : ""}${s.untracked ? ` · ${esc(s.untracked)} not countable per mission` : ""}</div></div>`).join("")}
    <p class="muted cr-note">One kill counts for one mission per issuing faction, so a stack clears after the biggest issuer's total, not the sum.</p></div>`;
}

function misOpenCard(c) {
  const left = misLeft(c.expiry);
  const pill = c.expired ? `<span class="tag high cr-pill">Expired · will fail</span>`
    : c.ready ? `<span class="tag good cr-pill">Ready to hand in</span>`
    : `<span class="tag ${left.cls} cr-pill" data-mis-expiry="${esc(c.expiry || "")}">${esc(left.text)}</span>`;
  const goLabel = c.ready ? "Hand in at" : c.local ? "Work in" : "Go to";
  const go = misPlace(c.go, "somewhere nearby");
  const reward = c.reward ? `<span class="mis-reward">${esc(c.reward.toLocaleString())} Cr</span>` : c.donation ? "" : `<span class="muted">no credit reward</span>`;
  return `<div class="cr-card mis-card${c.ready ? " mis-ready" : c.expired ? " mis-expired" : ""}">
    <div class="cr-head">
      <span class="cr-place">${esc(c.name || "Unnamed mission")}</span>
      <span class="tag muted-tag">${esc(misCat(c.category))}</span>
      ${pill}
    </div>
    <div class="mis-go"><span class="muted">${esc(goLabel)}</span> ${go}${c.local && !c.ready ? ` <span class="muted">(no fixed spot: crash site or local job)</span>` : ""}</div>
    ${misTask(c) ? `<div class="cr-sub">${misTask(c)}</div>` : ""}
    ${misKills(c)}
    ${misCargo(c)}
    ${misTrip(c)}
    <div class="cr-sub">${reward}${misStanding(c) ? ` · ${misStanding(c)}` : ""} · for ${esc(c.faction || "?")} · taken ${esc(tsShort(c.accepted_at))} at ${misPlace(c.from, "?")}</div>
    ${misTimeBar(c)}
  </div>`;
}

function misHistoryCard(c) {
  const [label, cls] = MISSION_OUTCOME[c.outcome] || [c.outcome, ""];
  const open = missionsState.open.has(c.mission_id);
  const money = c.outcome === "completed"
    ? [c.paid ? `<span class="mis-reward">${esc(c.paid.toLocaleString())} Cr</span>${c.reward && c.reward !== c.paid ? ` <span class="muted">(offered ${esc(c.reward.toLocaleString())})</span>` : ""}` : "",
       c.donated ? `donated ${esc(c.donated.toLocaleString())} Cr` : ""].filter(Boolean).join(" · ")
    : [c.reward ? `<span class="muted">${esc(c.reward.toLocaleString())} Cr missed</span>` : "",
       c.fine ? `<span class="cr-owed">${esc(c.fine.toLocaleString())} Cr fine</span>` : ""].filter(Boolean).join(" · ");
  const extras = [...(c.materials || []), ...(c.commodities || [])].map((m) => `${m.name}${m.count > 1 ? ` ×${m.count}` : ""}`);
  const took = c.accepted_at && c.resolved_at ? misDuration(c.accepted_at, c.resolved_at) : "";
  const effects = (c.effects || []).filter((e) => e.influence || e.reputation)
    .map((e) => `<span class="${/Down|Bad/.test(e.influence_trend || "") ? "cr-owed" : "mis-up"}">${esc(e.faction)}${e.influence ? ` inf ${esc(e.influence)}` : ""}${e.reputation ? ` rep ${esc(e.reputation)}` : ""}</span>`).join(" · ");
  const detail = open ? `<div class="ms-detail mis-detail">
      <div><span class="muted">Taken</span> ${esc(tsShort(c.accepted_at) || "before your journals")}${c.from && c.from.system ? ` at ${misPlace(c.from)}` : ""}</div>
      ${c.destination && (c.destination.system || c.destination.station || c.destination.settlement) ? `<div><span class="muted">Destination</span> ${misPlace(c.destination)}</div>` : ""}
      ${c.turned_in ? `<div><span class="muted">Handed in</span> ${misPlace(c.turned_in)} · ${esc(tsShort(c.resolved_at))}</div>` : `<div><span class="muted">${esc(label)}</span> ${esc(tsShort(c.resolved_at))}</div>`}
      ${c.expiry ? `<div><span class="muted">Deadline was</span> ${esc(tsShort(c.expiry))}</div>` : ""}
      ${misTask(c) ? `<div><span class="muted">Task</span> ${misTask(c)}</div>` : ""}
      ${extras.length ? `<div><span class="muted">Also got</span> ${esc(extras.join(", "))}</div>` : ""}
      ${effects ? `<div><span class="muted">Effects</span> ${effects}</div>` : ""}
      <div class="muted">Mission ID ${esc(c.mission_id)}</div>
    </div>` : "";
  return `<div class="cr-card mis-card mis-${esc(c.outcome)}" data-mis-id="${esc(c.mission_id)}">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(c.resolved_at))}</span>
      <span class="cr-place">${esc(c.name || "Unnamed mission")}</span>
      <span class="tag muted-tag">${esc(misCat(c.category))}</span>
      <span class="tag ${cls} cr-pill">${esc(label)}</span>
    </div>
    <div class="cr-sub">${money ? `${money} · ` : ""}${esc(c.faction || "?")}${c.from && c.from.system ? ` · from ${misPlace(c.from)}` : ""}${took ? ` · ${esc(took)}` : ""}</div>
    ${!open && extras.length ? `<div class="cr-sub">+ ${esc(extras.join(", "))}</div>` : ""}
    ${detail}
  </div>`;
}

function misDuration(a, b) {
  const s = (new Date(b) - new Date(a)) / 1000;
  if (!(s >= 0)) return "";
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.round((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

function renderMissionsSummary() {
  const d = missionsState.data, k = d.kpis;
  const nextLeft = k.next_expiry ? misLeft(k.next_expiry) : null;
  $("#missions-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(k.active)}</span><span class="sb-cap">open missions${k.ready ? ` · ${esc(k.ready)} ready to hand in` : ""}${k.expired ? ` · <span class="cr-owed">${esc(k.expired)} expired</span>` : ""}</span></div>
    <div><span class="sb-big">${esc(misCr(k.on_board) || "0")}</span><span class="sb-cap">Cr waiting on the board</span></div>
    <div title="${esc(k.next_expiry ? `${tsShort(k.next_expiry)} UTC` : "")}"><span class="sb-big" data-mis-expiry-kpi="${esc(k.next_expiry || "")}">${esc(nextLeft ? nextLeft.text.replace(" left", "") : "—")}</span><span class="sb-cap">until the next one expires</span></div>
    <div><span class="sb-big">${esc(misCr(k.earned))}</span><span class="sb-cap">Cr earned from ${esc(k.completed.toLocaleString())} completed</span></div>
    <div title="Completed out of every finished mission: ${esc(k.completed)} completed, ${esc(k.failed)} failed, ${esc(k.abandoned)} abandoned, ${esc(k.lapsed)} ran out"><span class="sb-big">${esc(k.success_rate != null ? Math.round(k.success_rate * 100) + "%" : "—")}</span><span class="sb-cap">success · ${esc(k.failed)} failed · ${esc(k.abandoned)} abandoned${k.lapsed ? ` · ${esc(k.lapsed)} ran out` : ""}</span></div>
    ${k.donated ? `<div><span class="sb-big">${esc(misCr(k.donated))}</span><span class="sb-cap">Cr donated to factions</span></div>` : ""}
  </div>`;
  $$("#missions-modes .nhmode").forEach((b) => {
    b.classList.toggle("on", b.dataset.mismode === missionsState.mode);
    if (b.dataset.mismode === "open") b.textContent = `Open (${k.active})`;
    if (b.dataset.mismode === "history") b.textContent = `History (${d.history.length.toLocaleString()})`;
  });
}

function misOpenGroups(active) {
  const groups = new Map();
  for (const c of active) {
    const key = (c.go && c.go.system) || "Unknown system";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(c);
  }
  return [...groups.entries()].map(([system, list]) => ({
    system, list, reward: list.reduce((s, c) => s + (c.expired ? 0 : c.reward || 0), 0),
    ready: list.filter((c) => c.ready).length, soonest: list.map((c) => c.expiry).filter(Boolean).sort()[0],
  })).sort((a, b) => (a.soonest || "9") < (b.soonest || "9") ? -1 : 1);
}

function renderMissionsOpen() {
  const d = missionsState.data;
  $("#missions-filters").innerHTML = "";
  const groups = misOpenGroups(d.active);
  const shown = missionsState.go ? groups.filter((g) => g.system === missionsState.go) : groups;
  $("#missions-list").innerHTML = d.active.length ? shown.map((g) => `
    <div class="mis-group"><span class="system" data-system="${esc(g.system)}">${esc(g.system)}</span>
      <span class="muted">${esc(g.list.length)} mission${g.list.length === 1 ? "" : "s"}${g.reward ? ` · ${esc(g.reward.toLocaleString())} Cr` : ""}${g.ready ? ` · ${esc(g.ready)} ready` : ""}</span></div>
    ${g.list.map(misOpenCard).join("")}`).join("")
    : `<p class="muted cr-note">No open missions. Anything you take shows up here the moment the journal logs it.</p>`;
  const snap = d.snapshot_at ? `Checked against your mission panel as the game listed it at login, ${tsShort(d.snapshot_at)} UTC; anything taken since comes straight from the journal.` : "";
  $("#missions-rail").innerHTML = `<div class="cr-panel"><div class="cr-ftitle">Where they take you</div>
      ${groups.length ? groups.map((g) => `<button type="button" class="mis-dest${missionsState.go === g.system ? " on" : ""}" data-mis-go="${esc(g.system)}">
        <span class="cr-place">${esc(g.system)}</span>
        <span class="muted">${esc(g.list.length)} · ${esc(misCr(g.reward) || "0")} Cr${g.soonest ? ` · first ends ${esc(misLeft(g.soonest).text.replace(" left", ""))}` : ""}</span></button>`).join("")
        : `<p class="muted cr-note">Nothing open.</p>`}
      ${missionsState.go ? `<button type="button" class="cr-more" data-mis-go="">Show every system</button>` : ""}
    </div>
    ${misStackPanel(d.massacre_stacks)}
    ${misFactionPanel(d.active.map((c) => ({ faction: c.faction, reward: c.reward })), "Who you're working for")}
    ${snap ? `<p class="muted cr-note">${esc(snap)}</p>` : ""}`;
  $$("#missions-rail [data-mis-go]").forEach((b) => b.addEventListener("click", () => {
    missionsState.go = missionsState.go === b.dataset.misGo ? "" : b.dataset.misGo;
    renderMissionsOpen();
  }));
  wireSystemClicks($("#missions-list"));
}

function misFactionPanel(rows, title) {
  const by = new Map();
  for (const r of rows) {
    if (!r.faction) continue;
    const f = by.get(r.faction) || { n: 0, cr: 0 };
    f.n += 1; f.cr += r.reward || 0; by.set(r.faction, f);
  }
  if (!by.size) return "";
  return `<div class="cr-panel"><div class="cr-ftitle">${esc(title)}</div>
    ${[...by.entries()].sort((a, b) => b[1].n - a[1].n).map(([f, v]) => `<div class="cr-place-row"><span class="cr-place">${esc(f)}</span>
      <div class="muted">${esc(v.n)} mission${v.n === 1 ? "" : "s"}${v.cr ? ` · ${esc(v.cr.toLocaleString())} Cr` : ""}</div></div>`).join("")}</div>`;
}

function misFilterHistory(rows) {
  const f = missionsState.filter, q = f.q.trim().toLowerCase();
  return rows.filter((c) => (f.outcome === "all" || c.outcome === f.outcome)
    && (!f.category || c.category === f.category)
    && (f.donations || f.category === "donation" || c.category !== "donation")
    && (!q || [c.name, c.faction, c.from && c.from.system, c.from && c.from.station, c.destination && c.destination.system,
               c.destination && c.destination.station, c.destination && c.destination.settlement, c.target, c.commodity]
      .some((v) => v && String(v).toLowerCase().includes(q))));
}

function renderMissionsHistory() {
  const d = missionsState.data, f = missionsState.filter;
  const chip = (group, value, label) => `<button type="button" class="rmode${f[group] === value ? " on" : ""}" data-misf="${group}" data-misv="${esc(value)}">${esc(label)}</button>`;
  const cats = d.by_category.map((s) => `<option value="${esc(s.category)}"${f.category === s.category ? " selected" : ""}>${esc(misCat(s.category))}</option>`).join("");
  const donations = d.history.filter((c) => c.category === "donation").length;
  if (!$("#missions-q")) {
    $("#missions-filters").innerHTML = `
      <div class="route-modes" id="missions-outcomes"></div>
      <select id="missions-cat" class="cr-select"><option value="">Every kind</option>${cats}</select>
      <label class="muted mis-check"><input type="checkbox" id="missions-dons"${f.donations ? " checked" : ""}> Show ${esc(donations.toLocaleString())} donations</label>
      <input type="search" id="missions-q" class="cr-select" placeholder="Search name, faction, system, target…" value="${esc(f.q)}">`;
    $("#missions-cat").addEventListener("change", (e) => { f.category = e.target.value; renderMissionsHistory(); });
    $("#missions-dons").addEventListener("change", (e) => { f.donations = e.target.checked; renderMissionsHistory(); });
    $("#missions-q").addEventListener("input", (e) => { f.q = e.target.value; renderMissionsHistory(); });
  }
  $("#missions-outcomes").innerHTML = chip("outcome", "all", "All") + chip("outcome", "completed", "Completed")
    + chip("outcome", "failed", "Failed") + chip("outcome", "abandoned", "Abandoned") + chip("outcome", "lapsed", "Ran out");
  $$("#missions-outcomes [data-misf]").forEach((b) => b.addEventListener("click", () => {
    f[b.dataset.misf] = b.dataset.misv; renderMissionsHistory();
  }));

  const rows = misFilterHistory(d.history);
  const filtered = f.outcome !== "all" || f.category || f.q.trim();
  let recent = rows, months = [];
  if (!filtered && rows.length) {
    const cut = new Date(new Date(rows[0].resolved_at || rows[0].accepted_at).getTime() - MISSION_RECENT_DAYS * 86400000).toISOString();
    const m = new Map(); recent = [];
    for (const c of rows) {
      const t = c.resolved_at || c.accepted_at || "";
      if (t >= cut) { recent.push(c); continue; }
      const key = t.slice(0, 7) || "unknown";
      if (!m.has(key)) m.set(key, []);
      m.get(key).push(c);
    }
    months = [...m.entries()];
  }
  const monthHtml = months.map(([month, list]) => {
    const open = missionsState.months.has(month);
    const earned = list.reduce((s, c) => s + (c.paid || 0), 0);
    const bad = list.filter((c) => c.outcome !== "completed").length;
    return `<div class="cr-month" data-month="${esc(month)}"><span>${open ? "▾" : "▸"}</span> ${esc(month)} · ${esc(list.length)} mission${list.length === 1 ? "" : "s"}${earned ? ` · ${esc(misCr(earned))} Cr` : ""}${bad ? ` · ${esc(bad)} not completed` : ""}</div>
      ${open ? list.map(misHistoryCard).join("") : ""}`;
  }).join("");
  $("#missions-list").innerHTML = rows.length ? `<div class="muted mis-count">${esc(rows.length.toLocaleString())} mission${rows.length === 1 ? "" : "s"}${!f.donations && f.category !== "donation" && donations ? " · donations hidden" : ""} · click one for its details</div>` + recent.map(misHistoryCard).join("") + monthHtml
    : `<p class="muted cr-note">${d.history.length ? "Nothing matches these filters." : "No finished missions in your journals yet."}</p>`;
  $$("#missions-list .mis-card[data-mis-id]").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system")) return;
    const id = +el.dataset.misId;
    if (missionsState.open.has(id)) missionsState.open.delete(id); else missionsState.open.add(id);
    renderMissionsHistory();
  }));
  $$("#missions-list .cr-month").forEach((el) => el.addEventListener("click", () => {
    const m = el.dataset.month;
    if (missionsState.months.has(m)) missionsState.months.delete(m); else missionsState.months.add(m);
    renderMissionsHistory();
  }));
  wireSystemClicks($("#missions-list"));

  const catRows = d.by_category.map((s) => {
    const done = s.completed + s.failed + s.abandoned + s.lapsed;
    const pct = (n) => (done ? (n / done) * 100 : 0).toFixed(1);
    return `<button type="button" class="mis-cat${f.category === s.category ? " on" : ""}" data-mis-cat="${esc(s.category)}">
      <div><span class="cr-place">${esc(misCat(s.category))}</span> <span class="muted">${esc(done.toLocaleString())}${s.earned ? ` · ${esc(misCr(s.earned))} Cr` : ""}</span></div>
      <div class="mis-split" title="${esc(`${s.completed} completed · ${s.failed} failed · ${s.abandoned} abandoned · ${s.lapsed} ran out`)}">
        <span class="ok" style="width:${pct(s.completed)}%"></span><span class="bad" style="width:${pct(s.failed)}%"></span><span class="meh" style="width:${pct(s.abandoned + s.lapsed)}%"></span></div>
    </button>`;
  }).join("");
  const facs = d.factions.slice(0, 12).map((x) => `<div class="cr-place-row"><span class="cr-place">${esc(x.faction)}</span>
    <div class="muted">${esc(x.missions)} mission${x.missions === 1 ? "" : "s"} · ${esc(x.completed)} completed${x.earned ? ` · ${esc(misCr(x.earned))} Cr` : ""}${x.systems.length ? ` · ${x.systems.slice(0, 2).map((s) => `<span class="system" data-system="${esc(s)}">${esc(s)}</span>`).join(", ")}` : ""}</div></div>`).join("");
  $("#missions-rail").innerHTML = `<div class="cr-panel"><div class="cr-ftitle">By kind</div>
      <div class="muted cr-note"><span class="mis-key ok"></span> completed <span class="mis-key bad"></span> failed <span class="mis-key meh"></span> abandoned or ran out</div>${catRows}</div>
    <div class="cr-panel"><div class="cr-ftitle">Factions you've worked for</div>${facs || `<p class="muted cr-note">None yet.</p>`}</div>`;
  $$("#missions-rail [data-mis-cat]").forEach((b) => b.addEventListener("click", () => {
    f.category = f.category === b.dataset.misCat ? "" : b.dataset.misCat;
    $("#missions-cat").value = f.category;
    renderMissionsHistory();
  }));
  wireSystemClicks($("#missions-rail"));
}

function setMissionsMode(mode) {
  missionsState.mode = mode;
  $("#missions-filters").innerHTML = "";
  renderMissions();
}

function renderMissions() {
  if (!missionsState.data) return;
  renderMissionsSummary();
  if (missionsState.mode === "history") renderMissionsHistory(); else renderMissionsOpen();
}

// Countdowns tick without a refetch.
function misTick() {
  if (activeTab !== "missions") return;
  $$("[data-mis-expiry]").forEach((el) => {
    if (!el.dataset.misExpiry) return;
    const l = misLeft(el.dataset.misExpiry);
    el.textContent = l.text;
    el.className = `tag ${l.cls} cr-pill`;
  });
  const k = $("[data-mis-expiry-kpi]");
  if (k && k.dataset.misExpiryKpi) k.textContent = misLeft(k.dataset.misExpiryKpi).text.replace(" left", "");
}

function activateMissionsTab() {
  if (!activateMissionsTab._inited) {
    $$("#missions-modes .nhmode").forEach((b) => b.addEventListener("click", () => setMissionsMode(b.dataset.mismode)));
    setInterval(misTick, 30000);
    activateMissionsTab._inited = true;
  }
  loadMissions();
}

async function loadMissions() {
  if (!missionsState.data) {
    try { missionsState.data = await api("/api/missions/board"); }
    catch { $("#missions-list").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`; return; }
  }
  renderMissions();
}

// --- mining: sessions dashboard (mining_sessions.py) ---
//
// Same language as the Crime tab: a KPI row, filter chips, one card per
// mining session newest first, anything older than a month folded into its
// month, and a rail ranking the places you've mined by your own yield. Raw
// journal events only appear inside an expanded card — the 6,000-row log
// this tab used to open on was mostly "Drone launched · Collection".
const miningState = { log: null, hotspots: null, finder: null, ore: null,
                       mode: "sessions",
                       // Ring or planetary, and the last view open in each.
                       scope: "ring", modes: { ring: "sessions", planetary: "bodies" },
                       bodies: null, bodyShown: 60,
                       deposits: null, depositOpen: new Set(), position: null,
                       bodyFilter: { status: "all", metallic: false, sort: "lead" },
                       // Keyed by gap so flipping between thresholds and back
                       // doesn't refetch — each gap is a different grouping.
                       sessions: {}, sessionGap: 45,
                       sessionOpen: new Set(), months: new Set(),
                       place: null, placesAll: false, placeRank: "cr",
                       filter: { fate: "any", salvage: false } };

function setMiningMode(mode) {
  if (!$(`#mining-modes .nhmode[data-mmode="${mode}"]`)) mode = "sessions";
  miningState.mode = mode;
  miningState.modes[miningState.scope] = mode;
  $$("#mining-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.mmode === mode));
  $$(".mining-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.mmode !== mode));
  if (mode === "systems") loadMiningSystems();
  if (mode === "bodies") loadMiningBodies();
  if (mode === "deposits") loadMiningDeposits();
  if (mode === "sessions") loadMiningSessions();
  if (mode === "hotspots") loadMiningHotspots();
  if (mode === "finder") initMiningFinder();
}

// Ring and planetary mining share the Sessions view and nothing else.
function setMiningScope(scope) {
  if (scope !== "planetary") scope = "ring";
  if (scope !== miningState.scope) {
    miningState.place = null;
    miningState.placesAll = false;
  }
  miningState.scope = scope;
  store.set("mining-scope", scope);
  $$("#mining-scopes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.mscope === scope));
  $$("#mining-modes .nhmode").forEach((b) => b.classList.toggle("hidden", !b.dataset.min.split(" ").includes(scope)));
  setMiningMode(miningState.modes[scope]);
}

// --- pure helpers (tests/test_mining_session_render.js) ---
const MINING_RECENT_DAYS = 30;
// Below this, a rate is noise: 2 t refined in the minute before logging off
// reads as 120 t/h. Cards and the places rail both leave such rates out.
const MINING_RATE_MIN_MINUTES = 10;

const MINING_KIND_LABEL = {
  prospected: "Prospected", refined: "Refined", cracked: "Cracked",
  drone_launched: "Limpet", material_collected: "Material",
  srv_deployed: "Rhino deployed", srv_recovered: "Rhino recovered",
};

function fmtMins(m) {
  if (!m) return "—";
  const mins = Math.round(m);
  if (mins < 1) return "<1m";
  return mins < 60 ? `${mins}m` : `${Math.floor(mins / 60)}h ${mins % 60}m`;
}

function miningPlaceKey(s) {
  return s.ring || s.body || s.system || "Unknown location";
}

// A rate worth showing, or null when the session is too short to mean much.
function miningRate(amount, minutes) {
  if (!minutes || minutes < MINING_RATE_MIN_MINUTES || amount == null) return null;
  return amount / (minutes / 60);
}

// Fuel is avoided cost over a wide price spread, so any credit figure that
// includes it is marked approximate.
function miningValueLabel(value, fuelValue) {
  return `${fuelValue ? "~" : ""}${abbrevNum(Math.round(value || 0))}`;
}

function miningFilterActive(f, place) {
  return f.fate !== "any" || !!place;
}

// The sessions response cut down to ring or planetary mining, with its headline
// figures re-totalled to match. Planetary means the Rhino: limpets collecting
// salvage near a planet stay with the rings' limpet-only groups, as does a
// session with neither ring nor body.
function miningIsPlanetary(s) {
  return !!s.surface && (!s.limpet_only || !!s.rhino);
}

function miningScopeView(d, scope) {
  if (!d) return null;
  const sessions = (d.sessions || []).filter((s) => miningIsPlanetary(s) === (scope === "planetary"));
  const mined = sessions.filter((s) => !s.limpet_only);
  const sum = (key) => mined.reduce((a, s) => a + (s[key] || 0), 0);
  const tons = sum("tons"), minutes = sum("duration_minutes"), prospected = sum("prospected");
  const fuel = d.fuel_value_basis ? sum("fuel_value") : null;
  const value = sum("sold_value") + (fuel || 0);
  const byCommodity = {};
  for (const s of mined) {
    for (const [c, t] of Object.entries(s.tons_by_commodity || {})) byCommodity[c] = (byCommodity[c] || 0) + t;
  }
  return { ...d, sessions, overview: { ...(d.overview || {}),
    sessions: mined.length, limpet_only_sessions: sessions.length - mined.length,
    tons, minutes, tons_per_hour: minutes ? tons / (minutes / 60) : null,
    prospected, hit_rate: prospected ? sum("prospect_hits") / prospected : null,
    rings: new Set(mined.map((s) => s.ring).filter(Boolean)).size,
    surface_sites: new Set(mined.filter((s) => s.surface).map((s) => s.body)).size,
    sold_tons: sum("sold_tons"), sold_value: sum("sold_value"),
    fuel_tons: sum("fuel_tons"), fuel_value: fuel, lost_tons: sum("lost_tons"),
    total_value: value, value_per_hour: minutes ? value / (minutes / 60) : null,
    tons_by_commodity: byCommodity } };
}

function miningFilterSessions(sessions, f, place) {
  return sessions.filter((s) => {
    if (s.limpet_only && !f.salvage) return false;
    if (f.fate === "sold" && !s.sold_tons) return false;
    if (f.fate === "fuel" && !s.fuel_tons) return false;
    if (place && miningPlaceKey(s) !== place) return false;
    return true;
  });
}

// Sessions within MINING_RECENT_DAYS of the newest stay out as cards; older
// ones fold into their month. With a filter on, nothing folds (as on Crime).
function miningFoldMonths(sessions, filtered) {
  if (filtered || !sessions.length) return { recent: sessions, months: [] };
  const newest = new Date(sessions[0].started_at);
  if (!Number.isFinite(newest.getTime())) return { recent: sessions, months: [] };
  const cut = new Date(newest.getTime() - MINING_RECENT_DAYS * 86400000).toISOString();
  const recent = [], months = new Map();
  for (const s of sessions) {
    if ((s.started_at || "") >= cut) { recent.push(s); continue; }
    const m = (s.started_at || "unknown").slice(0, 7);
    if (!months.has(m)) months.set(m, []);
    months.get(m).push(s);
  }
  return { recent, months: [...months.entries()].map(([month, list]) => ({ month, sessions: list })) };
}

// Probed hotspots keyed by "system|ring". A ring probed twice logs two
// SAASignalsFound rows, and not always with the same spelling ("tritium" one
// visit, "Tritium" the next); merge case-insensitively, keep the highest count
// and the capitalised name.
function miningHotspotIndex(hotspots) {
  const idx = new Map();
  for (const h of hotspots || []) {
    if (!h.body) continue;
    const key = `${h.system || ""}|${h.body}`;
    const have = idx.get(key) || {};
    for (const x of h.hotspots || []) {
      if (!x.commodity) continue;
      const k = x.commodity.toLowerCase();
      const prev = have[k];
      const name = prev && /^[A-Z]/.test(prev.name) ? prev.name
        : x.commodity.charAt(0).toUpperCase() + x.commodity.slice(1);
      have[k] = { name, count: Math.max(prev ? prev.count : 0, x.count || 1) };
    }
    idx.set(key, have);
  }
  return idx;
}

function miningSessionHotspots(s, index) {
  if (!s.ring || !index) return [];
  const found = index.get(`${s.system || ""}|${s.ring}`);
  return found ? Object.values(found).map((x) => [x.name, x.count]).sort((a, b) => b[1] - a[1]) : [];
}

// Every place you've mined, with your own yield there. Limpet-only salvage
// groups are left out: no asteroid was touched.
function miningPlaces(sessions, rankBy = "cr") {
  const byKey = new Map();
  for (const s of sessions) {
    if (s.limpet_only) continue;
    const key = miningPlaceKey(s);
    if (!byKey.has(key)) {
      byKey.set(key, { place: key, system: s.system || null, ring: s.ring || null, surface: !!s.surface,
        sessions: 0, tons: 0, minutes: 0, value: 0, fuel_value: 0, last: "", commodities: {} });
    }
    const p = byKey.get(key);
    p.sessions += 1;
    p.tons += s.tons || 0;
    p.minutes += s.duration_minutes || 0;
    p.value += s.total_value || 0;
    p.fuel_value += s.fuel_value || 0;
    if ((s.started_at || "") > p.last) p.last = s.started_at || "";
    for (const [c, t] of Object.entries(s.tons_by_commodity || {})) p.commodities[c] = (p.commodities[c] || 0) + t;
  }
  const places = [...byKey.values()].map((p) => ({
    ...p,
    tons_per_hour: miningRate(p.tons, p.minutes),
    value_per_hour: miningRate(p.value, p.minutes),
    ranked: p.minutes >= MINING_RATE_MIN_MINUTES,
  }));
  const metric = (p) => (rankBy === "t" ? p.tons_per_hour : p.value_per_hour) || 0;
  const tie = (p) => (rankBy === "t" ? p.value_per_hour : p.tons_per_hour) || 0;
  return places.sort((a, b) =>
    (b.ranked - a.ranked) || (metric(b) - metric(a)) || (tie(b) - tie(a)) || (b.tons - a.tons));
}

// Stable colour per commodity, so Platinum is the same blue on every card.
const MINING_COMMODITY_COLOURS = {
  "Tritium": "#4dd0e1", "Platinum": "#c9d3e6", "Low Temp. Diamonds": "#9fd8ff", "Painite": "#ff6b6b",
  "Osmium": "#7f9cf0", "Palladium": "#e2cc2a", "Gold": "#ffc94d", "Silver": "#a7b0c4",
  "Void Opal": "#c79bff", "Monazite": "#6bd16b", "Alexandrite": "#ff7eb3", "Bromellite": "#d9f0ff",
  "Grandidierite": "#3fc79a", "Musgravite": "#d9894a", "Rhodplumsite": "#e57ad9", "Serendibite": "#8ccf1e",
  "Benitoite": "#5aa9ff", "Thortveitite": "#ff9f5a",
};
const MINING_FALLBACK_COLOURS = ["#b9a7ff", "#8a93ad", "#d4a373", "#76c7a0", "#e8a0bf", "#9bb0d6"];

function miningCommodityColour(name) {
  if (MINING_COMMODITY_COLOURS[name]) return MINING_COMMODITY_COLOURS[name];
  let h = 0;
  for (const ch of String(name || "")) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return MINING_FALLBACK_COLOURS[h % MINING_FALLBACK_COLOURS.length];
}

// A stacked bar of tons by commodity, labelled underneath.
function miningCommodityBar(byCommodity, maxLabels = 4) {
  const rows = Object.entries(byCommodity || {}).filter(([, t]) => t > 0).sort((a, b) => b[1] - a[1]);
  const total = rows.reduce((a, [, t]) => a + t, 0);
  if (!total) return "";
  const segs = rows.map(([c, t]) =>
    `<span class="mn-seg" style="width:${(t / total * 100).toFixed(2)}%;background:${miningCommodityColour(c)}" title="${esc(`${c}: ${t.toLocaleString()} t`)}"></span>`).join("");
  const labels = rows.slice(0, maxLabels).map(([c, t]) =>
    `<span class="mn-key"><span class="mn-swatch" style="background:${miningCommodityColour(c)}"></span>${esc(c)} ${esc(t.toLocaleString())} t</span>`).join("");
  const more = rows.length > maxLabels ? `<span class="muted">+${rows.length - maxLabels} more</span>` : "";
  return `<div class="mn-bar">${segs}</div><div class="mn-keys">${labels}${more}</div>`;
}

// What a session's raw events add up to, ten minutes at a time: a 466-event
// session reads as five lines. Quiet stretches (the run back to the carrier
// to unload) show as a gap rather than empty rows.
const MINING_BUCKET_MINUTES = 10;

function miningEventBuckets(records, minutes = MINING_BUCKET_MINUTES) {
  const out = [];
  let cur = null;
  for (const r of records || []) {
    const t = new Date(r.timestamp).getTime();
    if (!Number.isFinite(t)) continue;
    const start = Math.floor(t / (minutes * 60000)) * minutes * 60000;
    if (!cur || cur.start !== start) {
      if (cur && start - cur.start > minutes * 60000) out.push({ gap: Math.round((start - cur.start) / 60000) - minutes });
      cur = { start, prospected: 0, hits: 0, refined: {}, limpets: {}, cracked: 0, materials: 0, other: 0 };
      out.push(cur);
    }
    if (r.kind === "prospected") {
      cur.prospected += 1;
      if (r.content && !/low/i.test(r.content)) cur.hits += 1;
    } else if (r.kind === "refined" && r.commodity) {
      cur.refined[r.commodity] = (cur.refined[r.commodity] || 0) + 1;
    } else if (r.kind === "drone_launched" && r.drone_type) {
      cur.limpets[r.drone_type] = (cur.limpets[r.drone_type] || 0) + 1;
    } else if (r.kind === "cracked") {
      cur.cracked += 1;
    } else if (r.kind === "material_collected") {
      cur.materials += r.count || 1;
    } else {
      cur.other += 1;
    }
  }
  return out;
}

function miningBucketLine(b) {
  if (b.gap != null) return `<div class="mn-gap muted">· ${esc(fmtMins(b.gap))} quiet ·</div>`;
  const hhmm = new Date(b.start).toISOString().slice(11, 16);
  const refined = Object.entries(b.refined).sort((a, c) => c[1] - a[1])
    .map(([c, n]) => `<span class="mn-key"><span class="mn-swatch" style="background:${miningCommodityColour(c)}"></span>${esc(c)} ${esc(n)} t</span>`).join("");
  const bits = [
    b.prospected ? `${b.prospected} prospected (${b.hits} worth it)` : "",
    b.cracked ? `${b.cracked} cracked` : "",
    Object.entries(b.limpets).map(([k, n]) => `${k} ×${n}`).join(", "),
    b.materials ? `${b.materials} raw materials` : "",
    b.other ? `${b.other} other` : "",
  ].filter(Boolean).join(" · ");
  return `<div class="mn-bucket"><span class="muted mn-time">${esc(hhmm)}</span>${refined}<span class="muted">${esc(bits)}</span></div>`;
}

function miningEventDetail(r) {
  if (r.kind === "prospected") {
    const mats = (r.materials || []).map((m) => `${m.name}${m.proportion != null ? ` ${m.proportion.toFixed(1)}%` : ""}`).join(", ");
    return [r.content, mats, r.motherlode ? `motherlode: ${r.motherlode}` : ""].filter(Boolean).join(" · ");
  }
  if (r.kind === "refined") return r.commodity || "";
  if (r.kind === "cracked") return r.body || "";
  if (r.kind === "drone_launched") return r.drone_type || "";
  if (r.kind === "material_collected") return `${r.name || ""}${r.count ? ` ×${r.count}` : ""}`;
  return "";
}

// The raw events themselves, with back-to-back identical lines merged
// ("Limpet · Collection ×6").
function miningEventRuns(records) {
  const runs = [];
  for (const r of records || []) {
    const label = MINING_KIND_LABEL[r.kind] || r.kind || "event";
    const detail = miningEventDetail(r);
    const last = runs[runs.length - 1];
    if (last && last.label === label && last.detail === detail) { last.count += 1; last.end = r.timestamp; continue; }
    runs.push({ label, detail, count: 1, start: r.timestamp, end: r.timestamp });
  }
  return runs;
}

// What became of mined ore, as chips: sold, burned, or lost with the ship. Ore neither sold nor
// burned gets no chip — the journal can't tell a full hold from a lost one. Fuel carries its valuation basis in
// the tooltip because avoided cost is an estimate over a wide price range —
// see mining_sessions.py's VALUING FUEL note.
function sessionFateChips(s, basis) {
  const out = [];
  if (s.sold_tons) {
    out.push(`<span class="tag good" title="${esc(Object.entries(s.sold_by_commodity).map(([c, t]) => `${c}: ${t} t`).join(", "))}">sold ${s.sold_tons.toLocaleString()} t · ${esc(abbrevNum(s.sold_value))} Cr</span>`);
  }
  if (s.fuel_tons) {
    const title = basis
      ? `Burned as carrier fuel — it earned nothing, so this is avoided cost: what ${s.fuel_tons.toLocaleString()} t would have cost at ${Math.round(basis.unit_price).toLocaleString()} Cr/t, the tonnage-weighted mean of your own ${basis.purchases} tritium purchases (which ranged ${basis.min_price.toLocaleString()}–${basis.max_price.toLocaleString()} Cr/t). An estimate over a wide spread, not a precise figure.`
      : "Burned as carrier fuel. You have no tritium purchases on record, so there's no price to value it against.";
    out.push(`<span class="tag" title="${esc(title)}">fuel ${s.fuel_tons.toLocaleString()} t${s.fuel_value != null ? ` · ~${esc(abbrevNum(s.fuel_value))} Cr saved` : ""}</span>`);
  }
  if (s.lost_tons) {
    out.push(`<span class="tag high" title="Aboard your ship or SRV when it was destroyed (a Died event in your journal)">lost ${s.lost_tons.toLocaleString()} t · ship destroyed</span>`);
  }
  return out.join(" ");
}

function miningSessionPill(s) {
  if (s.limpet_only) return [miningIsPlanetary(s) ? "No ore" : "Limpets only", "muted-tag"];
  if (s.sold_value) return [`${miningValueLabel(s.total_value, s.fuel_value)} Cr`, "good"];
  if (s.fuel_tons) return [s.fuel_value != null ? `~${abbrevNum(s.fuel_value)} Cr fuel` : `${s.fuel_tons.toLocaleString()} t fuel`, ""];
  if (s.tons) return [`${s.tons.toLocaleString()} t`, "muted-tag"];
  return ["Nothing refined", "muted-tag"];
}

function miningSessionDetail(s, log) {
  const bi = s.body_info;
  const biMaterials = (bi && bi.materials || []).slice(0, 5);
  const rows = [];
  if (bi && (bi.mining_location_count || bi.reserve_level || biMaterials.length)) {
    rows.push(`<div class="ms-detail-row"><span class="ms-label">Body</span>${
      bi.mining_location_count ? `<span class="tag mining-tag" title="DSS-probed planetary mining locations">⛏ ${esc(bi.mining_location_count)} locations</span>` : ""}${
      bi.reserve_level ? `<span class="tag ring-tag">${esc((typeof RESERVE_LABEL !== "undefined" && RESERVE_LABEL[bi.reserve_level]) || bi.reserve_level)}</span>` : ""}${
      biMaterials.map((m) => `<span class="tag">${esc(m.name)} ${esc(m.percent.toFixed(1))}%</span>`).join("")}</div>`);
  }
  const rocks = s.rock_materials || {};
  const found = [["Raw materials: rigs", "Engineering materials the rigs brought up with the ore", Object.entries(s.raw_materials || {}).map(([m, n]) => [m, n - (rocks[m] || 0)])],
    ["Raw materials: rocks", "Shot from rocks and crystals, not dug up by a rig", Object.entries(rocks)]];
  for (const [label, hint, all] of found) {
    const raw = all.filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
    if (!raw.length) continue;
    rows.push(`<div class="ms-detail-row"><span class="ms-label" title="${hint}">${label}</span>${
      raw.map(([m, n]) => `<span class="tag">${esc(m)} ×${esc(n)}</span>`).join("")}</div>`);
  }
  rows.push(`<div class="ms-detail-row"><span class="ms-label">Limpets</span>${
    Object.entries(s.limpets || {}).map(([k, v]) => `<span class="tag">${esc(k)} ×${esc(v)}</span>`).join("") || `<span class="muted">none</span>`}</div>`);
  const seen = Object.entries(s.materials_seen || {}).slice(0, 6);
  if (seen.length) {
    rows.push(`<div class="ms-detail-row"><span class="ms-label" title="What the rocks you prospected contained, whether or not you took it">Rock contents</span>${
      seen.map(([m, n]) => `<span class="tag">${esc(m)} ×${esc(n)}</span>`).join("")}</div>`);
  }
  if ((s.sale_venues || []).length) {
    rows.push(`<div class="ms-detail-row"><span class="ms-label">Sold at</span>${
      s.sale_venues.map((v) => `<span class="tag good"><span class="system" data-system="${esc(v.system || "")}">${esc(v.system || "?")}</span>${v.station ? ` / ${esc(v.station)}` : ""} — ${esc(v.tons.toLocaleString())} t · ${esc(abbrevNum(v.value))} Cr</span>`).join("")}</div>`);
  }
  let events;
  if (!log) {
    events = `<p class="muted cr-note">Loading journal events…</p>`;
  } else {
    const [a, b] = s.log_range || [0, 0];
    const recs = log.slice(a, b);
    const runs = miningEventRuns(recs);
    events = `<div class="mn-timeline">${miningEventBuckets(recs).map(miningBucketLine).join("")}</div>
      <details class="mn-raw"><summary>All ${esc(recs.length.toLocaleString())} journal events (${esc(runs.length.toLocaleString())} lines)</summary>
      ${runs.map((r) => `<div class="mn-run"><span class="muted mn-time">${esc(tsShort(r.start).slice(11))}</span><span class="tag">${esc(r.label)}</span><span class="muted">${esc(r.detail)}${r.count > 1 ? ` ×${esc(r.count)}` : ""}</span></div>`).join("")}
      </details>`;
  }
  return `<div class="ms-detail">${rows.join("")}
    <div class="ms-detail-row"><span class="ms-label">Ended</span><span class="muted">${esc(tsShort(s.ended_at))} · ${esc((s.event_count || 0).toLocaleString())} journal events</span></div>
    ${events}</div>`;
}

function miningSessionCard(s, basis, ctx = {}) {
  const [pill, cls] = miningSessionPill(s);
  const where = miningPlaceKey(s);
  const tph = miningRate(s.tons, s.duration_minutes);
  const sub = [
    fmtMins(s.duration_minutes),
    s.tons ? `${s.tons.toLocaleString()} t` : "",
    tph ? `${Math.round(tph).toLocaleString()} t/h` : "",
    s.prospected ? `${s.prospect_hits}/${s.prospected} rocks worth mining (${Math.round((s.hit_rate || 0) * 100)}%)` : "",
    s.cracked ? `${s.cracked} cracked` : "",
    s.limpets_total ? `${s.limpets_total.toLocaleString()} limpets` : "",
  ].filter(Boolean).join(" · ");
  const hs = miningSessionHotspots(s, ctx.hotspots);
  const open = miningState.sessionOpen.has(s.index);
  return `<div class="cr-card mn-card${s.limpet_only ? " ms-limpet-only" : ""}${ctx.selected ? " cr-sel" : ""}" data-msindex="${esc(s.index)}">
    <div class="cr-head">
      <span class="muted">${esc(tsShort(s.started_at))}</span>
      <span class="cr-place">${esc(where)}</span>
      ${miningIsPlanetary(s) ? `<span class="tag mining-tag" title="Surface mining in the Rhino SRV">Rhino</span>` : ""}
      ${s.system && s.system !== where ? `<span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span>` : ""}
      <span class="tag ${cls} cr-pill">${esc(pill)}</span>
    </div>
    <div class="cr-sub">${esc(sub)}</div>
    ${s.tons ? miningCommodityBar(s.tons_by_commodity) : ""}
    ${s.sold_tons || s.fuel_tons || s.lost_tons ? `<div class="cr-sub mn-fate">${sessionFateChips(s, basis)}</div>` : ""}
    ${hs.length ? `<div class="cr-sub">Probed hotspots: ${hs.map(([c, n]) => `<span class="tag">${esc(c)}${n > 1 ? ` ×${esc(n)}` : ""}</span>`).join(" ")}</div>` : ""}
    ${open ? miningSessionDetail(s, ctx.log) : ""}
  </div>`;
}

function miningMonthRow(month, list, open) {
  const tons = list.reduce((a, s) => a + (s.tons || 0), 0);
  const value = list.reduce((a, s) => a + (s.total_value || 0), 0);
  const fuel = list.some((s) => s.fuel_value);
  return `<div class="cr-month" data-month="${esc(month)}"><span>${open ? "▾" : "▸"}</span> ${esc(month)} · ${esc(list.length)} session${list.length === 1 ? "" : "s"}${tons ? ` · ${esc(tons.toLocaleString())} t` : ""}${value ? ` · ${esc(miningValueLabel(value, fuel))} Cr` : ""}</div>`;
}

function miningPlaceRow(p, rankBy, top, selected) {
  const metric = rankBy === "t" ? p.tons_per_hour : p.value_per_hour;
  const width = top && metric ? Math.max(2, (metric / top) * 100) : 0;
  const rate = [
    p.value_per_hour ? `${miningValueLabel(p.value_per_hour, p.fuel_value)} Cr/h` : "",
    p.tons_per_hour ? `${Math.round(p.tons_per_hour).toLocaleString()} t/h` : "",
  ].filter(Boolean).join(" · ");
  const stats = [`${p.sessions} session${p.sessions === 1 ? "" : "s"}`, `${p.tons.toLocaleString()} t`, fmtMins(p.minutes)].join(" · ");
  return `<div class="cr-place-row mn-place${selected ? " on" : ""}" data-place="${esc(p.place)}">
    <span class="cr-place">${esc(p.place)}</span>${p.surface ? ` <span class="tag mining-tag">Rhino</span>` : ""}
    ${p.system && p.system !== p.place ? ` <span class="system" data-system="${esc(p.system)}">${esc(p.system)}</span>` : ""}
    <div class="muted">${esc(stats)}</div>
    ${p.ranked ? `<div class="mn-rate"><span class="mn-ratebar"><span style="width:${width.toFixed(1)}%"></span></span><span>${esc(rate || "nothing sold yet")}</span></div>`
      : `<div class="muted cr-note">Under ${MINING_RATE_MIN_MINUTES} min here: too short to rate</div>`}
  </div>`;
}

// --- planetary bodies (mining_bodies.py) ---
const MINING_BODY_STATUS = {
  proven: ["Proven", "good", "You refined ore here"],
  surveyed: ["Surveyed", "", "You had the Rhino out here or saved a deposit, and refined nothing: a dud, or a drive cut short"],
  candidate: ["Candidate", "muted-tag", "Has mining locations; you've never had the Rhino out here or saved a deposit"],
};
const MINING_BODY_SORTS = [["lead", "Best lead"], ["near", "Nearest"], ["locations", "Most locations"], ["value", "Most credits"]];

function miningBodiesView(bodies, f) {
  const list = bodies.filter((b) => (f.status === "all" || b.status === f.status) && (!f.metallic || b.lead === 2));
  // An unknown distance sorts last, never as zero.
  const near = (a, b) => (a.distance_ly ?? Infinity) === (b.distance_ly ?? Infinity) ? 0
    : (a.distance_ly ?? Infinity) - (b.distance_ly ?? Infinity);
  const value = (a, b) => ((b.result || {}).total_value || 0) - ((a.result || {}).total_value || 0)
    || ((b.result || {}).tons || 0) - ((a.result || {}).tons || 0);
  const locations = (a, b) => b.locations - a.locations;
  const order = { proven: 0, candidate: 1, surveyed: 2 };
  const by = {
    // What paid, then untried bodies by lead, then the ones that gave nothing.
    lead: (a, b) => order[a.status] - order[b.status] || value(a, b) || b.lead - a.lead || near(a, b) || locations(a, b),
    near: (a, b) => near(a, b) || b.lead - a.lead || locations(a, b),
    locations: (a, b) => locations(a, b) || near(a, b),
    value: (a, b) => value(a, b) || b.lead - a.lead || near(a, b),
  };
  return list.sort(by[f.sort] || by.lead);
}

function miningBodyCard(b) {
  const [label, cls, tip] = MINING_BODY_STATUS[b.status];
  const r = b.result;
  const facts = [
    b.planet_class || "Not scanned",
    b.volcanism ? b.volcanism.replace(/ volcanism$/i, "") : "",
    b.gravity_g != null ? `${b.gravity_g.toFixed(2)} g` : "",
    b.distance_ls != null ? `${Math.round(b.distance_ls).toLocaleString()} ls from arrival` : "",
    b.distance_ly != null ? `${b.distance_ly.toLocaleString()} ly from you` : "",
  ].filter(Boolean).join(" · ");
  const visits = [
    b.deployments ? `Rhino out ${b.deployments} time${b.deployments === 1 ? "" : "s"}` : "",
    b.deposits ? `${b.deposits} saved deposit${b.deposits === 1 ? "" : "s"}` : "",
    r ? `${r.tons.toLocaleString()} t in ${fmtMins(r.minutes)}` : "",
    r && r.lost_tons ? `${r.lost_tons.toLocaleString()} t lost with your ship` : "",
    b.last_visit ? `last ${tsShort(b.last_visit).slice(0, 10)}` : "",
  ].filter(Boolean).join(" · ");
  const pill = r && r.total_value ? `${label} · ${miningValueLabel(r.total_value, r.fuel_value)} Cr` : label;
  return `<div class="cr-card cr-flat mn-card">
    <div class="cr-head">
      <span class="cr-place">${esc(b.body || "Unknown body")}</span>
      ${b.locations ? `<span class="tag mining-tag" title="Planetary mining locations on this body">⛏ ${esc(b.locations)}</span>` : ""}
      ${b.lead === 2 ? `<span class="tag" title="Rocky with metallic magma: a community survey found monazite far more often on these. Your own runs don't settle it yet.">metallic magma</span>` : ""}
      ${b.system ? `<span class="system" data-system="${esc(b.system)}">${esc(b.system)}</span>` : ""}
      <span class="tag ${cls} cr-pill" title="${esc(tip)}">${esc(pill)}</span>
    </div>
    <div class="cr-sub">${esc(facts)}</div>
    ${visits ? `<div class="cr-sub">${esc(visits)}</div>` : ""}
    ${r ? miningCommodityBar(r.tons_by_commodity) : ""}
  </div>`;
}

// --- mining systems: what to pick an export from (system_export.py) ---
const SX_LABEL = { proven: ["Proven", "good", "#6bd16b", "ore was mined there"], detected: ["Detected", "", "#4dd0e1", "a ring probe or deposit scan named the mineral"],
  possible: ["Possible", "warn", "#ffd479", "minerals unknown, not tried yet"], tried: ["Tried", "muted-tag", "#7a8aaf", "driven on, nothing mined"] };
const SX_SORTS = [["best", "Best first"], ["near", "Nearest"], ["places", "Most places known"]];
const systemsState = { data: null, stars: null, only: false, mineral: "", sort: "best", shown: 60 };
const sxCount = (n, one) => `${n.toLocaleString("en-US")} ${one}${n === 1 ? "" : "s"}`;

function miningSystemsView(systems, f, stars) {
  const has = (r) => r.minerals.find((m) => m.name === f.mineral);
  const list = systems.filter((r) => (!f.only || stars.has(r.system)) && (!f.mineral || has(r)));
  const known = (r) => r.counts.proven + r.counts.detected;
  const by = {
    near: (a, b) => (a.distance_ly ?? 1e9) - (b.distance_ly ?? 1e9),
    places: (a, b) => known(b) - known(a) || b.counts.possible - a.counts.possible,
  }[f.sort];
  if (by) return list.sort(by);
  // Best first is the server's order; asked for one mineral, it's the most of that.
  return f.mineral ? list.sort((a, b) => has(b).tons - has(a).tons || has(b).hotspots - has(a).hotspots) : list;
}

function miningSystemCard(r, starred) {
  const mineral = (m) => `${esc(m.name)}${m.tons ? ` <b>${esc(m.tons.toLocaleString("en-US"))} t</b>` : ""}${m.hotspots ? ` ${esc(sxCount(m.hotspots, "hotspot"))}` : ""}`;
  const facts = [r.distance_ly != null ? `${r.distance_ly.toLocaleString("en-US")} ly from you` : "",
    r.locations ? sxCount(r.locations, "mining location") : "", r.deposits ? sxCount(r.deposits, "saved deposit") : "",
    r.unprobed_rings ? `${sxCount(r.unprobed_rings, "ring")} not probed` : "", r.all_bodies_found ? "" : "not fully scanned"].filter(Boolean).join(" · ");
  return `<div class="cr-card cr-flat mn-card">
    <div class="cr-head">
      <button type="button" class="sx-star${starred ? " on" : ""}" data-sx-star="${esc(r.system)}" aria-pressed="${starred}" title="${starred ? "Take off the shortlist" : "Add to the shortlist"}">${starred ? "★" : "☆"}</button>
      <span class="cr-place system" data-system="${esc(r.system)}">${esc(r.system)}</span>
      ${Object.entries(SX_LABEL).filter(([k]) => r.counts[k]).map(([k, [label, cls, , tip]]) => `<span class="tag ${cls}" title="${esc(tip)}">${esc(r.counts[k])} ${label.toLowerCase()}</span>`).join("")}
      <button type="button" class="btn-link cr-pill" data-sx-export="${esc(r.system)}">Export</button>
    </div>
    ${r.minerals.length ? `<div class="cr-sub">${r.minerals.slice(0, 6).map(mineral).join(" · ")}${r.minerals.length > 6 ? ` · ${r.minerals.length - 6} more` : ""}</div>` : ""}
    <div class="cr-sub">${esc(facts)}</div>
  </div>`;
}
// --- end mining systems helpers ---

async function loadMiningSystems() {
  try { systemsState.data = await api("/api/mining/systems"); }
  catch {
    if (!systemsState.data) $("#mining-systems-list").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`;
    return;
  }
  renderMiningSystems();
}

function renderMiningSystems() {
  const f = systemsState, all = f.data.systems;
  if (!f.stars) { try { f.stars = new Set(JSON.parse(store.get("mining-shortlist", "[]"))); } catch { f.stars = new Set(); } }
  const names = [...new Set(all.flatMap((r) => r.minerals.map((m) => m.name)))].sort();
  const chip = (on, l) => `<button type="button" class="rmode${f.only === on ? " on" : ""}" data-sx-only="${on ? 1 : ""}">${l}</button>`;
  $("#mining-systems-filters").innerHTML = `<div class="route-modes">${chip(false, `All ${all.length.toLocaleString("en-US")}`)}${chip(true, `★ Shortlist ${f.stars.size}`)}</div>
    <label class="muted">Mineral <select id="mining-systems-mineral" class="cr-select"><option value="">Any</option>${names.map((n) => `<option${n === f.mineral ? " selected" : ""}>${esc(n)}</option>`).join("")}</select></label>
    <label class="muted mn-gapsel">Sort by <select id="mining-systems-sort" class="cr-select">${SX_SORTS.map(([v, l]) => `<option value="${v}"${f.sort === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>`;
  const list = miningSystemsView(all.slice(), f, f.stars), left = list.length - f.shown;
  $("#mining-systems-list").innerHTML = (list.slice(0, f.shown).map((r) => miningSystemCard(r, f.stars.has(r.system))).join("")
    || `<p class="muted cr-note">${f.only && !f.stars.size ? "Nothing on your shortlist yet. Press ☆ beside a system to add it." : all.length ? "Nothing matches these filters." : "Nothing to mine in your journals yet. Scan a landable body or probe a ring."}</p>`)
    + (left > 0 ? `<button type="button" class="cr-more" id="mining-systems-more">Show ${Math.min(60, left)} more of ${left.toLocaleString("en-US")}</button>` : "");
  wireSystemClicks($("#mining-systems-list"));
}

function initMiningSystems() {
  const f = systemsState, again = (apply) => { apply(); f.shown = 60; renderMiningSystems(); };
  $("#mining-systems-filters").addEventListener("click", (e) => {
    const b = e.target.closest("[data-sx-only]");
    if (b) again(() => { f.only = !!b.dataset.sxOnly; });
  });
  $("#mining-systems-filters").addEventListener("change", (e) => again(() => { f[e.target.id === "mining-systems-sort" ? "sort" : "mineral"] = e.target.value; }));
  $("#mining-systems-list").addEventListener("click", (e) => {
    if (e.target.id === "mining-systems-more") { f.shown += 60; renderMiningSystems(); }
    const { sxStar, sxExport } = e.target.dataset;
    if (sxStar) {
      if (!f.stars.delete(sxStar)) f.stars.add(sxStar);
      store.set("mining-shortlist", JSON.stringify([...f.stars]));
      renderMiningSystems();
    }
    if (sxExport) { openSystemInfoPage(sxExport); openResourceExport(); }
  });
}

// --- planetary deposits (deposit_store.py, surface_position.py) ---
const DEPOSIT_VERDICTS = { untested: ["Untested", "muted-tag"], paid: ["Worth it", "good"], dud: ["Dud", ""] };
const DEPOSIT_SLOTS = { 1: "Rig 1", 2: "Rig 2", 3: "Check rig" };
const VEHICLE_LABEL = { srv: "SRV", ship: "ship", foot: "on foot" };

function fmtMetres(m) {
  if (m == null) return "—";
  if (m < 1000) return `${m < 100 ? Math.round(m * 10) / 10 : Math.round(m)} m`;
  return `${(m / 1000).toFixed(m < 10000 ? 2 : 0)} km`;
}

const fmtHeading = (h) => h == null ? "heading unknown" : `${String(Math.round(h) % 360).padStart(3, "0")}°`;

// Where a saved deposit is from you: "340 m · 098° · 12° right".
function depositRange(n) {
  if (!n) return "";
  if (n.distance_m < 3) return "you're here";   // a bearing means nothing this close
  const side = n.turn == null ? "" : Math.abs(n.turn) <= 2 ? " · dead ahead"
    : ` · ${Math.abs(n.turn)}° ${n.turn < 0 ? "left" : "right"}`;
  return `${fmtMetres(n.distance_m)} · ${fmtHeading(n.bearing)}${side}`;
}

// Parked, an old timestamp is normal; past five minutes the game may be closed.
function positionLine(p) {
  if (!p) return "No surface position. The game gives one on a planet, or flying low over it.";
  const old = p.age != null && p.age > 300
    ? ` · last update ${fmtMins(p.age / 60)} ago, so check the game is still running` : "";
  return `${p.lat.toFixed(6)}, ${p.lon.toFixed(6)} · facing ${fmtHeading(p.heading)} · ${VEHICLE_LABEL[p.vehicle] || ""}${old}`;
}

// The deposits on the body you're on come first, nearest first; the rest keep
// the server's newest-first order.
function depositsInOrder(deposits, near) {
  const rank = new Map((near || []).map((n, i) => [n.uid, i]));
  return deposits.map((d, i) => [d, rank.has(d.uid) ? rank.get(d.uid) : (near || []).length + i])
    .sort((a, b) => a[1] - b[1]).map(([d]) => d);
}

function calibrationLines(dep) {
  const c = dep.calibration;
  if (!c) {
    const next = !dep.rigs[1] ? "Next: Mark rig 1, standing on it, or from the Rhino right after it drops it." : "Next: Mark rig 2 the same way, 40 m or more from rig 1.";
    return `<div class="cr-sub">${next} If you pressed F10 there instead, pick that shot under Mark from first.</div>`;
  }
  const w = c.warnings;
  const warn = [
    w.includes("close") ? "Rigs 1 and 2 are almost on the same spot. Put them well apart." : "",
    w.includes("check_in_line") ? "The check rig is nearly in line with rigs 1 and 2, so it can't show a tilted screenshot. Move it to one side." : "",
  ].filter(Boolean);
  return `<div class="cr-sub"><b>${esc(fmtMetres(c.distance_m))}</b> from rig 1 to rig 2${
    c.heading != null ? ` · calibration heading <b>${esc(fmtHeading(c.heading))}</b>` : ""}${
    c.check_offset_m != null ? ` · check rig ${esc(fmtMetres(c.check_offset_m))} off the line` : ""}</div>`
    + warn.map((t) => `<div class="cr-sub mn-warn">${esc(t)}</div>`).join("");
}

function depositRigRow(dep, slot) {
  const r = dep.rigs[slot];
  const btn = (act, label, title = "") => `<button type="button" class="btn-link" data-dep-act="${act}" data-uid="${esc(dep.uid)}" data-slot="${slot}"${title ? ` title="${esc(title)}"` : ""}>${label}</button>`;
  const where = r
    ? `${r.lat.toFixed(6)}, ${r.lon.toFixed(6)} · ${r.vehicle === "foot" ? "on foot" : `Rhino facing ${fmtHeading(r.heading)}`} · ${r.source === "f10" ? "F10 shot" : "live"} ${tsShort(r.at).slice(5)}`
    : slot === 3 ? "Optional: off to one side. The Rhino in the picture can do this job" : "Not marked";
  return `<div class="mn-rig"><span class="mn-rigname">${DEPOSIT_SLOTS[slot]}</span>
    <span class="${r ? "" : "muted"}">${esc(where)}</span>
    <span class="mn-rigbtns">${!r ? btn("mark", "Mark") : r.locked ? btn("unlock", "🔒 Unlock")
      : btn("mark", "Mark again", "Replaces this one") + btn("lock", "Lock", "Stops it being replaced") + btn("clear", "Clear")}</span></div>`;
}

// What came out of a deposit: "33 t Gold · 1.2M Cr from 20 t sold · 13 t not sold yet".
function depositOreText(o) {
  const t = (n) => `${n.toLocaleString()} t`;
  const what = Object.entries(o.tons_by_commodity).sort((a, b) => b[1] - a[1]).map(([c, n]) => `${t(n)} ${c}`).join(", ");
  return [what,
    o.sold_tons ? `${abbrevNum(Math.round(o.sold_value))} Cr from ${t(o.sold_tons)} sold` : "",
    o.fuel_tons ? `${t(o.fuel_tons)} used as fuel` : "",
    o.lost_tons ? `${t(o.lost_tons)} lost` : "",
    o.unsold_tons ? `${o.unsold_tons === o.tons ? "none" : `${t(o.unsold_tons)} not`} sold yet` : "",
    o.visits > 1 ? `${o.visits} visits` : ""].filter(Boolean).join(" · ");
}

// `ores` is null until the journals have been read.
function depositCard(dep, open, near, shots, ores) {
  const ore = ores && ores[dep.uid];
  const [label, cls] = DEPOSIT_VERDICTS[dep.verdict] || DEPOSIT_VERDICTS.untested;
  const c = dep.calibration;
  const head = `<div class="cr-head">
      <button type="button" class="cr-place mn-deptoggle" data-dep-act="toggle" data-uid="${esc(dep.uid)}" aria-expanded="${open}">${open ? "▾" : "▸"} ${esc(dep.name)}</button>
      ${dep.location_no ? `<span class="tag mining-tag" title="Planetary mining location number">⛏ ${esc(dep.location_no)}</span>` : ""}
      <span class="muted">${esc(dep.body)}</span>
      ${dep.system ? `<span class="system" data-system="${esc(dep.system)}">${esc(dep.system)}</span>` : ""}
      <span class="mn-range" data-dep-range="${esc(dep.uid)}">${esc(depositRange(near))}</span>
      <span class="cr-pill">${ore ? `<span class="tag good" title="Refined here while the app was running">${esc(ore.tons.toLocaleString())} t</span> ` : ""}${
        ore && dep.verdict === "untested" ? "" : `<span class="tag ${cls}" title="Your own verdict, set below">${label}</span>`}</span>
    </div>`;
  if (!open) {
    const sub = [ore ? depositOreText(ore) : "", dep.shape ? `${fmtMetres(dep.shape.longest_m)} across, ${dep.shape.area_m2.toLocaleString()} m²${dep.shape.layout ? `, ${dep.shape.layout.spots.length} rig${dep.shape.layout.spots.length === 1 ? "" : "s"}` : ""}` : c ? `${fmtMetres(c.distance_m)} between rigs` : "", dep.notes.split("\n")[0].slice(0, 120)].filter(Boolean).join(" · ");
    return `<div class="cr-card cr-flat mn-card" data-dep-card="${esc(dep.uid)}">${head}${sub ? `<div class="cr-sub">${esc(sub)}</div>` : ""}</div>`;
  }
  const own = shots.filter((s) => s.body === dep.body);
  return `<div class="cr-card cr-flat mn-card" data-dep-card="${esc(dep.uid)}">${head}
    ${ores ? `<div class="cr-sub">${ore ? `<b>${esc(depositOreText(ore))}</b> · last mined ${esc(tsShort(ore.last).slice(0, 10))}`
      : "No ore credited here yet. The app counts it for you, but only while it's running as you mine."}</div>` : ""}
    <div class="mn-calib">
      <label class="muted">Mark from ${depositSourceSelect(own, `data-dep-source="${esc(dep.uid)}"`)}</label>
      ${[1, 2, 3].map((s) => depositRigRow(dep, s)).join("")}
      ${calibrationLines(dep)}
    </div>
    <div class="mn-calib">
      ${dep.shape ? shapeBlock(dep.shape) + layoutRows(dep) : ""}
      ${c ? `<button type="button" class="btn-link" data-dep-act="outline" data-uid="${esc(dep.uid)}">${dep.shape ? "Trace again" : "Trace from a screenshot"}</button>${
        dep.shape ? ` <button type="button" class="btn-link" data-dep-act="unshape" data-uid="${esc(dep.uid)}">Remove outline</button> <button type="button" class="btn-link" data-dep-act="picture" data-uid="${esc(dep.uid)}" title="One image to share: shape, rig spots, coordinates and tons mined">Save picture</button>` : ""}`
        : `<div class="cr-sub">With rigs 1 and 2 marked, you can trace the purple outline from a screenshot.</div>`}
    </div>
    <form class="mn-depform" data-dep-form="${esc(dep.uid)}">
      <label>Name <input name="name" maxlength="80" required value="${esc(dep.name)}"></label>
      <label>Location no. <input name="location_no" type="number" min="1" max="999" value="${esc(dep.location_no ?? "")}"></label>
      <label>Your verdict <select name="verdict" class="cr-select">${Object.entries(DEPOSIT_VERDICTS).map(([v, [l]]) =>
        `<option value="${v}"${dep.verdict === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>
      ${depositSurveyFields(dep.survey || {})}
      <label class="mn-notes">Notes <textarea name="notes" rows="2" maxlength="4000">${esc(dep.notes)}</textarea></label>
      <button type="submit" class="btn-link">Save</button>
      <button type="button" class="btn-link" data-dep-act="delete" data-uid="${esc(dep.uid)}">Delete</button>
    </form>
    <div class="cr-sub">Saved at ${esc(dep.lat.toFixed(6))}, ${esc(dep.lon.toFixed(6))} on ${esc(tsShort(dep.created_at))} UTC</div>
  </div>`;
}

// What a scan and a look round tell you.
const DEPOSIT_READINGS = ["High", "Medium", "Low", "Depleted"];
function depositSurveyFields(s) {
  const reading = (name, label) => `<label>${label} <select name="${name}" class="cr-select"><option value="">Not read</option>${DEPOSIT_READINGS.map((v) =>
    `<option value="${v}"${s[name] === v ? " selected" : ""}>${v}</option>`).join("")}</select></label>`;
  return `<fieldset class="mn-survey"><legend>Survey, from the scan</legend>
      <label>Mineral <input name="mineral" maxlength="60" value="${esc(s.mineral || "")}"></label>
      ${reading("density", "Density")}${reading("amount", "Mineral Amount")}
      <label>Read on (UTC) <input name="surveyed_on" type="date" value="${esc(s.surveyed_on || "")}"></label>
      <label class="mn-wide">Landing or approach <input name="landing" maxlength="200" value="${esc(s.landing || "")}"></label>
      <label class="mn-wide">Terrain hazards <input name="hazards" maxlength="300" value="${esc(s.hazards || "")}" placeholder="None, if there are none"></label>
      <label class="mn-wide">Scan evidence <input name="evidence" maxlength="300" value="${esc(s.evidence || "")}" placeholder="Screenshot names"></label></fieldset>`;
}

const SPOT_NAMES = "ABCDEF";

// From where the rig would land now to a planned spot. Close in, "turn" is no
// help, so it says how far to drive each way instead.
function spotGuide(g, vehicle) {
  if (!g) return "";
  if (vehicle === "ship") return `${fmtMetres(g.distance_m)} · ${fmtHeading(g.bearing)}`;
  if (g.distance_m <= 1) return vehicle === "foot" ? "you're on it" : "drop it here";
  if (g.distance_m > 20 || g.ahead_m == null) return depositRange(g);
  const part = (v, plus, minus) => Math.abs(v) < 0.5 ? "" : `${fmtMetres(Math.abs(v))} ${v > 0 ? plus : minus}`;
  return [part(g.ahead_m, "ahead", "back"), part(g.right_m, "right", "left")].filter(Boolean).join(" · ") || fmtMetres(g.distance_m);
}

function layoutText(l) {
  const n = l.spots.length, count = `<b>${l.certain ? "" : "At least "}${n} rig${n === 1 ? "" : "s"}</b>`;
  if (n === 1) return `${count} fit${l.certain ? "s" : ""}, with ${esc(fmtMetres(l.spacing_m))} between rigs.`;
  const wide = l.spacing_m + l.margin_m;
  return `${count} fit, ${esc(fmtMetres(l.spacing_m))} or more apart. `
    + (l.margin_m < 5 ? `<span class="mn-warn">Only just: at ${esc(fmtMetres(wide + 2))} apart it's one fewer, so place them carefully.</span>`
      : `There's room to spare: they still fit ${esc(fmtMetres(wide))} apart.`);
}

// The spots, with live directions filled in by renderMiningPosition.
function layoutRows(dep) {
  const l = dep.shape.layout;
  if (!l || !l.at) return "";
  return `<div class="cr-sub">${layoutText(l)}</div>`
    + l.at.map(([lat, lon], i) => `<div class="mn-rig"><span class="mn-rigname">Spot ${SPOT_NAMES[i]}</span>
      <span><span class="muted">rig goes at</span> ${esc(lat.toFixed(6))}, ${esc(lon.toFixed(6))}</span><span class="mn-rigbtns mn-range" data-dep-spot="${esc(dep.uid)}" data-spot="${i}"></span></div>`).join("")
    + `<div class="cr-sub">These are where the rig goes, not your nose. It drops 8 m behind the Rhino's nose, whichever way you face, so follow the directions here instead of matching the numbers: drive straight over the spot and stop when it says "drop it here". If you turn, the drop point swings round with you.</div>
    <div class="cr-sub">Spots can be on the edge, and rocks and slopes aren't checked, so pulse before you drop. The ${esc(fmtMetres(l.spacing_m))} spacing is other players' figure.</div>`;
}

const outlineShots = (shots, body) => shots.filter((s) => s.body === body && s.picture);
const outlineShotOptions = (shots) => `<option value="">Choose…</option>` + shots.map((s) =>
  `<option value="${esc(s.at)}">F10 ${esc(tsShort(s.at).slice(5))} · ${esc(s.file)}</option>`).join("");

// --- outline detection: the scanner's purple on a screenshot ---
//
// All of it works on plain pixel arrays. The overlay adds red and blue to the
// ground but not green, so "how purple" is how far the weaker of red and blue
// stands above green.
const OUTLINE_GAP_PX = 2;          // breaks this wide in the purple are closed
const OUTLINE_HOLE_SHARE = 0.02;   // rocks, rigs and the Rhino: gaps under this share are filled

const purpleness = (rgba, i) => Math.min(rgba[i * 4], rgba[i * 4 + 2]) - rgba[i * 4 + 1];

// The colour rule to use for a click: about half as purple as the spot itself,
// so a bright landscape gets a stricter rule than a dark one. Null when there
// is no purple near the click.
function outlineThreshold(rgba, w, h, x, y) {
  const near = [];
  for (let dy = -3; dy <= 3; dy++) for (let dx = -3; dx <= 3; dx++) {
    const X = x + dx, Y = y + dy;
    if (X >= 0 && Y >= 0 && X < w && Y < h) near.push(purpleness(rgba, Y * w + X));
  }
  const mid = near.sort((a, b) => a - b)[near.length >> 1];
  return mid < 8 ? null : Math.max(5, Math.min(80, Math.round(mid * 0.55)));
}

// Grow (grow = 1) or shrink (grow = 0) a mask by r pixels, one axis at a time.
// Outside the picture counts as "no change", so an outline cut by the edge
// isn't eaten back from it.
function outlineSpread(mask, w, h, r, grow) {
  const pass = (src, count, length, at) => {
    const out = src.slice();
    for (let line = 0; line < count; line++) {
      let since = r + 1;
      for (let k = 0; k < length; k++) {            // forwards
        since = src[at(line, k)] === grow ? 0 : since + 1;
        if (since <= r) out[at(line, k)] = grow;
      }
      since = r + 1;
      for (let k = length - 1; k >= 0; k--) {       // backwards
        since = src[at(line, k)] === grow ? 0 : since + 1;
        if (since <= r) out[at(line, k)] = grow;
      }
    }
    return out;
  };
  return pass(pass(mask, h, w, (y, x) => y * w + x), w, h, (x, y) => y * w + x);
}

function outlineFlood(mask, w, h, start, want, seen) {
  const stack = [start], found = [];
  seen[start] = 1;
  while (stack.length) {
    const i = stack.pop(), x = i % w;
    found.push(i);
    for (const n of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w]) {
      if (n >= 0 && n < w * h && !seen[n] && mask[n] === want) { seen[n] = 1; stack.push(n); }
    }
  }
  return found;
}

// The one connected purple area around `seed`, or null if there's none there.
// `paint` holds your corrections: 1 added, 2 erased, 0 untouched.
function outlineRegion(rgba, w, h, seed, threshold, paint) {
  const n = w * h, raw = new Uint8Array(n);
  for (let i = 0; i < n; i++) raw[i] = purpleness(rgba, i) >= threshold || (paint && paint[i] === 1) ? 1 : 0;
  const mask = outlineSpread(outlineSpread(raw, w, h, OUTLINE_GAP_PX, 1), w, h, OUTLINE_GAP_PX, 0);
  if (paint) for (let i = 0; i < n; i++) if (paint[i] === 2) mask[i] = 0;

  // A click on a rock or the Rhino means the purple around it.
  let start = -1;
  for (let r = 0; r <= 40 && start < 0; r++) {
    for (let dy = -r; dy <= r && start < 0; dy++) for (let dx = -r; dx <= r; dx++) {
      if (Math.max(Math.abs(dx), Math.abs(dy)) !== r) continue;
      const x = seed[0] + dx, y = seed[1] + dy;
      if (x >= 0 && y >= 0 && x < w && y < h && mask[y * w + x]) { start = y * w + x; break; }
    }
  }
  if (start < 0) return null;

  const region = new Uint8Array(n);
  const pixels = outlineFlood(mask, w, h, start, 1, new Uint8Array(n));
  let clipped = false;
  for (const i of pixels) {
    region[i] = 1;
    const x = i % w;
    if (x === 0 || x === w - 1 || i < w || i >= n - w) clipped = true;
  }
  // Fill what the scanner covers but something on the ground hides. Anything
  // you erased by hand stays out.
  const seen = new Uint8Array(n);
  let filled = 0;
  for (let i = 0; i < n; i++) {
    if (region[i] || seen[i]) continue;
    const gap = outlineFlood(region, w, h, i, 0, seen);
    const open = gap.some((j) => { const x = j % w; return x === 0 || x === w - 1 || j < w || j >= n - w; });
    if (open || gap.length > pixels.length * OUTLINE_HOLE_SHARE || (paint && gap.some((j) => paint[j] === 2))) continue;
    for (const j of gap) region[j] = 1;
    filled++;
  }
  return { region, pixels: pixels.length, clipped, filled };
}

// Closed loops along pixel edges, region on the right-hand side of travel.
// The longest-area loop is the outline and the rest are holes in it.
function outlineLoops(region, w, h) {
  const W = w + 1, out = new Map();
  const on = (x, y) => x >= 0 && y >= 0 && x < w && y < h && region[y * w + x] === 1;
  const edge = (a, b) => { const e = out.get(a); if (e) e.push(b); else out.set(a, [b]); };
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    if (!on(x, y)) continue;
    const tl = y * W + x, tr = tl + 1, bl = tl + W, br = bl + 1;
    if (!on(x, y - 1)) edge(tl, tr);
    if (!on(x + 1, y)) edge(tr, br);
    if (!on(x, y + 1)) edge(br, bl);
    if (!on(x - 1, y)) edge(bl, tl);
  }
  const loops = [];
  for (const [start, firsts] of out) {
    while (firsts.length) {
      const loop = [];
      let from = start, to = firsts.pop();
      for (;;) {
        loop.push([from % W, Math.floor(from / W)]);
        if (to === start) break;
        const next = out.get(to);
        // Two pixels touching corner to corner: turn right, staying on this one.
        const d = to - from, right = d === 1 ? W : d === W ? -1 : d === -1 ? -W : 1;
        const k = next.length > 1 && next.includes(to + right) ? next.indexOf(to + right) : 0;
        from = to;
        to = next.splice(k, 1)[0];
      }
      loops.push(loop);
    }
  }
  const area = (p) => Math.abs(p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0)) / 2;
  return loops.map((p) => [area(p), p]).sort((a, b) => b[0] - a[0]).map(([, p]) => p);
}

// Ramer-Douglas-Peucker on a closed loop: drop points within `eps` of the line.
function outlineSimplify(loop, eps) {
  if (loop.length < 8) return loop;
  let far = 0, best = -1;
  loop.forEach((p, i) => { const d = Math.hypot(p[0] - loop[0][0], p[1] - loop[0][1]); if (d > best) { best = d; far = i; } });
  const pts = [...loop, loop[0]], keep = new Uint8Array(pts.length);
  keep[0] = keep[far] = 1;
  const work = [[0, far], [far, pts.length - 1]];
  while (work.length) {
    const [a, b] = work.pop(), [ax, ay] = pts[a], dx = pts[b][0] - ax, dy = pts[b][1] - ay, len = Math.hypot(dx, dy);
    let at = -1, max = eps;
    for (let i = a + 1; i < b; i++) {
      const d = len ? Math.abs((pts[i][0] - ax) * dy - (pts[i][1] - ay) * dx) / len : Math.hypot(pts[i][0] - ax, pts[i][1] - ay);
      if (d > max) { max = d; at = i; }
    }
    if (at > 0) { keep[at] = 1; work.push([a, at], [at, b]); }
  }
  return loop.filter((_, i) => keep[i]);
}

// --- a saved outline ---
const SHAPE_CHECK = {
  ok: ["good", "Scale checked"], weak: ["", "Scale barely checked"],
  tilted: ["warn", "Doesn't fit"], rough: ["warn", "Size is rough"], unchecked: ["muted-tag", "Scale unchecked"],
  straight: ["good", "Straightened"],
};

// A miss up to this many times the limit is a lean or uneven ground, not a
// wrong click: the outline is still worth having.
const SHAPE_ROUGH = 2.5;
const shapeState = (c) => c.lean_deg != null ? "straight" : c.state === "tilted" && c.error_m <= c.tolerance_m * SHAPE_ROUGH ? "rough" : c.state;

function shapeCheckText(s) {
  const c = s.check;
  if (c.state === "unchecked") return "Two rigs always fit, so this can't show whether the camera was tilted. Click the Rhino's nose, or a check rig off to one side, to find out.";
  if (c.lean_deg != null) return `The camera was about ${c.lean_deg}° off straight down, so the outline has been corrected for it. All three rigs and the Rhino now fit within ${fmtMetres(c.error_m)}. This relies on each rig being marked where it stands.`;
  const help = c.tried ? " Straightening it as a leaning camera didn't clearly help, so it's been left as it was."
    : " With all three rigs marked and clicked, plus the Rhino's nose, the app can correct for a leaning camera.";
  const off = `${c.by === "rhino" ? "The Rhino" : "The check rig"} is ${fmtMetres(c.error_m)} from where rigs 1 and 2 put it (up to ${fmtMetres(c.tolerance_m)} is fine).`;
  if (shapeState(c) === "rough") return `${off} A slight camera lean or uneven ground does that. The shape is fine to use, but its size could be several percent out.${help}`;
  if (c.state === "tilted") return `${off} That's too far for a slight lean. Check that each click is on the right rig and each rig was marked where it stands. If they're right, take a new shot from closer to straight above.${help}`;
  if (c.state === "weak") return `${off} It's nearly in line with the two rigs, so that proves little.`;
  return off;
}

// North up, with the rigs and a scale bar.
function shapeSvg(s) {
  const all = s.outline, xs = all.map((p) => p[0]), ys = all.map((p) => -p[1]);
  const x0 = Math.min(...xs), y0 = Math.min(...ys), wide = Math.max(...xs) - x0, high = Math.max(...ys) - y0;
  const pad = Math.max(wide, high) * 0.08 || 1, px = (v) => Math.round(v * 100) / 100;
  const path = [s.outline, ...s.holes].map((r) => `M${r.map(([e, n]) => `${px(e)},${px(-n)}`).join("L")}Z`).join("");
  const span = Math.max(wide, high), bar = [5, 10, 20, 50, 100, 200, 500, 1000].filter((b) => b <= span * 0.5).pop() || 1;
  const rigs = Object.entries(s.rigs_m || {}).map(([slot, [e, n]]) =>
    `<circle cx="${px(e)}" cy="${px(-n)}" r="${px(span * 0.022)}" class="mn-svgrig"/><text x="${px(e + span * 0.035)}" y="${px(-n + span * 0.02)}" font-size="${px(span * 0.06)}">${esc(slot)}</text>`).join("");
  const spots = ((s.layout && s.layout.spots) || []).map(([e, n], i) =>
    `<circle cx="${px(e)}" cy="${px(-n)}" r="${px(span * 0.045)}" class="mn-svgspot"/><text x="${px(e)}" y="${px(-n + span * 0.022)}" font-size="${px(span * 0.06)}" class="mn-svgname">${SPOT_NAMES[i]}</text>`).join("");
  const by = y0 + high + pad * 1.4;
  return `<svg class="mn-shape" viewBox="${px(x0 - pad)} ${px(y0 - pad)} ${px(wide + pad * 2)} ${px(high + pad * 3)}" role="img" aria-label="Deposit outline, north up, ${esc(fmtMetres(s.longest_m))} across">
    <path d="${path}" fill-rule="evenodd"/>${spots}${rigs}
    <line x1="${px(x0)}" y1="${px(by)}" x2="${px(x0 + bar)}" y2="${px(by)}"/><text x="${px(x0 + bar + span * 0.03)}" y="${px(by + span * 0.02)}" font-size="${px(span * 0.06)}">${bar} m</text></svg>`;
}

function shapeBlock(s) {
  const [cls, label] = SHAPE_CHECK[shapeState(s.check)] || SHAPE_CHECK.unchecked;
  return `<div class="mn-shaperow">${shapeSvg(s)}<div>
    <div><b>${esc(fmtMetres(s.longest_m))}</b> across · <b>${esc(s.area_m2.toLocaleString())} m²</b> <span class="tag ${cls}">${label}</span></div>
    <div class="cr-sub">${esc(shapeCheckText(s))}</div>
    ${s.clipped ? `<div class="cr-sub mn-warn">The purple runs off the edge of the picture, so the real deposit is bigger.</div>` : ""}
    ${s.stale ? `<div class="cr-sub mn-warn">A rig has been marked again or cleared since. Trace it again to use the new position.</div>` : ""}
    <div class="cr-sub">North is up. ${s.m_per_px ? `1 pixel was ${esc(s.m_per_px)} m.` : ""}</div>
  </div></div>`;
}

// One picture to post: everything someone without the app needs to use this
// deposit. An SVG with its own colours, since the page's styles don't reach it.
const PICTURE_W = 1200, PICTURE_H = 820;
function depositPicture(dep, ore) {
  const s = dep.shape, l = s.layout, x = 690;
  const short = (v, n) => { v = String(v).replace(/[\u0000-\u001f]/g, " "); return esc(v.length > n ? `${v.slice(0, n - 1)}…` : v); };
  const at = ([lat, lon]) => `${lat.toFixed(6)}, ${lon.toFixed(6)}`;
  const out = [];
  let y = 150;
  const line = (text, cls = "", step = 32) => { out.push(`<text x="${x}" y="${y}" class="${cls}">${text}</text>`); y += step; };
  const head = (text) => { y += 16; line(text, "h", 34); };

  line(`${esc(fmtMetres(s.longest_m))} across · ${esc(s.area_m2.toLocaleString())} m²`);
  const doubts = [s.clipped && "the real deposit is bigger", s.stale && "a rig was marked again since",
    ["tilted", "rough", "weak", "unchecked"].includes(shapeState(s.check)) && "size not confirmed"].filter(Boolean);
  head("MINED HERE SO FAR");
  const mined = ore ? Object.entries(ore.tons_by_commodity).sort((a, b) => b[1] - a[1]) : [];
  for (const [name, tons] of mined.slice(0, 4)) line(`${esc(tons.toLocaleString())} t ${short(name, 30)}`, "b");
  if (mined.length > 4) line(`and ${mined.length - 4} more`, "m");
  if (!mined.length) line("No tons recorded yet", "m");
  head("COORDINATES (LATITUDE, LONGITUDE)");
  line(`<tspan class="m">Deposit</tspan><tspan x="${x + 110}">${at([dep.lat, dep.lon])}</tspan>`);
  l.at.forEach((p, i) => line(`<tspan class="c">Rig ${SPOT_NAMES[i]}</tspan><tspan x="${x + 110}">${at(p)}</tspan>`));
  y += 14;
  line("Coordinates are where each rig goes.", "m n", 24);
  line("It drops 8 m behind the Rhino's nose,", "m n", 24);
  line("so pull forward past the spot.", "m n", 24);
  if (l.at.length > 1) line(`Rigs are at least ${esc(fmtMetres(l.spacing_m))} apart. Pulse before you drop.`, "m n", 24);

  const map = shapeSvg({ ...s, rigs_m: {} }).replace("<svg ", '<svg x="40" y="140" width="600" height="630" ');
  const place = [dep.system && !dep.body.startsWith(dep.system) ? dep.system : "", dep.body].filter(Boolean).join(" · ");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${PICTURE_W}" height="${PICTURE_H}" viewBox="0 0 ${PICTURE_W} ${PICTURE_H}">
    <style>
      svg { --bg: #0a0e1a; --fg: #d8e1f2; --cyan: #4dd0e1; font: 23px "Segoe UI", "Noto Sans", Arial, sans-serif; }
      text { fill: #d8e1f2; } .t { font-size: 42px; font-weight: 700; } .p { font-size: 25px; fill: #4dd0e1; }
      .h { font-size: 16px; font-weight: 700; fill: #ff8c1a; letter-spacing: 1px; } .b { font-weight: 700; fill: #6bd16b; }
      .m { fill: #7a8aaf; } .n { font-size: 17px; } .c { fill: #4dd0e1; font-weight: 700; } .w { fill: #ffd479; font-size: 18px; }
      .mn-shape path { fill: rgba(199, 80, 199, 0.35); stroke: #d66bd6; stroke-width: 2.5; vector-effect: non-scaling-stroke; }
      .mn-shape line { stroke: #d8e1f2; stroke-width: 3; vector-effect: non-scaling-stroke; }
      .mn-shape .mn-svgspot { fill: #0a0e1a; stroke: #4dd0e1; stroke-width: 3; vector-effect: non-scaling-stroke; }
      .mn-shape .mn-svgname { fill: #4dd0e1; text-anchor: middle; font-weight: 700; }
    </style>
    <rect width="${PICTURE_W}" height="${PICTURE_H}" fill="#0a0e1a"/><rect width="${PICTURE_W}" height="6" fill="#ff8c1a"/>
    <text x="40" y="66" class="t">${short(dep.name, 44)}</text>
    <text x="40" y="104" class="p">${short(place, 60)}${dep.location_no ? ` · mining location ${esc(dep.location_no)}` : ""}</text>
    ${map}
    <path d="M60 196 l12 -34 l12 34 l-12 -8 z" fill="#d8e1f2"/><text x="72" y="220" text-anchor="middle" class="n">N</text>
    ${out.join("\n    ")}
    ${doubts.length ? `<text x="40" y="${PICTURE_H - 22}" class="w">Outline is rough: ${doubts.join(", ")}</text>` : ""}
    <text x="${PICTURE_W - 40}" y="${PICTURE_H - 22}" text-anchor="end" class="m n">Raxxla Hunter</text></svg>`;
}

async function svgToBlob(svg, width, height, type = "image/png") {
  const img = new Image();
  img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
  await img.decode();
  const canvas = document.createElement("canvas");
  canvas.width = width; canvas.height = height;
  canvas.getContext("2d").drawImage(img, 0, 0);
  return new Promise((done) => canvas.toBlob(done, type, 0.9));
}

async function saveDepositPicture(uid) {
  const msg = $("#mining-deposits-msg");
  if (!miningState.ore) {     // still being read, right after a start
    msg.textContent = "Reading your journals for the tons mined…";
    await loadDepositOre();
    if (!miningState.ore) { msg.textContent = "Couldn't read the tons mined, so no picture was saved. Try again in a moment."; return; }
  }
  const dep = miningState.deposits.deposits.find((d) => d.uid === uid);
  if (!dep || !dep.shape) return;
  try {
    const blob = await svgToBlob(depositPicture(dep, miningState.ore[uid]), PICTURE_W, PICTURE_H);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${`${dep.body} ${dep.name}`.replace(/[^\p{L}\p{N}-]+/gu, "_")}.png`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    msg.textContent = `Saved ${a.download} to your downloads.`;
  } catch { msg.textContent = "Couldn't make the picture."; }
}

// A shot is identified by its time: the game reuses file numbers.
function depositSourceSelect(shots, attr) {
  return `<select class="cr-select" ${attr}><option value="">my live position</option>${shots.map((s) =>
    `<option value="${esc(s.at)}">F10 ${esc((s.at || "").slice(5).replace("T", " ").replace("Z", ""))} · ${esc(s.body)} · ${esc(fmtHeading(s.heading))}</option>`).join("")}</select>`;
}

// --- rendering ---

async function loadMiningBodies() {
  if (!miningState.bodies) {
    try { miningState.bodies = await api("/api/mining/bodies"); }
    catch {
      $("#mining-bodies-list").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`;
      return;
    }
  }
  renderMiningBodies();
}

function renderMiningBodies() {
  const d = miningState.bodies;
  if (!d) return;
  const m = d.summary, f = miningState.bodyFilter;
  $("#mining-bodies-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc(m.total.toLocaleString())}</span><span class="sb-cap">bodies to mine</span></div>
    <div title="Rocky bodies with metallic magma volcanism that you haven't driven on"><span class="sb-big">${esc(m.metallic_rocky_untried.toLocaleString())}</span><span class="sb-cap">untried rocky with metallic magma, of ${esc(m.metallic_rocky)}</span></div>
    <div><span class="sb-big">${esc(m.proven)}</span><span class="sb-cap">proven · ${esc(m.surveyed)} tried without ore</span></div>
    <div><span class="sb-big">${esc(m.tons.toLocaleString())}</span><span class="sb-cap">tonnes refined</span></div>
    <div title="Revenue from selling the ore, plus tritium burned as fuel at what it would have cost. Not profit."><span class="sb-big">${esc(miningValueLabel(m.total_value, m.fuel_value))}</span><span class="sb-cap">Cr of ore</span></div>
  </div>`;
  const chip = (v, l) => `<button type="button" class="rmode${f.status === v ? " on" : ""}" data-mbstatus="${v}">${l}</button>`;
  $("#mining-bodies-filters").innerHTML = `
    <div class="route-modes">${chip("all", "All")}${chip("candidate", "Candidate")}${chip("surveyed", "Surveyed")}${chip("proven", "Proven")}</div>
    <div class="route-modes"><button type="button" class="rmode${f.metallic ? " on" : ""}" id="mining-bodies-metallic" title="Only rocky bodies with metallic magma volcanism">Rocky, metallic magma</button></div>
    <label class="muted mn-gapsel">Sort by <select id="mining-bodies-sort" class="cr-select">${MINING_BODY_SORTS.map(([v, l]) =>
      `<option value="${v}"${f.sort === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>`;
  const change = (apply) => { apply(); miningState.bodyShown = 60; renderMiningBodies(); };
  $$("#mining-bodies-filters [data-mbstatus]").forEach((b) => b.addEventListener("click", () => change(() => { f.status = b.dataset.mbstatus; })));
  $("#mining-bodies-metallic").addEventListener("click", () => change(() => { f.metallic = !f.metallic; }));
  $("#mining-bodies-sort").addEventListener("change", (e) => change(() => { f.sort = e.target.value; }));

  const list = miningBodiesView(d.bodies, f);
  const left = list.length - miningState.bodyShown;
  $("#mining-bodies-list").innerHTML = (list.slice(0, miningState.bodyShown).map(miningBodyCard).join("")
    || `<p class="muted cr-note">${d.bodies.length ? "Nothing matches these filters." : "No bodies with mining locations in your journals yet. Scan a landable body to find some."}</p>`)
    + (left > 0 ? `<button type="button" class="cr-more" id="mining-bodies-more">Show ${Math.min(60, left)} more of ${left.toLocaleString()}</button>` : "");
  const more = $("#mining-bodies-more");
  if (more) more.addEventListener("click", () => { miningState.bodyShown += 60; renderMiningBodies(); });
  wireSystemClicks($("#mining-bodies-list"));
}

async function loadMiningDeposits() {
  let d;
  try { d = await api("/api/mining/deposits"); }
  catch {
    $("#mining-deposits-msg").textContent = "Couldn't load your deposits. It'll retry on the next journal update.";
    return;
  }
  miningState.deposits = d;
  renderMiningDeposits();
  loadDepositOre();   // not waited for: it can be slow right after a start
  await pollMiningPosition();
}

async function loadDepositOre() {
  const turn = miningState.oreTurn = (miningState.oreTurn || 0) + 1;
  let ore;
  try { ({ ore } = await api("/api/mining/deposits/ore")); }
  catch { return; }   // the next journal update tries again
  if (turn !== miningState.oreTurn || JSON.stringify(ore) === JSON.stringify(miningState.ore)) return;
  miningState.ore = ore;
  renderMiningDeposits();
}

// Send a change and redraw from the answer. The server's own wording says why
// something was refused, so it is shown as is.
async function changeDeposits(path, method, body) {
  const msg = $("#mining-deposits-msg");
  let d, r;
  try {
    r = await fetch(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    d = await r.json();
  } catch {
    msg.textContent = "Couldn't reach the app. Nothing was changed.";
    return null;
  }
  if (!r.ok) { msg.textContent = `${d.error || "That didn't work"}.`; return null; }
  msg.textContent = "";
  miningState.deposits = d;
  miningState.bodies = null;   // a saved deposit makes its body "surveyed"
  loadDepositOre();            // and new marks can change what it's credited with
  return d;
}

// Unsaved edits, per deposit. The game writes its journal while you type, and
// each write redraws the list, so these are put back afterwards.
function depositEdits() {
  const out = {};
  $$("#mining-deposits-list [data-dep-form]").forEach((f) => {
    for (const el of f.elements) {
      if (!el.name) continue;
      const was = el.tagName === "SELECT" ? ([...el.options].find((o) => o.defaultSelected) || el.options[0]).value : el.defaultValue;
      if (el.value !== was) (out[f.dataset.depForm] = out[f.dataset.depForm] || {})[el.name] = el.value;
    }
  });
  return out;
}

function renderMiningDeposits(saved) {
  const d = miningState.deposits;
  if (!d) return;
  const edits = depositEdits();
  if (saved) delete edits[saved];
  const picks = {};
  $$("#tab-mining [data-dep-source]").forEach((s) => { picks[s.dataset.depSource] = s.value; });
  const focused = document.activeElement && document.activeElement.closest("[data-dep-form]");
  const focus = focused && { uid: focused.dataset.depForm, name: document.activeElement.name,
                             at: document.activeElement.selectionStart };

  const near = (miningState.position && miningState.position.near) || [];
  $("#mining-deposits-new").innerHTML = depositSourceSelect(d.shots, 'data-dep-source="new"');
  $("#mining-deposits-list").innerHTML = depositsInOrder(d.deposits, near).map((dep) =>
    depositCard(dep, miningState.depositOpen.has(dep.uid), near.find((n) => n.uid === dep.uid), d.shots, miningState.ore)).join("")
    || `<p class="muted cr-note">No deposits saved yet. Drive to one and press Save deposit, or press F10 there and save from the shot.</p>`;
  $("#mining-deposits-path").textContent = d.path;

  for (const [uid, values] of Object.entries(edits)) {
    const form = $$("#mining-deposits-list [data-dep-form]").find((f) => f.dataset.depForm === uid);
    if (form) for (const [k, v] of Object.entries(values)) form.elements[k].value = v;
  }
  $$("#tab-mining [data-dep-source]").forEach((s) => {
    const v = picks[s.dataset.depSource];
    if (v && [...s.options].some((o) => o.value === v)) s.value = v;
  });
  if (focus && focus.name) {
    const form = $$("#mining-deposits-list [data-dep-form]").find((f) => f.dataset.depForm === focus.uid);
    const el = form && form.elements[focus.name];
    if (el) {
      el.focus({ preventScroll: true });
      if (focus.at != null) el.setSelectionRange(focus.at, focus.at);
    }
  }
  wireSystemClicks($("#mining-deposits-list"));
}

// Which body you're on and how far each deposit is. Only the changing text is
// touched, so the buttons and forms under your cursor stay put.
function renderMiningPosition() {
  const p = miningState.position && miningState.position.position;
  $("#mining-position-body").textContent = p ? p.body || "Unknown body" : "Not on a surface";
  $("#mining-position-line").textContent = positionLine(p);
  const near = (miningState.position && miningState.position.near) || [];
  $$("#mining-deposits-list [data-dep-range]").forEach((el) => {
    el.textContent = depositRange(near.find((n) => n.uid === el.dataset.depRange));
  });
  $$("#mining-deposits-list [data-dep-spot]").forEach((el) => {
    const n = near.find((x) => x.uid === el.dataset.depSpot);
    el.textContent = spotGuide(n && n.spots[el.dataset.spot], p && p.vehicle);
  });
}

const depositsShowing = () => activeTab === "mining" && miningState.mode === "deposits" && !document.hidden;

// A new F10 shot, or a deleted one, shows up in the lists without a reload.
async function refreshShots() {
  const d = miningState.deposits;
  if (!d) return;
  let shots;
  try { ({ shots } = await api("/api/mining/shots")); }
  catch { return; }   // the next check will do
  if (d !== miningState.deposits || !shots || JSON.stringify(shots) === JSON.stringify(d.shots)) return;
  d.shots = shots;
  renderMiningDeposits();
  refreshOutlineShots();
}

// Once a second, only while the Deposits view is on screen.
async function pollMiningPosition() {
  clearTimeout(miningState.positionTimer);
  if (!depositsShowing()) return;
  const turn = miningState.positionTurn = (miningState.positionTurn || 0) + 1;
  const before = miningState.position && miningState.position.position;
  try { miningState.position = await api("/api/mining/position"); }
  catch { miningState.position = null; }
  if (turn !== miningState.positionTurn) return;   // a newer poll took over
  const now = miningState.position && miningState.position.position;
  // Landing on another body changes which cards come first.
  if ((before && before.body) !== (now && now.body)) renderMiningDeposits();
  renderMiningPosition();
  if (turn % 3 === 0) await refreshShots();
  if (turn !== miningState.positionTurn) return;
  miningState.positionTimer = setTimeout(pollMiningPosition, 1000);
}

async function depositAction(btn) {
  const { depAct: act, uid, slot } = btn.dataset;
  if (act === "toggle") {
    if (!miningState.depositOpen.delete(uid)) miningState.depositOpen.add(uid);
    renderMiningDeposits();
    return;
  }
  if (act === "outline") { openOutline(uid); return; }
  if (act === "picture") {
    btn.disabled = true;
    await saveDepositPicture(uid);
    btn.disabled = false;
    return;
  }
  const base = `/api/mining/deposits/${encodeURIComponent(uid)}`;
  const pick = (key) => ($$("#tab-mining [data-dep-source]").find((s) => s.dataset.depSource === key) || {}).value;
  btn.disabled = true;
  let done = null;
  if (act === "mark") {
    const shot = pick(uid);
    done = await changeDeposits(`${base}/rig/${slot}`, "POST", shot ? { shot } : {});
  } else if (act === "lock" || act === "unlock") {
    done = await changeDeposits(`${base}/rig/${slot}`, "PUT", { locked: act === "lock" });
  } else if (act === "clear") {
    done = await changeDeposits(`${base}/rig/${slot}`, "DELETE");
  } else if (act === "unshape") {
    if (confirm("Remove this deposit's outline?")) done = await changeDeposits(`${base}/shape`, "DELETE");
  } else if (act === "delete") {
    const dep = miningState.deposits.deposits.find((x) => x.uid === uid);
    if (confirm(`Delete "${dep.name}" on ${dep.body}, with its rig marks, outline and notes?`)) {
      done = await changeDeposits(base, "DELETE");
      if (done && outlineEd && outlineEd.uid === uid) closeOutline();
    }
  }
  btn.disabled = false;
  if (done) renderMiningDeposits();
}

function initMiningDeposits() {
  $("#mining-deposits-list").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-dep-act]");
    if (btn) depositAction(btn);
  });
  $("#mining-deposits-list").addEventListener("submit", async (e) => {
    const form = e.target.closest("[data-dep-form]");
    if (!form) return;
    e.preventDefault();
    const f = form.elements, no = f.location_no.value.trim();
    const uid = form.dataset.depForm;
    if (await changeDeposits(`/api/mining/deposits/${encodeURIComponent(uid)}`, "PUT",
      { name: f.name.value, location_no: no ? Number(no) : null, verdict: f.verdict.value, notes: f.notes.value,
        survey: Object.fromEntries(["mineral", "density", "amount", "surveyed_on", "landing", "hazards", "evidence"].map((k) => [k, f[k].value])) })) {
      renderMiningDeposits(uid);
      $("#mining-deposits-msg").textContent = "Saved.";
    }
  });
  $("#mining-deposit-save").addEventListener("click", async (e) => {
    const btn = e.currentTarget, shot = $('[data-dep-source="new"]').value;
    btn.disabled = true;
    $("#mining-deposits-msg").textContent = "Saving…";
    const d = await changeDeposits("/api/mining/deposits", "POST", shot ? { shot } : {});
    btn.disabled = false;
    if (!d) return;
    const uid = d.added || d.existing, dep = d.deposits.find((x) => x.uid === uid);
    miningState.depositOpen.add(uid);
    renderMiningDeposits();
    $("#mining-deposits-msg").textContent = d.added
      ? `Saved ${dep.name}. That's one deposit: use the Mark buttons on its card for the rigs.`
      : `You already saved this spot as ${dep.name}. To add a rig, use the Mark buttons on its card.`;
    pollMiningPosition();
  });
  $("#mining-deposits-export").addEventListener("click", async () => {
    let d;
    try { d = await api("/api/mining/deposits/export"); }
    catch { $("#mining-deposits-msg").textContent = "Couldn't export your deposits."; return; }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
    a.download = `raxxla-deposits-${d.exported_at.slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
  });
  $("#mining-deposits-import").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    let payload;
    try { payload = JSON.parse(await file.text()); }
    catch { $("#mining-deposits-msg").textContent = "That file isn't a deposits export."; return; }
    const d = await changeDeposits("/api/mining/deposits/import", "POST", payload);
    if (!d) return;
    renderMiningDeposits();
    const n = d.imported;
    $("#mining-deposits-msg").textContent = `Imported: ${n.added} new, ${n.updated} updated, ${n.skipped} already up to date.`;
  });
  document.addEventListener("visibilitychange", pollMiningPosition);
}

// --- outline editor: one screenshot, traced and put to scale ---
//
// Lives outside the deposit list, which is redrawn on every journal write.
// `ed` is the open session: the picture's pixels, your corrections, the clicks.
let outlineEd = null;
const OUTLINE_MAX_W = 1920;   // larger pictures are worked on at this width

const outlineDeposit = () => outlineEd && miningState.deposits
  && miningState.deposits.deposits.find((d) => d.uid === outlineEd.uid);

function outlineStatus(text, warn = false) {
  const el = $("#outline-status");
  el.textContent = text;
  el.classList.toggle("mn-warn", warn);
}

function openOutline(uid) {
  outlineEd = { uid, tool: "pick", points: {}, seq: 0 };
  const dep = outlineDeposit();
  if (!dep) { outlineEd = null; return; }
  $("#mining-outline").classList.remove("hidden");
  $("#outline-title").textContent = `Outline: ${dep.name} · ${dep.body}`;
  $("#outline-work").classList.add("hidden");
  $("#outline-canvas").width = 1;   // hidden until a picture is open
  $("#outline-result").innerHTML = "";
  const shots = outlineShots(miningState.deposits.shots, dep.body);
  $("#outline-shot").innerHTML = outlineShotOptions(shots);
  outlineStatus(shots.length ? "Pick the shot that shows the whole purple area and both rigs, from straight above."
    : "No F10 pictures from this body in your screenshot folder. Choose a file instead.");
  $("#mining-outline").scrollIntoView({ block: "start" });
}

// Keeps the picture you have open selected, even once its file is deleted.
function refreshOutlineShots() {
  const dep = outlineDeposit();
  if (!dep) return;
  const sel = $("#outline-shot"), was = sel.value, label = was && sel.selectedOptions[0].textContent;
  sel.innerHTML = outlineShotOptions(outlineShots(miningState.deposits.shots, dep.body));
  if (was && ![...sel.options].some((o) => o.value === was)) sel.add(new Option(label, was));
  sel.value = was;
}

function closeOutline() {
  if (outlineEd && outlineEd.bitmap) outlineEd.bitmap.close();
  outlineEd = null;
  $("#mining-outline").classList.add("hidden");
}

async function loadOutlinePicture(getBlob, shot) {
  const ed = outlineEd, seq = ++ed.seq;
  outlineStatus("Opening the picture…");
  let bitmap;
  try { bitmap = await createImageBitmap(await getBlob()); }
  catch (e) {
    if (ed === outlineEd && seq === ed.seq) outlineStatus(e.userText || "That file couldn't be opened as a picture.", true);
    return;
  }
  if (ed !== outlineEd || seq !== ed.seq) { bitmap.close(); return; }
  if (ed.bitmap) ed.bitmap.close();
  const w = Math.min(bitmap.width, OUTLINE_MAX_W), h = Math.round(bitmap.height * w / bitmap.width);
  const canvas = $("#outline-canvas");
  canvas.width = w; canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(bitmap, 0, 0, w, h);
  Object.assign(ed, { bitmap, shot, w, h, rgba: ctx.getImageData(0, 0, w, h).data, paint: new Uint8Array(w * h),
                      seed: null, trace: null, points: {}, overlay: null, view: { z: 1, x: 0, y: 0 } });
  $("#outline-work").classList.remove("hidden");
  $("#outline-result").innerHTML = "";
  setOutlineTool("pick");
  drawOutline();
}

const OUTLINE_TOOL_HINT = {
  pick: "Click anywhere inside the purple. Scroll to zoom, drag to move the picture.",
  add: "Paint over purple that was missed. Drag with the right button to move the picture.",
  erase: "Paint over anything that isn't deposit. Drag with the right button to move the picture.",
  1: "Click rig 1.", 2: "Click rig 2.", 3: "Click the check rig.",
  rhino: "Click the Rhino's nose to check for a tilted camera, or just press Calculate.",
};

function setOutlineTool(tool) {
  const ed = outlineEd, dep = outlineDeposit();
  if (!ed || !dep) return;
  if (DEPOSIT_SLOTS[tool] && !dep.rigs[tool]) {
    outlineStatus(`${DEPOSIT_SLOTS[tool]} has no position yet. Mark it on the deposit below first.`, true);
    return;
  }
  if (tool === "rhino" && !outlineRhino()) {
    outlineStatus("Only an F10 shot taken from the Rhino says where it was. Use a check rig with this picture.", true);
    return;
  }
  ed.tool = tool;
  $$("#outline-tools [data-otool]").forEach((b) => {
    b.classList.toggle("on", b.dataset.otool === tool);
    b.setAttribute("aria-pressed", b.dataset.otool === tool);
  });
  outlineStatus(OUTLINE_TOOL_HINT[tool]);
}

// The open picture as an F10 shot from the Rhino, which says where its nose was.
const outlineRhino = () => {
  const dep = outlineDeposit();
  return dep && miningState.deposits.shots.find((s) => s.at === outlineEd.shot && s.body === dep.body && s.vehicle === "srv");
};

// Trace again from the current click, colour rule and corrections.
function retraceOutline() {
  const ed = outlineEd;
  if (!ed || !ed.seed) return false;
  const found = outlineRegion(ed.rgba, ed.w, ed.h, ed.seed, ed.threshold, ed.paint);
  $("#outline-result").innerHTML = "";
  ed.shape = null;
  if (!found) {
    ed.trace = ed.overlay = null;
    drawOutline();
    outlineStatus("No purple there with this colour setting. Click inside it again, or lower the setting.", true);
    return false;
  }
  const loops = outlineLoops(found.region, ed.w, ed.h).map((l) => outlineSimplify(l, 1)).filter((l) => l.length >= 3);
  ed.trace = { outline: loops[0], holes: loops.slice(1), clipped: found.clipped };
  const tint = new ImageData(ed.w, ed.h);
  for (let i = 0; i < found.region.length; i++) if (found.region[i]) { tint.data[i * 4 + 1] = 220; tint.data[i * 4 + 2] = 255; tint.data[i * 4 + 3] = 50; }
  ed.overlay = document.createElement("canvas");
  ed.overlay.width = ed.w; ed.overlay.height = ed.h;
  ed.overlay.getContext("2d").putImageData(tint, 0, 0);
  drawOutline();
  outlineStatus(found.clipped ? "Traced, but the purple runs off the edge of the picture. A shot from further out would show all of it."
    : "Traced. Fix it with Add and Erase if needed, then click the rigs.", found.clipped);
  return true;
}

function drawOutline(stroke) {
  const ed = outlineEd, ctx = $("#outline-canvas").getContext("2d");
  const { z, x: left, y: top } = ed.view, unit = ed.w / 900 / z;   // lines and marks keep their size on screen
  $("#outline-zoom").textContent = z > 1 ? `Fit · ${Math.round(z * 100)}%` : "Fit";
  ctx.setTransform(z, 0, 0, z, -left * z, -top * z);
  ctx.drawImage(ed.bitmap, 0, 0, ed.w, ed.h);
  if (ed.overlay) ctx.drawImage(ed.overlay, 0, 0);
  if (ed.trace) {
    ctx.strokeStyle = "#5fe3ff"; ctx.lineWidth = 1.5 * unit;
    for (const loop of [ed.trace.outline, ...ed.trace.holes]) {
      ctx.beginPath();
      loop.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
      ctx.closePath(); ctx.stroke();
    }
  }
  if (stroke) {
    ctx.strokeStyle = ed.tool === "add" ? "rgba(95,227,255,.6)" : "rgba(255,82,82,.6)";
    ctx.lineWidth = ed.brush * 2; ctx.lineCap = ctx.lineJoin = "round";
    ctx.beginPath();
    stroke.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
    if (stroke.length === 1) ctx.lineTo(stroke[0][0] + 0.1, stroke[0][1]);
    ctx.stroke();
  }
  ctx.font = `bold ${14 * unit}px sans-serif`;
  for (const [slot, [x, y]] of Object.entries(ed.points)) {
    const r = 9 * unit;
    ctx.strokeStyle = "#ffd479"; ctx.fillStyle = "#ffd479"; ctx.lineWidth = 2 * unit;
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.moveTo(x - r * 1.6, y); ctx.lineTo(x - r * 0.4, y); ctx.moveTo(x + r * 0.4, y); ctx.lineTo(x + r * 1.6, y);
    ctx.moveTo(x, y - r * 1.6); ctx.lineTo(x, y - r * 0.4); ctx.moveTo(x, y + r * 0.4); ctx.lineTo(x, y + r * 1.6);
    ctx.stroke();
    ctx.fillText({ 3: "check", rhino: "Rhino" }[slot] || slot, x + r * 1.3, y - r * 1.1);
  }
}

// The part of the picture on show: `z` times life size, with (x, y) at the top
// left. It never leaves the picture.
const OUTLINE_MAX_ZOOM = 12;
function outlineView(z, x, y, w, h) {
  z = Math.min(OUTLINE_MAX_ZOOM, Math.max(1, z));
  return { z, x: Math.min(w - w / z, Math.max(0, x)), y: Math.min(h - h / z, Math.max(0, y)) };
}

// Zoom by `by`, keeping the picture point `at` where it is on screen.
function outlineZoomed(v, by, [px, py], w, h) {
  const z = Math.min(OUTLINE_MAX_ZOOM, Math.max(1, v.z * by));
  return outlineView(z, px - (px - v.x) * v.z / z, py - (py - v.y) * v.z / z, w, h);
}

// Every pixel within `r` of the stroke becomes added (1) or erased (2).
function paintOutline(paint, w, h, stroke, r, value) {
  const dab = (cx, cy) => {
    for (let y = Math.max(0, Math.ceil(cy - r)); y <= Math.min(h - 1, cy + r); y++)
      for (let x = Math.max(0, Math.ceil(cx - r)); x <= Math.min(w - 1, cx + r); x++)
        if ((x - cx) ** 2 + (y - cy) ** 2 <= r * r) paint[y * w + x] = value;
  };
  stroke.forEach(([x, y], i) => {
    const [px, py] = stroke[i - 1] || [x, y];
    const steps = Math.max(1, Math.ceil(Math.hypot(x - px, y - py) / Math.max(1, r / 2)));
    for (let k = 1; k <= steps; k++) dab(px + (x - px) * k / steps, py + (y - py) * k / steps);
  });
}

function outlineClick(at) {
  const ed = outlineEd;
  if (ed.tool === "pick") {
    const x = Math.floor(at[0]), y = Math.floor(at[1]);
    const t = outlineThreshold(ed.rgba, ed.w, ed.h, x, y);
    // On a rock or the Rhino the colour says nothing: keep the setting there is.
    if (t != null) { ed.threshold = t; $("#outline-colour").value = t; }
    else if (!ed.threshold) ed.threshold = Number($("#outline-colour").value);
    ed.seed = [x, y];
    if (retraceOutline() && !ed.points[1]) {
      const dep = outlineDeposit();
      if (dep && dep.rigs[1]) {
        setOutlineTool("1");
        outlineStatus(ed.trace.clipped
          ? "Traced, but the purple runs off the edge, so the size will come out small. A shot from further out would fix that. Next, click rig 1."
          : "Traced. Fix it with Add and Erase if needed. Next, click rig 1.", ed.trace.clipped);
      }
    }
    return;
  }
  ed.points[ed.tool] = at;
  $("#outline-result").innerHTML = "";
  ed.shape = null;
  drawOutline();
  const dep = outlineDeposit(), next = ["1", "2", "3"].find((s) => !ed.points[s] && dep && dep.rigs[s]);
  if (next) setOutlineTool(next);
  else if (!ed.points.rhino && outlineRhino()) setOutlineTool("rhino");
  else outlineStatus("All placed. Press Calculate, or pick a button to move one.");
}

async function sendOutline(save) {
  const ed = outlineEd;
  if (!ed || !ed.trace) { outlineStatus("Click inside the purple first.", true); return; }
  const { rhino, ...points } = ed.points;
  const body = { ...ed.trace, points, rhino, size: [ed.w, ed.h], shot: ed.shot, save };
  let r, d;
  try {
    r = await fetch(`/api/mining/deposits/${encodeURIComponent(ed.uid)}/shape`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    d = await r.json();
  } catch { outlineStatus("Couldn't reach the app. Nothing was changed.", true); return; }
  if (ed !== outlineEd) return;
  if (!r.ok) { outlineStatus(`${d.error || "That didn't work"}.`, true); return; }
  miningState.deposits = d;
  renderMiningDeposits();
  if (save) {
    closeOutline();
    $("#mining-deposits-msg").textContent = "Outline saved.";
    return;
  }
  ed.shape = d.shape;
  if (d.moved) { Object.assign(ed.points, d.moved); drawOutline(); }
  $("#outline-result").innerHTML = shapeBlock(d.shape)
    + (d.shape.layout ? `<p class="cr-sub">${layoutText(d.shape.layout)}</p>` : "")
    + `<button type="button" class="btn-link" id="outline-save">Save outline</button>`;
  $("#outline-save").addEventListener("click", () => sendOutline(true));
  outlineStatus(d.moved ? "Some rig clicks were swapped, so they've been put right on the picture. Check the numbers, then save." : "", !!d.moved);
}

function initOutlineEditor() {
  $("#outline-close").addEventListener("click", closeOutline);
  $("#outline-calc").addEventListener("click", () => sendOutline(false));
  $("#outline-tools").addEventListener("click", (e) => {
    const b = e.target.closest("[data-otool]");
    if (b) setOutlineTool(b.dataset.otool);
    const zoom = e.target.closest("[data-ozoom]"), ed = outlineEd;
    if (!zoom || !ed || !ed.view) return;
    const v = ed.view, middle = [v.x + ed.w / v.z / 2, v.y + ed.h / v.z / 2];
    ed.view = outlineZoomed(v, { in: 1.5, out: 1 / 1.5, fit: 0 }[zoom.dataset.ozoom], middle, ed.w, ed.h);
    drawOutline();
  });
  $("#outline-shot").addEventListener("change", (e) => {
    const at = e.target.value;
    if (at) loadOutlinePicture(async () => {
      const r = await fetch(`/api/mining/shot?at=${encodeURIComponent(at)}`);
      if (!r.ok) throw Object.assign(new Error("shot"), { userText: `${(await r.json()).error}.` });
      return r.blob();
    }, at);
  });
  $("#outline-file").addEventListener("change", (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file || !outlineEd) return;
    $("#outline-shot").value = "";
    loadOutlinePicture(async () => file, file.name.slice(0, 40));
  });
  $("#outline-colour").addEventListener("change", (e) => {
    if (!outlineEd) return;
    outlineEd.threshold = Number(e.target.value);
    retraceOutline();
  });
  $("#outline-reset").addEventListener("click", () => {
    if (!outlineEd || !outlineEd.paint) return;
    outlineEd.paint.fill(0);
    retraceOutline();
  });

  const canvas = $("#outline-canvas");
  let stroke = null, drag = null;
  const at = (e) => {
    const b = canvas.getBoundingClientRect(), v = outlineEd.view;
    return [v.x + (e.clientX - b.left) * canvas.width / b.width / v.z, v.y + (e.clientY - b.top) * canvas.height / b.height / v.z];
  };
  canvas.addEventListener("wheel", (e) => {
    const ed = outlineEd;
    // Fully out, scrolling down goes on to the page.
    if (!ed || !ed.view || !e.deltaY || (ed.view.z === 1 && e.deltaY > 0)) return;
    e.preventDefault();
    const turn = Math.max(-240, Math.min(240, e.deltaY * (e.deltaMode ? 33 : 1)));
    ed.view = outlineZoomed(ed.view, Math.exp(-turn * 0.002), at(e), ed.w, ed.h);
    drawOutline(stroke || undefined);
  }, { passive: false });
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  const painting = () => outlineEd.tool === "add" || outlineEd.tool === "erase";
  canvas.addEventListener("pointerdown", (e) => {
    if (!outlineEd || !outlineEd.view || stroke || drag) return;
    e.preventDefault();
    if (e.button !== 0 || !painting()) {
      // A click only counts on release, and only if it didn't turn into a drag.
      drag = { ed: outlineEd, from: [e.clientX, e.clientY], at: at(e), view: outlineEd.view, click: e.button === 0, moved: false };
      canvas.setPointerCapture(e.pointerId);
      return;
    }
    if (!outlineEd.seed) { outlineStatus("Click inside the purple first, then correct it.", true); return; }
    outlineEd.brush = Number($("#outline-brush").value) * canvas.width / 900 / outlineEd.view.z;
    canvas.setPointerCapture(e.pointerId);
    stroke = [at(e)];
    drawOutline(stroke);
  });
  canvas.addEventListener("pointermove", (e) => {
    if (drag && drag.ed === outlineEd) {
      const dx = e.clientX - drag.from[0], dy = e.clientY - drag.from[1];
      if (!drag.moved && Math.hypot(dx, dy) < 5) return;
      drag.moved = true;
      canvas.classList.add("panning");
      const ed = outlineEd, v = drag.view, k = canvas.width / canvas.getBoundingClientRect().width / v.z;
      ed.view = outlineView(v.z, v.x - dx * k, v.y - dy * k, ed.w, ed.h);
      drawOutline();
      return;
    }
    if (!stroke || !outlineEd) return;
    stroke.push(at(e));
    drawOutline(stroke);
  });
  const finish = () => {
    if (drag) {
      const d = drag;
      drag = null;
      canvas.classList.remove("panning");
      if (d.click && !d.moved && d.ed === outlineEd) outlineClick(d.at);
      return;
    }
    if (!stroke || !outlineEd) { stroke = null; return; }
    paintOutline(outlineEd.paint, outlineEd.w, outlineEd.h, stroke, outlineEd.brush, outlineEd.tool === "add" ? 1 : 2);
    stroke = null;
    retraceOutline();
  };
  canvas.addEventListener("pointerup", finish);
  canvas.addEventListener("pointercancel", () => { stroke = drag = null; canvas.classList.remove("panning"); if (outlineEd) drawOutline(); });
}

async function loadMiningSessions() {
  const gap = miningState.sessionGap;
  if (!miningState.sessions[gap]) {
    try {
      const [sessions, hotspots] = await Promise.all([
        api(`/api/mining/sessions?gap=${gap}`),
        miningState.hotspots ? Promise.resolve(miningState.hotspots) : api("/api/mining/hotspots"),
      ]);
      miningState.sessions[gap] = sessions;
      miningState.hotspots = hotspots;
    } catch {
      $("#mining-sessions").innerHTML = `<p class="muted cr-note">Couldn't load right now. It'll retry on the next journal update.</p>`;
      return;
    }
  }
  renderMiningAll();
}

function renderMiningAll() {
  renderMiningSummary();
  renderMiningFilters();
  renderMiningCards();
  renderMiningPlaces();
  renderMiningCommodities();
}

function renderMiningSummary() {
  const d = miningScopeView(miningState.sessions[miningState.sessionGap], miningState.scope);
  if (!d) return;
  const o = d.overview || {};
  const fuelNote = o.fuel_value != null ? "Includes tritium burned as carrier fuel, valued at what it would have cost to buy (an estimate). " : "";
  $("#mining-summary").innerHTML = `<div class="lo-summary">
    <div><span class="sb-big sb-first">${esc((o.tons || 0).toLocaleString())}</span><span class="sb-cap">tonnes refined${o.tons_per_hour ? ` · ${esc(Math.round(o.tons_per_hour).toLocaleString())} t/h` : ""}</span></div>
    <div title="${esc(`${fuelNote}Revenue from selling mined ore. Not profit: no ship, limpet or time cost is counted.`)}"><span class="sb-big">${esc(miningValueLabel(o.total_value, o.fuel_value))}</span><span class="sb-cap">Cr of ore${o.value_per_hour ? ` · ${esc(miningValueLabel(o.value_per_hour, o.fuel_value))}/h` : ""}</span></div>
    <div><span class="sb-big">${esc(abbrevNum(o.sold_value || 0))}</span><span class="sb-cap">Cr sold · ${esc((o.sold_tons || 0).toLocaleString())} t</span></div>
    ${miningState.scope === "planetary" ? "" : `<div title="Prospected asteroids whose content read Medium or High"><span class="sb-big">${o.hit_rate != null ? esc(Math.round(o.hit_rate * 100)) + "%" : "—"}</span><span class="sb-cap">of ${esc((o.prospected || 0).toLocaleString())} rocks worth mining</span></div>`}
    <div><span class="sb-big">${esc((o.sessions || 0).toLocaleString())}</span><span class="sb-cap">sessions · ${miningState.scope === "planetary"
      ? `${esc(o.surface_sites || 0)} bod${o.surface_sites === 1 ? "y" : "ies"}` : `${esc(o.rings || 0)} ring${o.rings === 1 ? "" : "s"}`}</span></div>
  </div>`;
}

function renderMiningFilters() {
  const d = miningScopeView(miningState.sessions[miningState.sessionGap], miningState.scope) || {};
  const f = miningState.filter;
  const chip = (group, value, label) => `<button type="button" class="rmode${f[group] === value ? " on" : ""}" data-mnf="${group}" data-mnv="${esc(value)}">${esc(label)}</button>`;
  const salvage = (d.overview || {}).limpet_only_sessions || 0;
  const gaps = [[15, "15 min"], [30, "30 min"], [45, "45 min"], [90, "90 min"], [180, "3 hours"]]
    .map(([v, l]) => `<option value="${v}"${miningState.sessionGap === v ? " selected" : ""}>${l}</option>`).join("");
  $("#mining-filters").innerHTML = `
    <div class="route-modes">${chip("fate", "any", "Any fate")}${chip("fate", "sold", "Sold")}${chip("fate", "fuel", "Fuel")}</div>
    ${salvage ? `<button type="button" class="rmode${f.salvage ? " on" : ""}" id="mining-salvage" title="${miningState.scope === "planetary" ? "Runs where the Rhino was out and nothing was refined" : "Groups where limpets flew but no asteroid was prospected, cracked or refined: salvage or cargo recovery, not mining"}">+ ${esc(salvage)} ${miningState.scope === "planetary" ? "without ore" : "limpet-only"}</button>` : ""}
    <label class="muted mn-gapsel" title="The journal has no 'started mining' event: a session runs until the ring changes or mining stops for longer than this">Split after <select id="mining-session-gap" class="cr-select">${gaps}</select></label>
    ${miningState.place ? `<button type="button" class="cr-fchip" id="mining-place-clear" title="Show every place again">${esc(miningState.place)} ✕</button>` : ""}`;
  $$("#mining-filters [data-mnf]").forEach((b) => b.addEventListener("click", () => {
    miningState.filter[b.dataset.mnf] = b.dataset.mnv;
    renderMiningFilters();
    renderMiningCards();
  }));
  const sv = $("#mining-salvage");
  if (sv) sv.addEventListener("click", () => { f.salvage = !f.salvage; renderMiningFilters(); renderMiningCards(); });
  $("#mining-session-gap").addEventListener("change", (e) => {
    miningState.sessionGap = Number(e.target.value);
    miningState.sessionOpen.clear();
    loadMiningSessions();
  });
  const pc = $("#mining-place-clear");
  if (pc) pc.addEventListener("click", () => { miningState.place = null; renderMiningFilters(); renderMiningCards(); renderMiningPlaces(); });
}

function renderMiningCards() {
  const d = miningScopeView(miningState.sessions[miningState.sessionGap], miningState.scope);
  if (!d) return;
  const all = d.sessions || [];
  const basis = d.fuel_value_basis;
  const filtered = miningFilterActive(miningState.filter, miningState.place);
  const list = miningFilterSessions(all, miningState.filter, miningState.place);
  const { recent, months } = miningFoldMonths(list, filtered);
  const ctx = { hotspots: miningHotspotIndex(miningState.hotspots), log: miningState.log };
  const card = (s) => miningSessionCard(s, basis, ctx);
  const monthHtml = months.map(({ month, sessions }) => {
    const open = miningState.months.has(month);
    return miningMonthRow(month, sessions, open) + (open ? sessions.map(card).join("") : "");
  }).join("");
  $("#mining-sessions").innerHTML = list.length ? recent.map(card).join("") + monthHtml
    : `<p class="muted cr-note">${all.length ? "Nothing matches these filters." : miningState.scope === "planetary" ? "No Rhino mining sessions in your journals yet." : "No ring mining sessions in your journals yet."}</p>`;
  $$("#mining-sessions .mn-card").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system") || e.target.closest("details")) return;
    const idx = Number(el.dataset.msindex);
    if (miningState.sessionOpen.has(idx)) miningState.sessionOpen.delete(idx);
    else {
      miningState.sessionOpen.add(idx);
      if (!miningState.log) loadMiningLog();
    }
    renderMiningCards();
  }));
  $$("#mining-sessions .cr-month").forEach((el) => el.addEventListener("click", () => {
    const m = el.dataset.month;
    if (miningState.months.has(m)) miningState.months.delete(m); else miningState.months.add(m);
    renderMiningCards();
  }));
  wireSystemClicks($("#mining-sessions"));
}

async function loadMiningLog() {
  try { miningState.log = await api("/api/mining/log"); }
  catch { miningState.log = []; }
  renderMiningCards();
}

function renderMiningPlaces() {
  const d = miningScopeView(miningState.sessions[miningState.sessionGap], miningState.scope);
  if (!d) return;
  const rankBy = miningState.placeRank;
  const places = miningPlaces(d.sessions || [], rankBy);
  const shown = miningState.placesAll ? places : places.slice(0, 8);
  const top = Math.max(0, ...places.filter((p) => p.ranked).map((p) => (rankBy === "t" ? p.tons_per_hour : p.value_per_hour) || 0));
  const chip = (v, l) => `<button type="button" class="rmode${rankBy === v ? " on" : ""}" data-mnrank="${v}">${l}</button>`;
  $("#mining-places").innerHTML = `<div class="cr-panel">
    <div class="cr-ftitle">Best places <span class="route-modes mn-rank">${chip("cr", "Cr/h")}${chip("t", "t/h")}</span></div>
    <p class="muted cr-note">Your own yield, over the time you spent there. Click a place to see only its sessions.</p>
    ${shown.map((p) => miningPlaceRow(p, rankBy, top, miningState.place === p.place)).join("") || `<p class="muted cr-note">Nothing mined yet.</p>`}
    ${places.length > 8 ? `<button type="button" class="cr-more" id="mining-places-more">${miningState.placesAll ? "Show fewer" : `Show all ${places.length}`}</button>` : ""}
  </div>`;
  $$("#mining-places [data-mnrank]").forEach((b) => b.addEventListener("click", () => { miningState.placeRank = b.dataset.mnrank; renderMiningPlaces(); }));
  $$("#mining-places .mn-place").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest(".system")) return;
    miningState.place = miningState.place === el.dataset.place ? null : el.dataset.place;
    renderMiningFilters();
    renderMiningCards();
    renderMiningPlaces();
  }));
  const more = $("#mining-places-more");
  if (more) more.addEventListener("click", () => { miningState.placesAll = !miningState.placesAll; renderMiningPlaces(); });
  wireSystemClicks($("#mining-places"));
}

function renderMiningCommodities() {
  const d = miningScopeView(miningState.sessions[miningState.sessionGap], miningState.scope);
  if (!d) return;
  const o = d.overview || {};
  const basis = d.fuel_value_basis;
  // Sorted here: Flask's JSON sorts object keys, undoing the server's order.
  const rows = Object.entries(o.tons_by_commodity || {}).sort((a, b) => b[1] - a[1]);
  const top = rows.length ? rows[0][1] : 0;
  const caveats = [
    basis ? `Fuel is valued at ${Math.round(basis.unit_price).toLocaleString()} Cr/t, the weighted mean of your own ${basis.purchases} tritium purchases (they ranged ${basis.min_price.toLocaleString()}–${basis.max_price.toLocaleString()} Cr/t), so treat it as a midpoint.`
      : "You have no tritium purchases on record, so fuel burned can't be valued.",
    "Sales are matched to the session that mined the ore, first in first out, across mining and purchases.",
    o.purchased_tons_sold ? `${o.purchased_tons_sold.toLocaleString()} t you bought and sold on is left out: hauling isn't mining.` : "",
    (o.unattributed_sold_tons || o.unattributed_fuel_tons) ? `${(o.unattributed_sold_tons || 0).toLocaleString()} t sold and ${(o.unattributed_fuel_tons || 0).toLocaleString()} t burned had no mined or bought lot on hand to come from (cargo from before your journals start), so no session gets credit for them.` : "",
  ].filter(Boolean);
  $("#mining-commodities").innerHTML = `<div class="cr-panel">
    <div class="cr-ftitle">What you mined</div>
    ${rows.map(([c, t]) => `<div class="mn-crow"><span class="mn-cname"><span class="mn-swatch" style="background:${miningCommodityColour(c)}"></span>${esc(c)}</span>
      <span class="mn-ratebar"><span style="width:${(top ? t / top * 100 : 0).toFixed(1)}%;background:${miningCommodityColour(c)}"></span></span>
      <span class="mn-cnum">${esc(t.toLocaleString())} t</span></div>`).join("") || `<p class="muted cr-note">Nothing refined yet.</p>`}
    <div class="cr-fstats">${esc((o.sold_tons || 0).toLocaleString())} t sold · ${esc((o.fuel_tons || 0).toLocaleString())} t burned as fuel${o.fuel_value != null ? ` (~${esc(abbrevNum(o.fuel_value))} Cr avoided)` : ""}${o.lost_tons ? ` · ${esc(o.lost_tons.toLocaleString())} t lost when your ship was destroyed` : ""}</div>
    ${caveats.map((c) => `<p class="muted cr-note">${esc(c)}</p>`).join("")}
  </div>`;
}

const ORIGIN_MODE_OPTS = [
  { value: "current", label: "Current system" },
  { value: "custom", label: "Named system…" },
];
// Ring hotspot commodities the Finder can search for. Spelled the way the
// journal's Type_Localised spells them ("Low Temp. Diamonds", "Void Opal"),
// which is what mining_finder.normalize_commodity matches against.
const MINING_FINDER_COMMODITIES = [
  "Alexandrite", "Bauxite", "Benitoite", "Bertrandite", "Bromellite", "Coltan",
  "Gallite", "Gold", "Grandidierite", "Indite", "Lithium Hydroxide",
  "Low Temp. Diamonds", "Methane Clathrate", "Methanol Monohydrate Crystals",
  "Monazite", "Musgravite", "Osmium", "Painite", "Palladium", "Platinum",
  "Praseodymium", "Rutile", "Serendibite", "Silver", "Tritium", "Void Opal",
];

function initMiningFinder() {
  if (initMiningFinder._inited) return;
  initMiningFinder._inited = true;

  const originInput = $("#mining-finder-origin");
  renderPillGroup("#mining-finder-origin-mode", ORIGIN_MODE_OPTS, "current");
  wirePillGroup("#mining-finder-origin-mode", (v) => {
    originInput.classList.toggle("hidden", v !== "custom");
  });

  const sel = $("#mining-finder-commodity");
  MINING_FINDER_COMMODITIES.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c; opt.textContent = c;
    sel.appendChild(opt);
  });

  $("#mining-finder-btn").addEventListener("click", runMiningFinder);
}

async function runMiningFinder() {
  const params = new URLSearchParams();
  params.set("fetch", "1"); // explicit user action — the one place this is allowed
  const commodity = $("#mining-finder-commodity").value;
  if (commodity) params.set("commodity", commodity);
  if (pillGroupValue("#mining-finder-origin-mode") === "custom") {
    const name = $("#mining-finder-origin").value.trim();
    if (!name) { $("#mining-finder-status").textContent = "Name a system first."; return; }
    params.set("system", name);
  }

  const status = $("#mining-finder-status");
  const list = $("#mining-finder-list");
  status.textContent = "Searching — first pass over a new area can take a bit…";
  list.innerHTML = "";
  let body;
  try { body = await api(`/api/mining/finder?${params}`); }
  catch (e) { status.textContent = `Couldn't search: ${e.message}`; return; }
  if (body.error) { status.textContent = body.error; return; }

  const rows = body.results || [];
  status.textContent = `${rows.length.toLocaleString()} ring${rows.length === 1 ? "" : "s"} found near ${body.origin}`
    + (body.spansh_checked ? "" : " (Spansh unavailable — journal-only results)");
  list.innerHTML = rows.length ? rows.map((r) => `
    <div class="bio-row">
      <div class="bio-head">
        <span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>
        <span class="muted">${r.distance_ly.toLocaleString()} ly from ${esc(body.origin)}</span>
      </div>
      <div class="bio-stats">
        <span class="muted">${esc(r.body || "")}</span>
        ${(r.sources || []).map((s) => `<span class="tag${s === "journal" ? " good" : ""}" title="${
            s === "journal" ? "You've personally DSS-probed this ring" : "Spansh community data"}">${esc(s)}</span>`).join("")}
      </div>
      <div class="bio-stats">${(r.hotspots || []).map((h) =>
          `<span class="tag good">${esc(h.commodity)}${h.count ? ` ×${esc(h.count)}` : ""}</span>`).join("")}</div>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">Nothing found nearby — this far out, neither your own journal nor Spansh's community data has a hotspot for this commodity yet. Try "Any" commodity, or search from a system closer to the bubble.</p>`;
  wireSystemClicks();
}

function activateMiningTab() {
  if (!activateMiningTab._inited) {
    $$("#mining-scopes .nhmode").forEach((b) => b.addEventListener("click", () => setMiningScope(b.dataset.mscope)));
    $$("#mining-modes .nhmode").forEach((b) => b.addEventListener("click", () => setMiningMode(b.dataset.mmode)));
    initMiningDeposits();
    initMiningSystems();
    initOutlineEditor();
    miningState.scope = store.get("mining-scope", "ring");
    activateMiningTab._inited = true;
  }
  setMiningScope(miningState.scope);
}

async function loadMiningHotspots() {
  if (!miningState.hotspots) {
    try { miningState.hotspots = await api("/api/mining/hotspots"); }
    catch { $("#mining-hotspot-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  const rows = miningState.hotspots || [];
  $("#mining-hotspot-count").textContent = `${rows.length.toLocaleString()} rings probed with a hotspot`;
  $("#mining-hotspot-list").innerHTML = rows.length ? rows.slice().reverse().map((r) => `
    <div class="bio-row">
      <div class="bio-head">
        <span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>
        ${r.distance_ly != null ? `<span class="muted">${r.distance_ly.toLocaleString()} ly from you</span>` : ""}
        <span class="muted">${esc(tsShort(r.timestamp))}</span>
      </div>
      <div class="bio-stats">
        <span class="muted">${esc(r.body || "Unknown ring")}</span>
      </div>
      <div class="bio-stats">${(r.hotspots || []).map((h) =>
          `<span class="tag good">${esc(h.commodity)}${h.count ? ` ×${esc(h.count)}` : ""}</span>`).join("")}</div>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">No DSS-probed ring hotspots in your journals yet.</p>`;
  wireSystemClicks();
}


// --- settings: cache freshness + manual batch refresh ---
// One glance at every on-disk cache this app writes, and how old each is.
// Age never triggers a fetch on its own — see cache_status.py / diskcache.py —
// so this tab is the only place a refresh can be requested in bulk, and it's
// still one explicit click per category, never automatic.
function fmtAge(days) {
  if (days === null || days === undefined) return "—";
  if (days < 1) return "< 1 day";
  if (days < 30) return `${Math.round(days)} day${Math.round(days) === 1 ? "" : "s"}`;
  if (days < 365) return `${Math.round(days / 30)} month${Math.round(days / 30) === 1 ? "" : "s"}`;
  return `${(days / 365).toFixed(1)} years`;
}

async function loadCacheStatus() {
  loadFolder();
  api("/api/config").then((c) => { $("#settings-library").textContent = c.deposits_path; }).catch(() => {});
  let d;
  try { d = await api("/api/cache-status"); }
  catch { $("#settings-groups").innerHTML = `<p class="muted">Couldn't load cache status.</p>`; return; }

  $("#settings-summary").textContent =
    `Cached data is flagged stale after ${d.stale_after_days} day${d.stale_after_days === 1 ? "" : "s"} — ` +
    `Refresh, Clear, or Rebuild only what you ask for, so the free services this app leans on don't get hit ` +
    `more than you intend.`;

  const bySource = new Map();
  for (const g of d.groups) {
    if (!bySource.has(g.source)) bySource.set(g.source, []);
    bySource.get(g.source).push(g);
  }
  // Catalog first — it's the one with a Danger zone, so it shouldn't require
  // scrolling past every EDSM/Spansh cache to find it.
  const ordered = [...bySource.entries()].sort(([a], [b]) =>
    (a === "Canonn / GEC" ? -1 : b === "Canonn / GEC" ? 1 : 0));

  $("#settings-groups").innerHTML = ordered.map(([source, groups]) => {
    const totalCached = groups.reduce((a, g) => a + g.count, 0);
    const totalStale = groups.reduce((a, g) => a + g.stale_count, 0);
    return `<div class="cache-source">
      <div class="cache-source-head">
        <span class="cache-source-label">${esc(source)}</span>
        <span class="cache-source-meta muted">${totalCached.toLocaleString()} cached${totalStale ? ` · ${esc(totalStale)} stale` : ""}</span>
      </div>
      ${groups.map(renderCacheGroup).join("")}
    </div>`;
  }).join("");

  wireCacheButtons();
}

function renderCacheGroup(g) {
  if (g.key === "catalog_db") return renderCatalogGroup(g);

  const staleTag = g.stale_count
    ? `<span class="tag warn">${esc(g.stale_count)} stale</span>` : "";
  const refreshBtn = g.refreshable && g.stale_count
    ? `<button class="cache-refresh-btn" data-cat="${esc(g.key)}" data-scope="stale">Refresh ${esc(g.stale_count)} stale</button>`
    : "";
  const refreshAllBtn = g.refreshable && g.count
    ? `<button class="cache-refresh-btn" data-cat="${esc(g.key)}" data-scope="all">Refresh all ${esc(g.count)}</button>`
    : "";
  const clearBtn = g.clearable && g.count
    ? `<button class="cache-clear-btn" data-cat="${esc(g.key)}">Clear ${g.count.toLocaleString()}</button>`
    : "";
  const items = g.items.length
    ? `<details class="cache-items">
         <summary>Show ${g.items.length.toLocaleString()} cached file${g.items.length === 1 ? "" : "s"} (stalest first)</summary>
         ${g.items.map((it) =>
           `<div class="cache-item${it.stale ? " stale" : ""}">
              <span class="cache-item-name">${esc(it.name || it.path)}</span>
              <span class="cache-item-age muted">${esc(fmtAge(it.age_days))}${it.approximate ? " (approx)" : ""}</span>
            </div>`).join("")}
       </details>`
    : "";
  return `<div class="cache-group">
    <div class="cache-group-head">
      <span class="cache-group-label">${esc(g.label)}</span>
      <span class="cache-group-count muted">${g.count.toLocaleString()} cached</span>
      ${g.oldest_days !== null ? `<span class="muted">oldest ${esc(fmtAge(g.oldest_days))}</span>` : ""}
      ${staleTag}
      ${refreshBtn}${refreshAllBtn}${clearBtn}
    </div>
    ${g.note ? `<p class="muted cache-note-line">${g.note}</p>` : ""}
    ${items}
  </div>`;
}

// The Canonn/GEC catalog isn't a network cache — it's a local SQLite file
// carrying both community data and (for GEC) your own visited state, so it
// gets its own layout: a safe Update action up top, and Clear/Rebuild — the
// two ways to lose data — fenced off in a visually distinct danger zone
// with their own confirmation copy.
function renderCatalogGroup(g) {
  const built = g.count > 0;
  return `<div class="cache-group cache-group-catalog">
    <div class="cache-group-head">
      <span class="cache-group-label">${esc(g.label)}</span>
      <span class="cache-group-count muted">${built ? "built" : "not built yet"}</span>
      ${g.oldest_days !== null ? `<span class="muted">last built ${esc(fmtAge(g.oldest_days))} ago</span>` : ""}
      <button class="cache-update-btn" data-cat="${esc(g.key)}">Update</button>
    </div>
    ${g.note ? `<p class="muted cache-note-line">${g.note}</p>` : ""}
    <div class="cache-danger-zone">
      <div class="cache-danger-label">⚠ Danger zone</div>
      <div class="cache-danger-row">
        <div class="cache-danger-text">
          <strong>Rebuild from scratch</strong> — deletes catalog.db, then re-fetches every
          source live into a brand-new file. Guardian ruins/Thargoid sites/beacons come back
          exactly as before; GEC visited marks recompute automatically if
          <code>data/visited_systems.json</code> exists — everything else does not carry over.
        </div>
        <button class="cache-rebuild-btn" data-cat="${esc(g.key)}">${built ? "Rebuild" : "Build"}</button>
      </div>
      ${built ? `<div class="cache-danger-row">
        <div class="cache-danger-text">
          <strong>Clear</strong> — deletes catalog.db outright. Every POI badge in the app
          goes blank until you Update, Rebuild, or restart the server (which rebuilds it
          automatically if missing).
        </div>
        <button class="cache-clear-btn" data-cat="${esc(g.key)}">Clear</button>
      </div>` : ""}
    </div>
  </div>`;
}

// A sibling button's success can trigger loadCacheStatus(), which replaces
// the whole #settings-groups subtree (and rewires fresh listeners) while
// THIS handler's fetch is still in flight — its closed-over `btn` is now a
// detached node, so a failure written to it never reaches the visible DOM.
// Re-resolve the live node by its stable data attributes before touching it.
function liveCacheBtn(cls, cat, scope) {
  const sel = scope != null
    ? `.${esc(cls)}[data-cat="${esc(cat)}"][data-scope="${esc(scope)}"]`
    : `.${esc(cls)}[data-cat="${esc(cat)}"]`;
  return $(sel);
}

function wireCacheButtons() {
  $$(".cache-refresh-btn").forEach((btn) => btn.addEventListener("click", async () => {
    const cat = btn.dataset.cat, scope = btn.dataset.scope;
    btn.disabled = true;
    btn.textContent = "Refreshing…";
    try {
      const r = await api("/api/cache-refresh", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category: cat, scope }),
      });
      await loadCacheStatus();
      if (r.errors && r.errors.length) {
        console.warn(`cache refresh: ${r.errors.length} error(s)`, r.errors);
      }
    } catch (e) {
      const live = liveCacheBtn("cache-refresh-btn", cat, scope) || btn;
      live.disabled = false;
      live.textContent = "Refresh failed — retry";
    }
  }));

  $$(".cache-clear-btn").forEach((btn) => btn.addEventListener("click", async () => {
    const cat = btn.dataset.cat;
    const msg = cat === "catalog_db"
      ? "Delete catalog.db right now? Every POI badge (Guardian ruins, Thargoid sites, tourist beacons, GEC scenic sites) goes blank until you Update, Rebuild, or restart the server — this cannot be undone from here."
      : "Clear this cache? It refills the next time something needs it.";
    if (!confirm(msg)) return;
    btn.disabled = true;
    btn.textContent = "Clearing…";
    try {
      await api("/api/cache-clear", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category: cat }),
      });
      await loadCacheStatus();
    } catch (e) {
      const live = liveCacheBtn("cache-clear-btn", cat) || btn;
      live.disabled = false;
      live.textContent = "Clear failed — retry";
    }
  }));

  $$(".cache-update-btn").forEach((btn) => btn.addEventListener("click", async () => {
    const cat = btn.dataset.cat;
    btn.disabled = true;
    btn.textContent = "Updating…";
    try {
      await api("/api/catalog-update", { method: "POST" });
      await loadCacheStatus();
    } catch (e) {
      const live = liveCacheBtn("cache-update-btn", cat) || btn;
      live.disabled = false;
      live.textContent = "Update failed — retry";
    }
  }));

  $$(".cache-rebuild-btn").forEach((btn) => btn.addEventListener("click", async () => {
    if (!confirm("Rebuild the Canonn/GEC catalog from scratch? This deletes catalog.db and re-fetches every source live (takes a few seconds). GEC visited marks recompute automatically if data/visited_systems.json exists; nothing else carries over. This cannot be undone from here.")) return;
    const cat = btn.dataset.cat;
    btn.disabled = true;
    btn.textContent = "Rebuilding…";
    try {
      await api("/api/catalog-rebuild", { method: "POST" });
      await loadCacheStatus();
    } catch (e) {
      const live = liveCacheBtn("cache-rebuild-btn", cat) || btn;
      live.disabled = false;
      live.textContent = "Rebuild failed — retry";
    }
  }));
}

// --- frontier: coverage + first-discovery ---
const FRONTIER_RANGE_OPTS = [
  { value: "1000", label: "Within 1000 LY" },
  { value: "5000", label: "Within 5000 LY" },
  { value: "999999", label: "All" },
];
const frontierState = { firstsAll: false };
async function loadFrontier() {
  if (!state.galaxy) {
    try { state.galaxy = await api("/api/galaxy"); }
    catch { $("#frontier-hotspots").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load — retry on next journal update.</p>`; return; }
  }
  if (!$("#frontier-range").children.length) renderPillGroup("#frontier-range", FRONTIER_RANGE_OPTS, "999999");
  const range = Number(pillGroupValue("#frontier-range"));
  const all = state.galaxy.filter((s) => s.star_pos && (s.dist_from_sol ?? 9e18) <= range);
  const firsts = all.filter((s) => s.first_discovery);
  const furthest = firsts.reduce((a, s) => ((s.dist_from_sol || 0) > (a ? a.dist_from_sol || 0 : -1) ? s : a), null);
  $("#frontier-stats").textContent =
    `${all.length.toLocaleString()} systems mapped · ${firsts.length.toLocaleString()} first-discoveries (${all.length ? Math.round((100 * firsts.length) / all.length) : 0}%)` +
    (furthest ? ` · deepest ${furthest.name} @ ${Math.round(furthest.dist_from_sol).toLocaleString()} LY` : "");

  // Coverage heatmap on the galactic plane (X–Z); first-discoveries overlaid.
  const density = {
    type: "histogram2d", x: all.map((s) => s.star_pos[0]), y: all.map((s) => s.star_pos[2]),
    colorscale: [[0, "#0a0e1a"], [0.15, "#1a2340"], [0.5, "#4dd0e1"], [1, "#ff8c1a"]],
    nbinsx: 70, nbinsy: 70, showscale: true,
    colorbar: { title: "systems", tickfont: { color: "#d8e1f2" } }, hoverinfo: "skip",
  };
  const firstPts = {
    type: "scatter", mode: "markers",
    x: firsts.map((s) => s.star_pos[0]), y: firsts.map((s) => s.star_pos[2]),
    text: firsts.map((s) => `<b>${esc(s.name)}</b><br>★ first discovery<br>${esc(fmt(s.dist_from_sol, 1))} LY`),
    hoverinfo: "text", name: "first discoveries",
    marker: { size: 4, color: "#ffe000", opacity: 0.6, line: { width: 0 } },
  };
  const sol = {
    type: "scatter", mode: "markers+text", x: [0], y: [0], text: ["☉ Sol"],
    textposition: "top center", textfont: { color: "#ffe000", size: 12 },
    marker: { size: 10, color: "#ffe000", symbol: "star" }, hoverinfo: "text", name: "Sol",
  };
  // The map is the only part of this tab that needs the plotting library, so a
  // failure to load it costs the map and nothing else — the hotspot and
  // first-discovery lists below are local data and still render.
  try {
    await ensurePlotly();
    Plotly.newPlot("frontier-map", [density, firstPts, sol], {
      paper_bgcolor: "#0a0e1a", plot_bgcolor: "#0a0e1a", font: { color: "#d8e1f2" },
      margin: { l: 55, r: 30, t: 30, b: 50 }, showlegend: false,
      title: { text: "Coverage — galactic plane (X–Z) · gaps = unexplored", font: { color: "#ff8c1a" } },
      xaxis: { title: "X (LY)", color: "#7a8aaf", gridcolor: "#2a3553" },
      yaxis: { title: "Z (LY) — Rim ←→ Core", color: "#7a8aaf", gridcolor: "#2a3553", scaleanchor: "x" },
    }, { responsive: true, displaylogo: false });
    $("#frontier-map").on("plotly_click", (d) => {
      const p = d.points?.[0];
      if (p && p.data.name === "first discoveries") { const s = firsts[p.pointNumber]; if (s) showSystem(s.name); }
    });
  } catch (e) {
    plotlyFailed("#frontier-map", e);
  }

  // Frontier hotspots: 1000-LY X–Z sectors ranked by first-discovery count.
  const CELL = 1000;
  const cells = {}, totalPer = {};
  all.forEach((s) => {
    const k = Math.floor(s.star_pos[0] / CELL) + "," + Math.floor(s.star_pos[2] / CELL);
    totalPer[k] = (totalPer[k] || 0) + 1;
  });
  firsts.forEach((s) => {
    const cx = Math.floor(s.star_pos[0] / CELL), cz = Math.floor(s.star_pos[2] / CELL);
    const k = cx + "," + cz;
    (cells[k] || (cells[k] = { cx, cz, first: 0, systems: [] }));
    cells[k].first++; cells[k].systems.push(s);
  });
  const hot = Object.values(cells).sort((a, b) => b.first - a.first).slice(0, 15);
  $("#frontier-hotspots").innerHTML = hot.length ? hot.map((c) => {
    const k = c.cx + "," + c.cz, tot = totalPer[k] || c.first;
    const rep = c.systems.reduce((a, s) => ((s.dist_from_sol || 0) > (a.dist_from_sol || 0) ? s : a), c.systems[0]);
    const cd = Math.round(Math.sqrt((c.cx * CELL) ** 2 + (c.cz * CELL) ** 2));
    return `<div class="row"><span class="tag high">★ ${esc(c.first)}</span><span class="detail"><span class="system" data-system="${esc(rep.name)}">${esc(rep.name)}</span> <span class="muted">· ${esc(c.first)}/${esc(tot)} first-disc in sector · ~${cd.toLocaleString()} LY from Sol</span></span></div>`;
  }).join("") : `<p class="muted">No first-discoveries in range yet.</p>`;

  // The full first-discovery list comes with the codex payload (unsold and
  // planet counts per system); local data, so a failure costs only the list.
  if (!state.codex) {
    try { state.codex = await api("/api/codex"); }
    catch { $("#frontier-firsts").innerHTML = `<p class="muted cr-note">Couldn't load the list right now.</p>`; }
  }
  if (state.codex) renderFrontierFirsts(state.codex, range);
  wireSystemClicks();
}
// First discoveries: systems where nobody had claimed the arrival star. They
// used to be a mode on Codex AND a 150-row "deepest" list here; one full list
// now lives under the map that plots them, filtered by the same range.
function renderFrontierFirsts(d, range) {
  if (!$("#frontier-firsts-sort").children.length) renderPillGroup("#frontier-firsts-sort", CODEX_FIRSTS_SORT_OPTS, "distance");
  const sort = pillGroupValue("#frontier-firsts-sort");
  const unsoldOnly = $("#frontier-firsts-unsold").checked;
  const inRange = (d.firsts || []).filter((r) => (r.dist_from_sol ?? 0) <= range);
  let rows = inRange;
  if (unsoldOnly) rows = rows.filter((r) => (r.extra || {}).unsold);
  rows = [...rows].sort((a, b) => {
    const ax = a.extra || {}, bx = b.extra || {};
    if (sort === "bodies") return (bx.bodies || 0) - (ax.bodies || 0);
    if (sort === "unsold") return (bx.unsold || 0) - (ax.unsold || 0);
    if (sort === "name") return (a.name || "").localeCompare(b.name || "");
    return (rowDistance(a) ?? 9e18) - (rowDistance(b) ?? 9e18);
  });
  const totalUnsold = inRange.reduce((n, r) => n + ((r.extra || {}).unsold || 0), 0);
  $("#frontier-firsts-count").textContent =
    `${rows.length} of ${inRange.length} systems · ${totalUnsold.toLocaleString()} bodies still unsold`;

  const FIRSTS_SHOWN = 60;
  const shown = frontierState.firstsAll ? rows : rows.slice(0, FIRSTS_SHOWN);
  $("#frontier-firsts").innerHTML = rows.length ? shown.map((r) => {
    const x = r.extra || {};
    const dv = rowDistance(r);
    return `<div class="row cx-first">
      <span class="tag high">★</span>
      <span class="detail"><span class="system" data-system="${esc(r.system)}">${esc(r.name)}</span></span>
      <span class="cx-first-meta">
        ${x.bodies ? `<span class="tag" title="Planets you were first to scan. Stars are excluded — the honk reveals those free, and that is what the system-level ★ already says.">${esc(x.bodies)} planets</span>` : ""}
        ${x.mapped ? `<span class="tag good" title="Planets here that nobody has ever probed — first-mapped still going spare.">${esc(x.mapped)} unmapped</span>` : ""}
        ${x.unsold ? `<span class="tag warn" title="Planets you discovered whose data is still sitting in your ship, worth credits and unregistered until you sell it.">${esc(x.unsold)} unsold</span>` : ""}
      </span>
      <span class="muted codex-when">${esc(dv != null ? Math.round(dv).toLocaleString() + " ly" : "")}</span>
    </div>`;
  }).join("") + (rows.length > FIRSTS_SHOWN
    ? `<button type="button" class="cr-more" id="frontier-firsts-more">${frontierState.firstsAll ? "Show fewer" : `Show all ${rows.length.toLocaleString()}`}</button>`
    : "")
    : `<p class="muted cr-note">No first discoveries match.</p>`;
  const more = $("#frontier-firsts-more");
  if (more) more.addEventListener("click", () => { frontierState.firstsAll = !frontierState.firstsAll; renderFrontierFirsts(d, range); });
  wireSystemClicks();
}

wirePillGroup("#frontier-range", () => loadFrontier());
wirePillGroup("#frontier-firsts-sort", () => loadFrontier());
$("#frontier-firsts-unsold").addEventListener("input", () => loadFrontier());

// --- lore ---
async function loadLore(opts) {
  const q = opts && opts.fetch ? "?fetch=1" : "";
  const [lore, resolvedMap] = await Promise.all([
    api(`/api/lore${q}`),
    api("/api/resolved").catch(() => ({})),
  ]);
  state.lore = lore;
  const resolvedSet = new Set(Object.keys(resolvedMap || {}));

  // Resolved the same way any other system in the app resolves — journal
  // first, then EDSM — never a hand-typed distance. Three states, not two:
  // a real distance, "checked EDSM/journals and there's nothing there"
  // (several Dark Wheel novella names were never implemented in the game),
  // and "haven't checked yet" (cache-only by default; the Pull button asks).
  const allLore = [...(lore.old_worlds || []), ...(lore.other_lore_systems || []), ...(lore.guardian_beacons || [])];
  const unchecked = allLore.filter((s) => !s.checked).length;
  $("#lore-resolve-status").textContent = unchecked
    ? `${unchecked} not yet checked` : "";

  const loreRow = (s) => {
    const isResolved = resolvedSet.has(s.name);
    const badge = isResolved ? `<span class="tag good lore-badge">✓ done</span>` : "";
    const distHtml = s.dist != null
      ? `${esc(fmt(s.dist, 1))} LY`
      : s.checked
        ? `<span class="muted" title="Checked your journals and EDSM — no system by this name exists in the game">no ED system</span>`
        : `<span class="muted" title="Not checked yet — click Pull EDSM above">?</span>`;
    return `
      <div class="lore-item${isResolved ? " resolved" : ""}">
        <span class="sys" data-system="${esc(s.name)}">${esc(s.name)}</span>${badge}
        <span class="dist">${distHtml}</span>
        <span class="note">${s.note || ""}</span>
      </div>`;
  };

  $("#breadcrumb-list").innerHTML = lore.breadcrumbs
    .map(
      (b) => `
      <div class="breadcrumb-item">
        <span class="weight">+${esc(b.weight)}</span><span class="name">${esc(b.name)}</span>
        <div class="check">${esc(b.check)}</div>
        <div class="source muted">— ${esc(b.source)}</div>
      </div>`
    )
    .join("");

  const signalRow = (s) => {
    const nv = s.nearest_visited;
    const located = s.coords
      ? `<span class="tag high">located</span>`
      : `<span class="tag">no fixed point</span>`;
    const nearest = nv
      ? `<div class="check">Nearest visited: <span class="sys" data-system="${esc(nv.system)}">${esc(nv.system)}</span> — ${esc(fmt(nv.dist_ly, 1))} LY from source</div>`
      : "";
    return `
      <div class="breadcrumb-item">
        <span class="name">${esc(s.name)}</span> ${located}
        <div class="source muted">${esc(s.category)} · ${esc(s.location)}</div>
        <div class="check">${esc(s.description)}</div>
        ${nearest}
        <div class="source muted">— <a href="${esc(s.source)}" target="_blank" rel="noopener">Canonn</a></div>
      </div>`;
  };
  $("#lore-signals-list").innerHTML = (lore.lore_signals || []).map(signalRow).join("");

  $("#anchor-list").innerHTML = (lore.anchors || []).map((a) => {
    const nv = a.nearest_visited;
    const nearest = nv
      ? `<div class="check">Nearest visited: <span class="sys" data-system="${esc(nv.system)}">${esc(nv.system)}</span> — ${esc(fmt(nv.dist_ly, 1))} LY away</div>`
      : `<div class="check muted">You haven't visited near this yet.</div>`;
    return `
      <div class="breadcrumb-item">
        <span class="weight">◎ +${esc(a.weight)}</span><span class="name">${esc(a.name)}</span>
        <div class="check">${a.note}</div>
        ${nearest}
      </div>`;
  }).join("");

  $("#old-worlds-list").innerHTML = lore.old_worlds.map(loreRow).join("");
  $("#other-lore-list").innerHTML = lore.other_lore_systems.map(loreRow).join("");
  $("#guardian-beacons-list").innerHTML = (lore.guardian_beacons || []).map(loreRow).join("");
  wireSystemClicks();
}

// --- Raxxla: candidates + watchlist + lore, one subject ---
// They all concern the same search, so they share one tab. Sub-modes reuse the segmented control Anomalies/Non-human/
// Routes/Canonn Codex already share.
const raxxlaState = { mode: "candidates", wired: false };

function setRaxxlaMode(mode) {
  // Overview was dropped: it summarised the three modes beside it. A saved
  // "overview" lands on Candidates.
  if (!$(`#raxxla-modes .nhmode[data-rxmode="${mode}"]`)) mode = "candidates";
  raxxlaState.mode = mode;
  store.set("rx_mode", mode);
  $$("#raxxla-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.rxmode === mode));
  $$(".rx-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.rxpane !== mode));
  if (mode === "candidates") loadCandidates();
  else if (mode === "watchlist") loadWatchlist();
  else if (mode === "lore") loadLore();
  else if (mode === "names") loadNamingAnomalies();
}

function activateRaxxlaTab() {
  if (!raxxlaState.wired) {
    raxxlaState.wired = true;
    $$("#raxxla-modes .nhmode").forEach((b) =>
      b.addEventListener("click", () => setRaxxlaMode(b.dataset.rxmode)));
    raxxlaState.mode = store.get("rx_mode", "candidates");
    renderPillGroup("#naming-filter", NAMING_FILTER_OPTS, "deep");
    wirePillGroup("#naming-filter", () => loadNamingAnomalies());
    $("#lore-resolve-btn").addEventListener("click", async (e) => {
      e.target.disabled = true;
      e.target.textContent = "Pulling…";
      try { await loadLore({ fetch: true }); }
      finally {
        e.target.disabled = false;
        e.target.textContent = "⤓ Pull EDSM for unresolved lore systems";
      }
    });
  }
  setRaxxlaMode(raxxlaState.mode);
}

// --- Raxxla: superlatives (record-holders in your own journals, no network) ---
function superlativesRow(label, value) {
  return `<div class="breadcrumb-item">
      <span class="name"><span class="sys" data-system="${esc(label.system_name)}">${esc(label.system_name)}</span>${esc(label.body_name ? " · " + label.body_name : "")}</span>
      <div class="check">${esc(value)}</div>
    </div>`;
}

function renderSuperlativeCategory(elId, category, formatter) {
  const el = $(elId);
  if (!el) return;
  if (!category || category.error) {
    el.innerHTML = `<p class="muted">${esc(category?.error || "no data")}</p>`;
    return;
  }
  el.innerHTML = (category.entries || []).map(formatter).join("")
    || `<p class="muted">no data</p>`;
}

// Records by attribute — EDAstro's categories, your journals. Each row states
// the count it was drawn from: a record without a denominator isn't a claim.
function renderRecordsTable(recs) {
  const groups = (recs && recs.groups) || [];
  $("#records-count").textContent = recs && recs.attribute_count
    ? `(${recs.attribute_count} attributes measured)` : "";
  if (!groups.length) {
    $("#records-table").innerHTML = `<p class="muted">Nothing measured yet — scan some bodies.</p>`;
    return;
  }
  // One table, not one per group: six repeated header blocks wasted vertical
  // space and let each group pick its own column widths, so nothing lined up
  // down the page. Group names become spanning rows instead.
  const rows = groups.map((g) => `
    <tr class="rec-group"><th colspan="6">${esc(g.group)}</th></tr>
    ${g.attributes.map((a) => {
      const hi = a.highest[0], lo = a.lowest[0];
      const sys = esc(hi.system || "");
      return `<tr>
        <td class="rec-attr" title="${esc(a.label)}">${esc(a.label)}</td>
        <td class="num rec-best"><strong>${esc(recFmt(hi.value))}</strong>${
          a.unit ? `<span class="rec-unit">${esc(a.unit)}</span>` : ""}</td>
        <td class="rec-body"><span class="system" data-system="${sys}" title="${esc(hi.body)}">${esc(hi.body)}</span></td>
        <td class="num muted">${esc(lo ? recFmt(lo.value) : "—")}</td>
        <td class="num muted">${esc(recFmt(a.average))}</td>
        <td class="num muted">${a.count.toLocaleString()}</td>
      </tr>`;
    }).join("")}`).join("");

  $("#records-table").innerHTML = `
    <table class="data-table records-table">
      <colgroup>
        <col class="c-attr"><col class="c-best"><col class="c-body">
        <col class="c-num"><col class="c-num"><col class="c-num">
      </colgroup>
      <thead><tr>
        <th>Attribute</th><th class="num">Your record</th><th>Body</th>
        <th class="num">Lowest</th><th class="num">Average</th><th class="num">Measured</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

// Mirrors superlative_records._fmt — these span eccentricity (0.98) to ring
// mass (1e17), so a single fixed precision is unreadable at one end or the other.
function recFmt(v) {
  if (v == null) return "—";
  const a = Math.abs(v);
  if (a === 0) return "0";
  if (a >= 1e12 || a < 1e-4) return v.toExponential(3);
  if (a >= 100) return Math.round(v).toLocaleString();
  if (a >= 1) return v.toFixed(2);
  return parseFloat(v.toFixed(4)).toString();
}

async function copyRecordsForDiscord() {
  const msg = $("#records-copy-msg");
  msg.textContent = "building…";
  try {
    // Record + body only. Lowest/average/sample size stay on screen, where
    // they're context; in a pasted message they're noise, and dropping them
    // roughly halves the character count against Discord's 2,000 cap.
    const d = await api("/api/superlatives/export?top=1");
    const messages = d.messages || [];
    const joined = messages.join("\n\n");
    try {
      await navigator.clipboard.writeText(joined);
      msg.textContent = messages.length > 1
        ? `Copied — ${messages.length} messages (Discord caps one at 2,000 chars; paste them in order).`
        : "Copied.";
    } catch {
      // Clipboard needs a secure context; on plain http it throws. Showing the
      // text is the fallback that still gets the job done.
      msg.textContent = `${messages.length} message(s) — select and copy below.`;
    }
    const pre = $("#records-preview");
    pre.classList.remove("hidden");
    pre.innerHTML = messages.map((m, i) =>
      `<div class="muted" style="margin-top:0.6rem">Message ${esc(i + 1)} of ${messages.length} · ${m.length} chars</div>
       <textarea readonly rows="14" style="width:100%;font-family:ui-monospace,monospace;font-size:0.78rem">${
         esc(m)}</textarea>`).join("");
  } catch {
    msg.textContent = "Couldn't build the export.";
  }
}

async function loadSuperlatives() {
  const d = await api("/api/superlatives").catch(() => ({}));
  renderRecordsTable(d.records);
  const btn = $("#records-copy");
  if (btn && !btn.dataset.wired) {
    btn.dataset.wired = "1";
    btn.addEventListener("click", copyRecordsForDiscord);
  }
  const prefix = "#superlatives-local";
  renderSuperlativeCategory(`${prefix}-largest-stars`, d.largest_stars, (s) => superlativesRow(
    { system_name: s.system_name, body_name: s.name },
    `${s.subtype || "?"} — ${fmt(s.solar_radius, 1)} solar radii`
  ));
  renderSuperlativeCategory(`${prefix}-largest-black-hole`, d.largest_black_hole, (s) => superlativesRow(
    { system_name: s.system_name, body_name: s.name },
    `${fmt(s.solar_masses, 1)} solar masses`
  ));
  renderSuperlativeCategory(`${prefix}-most-bodies`, d.most_bodies, (s) => superlativesRow(
    { system_name: s.system_name }, `${s.body_count} bodies`
  ));
  renderSuperlativeCategory(`${prefix}-most-diverse`, d.most_diverse, (s) => superlativesRow(
    { system_name: s.system_name },
    `${s.distinct_types} distinct body types (${s.body_count} bodies)`
  ));
  renderSuperlativeCategory(`${prefix}-most-valuable`, d.most_valuable, (s) => superlativesRow(
    { system_name: s.system_name },
    `${s.high_value_count} high-value world${s.high_value_count === 1 ? "" : "s"} — ${(s.kinds || []).join(", ")}`
  ));
  renderSuperlativeCategory(`${prefix}-most-stars`, d.most_stars, (s) => superlativesRow(
    { system_name: s.system_name }, `${s.star_count} stars`
  ));
  renderSuperlativeCategory(`${prefix}-widest-orbit-span`, d.widest_orbit_span, (s) => superlativesRow(
    { system_name: s.system_name }, `${fmt(s.span_ls, 1)} Ls end-to-end (${s.body_count} bodies)`
  ));
  renderSuperlativeCategory(`${prefix}-most-compact-system`, d.most_compact_system, (s) => superlativesRow(
    { system_name: s.system_name }, `${fmt(s.outermost_ls, 2)} Ls outermost (${s.body_count} bodies)`
  ));
  renderSuperlativeCategory(`${prefix}-greatest-temperature-range`, d.greatest_temperature_range, (s) => superlativesRow(
    { system_name: s.system_name },
    `${Math.round(s.range_k).toLocaleString()} K spread (${Math.round(s.coldest_k).toLocaleString()}–${Math.round(s.hottest_k).toLocaleString()} K)`
  ));
  wireSystemClicks();
}

async function refreshRaxxla() {
  state.systems = null;
  namingState.names = null;
  setRaxxlaMode(raxxlaState.mode);
}

// --- catalogued POI table ---
// A real table with click-to-sort headings. The author on the old flat list: "drop-down
// selector filtering is not doing it for me… this is a giant list of unorganized
// chaos". Sorting reuses sortRows/SORT_KEYS, so unknowns (3,520 unrated POIs,
// 548 unplaceable) land last in both directions rather than leading the list.
const poiState = { data: null, xeno: null, mode: "sites", sort: "rating", wired: false };
const POI_COLS = [
  { key: "system",   label: "System" },
  { key: "kind",     label: "Type" },
  { key: "rating",   label: "Rating" },
  { key: "what",     label: "Description" },
  { key: "distance", label: "Distance" },
];

async function loadPoi() {
  let d = poiState.data;
  if (!d) {
    try { d = poiState.data = await api("/api/poi"); }
    catch { $("#poi-table").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load the catalogue.</p>`; return; }
  }
  if (!$("#poi-kind").children.length) {
    renderPillGroup("#poi-kind",
      [{ value: "all", label: "All types" }, ...(d.kinds || []).map((k) => ({ value: k, label: k }))],
      "all");
  }
  if (!$("#poi-visited").children.length) {
    renderPillGroup("#poi-visited",
      [{ value: "all", label: "All" }, { value: "no", label: "Not visited" }, { value: "yes", label: "Visited" }],
      "all");
  }
  const q = ($("#poi-search").value || "").trim().toLowerCase();
  const kind = pillGroupValue("#poi-kind");
  const vis = pillGroupValue("#poi-visited");
  const ratedOnly = $("#poi-rated").checked;

  let rows = d.pois || [];
  if (kind !== "all") rows = rows.filter((r) => r.kind_label === kind);
  if (vis !== "all") rows = rows.filter((r) => (vis === "yes" ? r.visited : !r.visited));
  if (ratedOnly) rows = rows.filter((r) => r.stars);
  if (q) rows = rows.filter((r) =>
    (r.system || "").toLowerCase().includes(q) ||
    (r.label || "").toLowerCase().includes(q) ||
    (r.detail || "").toLowerCase().includes(q) ||
    (r.body || "").toLowerCase().includes(q));
  rows = sortRows(rows, poiState.sort);

  $("#poi-count").textContent =
    `${rows.length.toLocaleString()} of ${d.total.toLocaleString()} POIs · ` +
    `${d.systems.toLocaleString()} systems · ${d.rated} rated · ${d.visited} visited` +
    (d.unplaced ? ` · ${d.unplaced} unplaceable` : "");

  const head = POI_COLS.map((c) =>
    `<th data-poisort="${esc(c.key)}" class="${poiState.sort === c.key ? "on" : ""}">${esc(c.label)}${
      poiState.sort === c.key ? " ▾" : ""}</th>`).join("");

  $("#poi-table").innerHTML = rows.length ? `<table class="poi-table"><thead><tr>${head}</tr></thead><tbody>` +
    rows.slice(0, 600).map((r) => {
      const dv = rowDistance(r);
      const dist = dv != null
        ? `${r.pos_approx ? "≈" : ""}${Math.round(dv).toLocaleString()} ly`
        : `<span class="muted">unplaced</span>`;
      const rating = r.stars
        ? `<span class="ps ps-star" title="${esc(r.votes || 0)} votes">★ ${r.stars.toFixed(1)}</span>` +
          (r.rare ? ` <span class="ps ps-rare">rare</span>` : "")
        : `<span class="muted">—</span>`;
      const what = r.detail || r.label || "";
      return `<tr class="${r.visited ? "poi-visited" : ""}">
        <td><span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>${
          r.visited ? ' <span class="syschip sc-you">visited</span>' : ""}</td>
        <td class="poi-kind">${esc(r.kind_label)}</td>
        <td class="poi-rating">${rating}</td>
        <td class="poi-what"><strong>${r.url
          ? `<a class="poi-outlink" href="${esc(r.url)}" target="_blank" rel="noopener" title="Open the GEC article">${esc(r.label || "")} ↗</a>`
          : (esc(r.label) || "")}</strong>${
          r.detail ? `<span class="muted"> — ${esc(r.detail)}</span>` : ""}${
          r.body ? `<span class="muted poi-body"> · ${esc(r.body)}</span>` : ""}</td>
        <td class="poi-dist">${dist}</td>
      </tr>`;
    }).join("") + `</tbody></table>` +
    (rows.length > 600 ? `<p class="muted" style="padding:0.5rem">Showing the first 600 — narrow it with search or a filter.</p>` : "")
    : `<p class="muted" style="padding:0.6rem">Nothing matches this filter.</p>`;

  $$("#poi-table th[data-poisort]").forEach((th) =>
    th.addEventListener("click", () => { poiState.sort = th.dataset.poisort; loadPoi(); }));
  wireSystemClicks();
}

function activatePoiTab() {
  if (!poiState.wired) {
    poiState.wired = true;
    $("#poi-search").addEventListener("input", debounce(() => loadPoi()));
    $("#poi-rated").addEventListener("input", () => loadPoi());
    wirePillGroup("#poi-kind", () => loadPoi());
    wirePillGroup("#poi-visited", () => loadPoi());
    $$("#poi-modes .nhmode").forEach((b) => b.addEventListener("click", () => setPoiMode(b.dataset.poimode)));
    renderPillGroup("#xeno-sort", XENO_SORT_OPTS, "distance");
    renderPillGroup("#xeno-kind", NONHUMAN_KIND_OPTS, "all");
    wirePillGroup("#xeno-sort", () => loadCanonnXeno());
    wirePillGroup("#xeno-kind", () => loadCanonnXeno());
    // Anyone who last looked at Known sites on the Non-human tab lands on it here.
    if (store.get("nh_mode") === "known") { poiState.mode = "known"; store.set("nh_mode", "mine"); }
  }
  setPoiMode(poiState.mode);
}

// Every site (one row per POI, GEC + Canonn) vs Non-human by system (the
// Canonn Guardian/Thargoid catalogue, one row per system, visited or not).
function setPoiMode(mode) {
  if (!$(`#poi-modes .nhmode[data-poimode="${mode}"]`)) mode = "sites";
  poiState.mode = mode;
  $$("#poi-modes .nhmode").forEach((b) => b.classList.toggle("on", b.dataset.poimode === mode));
  $$(".poi-pane").forEach((p) => p.classList.toggle("hidden", p.dataset.poimode !== mode));
  if (mode === "known") loadCanonnXeno(); else loadPoi();
}

// --- stellar glossary ---
// The reference half is hand-authored in stellar.py; everything with a number
// on it is the commander's own census, including the per-region breakdown.
// The tier ladder is the "collection" spine: six tiers, common to legendary,
// and a class you've never scanned reads as an empty slot rather than a zero.
const stellarState = { data: null, family: "main", filter: "all", region: null };

const STELLAR_TIER_ROMAN = ["", "I", "II", "III", "IV", "V", "VI"];

// A region with one class in it read "1 classes". Thousands separators too,
// since a region row can carry four figures of stars.
function plural(n, one, many = null) {
  return `${n.toLocaleString()} ${n === 1 ? one : many || one + "s"}`;
}

const STELLAR_FILTER_OPTS = [
  { value: "all", label: "Everything" },
  { value: "have", label: "You've found these" },
  { value: "missing", label: "Still to find" },
];

function stellarTierBadge(tier, label) {
  return `<span class="st-tier t${esc(tier)}" title="${esc(label)}">Tier ${esc(STELLAR_TIER_ROMAN[tier])} · ${esc(label)}</span>`;
}

// A star's own colour, straight off the reference entry — a black hole's swatch
// is deliberately near-black with a ring, because "no light at all" is the fact.
function stellarSwatch(e) {
  return `<span class="st-swatch" style="--sc:${esc(e.colour)}" title="${esc(e.label)}"></span>`;
}

function stellarLabelChips(you) {
  if (!you.labels || !you.labels.length) return "";
  const chips = you.labels
    .map((l) => `<span class="st-label-chip">${esc(l.label)}<span class="st-n">${esc(l.count)}</span></span>`)
    .join("");
  const more =
    you.label_variants > you.labels.length
      ? `<span class="muted st-more">+${you.label_variants - you.labels.length} more variants</span>`
      : "";
  return `<div class="st-block">
      <span class="st-block-label">Labels you've scanned</span>
      <div class="st-chips">${chips}${more}</div>
    </div>`;
}

function stellarRecordRow(k, rec, unit) {
  if (!rec) return "";
  const v =
    unit === "K" ? `${Math.round(rec.temperature).toLocaleString()} K`
    : unit === "M" ? `${fmt(rec.mass, 2)} M☉`
    : `${fmt(rec.radius_sol, rec.radius_sol < 1 ? 4 : 1)} R☉`;
  return `<div class="st-rec">
      <span class="st-rec-k">${esc(k)}</span>
      <span class="st-rec-v">${esc(v)}</span>
      <span class="st-rec-body">${rec.label ? `<span class="st-mini">${esc(rec.label)}</span>` : ""}${esc(rec.name)}</span>
      <span class="sys st-rec-sys" data-system="${esc(rec.system)}">${esc(rec.system)}</span>
    </div>`;
}

function stellarYoursHtml(e) {
  const you = e.you;
  if (!you.found) {
    // Deliberately does NOT restate the frequency. It's already a vital in the
    // table two rows up, and the strings don't all read as ratios — appending
    // "systems" to it produced "essentially never systems, per community census".
    return `<div class="st-yours empty"><span class="muted">Not in your logs yet.</span></div>`;
  }
  const regions = you.regions
    .map(
      (r) =>
        `<span class="st-region-chip">${esc(r.region)}<span class="st-n">${esc(r.count)}</span></span>`
    )
    .join("");
  const companions = you.companions
    .map((c) => `<span class="st-comp-chip">${esc(c.name)}<span class="st-n">${esc(c.count)}</span></span>`)
    .join("");
  return `<div class="st-yours">
      <div class="st-stats">
        <span class="st-stat"><strong>${esc(you.count)}</strong> scanned</span>
        <span class="st-stat"><strong>${esc(you.systems)}</strong> systems</span>
        <span class="st-stat"><strong>${esc(fmt(you.share, 1))}%</strong> of your stars</span>
        ${you.first_discovered ? `<span class="st-stat good"><strong>${esc(you.first_discovered)}</strong> first-discovered</span>` : ""}
      </div>
      ${stellarLabelChips(you)}
      ${
        regions
          ? `<div class="st-block"><span class="st-block-label">Regions you've found it in</span><div class="st-chips">${regions}</div></div>`
          : ""
      }
      ${
        companions
          ? `<div class="st-block"><span class="st-block-label">What was in those systems</span><div class="st-chips">${companions}</div></div>`
          : ""
      }
      <div class="st-block">
        <span class="st-block-label">Your record-holders</span>
        ${stellarRecordRow("Hottest", you.hottest, "K")}
        ${stellarRecordRow("Heaviest", you.heaviest, "M")}
        ${stellarRecordRow("Largest", you.largest, "R")}
      </div>
    </div>`;
}

function stellarEntryHtml(e) {
  const you = e.you;
  return `<div class="st-card tier-${esc(e.tier)}${you.found ? " has" : ""}">
      <div class="st-head">
        ${stellarSwatch(e)}
        <span class="st-code">${esc(e.code)}</span>
        <strong class="st-name">${esc(e.name)}</strong>
        ${stellarTierBadge(e.tier, e.tier_label)}
        ${
          you.found
            ? `<span class="tag good">✓ ${esc(you.count)} scanned</span>`
            : `<span class="tag">not found yet</span>`
        }
        ${e.scoopable ? `<span class="tag st-scoop" title="Fuel-scoopable — the KGBFOAM classes">⛽ scoopable</span>` : ""}
      </div>
      <div class="st-vitals">
        <div class="st-vital"><span class="st-vk">Temperature</span><span class="st-vv">${esc(e.temp)}</span></div>
        <div class="st-vital"><span class="st-vk">Mass</span><span class="st-vv">${esc(e.mass)}</span></div>
        <div class="st-vital"><span class="st-vk">Radius</span><span class="st-vv">${esc(e.radius)}</span></div>
        <div class="st-vital"><span class="st-vk">Colour</span><span class="st-vv">${esc(e.label)}</span></div>
        <div class="st-vital"><span class="st-vk">Frequency</span><span class="st-vv" title="Order-of-magnitude community estimate, not measured here">${esc(e.frequency)}</span></div>
      </div>
      <p class="st-blurb">${mdInline(e.blurb)}</p>
      <div class="st-company"><span class="st-block-label">Seen with</span>${mdInline(e.company)}</div>
      ${e.notes ? `<div class="st-note">${mdInline(e.notes)}</div>` : ""}
      ${stellarYoursHtml(e)}
    </div>`;
}

function stellarPrimerHtml() {
  return `
    <div class="st-primer">
      <div class="st-primer-demo">
        <span data-part="type">TTS</span><span data-part="sub">5</span><span data-part="lum">&nbsp;Va</span>
      </div>
      <div class="st-demo-legend">
        <span data-part="type">class</span>
        <span data-part="sub">subclass</span>
        <span data-part="lum">luminosity</span>
      </div>
      <p>The game prints one string; the journal stores it as three fields, and all three mean something different.</p>
      <div class="st-primer-rows">
        <div class="st-primer-row" data-part="type">
          <span class="st-pk">Class</span>
          <span class="st-pv"><strong>What it is.</strong> The family — a main-sequence dwarf (O B A F G K M), a failed star (L T Y), one still forming (TTS, AeBe), one dying loudly (W, carbon, S), or one already dead (D*, N, H).</span>
        </div>
        <div class="st-primer-row" data-part="sub">
          <span class="st-pk">Subclass</span>
          <span class="st-pv"><strong>How hot, within that family — 0 is hottest, 9 is coolest.</strong> M0 is a ~3,800 K red dwarf; M9 is a ~2,400 K ember. Backwards on purpose: it's the historical Harvard sequence, ordered by hydrogen-line strength before anyone realised it was a temperature ladder. So <em>AeBe3</em> is much hotter than <em>AeBe8</em>.</span>
        </div>
        <div class="st-primer-row" data-part="lum">
          <span class="st-pk">Luminosity</span>
          <span class="st-pv"><strong>How big.</strong> Roman numerals, I (supergiant) down to VII (degenerate). This is the axis that separates a red dwarf from a red giant — <em>M3 Va</em> and <em>M3 III</em> are the same colour and temperature and differ ten-thousand-fold in output. A <em>z</em> suffix (<em>B0 Vz</em>) means zero-age: just arrived on the main sequence.</span>
        </div>
      </div>
      <div class="st-worked">
        <span class="st-block-label">Worked examples</span>
        <div class="st-worked-row"><code>TTS5 Va</code><span>T Tauri protostar, mid-range temperature for the class, sitting high on the main-sequence strip it's heading for. Still contracting — not fusing yet. Expect a nebula.</span></div>
        <div class="st-worked-row"><code>AeBe8 VI</code><span>Herbig Ae/Be protostar, cool end of the class, <em>below</em> the main sequence (VI) because it hasn't finished falling onto it. A future A or B star, mid-assembly.</span></div>
        <div class="st-worked-row"><code>AeBe3 VI</code><span>Same object type, five subclasses hotter — the heavier end, headed for class B. That VI on a protostar is the giveaway it's still on the way in.</span></div>
        <div class="st-worked-row"><code>B0 Vz</code><span>Class B at its hottest step (~30,000 K), zero-age main sequence. About as young and hot as an ordinary star gets. Scoopable, and it will fill the tank fast.</span></div>
        <div class="st-worked-row"><code>M3 Va</code><span>Red dwarf, hot end of M (~3,500 K), upper main sequence. The commonest kind of star in the galaxy — the <em>Va</em> is what tells you it's a dwarf and not a giant.</span></div>
      </div>
      <p class="muted">One more axis the label doesn't carry: <strong>fuel</strong>. Only <strong>K G B F O A M</strong> are scoopable. Brown dwarfs, protostars, carbon stars and every remnant will leave you dry.</p>
    </div>`;
}

function renderStellarTiers(d) {
  const s = d.summary;
  $("#stellar-progress").textContent =
    `${s.classes_found}/${s.classes_total} classes · ${s.total_stars.toLocaleString()} stars scanned · ${s.label_variants} distinct labels`;
  $("#stellar-tiers").innerHTML = d.tiers
    .map((t) => {
      const pct = t.total ? Math.round((t.found / t.total) * 100) : 0;
      const missing = t.codes.filter((c) => !t.found_codes.includes(c));
      return `<div class="st-tier-card t${esc(t.tier)}${t.found ? " has" : ""}">
          <div class="st-tier-head">
            ${stellarTierBadge(t.tier, t.label)}
            <span class="st-tier-score">${esc(t.found)}/${esc(t.total)}</span>
          </div>
          <div class="st-bar"><div class="st-bar-fill" style="width:${esc(pct)}%"></div></div>
          <p class="st-tier-blurb">${esc(t.blurb)}</p>
          <div class="st-tier-codes">
            ${t.found_codes.map((c) => `<span class="st-code-chip got">${esc(c)}</span>`).join("")}
            ${missing.map((c) => `<span class="st-code-chip">${esc(c)}</span>`).join("")}
          </div>
          <span class="muted st-tier-stars">${t.stars.toLocaleString()} scanned</span>
        </div>`;
    })
    .join("");
}

function renderStellarRegions(d) {
  const rows = d.regions;
  $("#stellar-region-count").textContent = plural(rows.length, "region");
  if (!rows.length) {
    $("#stellar-regions").innerHTML = `<p class="muted">No scanned stars placed in a region yet.</p>`;
    return;
  }
  $("#stellar-regions").innerHTML = rows
    .map((r) => {
      const bars = [1, 2, 3, 4, 5, 6]
        .map((t) => {
          const n = r.by_tier[String(t)] || 0;
          if (!n) return "";
          const pct = (n / r.stars) * 100;
          return `<span class="st-rt t${esc(t)}" style="width:${esc(pct)}%" title="Tier ${esc(STELLAR_TIER_ROMAN[t])}: ${esc(n)} star${n === 1 ? "" : "s"}"></span>`;
        })
        .join("");
      const top = r.top
        .map(
          (c) =>
            `<span class="st-code-chip got t${esc(c.tier)}" title="${esc(c.name)}">${esc(c.code)}<span class="st-n">${esc(c.count)}</span></span>`
        )
        .join("");
      return `<div class="st-region-row">
          <div class="st-region-head">
            <strong>${esc(r.region)}</strong>
            ${r.rarest ? stellarTierBadge(r.rarest.tier, r.rarest.tier_label) : ""}
            <span class="muted">${esc(plural(r.classes, "class", "classes"))} · ${esc(plural(r.stars, "star"))} · ${esc(plural(r.systems, "system"))}</span>
          </div>
          ${r.rarest ? `<div class="st-region-best">Rarest here: <strong>${esc(r.rarest.name)}</strong> <span class="muted">(${esc(r.rarest.count)})</span></div>` : ""}
          <div class="st-region-bar">${bars}</div>
          <div class="st-chips">${top}</div>
        </div>`;
    })
    .join("");
}

function renderStellarLuminosity(d) {
  $("#stellar-luminosity").innerHTML = d.luminosity
    .map(
      (l) => `<div class="st-lum-row">
        <span class="st-lum-code">${esc(l.code)}</span>
        <span class="st-lum-name">${esc(l.name)}</span>
        <span class="st-lum-mean">${mdInline(l.meaning)}</span>
        <span class="st-lum-size muted">${esc(l.size)}</span>
      </div>`
    )
    .join("");
}

function renderStellar() {
  const d = stellarState.data;
  if (!d) return;
  const fam = stellarState.family;

  $("#stellar-primer-body").innerHTML = stellarPrimerHtml();
  renderStellarTiers(d);
  renderStellarRegions(d);
  renderStellarLuminosity(d);

  $("#stellar-modes").innerHTML = d.families
    .map(
      (f) =>
        `<button class="nhmode${f.key === fam ? " on" : ""}" data-stfam="${esc(f.key)}" role="tab" type="button">${esc(f.icon)} ${esc(f.label)}</button>`
    )
    .join("");
  $$("#stellar-modes .nhmode").forEach((b) =>
    b.addEventListener("click", () => {
      stellarState.family = b.dataset.stfam;
      renderStellar();
    })
  );

  const meta = d.families.find((f) => f.key === fam);
  $("#stellar-family-blurb").innerHTML = meta ? mdInline(meta.blurb) : "";

  const all = d.entries.filter((e) => e.family === fam);
  let shown = all;
  if (stellarState.filter === "have") shown = all.filter((e) => e.you.found);
  else if (stellarState.filter === "missing") shown = all.filter((e) => !e.you.found);

  const found = all.filter((e) => e.you.found).length;
  $("#stellar-count").textContent = `${shown.length} shown · ${found}/${all.length} found in your log`;
  $("#stellar-list").innerHTML =
    shown.map(stellarEntryHtml).join("") ||
    `<p class="muted">Nothing matches that filter.</p>`;
  wireSystemClicks();
}

async function loadStellar() {
  if (!stellarState.data) {
    stellarState.data = await api("/api/stellar");
    const sel = $("#stellar-filter");
    if (sel && !sel._wired) {
      renderPillGroup("#stellar-filter", STELLAR_FILTER_OPTS, "all");
      wirePillGroup("#stellar-filter", (v) => {
        stellarState.filter = v;
        renderStellar();
      });
      sel._wired = true;
    }
  }
  renderStellar();
}

// --- canon codex ---
// A curated, in-fiction reference (Guardian / Thargoid / Stellar / Gathering)
// where every entry is cross-referenced against YOUR footprint — the difference
// between a wiki and a hunting tool is "you have 6 of these, here's the nearest".
// subtab: entry id -> active subtab key, for tabbed cards (ELW / Water World /
// Ammonia World). Persists across re-renders within a session but not saved —
// same lifetime as `category`/`filter` below.
const canonState = { data: null, category: "guardian", filter: "all", subtab: {} };

const RARITY_CLASS = {
  common: "cr-common",
  uncommon: "cr-uncommon",
  rare: "cr-rare",
  "very-rare": "cr-veryrare",
  unique: "cr-unique",
};

// Codex prose is hand-authored in canon.py and uses **bold** for the terms worth
// landing on and *italics* for emphasis. Bold runs first so its inner asterisks
// are consumed before the italic pass sees them. Safe to inline: the source is
// ours, not user input.
// The italic opener must not follow a word character, so the literal asterisk in
// "Sagittarius A*" / "Sgr A*" can never open (or pair with another) and swallow
// the prose between two mentions.
function mdInline(s) {
  return esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^\w*])\*(?!\s)([^*]+?)(?<!\s)\*/g, "$1<em>$2</em>");
}

function _canonYouChip(you) {
  // has === null means the entry is pure reference (no match spec) — don't
  // claim "not found" for something that was never searchable.
  return you.has === null
    ? `<span class="tag muted-tag">reference</span>`
    : you.count > 0
    ? `<span class="tag good">✓ ${esc(you.count)} in your log</span>`
    : `<span class="tag">not found yet</span>`;
}

function _canonFactsHtml(facts) {
  return (facts || [])
    .map(
      ([k, v]) =>
        `<div class="cf-row"><span class="cf-k">${esc(k)}</span><span class="cf-v">${mdInline(v)}</span></div>`
    )
    .join("");
}

// Every match, not the first six. "+8 more" used to be dead text and the
// eight systems never left the server, so the question the entry begs —
// *which* ones? — had no answer anywhere in the app. The overflow renders
// hidden and the chip toggles it; a copy button takes the whole list, since
// these names exist to be pasted into the in-game galaxy map search.
function _canonYoursHtml(you) {
  const all = (you.systems && you.systems.length) ? you.systems : (you.nearest || []);
  if (!all.length) return "";
  const chip = (h) =>
    `<span class="cy-sys sys" data-system="${esc(h.name)}">${esc(h.name)}<em>${
      esc(h.dist != null ? fmt(h.dist, 0) + " LY" : "?")
    }</em></span>`;
  const shown = all.slice(0, 6), rest = all.slice(6);
  return `<div class="canon-yours">
         <span class="cy-label">Yours</span>
         ${shown.map(chip).join("")}
         ${rest.length ? `<span class="cy-rest hidden">${rest.map(chip).join("")}</span>
           <button type="button" class="cy-more">+${rest.length} more</button>` : ""}
         ${all.length > 1 ? `<button type="button" class="cy-copy" data-copy-list="${esc(all.map((h) => h.name).join("\n"))}" title="Copy all ${all.length} system names">⧉ copy all</button>` : ""}
       </div>`;
}

function canonEntryHtml(e) {
  if (e.subtabs && e.subtabs.length) return canonTabbedEntryHtml(e);

  const you = e.you || { count: 0, has: null };
  const rarity = `<span class="tag ${esc(RARITY_CLASS[e.rarity] || "muted-tag")}">${esc(e.rarity)}</span>`;
  const tags = (e.tags || []).map((t) => `<span class="canon-tag">${esc(t)}</span>`).join("");
  const facts = _canonFactsHtml(e.facts);

  // Fixed sites (the gathering ones) carry a real system/body/lat-long.
  const loc = e.system
    ? `<div class="canon-loc">
         <span class="cl-label">Location</span>
         <span class="sys" data-system="${esc(e.system)}">${esc(e.system)}</span>
         ${e.body ? `<span class="cl-body">${esc(e.body)}</span>` : ""}
         ${e.coords_note ? `<span class="cl-coords">${esc(e.coords_note)}</span>` : ""}
       </div>`
    : "";

  const links = (e.links || [])
    .map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`)
    .join(" · ");

  return `
    <div class="canon-card${you.count > 0 ? " has" : ""}">
      <div class="canon-head">
        <h3>${esc(e.name)}</h3>
        ${rarity}${_canonYouChip(you)}
      </div>
      <div class="canon-sub">${mdInline(e.subtitle)}</div>
      ${tags ? `<div class="canon-tags">${tags}</div>` : ""}
      <p class="canon-lore">${mdInline(e.lore)}</p>
      ${loc}
      <div class="canon-find"><span class="cfind-label">How you get one</span>${mdInline(e.find)}</div>
      ${facts ? `<div class="canon-facts">${facts}</div>` : ""}
      ${_canonYoursHtml(you)}
      ${links ? `<div class="canon-links muted">${links}</div>` : ""}
    </div>`;
}

// A tabbed card (ELW / Water World / Ammonia World): one shared
// name/subtitle/lore/find, several independently-matched subtabs (Any /
// Terraformable / Multiple / Multiple Terraformable). Only the rarity chip,
// facts table, and "Yours" list swap when a tab is clicked — name, lore, and
// find stay put since they describe the class as a whole, not one variant.
function canonTabbedEntryHtml(e) {
  const activeKey = canonState.subtab[e.id] || e.subtabs[0].key;
  const active = e.subtabs.find((t) => t.key === activeKey) || e.subtabs[0];
  const you = active.you || { count: 0, has: null };
  const cardYou = e.you || you;   // card-level chip: union across all subtabs
  const rarity = `<span class="tag ${esc(RARITY_CLASS[active.rarity] || "muted-tag")}">${esc(active.rarity)}</span>`;
  const tags = (e.tags || []).map((t) => `<span class="canon-tag">${esc(t)}</span>`).join("");
  const facts = _canonFactsHtml(active.facts);

  const links = (e.links || [])
    .map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(label)}</a>`)
    .join(" · ");

  const tabBar = `<div class="canon-subtabs" role="tablist">
    ${e.subtabs.map((t) =>
      `<button type="button" class="canon-subtab-btn${t.key === activeKey ? " on" : ""}"
               data-entry="${esc(e.id)}" data-subtab="${esc(t.key)}" role="tab"
               aria-selected="${t.key === activeKey}">${esc(t.label)}</button>`
    ).join("")}
  </div>`;

  return `
    <div class="canon-card${cardYou.count > 0 ? " has" : ""}">
      <div class="canon-head">
        <h3>${esc(e.name)}</h3>
        ${rarity}${_canonYouChip(cardYou)}
      </div>
      <div class="canon-sub">${mdInline(e.subtitle)}</div>
      ${tags ? `<div class="canon-tags">${tags}</div>` : ""}
      <p class="canon-lore">${mdInline(e.lore)}</p>
      <div class="canon-find"><span class="cfind-label">How you get one</span>${mdInline(e.find)}</div>
      ${tabBar}
      ${facts ? `<div class="canon-facts">${facts}</div>` : ""}
      ${_canonYoursHtml(you)}
      ${links ? `<div class="canon-links muted">${links}</div>` : ""}
    </div>`;
}

function renderCanon() {
  const d = canonState.data;
  if (!d) return;
  const cat = canonState.category;

  $("#canon-modes").innerHTML = d.categories
    .map(
      (c) =>
        `<button class="nhmode${c.key === cat ? " on" : ""}" data-canon="${esc(c.key)}" role="tab" type="button">${esc(c.icon)} ${esc(c.label)}</button>`
    )
    .join("");
  $$("#canon-modes .nhmode").forEach((b) =>
    b.addEventListener("click", () => {
      canonState.category = b.dataset.canon;
      renderCanon();
    })
  );

  const meta = d.categories.find((c) => c.key === cat);
  $("#canon-blurb").innerHTML = meta ? meta.blurb : "";

  let entries = d.entries[cat] || [];
  if (canonState.filter === "have") entries = entries.filter((e) => e.you.count > 0);
  else if (canonState.filter === "missing") entries = entries.filter((e) => e.you.count === 0);

  // Only categories with hand-authored fixed sites can be routed — a class of
  // thing ("black holes") has no single place to fly to.
  const routable = (d.entries[cat] || []).some((e) => e.system);
  $("#canon-route-controls").classList.toggle("hidden", !routable);
  $("#canon-route").classList.add("hidden");

  const found = (d.entries[cat] || []).filter((e) => e.you.count > 0).length;
  $("#canon-count").textContent = `${entries.length} shown · ${found}/${(d.entries[cat] || []).length} found in your log`;
  $("#canon-list").innerHTML =
    entries.map(canonEntryHtml).join("") ||
    `<p class="muted">Nothing matches that filter.</p>`;
  wireSystemClicks();
}

// Delegated, because the card list is rebuilt on every filter change and
// re-binding per card would leak a handler each time.
$("#canon-list").addEventListener("click", (ev) => {
  const tab = ev.target.closest(".canon-subtab-btn");
  if (tab) {
    canonState.subtab[tab.dataset.entry] = tab.dataset.subtab;
    renderCanon();               // full re-render, same as switching category
    return;
  }
  const more = ev.target.closest(".cy-more");
  if (more) {
    const wrap = more.closest(".canon-yours");
    const rest = wrap && wrap.querySelector(".cy-rest");
    if (!rest) return;
    const open = !rest.classList.contains("hidden");
    rest.classList.toggle("hidden", open);
    more.textContent = open ? `+${rest.children.length} more` : "show fewer";
    wireSystemClicks();          // the revealed chips need their click handlers
    return;
  }
  const copy = ev.target.closest(".cy-copy");
  if (copy) copyToClipboard(copy.dataset.copyList, copy);
});

// Turn the codex's fixed sites into a flyable nearest-neighbour tour. Reuses
// /api/plan-route (source=canon) rather than a parallel planner.
async function planCanonRoute() {
  const box = $("#canon-route");
  const start = "current";
  const range = $("#canon-route-range").value;
  box.classList.remove("hidden");
  box.innerHTML = `<p class="muted">Plotting…</p>`;
  try {
    const r = await api(
      `/api/plan-route?source=canon&category=${encodeURIComponent(canonState.category)}` +
        `&start=${encodeURIComponent(start)}&jump_range=${encodeURIComponent(range)}`
    );
    if (!r.waypoints || !r.waypoints.length) {
      box.innerHTML = `<p class="muted">No routable sites in this category yet.</p>`;
      return;
    }
    const rows = r.waypoints
      .map(
        (w, i) => `
        <div class="cr-row">
          <span class="cr-n">${esc(i + 1)}</span>
          <span class="cr-site">${esc(w.site)}</span>
          <span class="sys cr-sys" data-system="${esc(w.name)}">${esc(w.name)}</span>
          ${w.body ? `<span class="cr-body">${esc(w.body)}</span>` : ""}
          <span class="cr-leg">${esc(fmt(w.leg_ly, 0))} LY</span>
          <span class="cr-cum">${esc(fmt(w.cumulative_ly, 0))} total</span>
        </div>`
      )
      .join("");
    box.innerHTML = `
      <div class="canon-route-box">
        <div class="cr-head">
          <strong>Gathering run</strong>
          <span class="cr-stat">${esc(r.stops)} stops</span>
          <span class="cr-stat">${esc(fmt(r.total_ly, 0))} LY</span>
          <span class="cr-stat">~${esc(r.estimated_jumps)} jumps @ ${esc(r.jump_range)} LY</span>
          ${r.unroutable ? `<span class="cr-stat warn">${esc(r.unroutable)} unplaceable</span>` : ""}
        </div>
        ${rows}
      </div>`;
    wireSystemClicks();  // copy buttons ride the delegated document handler
  } catch (e) {
    box.innerHTML = `<p class="muted">Couldn't plot that run: ${esc(e.message)}</p>`;
  }
}

const CANON_FILTER_OPTS = [
  { value: "all", label: "Everything" },
  { value: "have", label: "You've found these" },
  { value: "missing", label: "Still to find" },
];
async function loadCanon() {
  if (!canonState.data) {
    canonState.data = await api("/api/canon");
    const sel = $("#canon-filter");
    if (sel && !sel._wired) {
      renderPillGroup("#canon-filter", CANON_FILTER_OPTS, "all");
      wirePillGroup("#canon-filter", (v) => {
        canonState.filter = v;
        renderCanon();
      });
      sel._wired = true;
    }
    const btn = $("#canon-route-btn");
    if (btn && !btn._wired) {
      btn.addEventListener("click", planCanonRoute);
      btn._wired = true;
    }
  }
  renderCanon();
}

// --- spiral sweep ---
const sweepState = {
  data: null,
  center: null,
  radius: null,
  tiers: null,        // /api/sweep/tiers for the centre in the box: what's saved
  building: false,    // a Build is stepping outwards; live refresh waits for it
  buildToken: 0,      // bumped per Build, so a newer one stops the older
  sort: "distance",
  centerOptionsLoaded: false,
  centerOptions: null,
  // Shell open/closed, keyed by shell index. Shells default open unless they
  // are huge (SHELL_AUTO_OPEN_MAX);
  // once YOU close one, that choice sticks across re-renders (filter
  // changes, sort changes, the journal watcher's live refresh on every
  // jump) — renderSweep() rebuilds every <details> from scratch each time,
  // so without this a shell you'd closed would pop back open, or (the
  // original bug) one that used to auto-close on completion% would snap
  // shut mid-review like a todo list clearing itself. Absent from this map
  // = no manual choice yet, defaults open.
  shellOpen: {},
  // Bumped by every buildSweep()/refreshSweepLive() call; a response is only
  // applied if it's still the most recent request issued — otherwise a
  // slower request (explicit rebuild vs. live SSE refresh, or two rebuilds
  // fired in quick succession) can overwrite newer results with stale ones.
  reqToken: 0,
};
// Must match SWEEP_TIERS in sweep.py.
const SWEEP_TIERS = [10, 20, 50, 70, 100];
// A shell with more rows than this starts closed. Rows are only drawn once a
// shell is opened, so a crowded 100 LY sweep doesn't draw 10,000 of them.
const SHELL_AUTO_OPEN_MAX = 200;
const SWEEP_SORT_COLS = [
  { key: "distance", label: "Distance" },
  { key: "score", label: "Score" },
  { key: "features", label: "Notable" },
];

// Effort-tier filter value -> the tier it selects (see YOU_TIERS).
const SWEEP_TIER_FILTER = {
  "tier-visited": 1, "tier-honked": 2, "tier-partial": 3, "tier-fss": 4, "tier-mapped": 5,
};

const SWEEP_BADGE_LABEL = {
  unvisited: "untouched",
  visited: "visited",
  honked: "honked",
  partial_fss: "partial",
  fully_fss: "fully FSS",
};

// Last time anyone uploaded this system to EDDN (via Spansh's updated_at).
// For a first-discovery hunter, OLDER is better — nobody's been recently — so
// stale rows glow green and freshly-touched ones are dimmed.
function freshLabel(days, iso) {
  if (days == null) {
    return { txt: "no data", cls: "fresh-unknown", title: "Not in Spansh" };
  }
  const title = "Last updated " + (iso ? iso.slice(0, 10) : "?") + ` — ${days}d ago`;
  let txt, cls;
  if (days < 30) {
    txt = days + "d";
    cls = "fresh-recent"; // someone's been here this month
  } else if (days < 180) {
    txt = Math.round(days / 30) + "mo";
    cls = "fresh-mid";
  } else if (days < 365) {
    txt = Math.round(days / 30) + "mo";
    cls = "fresh-old";
  } else {
    const yr = days / 365;
    txt = (yr < 10 ? yr.toFixed(1) : Math.round(yr)) + "y";
    cls = "fresh-stale"; // untouched for a year+ → prime hunting ground
  }
  return { txt: "⟳ " + txt, cls, title };
}

// Notable-body badges shared by Spiral Sweep and Routes. [label, tooltip, class]
const FEATURE_CHIP = {
  bio:        ["BIO", "Biological signals", "feat-bio"],
  geo:        ["GEO", "Geological signals", "feat-bio"],
  g4:         ["G4", "Brain Tree / Crystalline Shards — guaranteed Grade 4 material (raw materials cap at G4)", "feat-thargoid"],
  harvest:    ["BARK", "Bark Mound / Amphora Plant — fixed Thargoid-associated site; most Bark Mounds are no longer gatherable post-war, still worth tracking as a location", "feat-bio"],
  elw:        ["ELW", "Earth-like world", "feat-elw"],
  water:      ["WW", "Water world", "feat-water"],
  ammonia:    ["AW", "Ammonia world", "feat-ammonia"],
  terraform:  ["TERRA", "Terraformable body", "feat-terra"],
  neutron:    ["NS", "Neutron star", "feat-star"],
  blackhole:  ["BH", "Black hole", "feat-star"],
  whitedwarf: ["WD", "White dwarf", "feat-star"],
  thargoid:   ["TG", "Thargoid presence recorded", "feat-thargoid"],
  guardian:   ["GDN", "Guardian presence recorded", "feat-guardian"],
  phenomena:  ["NSP", "Notable stellar phenomena", "feat-phenomena"],
  mining:     ["MINE", "Body with 15+ DSS-probed planetary mining locations — Rhino/SRV hunting ground", "feat-mining"],
};
function featureChips(features, { skipBio = false } = {}) {
  if (!features || !features.length) return "";
  return features
    .filter((f) => !(skipBio && f === "bio"))
    .map((f) => {
      const [txt, title, cls] = FEATURE_CHIP[f] || [f, f, ""];
      return `<span class="feat ${esc(cls)}" title="${esc(title)}">${esc(txt)}</span>`;
    })
    .join("");
}

// One-time collapsible legend for the notable-body chips. Rendered into every
// `.feat-legend-slot` so Sweep and Routes share the same key without duplication.
const FEATURE_LEGEND_TEXT = {
  bio: "Biology", geo: "Geology", g4: "Brain Tree / Crystalline Shards (Grade 4 mats)",
  harvest: "Bark Mound / Amphora Plant (Thargoid-associated site; mostly non-harvestable post-war)",
  elw: "Earth-like world", water: "Water world", ammonia: "Ammonia world",
  terraform: "Terraformable body", neutron: "Neutron star", blackhole: "Black hole", whitedwarf: "White dwarf",
  thargoid: "Thargoid presence", guardian: "Guardian presence", phenomena: "Notable stellar phenomena",
  mining: "15+ planetary mining locations on a body",
};
function renderFeatureLegend() {
  const items = ["bio", "geo", "g4", "harvest", "elw", "water", "ammonia", "terraform", "neutron", "blackhole", "whitedwarf", "thargoid", "guardian", "phenomena", "mining"]
    .map((f) => {
      const [txt, , cls] = FEATURE_CHIP[f];
      return `<span class="legend-item"><span class="feat ${esc(cls)}">${esc(txt)}</span> ${esc(FEATURE_LEGEND_TEXT[f])}</span>`;
    })
    .join("");
  // Lead with the effort ladder — it's on every row and it's the one chip that
  // encodes an ordered scale rather than a category. Topped by gold (an overlay
  // on top of ANY tier ≥1 — you're the one who found it, whatever tier you've
  // since taken it to).
  const ladder =
    YOU_TIERS.map((t) =>
      `<span class="legend-item">${youStateChip(TIER_SAMPLE[t.tier])} ${esc(t.title.replace(/ ·.*$/, ""))}</span>`
    ).join("") +
    `<span class="legend-item">${youStateChip({ ...TIER_SAMPLE[5], firstDisc: true })} Mapped, and it's your discovery</span>`;
  const html =
    `<details class="feat-legend"><summary>Chip legend</summary>` +
    `<div class="legend-section">Your effort — how much work this system has had</div>` +
    `<div class="legend-grid">${ladder}</div>` +
    `<div class="legend-section">Notable bodies</div>` +
    `<div class="legend-grid">${items}</div></details>`;
  $$(".feat-legend-slot").forEach((slot) => {
    if (!slot.dataset.filled) { slot.innerHTML = html; slot.dataset.filled = "1"; }
  });
}

const STAR_FEATURES = ["neutron", "blackhole", "whitedwarf"];
const NONHUMAN_FEATURES = ["thargoid", "guardian", "phenomena"];

// Does an item's feature list satisfy a "feat-…" filter value? "feat-any" = any
// notable body; "feat-star" = any notable star; else an exact feature token.
function matchesFeatureFilter(features, filterValue) {
  const key = filterValue.slice(5); // strip "feat-"
  const fs = features || [];
  if (key === "any") return fs.length > 0;
  if (key === "star") return fs.some((f) => STAR_FEATURES.includes(f));
  if (key === "nonhuman") return fs.some((f) => NONHUMAN_FEATURES.includes(f));
  return fs.includes(key);
}

// Roll a list of {features:[…]} up into count-badges for a summary line.
// `skip` drops given tags (e.g. ["bio"] in shell headers, where it's near-ubiquitous).
function featureSummary(items, { skip = [] } = {}) {
  const counts = {};
  items.forEach((it) => (it.features || []).forEach((f) => (counts[f] = (counts[f] || 0) + 1)));
  return FEATURE_ORDER.filter((f) => counts[f] && !skip.includes(f))
    .map((f) => {
      const [txt, title, cls] = FEATURE_CHIP[f] || [f, f, ""];
      return `<span class="feat ${esc(cls)}" title="${esc(title)}">${esc(txt)} ${esc(counts[f])}</span>`;
    })
    .join(" ");
}
const FEATURE_ORDER = ["bio", "geo", "g4", "harvest", "elw", "water", "ammonia", "terraform", "neutron", "blackhole", "whitedwarf", "thargoid", "guardian", "phenomena"];

// The system you're physically in right now (from the journal watcher), lowercased.
function currentSysLower() {
  return (state.summary?.current_system || "").toLowerCase();
}

// Tiny localStorage wrapper so UI choices survive a reload. Never throws.
const store = {
  get(key, fallback = null) {
    try { const v = localStorage.getItem("rh_" + key); return v == null ? fallback : v; } catch { return fallback; }
  },
  set(key, value) {
    try { localStorage.setItem("rh_" + key, value); } catch {}
  },
};

// --- watchlist: starred systems to scout, persisted in the browser ---
function getWatchlist() {
  try { return JSON.parse(store.get("watchlist", "[]")) || []; } catch { return []; }
}
function inWatchlist(name) { return getWatchlist().includes(name); }
function toggleWatch(name) {
  const list = getWatchlist();
  const i = list.indexOf(name);
  if (i >= 0) list.splice(i, 1); else list.push(name);
  store.set("watchlist", JSON.stringify(list));
  updateStarButtons();
  updateWatchCount();
  if (activeTab === "raxxla" && raxxlaState.mode === "watchlist") loadWatchlist();
}
function starBtnHtml(name) {
  const safe = esc(name);
  const on = inWatchlist(name);
  return `<button type="button" class="star-btn ${on ? "on" : ""}" data-star="${safe}" title="${on ? "Remove from" : "Add to"} watchlist">${on ? "★" : "☆"}</button>`;
}
function updateStarButtons() {
  $$(".star-btn").forEach((b) => {
    const on = inWatchlist(b.dataset.star);
    b.classList.toggle("on", on);
    b.textContent = on ? "★" : "☆";
    b.title = (on ? "Remove from" : "Add to") + " watchlist";
  });
}
function updateWatchCount() {
  const n = getWatchlist().length;
  const el = $("#watchlist-tab-count");
  if (el) el.textContent = n ? ` (${n})` : "";
}
// One delegated handler covers every star button.
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".star-btn");
  if (!btn) return;
  e.stopPropagation();
  e.preventDefault();
  toggleWatch(btn.dataset.star);
});

async function loadWatchlist() {
  const names = getWatchlist();
  $("#watchlist-count").textContent = names.length ? `${names.length} systems` : "";
  if (!names.length) {
    state._watchlistOrder = [];
    $("#watchlist-body").innerHTML = `<p class="muted" style="padding:0.6rem">No systems starred yet. Click the ☆ next to any system name — in Candidates, the Frontier list, the modal, anywhere — to add it here.</p>`;
    return;
  }
  if (!state.galaxy) { try { state.galaxy = await api("/api/galaxy"); } catch {} }
  const byName = new Map((state.galaxy || []).map((s) => [s.name.toLowerCase(), s]));
  const curSys = byName.get(currentSysLower());
  const dist3 = (a, b) => Math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2);
  const rows = names.map((n) => {
    const g = byName.get(n.toLowerCase());
    const distCur = (g && g.star_pos && curSys && curSys.star_pos) ? dist3(g.star_pos, curSys.star_pos) : null;
    return { name: n, g, distCur };
  });
  // Nearest-first from where you are now — reads as a scout route.
  rows.sort((a, b) => (a.distCur ?? 9e18) - (b.distCur ?? 9e18) || a.name.localeCompare(b.name));
  state._watchlistOrder = rows.map((r) => r.name);
  $("#watchlist-body").innerHTML = rows.map((r) => {
    const g = r.g, meta = [];
    if (g) {
      if (r.distCur != null) meta.push(`${Math.round(r.distCur).toLocaleString()} LY from you`);
      if (g.score) meta.push(`score ${esc(g.score)}`);
      if (g.first_discovery) meta.push(`<span class="tag good">1st disc</span>`);
    } else {
      meta.push(`<span class="muted">not in your visited data — copy &amp; plot manually</span>`);
    }
    return `<div class="row watch-row">
      ${starBtnHtml(r.name)}
      <span class="system" data-system="${esc(r.name)}">${esc(r.name)}</span>
      ${copyBtnHtml(r.name)}
      <span class="detail muted">${meta.join(" · ")}</span>
    </div>`;
  }).join("");
  wireSystemClicks();
}
$("#watchlist-copy").addEventListener("click", (e) => {
  const order = state._watchlistOrder || getWatchlist();
  if (order.length) copyToClipboard(order.join("\n"), e.currentTarget);
});
$("#watchlist-clear").addEventListener("click", () => {
  if (getWatchlist().length && confirm("Clear your entire watchlist?")) {
    store.set("watchlist", "[]");
    updateStarButtons(); updateWatchCount(); loadWatchlist();
  }
});

// Body coverage: how many bodies the FSS honk reports vs how many are actually
// catalogued. A shortfall = discovered bodies with no data — never scanned or
// uploaded, so first-footfall / first-mapped tags are still up for grabs.
function bodyLabel(s) {
  const honk = s.bodies_honk, rec = s.bodies_recorded, missing = s.bodies_no_data;
  if (honk == null && rec == null) return "";
  if (missing && missing > 0) {
    return `<span class="ps high" title="Honk reports ${esc(honk)} bodies, only ${esc(rec)} have data — ${esc(missing)} never scanned/uploaded">⬡ ${esc(rec)}/${esc(honk)} · +${esc(missing)} no data</span>`;
  }
  if (honk != null) {
    return `<span class="ps" title="All ${esc(honk)} bodies catalogued">⬡ ${esc(honk)}</span>`;
  }
  return "";
}

// ============================================================
// Canonical system chips — ONE vocabulary used by every view.
// Feed a normalized model (all fields optional); only present facts emit chips,
// in a fixed order with fixed colours, so the same system reads the same in
// Corridor, Spiral Sweep, Candidates, etc.
// ============================================================
const POI_LABEL = { guardian: "Guardian ruins", thargoid: "Thargoid site", tourist_beacon: "Beacon", listening_post: "Listening post", scenic: "Scenic" };
// Notable-finding categories, bucketed for display so a CJ star and a
// planetary discovery don't interleave by weight alone — grouping reads
// far easier than a flat score-sorted list. Order is the display order;
// unlisted categories (future detectors) fall into "other" rather than
// silently vanishing.
const NOTABLE_GROUP_ORDER = ["systems", "stars", "gas giants", "bodies", "other"];
const NOTABLE_GROUP = {
  // system-wide configurations — need more than one body to see
  // (multi_water_world/multi_ammonia_world were missing here — silently fell
  // through to "other" instead of sitting with multi_elw where they belong)
  multi_elw: "systems", multi_water_world: "systems", multi_ammonia_world: "systems",
  multi_compact: "systems", stellar_nursery: "systems",
  protostar_pair: "systems", green_gas_giant: "systems", ggg_phenomena_hint: "systems",
  close_orbit: "systems", compact_fast_orbit: "systems", world_pair: "systems",
  compact_remnant_world: "systems", exotic_star_notable_world: "systems",
  multi_ring_system: "systems", giant_moon: "systems",
  // stars
  wolf_rayet: "stars", cj_carbon_star: "stars", carbon_star: "stars",
  s_type_star: "stars", herbig_aebe: "stars", ringed_star: "stars",
  rare_white_dwarf: "stars", ringed_compact: "stars",
  // gas giants
  helium_gas_giant: "gas giants", helium_rich_giant: "gas giants",
  helium_hint: "gas giants", he_exceeds_h: "gas giants",
  water_giant: "gas giants", water_giant_life: "gas giants",
  // planets/moons/surface bodies
  world_as_moon: "bodies", ringed_atmospheric_world: "bodies",
  high_g_landable: "bodies", rare_atmosphere: "bodies",
  extreme_temperature: "bodies", extreme_pressure: "bodies",
  fast_orbit: "bodies", wide_ring: "bodies",
  g4_organism: "bodies", harvestable_organism: "bodies",
  landable_ammonia_rich: "bodies", landable_ammonia_oxygen: "bodies",
  landable_metallic_vapour: "bodies",
  landable_water: "bodies", landable_oxygen: "bodies",
  landable_silicate_vapour: "bodies",
  terraformable_metal_rich: "bodies",
};
// Group + order a list of Finding-shaped objects ({category, detail, ...})
// into the fixed NOTABLE_GROUP_ORDER, preserving each finding's original
// relative order within its group (stable sort, not a re-rank by weight).
function groupNotableFindings(findings) {
  const buckets = new Map(NOTABLE_GROUP_ORDER.map((g) => [g, []]));
  (findings || []).forEach((f) => {
    const g = NOTABLE_GROUP[f.category] || "other";
    buckets.get(g).push(f);
  });
  const out = [];
  NOTABLE_GROUP_ORDER.forEach((g) => { if (buckets.get(g).length) out.push([g, buckets.get(g)]); });
  return out;
}
function sc(group, text, title) {
  return `<span class="syschip sc-${esc(group)}"${title ? ` title="${esc(title)}"` : ""}>${esc(text)}</span>`;
}
// Short display names for notable-finding categories, used as the visible
// chip label — the full finding.detail sentence (which can run long, e.g.
// "X orbits Y at 2.8 combined radii — close enough to fill the sky") only
// ever appears in the hover tooltip.
const NOTABLE_LABEL = {
  // systems
  multi_elw: "Multiple ELWs", multi_water_world: "Multiple Water Worlds",
  multi_ammonia_world: "Multiple Ammonia Worlds", multi_compact: "Multiple Compact Remnants",
  stellar_nursery: "Stellar Nursery", protostar_pair: "Protostar Pair",
  green_gas_giant: "Green Gas Giant", ggg_phenomena_hint: "Green Giant Hint",
  close_orbit: "Close Orbit", compact_fast_orbit: "Compact Fast Orbit",
  world_pair: "Binary Worlds",
  compact_remnant_world: "World Around a Dead Star", exotic_star_notable_world: "Notable World, Exotic Star",
  multi_ring_system: "Multiple Ringed Bodies", giant_moon: "Moon Bigger Than Its Planet",
  // stars
  wolf_rayet: "Wolf-Rayet Star", cj_carbon_star: "CJ Carbon Star",
  carbon_star: "Carbon Star", s_type_star: "S-type Star",
  herbig_aebe: "Herbig Ae/Be Star", ringed_star: "Ringed Star",
  rare_white_dwarf: "Rare White Dwarf", ringed_compact: "Ringed Compact Star",
  // gas giants
  helium_gas_giant: "Helium Gas Giant", helium_rich_giant: "Helium-Rich Giant",
  helium_hint: "Helium-Rich Giant", he_exceeds_h: "Helium-Dominant Atmosphere",
  water_giant: "Water Giant", water_giant_life: "Water Giant (Life)",
  // planets/moons/surface bodies
  world_as_moon: "Planet in a Moon Slot", ringed_atmospheric_world: "Ringed Atmospheric World",
  high_g_landable: "High-G Landable", rare_atmosphere: "Rare Atmosphere",
  extreme_temperature: "Extreme Temperature", extreme_pressure: "Extreme Pressure",
  fast_orbit: "Fast Orbit", wide_ring: "Wide Ring System",
  g4_organism: "Grade 4 Bio Farm", harvestable_organism: "Raw Material Farm",
  landable_ammonia_rich: "Ammonia-Rich Landable", landable_ammonia_oxygen: "Ammonia/Oxygen Landable",
  landable_metallic_vapour: "Metallic Vapour Landable", landable_water: "Water Atmosphere Landable",
  landable_oxygen: "Oxygen Atmosphere Landable", landable_silicate_vapour: "Silicate Vapour Landable",
  terraformable_metal_rich: "Terraformable Metal-Rich",
};
function notableCategoryLabel(category) {
  return NOTABLE_LABEL[category] ||
    category.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}
// Your progress — one mutually-exclusive state chip, rendered as a 5-pip effort
// ladder so the amount of work you've put into a system reads at a glance
// (untouched → visited → honked → partial FSS → full FSS → mapped) instead of
// four near-identical cyan chips. Tier also drives the colour ramp.
const YOU_TIERS = [
  { tier: 0, key: "untouched", label: "untouched", title: "You've never been here" },
  { tier: 1, key: "visited",   label: "visited",   title: "Visited — but no scan data" },
  { tier: 2, key: "honked",    label: "honked",    title: "Discovery scan (honk) only" },
  { tier: 3, key: "partial",   label: "partial",   title: "Partial FSS — some bodies resolved" },
  { tier: 4, key: "fss",       label: "FSS",       title: "You've FSS-scanned every body" },
  { tier: 5, key: "mapped",    label: "mapped",    title: "You've fully mapped this system (DSS)" },
];

function youTier(m) {
  if (m.mapped) return 5;
  if (m.fssState === "full") return 4;
  if (m.fssState === "partial") return 3;
  if (m.honked) return 2;
  if (m.visited) return 1;
  return 0;
}

// Minimal models that resolve to each tier — used to render the legend from the
// same code path as the rows, so the key can never drift from reality.
const TIER_SAMPLE = [
  {},
  { visited: true },
  { visited: true, honked: true },
  { visited: true, fssState: "partial" },
  { visited: true, fssState: "full" },
  { visited: true, fssState: "full", mapped: true },
];

// You're credited as the discoverer — either your own journal's arrival-star
// WasDiscovered flag (`firstDisc`, ground truth the moment you jumped in) or
// EDSM's community record agreeing (`communityFirst === "you"`). Either one
// earns the gold pips; a system with no visits at all can't (tier 0 has
// nothing to gild).
function isYourDiscovery(m) {
  return youTier(m) >= 1 && (m.firstDisc || m.communityFirst === "you");
}

function youStateChip(m) {
  const t = YOU_TIERS[youTier(m)];
  const gold = isYourDiscovery(m);
  const pips = (gold ? "★" : "●").repeat(t.tier) + "○".repeat(5 - t.tier);
  // The cache-only caveat matters: "visited" from the star cache carries no
  // journal detail, so we can't claim any effort beyond arrival.
  let title =
    t.tier === 1 && m.cacheOnly
      ? "Visited — from your star cache, no journal detail"
      : `${t.title} · effort ${t.tier}/5`;
  if (gold) title += " · your first discovery — no one else got here first";
  else if (m.community === "uncharted") title += " · no community database has this system yet";
  const cls = gold ? "sc-tier-gold" : `sc-tier-${t.tier}`;
  return `<span class="syschip sc-tier ${esc(cls)}" title="${esc(title)}"><span class="pips">${esc(pips)}</span>${esc(t.label)}</span>`;
}

// Full chip set for a system. `includeYou` prepends the your-progress state
// (views with a dedicated status column pass false and place it themselves).
function systemChips(m, { includeYou = true } = {}) {
  const out = [];
  if (includeYou) out.push(youStateChip(m));
  // System-level discovery credit ("1st disc ★" / "1st: you ★") now lives on
  // the tier chip itself — gold pips instead of a separate chip — see
  // isYourDiscovery/youStateChip. That chip is always rendered (by
  // renderSystemRow directly, or here via includeYou), so nothing is lost;
  // this block only carries what gold pips CAN'T say on their own.
  //
  // The per-body fallback: bodies you were first to scan in a system that
  // isn't credited to you at the system level. Only shown when it ISN'T
  // already implied by gold pips, so a genuinely full discovery doesn't get
  // a redundant "1st ×14" next to its gold "mapped" chip.
  if (m.firstDiscBodies && !isYourDiscovery(m)) out.push(sc("first", `1st ×${m.firstDiscBodies}`,
    `First to scan ${m.firstDiscBodies} ${m.firstDiscBodies === 1 ? "body" : "bodies"} here — a real per-body bonus, ` +
    (m.community === "uncharted"
      ? "though the arrival star had already been sold to Universal Cartographics, so the system itself isn't your discovery. No community database has this system either way."
      : "though the system itself was already known")));
  if (m.haLikely) out.push(sc("warn", "likely", "Name best-guessed from its hand-authored region — very probably right (confirmed for far regions like Col 359); verify in-game before a long trip"));
  // COMMUNITY — is anyone else's record of this system out there? The
  // ordinary "you found it, it's uncharted, your journal has proof" case is
  // now fully conveyed by gold pips + the tier chip's tooltip, so it earns no
  // chip of its own here — that's the decluttering the gold state is FOR.
  // What still needs a chip: an uncharted system you visited but where the
  // credit ISN'T clearly yours (gold didn't fire — the tier chip alone would
  // look like an ordinary known system otherwise), and a name mismatch
  // between your own journal's discovery claim and what EDSM has on file.
  if (m.community === "uncharted") {
    if (!isYourDiscovery(m)) out.push(sc("uncharted", "uncharted", m.nameConfirmed
      ? "No record in any community database — but you've been here, so the name and position are your journal's, not a guess"
      : "No record in any community database — name generated from id64, verify on arrival"));
  } else if (m.communityFirst && m.communityFirst !== "you" && m.firstDisc) {
    out.push(sc("warn", `1st: ${m.communityFirst}`,
      "EDSM credits someone else as first discoverer, but your own journal says YOU were — worth double-checking (stale cache, or a name mismatch)"));
  } else if (m.communityFirst && m.communityFirst !== "you") {
    out.push(sc("known", `1st: ${m.communityFirst}`, "EDSM first-discoverer"));
  } else if (m.community === "known" && !isYourDiscovery(m)) {
    out.push(sc("known", "known", "In the community database"));
  }
  // CLAIM WORKFLOW — for systems the community lacks: does your journal hold
  // an actual body record for this system (honked AND scan data present), or
  // is there nothing yet for your uploader to sync? Being "visited" or even
  // "honked" isn't proof by itself — see sweep._enrich's `captured` comment.
  // Only the actionable case (re-fly) still earns a chip — "captured" is the
  // unsurprising default once you can see the tier chip went gold, so
  // spelling it out every time was just noise.
  if (m.community !== "known" && m.captured === false) {
    out.push(sc("warn", "re-fly", "No body scan data in your journal for this system yet — either never honked, or honked before your journal history began (a pre-log survey leaves no recoverable Scan events either way). Revisit and honk to capture it, then it uploads"));
  }
  // YOUR SCAN PROGRESS — the live one. Sits next to the tier so it can't be
  // confused with the ⬡ community-coverage chip below (they answer different
  // questions and move on different clocks: this one updates as you fly, that
  // one only when Spansh re-dumps).
  // The game says you FSS'd everything, but the journals hold data for fewer
  // bodies than that: the rest was surveyed in a session these journals don't
  // cover. The game will NOT re-emit it (a revisit + honk reports Progress=1.0
  // and zero Scan events), so it can never be recovered locally — it only exists
  // in EDDiscovery's own DB / EDSM, if your uploader was running at the time.
  // `scan` and `map` both count planets/moons only — stars are excluded from
  // both. The honk reveals every star instantly and proximity auto-scans them,
  // so a star is never outstanding work; counting them just invents a gap you
  // can't close (see sweep._scan_progress).
  const preJournal = m.preLog;
  if (preJournal) {
    out.push(sc("warn", `scan ${m.yourBodies}/${m.scannable} ⚠ pre-log`,
      `The game says you've FSS-surveyed 100% of this system, but only ${m.yourBodies} of its ${m.scannable} planets/moons have scan data in the journals this app can read — the rest predates your journal history. A revisit will NOT recover it: honking a system you've already surveyed emits Progress=1.0 and no Scan events at all.`));
  } else if (m.scannable) {
    const done = m.yourBodies >= m.scannable;
    out.push(sc(done ? "ok" : "you", `scan ${m.yourBodies}/${m.scannable}`,
      done
        ? "You've scanned every planet and moon here. (Stars are excluded — the honk reveals them instantly and they auto-scan, so they're never outstanding work.)"
        : `You've scanned ${m.yourBodies} of the ${m.scannable} planets/moons here. Stars are excluded from both sides — the honk reveals them and they auto-scan, so they're never a job.`));
  } else if (m.yourBodies) {
    // Scanned bodies but never honked here — no BodyCount, so no honest total.
    out.push(sc("you", `scan ${m.yourBodies}`,
      `You've scanned ${m.yourBodies} planet${m.yourBodies === 1 ? "" : "s"}/moon${m.yourBodies === 1 ? "" : "s"} here, but you never honked this system — so there's no body count to measure against. Honk it to find out what you're missing.`));
  }
  if (m.bodiesMappable) {
    const allMapped = m.bodiesMapped >= m.bodiesMappable;
    out.push(sc(allMapped ? "ok" : "gap", `map ${m.bodiesMapped}/${m.bodiesMappable}`,
      allMapped
        ? "Every planet here is DSS-mapped. (Stars aren't mappable, so they're excluded — this is why 'map' can read /8 while 'scan' reads /9.)"
        : `You've DSS-mapped ${m.bodiesMapped} of ${m.bodiesMappable} planets — only planets are mappable, so stars are excluded from this count`));
  }
  // COMMUNITY DATA GAPS — what EDSM/Spansh hold, NOT your own scans.
  if (m.missingBodies) out.push(sc("gap", `⬡ ${m.recorded}/${m.honk} · +${m.missingBodies} no data`, `Community coverage: EDSM/Spansh hold only ${m.recorded} of the ${m.honk} bodies the honk found — ${m.missingBodies} are unrecorded by anyone. This is NOT your scan count, and it only changes when Spansh re-dumps.`));
  else if (m.honk) out.push(sc("info", `⬡ ${m.honk}`, "Community coverage: every body here is already catalogued"));
  if (m.bioTotal) out.push(sc(m.bioDone === m.bioTotal ? "ok" : "gap", `bio ${m.bioDone}/${m.bioTotal}`, "Biology analysed / present"));
  // VALUE
  if (m.highValue && m.value) out.push(sc("value", creditsShort(m.value) + " Cr", "High-value bodies"));
  // NOTABLE BODIES (ELW/WW/ammonia/terraform/notable star/Thargoid/Guardian)
  const fc = featureChips(m.features, { skipBio: !!m.bioTotal });
  if (fc) out.push(fc);
  // LANDMARKS — Canonn / GEC catalogue
  (m.poiKinds || []).forEach((k) => out.push(sc("poi", POI_LABEL[k] || k)));
  // NOTABLE (rare finds) + ANOMALY (Raxxla-relevant) — kept as their OWN chips,
  // separate from value and from the breadcrumb score.
  // Count of actual notable finds, not a summed weight. "✦ notable 23" read as
  // a rating; it's really "N things worth a look", each named in the tooltip.
  const notableFinds = m.notableFinds || [];
  if (notableFinds.length) {
    const t = groupNotableFindings(notableFinds)
      .map(([group, finds]) => `[${group}]\n` + finds.map((f) => `  ${f.category.replace(/_/g, " ")}: ${f.detail}`).join("\n"))
      .join("\n");
    const label = notableFinds.length === 1
      ? notableCategoryLabel(notableFinds[0].category)
      : `${notableFinds.length} notable`;
    out.push(`<span class="syschip sc-notable" title="${esc(t)}">✦ ${esc(label)}</span>`);
  }
  // A plain count of distinct anomaly findings, not the weighted score used
  // internally for the Sweep/Candidates ranking — "1 close orbit is 1
  // anomaly," however many other things this system also flags. flags/
  // findings are built 1:1 in system_channels._anomaly's add(), so the flag
  // list's length is exactly that count.
  if ((m.anomalyFlags || []).length) {
    const t = m.anomalyFlags.join("\n");
    out.push(`<span class="syschip sc-anomaly" title="${esc(t)}">◈ anomaly ${m.anomalyFlags.length}</span>`);
  }
  // CONTEXT
  if (m.primaryStar) out.push(sc("info", m.primaryStar));
  if (m.scoopable) out.push(sc("info", "scoopable"));
  if (m.permit) out.push(sc("warn", "permit"));
  if (m.population) out.push(sc("info", `pop ${m.population.toLocaleString()}`));
  if (m.codex) out.push(sc("lore", `codex×${m.codex}`));
  if (m.oldWorlds) out.push(sc("lore", "OLD WORLDS"));
  if (m.anchor) out.push(`<span class="syschip sc-lore" title="${esc(m.anchor.note)}">◎ ${esc(m.anchor.name.replace(/\s*\(.*\)/, ""))} ${Math.round(m.anchor.dist).toLocaleString()}LY</span>`);
  return out.join(" ");
}
// Normalized-model builders per view (each maps that view's row shape in).
// Mass code → what star class you'll find (boxel size tracks primary mass).
const MASS_NOTES = {
  a: "brown dwarfs (Y/T/L)", b: "red dwarfs (M)", c: "K/G dwarfs — Sol-like",
  d: "F/A + neutron stars", e: "B + neutron stars", f: "B giants",
  g: "O stars", h: "black holes / the most massive",
};
function massCodeTitle(mc) {
  return `Mass code ${mc}: ${10 * (1 << "abcdefgh".indexOf(mc))} ly cube · ${MASS_NOTES[mc] || ""}`;
}

// Community status from trustworthy local signals:
//   in the Spansh dump            -> known
//   not in dump, generated name   -> uncharted (nobody has a record)
//   otherwise                     -> unknown (null) — needs an EDSM/Spansh check
// in_dump is null when this install has no id64_names.json: always unknown.
function communityStatus(m) {
  if (m.in_dump) return "known";
  if (m.generated_name && m.in_dump !== null) return "uncharted";
  return null;
}
// Routes' claim lists: is this one the community lacks? Never true when there
// was no index to check against.
function toClaim(m) { return m.in_dump !== null && communityStatus(m) !== "known"; }
// The one chip-model builder every visited-system view maps into: Sweep rows,
// Route waypoints, and the /api/system-index bulk dump (Jump Log, and formerly
// Anomalies/Leftovers) all come off the SAME backend vocabulary now —
// sweep._enrich / routes.get_route / app.py's /api/system-index all call the
// same sweep.py + body_features.py + system_channels.py primitives, so this
// one mapping covers all three instead of three near-duplicate ones. Callers
// with genuinely extra per-view concerns (Sweep's uncharted/captured
// distinction) layer a thin wrapper on top rather than re-deriving the shared
// fields from scratch.
function buildChipModel(rec) {
  if (!rec) return null;
  const st = rec.status;
  return {
    visited: st !== undefined ? st !== "unvisited" : true,
    cacheOnly: rec.cache_only,
    // Prefer the raw honked flag when the source actually carries one
    // (system-index rows do; Sweep/Route rows don't). sweep._status()
    // deliberately folds "visited but never honked" into the "honked"
    // status string ("treat as honked for status-badge purposes" — fine
    // for Sweep's badge, but it erases the exact distinction Jump Log's
    // "Unhonked" filter needs, showing genuinely un-honked systems labeled
    // "honked"). Falls back to the status-derived guess where no raw field
    // exists, so Sweep/Routes' own display is unchanged.
    honked: rec.honked !== undefined ? !!rec.honked : st === "honked",
    mapped: !!rec.fully_mapped,
    bodiesMapped: rec.bodies_mapped || 0, bodiesMappable: rec.bodies_mappable || 0,
    yourBodies: rec.your_bodies || 0, scannable: rec.scannable_bodies || 0,
    preLog: !!rec.pre_log_survey,
    fssState: st === "fully_fss" ? "full" : st === "partial_fss" ? "partial"
      : (rec.fully_fss || (rec.honk_progress || 0) >= 1) ? "full" : rec.honked ? "partial" : null,
    firstDisc: rec.first_discovery, firstDiscBodies: rec.first_disc_bodies || 0,
    haLikely: !!rec.ha_likely,
    community: rec.community || communityStatus(rec),
    communityFirst: rec.community_first || null,
    captured: rec.captured,
    missingBodies: rec.bodies_no_data, honk: rec.bodies_honk, recorded: rec.bodies_recorded,
    bioTotal: rec.bio_total, bioDone: rec.bio_analysed,
    features: rec.features || [], poiKinds: rec.poi_kinds || [],
    notableScore: rec.notable_score || 0, notableFinds: rec.notable_finds || [],
    anomalyScore: rec.anomaly_score || 0, anomalyFlags: rec.anomaly_flags || [],
    primaryStar: rec.primary_star, scoopable: rec.scoopable, permit: rec.permit, population: rec.population,
    codex: rec.codex_count || 0, oldWorlds: rec.hits && rec.hits.includes("old_worlds"),
    // NEVER a per-row anchor chip in the sweep. A sweep is a small sphere far
    // from every anchor, so anchors land in the same distance band for the whole
    // sphere and separate nothing worth acting on: even when a sweep spans
    // several, the spread is ~1 point out of a ~14 score across hundreds of rows
    // — noise on every line to explain a rounding difference. renderSweep states
    // the anchors once in the header. (Candidates keeps its per-row ◎ chip: it
    // ranks across the whole galaxy, where anchors genuinely discriminate.)
    anchor: null,
  };
}
function sweepChipModel(s) {
  return {
    ...buildChipModel(s),
    // Every sweep row but one comes from EDSM, so the community has it by
    // definition. The exception is an uncharted gap you've since flown to: the
    // databases still lack it, but your journal doesn't — and `captured` says
    // the scans are already sitting there for your uploader to sync. Backend
    // requires an actual body record, not just any non-"unvisited" status —
    // see sweep._enrich's `captured` comment for why "honked" alone isn't proof.
    community: s.uncharted ? "uncharted" : "known",
    captured: s.uncharted ? !!s.captured : undefined,
    // The name came out of the journal, not an id64 guess — the "uncharted"
    // chip must not tell him to verify a name the game already gave him.
    nameConfirmed: !!s.uncharted,
  };
}
// Saved Spansh routes carry a `status` string in the same vocabulary as
// Sweep's (unvisited/visited/honked/partial_fss/fully_fss — see
// SWEEP_BADGE_LABEL) and the same journal-derived fields (routes.py mirrors
// sweep._enrich for these), so buildChipModel's mapping applies to a waypoint
// unchanged — same chip set, same code path, identical look in both tabs.
// Anything that needs a live EDSM/Spansh pull (population, permit, scoopable)
// isn't in a route file at all; click through to the system modal for that.
function routeWaypointChipModel(w) {
  return buildChipModel(w);
}
// `status`/`fully_mapped` mirror the sweep/routes vocabulary exactly (see
// app.py:_visited_points) — a star-only system that's fully FSS'd has nothing
// left a probe even *could* do (DSS on a star just kills the probe), so it's
// vacuously fully mapped rather than stuck at "honked" forever.
function corridorChipModel(w) {
  const st = w.status;
  return {
    visited: true, cacheOnly: w.cache_only, honked: w.honked,
    fssState: st === "fully_fss" ? "full" : st === "partial_fss" ? "partial" : null,
    mapped: !!w.fully_mapped,
    community: communityStatus(w), communityFirst: w.community_first || null,
    // Backend now checks for an actual body record, not just the honk flag —
    // see app.py's _visited_points `captured` comment (same fix as sweep's).
    captured: !!w.captured,
    haLikely: !!w.ha_likely,
    firstDisc: w.first_discovery, poiKinds: w.poi_kinds || [],
  };
}
// Cached name->entry index over state.systemIndex, rebuilt only when the
// backing array identity changes (a fresh /api/system-index fetch).
function systemIndexByName() {
  if (!state.systemIndex) return null;
  if (state._systemIndexSrc !== state.systemIndex) {
    state._systemIndexMap = new Map(state.systemIndex.map((g) => [g.name, g]));
    state._systemIndexSrc = state.systemIndex;
  }
  return state._systemIndexMap;
}
async function ensureSystemIndexLoaded() {
  if (!state.systemIndex) {
    try { state.systemIndex = await api("/api/system-index"); } catch { state.systemIndex = []; }
  }
}
function jumpRowHtml(j, count) {
  const rec = systemIndexByName()?.get(j.system);
  const model = buildChipModel(rec);
  const dv = rowDistance(rec || j);
  const dist = dv != null ? `${Math.round(dv).toLocaleString()} ly` : "";
  const unclaimed = rec && rec.unmapped_value ? crShort(rec.unmapped_value) : "";
  return `<tr>
    <td class="muted" style="white-space:nowrap">${esc(tsShort(j.timestamp))}</td>
    <td><span class="system" data-system="${esc(j.system)}">${esc(j.system)}</span>${
      count > 1 ? ` <span class="muted">×${esc(count)}</span>` : ""}</td>
    <td class="num">${esc(dist)}</td>
    <td class="num">${esc(unclaimed)}</td>
    <td class="num">${j.jump_dist ? `${esc(fmt(j.jump_dist, 1))} ly hop`
      : j.event === "CarrierJump" ? `<span class="tag muted-tag" title="Carrier jumps don't log a hop distance">🚚 Carrier Jump</span>` : ""}</td>
    <td>${model ? systemChips(model) : `<span class="muted">—</span>`}</td>
  </tr>`;
}
function systemRecChipModel(rec) {
  return {
    visited: rec.visits > 0 || rec.in_visited_cache, cacheOnly: rec.cache_only,
    honked: rec.honked,
    // Mirror sweep._status: the honk's own Progress==1.0 is the game's
    // per-commander record that you'd already surveyed every body before you
    // arrived. Without it this modal contradicts the sweep row, calling a
    // finished system 'partial' forever (FSSAllBodiesFound can't fire when
    // there's nothing left to find).
    fssState: rec.fully_fss || (rec.honk_progress || 0) >= 1
      ? "full"
      : rec.honked ? "partial" : null,
    mapped: rec.resolution && rec.resolution.fully_mapped,
    firstDisc: rec.first_discovery === true, firstDiscBodies: rec.first_disc_bodies || 0,
    haLikely: !!rec.ha_likely,
    community: communityStatus(rec), communityFirst: rec.community_first || null,
    // 'captured' claims your journal HOLDS scan data your uploader can sync.
    // Honking is not sufficient evidence of that: re-honking a system you
    // surveyed pre-log emits Progress=1.0 and zero Scan events, so there is
    // literally nothing to upload. Require actual body records.
    captured: !!rec.honked && Object.keys(rec.bodies || {}).length > 0,
    bioTotal: rec.bio_total, bioDone: rec.bio_analysed,
    features: [
      ...(rec.earthlike_count ? ["elw"] : []), ...(rec.ammonia_count ? ["ammonia"] : []),
      ...(rec.neutron_count ? ["neutron"] : []), ...(rec.black_hole_count ? ["blackhole"] : []),
    ],
    poiKinds: (rec.canonn_sites || []).map((s) => s.kind).filter((v, i, a) => a.indexOf(v) === i),
    codex: rec.codex ? rec.codex.length : 0,
  };
}

async function activateSweepTab() {
  renderFeatureLegend();
  if (!sweepState.centerOptionsLoaded) {
    // Restore last-used controls before loading centre options.
    const savedRadius = store.get("sweep_radius", "50");
    const savedCenter = store.get("sweep_center");
    renderPillGroup("#sweep-radius", SWEEP_TIERS.map((v) => ({ value: String(v), label: `${v} LY` })),
      SWEEP_TIERS.includes(Number(savedRadius)) ? savedRadius : "50");  // 25 LY is no longer a step
    wirePillGroup("#sweep-radius", renderSweepTiers);
    if (savedCenter && !$("#sweep-center").value) $("#sweep-center").value = savedCenter;
    $("#sweep-filter").value = store.get("sweep_filter", "all");
    sweepState.sort = store.get("sweep_sort", "distance");
    await loadCenterOptions();
    sweepState.centerOptionsLoaded = true;
    loadSweepTiers();
  }
}

async function loadCenterOptions() {
  try {
    sweepState.centerOptions = await api("/api/sweep/center-options");
  } catch {
    sweepState.centerOptions = [];
  }
  // Fold the name once, here, instead of ~3,800 times per keystroke in both
  // autocompletes. toLowerCase() allocates a fresh string every call, so the
  // old shape made every letter you typed churn the whole option list.
  sweepState.centerOptions.forEach((o) => { o._lc = (o.name || "").toLowerCase(); });
  const input = $("#sweep-center");
  if (!input.value) {
    const cur = await currentSystemName();
    if (cur) input.value = cur;
    else if (state.jumps && state.jumps.length) input.value = state.jumps[state.jumps.length - 1].system;
    else input.value = "Sol";
  }
}

// --- centre search box ---
// Both autocompletes show at most 12 rows, so there is no reason to filter the
// remaining thousands of options once that many are in hand. Uses the `_lc`
// name folded once at load time (see loadCenterOptions).
function firstMatches(opts, query, limit = 12) {
  const out = [];
  for (const o of opts) {
    if ((o._lc ?? (o.name || "").toLowerCase()).includes(query)) {
      out.push(o);
      if (out.length >= limit) break;
    }
  }
  return out;
}

function renderCenterSearch(q) {
  const box = $("#sweep-center-results");
  const query = (q || "").trim().toLowerCase();
  const opts = sweepState.centerOptions || [];
  if (!query) {
    box.classList.add("hidden");
    box.innerHTML = "";
    return;
  }
  const matches = firstMatches(opts, query);
  if (!matches.length) {
    box.innerHTML = `<div class="search-empty">No visited or lore system matches — type the full name to sweep it anyway.</div>`;
    box.classList.remove("hidden");
    return;
  }
  box.innerHTML = matches
    .map((o) => {
      const dist = o.dist_from_sol != null ? `${o.dist_from_sol.toFixed(1)} LY` : "";
      const mark = o.visited ? "✓ visited" : o.source === "lore" ? "lore" : "";
      return `<div class="search-result" data-name="${esc(o.name)}">` +
        `<span class="sr-name">${esc(o.name)}</span>` +
        `<span class="sr-meta">${esc([mark, dist].filter(Boolean).join(" · "))}</span></div>`;
    })
    .join("");
  box.classList.remove("hidden");
}

function hideCenterSearch() {
  $("#sweep-center-results")?.classList.add("hidden");
}

// Live in-game location (last Location/FSDJump), from the journal watcher.
async function currentSystemName() {
  if (state.summary?.current_system) return state.summary.current_system;
  try {
    state.summary = await api("/api/summary");
    applySummary(state.summary);
  } catch {}
  return state.summary?.current_system || null;
}

// What is already saved around the centre in the box. Local files only.
async function loadSweepTiers() {
  const center = $("#sweep-center").value.trim();
  let tiers = null;
  if (center) {
    try { tiers = await api(`/api/sweep/tiers?center=${encodeURIComponent(center)}`); } catch {}
  }
  if ($("#sweep-center").value.trim() !== center) return tiers;  // centre changed meanwhile
  sweepState.tiers = tiers;
  renderSweepTiers();
  return tiers;
}

// Mark the saved steps on the radius buttons and say what a Build would add.
function renderSweepTiers() {
  const tiers = sweepState.tiers?.tiers || [];
  const radius = Number(pillGroupValue("#sweep-radius"));
  $$("#sweep-radius .pill").forEach((p) => {
    const t = tiers.find((x) => String(x.radius) === p.dataset.value);
    p.classList.toggle("saved", !!t?.saved);
    p.title = !t ? "" : t.saved
      ? `Saved${t.systems != null ? `: ${t.systems.toLocaleString()} systems` : ""}. This ring fetched ${cacheAgeLabel(t.age_days) || "earlier"}.`
      : t.on_disk ? "Not built yet, but nearby saved sweeps already cover it. Nothing to download."
      : t.estimate ? `Not fetched yet. Roughly ${t.estimate.toLocaleString()} systems, judging by what's closer in.` : "Not fetched yet.";
  });
  const want = tiers.find((x) => x.radius === radius);
  const saved = tiers.filter((x) => x.saved && x.radius < radius).pop();
  let note = "";
  if (want?.saved) note = "Already saved. Build sweep shows it without fetching it again.";
  else if (want) {
    note = saved ? `Build sweep adds ${saved.radius}–${radius} LY to what's saved.` : `Build sweep fetches 0–${radius} LY, centre outwards.`;
    const near = (sweepState.tiers.slices || []).filter((x) => x.hi <= radius && x.nearby);
    if (near.length) {
      const from = [...new Set(near.map((x) => x.nearby))].join(", ");
      const runs = [];      // 0–10, 10–20, 20–50 reads as 0–50
      near.forEach((x) => {
        const last = runs[runs.length - 1];
        if (last && last.hi === x.lo) last.hi = x.hi;
        else runs.push({ lo: x.lo, hi: x.hi });
      });
      note += want.on_disk ? ` All of it comes from nearby saved sweeps (${from}), so nothing is downloaded.`
        : ` ${runs.map((x) => `${x.lo}–${x.hi}`).join(", ")} LY comes from nearby saved sweeps (${from}).`;
    }
    if (want.estimate) note += ` Expect roughly ${want.estimate.toLocaleString()} systems in all.`;
  }
  $("#sweep-tier-note").textContent = note;
}

function sweepProgress(text, isError = false) {
  const el = $("#sweep-progress");
  el.textContent = text;
  el.classList.toggle("hidden", !text);
  el.classList.toggle("error", isError);
}

async function sweepFetchJson(url) {
  const r = await fetch(url);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `HTTP ${r.status}`);
  return body;
}

// Load a sweep from the server and draw it. `intent` is "&cached_only=1" or
// "&fetch=1". Returns false if a newer request overtook this one.
async function showSweep(center, radius, intent) {
  const reqToken = ++sweepState.reqToken;
  const data = await sweepFetchJson(
    `/api/sweep?center=${encodeURIComponent(center)}&radius=${radius}${intent}`);
  if (reqToken !== sweepState.reqToken) return false;
  if (sweepState.center !== center) sweepState.shellOpen = {};
  sweepState.data = data;
  sweepState.center = center;
  sweepState.radius = radius;
  renderSweep();
  return true;
}

// Explicit Build/Refresh only: this is what reaches the network. Works from the
// centre outwards one slice at a time, skipping what is saved, and draws each
// 10 LY shell as it lands. A failure keeps everything inside it.
async function buildSweep({ force = false } = {}) {
  const center = $("#sweep-center").value.trim();
  const radius = Number(pillGroupValue("#sweep-radius"));
  if (!center) {
    sweepProgress("Pick a centre system first.", true);
    return;
  }
  const token = ++sweepState.buildToken;
  const current = () => token === sweepState.buildToken;
  sweepState.building = true;
  store.set("sweep_center", center);
  store.set("sweep_radius", String(radius));
  sweepProgress(`Building sweep around ${center}…`);
  if (sweepState.center !== center) {   // don't leave another place's sweep under this title
    sweepState.reqToken++;
    sweepState.data = null;
    $("#sweep-summary").innerHTML = "";
    $("#sweep-shells").innerHTML = "";
  }
  try {
    const plan = await sweepFetchJson(`/api/sweep/tiers?center=${encodeURIComponent(center)}`);
    if (!current()) return;
    const todo = plan.slices.filter((s) => s.hi <= radius && (force || !s.saved));
    // Something saved already: show it now, then add to it.
    if (todo.length && !force && todo[0].lo > 0) await showSweep(center, radius, "&cached_only=1");
    for (const [i, s] of todo.entries()) {
      if (!current()) return;
      const copy = !force && s.nearby;
      sweepProgress(copy ? `Reusing ${s.lo}–${s.hi} LY from your ${s.nearby} sweep… (${i + 1} of ${todo.length})`
        : `${force ? "Refreshing" : "Fetching"} ${s.lo}–${s.hi} LY around ${center}… (${i + 1} of ${todo.length})`);
      await sweepFetchJson(`/api/sweep/slice?center=${encodeURIComponent(center)}&lo=${s.lo}&hi=${s.hi}${force ? "&refresh=1" : "&fetch=1"}`);
      if (!current()) return;
      // Copies are quick: draw once after the run of them, not after each.
      if (!force && s.hi % 10 === 0 && !(copy && todo[i + 1]?.nearby)) await showSweep(center, radius, "&cached_only=1");
    }
    if (!current()) return;
    // Everything is saved by now; fetch=1 lets the unrecorded check ask by id64,
    // which can take a while, so the finished sweep is on screen before it starts.
    if (force) await showSweep(center, radius, "&cached_only=1");
    if (!current()) return;
    if (todo.length) sweepProgress("All systems in. Checking for unrecorded ones…");
    await showSweep(center, radius, "&fetch=1");
    if (current()) sweepProgress("");
  } catch (e) {
    if (current()) sweepProgress(e.message, true);
  } finally {
    if (current()) {
      sweepState.building = false;
      loadSweepTiers();
    }
  }
}

const SAVED_SWEEP_SORTS = [
  { key: "distance", label: "Distance" },
  { key: "newest", label: "Newest" },
  { key: "systems", label: "Systems" },
  { key: "name", label: "Name" },
];

// Every sweep on disk. Picking one only fills the controls in; Build shows it.
async function openSavedSweeps() {
  $("#modal-body").innerHTML = `<h2 class="modal-title">Saved sweeps</h2><p class="muted">Reading saved sweeps…</p>`;
  $("#system-modal").classList.remove("hidden");
  let d;
  try { d = await api("/api/sweep/saved"); } catch (e) {
    $("#modal-body").innerHTML = `<h2 class="modal-title">Saved sweeps</h2><p class="muted">Couldn't read them: ${esc(e.message)}</p>`;
    return;
  }
  const by = {
    distance: (a, b) => (a.distance ?? 0) - (b.distance ?? 0),
    newest: (a, b) => a.age_days - b.age_days,
    systems: (a, b) => b.systems - a.systems,
    name: (a, b) => a.name.localeCompare(b.name),
  };
  const draw = (sort) => {
    const rows = [...d.sweeps].sort((a, b) => by[sort](a, b) || by.name(a, b));
    $("#modal-body").innerHTML = `<h2 class="modal-title">Saved sweeps</h2>` + (rows.length ? `
      <p class="muted">Pick one to fill in its centre and radius, then press Build sweep.</p>
      <div id="saved-sweep-sort" class="sort-head">${sortHeaderHtml(SAVED_SWEEP_SORTS, sort)}</div>
      <table class="unrec-table saved-sweeps">
        <thead><tr><th>Centre</th><th class="num">Saved out to</th><th class="num">Systems</th><th class="num">Fetched</th><th class="num">${d.from ? `From ${esc(d.from)}` : "Distance"}</th></tr></thead>
        <tbody>${rows.map((s, i) => `<tr>
          <td><button type="button" class="link-btn" data-i="${i}">${esc(s.name)}</button></td>
          <td class="num">${esc(s.radius)} LY</td>
          <td class="num">${esc(s.systems.toLocaleString())}</td>
          <td class="num">${esc(cacheAgeLabel(s.age_days))}</td>
          <td class="num">${s.distance == null ? "–" : `${esc(s.distance.toLocaleString())} LY`}</td></tr>`).join("")}</tbody>
      </table>` : `<p class="muted">None yet. Every sweep you build is kept and listed here.</p>`);
    wireSortHeader("#saved-sweep-sort", (key) => { store.set("sort_saved_sweeps", key); draw(key); });
    $$("#modal-body .saved-sweeps [data-i]").forEach((b) => b.addEventListener("click", () => {
      const s = rows[Number(b.dataset.i)];
      $("#sweep-center").value = s.name;
      $$("#sweep-radius .pill").forEach((p) => p.classList.toggle("on", p.dataset.value === String(s.radius)));
      $("#system-modal").classList.add("hidden");
      loadSweepTiers();
    }));
  };
  const pref = sortPref("saved_sweeps", "distance");
  draw(by[pref] ? pref : "distance");
}

// Cached EDSM/Spansh data is served at ANY age — nothing expires behind your
// back. Show how old it is and let the commander decide whether to spend an
// API call refreshing it.
function cacheAgeLabel(days) {
  if (days == null) return "";
  if (days < 1) return "today";
  if (days < 2) return "yesterday";
  return `${Math.round(days)} days ago`;
}

// Rings fetched on different days: say which is which. Same age: say nothing.
function tierAges(tiers) {
  const labels = (tiers || []).map((t) => cacheAgeLabel(t.age_days));
  if (new Set(labels).size < 2) return "";
  return ` <span class="muted">(${tiers.map((t, i) => `${esc(t.inner)}–${esc(t.outer)} LY ${esc(labels[i])}`).join(", ")})</span>`;
}

function cacheNote(cache, featuresStale) {
  if (!cache) return "";
  const days = cache.age_days;
  const cls = days >= 1 || featuresStale ? "cache-note stale" : "cache-note";
  const approx = cache.approximate ? " title=\"age estimated from file timestamp\"" : "";
  // Tags pruned by the server's schema migration: BIO is missing on unvisited
  // systems until this sphere is refetched. Say so rather than let chips
  // silently disappear from a sweep the commander already built.
  const stale = featuresStale
    ? ` · <span title="This cached sphere predates the corrected landmark tagging — Spansh-derived BIO chips are suppressed until you refetch. Your own journal tags are unaffected.">BIO from Spansh suppressed (old cache)</span>`
    : "";
  return `<div class="${esc(cls)}"${approx}>` +
    `EDSM/Spansh data fetched <strong>${esc(cacheAgeLabel(days))}</strong>` +
    (cache.approximate ? " (approx)" : "") + stale +
    tierAges(cache.tiers) +
    ` · <button class="link-btn" id="sweep-refresh">Refresh from network</button></div>`;
}

const UNREC_TIER = {
  plotted: ["plotted", "On a route you plotted: real name, star class and exact position from the game."],
  gap: ["proven gap", "A missing number in a boxel with known members. Boxels are numbered from 0 with no gaps, so it must exist. Position known only to the cube, which can be wider than the sweep."],
};

function unrecordedRowHtml(r) {
  const dist = r.exact
    ? `${r.dist_min.toFixed(1)} LY`
    : `${Math.round(r.dist_min)}–${Math.round(r.dist_max)} LY`;
  const [tier, tierTip] = UNREC_TIER[r.tier] || [r.tier, ""];
  const star = r.star_class ? ` <span class="tag">${esc(r.star_class)}</span>` : "";
  const unverified = r.name_verified ? "" :
    ` <span class="tag warn" title="Inside a hand-authored region, where the offline name generator can pick the wrong sector name. Check it in the galaxy map.">name unverified</span>`;
  return `<tr>
    <td>${esc(r.name)} ${copyBtnHtml(r.name)}${unverified}</td>
    <td class="num" title="${r.exact ? "Exact: from the NavRoute StarPos" : "Somewhere in this range: nearest to farthest point of its cube"}">${esc(dist)}</td>
    <td><span class="tag unrec-tier-${esc(r.tier)}" title="${esc(tierTip)}">${esc(tier)}</span>${r.checked && r.checked !== "sphere" ? ` <span class="muted" title="The cube reaches outside the sweep sphere, so ${esc(r.checked.toUpperCase().replace("+", " and "))} were asked for this system's id64 directly. Neither has it under any name.">id64-checked</span>` : ""}</td>
    <td title="${esc(r.holds)}"><strong>${esc(r.mass_code)}</strong>${star} <span class="muted">${esc(r.holds)}</span></td>
    <td class="muted">${esc(r.region || "")}</td>
  </tr>`;
}

function estimatedRowHtml(r) {
  const unverified = r.name_verified ? "" :
    ` <span class="tag warn" title="Inside a hand-authored region, where the offline name generator can pick the wrong sector name.">name unverified</span>`;
  return `<tr>
    <td>${esc(r.name)} ${copyBtnHtml(r.name)}${unverified}</td>
    <td class="num" title="Somewhere in this range: nearest to farthest point of its cube">${esc(Math.round(r.dist_min))}–${esc(Math.round(r.dist_max))} LY</td>
    <td class="num"><strong title="${esc(r.basis)}">${esc(Math.round(r.chance * 100))}%</strong></td>
    <td class="muted unrec-basis">${esc(r.basis)}</td>
    <td title="${esc(r.holds)}"><strong>${esc(r.mass_code)}</strong></td>
    <td><button type="button" class="btn-link unrec-absent" data-id64="${esc(r.id64)}" title="You searched the galaxy map and it isn't there. Scores the estimates.">✗ not there</button></td>
  </tr>`;
}

function estimatedSectionHtml(un, led) {
  const rows = un.estimated || [];
  const e = (led && led.estimated) || {};
  const score = e.settled
    ? `<div class="unrec-rate"><strong>${esc(e.first + e.known)}</strong> of <strong>${esc(e.settled)}</strong> settled estimates were there` +
      ` (the estimates gave them ${esc(Math.round((e.expected || 0) * 100))}% on average). ` +
      `<span class="muted">${esc(e.first)} first discoveries · ${esc(e.known)} already discovered · ${esc(e.absent)} not there · ${esc(e.open)} open</span></div>`
    : `<div class="unrec-rate muted">No estimate settled yet. Visiting one settles it; if the galaxy map can't find the name, mark it ✗ not there.</div>`;
  const unchecked = un.estimated_unchecked
    ? `<div class="sweep-gap-note">${esc(un.estimated_unchecked)} cube${un.estimated_unchecked === 1 ? "" : "s"} reaching outside the sphere still need an id64 check before they can be estimated. <span class="muted">Use Refresh from network.</span></div>`
    : "";
  const body = rows.length
    ? `<table class="unrec-table">
        <thead><tr><th>Next system to try</th><th class="num">Distance</th><th class="num">Chance</th><th>Why</th><th>Mass</th><th></th></tr></thead>
        <tbody>${rows.map(estimatedRowHtml).join("")}</tbody>
      </table>` +
      (un.estimated_total > rows.length ? `<p class="muted">Showing the best ${esc(rows.length)} of ${esc(un.estimated_total)}.</p>` : "")
    : `<p class="muted">No estimate here reaches 30%. Where the databases hold nearly every numbered system, a slot none of them has is most likely not there.</p>`;
  return `<h3 class="unrec-est-head">Estimated — may not exist</h3>
    <p class="muted">Not proof. Each row is the next numbered slot of a cube that no database holds. The chance it exists comes from two things measured in this sweep:
    how many systems similar cubes hold, and how much of what provably exists here is missing from the databases.
    Where nearly everything is recorded, a missing slot is most likely empty space. Type the name into the galaxy map: if it finds it, it's there.</p>
    ${score}${unchecked}${body}`;
}

// The popup's one-line answer. Counts only gaps a database actually answered
// for (`coverage`), so it never claims more than was checked.
function unrecordedVerdict(un) {
  const n = un.total || 0;
  const open = un.unchecked || 0;
  const guesses = un.estimated_total || 0;
  const slots = Object.values(un.coverage || {}).reduce((sum, c) => sum + (c.slots || 0), 0);
  const count = (k, one, many) => `${k.toLocaleString("en-US")} ${k === 1 ? one : many}`;
  const still = open ? ` ${count(open, "gap still needs", "gaps still need")} checking.` : "";
  const maybe = guesses ? ` ${count(guesses, "guess", "guesses")} below might be worth a try.` : "";
  if (n && un.spansh_state && un.spansh_state !== "complete") {
    return `Maybe: ${count(n, "system looks", "systems look")} unrecorded, but Spansh's list is incomplete.${still}${maybe}`;
  }
  if (n) return `Yes: ${count(n, "system exists", "systems exist")} here that no database has.${still}${maybe}`;
  if (open) return `Nothing missing found yet.${still}${maybe}`;
  if (slots) return `Nothing missing here: ${slots === 1 ? "the 1 system it could check is" : `all ${slots.toLocaleString("en-US")} systems it could check are`} already recorded.${maybe}`;
  return `Can't tell: too little is known here to check for missing systems.${maybe}`;
}

function openUnrecordedDialog(d) {
  const un = d.unrecorded || {};
  const led = un.ledger || {};
  const settledN = (led.first || 0) + (led.known || 0);
  const pct = (a, b) => (b ? Math.round((100 * a) / b) + "%" : "–");
  const rates = settledN
    ? `<div class="unrec-rate"><strong>${esc(led.first)}</strong> of <strong>${esc(settledN)}</strong> settled were first discoveries (${pct(led.first, settledN)}). ` +
      `<span class="muted">The rest had been discovered and never uploaded.</span>` +
      (led.hit_rate || []).map((c) => `<div class="muted">${esc(c.region)}: ${esc(c.first)} first / ${esc(c.known)} already discovered (${pct(c.first, c.first + c.known)})</div>`).join("") +
      `</div>`
    : `<div class="unrec-rate muted">No hit rate yet. When you arrive at a listed system, the main star's scan says whether you were first, and the result is counted here.</div>`;
  const recent = (led.recent || []).length
    ? `<h3>Settled</h3><ul class="unrec-settled">` +
      led.recent.map((e) => `<li>${esc(e.name)} <span class="muted">(${e.tier === "estimated" ? "estimated" : "proven"})</span> — ${
        e.outcome === "first" ? '<span class="tag good">first discovery</span>'
        : e.outcome === "absent" ? '<span class="tag warn">not there</span>'
        : '<span class="tag">already discovered, never uploaded</span>'}</li>`).join("") +
      `</ul>`
    : "";
  const spanshWarn = un.spansh_state && un.spansh_state !== "complete"
    ? `<div class="sweep-gap-note">Spansh's list for this sweep is ${esc(un.spansh_state)}, so a few of these may be systems Spansh has. Refresh the sweep from network to rule them out.</div>`
    : "";
  const checkNote = un.unchecked
    ? `<div class="sweep-gap-note">${esc(un.unchecked)} more gap${un.unchecked === 1 ? "" : "s"} in cubes reaching outside the sphere still need an id64 check with EDSM and Spansh` +
      (un.check_failed ? " (a database stopped answering part-way)" : "") +
      `. <span class="muted">Use Refresh from network to check them; answers are kept, so it picks up where it stopped.</span></div>`
    : "";
  // The grid behind the list: every cube reaching into the sweep, and what is
  // known about each. Empty cubes prove nothing yet; that's the estimated
  // tier's job, not this list's.
  const cubeRows = Object.entries(un.cubes || {}).filter(([, c]) => c.in_range);
  const cubeTable = cubeRows.length
    ? `<h3>Cubes reaching into this sweep</h3>
      <table class="unrec-table unrec-cubes">
        <thead><tr><th>Mass code</th><th class="num">Cubes</th><th class="num" title="No system in this cube is known anywhere, so nothing can be proven there yet.">No known system</th><th class="num" title="Only slot 0 is known, so there are no lower numbers to be missing.">Only slot 0 known</th><th class="num" title="Hold a catalogue or hand-named star, which breaks the numbering.">Skipped (hand-named)</th><th class="num">Checked for gaps</th></tr></thead>
        <tbody>${cubeRows.map(([mc, c]) => `<tr><td><strong>${esc(mc)}</strong> <span class="muted">${esc(10 * 2 ** "abcdefgh".indexOf(mc))} ly</span></td><td class="num">${esc(c.in_range)}</td><td class="num">${esc(c.empty)}</td><td class="num">${esc(c.single)}</td><td class="num">${esc(c.hand)}</td><td class="num">${esc(c.judged)}</td></tr>`).join("")}</tbody>
      </table>
      <p class="muted">A cube with no known system may still hold many. Nothing proves how many, so none of them is listed above.</p>`
    : "";
  const more = un.total > (un.systems || []).length
    ? `<p class="muted">Showing the best ${esc(un.systems.length)} of ${esc(un.total)}.</p>` : "";
  $("#modal-body").innerHTML = `
    <h2 class="modal-title">◇ Unrecorded near ${esc(d.center.name)}</h2>
    <p class="unrec-verdict"><strong>${esc(unrecordedVerdict(un))}</strong></p>
    <p class="muted">These systems provably exist, but EDSM, Spansh, the id64 map, your journals and your visited-stars cache don't have them.
    That does <em>not</em> mean undiscovered: only Frontier knows that, and many will have been discovered and never uploaded.
    Copy a name into the galaxy map to plot to it.</p>
    <h3>Proven — they exist</h3>
    ${rates}${spanshWarn}${checkNote}
    <p class="muted">Ranked by what the cube's mass code could hold. Neutron stars from <strong>d</strong>, black holes from <strong>e</strong>, Wolf-Rayets in <strong>h</strong> only: community rules of thumb, not confirmed.
    ${esc(un.boxels_judged || 0)} boxels with known members reach into the sweep.` +
    `${un.boxels_hand ? ` ${esc(un.boxels_hand)} more hold catalogue or hand-named stars (HIP, Gliese…), which break the numbering, so they are skipped.` : ""}</p>
    ${(un.systems || []).length
      ? `<table class="unrec-table">
      <thead><tr><th>System</th><th class="num">Distance</th><th>Evidence</th><th>Mass code</th><th>Region</th></tr></thead>
      <tbody>${un.systems.map(unrecordedRowHtml).join("")}</tbody>
    </table>`
      : '<p class="muted">Nothing proven unrecorded here: every numbered gap in these cubes is held by a database under some name.</p>'}
    ${more}${estimatedSectionHtml(un, led)}${cubeTable}${recent}`;
  $("#modal-body").querySelectorAll(".unrec-absent").forEach((btn) => btn.addEventListener("click", async () => {
    btn.disabled = true;
    const r = await fetch("/api/unrecorded/absent", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id64: btn.dataset.id64 }),
    });
    btn.textContent = r.ok ? "marked not there" : "couldn't mark";
  }));
  $("#system-modal").classList.remove("hidden");
}

function renderSweep() {
  if (!sweepState.data) return;
  const d = sweepState.data;
  const filter = $("#sweep-filter").value;
  const sort = sweepState.sort;
  const cur = currentSysLower();
  $("#sweep-sort-head").innerHTML = sortHeaderHtml(SWEEP_SORT_COLS, sort);
  wireSortHeader("#sweep-sort-head", (key) => {
    sweepState.sort = key;
    store.set("sweep_sort", key);
    renderSweep();
  });

  const visitedTotal = d.shells.reduce((a, s) => a + s.visited, 0);
  const candidateTotal = d.shells.reduce((a, s) => a + s.candidates, 0);
  const fullyTotal = d.shells.reduce((a, s) => a + s.fully_fss, 0);
  const allSystems = d.shells.flatMap((s) => s.systems);
  const featSum = featureSummary(allSystems);
  const hereBtn = allSystems.some((s) => s.name.toLowerCase() === cur)
    ? `<button id="sweep-here-jump" class="btn-link" type="button" title="Scroll to your current system">⦿ my system</button>`
    : "";
  // The Raxxla anchor is a property of WHERE the sweep is, not of any one row —
  // within a single sphere every system shares it and scores the same points
  // from it. Say it once here; suppressed per-row in sweepChipModel.
  const anchors = allSystems.map((s) => s.anchor).filter(Boolean);
  const anchorKeys = new Set(anchors.map((a) => a.key));
  let anchorNote = "";
  if (anchors.length) {
    const keys = anchorKeys;
    const dists = anchors.map((a) => a.dist);
    const lo = Math.round(Math.min(...dists)), hi = Math.round(Math.max(...dists));
    const a0 = anchors[0];
    const pts = new Set(anchors.map((a) => a.points));
    if (keys.size === 1) {
      // Uniform across the sweep — the useful framing is "this applies to all of it".
      const span = lo === hi ? `${lo.toLocaleString()} LY` : `${lo.toLocaleString()}–${hi.toLocaleString()} LY`;
      const ptTxt = pts.size === 1 ? `+${a0.points} score to every system here` : `+${Math.min(...pts)}–${Math.max(...pts)} score`;
      anchorNote =
        `<div class="sweep-anchor-note" title="${esc(a0.note)}">` +
        `◎ This whole sweep sits ${esc(span)} from <strong>${esc(a0.name.replace(/\s*\(.*\)/, ""))}</strong> — ${esc(ptTxt)}.` +
        ` <span class="muted">Anchor proximity doesn't separate these systems; sort by score or notable bodies instead.</span></div>`;
    } else {
      // Several anchors in range: name them with counts + points so the score
      // spread is explained once, up here, instead of on every row.
      const byKey = {};
      anchors.forEach((a) => {
        const n = a.name.replace(/\s*\(.*\)/, "");
        (byKey[n] || (byKey[n] = { n, c: 0, pts: new Set() })).c++;
        byKey[n].pts.add(a.points);
      });
      const parts = Object.values(byKey)
        .sort((a, b) => b.c - a.c)
        .map((g) => {
          const p = [...g.pts];
          const pt = p.length === 1 ? `+${p[0]}` : `+${Math.min(...p)}–${Math.max(...p)}`;
          return `<strong>${esc(g.n)}</strong> ×${esc(g.c)} (${esc(pt)})`;
        });
      const allPts = [...new Set(anchors.map((a) => a.points))].sort((a, b) => a - b);
      const spread = allPts.length === 1 ? `+${allPts[0]}` : `+${allPts[0]}–${allPts[allPts.length - 1]}`;
      anchorNote =
        `<div class="sweep-anchor-note">◎ This sweep spans <strong>${esc(keys.size)}</strong> anchors — ${parts.join(" · ")}.` +
        ` <span class="muted">Worth ${esc(spread)} to a system's score — too small a spread to rank on. Sort by score or notable bodies instead.</span></div>`;
    }
  }

  // Uncharted systems you've flown to and surveyed — real journal rows (exact
  // distance, live scan/map progress), absent from every community database.
  // There is no boxel-inference guessing any more: an empty shell just means
  // EDSM has no coverage of that area, which is the honest signal on its own.
  const charted = d.gaps_charted || 0;
  const chartedNote = charted
    ? `<div class="sweep-gap-note gap-yours-note" title="Absent from EDSM's coordinate index and Spansh, but present in your journals with an exact StarPos. Listed in the shells below with your real distance and scan progress; your EDDN uploader will put them on the map.">` +
      `◈ <strong>${esc(charted)}</strong> uncharted system${charted === 1 ? "" : "s"} you've charted yourself — listed below with your own progress, ` +
      `<span class="muted">the community databases still lack them, you don't.</span></div>`
    : "";
  // Proven-unrecorded systems: never in the shell rows, one badge opens them.
  const un = d.unrecorded;
  const unBtn = un && !un.error
    ? ` <button id="sweep-unrecorded" class="btn-link unrec-badge" type="button" title="Systems that provably exist but no database you can check holds. Opens the list; they are not in the rows below.">◇ ${esc(un.total)} unrecorded${un.estimated_total ? ` <span class="muted">· ${esc(un.estimated_total)} estimated</span>` : ""}${un.unchecked ? ` <span class="muted">+${esc(un.unchecked)} to check</span>` : ""}</button>`
    : "";
  $("#sweep-summary").innerHTML =
    `<strong>${esc(d.total_systems)}</strong> systems within <strong>${esc(d.radius)} LY</strong> of <strong>${esc(d.center.name)}</strong>` +
    (charted ? ` <span class="muted">(EDSM's ${d.total_systems - charted} + ${esc(charted)} of your own)</span>` : " <span class=\"muted\">(EDSM)</span>") +
    (d.requested_radius > d.radius ? ` <span class="muted">· ${esc(d.requested_radius)} LY not complete yet</span>` : "") + ` · ` +
    `${esc(visitedTotal)} visited (${esc(fullyTotal)} fully FSS) · ${esc(candidateTotal)} score ≥ 20 ${hereBtn}${unBtn}` +
    anchorNote + chartedNote + cacheNote(d.cache, d.features_stale) +
    (featSum ? `<div class="feat-summary">${featSum}</div>` : "");

  const unrecBtn = $("#sweep-unrecorded");
  if (unrecBtn) unrecBtn.addEventListener("click", () => openUnrecordedDialog(d));

  // Rebuilt with the summary each render, so re-bind each time.
  const refreshBtn = $("#sweep-refresh");
  if (refreshBtn) refreshBtn.addEventListener("click", () => {
    // Refresh what is on screen, not whatever the controls have moved on to.
    $("#sweep-center").value = sweepState.center;
    $$("#sweep-radius .pill").forEach((p) => p.classList.toggle("on", p.dataset.value === String(sweepState.radius)));
    buildSweep({ force: true });
  });

  const sortFns = {
    distance: (a, b) => a.dist_from_center - b.dist_from_center,
    score: (a, b) => (b.score || 0) - (a.score || 0) || a.dist_from_center - b.dist_from_center,
    features: (a, b) => (b.features || []).length - (a.features || []).length || a.dist_from_center - b.dist_from_center,
  };

  const shellRows = {};   // index -> () => html, drawn when the shell is opened
  $("#sweep-shells").innerHTML = d.shells
    .map((shell) => {
      const filtered = shell.systems.filter((s) => {
        if (filter === "unvisited") return s.status === "unvisited";
        if (filter === "partial") return s.status === "honked" || s.status === "partial_fss";
        if (filter === "candidates") return s.score >= 20;
        if (filter === "incomplete") return (s.bodies_no_data || 0) > 0;
        // Effort-tier filters, matching the pip ladder on each row.
        if (filter === "visited-any") return s.status !== "unvisited";
        if (filter === "unfinished") return s.status !== "unvisited" && !s.fully_mapped;
        if (filter.startsWith("tier-")) return youTier(sweepChipModel(s)) === SWEEP_TIER_FILTER[filter];
        if (filter.startsWith("feat-")) return matchesFeatureFilter(s.features, filter);
        return true;
      });
      filtered.sort(sortFns[sort] || sortFns.distance);
      shellRows[shell.index] = () => filtered
        .map((s) => {
          const f = freshLabel(s.days_since_update, s.updated_at);
          const isCur = s.name.toLowerCase() === cur;
          const m = sweepChipModel(s);
          return renderSystemRow({
            name: s.name, lead: `${s.dist_from_center.toFixed(2)} LY`, model: m,
            freshHtml: f.txt, freshCls: f.cls, freshTitle: f.title,
            chipsHtml: systemChips(m, { includeYou: false }),
            rightHtml: s.score ? "★ " + s.score : "",
            isCurrent: isCur, extraClass: s.uncharted ? "is-uncharted" : "",
          });
        })
        .join("");

      const pct = shell.total ? Math.round((100 * shell.visited) / shell.total) : 0;
      const showEmpty = filtered.length === 0;
      // Open unless it's huge. A manual toggle always wins from then on —
      // no completion-based default to silently override your choice.
      const open = shell.index in sweepState.shellOpen
        ? sweepState.shellOpen[shell.index]
        : filtered.length <= SHELL_AUTO_OPEN_MAX;
      // Notable-body roll-up for the shell (bio dropped — too common to be useful here).
      const shellFeats = featureSummary(shell.systems, { skip: ["bio"] });
      return `
        <details class="shell-card" data-shell-index="${esc(shell.index)}" ${open ? "open" : ""}>
          <summary>
            <span class="shell-title">Shell ${esc(shell.index)}: ${esc(shell.inner)}–${esc(shell.outer)} LY</span>
            <span class="shell-stats">
              ${shellFeats ? `<span class="shell-feats">${shellFeats}</span>` : ""}
              ${esc(shell.visited)}/${esc(shell.total)} visited · ${esc(shell.fully_fss)} fully · ${esc(shell.candidates)} candidates${shell.incomplete ? ` · <span class="stat-incomplete">${esc(shell.incomplete)} missing data</span>` : ""}${shell.charted ? ` · <span class="stat-charted" title="Uncharted systems in this shell that you have surveyed yourself — real journal rows listed with the rest">◈ ${esc(shell.charted)} yours</span>` : ""}
              <span class="shell-pct">${esc(pct)}%</span>
            </span>
          </summary>
          <div class="shell-body">${
            showEmpty
              ? '<div class="muted" style="padding:0.6rem 0.8rem">No systems match this filter.</div>'
              : ""
          }</div>
        </details>`;
    })
    .join("");
  const draw = (el) => {
    const body = el.querySelector(".shell-body");
    if (body.childElementCount) return;      // drawn already, or the "no match" line
    body.innerHTML = shellRows[el.dataset.shellIndex]();
    wireSystemClicks(body);
  };
  // Record every manual open/close so the next re-render (filter change,
  // sort change, the journal watcher's live refresh) respects it instead of
  // recomputing the default and snapping the shell shut on you. Browsers also
  // fire "toggle" for a shell that is merely created open, which isn't a choice.
  $$("#sweep-shells .shell-card").forEach((el) => {
    let was = el.open;
    if (was) draw(el);
    el.addEventListener("toggle", () => {
      if (el.open === was) return;
      was = el.open;
      sweepState.shellOpen[Number(el.dataset.shellIndex)] = was;
      if (was) draw(el);
    });
  });
  const jump = $("#sweep-here-jump");
  if (jump) jump.addEventListener("click", () => {
    const home = d.shells.find((sh) => sh.systems.some((x) => x.name.toLowerCase() === cur));
    const el = home && $(`#sweep-shells [data-shell-index="${home.index}"]`);
    if (el) draw(el);                        // its row has to exist to scroll to it
    scrollToCurrent("#sweep-shells");
  });
}

// Scroll the "you are here" row into view inside a scroll-area, expanding its
// shell first if collapsed. Used by the ⦿ my system buttons.
function scrollToCurrent(containerSel) {
  const row = $(`${containerSel} .is-current`);
  if (!row) return;
  const details = row.closest("details");
  if (details) details.open = true;
  row.scrollIntoView({ block: "center", behavior: "smooth" });
  row.classList.remove("flash");
  void row.offsetWidth; // restart the flash animation
  row.classList.add("flash");
}

// Wrapped so the click Event is never passed as buildSweep's options object.
$("#sweep-build").addEventListener("click", () => buildSweep());
$("#sweep-saved").addEventListener("click", openSavedSweeps);
$("#sweep-filter").addEventListener("change", () => { store.set("sweep_filter", $("#sweep-filter").value); renderSweep(); });

// Live refresh: re-cross-reference the current sweep against fresh journal data
// using only the on-disk EDSM/Spansh cache (cached_only=1) — never the network.
// Skips silently if nothing's been built yet or the cache has expired.
async function refreshSweepLive() {
  if (sweepState.building || !sweepState.data || !sweepState.center) return;
  const scrollTop = $("main").scrollTop;
  try {
    if (await showSweep(sweepState.center, sweepState.radius, "&cached_only=1")) $("main").scrollTop = scrollTop;
  } catch {
    // nothing saved — leave the current view as-is
  }
}

// --- Routes tab: saved Spansh routes + corridor planner ---
const routesState = { list: null, current: null, wired: false, mapShown: false, mode: "saved", corridor: null, nearby: null, filterCarrier: null };

// Shared nav-log builders (used by both saved routes and corridor planner).
function routeTiles(tiles, targetSel = "#route-tiles") {
  $(targetSel).innerHTML = tiles
    .map((t) => `<div class="rtile${t.hot ? " hot" : ""}"><span class="k">${esc(t.k)}</span>` +
      `<span class="u">${esc(t.u || "")}</span><span class="cap">${esc(t.cap || "")}</span></div>`)
    .join("");
}
// One row shell for every place the app lists systems — Spiral Sweep,
// Routes' saved/corridor/nearby/boxel sub-modes, and Candidates all render
// through this so a claim workflow, a corridor stop, and a Sweep hit read
// identically: lead slot (distance or index), effort-pip tier, name (+
// optional sub-line), cache-freshness, chips, and a right-aligned
// score/value/leg slot. A view with nothing for a given slot passes "" —
// the grid cell still renders, empty, so alignment never drifts between rows.
function renderSystemRow({
  name, lead = "", model, sub = "", nameExtra = "", freshHtml = "", freshCls = "",
  freshTitle = "", chipsHtml = "", rightHtml = "", isCurrent = false,
  extraClass = "", note = "",
} = {}) {
  const cls = ["sweep-row", isCurrent ? "is-current" : "", extraClass].filter(Boolean).join(" ");
  const safeName = esc(name);
  return `<div class="${esc(cls)}">
    <span class="sweep-dist">${isCurrent ? '<span class="here-dot" title="You are here">⦿</span> ' : ""}${esc(lead)}</span>
    ${youStateChip(model)}
    <span class="sweep-name-cell"><span class="system" data-system="${safeName}">${esc(name)}</span>${nameExtra}${sub ? `<span class="nav-sub">${esc(sub)}</span>` : ""}</span>
    <span class="sweep-fresh ${esc(freshCls)}" title="${esc(freshTitle)}">${freshHtml}</span>
    <span class="sweep-meta">${chipsHtml}</span>
    <span class="sweep-score">${rightHtml}</span>
    ${note ? `<span class="dest-note">${note}</span>` : ""}
  </div>`;
}

// Kept for the one remaining non-system list — boxel3d.js's "nearby boxels"
// panel ranks cubes, not systems, so it reuses this leaner shape rather than
// renderSystemRow's (which assumes one row = one system with an effort tier).
function navRow(o) {
  const cls = ["nav-row", o.claim ? "claim" : "", o.current ? "is-current" : "", o.dest ? "dest" : ""]
    .filter(Boolean).join(" ");
  const idx = o.current ? '<span class="here-dot" title="You are here">⦿</span>' : o.idx;
  return `<div class="${esc(cls)}">` +
    `<span class="nav-idx">${idx}</span>` +
    `<span class="nav-node"><span class="system" data-system="${esc(o.name)}">${esc(o.name)}</span>` +
    (o.sub ? `<span class="nav-sub">${esc(o.sub)}</span>` : "") + `</span>` +
    `<span class="nav-chips">${o.chips || ""}${o.right ? `<span class="nav-leg">${esc(o.right)}</span>` : ""}</span>` +
    (o.note ? `<span class="dest-note">${o.note}</span>` : "") +
    `</div>`;
}
const fmtLy = (n) => Math.round(n || 0).toLocaleString();

function setRouteMode(mode) {
  routesState.mode = mode;
  store.set("route_mode", mode);
  document.querySelectorAll(".rmode").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  ["saved", "corridor", "nearby"].forEach((m) =>
    document.querySelectorAll(`#tab-routes .rc-${m}`).forEach((el) => el.classList.toggle("hidden", mode !== m)));
  // The import panel only belongs to saved mode, but its own open/closed
  // state is owned by #route-import-open/#route-import-cancel, not by mode
  // switches — so it's forced shut leaving saved mode, never forced open
  // entering it (that would undo a prior Cancel every time the tab reloads).
  if (mode !== "saved") $("#route-import-panel").classList.add("hidden");
  // "Plot on map" is Spansh-route specific for now; hide it outside saved mode.
  $("#route-plot").classList.toggle("hidden", mode !== "saved");
  if (mode === "saved") renderRoute();
  else if (mode === "corridor") renderCorridor();
  else renderNearby();
}

// Fleet-carrier stops carry no Spansh bodies, so the value/landmark filters
// below are dead weight on a carrier route; these three replace them with the
// only per-stop facts a carrier plot actually has — where you must get tritium
// aboard, and where you can mine your own (icy ring, best if pristine).
const ROUTE_CARRIER_FILTER_OPTS = [
  { value: "carrier-restock", label: "Load tritium", title: "Stops where the plot needs tritium loaded into the carrier" },
  { value: "carrier-icy", label: "Minable", title: "Stops with an icy ring you can mine tritium from" },
  { value: "carrier-pristine", label: "Pristine", title: "Icy rings with pristine reserves — the best tritium yield" },
];
const ROUTE_FILTER_OPTS = [
  { value: "all", label: "All stops" },
  { value: "unflown", label: "Untouched only" },
  { value: "feat-bio", label: "Biology" },
  { value: "feat-elw", label: "Earth-like world" },
  { value: "feat-water", label: "Water world" },
  { value: "feat-ammonia", label: "Ammonia world" },
  { value: "feat-terraform", label: "Terraformable" },
  { value: "feat-star", label: "Notable star (NS/BH/WD)" },
  { value: "feat-nonhuman", label: "Thargoid / Guardian / phenomena" },
];
const ROUTE_STOP_FILTER_OPTS = [
  { value: "all", label: "All stops" },
  { value: "claim", label: "To claim (all)" },
  { value: "refly", label: "Needs re-flying" },
  { value: "captured", label: "Captured (couch-sync)" },
  { value: "poi", label: "Points of interest" },
];
async function activateRoutesTab() {
  renderFeatureLegend();
  if (routesState.wired) return;
  routesState.wired = true;
  document.querySelectorAll(".rmode").forEach((b) =>
    b.addEventListener("click", () => setRouteMode(b.dataset.mode)));
  $("#route-select").addEventListener("change", () => {
    store.set("route_file", $("#route-select").value);
    loadRoute($("#route-select").value);
  });
  renderPillGroup("#route-filter", ROUTE_FILTER_OPTS, store.get("route_filter", "all"));
  wirePillGroup("#route-filter", (v) => {
    store.set("route_filter", v);
    renderRoute();
  });
  renderPillGroup("#corridor-filter", ROUTE_STOP_FILTER_OPTS, "all");
  wirePillGroup("#corridor-filter", renderCorridor);
  $("#route-plot").addEventListener("click", toggleRouteMap);
  $("#route-copy-next").addEventListener("click", copyNextStop);
  $("#corridor-go").addEventListener("click", plotCorridor);
  $("#corridor-to").addEventListener("keydown", (e) => { if (e.key === "Enter") plotCorridor(); });
  $("#corridor-from").value = store.get("corridor_from", "");
  $("#corridor-to").value = store.get("corridor_to", "");
  $("#corridor-save").addEventListener("click", saveCorridorAsRoute);
  $("#nearby-go").addEventListener("click", loadClaimNearby);
  renderPillGroup("#nearby-filter", ROUTE_STOP_FILTER_OPTS, "all");
  wirePillGroup("#nearby-filter", renderNearby);
  renderPillGroup("#nearby-radius", [50, 150, 300, 500].map((v) => ({ value: String(v), label: `${v} ly` })), "150");
  wirePillGroup("#nearby-radius", loadClaimNearby);
  $("#nearby-center").addEventListener("keydown", (e) => { if (e.key === "Enter") loadClaimNearby(); });
  $("#nearby-save").addEventListener("click", saveNearbyAsRoute);
  $("#nearby-center").value = store.get("nearby_center", "");
  $("#route-import-open").addEventListener("click", () => $("#route-import-panel").classList.toggle("hidden"));
  $("#route-import-cancel").addEventListener("click", () => {
    $("#route-import-panel").classList.add("hidden");
    $("#route-import-text").value = ""; $("#route-import-name").value = ""; $("#route-import-file").value = "";
  });
  $("#route-import-go").addEventListener("click", importRoute);
  $("#route-rename").addEventListener("click", renameRoute);
  $("#route-delete").addEventListener("click", deleteRoute);
  await loadCarrierFuel();
  await refreshRouteList();
  setRouteMode(store.get("route_mode", "saved"));
}

function routeOptionLabel(r) {
  return r.label || `${r.kind}: ${r.source || "?"} → ${r.destination || "?"}${r.loop ? " ↺" : ""} · ${r.waypoints} stops`;
}

// (Re)populate the route <select> and load whichever file should be current —
// shared by initial activation and every import/rename/delete that follows.
async function refreshRouteList(selectFile) {
  const sel = $("#route-select");
  try {
    const list = (routesState.list = await api("/api/routes"));
    if (!list.length) {
      sel.innerHTML = `<option value="">— no route files found —</option>`;
      routesState.current = null;
      renderRoute();
      return;
    }
    sel.innerHTML = list.map((r) => `<option value="${esc(r.file)}">${esc(routeOptionLabel(r))}</option>`).join("");
    const saved = selectFile || store.get("route_file");
    const pick = list.some((r) => r.file === saved) ? saved : list[0].file;
    sel.value = pick;
    store.set("route_file", pick);
    await loadRoute(pick);
  } catch (e) {
    $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Couldn't load routes: ${esc(e.message)}</p>`;
  }
}

async function importRoute() {
  const text = $("#route-import-text").value.trim();
  const file = $("#route-import-file").files[0];
  const name = $("#route-import-name").value.trim() || null;
  const btn = $("#route-import-go");
  try {
    const raw = file ? await file.text() : text;
    if (!raw) { $("#route-import-text").focus(); return; }
    const data = JSON.parse(raw);
    btn.disabled = true;
    const r = await fetch("/api/routes/import", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ data, name }),
    });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    $("#route-import-panel").classList.add("hidden");
    $("#route-import-text").value = ""; $("#route-import-name").value = ""; $("#route-import-file").value = "";
    await refreshRouteList(body.file);
  } catch (e) {
    alert(`Import failed: ${e.message}`);
  } finally {
    btn.disabled = false;
  }
}

// Turn an ordered list of {name, star_pos:[x,y,z]} points into the same
// {job, parameters, result} envelope a Spansh plotter export uses, so
// Corridor/Claim-Nearby routes can go through the exact same import path
// (and everything Saved routes already does — rename, delete, the Spiral
// Sweep-style chip rendering) instead of being a separate, throwaway view.
// Real in-game jump counts aren't known here (only straight-line ly), so
// `jumps` is left at 0 rather than guessing — the saved route just won't show
// a per-leg jump count, same as any waypoint with no `jumps` field.
function pointsToRouteExport(points, { source, destination, loop = false }) {
  return {
    job: null,
    parameters: { source, destination, loop: loop ? "1" : "0" },
    result: points.map((p) => ({
      name: p.name, id64: null,
      x: p.star_pos[0], y: p.star_pos[1], z: p.star_pos[2],
      jumps: 0, bodies: [],
    })),
    state: "completed", status: "ok",
  };
}

async function importPointsAsRoute(payload, defaultName) {
  const name = prompt("Name for this saved route:", defaultName);
  if (!name || !name.trim()) return;
  try {
    const r = await fetch("/api/routes/import", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ data: payload, name: name.trim() }),
    });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    await refreshRouteList(body.file);
    setRouteMode("saved");
  } catch (e) {
    alert(`Save failed: ${e.message}`);
  }
}

function saveCorridorAsRoute() {
  const c = routesState.corridor;
  if (!c || !c.waypoints || !c.waypoints.length) return;
  const payload = pointsToRouteExport(c.waypoints, { source: c.from, destination: c.to });
  importPointsAsRoute(payload, `${c.from} → ${c.to} corridor`);
}

function saveNearbyAsRoute() {
  const c = routesState.nearby;
  if (!c || !c.systems || !c.systems.length) return;
  // A claim-sweep starts and ends near the same focal point — closer in
  // spirit to a loop than a point-to-point corridor.
  const payload = pointsToRouteExport(c.systems, { source: c.center, destination: c.center, loop: true });
  importPointsAsRoute(payload, `${c.center} claim sweep (${Math.round(c.radius)} ly)`);
}

async function renameRoute() {
  const cur = routesState.current;
  if (!cur) return;
  const name = prompt("New name for this route:", cur.label || `${cur.source || "?"} → ${cur.destination || "?"}`);
  if (!name || !name.trim()) return;
  try {
    const r = await fetch(`/api/routes/${encodeURIComponent(cur.file)}/rename`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    await refreshRouteList(cur.file);
  } catch (e) {
    alert(`Rename failed: ${e.message}`);
  }
}

async function deleteRoute() {
  const cur = routesState.current;
  if (!cur) return;
  if (!confirm(`Delete "${routeOptionLabel(cur)}"? This can't be undone.`)) return;
  try {
    const r = await fetch(`/api/routes/${encodeURIComponent(cur.file)}`, { method: "DELETE" });
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    await refreshRouteList();
  } catch (e) {
    alert(`Delete failed: ${e.message}`);
  }
}

// Plot a corridor through your own systems to a destination (new planner).
async function plotCorridor() {
  const to = $("#corridor-to").value.trim();
  if (!to) { $("#corridor-to").focus(); return; }
  const from = $("#corridor-from").value.trim() || "Sol";
  store.set("corridor_to", to); store.set("corridor_from", from);
  $("#route-tiles").innerHTML = ""; $("#route-header").innerHTML = "";
  $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Plotting corridor through your systems…</p>`;
  // Clear immediately, not just on failure — otherwise Save (never disabled
  // during the fetch) can save the PREVIOUS corridor while this one is still
  // in flight.
  routesState.corridor = null;
  $("#corridor-save").disabled = true;
  try {
    const r = await fetch(`/api/corridor?to=${encodeURIComponent(to)}&from=${encodeURIComponent(from)}`);
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    routesState.corridor = body;
  } catch (e) {
    $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">${esc(e.message)}</p>`;
    return;
  } finally {
    $("#corridor-save").disabled = !routesState.corridor;
  }
  renderCorridor();
}

// Copy the name of the next stop worth flying to. For saved routes that's the
// next untouched waypoint; for a corridor it's the next system left to claim.
function copyNextStop() {
  const btn = $("#route-copy-next");
  let next, label;
  if (routesState.mode === "corridor") {
    const wps = routesState.corridor?.waypoints || [];
    next = wps.find((w) => w.cache_only);
    label = "all systems claimed ✓";
  } else if (routesState.mode === "nearby") {
    next = (routesState.nearby?.systems || []).find((s) => s.cache_only);
    label = "all systems claimed ✓";
  } else {
    const wps = routesState.current?.waypoints_list || [];
    next = wps.find((w) => w.status === "unvisited");
    label = "route complete ✓";
  }
  if (!next) {
    if (btn) { const t = btn.textContent; btn.textContent = label; setTimeout(() => (btn.textContent = t), 1200); }
    return;
  }
  copyToClipboard(next.name, null);
  if (btn) {
    const t = btn.textContent;
    btn.textContent = `✓ ${next.name}`;
    setTimeout(() => (btn.textContent = t), 1400);
  }
}

async function loadRoute(file) {
  if (!file) return;
  $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Loading…</p>`;
  try {
    routesState.current = await api(`/api/routes/${encodeURIComponent(file)}`);
  } catch (e) {
    $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Error: ${esc(e.message)}</p>`;
    return;
  }
  renderRoute();
  if (routesState.mapShown) drawRouteMap();
}

// --- Carrier tritium ledger -------------------------------------------------
// The tank is derived from the journal outright (CarrierStats/CarrierDepositFuel).
// The reserve cannot be — tritium another commander sells into your buy order
// never appears in your journal — so it takes one baseline from you and then
// tracks every transfer after it. See carrier_fuel.py for why that asymmetry is
// information, not a shortcut.
const fuelState = { ledger: null, editing: false };

async function loadCarrierFuel() {
  try { fuelState.ledger = await api("/api/carrier/tritium"); }
  catch { fuelState.ledger = null; }
  return fuelState.ledger;
}

async function saveCarrierReserve(value) {
  const r = await fetch("/api/carrier/tritium", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ reserve: value }),
  });
  const body = await r.json();
  if (!r.ok) throw new Error(body.error || `error ${r.status}`);
  fuelState.ledger = body;
  fuelState.editing = false;
  // The projection lives server-side, so the route has to come back with it.
  await loadRoute($("#route-select").value);
}

const tonnes = (n) => `${Number(n || 0).toLocaleString()} t`;

// Only shown for carrier routes — it's the one place the numbers mean anything.
function renderCarrierFuel() {
  const box = $("#carrier-fuel");
  const r = routesState.current;
  if (!r || !r.carrier) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  // Never redraw over a half-typed reserve — a live refresh fires on every
  // journal write, which mid-flight is often enough to eat the entry.
  if (fuelState.editing && $("#fuel-reserve-input")) return;
  const f = fuelState.ledger;
  if (!f) { box.innerHTML = `<span class="muted">Tritium ledger unavailable.</span>`; return; }

  const tank = f.tank == null ? "—" : tonnes(f.tank);
  const tankNote = f.tank_at ? `from your journal · ${f.tank_at.slice(0, 16).replace("T", " ")}` : "no reading yet";
  const known = f.reserve_known;
  const reserveCell = fuelState.editing || !known
    ? `<input id="fuel-reserve-input" type="number" min="0" step="1" placeholder="tonnes"
         value="${esc(known ? f.reserve : "")}" /> <button id="fuel-reserve-save" type="button">Save</button>`
      + (known ? ` <button id="fuel-reserve-cancel" type="button">Cancel</button>` : "")
    : `<strong>${esc(tonnes(f.reserve))}</strong> <button id="fuel-reserve-edit" class="btn-link" type="button">edit</button>`;

  // Everything that moved since you last stated the reserve — the evidence for
  // why the number below differs from the number you typed.
  const since = [];
  if (f.mined_since) since.push(`mined ${tonnes(f.mined_since)}`);
  if (f.loaded_since) since.push(`loaded aboard ${tonnes(f.loaded_since)}`);
  if (f.unloaded_since) since.push(`taken to ship ${tonnes(f.unloaded_since)}`);
  if (f.deposited_since) since.push(`deposited to tank ${tonnes(f.deposited_since)}`);

  box.innerHTML = `
    <div class="cf-row">
      <span class="cf-cell"><span class="cf-k">Tank</span><strong>${esc(tank)}</strong>
        <span class="cf-note">${esc(tankNote)}</span></span>
      <span class="cf-cell"><span class="cf-k">Reserve</span>${reserveCell}
        <span class="cf-note">${known ? "tracked from your baseline" : "tell it once — the journal can't see buy-order deliveries"}</span></span>
      <span class="cf-cell"><span class="cf-k">Aboard</span><strong>${esc(known ? tonnes(f.aboard) : "—")}</strong>
        <span class="cf-note">tank + reserve</span></span>
      <span class="cf-cell"><span class="cf-k">Ship hold</span><strong>${esc(tonnes(f.ship_hold))}</strong>
        <span class="cf-note">mined, not yet transferred</span></span>
    </div>
    ${since.length ? `<div class="cf-since">Since your baseline: ${esc(since.join(" · "))}</div>` : ""}`;

  const edit = $("#fuel-reserve-edit");
  if (edit) edit.addEventListener("click", () => { fuelState.editing = true; renderCarrierFuel(); });
  const cancel = $("#fuel-reserve-cancel");
  if (cancel) cancel.addEventListener("click", () => { fuelState.editing = false; renderCarrierFuel(); });
  const save = $("#fuel-reserve-save");
  if (save) {
    const commit = async () => {
      const v = $("#fuel-reserve-input").value.trim();
      if (v === "") return;
      save.disabled = true;
      try { await saveCarrierReserve(Number(v)); }
      catch (e) { alert(`Couldn't save: ${e.message}`); }
      finally { save.disabled = false; }
    };
    save.addEventListener("click", commit);
    $("#fuel-reserve-input").addEventListener("keydown", (e) => { if (e.key === "Enter") commit(); });
  }
}

// A carrier stop's sub-line: the leg that got you here, what it burnt, and what
// your carrier is left holding. Both fuel figures are the carrier's own — the
// tank is topped up from the reserve, so the reserve is what actually drains
// (and once it's empty, the tank starts falling and you're on the clock).
// The first stop has no leg in, so it just reports what you set off with.
// Once the real ledger is in play the projected pair replaces Spansh's, which
// were only ever an assumption about a carrier it never saw. Stops behind you
// have no projection and keep the plot's own figures.
function carrierLegSub(c) {
  const parts = [];
  if (c.distance) parts.push(`${fmtLy(c.distance)} ly`);
  if (c.fuel_used) parts.push(`−${c.fuel_used} t`);
  const projected = c.projected_tank != null;
  const tank = projected ? c.projected_tank : c.fuel_in_tank;
  const reserve = projected ? c.projected_reserve : c.tritium_onboard;
  parts.push(`tank ${tank.toLocaleString()} t`);
  parts.push(`reserve ${reserve.toLocaleString()} t`);
  return parts.join(" · ");
}

// Only the stops you'd actually do something at get a chip — a plain
// pass-through stays quiet so the ones that matter stand out. Both chips are
// about *getting* tritium: loading it aboard, or mining it yourself.
function carrierChips(c, runsDry = false) {
  let out = "";
  // Spansh's "must restock" is computed from the carrier it was told about —
  // usually an empty one. Once we know what's really aboard, that instruction
  // is superseded by the projection, which flags the stop you'd actually be
  // stranded at (if any) rather than one you're already fuelled past.
  const projected = c.projected_tank != null;
  if (c.projected_short)
    out += sc("alien", "⚠ out of tritium",
      "On your real fuel the carrier can't make this jump — mine or load more before here");
  if (c.restock && !projected)
    out += sc("warn", `⛽ load ${c.restock_amount.toLocaleString()} t`,
      `The plot needs ${c.restock_amount.toLocaleString()} t of tritium aboard here to make the legs ahead`);
  // Only the stop where the reserve *runs out*, not every stop after it — the
  // sub-line already reads "reserve 0 t" the rest of the way.
  if (runsDry)
    out += sc("info", "reserve dry",
      "The carrier's own tritium runs out here — from now on the tank drains with nothing topping it up");
  if (c.icy_ring)
    out += sc("tritium", c.pristine ? "🧊 mine · pristine" : "🧊 mine",
      c.pristine ? "Icy ring with pristine reserves — the best tritium yield on this route"
                 : "Icy ring here — you can mine your own tritium");
  return out;
}

// The first stop at which the carrier's reserve hits zero, or -1. Everything
// after it is flying on tank alone. The projection answers this directly when
// we have one; otherwise it's read off Spansh's own columns.
function carrierDryIndex(wps, projection) {
  if (projection) return projection.dry_index ?? -1;
  return wps.findIndex((w, i) => w.carrier && !w.carrier.tritium_onboard
    && i > 0 && wps[i - 1].carrier?.tritium_onboard);
}

function creditsShort(n) {
  if (n == null) return "—";
  if (n >= 1e9) return (n / 1e9).toFixed(2) + " Bn";
  if (n >= 1e6) return (n / 1e6).toFixed(1) + " M";
  return Number(n).toLocaleString();
}

// The filter row swaps between ship and carrier facets as you switch routes.
// Only re-rendered when the kind actually changes, so a chosen pill survives
// every other reason renderRoute() runs (live refresh, filter click, …); a
// pill that doesn't exist on the new route falls back to "All stops".
function syncRouteFilterPills(isCarrier) {
  if (routesState.filterCarrier === isCarrier) return;
  routesState.filterCarrier = isCarrier;
  const opts = isCarrier
    ? [...ROUTE_FILTER_OPTS.slice(0, 2), ...ROUTE_CARRIER_FILTER_OPTS]
    : ROUTE_FILTER_OPTS;
  const want = store.get("route_filter", "all");
  const keep = opts.some((o) => o.value === want) ? want : "all";
  if (keep !== want) store.set("route_filter", keep);
  renderPillGroup("#route-filter", opts, keep);
}

function renderRoute() {
  if (routesState.mode !== "saved") return;
  const r = routesState.current;
  const list = $("#route-list");
  if (r) syncRouteFilterPills(!!r.carrier);
  if (!r) {
    $("#route-tiles").innerHTML = "";
    $("#route-header").innerHTML = "";
    $("#carrier-fuel").classList.add("hidden");
    if (routesState.list && !routesState.list.length)
      list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Import a Spansh plotter or fleet-carrier JSON export above (or drop the file into <code>spanshRoutes/</code> and reload) — or switch to <strong>Corridor</strong> to route through your own systems.</p>`;
    return;
  }
  renderCarrierFuel();
  const wps = r.waypoints_list || [];
  const flown = wps.filter((w) => w.status !== "unvisited").length;
  const pct = wps.length ? Math.round((100 * flown) / wps.length) : 0;
  const cur = currentSysLower();

  // A carrier route has no per-body value and no FSD range, so those two tiles
  // would read "— / 0" forever; tritium is the number that actually decides
  // whether the plot is flyable. With a live ledger the tiles switch to what's
  // *left* from where you're parked — the only version of the question that
  // matters once you're 9 stops in.
  const p = r.projection;
  routeTiles(r.carrier && p ? [
    { k: p.stops_ahead, u: "stops left", cap: `of ${r.waypoints ?? wps.length}` },
    { k: fmtLy(p.ly_ahead), u: "ly left", cap: `of ${fmtLy(r.total_ly)}` },
    { k: tonnes(p.aboard).replace(" t", ""), u: "t aboard", cap: "tank + reserve" },
    p.reachable
      ? { k: p.needed.toLocaleString(), u: "t needed", cap: `${p.spare.toLocaleString()} t spare`, hot: p.spare < 0 }
      : { k: (-p.spare).toLocaleString(), u: "t short", cap: `strands at ${p.strands_system}`, hot: true },
    { k: `${pct}%`, u: "flown", cap: `${flown}/${wps.length} stops`, hot: wps.length > 0 && flown === wps.length },
  ] : r.carrier ? [
    { k: r.waypoints ?? wps.length, u: "stops", cap: `${r.total_jumps ?? 0} carrier jumps` },
    { k: fmtLy(r.total_ly), u: "ly", cap: "total distance" },
    { k: (r.tritium_used ?? 0).toLocaleString(), u: "t tritium", cap: `burnt · ${(r.capacity_used ?? 0).toLocaleString()}/${(r.capacity ?? 25000).toLocaleString()} t cargo` },
    { k: (r.restock_total ?? 0).toLocaleString(), u: "t to load", cap: `at ${r.restock_stops ?? 0} stop${r.restock_stops === 1 ? "" : "s"}`, hot: (r.restock_stops || 0) > 0 },
    { k: `${pct}%`, u: "flown", cap: `${flown}/${wps.length} stops`, hot: wps.length > 0 && flown === wps.length },
  ] : [
    { k: r.waypoints ?? wps.length, u: "stops", cap: r.kind || "route" },
    { k: r.total_jumps ?? "—", u: "jumps", cap: `range ${r.jump_range || "?"} ly` },
    { k: creditsShort(r.total_value), u: "on route", cap: `min body ${creditsShort(Number(r.min_value))}` },
    { k: `${pct}%`, u: "flown", cap: `${flown}/${wps.length} legs`, hot: wps.length > 0 && flown === wps.length },
  ]);

  const featSum = featureSummary(wps);
  const hereBtn = wps.some((w) => w.name.toLowerCase() === cur)
    ? ` <button id="route-here-jump" class="btn-link" type="button" title="Scroll to your current system">⦿ my system</button>`
    : "";
  const titleHtml = r.label
    ? `<strong>${esc(r.label)}</strong> <span class="muted">(${esc(r.source || "?")} → ${esc(r.destination || "?")})</span>`
    : `<strong>${esc(r.source || "?")}</strong> → <strong>${esc(r.destination || "?")}</strong>`;
  // Where you can top the carrier back up yourself. Pristine is a subset of
  // icy — same rings, better yield — so it reads as "N of them are pristine".
  const carrierSum = r.carrier
    ? [`<span class="feat" title="Stops with an icy ring you can mine tritium from">🧊 mine at ${esc(p ? p.minable_ahead : (r.icy_ring_stops || 0))}${p ? " ahead" : ""}</span>`,
       `<span class="feat" title="Of those, the ones with pristine reserves — best tritium yield">✦ ${esc(r.pristine_stops || 0)} pristine</span>`,
       p
         ? `<span class="feat" title="Your real fuel, from the journal plus your reserve baseline — Spansh's own columns assumed a carrier it never saw">⛽ projected from ${esc(p.anchored ? p.from_system : "the start")}</span>`
         : `<span class="feat" title="Tritium the carrier was holding when this route was plotted — with Spansh calculating the starting fuel this is usually 0, and the first stop's load covers the whole trip">⛽ started with ${(r.tritium_stored ?? 0).toLocaleString()} t</span>`,
       p && p.dry_system
         ? `<span class="feat" title="Where your reserve runs out and the tank starts draining with nothing behind it">⚠ reserve dry at ${esc(p.dry_system)}</span>` : "",
      ].filter(Boolean).join(" ")
    : "";
  $("#route-header").innerHTML =
    `<div class="route-summary">${titleHtml}` +
    `${r.carrier ? ' <span class="tag">fleet carrier</span>' : ""}` +
    `${r.loop ? ' <span class="tag">round trip ↺</span>' : ""}${r.avoid_thargoids ? ' <span class="muted">· avoids Thargoids</span>' : ""}${hereBtn}</div>` +
    (carrierSum ? `<div class="feat-summary">${carrierSum}</div>` : "") +
    (featSum ? `<div class="feat-summary">${featSum}</div>` : "");

  const filter = pillGroupValue("#route-filter");
  const shown = wps.filter((w) => {
    if (filter === "unflown") return w.status === "unvisited";
    if (filter === "carrier-restock") return !!w.carrier?.restock;
    if (filter === "carrier-icy") return !!w.carrier?.icy_ring;
    // Pristine only means anything here if there's a ring to mine.
    if (filter === "carrier-pristine") return !!(w.carrier?.pristine && w.carrier?.icy_ring);
    if (filter.startsWith("feat-")) return matchesFeatureFilter(w.features, filter);
    return true;
  });
  if (!shown.length) {
    list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">${filter === "unflown" ? "Every leg flown — route complete. 🎉" : "No stops match this filter."}</p>`;
    return;
  }
  const dryIndex = r.carrier ? carrierDryIndex(wps, r.projection) : -1;
  list.innerHTML = shown
    .map((w) => {
      // The effort-pip column (from the model below) already says untouched/
      // honked/FSS'd, so no separate status chip here — landmarks are the one
      // thing systemChips() doesn't know about a Spansh waypoint.
      const marks = (w.landmarks || [])
        .map((lm) => sc("poi", `${lm.count > 1 ? lm.count + "× " : ""}${lm.subtype}`))
        .join(" ");
      return renderSystemRow({
        name: w.name, lead: w.index + 1, model: routeWaypointChipModel(w),
        sub: w.carrier ? carrierLegSub(w.carrier) : (w.jumps ? `${w.jumps} jump${w.jumps > 1 ? "s" : ""}` : ""),
        chipsHtml: systemChips(routeWaypointChipModel(w), { includeYou: false }) + marks
          + (w.carrier ? carrierChips(w.carrier, w.index === dryIndex) : ""),
        rightHtml: w.carrier ? `${esc(fmtLy(w.carrier.distance_to_destination))} ly<span class="nav-sub"> to go</span>`
          : (w.value ? creditsShort(w.value) : ""),
        isCurrent: w.name.toLowerCase() === cur,
      });
    })
    .join("");
  wireSystemClicks();
  const jump = $("#route-here-jump");
  if (jump) jump.addEventListener("click", () => scrollToCurrent("#route-list"));
}

// Render a corridor route (your systems only) in the nav-log style.
function renderCorridor() {
  if (routesState.mode !== "corridor") return;
  $("#carrier-fuel").classList.add("hidden");
  const c = routesState.corridor;
  const list = $("#route-list");
  if (!c) {
    $("#route-tiles").innerHTML = "";
    $("#route-header").innerHTML = "";
    list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Enter a destination from your trail and plot a corridor through your own systems. Every stop you never uploaded becomes a claim target.</p>`;
    return;
  }
  const wps = (c.waypoints || []).map((w, i) => ({ ...w, _n: i }));
  const cur = currentSysLower();
  const last = wps.length - 1;

  // Claim work-list: systems the community lacks, split by whether the scan
  // data is already in your journal (couch-sync) or needs a re-fly.
  const claimable = wps.filter(toClaim);
  const claimsKnown = !wps.length || wps.some((w) => w.in_dump !== null);
  const refly = claimable.filter((w) => !w.honked).length;
  const captured = claimable.length - refly;

  routeTiles([
    { k: c.stops, u: "stops", cap: `${c.from} → ${c.to}` },
    { k: fmtLy(c.total_ly), u: "ly", cap: `${c.max_jump_ly} ly longest hop` },
    ...(claimsKnown ? [
      { k: claimable.length, u: "to claim", cap: `${captured} captured · ${refly} to re-fly`, hot: true },
      { k: refly, u: "re-fly", cap: "need a honk in person", hot: refly > 0 },
    ] : [{ k: "—", u: "to claim", cap: "not checked against the community" }]),
  ]);
  $("#route-header").innerHTML =
    `<div class="route-summary"><strong>${esc(c.from)}</strong> → <strong>${esc(c.to)}</strong>` +
    ` <span class="muted">· ${esc(c.stops)} of your systems · min-jump corridor` +
    (claimsKnown ? ` · <span class="sc-ok" style="border:0;background:none;padding:0">${esc(captured)} captured</span> can sync now, ` +
    `<span class="sc-warn" style="border:0;background:none;padding:0">${esc(refly)} need re-flying</span>` : "") + `</span></div>`;

  const filter = pillGroupValue("#corridor-filter");
  const shown = wps.filter((w) => {
    if (filter === "claim") return toClaim(w);
    if (filter === "refly") return toClaim(w) && !w.honked;
    if (filter === "captured") return toClaim(w) && w.honked;
    if (filter === "poi") return (w.poi_kinds || []).length;
    return true;
  });
  if (!shown.length) {
    list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">No stops match this filter.</p>`;
    return;
  }
  list.innerHTML = shown
    .map((w) => {
      return renderSystemRow({
        name: w.name, lead: String(w._n).padStart(3, "0"),
        model: corridorChipModel(w),
        sub: distLabel(w),
        chipsHtml: systemChips(corridorChipModel(w), { includeYou: false }),
        rightHtml: w._n === 0 ? "origin" : `+${esc(w.leg_ly)} ly`,
        isCurrent: w.name.toLowerCase() === cur,
        extraClass: [w.cache_only ? "claim" : "", w._n === last ? "dest" : ""].filter(Boolean).join(" "),
        note: w._n === last ? `Destination — <b>${esc(c.to)}</b>. ${w.cache_only ? "Yours to record: re-scan and it syncs to EDSM." : ""}` : "",
      });
    })
    .join("");
  wireSystemClicks();
}

// Local claim-sweep: all YOUR systems within a radius of a focal point.
async function loadClaimNearby() {
  const centerRaw = $("#nearby-center").value.trim();
  const center = centerRaw || "current";
  const radius = pillGroupValue("#nearby-radius");
  store.set("nearby_center", centerRaw);
  $("#route-tiles").innerHTML = ""; $("#route-header").innerHTML = "";
  $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Sweeping your systems…</p>`;
  // Clear immediately, not just on failure — otherwise Save (never disabled
  // during the fetch) can save the PREVIOUS sweep while this one is in flight.
  routesState.nearby = null;
  $("#nearby-save").disabled = true;
  try {
    const r = await fetch(`/api/claim-nearby?center=${encodeURIComponent(center)}&radius=${radius}`);
    const body = await r.json();
    if (!r.ok) throw new Error(body.error || `error ${r.status}`);
    routesState.nearby = body;
  } catch (e) {
    $("#route-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">${esc(e.message)}</p>`;
    return;
  } finally {
    $("#nearby-save").disabled = !routesState.nearby;
  }
  renderNearby();
}
function renderNearby() {
  if (routesState.mode !== "nearby") return;
  $("#carrier-fuel").classList.add("hidden");
  const c = routesState.nearby;
  const list = $("#route-list");
  if (!c) {
    $("#route-tiles").innerHTML = "";
    $("#route-header").innerHTML = "";
    list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Leave the centre blank for your current system (or type one), pick a radius, and <strong>Sweep</strong> — every one of your systems in that bubble, with claim status, ordered as an efficient tour rather than a flat distance sort.</p>`;
    return;
  }
  const sys = (c.systems || []).map((s, i) => ({ ...s, _n: i }));
  const cur = currentSysLower();
  routeTiles([
    { k: c.total, u: "systems", cap: `within ${Math.round(c.radius)} ly of ${c.center}` },
    ...(c.to_claim == null ? [{ k: "—", u: "to claim", cap: "not checked against the community" }] : [
      { k: c.to_claim, u: "to claim", cap: "not in the community dump", hot: c.to_claim > 0 },
      { k: c.re_fly, u: "re-fly", cap: "need a honk in person", hot: c.re_fly > 0 },
      { k: c.total - c.to_claim, u: "known", cap: "already on the community DBs" },
    ]),
  ]);
  $("#route-header").innerHTML =
    `<div class="route-summary"><strong>${esc(c.center)}</strong> <span class="muted">· ${esc(c.total)} of your systems within ${Math.round(c.radius)} ly · efficient tour from ${esc(c.center)}</span></div>`;
  const filter = pillGroupValue("#nearby-filter");
  const shown = sys.filter((s) => {
    if (filter === "claim") return toClaim(s);
    if (filter === "refly") return toClaim(s) && !s.honked;
    if (filter === "captured") return toClaim(s) && s.honked;
    if (filter === "poi") return (s.poi_kinds || []).length;
    return true;
  });
  if (!shown.length) {
    list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">No systems match this filter.</p>`;
    return;
  }
  list.innerHTML = shown.map((s) => renderSystemRow({
    name: s.name, lead: String(s._n).padStart(3, "0"), model: corridorChipModel(s),
    sub: `${s.dist_from_center} ly from ${c.center}`,
    chipsHtml: systemChips(corridorChipModel(s), { includeYou: false }),
    rightHtml: s._n === 0 ? "start" : `+${esc(s.leg_ly)} ly`,
    extraClass: s.cache_only ? "claim" : "",
    isCurrent: s.name.toLowerCase() === cur,
  })).join("");
  wireSystemClicks();
}

// Live refresh: re-run whichever route view is showing so its claim/visited
// status and progress advance as you fly. Each sub-mode re-fetches the SAME
// thing it was built from (saved: the route file; corridor/planner: the same
// endpoint with the params the response echoes back — never whatever's currently
// typed in the box), so a jump can't silently re-plot to a different target. All
// three cross-reference your journals server-side, so a re-fetch picks up the
// system you just scanned. Nothing here builds a view that wasn't already up:
// with no route loaded / no corridor plotted / no sweep run, it's a no-op.
// New data is swapped in only on success, so the view never blanks to a
// "plotting…" placeholder on every jump.
async function refreshRoutesLive() {
  const mode = routesState.mode;
  const scrollTop = $("main").scrollTop;

  if (mode === "saved") {
    if (!routesState.current) return;
    let updated;
    try {
      // The tank drops with every carrier jump and the projection is computed
      // server-side against it, so the ledger has to refresh alongside the route.
      // Both are local reads — journal + your baseline, no network.
      if (routesState.current.carrier) await loadCarrierFuel();
      updated = await api(`/api/routes/${encodeURIComponent(routesState.current.file)}`);
    } catch { return; }
    if (routesState.mode !== "saved") return;  // user switched view mid-fetch
    routesState.current = updated;
    renderRoute();
    $("main").scrollTop = scrollTop;
    if (routesState.mapShown) drawRouteMap();
    return;
  }

  if (mode === "corridor") {
    const c = routesState.corridor;
    if (!c || !c.to) return;  // nothing plotted yet
    let updated;
    try {
      const r = await fetch(
        `/api/corridor?to=${encodeURIComponent(c.to)}&from=${encodeURIComponent(c.from || "Sol")}`);
      if (!r.ok) return;
      updated = await r.json();
    } catch { return; }
    if (routesState.mode !== "corridor") return;
    routesState.corridor = updated;
    $("#corridor-save").disabled = !updated;
    renderCorridor();
    $("main").scrollTop = scrollTop;
    return;
  }

  if (mode === "nearby") {
    const c = routesState.nearby;
    if (!c || !c.center) return;  // nothing swept yet
    let updated;
    try {
      const r = await fetch(
        `/api/claim-nearby?center=${encodeURIComponent(c.center)}&radius=${c.radius}`);
      if (!r.ok) return;
      updated = await r.json();
    } catch { return; }
    if (routesState.mode !== "nearby") return;
    routesState.nearby = updated;
    $("#nearby-save").disabled = !updated;
    renderNearby();
    $("main").scrollTop = scrollTop;
  }
}

function toggleRouteMap() {
  routesState.mapShown = !routesState.mapShown;
  const el = $("#route-map");
  el.classList.toggle("hidden", !routesState.mapShown);
  $("#route-plot").textContent = routesState.mapShown ? "Hide map" : "Plot on map";
  if (routesState.mapShown) drawRouteMap();
}

async function drawRouteMap() {
  const r = routesState.current;
  if (!r || !r.waypoints_list) return;
  const wps = r.waypoints_list.filter((w) => w.coords && w.coords[0] != null);
  const x = wps.map((w) => w.coords[0]);
  const z = wps.map((w) => w.coords[2]);
  const text = wps.map((w) => {
    const head = `<b>${esc(w.index + 1)}. ${esc(w.name)}</b><br>${esc(SWEEP_BADGE_LABEL[w.status] || w.status)}<br>`;
    // A carrier stop has no scan value to show — the leg and the fuel it cost
    // are what you're reading the map for.
    return head + (w.carrier
      ? `${fmtLy(w.carrier.distance)} ly leg · −${w.carrier.fuel_used} t`
        + `<br>reserve ${w.carrier.tritium_onboard.toLocaleString()} t`
        + (w.carrier.restock ? `<br>⛽ load ${w.carrier.restock_amount.toLocaleString()} t here` : "")
        + (w.carrier.icy_ring ? `<br>🧊 minable${w.carrier.pristine ? " · pristine" : ""}` : "")
      : `${creditsShort(w.value)} Cr`);
  });
  // Untouched stops pop orange; already-flown ones dim blue.
  const color = wps.map((w) => (w.status === "unvisited" ? "#ff8c1a" : "#4dd0e1"));

  const routeLine = {
    type: "scatter", mode: "lines+markers",
    x, y: z, text, hoverinfo: "text",
    line: { color: "#3a4a7a", width: 1 },
    marker: { size: 8, color, line: { color: "#0a0e1a", width: 0.5 } },
  };
  const start = {
    type: "scatter", mode: "markers+text",
    x: [x[0]], y: [z[0]], text: ["start"], textposition: "top center",
    textfont: { color: "#ffe000", size: 12 },
    marker: { size: 13, color: "#ffe000", symbol: "star" },
    hoverinfo: "skip",
  };
  const layout = {
    paper_bgcolor: "#0a0e1a", plot_bgcolor: "#0a0e1a",
    font: { color: "#d8e1f2" },
    margin: { l: 50, r: 30, t: 30, b: 50 },
    showlegend: false,
    title: { text: `${wps.length} waypoints · galactic plane (X–Z)`, font: { color: "#ff8c1a" } },
    xaxis: { title: "X (LY)", color: "#7a8aaf", gridcolor: "#2a3553" },
    yaxis: { title: "Z (LY)", color: "#7a8aaf", gridcolor: "#2a3553", scaleanchor: "x" },
  };
  try { await ensurePlotly(); } catch (e) { return plotlyFailed("#route-map", e); }
  Plotly.newPlot("route-map", [routeLine, start], layout, { responsive: true, displaylogo: false });
  $("#route-map").on("plotly_click", (d) => {
    const idx = d.points?.[0]?.pointNumber;
    if (idx == null) return;
    const wp = wps[idx];
    if (wp) showSystem(wp.name);
  });
}

// Typing, picking a result and Here only fill the centre in. Building can hit
// EDSM, so only the Build sweep button does that.
const centerInput = $("#sweep-center");
centerInput.addEventListener("input", () => renderCenterSearch(centerInput.value));
centerInput.addEventListener("change", loadSweepTiers);   // local files only
centerInput.addEventListener("focus", () => renderCenterSearch(centerInput.value));
centerInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === "Escape") hideCenterSearch();
});
$("#sweep-center-results").addEventListener("click", (e) => {
  const row = e.target.closest(".search-result");
  if (!row) return;
  centerInput.value = row.dataset.name;
  hideCenterSearch();
  loadSweepTiers();
});
// Close the results when clicking anywhere outside the centre field.
document.addEventListener("click", (e) => {
  if (!e.target.closest(".center-field")) hideCenterSearch();
});
$("#sweep-here").addEventListener("click", async () => {
  const cur = await currentSystemName();
  if (!cur) {
    sweepProgress("No current system detected yet — jump in-game or check the journal folder.", true);
    return;
  }
  centerInput.value = cur;
  hideCenterSearch();
  loadSweepTiers();
});

// --- upload coverage audit ---
const coverageState = { rows: [], running: false };

const COVERAGE_BADGE = {
  ok: ["good", "on Spansh"],
  partial: ["warn", "partial"],
  missing: ["high", "missing"],
  error: ["", "check failed"],
};

async function runCoverageAudit() {
  if (coverageState.running) return;
  coverageState.running = true;
  coverageState.rows = [];
  const btn = $("#coverage-run");
  const prog = $("#coverage-progress");
  btn.disabled = true;
  const limit = 20;
  let offset = 0;
  let total = null;
  try {
    do {
      prog.textContent = total != null ? `Checking Spansh… ${offset}/${total}` : "Starting…";
      // Explicit "Run coverage audit" button — carries network intent.
      const r = await api(`/api/coverage?offset=${offset}&limit=${limit}&fetch=1`);
      total = r.total;
      coverageState.rows.push(...r.systems);
      renderCoverage();
      offset += r.count;
      if (r.done || r.count === 0) break;
    } while (true);
    prog.textContent = `Done — audited ${coverageState.rows.length} first-discovery systems.`;
  } catch (e) {
    prog.textContent = `Error: ${e.message}`;
  } finally {
    coverageState.running = false;
    btn.disabled = false;
  }
}

function renderCoverage() {
  const rows = coverageState.rows;
  const gapsOnly = $("#coverage-gaps-only").checked;
  const counts = { ok: 0, partial: 0, missing: 0, error: 0 };
  let bodiesMissing = 0;
  rows.forEach((s) => {
    counts[s.status] = (counts[s.status] || 0) + 1;
    if (s.status === "missing") bodiesMissing += s.scanned;
    else if (s.status === "partial") bodiesMissing += Math.max(0, s.scanned - (s.spansh_bodies || 0));
  });
  $("#coverage-summary").innerHTML = rows.length
    ? `<div class="coverage-stats">
         <span class="tag good">${esc(counts.ok)} on Spansh</span>
         <span class="tag warn">${esc(counts.partial)} partial</span>
         <span class="tag high">${esc(counts.missing)} missing</span>
         ${counts.error ? `<span class="tag">${esc(counts.error)} check failed</span>` : ""}
         <span class="muted">· ~${bodiesMissing.toLocaleString()} of your scanned bodies never reached Spansh</span>
       </div>`
    : "";

  const shown = rows.filter((s) => !gapsOnly || s.status === "missing" || s.status === "partial");
  const list = $("#coverage-list");
  if (!rows.length) {
    list.innerHTML = "";
    return;
  }
  if (!shown.length) {
    list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">No gaps in what's been checked — everything you scanned is on Spansh. 🎉</p>`;
    return;
  }
  list.innerHTML = shown
    .map((s) => {
      const [cls, label] = COVERAGE_BADGE[s.status] || ["", s.status];
      const dist = distLabel(s);
      const detail = s.status === "ok"
        ? `${esc(s.spansh_bodies)} bodies on Spansh`
        : `you scanned <strong>${esc(s.scanned)}</strong> · Spansh has ${esc(s.spansh_bodies ?? "?")}`;
      return `<div class="row coverage-row ${s.status === "missing" ? "row-missing" : ""}">
        <span class="tag ${esc(cls)}">${esc(label)}</span>
        <span class="system" data-system="${esc(s.name)}">${esc(s.name)}</span>
        <span class="sweep-meta">${detail}</span>
        <span class="muted coverage-dist">${esc(dist)}</span>
      </div>`;
    })
    .join("");
  wireSystemClicks();
}

$("#coverage-run").addEventListener("click", runCoverageAudit);
$("#coverage-gaps-only").addEventListener("change", renderCoverage);

// --- system info page ---
let sysinfoState = { name: null, journal: null, online: null };
let sysinfoWired = false;

async function activateSystemTab() {
  if (!sweepState.centerOptions) await loadCenterOptions();
  if (sysinfoWired) return;
  sysinfoWired = true;
  const input = $("#sysinfo-search");
  const box = $("#sysinfo-results");
  const render = () => {
    const q = input.value.trim().toLowerCase();
    const opts = sweepState.centerOptions || [];
    if (!q) { box.classList.add("hidden"); return; }
    const m = firstMatches(opts, q);
    box.innerHTML = m.length
      ? m.map((o) => `<div class="search-result" data-name="${esc(o.name)}"><span class="sr-name">${esc(o.name)}</span><span class="sr-meta">${o.visited ? "✓ visited" : o.source === "lore" ? "lore" : ""}</span></div>`).join("")
      : `<div class="search-empty">No match in your systems — press Enter to look it up online.</div>`;
    box.classList.remove("hidden");
  };
  input.addEventListener("input", render);
  input.addEventListener("focus", render);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { box.classList.add("hidden"); loadSystemInfo(input.value.trim()); }
    else if (e.key === "Escape") box.classList.add("hidden");
  });
  box.addEventListener("click", (e) => {
    const r = e.target.closest(".search-result");
    if (!r) return;
    input.value = r.dataset.name;
    box.classList.add("hidden");
    loadSystemInfo(r.dataset.name);
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#tab-system .center-field")) box.classList.add("hidden");
  });
  $("#sysinfo-here").addEventListener("click", async () => {
    const cur = await currentSystemName();
    if (!cur) { $("#sysinfo-header").innerHTML = `<p class="muted">No current system detected yet.</p>`; return; }
    input.value = cur;
    box.classList.add("hidden");
    loadSystemInfo(cur);
  });
  $("#sysinfo-online").addEventListener("click", loadSystemOnline);
  $("#sysinfo-export-open").addEventListener("click", openResourceExport);
  $("#sysinfo-export-close").addEventListener("click", () => { if (pxCanLeave()) closeResourceExport(); });
  initPictureMarker();
  $("#sysinfo-export-detail").addEventListener("change", drawResourceExport);
  $("#sysinfo-export-deposits").addEventListener("change", (e) => {
    const id = e.target.dataset.sxDeposit;
    if (!id) return;
    if (e.target.checked) resourceExport.picked.add(id); else resourceExport.picked.delete(id);
    drawResourceExport();
  });
  $("#sysinfo-export-sections").addEventListener("change", (e) => {
    const k = e.target.dataset.sxSection;
    if (!k) return;
    if (e.target.checked) resourceExport.sections.add(k); else resourceExport.sections.delete(k);
    drawResourceExport();
  });
  $("#sysinfo-export-notes form").addEventListener("submit", (e) => {
    e.preventDefault();
    const text = $("#sysinfo-export-note-text").value.trim();
    if (text) saveBodyNote($("#sysinfo-export-note-body").value, text);
  });
  $("#sysinfo-export-note-list").addEventListener("click", (e) => {
    const { sxNoteEdit, sxNoteRemove } = e.target.dataset;
    if (sxNoteRemove) saveBodyNote(sxNoteRemove, "");
    if (sxNoteEdit) {
      $("#sysinfo-export-note-body").value = sxNoteEdit;
      $("#sysinfo-export-note-text").value = resourceExport.notes[sxNoteEdit];
      $("#sysinfo-export-note-text").focus();
    }
  });
  $("#sysinfo-export-save").addEventListener("click", () => saveResourceExport(true));
  $("#sysinfo-export-picture").addEventListener("click", () => saveResourceExport(false));
}

async function loadSystemInfo(name) {
  if (!name) return;
  if (name !== sysinfoState.name) { closeResourceExport(); $("#sysinfo-export-open").disabled = true; }
  sysinfoState = { name, journal: null, online: null };
  $("#sysinfo-online").disabled = false;
  $("#sysinfo-online").textContent = "Pull EDSM & Spansh";
  $("#sysinfo-header").innerHTML = `<h3>${esc(name)} ${copyBtnHtml(name)}</h3><p class="muted">Loading your journal…</p>`;
  $("#sysinfo-bodies").innerHTML = "";
  $("#sysinfo-signals").innerHTML = "";
  BodyGlobe.show(null);
  try {
    const rec = await api(`/api/system/${encodeURIComponent(name)}`);
    sysinfoState.journal = rec && !rec.error ? rec : null;
  } catch { sysinfoState.journal = null; }
  renderSystemInfo();
}

// Live refresh: re-pull the local journal for the system on screen (no online
// call) so scans/mapping/footfall update as you work it. Keeps any EDSM/Spansh
// data you already pulled.
async function refreshSystemLive() {
  if (!sysinfoState.name) return;
  try {
    const rec = await api(`/api/system/${encodeURIComponent(sysinfoState.name)}`);
    sysinfoState.journal = rec && !rec.error ? rec : null;
  } catch {
    return;
  }
  renderSystemInfo();
}

async function loadSystemOnline() {
  if (!sysinfoState.name) return;
  const btn = $("#sysinfo-online");
  btn.disabled = true;
  btn.textContent = "Pulling…";
  try {
    // Explicit "Pull / Refresh online" button — carries network intent.
    const sp = await api(
      `/api/spansh/system/${encodeURIComponent(sysinfoState.name)}?fetch=1`
    );
    sysinfoState.online = sp || { found: false };
  } catch {
    sysinfoState.online = { found: false, error: "request failed" };
  }
  btn.textContent = "Refresh online";
  btn.disabled = false;
  renderSystemInfo();
}

// Natural (numeric-aware) name sort: "...c20-8 2" sorts before
// "...c20-8 10" — a plain string sort would put "10" first.
function bodyNameCompare(a, b) {
  return (a.name || "").localeCompare(b.name || "", undefined, { numeric: true, sensitivity: "base" });
}

// Nest rows under their real journal parent (star/planet), skipping
// barycentre entries in the parents chain the same way the system map does
// — otherwise two bodies orbiting a shared barycentre (an orbital pair) each
// look like orphaned root-level bodies. Distance-from-arrival is NOT the
// sort key: a barycentre pair's two members can have very different
// distances despite being the "same" orbital slot, which is what made the
// old distance-sorted list read as scattered. Once nested, each sibling
// group sorts by name — "1, 1 a, 1 b, 2" reads as the sequence it actually
// is, where distance-sort could show it in either direction.
function hierarchicalBodyRows(rows) {
  const byId = new Map();
  rows.forEach((r) => { if (r.j && r.j.id != null) byId.set(r.j.id, r); });
  const resolveParentId = (r) => {
    const parents = (r.j && r.j.parents) || [];
    for (const p of parents) {
      const type = Object.keys(p)[0], id = p[type];
      if (type !== "Null" && byId.has(id)) return id;
    }
    return null;
  };
  const childrenOf = new Map();
  rows.forEach((r) => {
    const key = resolveParentId(r) ?? "root";
    if (!childrenOf.has(key)) childrenOf.set(key, []);
    childrenOf.get(key).push(r);
  });
  const out = [];
  const walk = (r, depth) => {
    out.push({ ...r, _depth: depth });
    const kids = (r.j && r.j.id != null ? childrenOf.get(r.j.id) : null) || [];
    kids.slice().sort(bodyNameCompare).forEach((k) => walk(k, depth + 1));
  };
  (childrenOf.get("root") || []).slice().sort(bodyNameCompare).forEach((r) => walk(r, 0));
  return out;
}

// Merge journal bodies with online bodies, keyed by name (case-insensitive).
function mergeSystemBodies() {
  const byName = new Map();
  const key = (n) => (n || "").toLowerCase();
  const jbodies = sysinfoState.journal ? Object.values(sysinfoState.journal.bodies || {}) : [];
  jbodies.forEach((b) => {
    byName.set(key(b.name), {
      name: b.name,
      type: b.star_type || b.planet_class || null,
      distance: b.distance_ls,
      terraform: b.terraform,
      j: b,
    });
  });
  const obodies = (sysinfoState.online && sysinfoState.online.found) ? (sysinfoState.online.bodies || []) : [];
  obodies.forEach((b) => {
    const k = key(b.name);
    const row = byName.get(k) || { name: b.name };
    row.type = row.type || b.subtype;
    row.distance = row.distance != null ? row.distance : b.dist_to_arrival;
    row.terraform = row.terraform || b.terraform;
    row.o = b;
    byName.set(k, row);
  });
  return hierarchicalBodyRows(Array.from(byName.values()));
}

// Extreme surface temperature on a landable body — a suit/SRV survival
// hazard worth flagging where you'd actually set foot, not on gas giants or
// bodies you can't land on anyway.
const EXTREME_COLD_K = 150;
const EXTREME_HOT_K = 800;
function bodyTempWarningChip(landable, temp) {
  if (!landable || temp == null) return "";
  if (temp <= EXTREME_COLD_K) {
    return `<span class="tag warn" title="${Math.round(temp)} K surface — extreme cold">❄ extreme cold</span>`;
  }
  if (temp >= EXTREME_HOT_K) {
    return `<span class="tag high" title="${Math.round(temp)} K surface — extreme heat">🔥 extreme heat</span>`;
  }
  return "";
}

function bodyStatusChips(row) {
  const chips = [];
  const j = row.j, o = row.o;
  const temp = (j && j.temperature) || (o && o.temperature);
  if (j) {
    if (firstDiscoveredByYou(j)) chips.push(`<span class="tag good">★ 1st disc</span>`);
    else chips.push(`<span class="tag">scanned</span>`);
    if (j.mapped) chips.push(j.was_mapped === false ? `<span class="tag good">★ 1st mapped</span>` : `<span class="tag">mapped</span>`);
    if (j.footfall) chips.push(`<span class="tag good">👣 footfall</span>`);
    if (j.landable) chips.push(`<span class="tag">landable</span>`);
    const tw1 = bodyTempWarningChip(j.landable, temp);
    if (tw1) chips.push(tw1);
  } else if (o) {
    chips.push(`<span class="tag muted-tag">not scanned by you</span>`);
    if (o.landable) chips.push(`<span class="tag">landable</span>`);
    if (o.mine) chips.push(`<span class="tag good" title="EDSM credits you">★ yours</span>`);
    const tw2 = bodyTempWarningChip(o.landable, temp);
    if (tw2) chips.push(tw2);
  }
  return chips.join(" ");
}

// The journal's Scan "Rings" array holds true planetary/stellar rings AND
// asteroid belts together, told apart only by name ("X A Ring" vs "X A
// Belt") since a belt's `class` is an ordinary composition class exactly
// like a real ring's — same convention rarity_detectors.py uses server-side.
// Spansh's `o.rings`/`o.ring_classes` are already true-rings-only (Spansh
// separates belts on its end), so only the journal side needs filtering.
function trueRingsOf(j) {
  return ((j && j.rings) || []).filter((r) => !/belt/i.test(`${r.class || ""} ${r.name || ""}`));
}

function bodySignalChips(row) {
  const chips = [];
  const j = row.j, o = row.o;
  const bio = (o && o.bio) || (j && j.biological_count) || 0;
  const geo = (o && o.geo) || (j && j.geological_count) || 0;
  if (bio) chips.push(`<span class="tag high">✿ ${esc(bio)} bio</span>`);
  if (geo) chips.push(`<span class="tag">⛰ ${esc(geo)} geo</span>`);
  // Non-bio/geo surface signals (Thargoid/Guardian/Human/mining hotspots), from
  // journal FSS/DSS and/or Spansh — non-human ones flagged red, rest amber.
  const other = { ...((j && j.other_signals) || {}), ...((o && o.other_signals) || {}) };
  for (const [k, v] of Object.entries(other)) {
    const nonhuman = /thargoid|guardian/i.test(k);
    chips.push(`<span class="tag ${nonhuman ? "high" : "warn"}">${nonhuman ? "☣ " : ""}${esc(k)} ${esc(v)}</span>`);
  }
  const jRings = trueRingsOf(j);
  const rings = j ? jRings.length : ((o && o.rings) || 0);
  if (rings) {
    const cls = j ? jRings.map((r) => r.class).filter(Boolean) : (o && o.ring_classes) || [];
    // Collapse duplicate ring classes into "Class ×N".
    const counts = {};
    cls.forEach((c) => { counts[c] = (counts[c] || 0) + 1; });
    const label = Object.keys(counts).length
      ? Object.entries(counts).map(([c, n]) => n > 1 ? `${c} ×${n}` : c).join(", ")
      : `${rings}`;
    const reserve = j && j.reserve_level ? ` — ${RESERVE_LABEL[j.reserve_level] || j.reserve_level}` : "";
    chips.push(`<span class="tag ring-tag" title="${esc(rings)} ring${rings > 1 ? "s" : ""}${esc(reserve)}">◍ ${esc(label)}${esc(reserve)}</span>`);
  }
  // Rhino-era planetary mining locations (DSS "$PlanetaryMiningLocation_Name;"
  // signal) — split out of other_signals into its own chip so it doesn't read
  // like a Human/Thargoid surface signature.
  const mining = (o && o.mining_locations) || (j && j.mining_location_count) || 0;
  if (mining) chips.push(`<span class="tag mining-tag" title="${esc(mining)} planetary mining locations">⛏ ${esc(mining)}</span>`);
  return chips.join(" ");
}

// Journal's Scan.ReserveLevel, only ever present on ringed bodies.
const RESERVE_LABEL = {
  PristineResources: "Pristine", MajorResources: "Major", CommonResources: "Common",
  LowResources: "Low", DepletedResources: "Depleted",
};

// Per-genus biology progress from ScanOrganic (Log/Sample/Analyse).
function bodyBioDetail(row) {
  const j = row.j;
  const organic = (j && j.organic) || {};
  const detected = (j && j.genera_present) || [];
  const names = new Set([...Object.keys(organic), ...detected]);
  if (!names.size) {
    const online = (row.o && row.o.genuses) || [];
    return online.length ? `<div class="body-bio"><span class="genera">Spansh genera: ${esc(online.join(", "))}</span></div>` : "";
  }
  const chips = Array.from(names).map((g) => {
    const p = organic[g];
    if (p && p.analyse > 0) return `<span class="tag good" title="analysed">✓ ${esc(g)}</span>`;
    if (p && (p.sample > 0 || p.log > 0)) return `<span class="tag warn" title="Log/Sample — not analysed">◐ ${esc(g)}</span>`;
    return `<span class="tag muted-tag" title="detected, not sampled">${esc(g)}</span>`;
  });
  return `<div class="body-bio">${chips.join(" ")}</div>`;
}

const AU_M = 1.495978707e11;
const SOLAR_RADIUS_M = 6.957e8;

// Orbital geometry line: semi-major axis · period · eccentricity — planets,
// moons, and companion stars all carry these (only the primary star doesn't).
function bodyOrbital(row) {
  const j = row.j;
  if (!j || j.semi_major == null) return "";
  const bits = [];
  const au = j.semi_major / AU_M;
  bits.push(`${au >= 0.01 ? au.toFixed(2) : (j.semi_major / 1000).toFixed(0) + " km"}${au >= 0.01 ? " AU" : ""}`);
  if (j.orbital_period != null) {
    const days = j.orbital_period / 86400;
    bits.push(days >= 1 ? `${days.toFixed(1)}d orbit` : `${(days * 24).toFixed(1)}h orbit`);
  }
  if (j.eccentricity != null && j.eccentricity >= 0.02) bits.push(`e ${j.eccentricity.toFixed(2)}`);
  return bits.length ? `<span class="body-orbit" title="Orbital geometry">${esc(bits.join(" · "))}</span>` : "";
}

// Star-only vitals: mass and radius in solar units (StellarMass/Radius from Scan).
function bodyStellar(row) {
  const j = row.j, o = row.o;
  if (!j && !o) return "";
  const isStar = (j && j.star_type) || (o && o.star_type);
  if (!isStar) return "";
  const bits = [];
  const mass = (j && j.mass_em) || (o && o.solar_masses);
  if (mass != null) bits.push(`${mass.toFixed(2)} M☉`);
  const radius = j && j.radius != null ? j.radius / SOLAR_RADIUS_M : (o && o.solar_radius != null ? o.solar_radius : null);
  if (radius != null) bits.push(`${radius.toFixed(2)} R☉`);
  return bits.length ? `<span class="body-stellar" title="Stellar mass / radius">${esc(bits.join(" · "))}</span>` : "";
}

// Physical descriptors line: atmosphere · volcanism · gravity · temperature ·
// pressure · orbital geometry · stellar vitals (stars) · top raw material.
function bodyPhysical(row) {
  const j = row.j, o = row.o;
  const bits = [];
  const atmo = (j && j.atmosphere) || (o && o.atmosphere);
  if (atmo && atmo !== "None" && atmo !== "no atmosphere") bits.push(atmo);
  const volc = (j && j.volcanism) || (o && o.volcanism);
  if (volc && !/no /i.test(volc)) bits.push(volc.replace(/ volcanism/i, "").trim());
  let g = j && j.gravity != null ? j.gravity / 9.80665 : (o && o.gravity != null ? o.gravity : null);
  if (g != null) bits.push(`${g.toFixed(2)} g`);
  const t = (j && j.temperature) || (o && o.temperature);
  if (t != null) bits.push(`${Math.round(t)} K`);
  const pr = (j && j.surface_pressure) || (o && o.surface_pressure);
  if (pr != null && pr > 0) {
    const atm = pr / 101325;
    bits.push(`${esc(atm >= 0.01 ? atm.toFixed(2) : atm.toExponential(1))} atm`);
  }
  const stellar = bodyStellar(row);
  if (stellar) bits.push(stellar);
  const orbit = bodyOrbital(row);
  if (orbit) bits.push(orbit);
  // Highest-grade raw material in the body's known composition (from the Scan
  // event's Materials[] — exact, not a guess) — the top end of what a
  // geological structure or harvestable organism here would actually yield.
  const mats = (j && j.materials) || [];
  const topMat = mats.filter((m) => m.grade)
    .sort((a, b) => (b.grade - a.grade) || ((b.percent || 0) - (a.percent || 0)))[0];
  if (topMat) {
    const label = topMat.name.charAt(0).toUpperCase() + topMat.name.slice(1);
    bits.push(`<span title="Highest-grade material in this body's composition">${esc(label)} (G${esc(topMat.grade)})</span>`);
  }
  return bits.length ? `<div class="body-phys muted">${bits.join(" · ")}</div>` : "";
}

// Rarity chips (rarity_detectors.detect_body, run per-body server-side) and
// the wanderer/eccentric-orbit anomaly flag (orbits.odd_orbits) — the same two
// channels the system-level boxes summarize, surfaced on the body itself.
function bodyRarityChips(row) {
  const j = row.j;
  if (!j) return "";
  const chips = [];
  const rarity = j.rarity || [];
  if (rarity.length) {
    const title = rarity.map((f) => f.detail).join("\n");
    chips.push(`<span class="tag rarity-tag" title="${esc(title)}">✦ ${esc(rarity[0].detail)}${rarity.length > 1 ? ` +${rarity.length - 1}` : ""}</span>`);
  }
  if (j.anomaly) {
    chips.push(`<span class="tag high" title="${esc(j.anomaly.detail)}">◈ ${esc(j.anomaly.kind)}</span>`);
  }
  return chips.join(" ");
}

// Journal-derived summary grid for the system on screen.
function sysSummaryHtml(rec, rows, online) {
  const totalScan = rows.reduce((a, r) => a + ((r.o && r.o.scan_value) || 0), 0);
  const totalMap = rows.reduce((a, r) => a + ((r.o && r.o.mapping_value) || 0), 0);
  const estCr = totalScan + totalMap;
  const kv = [];
  const push = (k, v) => kv.push(`<div class="k">${k}</div><div class="v">${v}</div>`);
  { const d = rowDistance(rec); push(`Distance from ${esc(frameLabel())}`, d != null ? `${esc(fmt(d, 2))} LY` : "—"); }
  push("Visits", `${esc(rec.visits || 0)}${rec.first_seen ? ` · first ${esc(tsShort(rec.first_seen))}` : ""}${rec.last_seen ? ` · last ${esc(tsShort(rec.last_seen))}` : ""}`);
  push("FSS", rec.fully_fss ? "✓ all bodies found" : rec.honked ? `${(rec.fss_progress * 100).toFixed(0)}% honked` : "not honked");
  push("First discovery", rec.first_discovery === true ? "★ first commander on record" : rec.first_discovery === false ? "already known on arrival" : "— (pre-Odyssey log)");
  push("Bodies", `${esc(rec.scanned_bodies ? _uniqBodyCount(rec) : 0)} scanned / ${esc(rec.body_count || "?")} total`);
  push("Biology", rec.bio_total ? `${esc(rec.bio_analysed)}/${esc(rec.bio_total)} genera analysed${rec.bio_total === rec.bio_analysed ? " ✓" : ""}` : "none recorded");
  if (rec.star_types && rec.star_types.length) push("Star types", Array.from(new Set(rec.star_types)).join(", "));
  if (rec.neutron_count || rec.black_hole_count) push("Neutron / black hole", `${esc(rec.neutron_count)} / ${esc(rec.black_hole_count)}`);
  if (rec.earthlike_count || rec.ammonia_count) push("Earth-like / Ammonia", `${esc(rec.earthlike_count)} / ${esc(rec.ammonia_count)}`);
  const nb = rec.notables || {};
  if (nb.hotspots && nb.hotspots.length) push("Ring hotspots", nb.hotspots.map((h) => `<span class="tag warn">◆ ${esc(h)}</span>`).join(" "));
  const nflags = [];
  if (nb.thargoid) nflags.push(`<span class="tag high">☣ Thargoid</span>`);
  if (nb.guardian) nflags.push(`<span class="tag high">◈ Guardian</span>`);
  if (nb.phenomena) nflags.push(`<span class="tag high">✦ Stellar phenomena</span>`);
  if (nflags.length) push("Non-human / phenomena", nflags.join(" "));
  if (online && online.found) push("Spansh", `${esc(online.recorded)}/${esc(online.body_count ?? "?")} bodies recorded${online.my_discoveries ? ` · ★ ${esc(online.my_discoveries)} first-logged by you` : ""}${estCr ? ` · est. ${estCr.toLocaleString()} CR full scan+map` : ""}`);
  return `<div class="kv sysinfo-kv">${kv.join("")}</div>`;
}

function _uniqBodyCount(rec) {
  const seen = new Set();
  (rec.scanned_bodies || []).forEach((b) => seen.add(b.body_id != null ? b.body_id : b.body_name));
  return seen.size;
}

// --- Signals in system -------------------------------------------------------
// Everything recorded in a system besides its bodies, as collapsible groups
// that each use the full panel width. Shared by the System Info tab + modal.

const LANDMARK_ICONS = {
  nav_beacon: "⚑", tourist_beacon: "⚑", beacon: "⚑",
  listening_post: "📡", generation_ship: "🛸",
  stellar_phenomena: "✦", wreckage: "✵", crash: "✵",
};

// Display order. `pin` groups lead the page whatever kind of system it is;
// `shut` groups start closed (long, and stale within days).
const SIG_GROUPS = [
  { key: "anomaly", icon: "☣", title: "Anomalies & non-human", pin: true },
  { key: "stations", icon: "⌂", title: "Stations & installations" },
  { key: "construction", icon: "⚒", title: "Construction sites" },
  { key: "combat", icon: "⚔", title: "Conflict zones & resource sites" },
  { key: "carriers", icon: "⬢", title: "Carriers", shut: true },
  { key: "surface", icon: "✵", title: "Surface sites" },
  { key: "landmarks", icon: "⚑", title: "Landmarks & phenomena" },
  { key: "codex", icon: "▤", title: "Codex" },
  { key: "uss", icon: "◌", title: "Signal sources", shut: true },
  { key: "other", icon: "◍", title: "Other signals" },
];
const SIG_CATEGORY_GROUP = {
  anomaly: "anomaly", non_human: "anomaly", codex: "anomaly", ancient_probe: "anomaly",
  station: "stations", installation: "stations", megaship: "stations",
  construction: "construction", combat: "combat", res: "combat",
  carrier: "carriers", uss: "uss", hge: "uss",
};
const SIG_OPEN_LIMIT = 12;  // a group longer than this starts closed

const sigDay = (ts) => (ts ? String(ts).slice(0, 10) : "");
const sigLater = (a, b) => ((a || "") > (b || "") ? a : b) || null;
const sigByRecent = (a, b) => (b.last || "").localeCompare(a.last || "") || a.name.localeCompare(b.name);
const sigByName = (a, b) => a.name.localeCompare(b.name);

// Carriers report either their full name ("THE TEAPOT N4N-P5P") or the
// bare ID, depending on when they were scanned; squadron carriers do the same
// with "NAME | ID". Key on the trailing ID so both collapse to one entry.
function sigCarrierId(name) {
  const t = (name || "").trim();
  const m = t.match(/([A-Z0-9]{3}-[A-Z0-9]{3})$/i) || t.match(/\|\s*([A-Z0-9]{2,6})$/i)
    || t.match(/^([A-Z0-9]{2,6})$/i);
  return (m ? m[1] : t).toUpperCase();
}

// Sort a system record into the groups above: {groupKey: [entry]}. An entry is
// {name, meta, last, n, cls, url, sub}: `n` = times logged, `sub` = child lines.
// Plain text throughout; sigEntryHtml does the escaping.
function systemSignalGroups(rec) {
  const maps = {};
  const add = (group, key, e) => {
    const m = (maps[group] ||= new Map());
    const old = m.get(key);
    if (!old) { m.set(key, { meta: "", last: null, n: 1, cls: "", ...e }); return; }
    old.n += e.n || 1;
    old.last = sigLater(old.last, e.last);
    if (e.name.length > old.name.length) old.name = e.name;  // the fuller carrier name
    if (e.sub) old.sub = (old.sub || []).concat(e.sub);
    if (e.rank != null) old.rank = Math.min(old.rank ?? e.rank, e.rank);
  };

  // Community catalogue first (Canonn/GEC: known to exist), so your own
  // sightings of the same landmark merge into its entry.
  const poiIcon = { guardian: "◈", thargoid: "☣", tourist_beacon: "⚑", listening_post: "📡", scenic: "✦" };
  const landmarkKey = (name) => (name || "").trim().toLowerCase();
  (rec.canonn_sites || []).forEach((s) => {
    const key = landmarkKey(s.label);
    if (maps.landmarks?.has(key)) return;
    add("landmarks", key, {
      name: s.label || "?", icon: poiIcon[s.kind] || "◍", url: s.url || null, n: 0,
      meta: [POI_LABEL[s.kind] || s.kind, s.category, s.body, "catalogued"].filter(Boolean).join(" · "),
      cls: s.rare ? "sig-hot" : "",
    });
  });

  (rec.signals || []).forEach((s) => {
    const raw = s.signal_name || "";
    const last = s.last_seen || s.timestamp || null;
    const n = s.times_seen || 1;
    if (s.category in LANDMARK_ICONS) {
      const name = raw || s.label;
      add("landmarks", landmarkKey(name), {
        name, icon: LANDMARK_ICONS[s.category], meta: name === s.label ? "" : s.label, last, n });
      return;
    }
    const group = SIG_CATEGORY_GROUP[s.category] || "other";
    if (group === "carriers") {
      const squadron = s.label === "Squadron Carrier";
      add(group, sigCarrierId(raw), {
        name: raw || s.label, last, n,
        meta: s.my_carrier ? "Your carrier" : s.carrier_of ? `${s.carrier_tracked ? "★ " : ""}${s.carrier_of}'s carrier` : s.my_squadron ? `Your squadron${squadron ? "'s carrier" : ""}` : s.label,
        cls: s.my_carrier ? "sig-mine" : s.carrier_tracked ? "sig-tracked" : s.my_squadron || s.carrier_of ? "sig-squad" : "",
        rank: s.my_carrier ? 0 : s.carrier_tracked ? 1 : s.carrier_of || s.my_squadron ? 2 : squadron ? 3 : 4,
      });
      return;
    }
    // USS names are raw "$USS_…" ids; the label is the readable grade.
    const name = group === "uss" || !raw || raw.startsWith("$") ? (s.label || s.signal_type || "?")
      : group === "construction" ? raw.replace(/^(planetary|orbital) construction site:\s*/i, "") : raw;
    const kind = group === "construction" ? (/^orbital/i.test(raw) ? "Orbital" : "Planetary") : s.label;
    add(group, `${s.category}|${name}`, {
      name, last, n, cls: group === "anomaly" ? "sig-hot" : "",
      meta: [name === kind || name.startsWith(`${kind} [`) ? "" : kind, s.threat ? `threat ${s.threat}` : "", s.detail].filter(Boolean).join(" · "),
    });
  });

  // USS actually dropped into. Only Thargoid/anomaly ones are pinned; combat
  // aftermath and mission targets are ordinary signal sources.
  (rec.investigated_uss || []).forEach((u) => {
    const hot = /NonHuman|Anomaly/.test(u.uss_type || "");
    const name = u.label || u.uss_type || "USS";
    add(hot ? "anomaly" : "uss", `visited|${name}|${u.threat}`, {
      name, last: u.timestamp, cls: hot ? "sig-hot" : "",
      meta: ["you dropped in", u.threat != null ? `threat ${u.threat}` : ""].filter(Boolean).join(" · "),
    });
  });
  if (rec.unresolved_uss) add("uss", "unresolved", { name: `${rec.unresolved_uss} unresolved`, meta: "detected, never dropped into" });

  (rec.alien_materials || []).forEach((m) => {
    const label = m.label || m.name || "?";
    add("anomaly", `mat|${m.kind}|${label}`, {
      name: label, meta: `${m.kind || "alien"} material collected`, n: m.count || 1, last: m.timestamp, cls: "sig-hot" });
  });
  Object.values(rec.bodies || {}).forEach((b) => {
    const kinds = Object.entries(b.other_signals || {}).filter(([k]) => /thargoid|guardian/i.test(k));
    if (kinds.length) add("anomaly", `body|${b.name}`, {
      name: kinds.map(([k, v]) => `${k} ×${v}`).join(", "), meta: `surface signature · ${b.name || "?"}`, cls: "sig-hot" });
  });

  // Landed sites: one entry per body + kind of site, coordinates inside.
  (rec.surface_pois || []).forEach((p) => {
    const body = p.body || "?";
    const short = rec.name && body.startsWith(rec.name + " ") ? body.slice(rec.name.length + 1) : body;
    // "[Threat&NBSP;1]" is how the game itself writes it to the journal.
    const label = (p.label || "site").replace(/&nbsp;/gi, " ").replace(/\s*\[([^\]]+)\]/, " · $1");
    const last = p.last_seen || p.timestamp || null;
    const hot = p.kind !== "site";
    add(hot ? "anomaly" : "surface", `${body}|${label}`, {
      name: `${short}: ${label}`, last, cls: hot ? "sig-hot" : "", meta: "landed", body,
      sub: [{ text: p.lat != null && p.lon != null ? `${p.lat.toFixed(2)}, ${p.lon.toFixed(2)}` : "no coordinates", last }],
    });
  });

  // The same codex entry re-fires per object scanned: twelve obelisks are one
  // entry, not twelve sites.
  (rec.codex || []).forEach((c) => add("codex", `${c.name}|${c.category}`, {
    name: c.name || "?", meta: [c.is_new ? "NEW" : "", c.category].filter(Boolean).join(" · "), last: c.timestamp }));

  const out = {};
  for (const { key } of SIG_GROUPS) {
    if (!maps[key]) continue;
    const sort = key === "carriers" ? (a, b) => a.rank - b.rank || sigByRecent(a, b)
      : key === "combat" || key === "uss" || key === "anomaly" ? sigByRecent : sigByName;
    out[key] = [...maps[key].values()].sort(sort);
  }
  return out;
}

// Groups and sites you opened or closed yourself. A live refresh rebuilds the
// panel on every journal event, which would otherwise undo it each time.
const sigToggled = new Map();
document.addEventListener("click", (e) => {
  const d = e.target.closest?.("summary")?.parentElement;
  if (d?.dataset.sigKey) sigToggled.set(d.dataset.sigKey, !d.open);  // fires before the toggle
});
const sigOpenAttr = (key, byDefault) => ((sigToggled.has(key) ? sigToggled.get(key) : byDefault) ? " open" : "");

function sigEntryHtml(e, system) {
  const count = e.n > 1 ? ` <span class="sig-n" title="${e.sub ? `${esc(e.n)} separate spots` : `Logged ${esc(e.n)} times`}">×${esc(e.n)}</span>` : "";
  const name = e.url
    ? `<a class="poi-outlink" href="${esc(e.url)}" target="_blank" rel="noopener" title="Open on the source catalogue">🌌 ${esc(e.name)}</a>`
    : `${e.icon ? `${esc(e.icon)} ` : ""}${esc(e.name)}`;
  const last = e.last ? `<span title="Last seen ${esc(tsShort(e.last))} UTC">${esc(sigDay(e.last))}</span>` : "";
  const meta = [e.meta ? esc(e.meta) : "", last].filter(Boolean).join(" · ");
  const head = `<span class="sig-name">${name}${count}</span><span class="sig-meta">${meta}</span>`;
  if (!e.sub) return `<div class="sig-item ${e.cls}">${head}</div>`;
  const key = `site|${system}|${e.name}`;
  return `<details class="sig-item sig-site ${e.cls}" data-sig-key="${esc(key)}"${sigOpenAttr(key, false)}>` +
    `<summary>${head}</summary>` +
    e.sub.map((s) => `<div class="sig-spot"><span class="poi-coords" title="Latitude, longitude">${esc(s.text)}</span> <span class="muted">${esc(sigDay(s.last))}</span></div>`).join("") +
    `</details>`;
}

// The panel itself. `which`: "pinned" (anomalies only), "rest", or "all".
function sysSignalsHtml(rec, which = "all") {
  const groups = systemSignalGroups(rec);
  const shown = SIG_GROUPS.filter((g) => groups[g.key] && (which === "all" || !!g.pin === (which === "pinned")));
  if (!shown.length) return "";
  const html = shown.map((g) => {
    const items = groups[g.key];
    const last = items.reduce((m, e) => sigLater(m, e.last), null);
    const known = g.key === "carriers" ? items.filter((e) => e.rank < 3).length : 0;
    // Yours, a known commander's or a squadron carrier is worth opening the group for.
    const open = g.pin || known > 0 || (!g.shut && items.length <= SIG_OPEN_LIMIT);
    return `<details class="sig-group ${g.pin ? "sig-pinned" : ""}" data-sig-key="${esc(g.key)}"${sigOpenAttr(g.key, open)}>` +
      `<summary><span class="sig-title">${esc(g.icon)} ${esc(g.title)}</span> <span class="sig-count">${esc(items.length)}</span>` +
      `${known ? `<span class="sig-known">${esc(known)} known</span>` : ""}` +
      `${last ? `<span class="sig-last">last seen ${esc(sigDay(last))}</span>` : ""}</summary>` +
      `<div class="sig-items">${items.map((e) => sigEntryHtml(e, rec.name)).join("")}</div></details>`;
  }).join("");
  return `<div class="sysbox sig-panel">${which === "pinned" ? "" : "<h4>Signals in system</h4>"}${html}</div>`;
}

// Colour a body dot in the orrery by type.
function orreryBodyColor(b) {
  if (b.star_type) return "#ffd633";
  const pc = b.planet_class || "";
  if (pc === "Earthlike body") return "#6bd16b";
  if (pc.includes("Water")) return "#5cc8ff";
  if (pc === "Ammonia world") return "#c79bff";
  if (pc.includes("giant")) return "#e0a060";
  if (pc.includes("Icy")) return "#9fd8e8";
  if (pc.includes("metal") || pc.includes("Metal")) return "#c9a06a";
  if (pc.includes("Rocky")) return "#8a8a8a";
  return "#7a8aaf";
}

// A top-down "orrery" minimap of the system: each scanned body placed at its
// orbital distance (log-scaled) and angle (from MeanAnomaly), coloured by type.
// Pure SVG — no WebGL, no network.
function orreryTip(b) {
  return `${b.name}${b.planet_class ? " — " + b.planet_class : b.star_type ? " — " + b.star_type + " star" : ""}` +
    `${b.distance_ls != null ? " · " + Math.round(b.distance_ls).toLocaleString() + " ls" : ""}` +
    `${b.biological_count ? " · ✿ " + b.biological_count + " bio" : ""}`;
}

// View state (pan + zoom) persists across live re-renders. No inclination
// tracking in the data, so rotate/tilt never showed anything real — pan is
// what's actually useful here.
let orreryView = { scale: 1, x: 0, y: 0 };
// Bumped by every wireOrrery() call. A live refresh replaces #sysinfo-header
// (including the orrery svg) while a drag may still be in progress; the OLD
// pointermove/pointerup listeners stay attached to `window` until their own
// pointerup fires, so without this they'd keep mutating shared orreryView
// and applying transforms to a now-detached scene. Each closure checks its
// captured generation against the current one and self-unregisters if stale.
let orreryGen = 0;

function orreryHtml(rec) {
  // Belt clusters have no meaningful orbit of their own and, in multi-belt
  // systems, were dominating/distorting the radial layout for bodies that
  // actually matter — excluded here; still listed in the Bodies list below.
  const all = Object.values(rec.bodies || {})
    .filter((b) => b.name && b.id != null && !/\bbelt cluster\b/i.test(b.name));
  if (all.length < 2) return "";
  const byId = new Map(all.map((b) => [b.id, b]));
  const S = 340, C = S / 2, maxR = 150;
  // Walk the FULL parents chain, not just the immediate one — a body orbiting
  // a shared barycentre (binary companion, co-orbiting pair) lists that
  // barycentre first and its real ancestor after. Reading only parents[0]
  // treated every such body as an orphan of the star ring. The orrery has no
  // slot to draw a barycentre marker in (it's a radial map, not a tree), so
  // this transparently skips over Null entries to the nearest real Star or
  // Planet — the body still lands in the right ring/orbit, just without a
  // visible connector.
  const parentOf = (b) => {
    if (!b.parents || !b.parents.length) return null;
    for (const p of b.parents) {
      const type = Object.keys(p)[0];
      if (type !== "Null") return { type, id: p[type] };
    }
    return null;
  };
  const hashAngle = (id) => (id * 137.50776) % 360;
  const bodyPx = (b) => Math.max(3, Math.min(9, 3 + Math.log10(1 + (b.radius || 0) / 1e6) * 1.6));

  // Planets (parent = star / barycentre) ring the centre, scaled by arrival distance.
  const starOrbiters = all.filter((b) => { const p = parentOf(b); return !p || p.type === "Star" || p.type === "Null"; });
  const maxDist = Math.max(1, ...starOrbiters.map((b) => b.distance_ls || 0));
  const scaleStar = (d) => (d == null || d <= 0) ? 0 : 26 + (Math.log1p(d) / Math.log1p(maxDist)) * (maxR - 26);

  // Exactly ONE star is the visual centre — the actual arrival/primary star.
  // Multi-star systems used to dump every root-ish star (no resolvable
  // parent, or arrival distance ~0) into `center` together, which drew them
  // as an overlapping cluster of dots AND, worse, routed every companion
  // star's own planets into the same shared "orbits the centre" ring as the
  // primary's — a quad system showed as one ring soup with no way to tell
  // which star anything actually belonged to. Now only the closest such
  // candidate is centre; every other star still renders (in the normal ring,
  // positioned by its own arrival distance, same as any planet) but keeps
  // its OWN local system nested on it below, via the existing
  // Star-anchor branch in the position loop.
  const starCandidates = all.filter((b) => b.star_type && (!parentOf(b) || (b.distance_ls || 0) <= 1));
  const rootStars = (starCandidates.length ? starCandidates : all.filter((b) => !parentOf(b))).slice()
    .sort((a, b) => (a.distance_ls || 0) - (b.distance_ls || 0) || a.id - b.id);
  const center = rootStars.slice(0, 1);
  const pos = new Map();
  center.forEach((b) => { pos.set(b.id, { x: C, y: C, center: true }); });

  // Bodies grouped by whatever they visually nest under locally — their
  // parent planet (moons), or a non-primary companion star (its own
  // planets) — so multiple children spread out with growing radius instead
  // of stacking on top of each other. Built after `center` since a body
  // only gets this local treatment if its Star parent ISN'T the primary.
  const localChildren = new Map();
  all.forEach((b) => {
    const p = parentOf(b);
    if (!p) return;
    if (p.type === "Planet" || (p.type === "Star" && !center.some((c) => c.id === p.id))) {
      if (!localChildren.has(p.id)) localChildren.set(p.id, []);
      localChildren.get(p.id).push(b);
    }
  });
  localChildren.forEach((l) => l.sort((a, b) => (a.semi_major || 0) - (b.semi_major || 0)));
  const moonRadius = (b, pid) => (bodyPx(byId.get(pid) || {}) + 6 + Math.max(0, (localChildren.get(pid) || [b]).indexOf(b)) * 5);

  // Resolve positions parent-before-child (moons need their planet placed first).
  let guard = 0;
  while (all.some((b) => !pos.has(b.id)) && guard++ < 15) {
    for (const b of all) {
      if (pos.has(b.id)) continue;
      const p = parentOf(b), ang = ((b.mean_anomaly != null ? b.mean_anomaly : hashAngle(b.id)) * Math.PI) / 180;
      if (p && (p.type === "Planet" || (p.type === "Star" && pos.get(p.id) && !pos.get(p.id).center))) {
        if (!pos.has(p.id)) continue;  // wait for parent
        const pp = pos.get(p.id), R = moonRadius(b, p.id);
        pos.set(b.id, { x: pp.x + R * Math.cos(ang), y: pp.y - R * Math.sin(ang), r: R, ax: pp.x, ay: pp.y });
      } else {  // orbits the star / barycentre → around centre
        const R = scaleStar(b.distance_ls);
        pos.set(b.id, { x: C + R * Math.cos(ang), y: C - R * Math.sin(ang), r: R, ax: C, ay: C });
      }
    }
  }
  all.filter((b) => !pos.has(b.id)).forEach((b) => {
    const R = scaleStar(b.distance_ls), ang = (hashAngle(b.id) * Math.PI) / 180;
    pos.set(b.id, { x: C + R * Math.cos(ang), y: C - R * Math.sin(ang), r: R, ax: C, ay: C });
  });

  // Orbit rings (deduped per parent+radius), then bodies, then central stars.
  let rings = "", dots = "", core = "";
  const seen = new Set();
  all.forEach((b) => {
    const p = pos.get(b.id);
    if (!p || p.center || !p.r) return;
    const key = `${p.ax.toFixed(0)}:${p.ay.toFixed(0)}:${p.r.toFixed(0)}`;
    if (seen.has(key)) return; seen.add(key);
    rings += `<circle cx="${p.ax.toFixed(1)}" cy="${p.ay.toFixed(1)}" r="${p.r.toFixed(1)}" fill="none" stroke="#243050" stroke-width="1"/>`;
  });
  all.forEach((b) => {
    const p = pos.get(b.id);
    if (!p || p.center) return;
    const col = orreryBodyColor(b), rad = bodyPx(b);
    const ringMark = trueRingsOf(b).length ? `<ellipse cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" rx="${(rad + 3).toFixed(1)}" ry="${(rad + 1).toFixed(1)}" fill="none" stroke="#9aa8c8" stroke-width="0.8" transform="rotate(-20 ${p.x.toFixed(1)} ${p.y.toFixed(1)})"/>` : "";
    const bioMark = b.biological_count ? `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${(rad + 2.5).toFixed(1)}" fill="none" stroke="#6bd16b" stroke-width="1"/>` : "";
    dots += `<g class="orrery-body" data-body-jump="${stripEsc(b.name)}"><title>${esc(orreryTip(b))}</title>${bioMark}${ringMark}<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="${rad.toFixed(1)}" fill="${esc(col)}" stroke="#0a0e1a" stroke-width="0.5"/></g>`;
  });
  center.forEach((b) => {
    const p = pos.get(b.id);
    core += `<g class="orrery-body" data-body-jump="${stripEsc(b.name)}"><title>${esc(orreryTip(b))}</title><circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="9" fill="#ffd633" stroke="#ff8c1a" stroke-width="1.5"/></g>`;
  });

  return `<div class="sysinfo-orrery">
    <h4>Orrery <span class="muted">· ${all.length} bodies · drag = pan · scroll = zoom</span>
      <button type="button" class="orrery-reset" title="Reset view">⟳</button></h4>
    <svg viewBox="0 0 ${esc(S)} ${esc(S)}" class="orrery-svg" role="img" aria-label="System orrery"><g class="orrery-scene">${rings}${core}${dots}</g></svg>
    <div class="orrery-note muted">Moons orbit their parent planet (per the journal hierarchy); planets ring the star by arrival distance (log-scaled). Ringed &amp; ✿ biology flagged.</div>
  </div>`;
}

// An in-game-style system map: a node tree built from the journal's own
// parent/child chain — star(s) at the top, their direct orbiters as
// horizontal siblings, each orbiter's moons stacked a row below it (and so
// on for orbital pairs/sub-moons), rather than a single strip scaled by
// arrival distance. Distance-from-arrival is still shown as a label, just
// not as the axis. Belt clusters (nobody cares which of fifteen you're
// looking at) collapse into one group per orbital slot; click to expand.
// Pure SVG, no rendered art — pan (drag) + zoom (wheel), view persists
// across reloads via localStorage, same body data as the Bodies list below.
const MAPSTRIP_STATUS = {
  honked: { color: "#3f8cff", label: "honked" },
  scanned: { color: "#2fe0c8", label: "scanned" },
  mapped: { color: "#43e05a", label: "mapped" },
};

function stripIsStar(row) { return !!((row.j && row.j.star_type) || (row.o && row.o.star_type)); }

// Discrete size classes rather than a continuous log curve — a continuous
// scale compresses so hard at this pixel range that most bodies end up
// looking the same size. Steps make "that's a giant" and "that's a moon"
// obvious at a glance. Thresholds are body radius in metres.
const STAR_SIZE_TIERS = [
  { max: 2e7, r: 11 },    // neutron stars, black holes, white dwarfs — compact
  { max: 3e8, r: 15 },    // small M/L dwarfs
  { max: 6.5e8, r: 19 },  // K/M main sequence
  { max: 1.05e9, r: 23 }, // G/F, sun-like
  { max: 2e9, r: 28 },    // A/B, subgiants
  { max: Infinity, r: 35 }, // O, giants & supergiants
];
const PLANET_SIZE_TIERS = [
  { max: 2e6, r: 5 },     // small moons / icy bodies
  { max: 5e6, r: 6.5 },   // rocky bodies
  { max: 9e6, r: 8 },     // earth-like
  { max: 2e7, r: 10 },    // super-earths / small ice giants
  { max: 4e7, r: 12.5 },  // ice giants
  { max: Infinity, r: 15 }, // gas/water giants
];
function tierRadius(meters, tiers) {
  for (const t of tiers) { if (meters <= t.max) return t.r; }
  return tiers[tiers.length - 1].r;
}
function stripNodeRadius(row) {
  const m = (row.j && row.j.radius) || (row.o && row.o.radius) || 0;
  return tierRadius(m, stripIsStar(row) ? STAR_SIZE_TIERS : PLANET_SIZE_TIERS);
}

// StarType in the journal is already a short spectral code (K, M, N, H, DA,
// TTS, WC, ...) — good enough to print as-is, just capped to 2 chars.
function stripStarCode(row) {
  const t = (row.j && row.j.star_type) || (row.o && row.o.star_type) || "";
  return t.length <= 2 ? t : t.slice(0, 2);
}
// Real(ish) stellar colour by spectral class, independent of scan status —
// status still shows up as the ring stroke, colour is the fill.
function stripStarColor(row) {
  const t = ((row.j && row.j.star_type) || (row.o && row.o.star_type) || "").toUpperCase();
  if (/^(H|SUPERMASSIVEBLACKHOLE)/.test(t)) return { fill: "#0d0712", text: "#e8d9ff", ring: "#b98cff" };
  if (t.startsWith("N")) return { fill: "#dff6ff", text: "#0a2a33", ring: "#9fe8ff" };
  if (t.startsWith("D")) return { fill: "#eaf3ff", text: "#1a2733" };
  if (t.startsWith("W")) return { fill: "#cdeaff", text: "#0a2733" };
  if (t.startsWith("O")) return { fill: "#9bb0ff", text: "#0a1030" };
  if (t.startsWith("B")) return { fill: "#aabfff", text: "#10163a" };
  if (t.startsWith("A")) return { fill: "#eef2ff", text: "#20263a" };
  if (t.startsWith("F")) return { fill: "#fff7e0", text: "#3a3320" };
  if (t.startsWith("G")) return { fill: "#ffe28a", text: "#3a2c08" };
  if (t.startsWith("K")) return { fill: "#ffab5c", text: "#3a1e08" };
  if (t.startsWith("M")) return { fill: "#ff7a56", text: "#380f08" };
  if (t.startsWith("L")) return { fill: "#c96a4a", text: "#fbe6dc" };
  if (t.startsWith("T")) return { fill: "#a35a9a", text: "#f6e6f4" };
  if (t.startsWith("Y")) return { fill: "#7a4a52", text: "#f2dde0" };
  if (/^(C|S|MS)/.test(t)) return { fill: "#ff6a3d", text: "#3a1508" };
  if (/^(TTS|AEBE)/.test(t)) return { fill: "#ffb347", text: "#3a2308" };
  return { fill: "#ffcf6b", text: "#3a2c08" };
}

function stripStatus(row) {
  if (row.j && row.j.mapped) return "mapped";
  if (row.j) return "scanned";
  return "honked";
}

function stripLanded(row) {
  const j = row.j, o = row.o;
  const landable = !!((j && j.landable) || (o && o.landable));
  if (!landable) return { landable: false };
  const landed = !!(j && j.footfall);
  const firstFoot = landed && firstDiscoveredByYou(j);
  return { landable: true, landed, firstFoot };
}

function stripOtherSignals(row) {
  return { ...((row.j && row.j.other_signals) || {}), ...((row.o && row.o.other_signals) || {}) };
}
function stripHasSignal(row) {
  return Object.keys(stripOtherSignals(row)).length > 0;
}
// Ring hotspots (Painite, Alexandrite, Low Temp. Diamonds, ...) are NOT on
// the planet's own other_signals — the journal reports SAASignalsFound
// against the ring's own BodyName, so the parser stores the ring as its own
// pseudo-body ("HIP 98182 A 3 A Ring") with the hotspot list in ITS
// other_signals. Populated once per render by sysMapStripHtml, keyed by ring
// name (which the planet's own `rings[].name` cross-references).
let mapStripRingHotspots = new Map();
function stripRingHotspots(row) {
  const ringNames = trueRingsOf(row.j).map((rg) => rg.name).filter(Boolean);
  const all = new Set();
  ringNames.forEach((n) => { (mapStripRingHotspots.get(n) || []).forEach((h) => all.add(h)); });
  return Array.from(all);
}

// Earth-like and Ammonia World are never real terraforming candidates —
// already-habitable and Thargoid-chemistry worlds don't have anything to
// terraform them into. A TerraformState on either is a data artifact of the
// game's own Stellar Forge, not a find, so it's never surfaced as one here.
const NEVER_TERRAFORM_CANDIDATE = /earthlike|ammonia world/i;
function stripTerraformable(row) {
  const pc = row.type || "";
  if (NEVER_TERRAFORM_CANDIDATE.test(pc)) return false;
  const t = row.terraform || (row.j && row.j.terraform) || (row.o && row.o.terraform);
  return !!t && !/^not/i.test(t);
}

// Short type code for the body's centre label — planets get an abbreviation
// in the same spirit as the ELW/WW/AW/HMC chips used elsewhere in this app.
function stripPlanetCode(row) {
  const pc = (row.type || "").toLowerCase();
  if (!pc) return "";
  if (pc.includes("earthlike")) return "ELW";
  if (pc.includes("water world")) return "WW";
  if (pc.includes("ammonia")) return "AW";
  if (pc.includes("water giant")) return "WG";
  if (pc.includes("helium")) return "HE";
  if (pc.includes("gas giant")) {
    const cls = pc.match(/class\s+(i{1,3}v?|iv|v)\b/i);
    return cls ? "G" + cls[1].toUpperCase() : "GG";
  }
  if (pc.includes("metal rich")) return "MR";
  if (pc.includes("high metal content")) return "HMC";
  if (pc.includes("rocky ice")) return "RI";
  if (pc.includes("rocky")) return "RB";
  if (pc.includes("icy")) return "IB";
  return "";
}

function stripEsc(s) { return esc(s || ""); }

// Body names repeat the full system name as a prefix ("Thailooe PG-Q c20-8 A
// Belt Cluster 1") — stripping it is the difference between labels that fit
// under a node and ones that bleed into the next.
function stripShortName(name, systemName) {
  const n = name || "";
  if (systemName && n.toLowerCase().startsWith(systemName.toLowerCase())) {
    const rest = n.slice(systemName.length).trim();
    return rest || n;
  }
  return n;
}

const isBeltClusterRow = (r) => /\bbelt cluster\b/i.test(r.name || "");

// Build the orbital tree: star(s) as roots, everything else attached to its
// journal parent (Planet/Star/Null). A body's `parents` array is the FULL
// ancestor chain, innermost first — e.g. a planet orbiting the combined
// barycentre of two close stars carries `[{Null: 7}, {Star: 0}]`. Reading
// only parents[0] (as before) turned every such barycentre-orbiter into an
// orphan root, which is exactly the "AB1/AB2/C1/C2 all just floating as
// siblings" flatness that didn't read as a hierarchy. Walking the whole
// chain and materializing a small synthetic node per barycentre recreates
// the actual "AB" / "C" groupings the in-game map shows. Belt clusters are
// excluded entirely before this is called (see sysMapStripHtml) — fifteen
// asteroid clusters distorting the orbital layout wasn't worth trying to
// make readable; they're still in the Bodies list below.
function buildMapTree(rows) {
  const byId = new Map();
  rows.forEach((r) => { if (r.j && r.j.id != null) byId.set(r.j.id, r); });

  const childrenOf = new Map(); // parent key ("root", numeric id, or "bary:N") -> node[]
  const push = (key, node) => {
    const k = key == null ? "root" : key;
    if (!childrenOf.has(k)) childrenOf.set(k, []);
    childrenOf.get(k).push(node);
  };
  const nodeById = new Map(); // numeric id / "bary:N" -> node
  const baryNodes = new Map(); // barycentre id -> synthetic node
  const linkedBary = new Set();
  const getBaryNode = (id) => {
    let n = baryNodes.get(id);
    if (!n) { n = { isBary: true, baryId: id, children: [] }; baryNodes.set(id, n); nodeById.set(`bary:${id}`, n); }
    return n;
  };

  // Walk a body's full ancestor chain, wiring up any barycentre links along
  // the way (idempotent — a shared barycentre only needs linking once), and
  // return the key this body should attach directly under.
  const resolveParentKey = (r) => {
    const parents = (r.j && r.j.parents) || [];
    if (!parents.length) return null;
    for (let i = 0; i < parents.length; i++) {
      const p = parents[i], type = Object.keys(p)[0], id = p[type];
      if (type !== "Null" || linkedBary.has(id)) continue;
      linkedBary.add(id);
      const baryNode = getBaryNode(id);
      const next = parents[i + 1];
      if (!next) { push(null, baryNode); continue; }
      const ntype = Object.keys(next)[0], nid = next[ntype];
      if (ntype === "Null") push(`bary:${esc(nid)}`, baryNode);
      else if (byId.has(nid)) push(nid, baryNode);
      else push(null, baryNode);
    }
    const first = parents[0], ftype = Object.keys(first)[0], fid = first[ftype];
    if (ftype === "Null") return `bary:${fid}`;
    return byId.has(fid) ? fid : null;
  };

  rows.forEach((r) => {
    const node = { row: r, children: [] };
    if (r.j && r.j.id != null) nodeById.set(r.j.id, node);
    push(resolveParentKey(r), node);
  });
  nodeById.forEach((node, id) => { if (!node.isBary) node.children = childrenOf.get(id) || []; });
  baryNodes.forEach((node, id) => { node.children = childrenOf.get(`bary:${id}`) || []; });

  const distOf = (n) => {
    if (n.isBary) return n.children.length ? Math.min(...n.children.map(distOf)) : 0;
    return n.row.distance || 0;
  };
  const sortRec = (n) => {
    n.children.sort((a, b) => distOf(a) - distOf(b));
    n.children.forEach(sortRec);
  };
  const roots = (childrenOf.get("root") || []).sort((a, b) => distOf(a) - distOf(b));
  roots.forEach(sortRec);
  return roots;
}

const STRIP_ROW_H = 86, STRIP_BARY_ROW_H = 34, STRIP_GAP = 16;

function stripMeasure(node, systemName) {
  if (node.isBary) {
    node._rad = 4;
    node._label = "";
    node._labelW = 14;
  } else {
    node._rad = stripNodeRadius(node.row);
    node._label = stripShortName(node.row.name, systemName);
    node._labelW = Math.max(30, node._label.length * 5.4);
  }
}

// The vertical gap from a node down to its children — a barycentre is a
// bookkeeping node, not a real orbital level, so it gets a short hop rather
// than a full row.
function stripRowGap(node) { return node.isBary ? STRIP_BARY_ROW_H : STRIP_ROW_H; }

// Bottom-up: a leaf's width is its own footprint; a parent's width is the sum
// of its (expanded) children's, or its own footprint if that's bigger —
// this is what keeps two moon-heavy giants from bleeding into each other.
function stripLayoutWidth(node, systemName) {
  stripMeasure(node, systemName);
  const kids = node.children;
  const own = Math.max(node._rad * 2, node._labelW) + STRIP_GAP;
  if (!kids.length) { node._width = own; return own; }
  const sum = kids.reduce((a, c) => a + stripLayoutWidth(c, systemName), 0);
  node._width = Math.max(sum, own);
  return node._width;
}

function stripLayoutPosition(node, xStart, y) {
  node._y = y;
  const kids = node.children;
  if (!kids.length) { node._x = xStart + node._width / 2; return; }
  const sum = kids.reduce((a, c) => a + c._width, 0);
  let cursor = xStart + Math.max(0, (node._width - sum) / 2);
  const childY = y + stripRowGap(node);
  kids.forEach((c) => { stripLayoutPosition(c, cursor, childY); cursor += c._width; });
  node._x = (kids[0]._x + kids[kids.length - 1]._x) / 2;
}

function stripCollectMaxY(nodes) {
  let max = 0;
  nodes.forEach((n) => {
    max = Math.max(max, n._y);
    max = Math.max(max, stripCollectMaxY(n.children));
  });
  return max;
}

function stripNodeSvg(node, systemName) {
  const dist = (!node.isBary && node.row.distance != null) ? `${Math.round(node.row.distance).toLocaleString()} Ls` : "";
  let s = "";

  if (node.isBary) {
    s += `<g transform="translate(${esc(node._x)},${esc(node._y)})">`;
    s += `<title>Binary/barycentre — orbital reference point, not a body</title>`;
    s += `<circle r="4" fill="none" stroke="var(--muted)" stroke-width="1.2"/><circle r="1.3" fill="var(--muted)"/>`;
    s += `</g>`;
  } else {
    const r = node.row, isStar = stripIsStar(r), status = stripStatus(r), col = MAPSTRIP_STATUS[status].color;
    const rings = r.j ? trueRingsOf(r.j).length : ((r.o && r.o.rings) || 0);
    const bio = (r.o && r.o.bio) || (r.j && r.j.biological_count) || 0;
    const land = stripLanded(r);
    const hasSig = stripHasSignal(r);
    const terra = stripTerraformable(r);
    const hotspots = rings ? stripRingHotspots(r) : [];
    s += `<g class="mapstrip-node" data-body-jump="${stripEsc(r.name)}" transform="translate(${esc(node._x)},${esc(node._y)})">`;
    s += `<title>${stripEsc(r.name)}${esc(r.type ? " — " + stripEsc(r.type) : "")}${esc(dist ? " · " + dist : "")} · ${esc(MAPSTRIP_STATUS[status].label)}${bio ? ` · ✿ ${esc(bio)} bio` : ""}${terra ? " · terraformable" : ""}${hotspots.length ? ` · ring hotspots: ${hotspots.map(stripEsc).join(", ")}` : ""}</title>`;
    if (rings) s += `<ellipse rx="${(node._rad * 2.1).toFixed(1)}" ry="${(node._rad * 0.55).toFixed(1)}" fill="none" stroke="${esc(col)}" stroke-opacity="0.5" stroke-width="1.5"/>`;
    if (bio) s += `<circle r="${esc(node._rad + 4)}" fill="none" stroke="var(--green)" stroke-width="1"/>`;
    if (isStar) {
      const sc = stripStarColor(r), code = stripStarCode(r);
      const isBH = /^(H|SUPERMASSIVEBLACKHOLE)/i.test(code);
      if (isBH) s += `<circle r="${(node._rad * 1.4).toFixed(1)}" fill="none" stroke="${esc(sc.ring)}" stroke-width="2" stroke-opacity="0.7"/>`;
      s += `<circle r="${esc(node._rad)}" fill="${esc(sc.fill)}" stroke="${esc(col)}" stroke-width="2"/>`;
      if (code) s += `<text y="3" text-anchor="middle" font-size="${node._rad > 20 ? 11 : 9}" font-weight="700" fill="${sc.text}">${stripEsc(code)}</text>`;
    } else {
      s += `<circle r="${esc(node._rad)}" fill="${esc(col)}" stroke="${esc(col)}" stroke-width="1.5"/>`;
      const pcode = stripPlanetCode(r);
      if (pcode) s += `<text y="${node._rad > 9 ? 3 : 2.5}" text-anchor="middle" font-size="${node._rad > 9 ? 7.5 : 6}" font-weight="700" fill="#04121a">${stripEsc(pcode)}</text>`;
    }
    // Overlay glyphs, bare (no badge circle) — landable top-right, signal
    // top-left, terraform bottom-right, so they don't stack on each other.
    if (land.landable) {
      const glyph = land.landed ? "⚑" : "◎";
      const gcol = land.firstFoot ? "#ffd23f" : "#eaf3ff";
      const bx = node._rad * 0.78, by = -node._rad * 0.78;
      s += `<text x="${bx.toFixed(1)}" y="${(by + 2.6).toFixed(1)}" text-anchor="middle" font-size="8.5" fill="${esc(gcol)}" stroke="#04121a" stroke-width="2" paint-order="stroke">${esc(glyph)}</text>`;
    }
    if (hasSig) {
      const sx = -node._rad * 0.78, sy = -node._rad * 0.78;
      s += `<text x="${sx.toFixed(1)}" y="${(sy + 2.6).toFixed(1)}" text-anchor="middle" font-size="8.5" fill="#ffb020" stroke="#04121a" stroke-width="2" paint-order="stroke">!</text>`;
    }
    if (terra) {
      const tx = node._rad * 0.78, ty = node._rad * 0.78;
      s += `<text x="${tx.toFixed(1)}" y="${(ty + 3).toFixed(1)}" text-anchor="middle" font-size="8">🌱</text>`;
    }
    s += `</g>`;
    if (dist) s += `<text x="${esc(node._x)}" y="${esc(node._y + node._rad + 15)}" text-anchor="middle" class="mapstrip-mono" font-size="8.5">${esc(dist)}</text>`;
    s += `<text x="${esc(node._x)}" y="${esc(node._y + node._rad + 26)}" text-anchor="middle" font-size="9.5" font-weight="600" class="mapstrip-name">${stripEsc(stripShortName(r.name, systemName))}</text>`;
  }
  return s;
}

// Lines are collected in their own pass and painted before any node glyph,
// so a connector never sits on top of (and eats clicks meant for) a body —
// interleaving line-then-node-then-recurse put the star's own stem right
// over its clickable circle.
function stripCollectLines(node) {
  let s = "";
  node.children.forEach((c) => {
    s += `<line x1="${esc(node._x)}" y1="${esc(node._y)}" x2="${esc(c._x)}" y2="${esc(c._y)}" stroke="var(--border)" stroke-width="1"/>`;
    s += stripCollectLines(c);
  });
  return s;
}

function stripCollectNodes(node, systemName) {
  let s = stripNodeSvg(node, systemName);
  node.children.forEach((c) => { s += stripCollectNodes(c, systemName); });
  return s;
}

function sysMapStripHtml(rows, systemName) {
  // Ring pseudo-bodies ("X 3 A Ring") aren't orbital objects — pull them out
  // of the tree entirely, but keep their hotspot data addressable by name.
  const ringNameSet = new Set();
  rows.forEach((r) => { ((r.j && r.j.rings) || []).forEach((rg) => { if (rg.name) ringNameSet.add(rg.name); }); });
  mapStripRingHotspots = new Map(
    rows.filter((r) => ringNameSet.has(r.name))
      .map((r) => [r.name, Object.keys(stripOtherSignals(r)).filter((k) => !/thargoid|guardian|human/i.test(k))])
  );
  // Belt clusters distort the orbital layout far more than they're worth —
  // excluded from both maps entirely; still listed in the Bodies list below.
  const treeRows = rows.filter((r) => !ringNameSet.has(r.name) && !isBeltClusterRow(r));

  const roots = buildMapTree(treeRows);
  if (!roots.length) return "";

  let cursor = 20;
  roots.forEach((r) => { stripLayoutWidth(r, systemName); });
  roots.forEach((r) => { stripLayoutPosition(r, cursor, 0); cursor += r._width; });
  const treeW = cursor + 20;
  const treeH = stripCollectMaxY(roots) + STRIP_ROW_H + 50;

  let body = "";
  roots.forEach((r) => { body += stripCollectLines(r); });
  roots.forEach((r) => { body += stripCollectNodes(r, systemName); });

  const legend = Object.entries(MAPSTRIP_STATUS).map(([k, v]) =>
    `<span class="mapstrip-leg-item"><i style="background:${esc(v.color)}"></i>${esc(v.label)}</span>`).join("");

  return `<div class="sysbox sysbox-mapstrip">
    <h4>System map <span class="muted">· drag = pan · scroll = zoom · click a body to jump to it below</span>
      <button type="button" class="mapstrip-reset" title="Recenter">⟳</button></h4>
    <div class="mapstrip-viewport">
      <svg viewBox="0 0 900 400" class="mapstrip-svg" data-tree-w="${esc(treeW)}" data-tree-h="${esc(treeH)}" role="img" aria-label="System map">
        <g class="mapstrip-scene">${body}</g>
      </svg>
    </div>
    <div class="mapstrip-legend muted">${legend}<span class="mapstrip-leg-item">◎ landable</span><span class="mapstrip-leg-item">⚑ landed</span><span class="mapstrip-leg-item" style="color:#ffd23f">⚑ first footfall</span><span class="mapstrip-leg-item" style="color:#ffb020">! signal</span></div>
  </div>`;
}

// View (pan + zoom) persists across full page reloads via localStorage.
const MAPSTRIP_VIEW_KEY = "rh_mapstrip_view_v1";
function loadMapStripView() {
  try {
    const v = JSON.parse(localStorage.getItem(MAPSTRIP_VIEW_KEY));
    if (v && typeof v.scale === "number") return v;
  } catch {}
  return null;
}
function saveMapStripView(v) {
  try { localStorage.setItem(MAPSTRIP_VIEW_KEY, JSON.stringify(v)); } catch {}
}
let mapStripView = loadMapStripView();

function wireMapStrip() {
  const box = $(".sysbox-mapstrip");
  if (!box) return;
  const svg = box.querySelector(".mapstrip-svg");
  const viewport = box.querySelector(".mapstrip-viewport");
  const scene = box.querySelector(".mapstrip-scene");
  if (!svg || !scene) return;

  const vw = viewport.clientWidth || 900, vh = viewport.clientHeight || 400;
  svg.setAttribute("viewBox", `0 0 ${vw} ${vh}`);
  const treeW = parseFloat(svg.dataset.treeW) || vw, treeH = parseFloat(svg.dataset.treeH) || vh;

  const fitDefault = () => {
    const scale = Math.max(0.2, Math.min(1, vw / treeW, vh / treeH));
    return { scale, x: (vw - treeW * scale) / 2, y: 10 };
  };
  if (!mapStripView) mapStripView = fitDefault();

  const apply = () => { scene.style.transform = `translate(${mapStripView.x}px, ${mapStripView.y}px) scale(${mapStripView.scale})`; };
  apply();

  const reset = box.querySelector(".mapstrip-reset");
  if (reset) reset.onclick = () => { mapStripView = fitDefault(); apply(); saveMapStripView(mapStripView); };

  svg.oncontextmenu = (e) => e.preventDefault();
  svg.style.cursor = "grab";
  // Deliberately NOT using setPointerCapture: capturing on the svg makes
  // Chromium retarget the terminating pointerup (and the click it
  // synthesizes) to the svg itself instead of whatever body node is under
  // the cursor, which silently ate every click-to-jump. Plain window
  // listeners still track the drag past the svg's bounds, without hijacking
  // the click's target.
  let drag = null, justDragged = false;
  const onDown = (e) => {
    if (e.button === 2) e.preventDefault();
    drag = { x: e.clientX, y: e.clientY, ox: mapStripView.x, oy: mapStripView.y, moved: false };
    svg.style.cursor = "grabbing";
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };
  const onMove = (e) => {
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) drag.moved = true;
    mapStripView = { ...mapStripView, x: drag.ox + dx, y: drag.oy + dy };
    apply();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    justDragged = !!(drag && drag.moved);
    drag = null;
    svg.style.cursor = "grab";
    saveMapStripView(mapStripView);
  };
  svg.onpointerdown = onDown;
  svg.onwheel = (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    const newScale = Math.max(0.1, Math.min(4, mapStripView.scale * factor));
    // zoom toward the cursor, not the corner.
    const rect = svg.getBoundingClientRect();
    const px = (e.clientX - rect.left) * (vw / rect.width), py = (e.clientY - rect.top) * (vh / rect.height);
    const k = newScale / mapStripView.scale;
    mapStripView = {
      scale: newScale,
      x: px - (px - mapStripView.x) * k,
      y: py - (py - mapStripView.y) * k,
    };
    apply();
    saveMapStripView(mapStripView);
  };

  const wasDrag = () => { if (justDragged) { justDragged = false; return true; } return false; };
  box.querySelectorAll("[data-body-jump]").forEach((g) => {
    g.addEventListener("click", () => {
      if (wasDrag()) return;
      const name = g.getAttribute("data-body-jump");
      let row = null;
      try { row = document.querySelector(`.sysinfo-row-wrap[data-body="${CSS.escape(name)}"]`); } catch {}
      if (row) {
        row.scrollIntoView({ behavior: "smooth", block: "center" });
        row.classList.add("row-flash");
        setTimeout(() => row.classList.remove("row-flash"), 1200);
      }
    });
  });
}

// Apply the persisted zoom/spin/tilt and wire drag+wheel (re-run after each render).
function wireOrrery() {
  const svg = $(".orrery-svg");
  if (!svg) return;
  const gen = ++orreryGen;
  const scene = svg.querySelector(".orrery-scene");
  const apply = () => { if (scene) scene.style.transform = `translate(${orreryView.x}px, ${orreryView.y}px) scale(${orreryView.scale})`; };
  apply();
  const reset = $(".orrery-reset");
  if (reset) reset.onclick = () => { orreryView = { scale: 1, x: 0, y: 0 }; apply(); };

  svg.oncontextmenu = (e) => e.preventDefault();
  svg.onwheel = (e) => {
    e.preventDefault();
    const newScale = Math.max(0.4, Math.min(6, orreryView.scale * (e.deltaY < 0 ? 1.15 : 0.87)));
    const rect = svg.getBoundingClientRect(), vb = svg.viewBox.baseVal;
    const px = (e.clientX - rect.left) * (vb.width / rect.width);
    const py = (e.clientY - rect.top) * (vb.height / rect.height);
    const k = newScale / orreryView.scale;
    orreryView = { scale: newScale, x: px - (px - orreryView.x) * k, y: py - (py - orreryView.y) * k };
    apply();
  };
  // Window-level (not setPointerCapture) so a drag that leaves the svg still
  // tracks — capture on the svg itself retargets terminating pointer events
  // to the svg, which breaks click delegation elsewhere in this file.
  let drag = null, justDragged = false;
  const onDown = (e) => {
    if (e.button === 2) e.preventDefault();
    drag = { x: e.clientX, y: e.clientY, ox: orreryView.x, oy: orreryView.y, moved: false };
    svg.classList.add("grabbing");
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };
  const onMove = (e) => {
    if (gen !== orreryGen) {  // superseded by a newer wireOrrery() call — stop drifting shared state
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      return;
    }
    if (!drag) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) drag.moved = true;
    orreryView = { ...orreryView, x: drag.ox + dx, y: drag.oy + dy };
    apply();
  };
  const onUp = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
    if (gen !== orreryGen) return;
    justDragged = !!(drag && drag.moved);
    drag = null;
    svg.classList.remove("grabbing");
  };
  svg.onpointerdown = onDown;

  // Same click-to-jump-and-flash the system map strip has: click a body here
  // and its row in the Bodies list below scrolls into view and highlights,
  // so both maps read the same way.
  svg.querySelectorAll("[data-body-jump]").forEach((g) => {
    g.addEventListener("click", () => {
      if (justDragged) { justDragged = false; return; }
      const name = g.getAttribute("data-body-jump");
      let row = null;
      try { row = document.querySelector(`.sysinfo-row-wrap[data-body="${CSS.escape(name)}"]`); } catch {}
      if (row) {
        row.scrollIntoView({ behavior: "smooth", block: "center" });
        row.classList.add("row-flash");
        setTimeout(() => row.classList.remove("row-flash"), 1200);
      }
    });
  });
}

// --- System Info: value + biology estimates (used when exact online data absent) ---
// Typical mapped cartographic value by body class, Cr. Rough; exact online wins.
// Typical FIRST-DISCOVERED + MAPPED value per body type (Cr) — the explorer's
// target number, calibrated against real EDDiscovery/Spansh payouts. Exact
// values come from EDSM/Spansh once pulled (o.scan_value/o.mapping_value); this
// is only the pre-pull estimate. Terraformable variants handled in bodyValue.
const BODY_VALUE_EST = {
  "Earth-like world": 1800000, "Earthlike body": 1800000,
  "Water world": 360000, "Ammonia world": 1400000, "Water giant": 700000,
  "Metal rich body": 500000, "High metal content world": 40000, "High metal content body": 40000,
  "Rocky body": 4500, "Rocky ice body": 4500, "Icy body": 4500,
  "Class I gas giant": 200000, "Sudarsky class I gas giant": 200000,
  "Class II gas giant": 1900000, "Sudarsky class II gas giant": 1900000,
  "Class III gas giant": 30000, "Sudarsky class III gas giant": 30000,
  "Class IV gas giant": 30000, "Sudarsky class IV gas giant": 30000,
  "Class V gas giant": 30000, "Sudarsky class V gas giant": 30000,
  "Helium rich gas giant": 40000, "Helium gas giant": 40000,
  "Gas giant with water based life": 900000, "Gas giant with ammonia based life": 200000,
};
// terraformable candidates are worth far more (roughly WW-terra ≈ 1.7M) — the
// FD+mapped target for a terraformable body of the given class.
const BODY_VALUE_TERRA = {
  "Water world": 1700000, "High metal content world": 1300000, "High metal content body": 1300000,
  "Rocky body": 280000,
};
// What a body is worth AS IT STANDS. The parser computes the exact Frontier
// value offline (mass + first-discovery + first-mapped), verified to the credit
// against EDDiscovery, and it knows whether this body has actually been probed
// — so it wins over EDSM/Spansh, whose scan_value/mapping_value are the generic
// ceiling for the class and say nothing about what state YOUR copy is in.
function bodyValue(row) {
  const j = row.j, o = row.o;
  if (j && j.value_est != null) return { total: j.value_est, est: true };
  if (o && (o.scan_value || o.mapping_value)) return { total: (o.scan_value || 0) + (o.mapping_value || 0), est: false };
  const type = row.type || (j && j.planet_class) || (o && o.subtype) || "";
  let v = BODY_VALUE_EST[type] || 0;
  const terra = row.terraform && !/^not/i.test(row.terraform);
  if (terra && BODY_VALUE_TERRA[type]) v = Math.max(v, BODY_VALUE_TERRA[type]);
  return { total: v, est: true };
}
// What the same body pays once you have flown the probes into it. Equal to
// bodyValue for anything unmappable (stars, and bodies already mapped), and up
// to 10x it for an untouched high-metal world — that gap is the whole reason
// this pair exists rather than one number labelled "full scan + map".
function bodyValueMapped(row) {
  const j = row.j, o = row.o;
  if (j && j.value_if_mapped != null) return j.value_if_mapped;
  if (o && (o.scan_value || o.mapping_value)) return (o.scan_value || 0) + (o.mapping_value || 0);
  return bodyValue(row).total;
}

// --- claim predicates: the deliberate twin of claims.py ---------------------
//
// Three separate Universal Cartographics claims per body — first to scan, first
// to map, first footfall — and each has a trap:
//
//  * `was_discovered === false` does NOT mean you found it. In charted space
//    Elite reports it for bodies no commander ever discovered, which credited a
//    real save with 359 first-discoveries including Founders World. The tell is
//    the impossible pair `was_discovered false` + `was_mapped true`: 248 such
//    bodies in the bubble, 0 in 1,672 deep-space ones.
//  * a claim you never sold is cargo, not a claim — dying deletes it (`*_lost`).
//  * stars and belt clusters report `was_mapped false` forever, because nobody
//    can ever map them. Counting those as "unprobed" padded the Leftovers body
//    count by 1,282 stars and 1,779 belt clusters.
const firstDiscoveredByYou = (j) =>
  !!j && j.was_discovered === false && j.was_mapped !== true
      && !j.charted_space && !j.scan_lost;
const isProbeable = (j) => !!j && !!j.planet_class;
const isGasGiant = (j) => isProbeable(j) && /giant/i.test(j.planet_class);
const isTerrestrial = (j) => isProbeable(j) && !isGasGiant(j);
const probeOpen = (j) =>
  isProbeable(j) && j.was_mapped === false && !(j.mapped && !j.map_lost);

// What is still unclaimed in a system somebody else already found.
//
// Three credits, three separate owners: first DISCOVERY (the honk and the
// arrival-star scan), first MAPPED (the probes, awarded per body), and first
// FOOTFALL / first-logged biology. A commander who dropped in, honked, FSS'd
// from the entry point and jumped out takes the first one and leaves the other
// two lying there — which is Thailooe YP-X e1-17: 41 bodies discovered by
// someone else, 0 mapped by anyone, 9 bio signals nobody has looked at.
//
// `was_mapped` is locked to the earliest scan and means "sold to Universal
// Cartographics by anyone" (same as was_discovered — see the note in
// firstDiscoveryText). So `was_mapped === false && !mapped` is the honest test
// for "no probe has ever been fired at this body", by them or by you.
//
// The bio inference: a body's genera are only revealed by a DSS probe, so if
// nobody has mapped it, nobody knows what grows there and the x5 first-logged
// bonus is almost certainly still open. Not a proof — you CAN land on an
// unmapped body and stumble onto a plant — which is why the UI says "likely".
function systemClaims(rows) {
  const c = { unmapped: 0, unmappedValue: 0, valueNow: 0, valueMapped: 0,
              bioUnprobed: 0, bioSignals: 0 };
  rows.forEach((r) => {
    const j = r.j;
    const now = bodyValue(r).total, full = bodyValueMapped(r);
    c.valueNow += now;
    c.valueMapped += full;
    if (!j) return;
    const open = probeOpen(j);
    if (open) { c.unmapped++; c.unmappedValue += full - now; }
    const bio = j.biological_count || (j.genera_present || []).length || 0;
    if (bio && open) { c.bioUnprobed++; c.bioSignals += bio; }
  });
  return c;
}

// Authoritative Vista Genomics values (per SPECIES), fetched once from
// /api/bio-values (bio_values.py) so estimates match the game. First-footfall /
// first-logged is a flat x5 of base. Falls back to the cheapest value for a
// genus when only the genus is known (a signal detected, species not yet
// scanned), then a 1M floor.
let BIO_VALUES = null;
async function ensureBioValues() {
  if (BIO_VALUES) return BIO_VALUES;
  try { BIO_VALUES = await api("/api/bio-values"); }
  catch { BIO_VALUES = { species: {}, genusFallback: {}, default: 1000000, firstFootfallMult: 5 }; }
  return BIO_VALUES;
}
const bioFFMult = () => (BIO_VALUES && BIO_VALUES.firstFootfallMult) || 5;
// value of a species ("Frutexa Acus") or bare genus ("Frutexa"); ff => x5.
function bioValueOf(name, ff = false) {
  const t = BIO_VALUES || { species: {}, genusFallback: {}, default: 1000000 };
  const n = (name || "").trim();
  let v = t.species[n];
  if (v == null) v = t.genusFallback[n.split(" ")[0]];
  if (v == null) v = t.default || 1000000;
  return ff ? v * bioFFMult() : v;
}
// Best value we can name for one genus on a body: prefer the confirmed
// species from the organic scan record, else the genus fallback.
function bioValueForGenus(genus, organicEntry) {
  const species = organicEntry && (organicEntry.species || []);
  if (species && species.length) {
    return Math.max(...species.map((sp) => bioValueOf(sp)));
  }
  return bioValueOf(genus);
}

const bodyGravG = (r) => (r.j && r.j.gravity != null ? r.j.gravity / 9.80665 : (r.o && r.o.gravity != null ? r.o.gravity : null));
const bodyRadius = (r) => (r.j && r.j.radius) || (r.o && r.o.radius) || null;

// Box 1 — system stats + physical extremes.
// The three INDEPENDENT channels — valuable vs notable vs anomalous — rendered
// side by side so they never read as one blended "score". A system can top one
// and be blank in the others; that separation is the honest point.
function sysChannelsBox(ch) {
  if (!ch) return "";
  const ex = ch.exploration || {}, no = ch.notable || {}, an = ch.anomaly || {};
  const exBody = ex.value
    ? `<div class="ch-big">${esc(crShort(ex.value))} Cr</div><div class="ch-notes">${esc((ex.notes || []).join(" · ") || "routine")}</div>`
    : `<div class="ch-empty">no notable payday</div>`;
  const noBody = (no.findings || []).length
    ? `<div class="ch-big">${esc(no.score)}</div>` + groupNotableFindings(no.findings).map(([group, finds]) =>
        `<div class="ch-group-head">${esc(group)}</div>` + finds.map((f) =>
          `<div class="ch-find"><span class="ch-cat">${esc(f.category.replace(/_/g, " "))}</span> <span class="muted">${esc(f.detail)}</span></div>`).join("")).join("")
    : `<div class="ch-empty">nothing rare</div>`;
  const anBody = (an.flags || []).length
    ? `<div class="ch-big ch-anom">${esc(an.score)}</div>` + an.flags.map((f) =>
        `<div class="ch-find ch-anom-find">◈ ${esc(f)}</div>`).join("")
    : `<div class="ch-empty">no anomaly signal</div>`;
  return `<div class="channels-row">
    <div class="channel ch-explore"><div class="ch-head">💰 Exploration <span class="muted">value</span></div>${exBody}</div>
    <div class="channel ch-notable"><div class="ch-head">✦ Notable <span class="muted">rarity</span></div>${noBody}</div>
    <div class="channel ch-anomaly"><div class="ch-head">◈ Anomaly <span class="muted">Raxxla-relevant</span></div>${anBody}</div>
  </div>`;
}

// The "post to the community" callout — shown in the system modal only when
// there's something worth bragging about (notable rarity or a Raxxla-relevant
// anomaly signal). Renders the top few findings plus a share button that
// copies the full write-up from buildFindShareText().
function rareFindCardHtml(rec) {
  const notable = rec.channels?.notable?.findings || [];
  const anomaly = rec.channels?.anomaly?.findings || [];
  if (!notable.length && !anomaly.length) return "";
  const items = notable.slice(0, 4).map((f) => `<li>${esc(f.detail)}</li>`)
    .concat(anomaly.slice(0, 3).map((f) => `<li>◈ ${esc(f.detail)}</li>`));
  const more = (notable.length - 4) + (anomaly.length - 3);
  return `<div class="rare-find-card">
    <div class="rare-find-head">
      <span class="rare-find-title">✦ Worth a look</span>
      <button type="button" class="rare-find-share" data-share-find="1">📋 Share this find</button>
    </div>
    <ul class="rare-find-list">${items.join("")}${more > 0 ? `<li class="muted">…and ${esc(more)} more</li>` : ""}</ul>
  </div>`;
}

// Composes a plain-text write-up of a notable system, ready to paste into a
// forum post or Discord — the counterpart to the raw-name/raw-JSON copy
// buttons everywhere else in the app.
function buildFindShareText(rec) {
  const notable = rec.channels?.notable?.findings || [];
  const anomaly = rec.channels?.anomaly?.findings || [];
  const lines = [rec.name];
  const bits = [];
  const d = rowDistance(rec);
  if (d != null) bits.push(`${fmt(d, 1)} LY from ${frameLabel()}`);
  if (rec.star_pos) bits.push(`coords ${rec.star_pos.map((n) => fmt(n, 2)).join(", ")}`);
  if (bits.length) lines.push(bits.join(" · "));
  lines.push("");
  if (notable.length) {
    lines.push("What's notable:");
    notable.forEach((f) => lines.push(`  • ${f.detail}`));
  }
  if (anomaly.length) {
    if (notable.length) lines.push("");
    lines.push("Raxxla-relevant:");
    anomaly.forEach((f) => lines.push(`  ◈ ${f.detail}`));
  }
  lines.push("");
  const cmdr = capName(state.summary?.commander);
  const disc = rec.first_disc_bodies ? " · first to scan " + rec.first_disc_bodies +
    (rec.first_disc_bodies === 1 ? " body" : " bodies") : "";
  lines.push(`— found by CMDR ${cmdr || "?"}${disc}, via Raxxla Hunter`);
  return lines.join("\n");
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-share-find]");
  if (!btn || !currentSystemRec) return;
  copyToClipboard(buildFindShareText(currentSystemRec), btn, "📋 Share this find");
});

function sysStatsBox(rec, rows) {
  const kv = [];
  const push = (k, v) => kv.push(`<div class="sb-k">${k}</div><div class="sb-v">${v}</div>`);
  { const d = rowDistance(rec); push(`Dist. from ${esc(frameLabel())}`, d != null ? `${esc(fmt(d, 1))} LY` : "—"); }
  push("FSS", rec.fully_fss ? "✓ all found" : rec.honked ? `${(rec.fss_progress * 100).toFixed(0)}%` : "not honked");
  push("Bodies", `${esc(_uniqBodyCount(rec))} / ${esc(rec.body_count || "?")}`);
  // "Body" is four different things in the journal and only planets carry a
  // claim you can act on. A star comes free with the honk; a belt cluster can be
  // neither scanned nor probed. Nyeakaa IU-M b8-0 reported "4 bodies · 4 mapped
  // · 4 unsold" for one M star and three belt clusters.
  const types = (rec.star_types && rec.star_types.length)
    ? Array.from(new Set(rec.star_types)).join(", ") : "";
  if (rec.stars) push("Stars", `${esc(rec.stars)}${types ? ` <span class="muted">${esc(types)}</span>` : ""}`);
  else if (types) push("Stars", types);
  if (rec.planets) {
    const parts = [];
    if (rec.terrestrial) parts.push(`${rec.terrestrial} terrestrial`);
    if (rec.gas_giants) parts.push(`${rec.gas_giants} gas giant`);
    push("Planets", `${esc(rec.planets)} <span class="muted">${esc(parts.join(" · "))}</span>`);
  }
  if (rec.belts) push("Belts", `<span title="Belt clusters can't be scanned or probed and carry no value — only worth a look if one holds a signal, which you can only find out by dropping into it.">${esc(rec.belts)} <span class="muted">not scannable</span></span>`);
  const counts = [];
  if (rec.earthlike_count) counts.push(`${rec.earthlike_count} ELW`);
  if (rec.ammonia_count) counts.push(`${rec.ammonia_count} AW`);
  if (rec.neutron_count) counts.push(`${rec.neutron_count} NS`);
  if (rec.black_hole_count) counts.push(`${rec.black_hole_count} BH`);
  if (counts.length) push("Notable", counts.join(" · "));
  // physical extremes
  // Gravity you can actually feel is gravity on something you can LAND on.
  // The app was flagging `high-g!` on Thailooe YP-X e1-17 5 at 6.98 g — a
  // Sudarsky class IV gas giant. Excluding giants isn't enough either: the
  // highest terrestrial there is 3.90 g and is *also* unlandable. The two rules
  // disagree in 151 and 323 systems respectively, so this keys on `landable`
  // and reports the system's true maximum beside it when it's out of reach.
  //
  // Size extremes are terrestrial-only: a gas giant wins on radius every time,
  // which made "largest body" as useless as when it was naming the primary star.
  let hiG = null, small = null, large = null, hiAny = null;
  rows.forEach((r) => {
    const g = bodyGravG(r);
    if (g != null && isProbeable(r.j)) {
      if (!hiAny || g > bodyGravG(hiAny)) hiAny = r;
      if (r.j.landable === true && (!hiG || g > bodyGravG(hiG))) hiG = r;
    }
    if (!isTerrestrial(r.j)) return;
    const rr = bodyRadius(r);
    if (rr != null) { if (!small || rr < bodyRadius(small)) small = r; if (!large || rr > bodyRadius(large)) large = r; }
  });
  if (hiG || hiAny) {
    const best = hiG || hiAny, g = bodyGravG(best);
    const flag = hiG && g >= 3 ? ' <span class="tag high">high-g!</span>' : "";
    const note = !hiG ? ' <span class="muted">· nothing here is landable</span>'
      : (hiAny && hiAny !== hiG
          ? ` <span class="muted" title="${esc(hiAny.name)} — ${bodyGravG(hiAny).toFixed(2)} g, but you can't land on it">· system max ${bodyGravG(hiAny).toFixed(2)} g, unlandable</span>` : "");
    push(hiG ? "Highest gravity <span class=\"muted\">landable</span>" : "Highest gravity",
         `${g.toFixed(2)} g <span class="muted">${esc(best.name)}</span>${flag}${note}`);
  }
  if (large && bodyRadius(large)) push("Largest terrestrial", `${(bodyRadius(large) / 1000).toLocaleString(undefined, { maximumFractionDigits: 0 })} km <span class="muted">${esc(large.name)}</span>`);
  if (small && small !== large && bodyRadius(small)) push("Smallest terrestrial", `${(bodyRadius(small) / 1000).toLocaleString(undefined, { maximumFractionDigits: 0 })} km <span class="muted">${esc(small.name)}</span>`);
  return `<div class="sysbox"><h4>System</h4><div class="sb-grid">${kv.join("")}</div></div>`;
}

// Box 2 — biology quick guide (EDCoPilot-style): genera, status, est. value.
function sysBioBox(rows) {
  const bioRows = rows.filter((r) => (r.j && (r.j.biological_count || (r.j.genera_present || []).length)) || (r.o && r.o.bio));
  if (!bioRows.length) return `<div class="sysbox"><h4>Biology</h4><p class="muted sb-empty">No biological signals recorded.</p></div>`;
  let est = 0, ffEst = 0, yoursBodies = 0, unprobedBodies = 0;
  const items = bioRows.map((r) => {
    const j = r.j || {};
    const genera = (j.genera_present && j.genera_present.length) ? j.genera_present : ((r.o && r.o.genuses) || []);
    const organic = j.organic || {};
    const foot = !!j.footfall;                 // you've set foot here
    const yours = firstDiscoveredByYou(j);
    // A body nobody has probed is a body whose biology nobody has SEEN — genera
    // are only revealed by a DSS scan. Measured on 186 attributed sales from
    // these journals: unprobed bodies paid the ×5 **40 times out of 40**;
    // already-mapped ones, 13 of 117. So this is the stronger predictor of the
    // two, not the weaker one.
    const unprobed = probeOpen(j);
    if (yours) yoursBodies++;
    else if (unprobed) unprobedBodies++;
    let bodyBase = 0;
    const chips = (genera.length ? genera : Array.from({ length: (j.biological_count || r.o.bio || 0) }, () => "?")).map((g) => {
      if (g === "?") return `<span class="biochip">? signal</span>`;
      const p = organic[g];
      const val = bioValueForGenus(g, p);
      est += val; bodyBase += val;
      ffEst += val * bioFFMult();               // ×5 is possible on any species not yet logged by someone
      const cls = p && p.analyse > 0 ? "done" : (p && (p.sample || p.log)) ? "part" : "todo";
      const ic = cls === "done" ? "✓" : cls === "part" ? "◐" : "○";
      const spp = p && p.species && p.species.length ? p.species.join(", ") : g;
      return `<span class="biochip b-${esc(cls)}" title="${esc(spp)} · ${val.toLocaleString()} Cr base · up to ${(val * bioFFMult()).toLocaleString()} if first to log">${esc(ic)} ${esc(g)}</span>`;
    }).join(" ");
    const ffChip = yours
      ? ' <span class="tag good" title="You discovered this body — you\'re almost certainly first to log its species (×5 discovery bonus)">★ first-log likely</span>'
      : unprobed
        ? ' <span class="tag good" title="No probe has ever been fired at this body, so nobody has seen what grows here. Measured on your own sales: 40 of 40 such bodies paid the ×5.">★ ×5 open · unprobed</span>'
        : "";
    // Show base AND the ×5 first-log ceiling per body. Base is what RH can
    // guarantee offline; the ×5 applies per species when nobody has logged it on
    // this body yet — which needs community data RH doesn't have, so it's shown
    // as a ceiling ("up to"), not asserted. Tools like EDCoPilot that DO have
    // that data show the ×5 directly; this makes RH's number span the same range
    // rather than reading low.
    const bodyFf = bodyBase * bioFFMult();
    // A body whose signals came from the FSS has a count but no genus, and a
    // genus is where the value comes from. Rendering that as "0" read like
    // worthless; it means unmeasured.
    const valSpan = !bodyBase
      ? `<span class="muted">value unknown until probed</span>`
      : bodyFf > bodyBase
        ? `${esc(crShort(bodyBase))} <span class="muted">· up to ${esc(crShort(bodyFf))} first-log</span>`
        : crShort(bodyBase);
    return `<div class="sb-bio"><span class="sb-bio-body">${esc(r.name)}${foot ? ' <span class="tag good">👣</span>' : ""}${ffChip}</span> <span class="muted">${esc(j.biological_count || (r.o && r.o.bio) || genera.length)} bio · ${valSpan}</span><div class="sb-bio-genera">${chips}</div></div>`;
  }).join("");
  // With no genus, there is no value: an FSS body signal says "1 biological",
  // not which one, and Vista pays 500k for a Bacterium and 20M for a Stratum.
  // So don't guess a number — say WHY it's blank, which is itself the lead:
  // nobody has probed these, so nobody has logged them either.
  const parts = [];
  if (est > 0) parts.push(`≈ ${(est / 1e6).toFixed(1)}M base`);
  if (ffEst > 0) parts.push(`up to ${(ffEst / 1e6).toFixed(1)}M if first to log`);
  if (yoursBodies) parts.push(`★ ${yoursBodies} bod${yoursBodies > 1 ? "ies" : "y"} you discovered`);
  if (unprobedBodies) parts.push(`⬡ ${unprobedBodies} nobody has probed`);
  if (!est && !ffEst) parts.push("genera unknown until probed");
  return `<div class="sysbox"><h4>Biology <span class="muted">${esc(parts.join(" · "))}</span></h4>${items}</div>`;
}

// Box 3 — body value quick view: what the system is worth now, what it pays if
// you probe it, and how much of that is still nobody's.
function sysValueBox(rows) {
  let firstDisc = 0, anyEst = false;
  const claims = systemClaims(rows);
  const valued = rows.map((r) => {
    const v = bodyValue(r); if (v.est && v.total) anyEst = true;
    const full = bodyValueMapped(r);
    // was_discovered is locked to the FIRST scan, so on its own it answers
    // "was anyone ahead of me" — not "have I cashed this in". Without the
    // `sold` check this counts value already banked, forever.
    const unclaimed = firstDiscoveredByYou(r.j) && !r.j.sold;
    if (unclaimed) firstDisc += v.total;
    return { name: r.name, type: r.type, total: v.total, full, unclaimed,
             unmapped: probeOpen(r.j) };
  }).filter((v) => v.full > 0).sort((a, b) => b.full - a.full);
  if (!valued.length) return `<div class="sysbox"><h4>Value</h4><p class="muted sb-empty">Pull EDSM &amp; Spansh, or scan bodies, for values.</p></div>`;
  // Sorted and priced by the MAPPED number: the list is a probe target order,
  // and an untouched high-metal world outranks a star that already pays more.
  const top = valued.slice(0, 5).map((v) =>
    `<div class="sb-val-row"><span class="${v.unclaimed ? "sb-first" : ""}">${v.unclaimed ? "★ " : ""}${esc(v.name)}</span>` +
    `<span class="muted">${esc(v.type || "")}</span><span class="sb-val"${v.full > v.total ? ` title="${v.total.toLocaleString()} Cr as it stands — the rest needs probes"` : ""}>${v.full.toLocaleString()}${v.full > v.total ? "*" : ""}</span></div>`).join("");
  return `<div class="sysbox"><h4>Value <span class="muted">${anyEst ? "est." : ""}</span></h4>` +
    `<div class="sb-val-hd"><div><span class="sb-big">${(claims.valueMapped / 1e6).toFixed(2)}M</span><span class="sb-cap">full scan + map</span></div>` +
    (claims.unmappedValue > 0
      ? `<div title="Nobody has probed ${esc(claims.unmapped)} ${claims.unmapped === 1 ? "body" : "bodies"} here — that gap is the first-mapped bonus, still unclaimed"><span class="sb-big sb-first">+${(claims.unmappedValue / 1e6).toFixed(2)}M</span><span class="sb-cap">⬡ unprobed — first-map open</span></div>` : "") +
    (firstDisc ? `<div><span class="sb-big sb-first">${(firstDisc / 1e6).toFixed(2)}M</span><span class="sb-cap">★ your first-disc, unsold</span></div>` : "") +
    `</div><div class="sb-val-list">${top}</div></div>`;
}

// What we can honestly say about who discovered a system, from the journal
// alone. The trap this fixes: `in_dump` (the id64 being in the community Spansh
// dump) was treated as "someone else got here first" — but the dump contains
// your OWN uploads, so your discoveries were being credited to "the community".
// `first_discovery` comes from WasDiscovered on your earliest arrival-star scan,
// which is the real signal: True = nobody had sold it to Universal Cartographics
// when you first scanned, i.e. you discovered it, whether or not it's since been
// uploaded (by you) to the dump.
function firstDiscoveryText(rec) {
  if (rec.first_discovery === true) return "★ system — you discovered it";
  if (rec.first_discovery === false) {
    // Sold to UC before your earliest journal scan. Can't tell from the journal
    // whether that was another commander or a pre-journal you — so don't assert
    // "the community", which misled when EDSM in fact credits you.
    return "logged before your earliest scan";
  }
  return rec.in_dump ? "known to the community" : "— (arrival star not scanned)";
}

// --- resource export: one system's mining, for someone else (system_export.py) ---
//
// The picture is drawn from the server's answer alone. A preview's answer never
// held a name or a position, so nothing here can put one back.
const SX_W = 1600, SX_COL = 178, SX_COLS = 8;
const sxClip = (v, n) => { v = String(v ?? "").replace(/[\u0000-\u001f]/g, " "); return esc(v.length > n ? `${v.slice(0, n - 1)}…` : v); };
const sxLs = (v) => v == null ? "" : v < 10000 ? `${Math.round(v).toLocaleString("en-US")} ls` : `${(v / 1000).toFixed(1)}k ls`;
const sxFound = (p, n = 4) => p.minerals.slice(0, n).map((m) => m.name + (m.tons ? ` ${m.tons.toLocaleString("en-US")} t` : "")
  + (m.hotspots ? ` ×${m.hotspots}` : "")).join(", ") + (p.minerals.length > n ? ` +${p.minerals.length - n}` : "");

// A 2 before A 10, and a planet, then its rings, then its moons.
const sxNameKey = (name) => name.replace(/ (\S+ Ring)$/, " 0$1");
const sxByName = (a, b) => sxNameKey(a.name).localeCompare(sxNameKey(b.name), "en", { numeric: true });

// Stars down the side, each with its planets across and their moons beneath.
function sxMap(doc, top) {
  const places = new Map(doc.places.map((p) => [p.rank, p])), all = [...doc.map].sort(sxByName), out = [];
  const moons = (id, depth) => all.filter((b) => !b.star && b.orbits === id).flatMap((b) => [[b, depth], ...(depth < 6 ? moons(b.id, depth + 1) : [])]);
  // What's at a body goes in a coloured tag beside its name; the list has the same names.
  // A big system gets a line per moon, without its distance (the list has it).
  const dense = all.length > 30;
  const bare = (k) => { const p = places.get(k); return p.kind === "ring" && !p.minerals.length; };
  const lines = (b) => {
    const rings = dense ? b.ranks.filter(bare) : [];
    return [...b.ranks.filter((k) => !rings.includes(k)).map((k) => [k]), ...(rings.length ? [rings] : [])];
  };
  const tall = ([b, depth]) => dense && depth ? 26 + 24 * Math.max(0, lines(b).length - 1) : 50 + 24 * lines(b).length;
  const badges = (ranks, x, y, width) => {
    const p = places.get(ranks[0]), c = SX_LABEL[p.label][2];
    const what = ranks.length > 1 ? `${ranks.length} rings` : p.minerals.length ? p.minerals[0].name : p.kind === "ring" ? "Ring" : `${p.locations} loc.`;
    return `<rect x="${x}" y="${y - 6}" width="13" height="13" rx="3" fill="${c}"/><text x="${x + 19}" y="${y + 6}" class="xs" style="fill:${c}">${sxClip(what, width)}</text>`;
  };
  const cell = ([b, depth], x, y) => {
    if (dense && depth) {
      const tx = x + 24 + depth * 8, bx = tx + Math.max(44, 6 + 10 * Math.min(b.name.length, 9));
      return `<circle cx="${tx - 13}" cy="${y + 11}" r="6" fill="${orreryBodyColor({ planet_class: b.type })}"/>
        <text x="${tx}" y="${y + 17}" class="b s">${sxClip(b.name, 9)}</text>${lines(b).map((l, i) => badges(l, bx, y + 11 + i * 24, 10)).join("")}`;
    }
    const r = depth ? 7 : Math.max(8, Math.min(17, 5 + Math.sqrt((b.radius_m || 0) / 1e6) * 1.5)), cx = x + 18 + depth * 12, tx = x + 42 + depth * 12;
    return `<circle cx="${cx}" cy="${y + 18}" r="${r.toFixed(1)}" fill="${orreryBodyColor({ planet_class: b.type })}"/>
      <text x="${tx}" y="${y + 16}" class="b s">${sxClip(b.name, 13)}</text><text x="${tx}" y="${y + 33}" class="m xs">${sxLs(b.distance_ls)}</text>
      ${lines(b).map((l, i) => badges(l, tx, y + 50 + i * 24, depth ? 14 : 16)).join("")}`;
  };
  const row = (star, bodies) => {
    const columns = bodies.map((b) => [[b, 0], ...moons(b.id, 1)]);
    if (!star && !columns.length) return;
    let first = true;
    for (let i = 0; i < Math.max(1, columns.length); i += SX_COLS) {
      const line = columns.slice(i, i + SX_COLS), high = Math.max(star && first ? 120 : 60, ...line.map((c) => c.reduce((n, x) => n + tall(x), 0)));
      out.push(`<line x1="40" y1="${top}" x2="${SX_W - 40}" y2="${top}" stroke="#223052"/>`);
      if (first) out.push(star ? `<circle cx="72" cy="${top + 44}" r="24" fill="#ffd633"/><text x="72" y="${top + 90}" text-anchor="middle" class="b s">${star.name === doc.system.name ? "Star" : sxClip(star.name, 9)}</text>
        <text x="72" y="${top + 109}" text-anchor="middle" class="m xs">${sxClip(star.type, 9)}${star.distance_ls ? ` · ${sxLs(star.distance_ls)}` : ""}</text>`
        : `<text x="40" y="${top + 36}" class="m xs">Around</text><text x="40" y="${top + 54}" class="m xs">more than</text><text x="40" y="${top + 72}" class="m xs">one star</text>`);
      if (first && star) star.ranks.forEach((k, j) => { const p = places.get(k); out.push(`<rect x="${40 + j * 18}" y="${top + 4}" width="13" height="13" rx="3" fill="${SX_LABEL[p.label][2]}"/>`); });
      line.forEach((c, j) => { let y = top + 8; for (const x of c) { out.push(cell(x, 150 + j * SX_COL, y)); y += tall(x); } });
      top += high + 18; first = false;
    }
  };
  const planets = all.filter((b) => !b.star && b.orbits == null);
  all.filter((b) => b.star).forEach((s) => row(s, planets.filter((b) => b.around === s.id)));
  row(null, planets.filter((b) => b.around == null));
  return { svg: out.join("\n"), y: top };
}

function resourceSheet(doc) {
  const full = doc.detail === "full", out = [];
  const kinds = Object.entries(SX_LABEL).filter(([k]) => doc.counts[k]);
  const title = full ? doc.system.name : "Mining system for sale";
  const sub = full ? [doc.system.from_sol_ly != null ? `${doc.system.from_sol_ly.toLocaleString("en-US", { maximumFractionDigits: 0 })} ly from Sol` : "",
    doc.system.all_bodies_found ? "every body found" : "not every body has been scanned"].filter(Boolean).join(" · ") : [doc.from_sol && `${doc.from_sol} from Sol`, "name, layout and coordinates come with the full version"].filter(Boolean).join(" · ");
  out.push(`<text x="40" y="66" class="t">${sxClip(title, 50)}</text><text x="40" y="102" class="p">${esc(sub)}</text>`);
  let y = 146;
  kinds.forEach(([k, [label, , c, what]]) => { out.push(`<rect x="40" y="${y - 17}" width="22" height="22" rx="4" fill="${c}"/><text x="74" y="${y}" class="s"><tspan class="b">${doc.counts[k]} ${label.toLowerCase()}</tspan><tspan class="m">  ${esc(what)}</tspan></text>`); y += 30; });
  if (full) {
    out.push(`<text x="40" y="${y + 26}" class="h">SYSTEM MAP</text><text x="${SX_W - 40}" y="${y + 26}" text-anchor="end" class="m xs">Not to scale. Colours match the key above. loc. = mining locations, ×3 = 3 hotspots</text>`);
    const map = sxMap(doc, y + 42);
    out.push(map.svg); y = map.y;
  }
  y += 34;
  out.push(`<text x="40" y="${y}" class="h">WHERE TO START</text>`);
  y += 34;
  // A client can ask about "number 3" in a preview, where there's no name to use.
  const tag = (p, x, at) => full ? `<rect x="${x + 6}" y="${at - 14}" width="18" height="18" rx="4" fill="${SX_LABEL[p.label][2]}"/>`
    : `<rect x="${x}" y="${at - 16}" width="40" height="22" rx="4" fill="${SX_LABEL[p.label][2]}"/><text x="${x + 20}" y="${at + 1}" class="k s">${p.rank}</text>`;
  const head = (x, t) => `<text x="${x}" y="${y}" class="m xs">${t}</text>`;
  // Places with nothing to tell apart but their numbers share lines once there are many.
  // Mined and probed places stay best first; the untried ones have nothing to rank, so they go by name.
  const known = doc.places.filter((p) => p.minerals.length), untried = doc.places.filter((p) => !p.minerals.length);
  if (full) untried.sort(sxByName);
  const places = [...known, ...untried];
  const plain = places.filter((p) => !p.minerals.length && !p.why.startsWith("Untried.")), packed = plain.length > 12 ? plain : [];
  if (packed.length < doc.places.length) out.push(head(100, full ? "Place" : "Type"), head(full ? 270 : 420, "What's known"), head(1080, "Locations"), head(1200, "Gravity"), head(1320, "From arrival"));
  else y -= 44;
  const grid = (items, columns, draw) => {
    const deep = Math.ceil(items.length / columns), wide = (SX_W - 80) / columns;
    for (let i = 0; i < deep; i++) out.push(`<line x1="40" y1="${y + 11 + i * 34}" x2="${SX_W - 40}" y2="${y + 11 + i * 34}" stroke="#1a2542"/>`);
    items.forEach((item, i) => out.push(draw(item, 40 + Math.floor(i / deep) * wide, y + 34 * (1 + i % deep))));
    y += 34 * deep;
  };
  for (const p of places.filter((q) => !packed.includes(q))) {
    y += 34;
    const c = SX_LABEL[p.label][2], what = p.minerals.length ? sxFound(p) : p.why;
    out.push(`<line x1="40" y1="${y - 23}" x2="${SX_W - 40}" y2="${y - 23}" stroke="#1a2542"/>${tag(p, 40, y)}
      <text x="100" y="${y}" class="b s">${sxClip(full ? p.name : p.type || p.kind, full ? 16 : 30)}</text><text x="${full ? 270 : 420}" y="${y}" class="s"${p.minerals.length ? ` style="fill:${c}"` : ""}>${sxClip(what, full ? 82 : 66)}</text>
      <text x="1080" y="${y}" class="s">${esc(p.locations || "")}</text><text x="1200" y="${y}" class="s">${esc(full ? (p.gravity_g != null ? `${p.gravity_g.toFixed(2)} g` : "") : p.gravity || "")}</text>
      <text x="1320" y="${y}" class="s">${esc(full ? sxLs(p.distance_ls) : p.distance || "")}</text>`);
  }
  if (packed.length) {
    y += 44;
    out.push(`<text x="40" y="${y}" class="m xs">Minerals unknown. loc. = mining locations; rings haven't been probed.</text>`);
    grid(packed, full ? 3 : 2, (p, x, at) => {
      const gravity = p.gravity_g != null ? `${p.gravity_g.toFixed(2)} g` : p.gravity ? `${p.gravity.toLowerCase()} gravity` : "";
      const facts = [p.locations && `${p.locations} loc.`, gravity, full ? sxLs(p.distance_ls) : p.distance].filter(Boolean).join(" · ");
      return `${tag(p, x, at)}
        <text x="${x + 54}" y="${at}" class="b s">${sxClip(full ? p.name : p.type || p.kind, full ? 16 : 25)}</text><text x="${x + (full ? 210 : 300)}" y="${at}" class="s">${sxClip(facts, full ? 34 : 50)}</text>`;
    });
  }
  if (!doc.places.length) { y += 34; out.push(`<text x="40" y="${y}" class="m s">Nothing to mine is known here.</text>`); }
  const deposits = doc.places.flatMap((p) => (p.deposits || []).map((d) => ({ ...d, place: p.name })));
  if (deposits.length) {
    y += 54;
    out.push(`<text x="40" y="${y}" class="h">MAPPED DEPOSITS</text>`);
    y += 34;
    out.push(head(40, "Place"), head(170, "Deposit"), head(440, "Latitude, longitude"), head(700, "Size"), head(960, "Rig spots"), head(1080, "What's known"));
    for (const d of deposits) {
      y += 34;
      const cell = (x, v, cls = "s") => `<text x="${x}" y="${y}" class="${cls}">${v}</text>`;
      const known = Object.entries(d.tons).map(([k, t]) => `${k} ${t.toLocaleString("en-US")} t`).join(", ")
        || [d.survey.mineral, d.survey.density && `${d.survey.density} density`].filter(Boolean).join(", ");
      const size = [d.span_m && `${Math.round(d.span_m).toLocaleString("en-US")} m across`, d.area_m2 && `${Math.round(d.area_m2).toLocaleString("en-US")} m²`].filter(Boolean).join(", ");
      out.push(`<line x1="40" y1="${y - 23}" x2="${SX_W - 40}" y2="${y - 23}" stroke="#1a2542"/>`, cell(40, sxClip(d.place, 14), "b s"), cell(170, sxClip(d.name, 26)),
        cell(440, `${d.lat.toFixed(4)}, ${d.lon.toFixed(4)}`), cell(700, size), cell(960, d.rigs.length || ""), cell(1080, sxClip(known, 48)));
    }
  }
  const table = (title, columns, rows) => {
    if (!rows.length) return;
    y += 54;
    out.push(`<text x="40" y="${y}" class="h">${title}</text>`);
    y += 34;
    out.push(...columns.map(([x, t]) => head(x, t)));
    for (const cells of rows) {
      y += 34;
      out.push(`<line x1="40" y1="${y - 23}" x2="${SX_W - 40}" y2="${y - 23}" stroke="#1a2542"/>`,
        ...cells.map((v, i) => `<text x="${columns[i][0]}" y="${y}" class="${i ? "" : "b "}s">${v}</text>`));
    }
  };
  const HOW = { sampled: "Sampled", seen: "Seen, not fully sampled", "probe only": "Found by probe, species unknown" };
  table("BIOLOGY", [[40, "Place"], [270, "Species"], [700, "How known"], [1080, "Base value"]], (doc.biology || []).flatMap((b) => [
    ...b.found.map((s) => [sxClip(b.name, 20), sxClip(s.name, 40), HOW[s.status], s.value ? `${s.value.toLocaleString("en-US")} Cr` : ""]),
    ...(b.unidentified ? [[sxClip(b.name, 20), `${b.unidentified} more not identified`, "", ""]] : [])]));
  const ground = doc.materials || [], any = (b) => Object.keys({ ...b.rigs, ...b.rocks }).length;
  table("RAW MATERIALS FOUND", [[40, "Place"], [170, "From the mining rigs"], [920, "Per 100 t of ore"], [1080, "From rocks and crystals"]], ground.filter(any).map((b) => [
    sxClip(b.name, 13), sxClip(sxMost(b.rigs, 7), 88), b.rigs_per_100_t ?? "", sxClip(sxMost(b.rocks, 4), 54)]));
  const maybe = [...ground].sort(sxByName).filter((b) => b.suspected.length || b.geological_sites);
  if (maybe.length) {
    y += 54;
    out.push(`<text x="40" y="${y}" class="h">SUSPECTED RAW MATERIALS</text><text x="${SX_W - 40}" y="${y}" text-anchor="end" class="m xs">Rarest first, from the planet scan. For rocks and crystals: it doesn't predict what rigs bring up.</text>`);
    y += 10;
    grid(maybe, 2, (b, x, at) => `<text x="${x}" y="${at}" class="b s">${sxClip(b.name, 13)}</text><text x="${x + 130}" y="${at}" class="s">${
      sxClip([b.suspected.slice(0, 3).map((m) => `${m.name} ${m.percent}%`).join(", "), b.geological_sites && sxCount(b.geological_sites, "geological site")].filter(Boolean).join(" · "), 70)}</text>`);
  }
  table("SEEN ON THE GROUND", [[40, "Place"], [270, "Note"]], (doc.notes || []).flatMap((n) =>
    sxWrap(n.text, 125).map((line, i) => [i ? "" : sxClip(n.name, 20), sxClip(line, 126)])));
  table("MARKED PICTURES", [[40, "Place"], [270, "Picture"], [860, "Marked"]], (doc.pictures || []).map((p) => [
    sxClip(p.name, 20), sxClip(p.title || p.file.split("/").pop(), 58), sxClip(pxCounts(p.marks), 70)]));
  y += 50;
  const adds = { deposits: "deposit outlines and rig layouts", biology: "biology", materials: "raw materials", notes: "notes from the ground", pictures: "marked-up pictures", survey: "every star and planet, with a 3D view" };
  const mapped = full ? 0 : doc.places.reduce((n, p) => n + p.mapped_deposits, 0);
  const notes = ["A planet scan counts mining locations but never says what they hold. Possible places are leads.",
    doc.priced_on ? `Mined places come first, by what came out of them, then probed ones by what sells for most, on the game's average prices from ${doc.priced_on} on.` : "",
    mapped ? `The full version adds ${sxCount(mapped, "mapped deposit")} with coordinates.` : "",
    (doc.full_adds || []).length ? `The full version also has ${doc.full_adds.map((k) => adds[k]).join(", ")}.` : ""].filter(Boolean);
  notes.forEach((n) => { out.push(`<text x="40" y="${y}" class="m xs">${esc(n)}</text>`); y += 22; });
  out.push(`<text x="${SX_W - 40}" y="${y - 22}" text-anchor="end" class="m xs">${doc.surveyor ? `Surveyed by CMDR ${sxClip(capName(doc.surveyor), 30)} · ` : ""}${esc(doc.exported_on)} · Raxxla Hunter</text>`);
  const h = Math.ceil(y + 10);
  return { h, svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${SX_W}" height="${h}" viewBox="0 0 ${SX_W} ${h}">
    <style>svg { font: 20px "Segoe UI", "Noto Sans", Arial, sans-serif; } text { fill: #d8e1f2; white-space: pre; } .t { font-size: 42px; font-weight: 700; } .p { font-size: 22px; fill: #4dd0e1; }
      .h { font-size: 17px; font-weight: 700; fill: #ff8c1a; letter-spacing: 1px; } .b { font-weight: 700; } .m { fill: #8f9dbf; } .s { font-size: 18px; } .xs { font-size: 15px; }
      .k { fill: #0a0e1a; font-weight: 700; text-anchor: middle; }</style>
    <rect width="${SX_W}" height="${h}" fill="#0a0e1a"/><rect width="${SX_W}" height="6" fill="#ff8c1a"/>${out.join("\n")}</svg>` };
}
// Biggest first: a JSON object arrives in alphabetical order.
function sxMost(amounts, show) {
  const all = Object.entries(amounts).sort((a, b) => b[1] - a[1]);
  return all.slice(0, show).map(([k, n]) => `${k} ${n.toLocaleString("en-US")}`).join(", ") + (all.length > show ? ` +${all.length - show} more` : "");
}

function sxWrap(text, width) {
  const lines = [""];
  for (const word of text.split(" ")) {
    const last = lines[lines.length - 1];
    if (last && last.length + word.length + 1 > width) lines.push(word); else lines[lines.length - 1] = last ? `${last} ${word}` : word;
  }
  return lines;
}

const SX_SECTIONS = [["survey", "Whole system for the 3D view", "Nothing scanned here"], ["biology", "Biology", "Nothing found growing here"],
  ["materials", "Raw materials", "No landable body scanned here"], ["notes", "Body notes", "Write one below first"]];

// Extra sections, off until ticked. One with nothing to show can't be.
function resourceSections(has, on) {
  return `<span class="muted">Also include:</span>${SX_SECTIONS.map(([k, label, empty]) =>
    `<label class="muted"${has[k] ? "" : ` title="${empty}"`}><input type="checkbox" data-sx-section="${k}"${on.has(k) && has[k] ? " checked" : ""}${has[k] ? "" : " disabled"}> ${label}</label>`).join("")}`;
}

function resourceNotes(notes) {
  return Object.entries(notes).map(([body, text]) => `<div class="cr-sub"><b>${esc(body)}</b> ${esc(text)}
    <button type="button" class="btn-link" data-sx-note-edit="${esc(body)}">Edit</button> <button type="button" class="btn-link" data-sx-note-remove="${esc(body)}">Remove</button></div>`).join("");
}

// --- marked pictures: hotspots and signals on a screenshot (marked_pictures.py) ---
const PX_KINDS = { hotspot: ["Hotspot", "#4dd0e1"], location: ["Mining location", "#ffd479"], biology: ["Biology", "#6bd16b"],
  geology: ["Geology", "#ff8c1a"], other: ["Other", "#d8e1f2"] };
const PX_W = 1600, PX_TOP = 84, PX_FOOT = 52;
const pxHigh = (p) => Math.round(PX_W * p.height / p.width);

function pxCounts(marks) {
  return Object.entries(PX_KINDS).map(([k, [label]]) => [label, marks.filter((m) => m.kind === k).length]).filter(([, n]) => n)
    .map(([label, n]) => `${label} ${n}`).join(", ") || "No marks";
}

function pxMarksSvg(p) {
  return p.marks.map((m, i) => {
    const [kind, colour] = PX_KINDS[m.kind], x = m.x * PX_W, y = PX_TOP + m.y * pxHigh(p), left = m.x > 0.75;
    return `<g data-mark="${i}"><circle cx="${x}" cy="${y}" r="30" fill="#000" fill-opacity="0"/>
      <circle cx="${x}" cy="${y}" r="17" fill="none" stroke="#0a0e1a" stroke-width="9"/><circle cx="${x}" cy="${y}" r="17" fill="none" stroke="${colour}" stroke-width="4"/>
      <text x="${x + (left ? -28 : 28)}" y="${y + 9}" text-anchor="${left ? "end" : "start"}" font-size="26" font-weight="700" fill="${colour}" stroke="#0a0e1a" stroke-width="7" stroke-linejoin="round" paint-order="stroke">${sxClip(m.label || kind, 40)}</text></g>`;
  }).join("");
}

// The whole picture. No <style>: the editor puts this straight into the page.
function markedPicture(p, href) {
  const high = pxHigh(p), h = PX_TOP + high + PX_FOOT, used = Object.entries(PX_KINDS).filter(([k]) => p.marks.some((m) => m.kind === k));
  let x = 40;
  const legend = used.map(([k, [label, colour]]) => {
    const text = `${label} (${p.marks.filter((m) => m.kind === k).length})`, at = x;
    x += 50 + text.length * 11;
    return `<circle cx="${at + 9}" cy="${h - 26}" r="8" fill="none" stroke="${colour}" stroke-width="3"/><text x="${at + 26}" y="${h - 19}" font-size="19" fill="#d8e1f2">${text}</text>`;
  }).join("");
  return { h, svg: `<svg xmlns="http://www.w3.org/2000/svg" width="${PX_W}" height="${h}" viewBox="0 0 ${PX_W} ${h}" font-family="Segoe UI, Noto Sans, Arial, sans-serif">
    <rect width="${PX_W}" height="${h}" fill="#0a0e1a"/><rect width="${PX_W}" height="6" fill="#ff8c1a"/>
    <text x="40" y="56" font-size="34" font-weight="700" fill="#d8e1f2" data-px="body">${sxClip(p.body, 48)}</text>
    <text x="${PX_W - 40}" y="54" text-anchor="end" font-size="23" fill="#4dd0e1" data-px="title">${sxClip(p.title, 56)}</text>
    <image href="${esc(href)}" x="0" y="${PX_TOP}" width="${PX_W}" height="${high}" preserveAspectRatio="none"/>
    <g data-px="marks">${pxMarksSvg(p)}</g><g data-px="legend">${legend}</g>
    <text x="${PX_W - 40}" y="${h - 19}" text-anchor="end" font-size="17" fill="#8f9dbf">Raxxla Hunter</text></svg>` };
}

function resourcePictures(saved, picked) {
  if (!saved.length) return "";
  return `<span class="muted" title="A picture you leave out isn't mentioned to the client at all">Pictures to include:</span>${saved.map((p) => {
    const name = `${p.body}${p.title ? ` · ${p.title}` : ""}`;
    return `<span class="px-row"><label class="muted"><input type="checkbox" data-sx-picture="${esc(p.id)}"${picked.has(p.id) ? " checked" : ""}> ${esc(name)} (${esc(sxCount(p.marks.length, "mark"))})</label>
      <button type="button" class="btn-link" data-px-edit="${esc(p.id)}">Edit</button> <button type="button" class="btn-link" data-px-remove="${esc(p.id)}">Remove</button></span>`;
  }).join("")}`;
}

// Your saved deposits, to put in one by one. Nothing is picked to begin with.
function resourceChoices(choices, picked) {
  if (!choices.length) return "";
  return `<span class="muted" title="A deposit you leave out isn't mentioned to the client at all">Deposits to include:</span>${choices.map((c) => {
    const tons = Object.values(c.tons).reduce((a, b) => a + b, 0);
    return `<label class="muted"><input type="checkbox" data-sx-deposit="${esc(c.uid)}"${picked.has(c.uid) ? " checked" : ""}> ${esc(c.place)} · ${esc(c.name)}${tons ? ` (${esc(tons.toLocaleString("en-US"))} t)` : ""}</label>`;
  }).join("")}`;
}
// --- end resource export drawing ---

const resourceExport = { seq: 0, sheet: null, doc: null, query: "", name: "", picked: new Set(), sections: new Set(), outlines: [], notes: {}, pics: new Set(), saved: [], subjects: [], pictures: [] };

function closeResourceExport() {
  resourceExport.seq++;
  resourceExport.sheet = null;
  closePictureEditor();
  $("#sysinfo-export").classList.add("hidden");
  $("#sysinfo-export-img").removeAttribute("src");
}

function openResourceExport() {
  if (!sysinfoState.name || !pxCanLeave()) return;
  $("#sysinfo-export").classList.remove("hidden");
  $("#sysinfo-export-detail").value = "full";
  Object.assign(resourceExport, { picked: new Set(), sections: new Set(["survey"]), notes: {}, pics: new Set(), saved: [], subjects: [], pictures: [] });
  closePictureEditor();
  $("#sysinfo-export-pictures").open = false;
  ["deposits", "pics", "sections", "note-list", "note-body", "extra"].forEach((k) => { $(`#sysinfo-export-${k}`).innerHTML = ""; });
  $("#sysinfo-export-note-text").value = "";
  $("#sysinfo-export-notes").open = false;
  drawResourceExport();
}

async function drawResourceExport() {
  const x = resourceExport, seq = ++x.seq, name = sysinfoState.name, note = $("#sysinfo-export-note");
  const full = $("#sysinfo-export-detail").value === "full";
  const buttons = [$("#sysinfo-export-save"), $("#sysinfo-export-picture")];
  buttons.forEach((b) => { b.disabled = true; });
  x.sheet = null;
  $("#sysinfo-export-title").textContent = `Resource export: ${name}`;
  note.textContent = "Working it out…";
  const query = `detail=${full ? "full" : "preview"}${[...x.picked].map((id) => `&deposits=${encodeURIComponent(id)}`).join("")}${x.picked.size ? "&sections=deposits" : ""}${[...x.sections].map((k) => `&sections=${k}`).join("")}${[...x.pics].map((id) => `&pictures=${encodeURIComponent(id)}`).join("")}`;
  let doc, outlines = [], pictures = [];
  try { doc = await api(`/api/system/${encodeURIComponent(name)}/resources?${query}`); } catch { doc = null; }
  if (full && doc && x.picked.size) {
    try {
      const [{ deposits }, { ore }] = await Promise.all([api("/api/mining/deposits"), api("/api/mining/deposits/ore")]);
      outlines = deposits.filter((d) => x.picked.has(d.uid) && d.shape).map((d) => ({ uid: d.uid, name: d.name, svg: depositPicture(d, ore[d.uid]) }));
    } catch { doc = null; }     // never a package that's quietly missing its pictures
  }
  if (full && doc && x.pics.size) {
    try {
      pictures = await Promise.all((doc.saved_pictures || []).filter((p) => x.pics.has(p.id)).map(async (p) =>
        ({ id: p.id, name: p.title || p.body, ...markedPicture(p, await pxDataUrl(await pxImage(name, p.id))) })));
    } catch { doc = null; }
  }
  if (seq !== x.seq) return;      // another system or version was asked for since
  if (!doc || doc.error) { note.textContent = "Couldn't work out this system's resources. Your saved deposits, notes or pictures may be unreadable."; $("#sysinfo-export-img").removeAttribute("src"); return; }
  Object.assign(x, { doc, query, name, outlines, pictures, sheet: resourceSheet(doc) });
  if (doc.choices) $("#sysinfo-export-deposits").innerHTML = resourceChoices(doc.choices, x.picked);
  if (doc.has) {
    $("#sysinfo-export-sections").innerHTML = resourceSections(doc.has, x.sections);
    showResourceNotes(doc.body_notes);
    Object.assign(x, { saved: doc.saved_pictures, subjects: doc.subjects });
    $("#sysinfo-export-pics").innerHTML = resourcePictures(x.saved, x.pics);
    const bodies = $("#sysinfo-export-note-body");
    if (!bodies.options.length) bodies.innerHTML = doc.bodies.map((b) => `<option>${esc(b)}</option>`).join("");
  }
  $("#sysinfo-export-extra").innerHTML = outlines.map((o) => `<img class="sx-img" alt="Outline and rig layout of ${esc(o.name)}" src="data:image/svg+xml;charset=utf-8,${encodeURIComponent(o.svg)}">`).join("")
    + pictures.map((p) => `<img class="sx-img" alt="Marked picture of ${esc(p.name)}" src="data:image/svg+xml;charset=utf-8,${encodeURIComponent(p.svg)}">`).join("");
  const img = $("#sysinfo-export-img");
  img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(x.sheet.svg)}`;
  img.alt = `${full ? name : "Preview"}: ${sxCount(doc.places.length, "place")} to mine, ranked`;
  const something = doc.places.length || ["biology", "materials", "notes", "pictures"].some((k) => (doc[k] || []).length) || doc.survey || (doc.full_adds || []).length;
  buttons.forEach((b) => { b.disabled = !something; });
  note.textContent = !something ? "Nothing to mine is known here. Tick a section to export what else there is."
    : full ? "The package holds these pictures, the lists as spreadsheets, the data file, and the preview version in its own folder." : "Safe to send before payment: distances, gravity and location counts are ranges, and the map is left out because a system's layout can be looked up. Tons you mined are exact.";
}

// The picture editor. `px` is null when it's shut.
let px = null, pxSeq = 0;
const pxStatus = (text, warn = false) => { $("#px-status").textContent = text; $("#px-status").classList.toggle("mn-warn", warn); };
const pxCanLeave = () => !px || !px.dirty || confirm("Leave this picture? Your marks on it aren't saved.");

async function pxImage(system, id) {
  const r = await fetch(`/api/system/${encodeURIComponent(system)}/pictures/${encodeURIComponent(id)}`);
  if (!r.ok) throw new Error("picture");
  return r.blob();
}

const pxDataUrl = (blob) => new Promise((done, failed) => {
  const reader = new FileReader();
  reader.onload = () => done(reader.result);
  reader.onerror = failed;
  reader.readAsDataURL(blob);
});

function closePictureEditor() {
  pxSeq++;
  px = null;
  $("#px-editor").classList.add("hidden");
  $("#px-stage").innerHTML = "";
  $("#px-shot").value = "";
  pxStatus("");
}

async function loadPictureShots() {
  const { name } = sysinfoState;
  let shots = [];
  try { ({ shots } = await api(`/api/system/${encodeURIComponent(name)}/pictures`)); } catch { /* choosing a file still works */ }
  if (name !== sysinfoState.name) return;
  const was = $("#px-shot").value;
  $("#px-shot").innerHTML = `<option value="">${shots.length ? "Pick an F10 shot" : "No F10 shots from here"}</option>`
    + shots.map((s) => `<option value="${esc(s.at)}">${esc(tsShort(s.at))}${s.body ? ` · ${esc(s.body)}` : ""}</option>`).join("");
  $("#px-shot").value = shots.some((s) => s.at === was) ? was : "";
}

// A new picture: shrunk if it's large, and re-saved, which drops any details hidden in the file.
async function openNewPicture(getBlob, body) {
  if (!pxCanLeave()) { $("#px-shot").value = ""; return; }
  if (!resourceExport.subjects.length) { $("#px-shot").value = ""; pxStatus("No planets or rings are known here yet.", true); return; }
  const system = sysinfoState.name, seq = ++pxSeq;
  pxStatus("Opening the picture…");
  let blob, url, width, height;
  try {
    const bitmap = await createImageBitmap(await getBlob());
    width = Math.min(bitmap.width, OUTLINE_MAX_W); height = Math.max(1, Math.round(bitmap.height * width / bitmap.width));
    const canvas = document.createElement("canvas");
    canvas.width = width; canvas.height = height;
    canvas.getContext("2d").drawImage(bitmap, 0, 0, width, height);
    bitmap.close();
    blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.9));
    url = await pxDataUrl(blob);     // the page's security policy refuses blob: pictures
  } catch (e) {
    if (seq === pxSeq) pxStatus(e.userText || "That file couldn't be opened as a picture.", true);
    return;
  }
  if (seq === pxSeq) showPictureEditor({ system, id: null, blob, url, width, height, body, title: "", marks: [] });
}

async function editPicture(id) {
  const saved = resourceExport.saved.find((p) => p.id === id);
  if (!saved || !pxCanLeave()) return;
  const system = sysinfoState.name, seq = ++pxSeq;
  let url;
  try { url = await pxDataUrl(await pxImage(system, id)); }
  catch { pxStatus("Couldn't open that picture.", true); return; }
  if (seq === pxSeq) showPictureEditor({ system, id, url, width: saved.width, height: saved.height, body: saved.body, title: saved.title, marks: saved.marks.map((m) => ({ ...m })) });
}

function showPictureEditor(p) {
  px = { ...p, dirty: !p.id };
  const { subjects } = resourceExport;
  $("#sysinfo-export-pictures").open = true;
  $("#px-body").innerHTML = subjects.map((s) => `<option>${esc(s)}</option>`).join("");
  $("#px-body").value = subjects.includes(px.body) ? px.body : subjects[0] || "";
  px.body = $("#px-body").value;
  $("#px-title").value = px.title;
  $("#px-kind").innerHTML = Object.entries(PX_KINDS).map(([k, [label]]) => `<option value="${k}">${label}</option>`).join("");
  $("#px-label").value = "";
  pictureSubject();
  $("#px-editor").classList.remove("hidden");
  $("#px-stage").innerHTML = markedPicture(px, px.url).svg;
  drawPictureRows();
  pxStatus("Check that the picture shows nothing you don't want a client to see, like chat or your location panel.");
}

// A ring's marks are usually hotspots and a planet's mining locations; suggest what's known there.
function pictureSubject() {
  const ring = / Ring$/.test(px.body), places = resourceExport.doc.places;
  $("#px-kind").value = ring ? "hotspot" : "location";
  const here = places.filter((p) => p.body === px.body), names = [...here, ...places].flatMap((p) => p.minerals.map((m) => m.name));
  $("#px-labels").innerHTML = [...new Set(names)].map((n) => `<option value="${esc(n)}"></option>`).join("");
}

// Just the parts that change, so dragging doesn't reload the picture.
function drawPictureMarks() {
  const fresh = document.createElement("div"), stage = $("#px-stage");
  fresh.innerHTML = markedPicture(px, "").svg;
  ["body", "title", "marks", "legend"].forEach((k) => { stage.querySelector(`[data-px="${k}"]`).innerHTML = fresh.querySelector(`[data-px="${k}"]`).innerHTML; });
}

function drawPictureRows() {
  $("#px-marks").innerHTML = px.marks.map((m, i) => `<div class="px-row" data-px-row="${i}">
    <select class="cr-select" aria-label="Kind of mark ${i + 1}">${Object.entries(PX_KINDS).map(([k, [label]]) => `<option value="${k}"${k === m.kind ? " selected" : ""}>${label}</option>`).join("")}</select>
    <input type="text" maxlength="40" list="px-labels" value="${esc(m.label)}" aria-label="Label of mark ${i + 1}">
    <button type="button" class="btn-link" data-px-unmark="${i}">Remove</button></div>`).join("");
}

async function savePicture() {
  const p = px, details = { body: p.body, title: p.title, marks: p.marks, width: p.width, height: p.height };
  const path = `/api/system/${encodeURIComponent(p.system)}/pictures`;
  $("#px-save").disabled = true;
  let d;
  try {
    let r;
    if (p.id) r = await fetch(`${path}/${encodeURIComponent(p.id)}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(details) });
    else {
      const form = new FormData();
      form.append("picture", p.blob, "picture.jpg");
      form.append("details", JSON.stringify(details));
      r = await fetch(path, { method: "POST", body: form });
    }
    d = await r.json();
  } catch { d = { error: "Couldn't save the picture. Try again in a moment" }; }
  $("#px-save").disabled = false;
  if (p !== px) return;
  if (d.error) { pxStatus(`${d.error}.`, true); return; }
  closePictureEditor();
  pxStatus("Saved, and ticked to go in this export.");
  resourceExport.pics.add(d.id);
  drawResourceExport();
}

async function removePicture(id) {
  const p = resourceExport.saved.find((s) => s.id === id), system = sysinfoState.name;
  if (!p || !confirm(`Remove the marked picture of ${p.title || p.body}? This can't be undone. Your original screenshot isn't touched.`)) return;
  try {
    const r = await fetch(`/api/system/${encodeURIComponent(system)}/pictures/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (!r.ok) throw new Error("remove");
  } catch { pxStatus("Couldn't remove that picture. Try again in a moment.", true); return; }
  if (system !== sysinfoState.name) return;
  if (px && px.id === id) closePictureEditor();
  resourceExport.pics.delete(id);
  drawResourceExport();
}

function initPictureMarker() {
  const stage = $("#px-stage");
  let held = null;
  const at = (e) => {
    const r = stage.firstElementChild.getBoundingClientRect(), k = PX_W / r.width;
    return [(e.clientX - r.left) * k / PX_W, ((e.clientY - r.top) * k - PX_TOP) / pxHigh(px)];
  };
  const inside = (v) => Math.min(1, Math.max(0, v));
  stage.addEventListener("pointerdown", (e) => {
    if (!px || e.button) return;
    const hit = e.target.closest("[data-mark]"), [x, y] = at(e);
    if (hit) held = Number(hit.dataset.mark);
    else {
      if (x < 0 || x > 1 || y < 0 || y > 1) return;
      if (px.marks.length >= 100) { pxStatus("That's the most marks one picture can hold.", true); return; }
      held = px.marks.push({ x, y, kind: $("#px-kind").value, label: $("#px-label").value.trim() }) - 1;
      px.dirty = true;
      drawPictureMarks();
      drawPictureRows();
    }
    stage.setPointerCapture(e.pointerId);
  });
  stage.addEventListener("pointermove", (e) => {
    if (held === null || !px || !px.marks[held]) return;
    const [x, y] = at(e);
    Object.assign(px.marks[held], { x: inside(x), y: inside(y) });
    px.dirty = true;
    drawPictureMarks();
  });
  ["pointerup", "pointercancel"].forEach((k) => stage.addEventListener(k, () => { held = null; }));
  $("#px-marks").addEventListener("input", (e) => {
    const row = e.target.closest("[data-px-row]");
    if (!row) return;
    px.marks[row.dataset.pxRow][e.target.tagName === "SELECT" ? "kind" : "label"] = e.target.value;
    px.dirty = true;
    drawPictureMarks();
  });
  $("#px-marks").addEventListener("click", (e) => {
    const i = e.target.dataset.pxUnmark;
    if (i === undefined) return;
    px.marks.splice(i, 1);
    px.dirty = true;
    drawPictureMarks();
    drawPictureRows();
  });
  $("#px-body").addEventListener("change", (e) => { px.body = e.target.value; px.dirty = true; pictureSubject(); drawPictureMarks(); });
  $("#px-title").addEventListener("input", (e) => { px.title = e.target.value; px.dirty = true; drawPictureMarks(); });
  $("#px-save").addEventListener("click", savePicture);
  $("#px-cancel").addEventListener("click", () => { if (pxCanLeave()) closePictureEditor(); });
  $("#sysinfo-export-pictures").addEventListener("toggle", (e) => { if (e.target.open) loadPictureShots(); });
  $("#px-shot").addEventListener("change", (e) => {
    const shot = e.target.value, body = e.target.selectedOptions[0].textContent.split(" · ")[1];
    if (shot) openNewPicture(async () => {
      const r = await fetch(`/api/mining/shot?at=${encodeURIComponent(shot)}`);
      if (!r.ok) throw Object.assign(new Error("shot"), { userText: `${(await r.json()).error}.` });
      return r.blob();
    }, body);
  });
  $("#px-file").addEventListener("change", (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (file) openNewPicture(async () => file);
  });
  document.addEventListener("paste", (e) => {
    if ($("#sysinfo-export").classList.contains("hidden") || !$("#sysinfo-export-pictures").open || !$("#sysinfo-export").offsetParent) return;
    const file = [...e.clipboardData.files].find((f) => f.type.startsWith("image/"));
    if (file) { e.preventDefault(); openNewPicture(async () => file); }
  });
  $("#sysinfo-export-pics").addEventListener("change", (e) => {
    const id = e.target.dataset.sxPicture;
    if (!id) return;
    if (e.target.checked) resourceExport.pics.add(id); else resourceExport.pics.delete(id);
    drawResourceExport();
  });
  $("#sysinfo-export-pics").addEventListener("click", (e) => {
    const { pxEdit, pxRemove } = e.target.dataset;
    if (pxEdit) editPicture(pxEdit);
    if (pxRemove) removePicture(pxRemove);
  });
}

function showResourceNotes(notes) {
  resourceExport.notes = notes;
  $("#sysinfo-export-note-list").innerHTML = resourceNotes(notes);
}

async function saveBodyNote(body, text) {
  const x = resourceExport, name = x.name;
  let d;
  try {
    d = await (await fetch(`/api/system/${encodeURIComponent(name)}/body-notes`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ body, text }) })).json();
  } catch { d = { error: "Couldn't save the note. Try again in a moment." }; }
  if (sysinfoState.name !== name) return;
  if (d.error) { $("#sysinfo-export-note").textContent = d.error; return; }
  if (text) x.sections.add("notes"); else if (!Object.keys(d.body_notes).length) x.sections.delete("notes");
  $("#sysinfo-export-note-text").value = "";
  drawResourceExport();
}

async function saveResourceExport(whole) {
  const x = resourceExport, note = $("#sysinfo-export-note"), { sheet, doc, query, name, outlines, pictures } = x;
  if (!sheet) return;
  try {
    let blob = await svgToBlob(sheet.svg, SX_W, sheet.h);
    if (whole) {
      const form = new FormData();
      form.append("map", blob, "map.png");
      if (doc.detail === "full") {     // the safe version travels inside the full one
        const safe = resourceSheet(await api(`/api/system/${encodeURIComponent(name)}/resources?${query.replace("detail=full", "detail=preview")}`));
        form.append("preview", await svgToBlob(safe.svg, SX_W, safe.h), "preview.png");
      }
      for (const p of outlines) form.append(p.uid, await svgToBlob(p.svg, PICTURE_W, PICTURE_H), "deposit.png");
      for (const p of pictures) form.append(p.id, await svgToBlob(p.svg, PX_W, p.h, "image/jpeg"), "picture.jpg");
      const r = await fetch(`/api/system/${encodeURIComponent(name)}/resources?${query}`, { method: "POST", body: form });
      if (!r.ok) throw Object.assign(new Error("export"), { userText: `Couldn't save it: ${(await r.json()).error}.` });
      blob = await r.blob();
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${doc.detail === "full" ? `${name.replace(/[^\p{L}\p{N}-]+/gu, "_")}_resources` : `System_preview_${doc.exported_on}`}.${whole ? "zip" : "png"}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    note.textContent = `Saved ${a.download} to your downloads.`;
  } catch (e) { note.textContent = e.userText || "Couldn't save it. Try again in a moment."; }
}

function renderSystemInfo() {
  const { journal, online, name } = sysinfoState;
  $("#sysinfo-export-open").disabled = !journal;
  if (!journal && !(online && online.found)) {
    $("#sysinfo-header").innerHTML = `<h3>${esc(name)} ${copyBtnHtml(name)}</h3><p class="muted">No journal data for this system — you haven't visited it (in the logs this app can see). Click <strong>Pull EDSM &amp; Spansh</strong> to load what the databases hold.</p>`;
    $("#sysinfo-signals").innerHTML = "";
    BodyGlobe.show(null);
    if (online && !online.found) $("#sysinfo-bodies").innerHTML = `<p class="muted" style="padding:0.6rem">Not found on Spansh${online.error ? ` (${esc(online.error)})` : ""}.</p>`;
    return;
  }
  const rows = mergeSystemBodies();
  const jStats = {
    disc: rows.filter((r) => firstDiscoveredByYou(r.j)).length,
    mapped: rows.filter((r) => r.j && r.j.mapped).length,
    foot: rows.filter((r) => r.j && r.j.footfall).length,
  };
  // The other half of the ledger: what is still going spare here. Suppressed
  // only when the system is your own discovery — there the "★ N first-disc"
  // chip already tells the story, and "nobody has probed it" is trivially true
  // of everything you just found.
  const claims = systemClaims(rows);
  const leftovers = journal && journal.first_discovery !== true ? claims : null;
  const onlineNote = online && online.found
    ? ""
    : `<button class="btn-link" id="sysinfo-online-inline">Pull EDSM &amp; Spansh for the full picture →</button>`;

  const rec = journal || {};
  const statsBox = journal ? sysStatsBox(journal, rows) : "";
  const pinned = journal ? sysSignalsHtml(journal, "pinned") : "";
  const signalPanel = journal ? sysSignalsHtml(journal, "rest") : "";
  const bioBox = sysBioBox(rows);
  const valueBox = sysValueBox(rows);
  const mapStrip = journal ? sysMapStripHtml(rows, name) : "";
  const orreryBox = journal ? `<div class="sysbox sysbox-map">${orreryHtml(journal)}</div>` : "";

  $("#sysinfo-header").innerHTML = `
    <div class="sysinfo-title">
      <h3>${esc(name)} ${copyBtnHtml(name)}</h3>
      <div class="sysinfo-stats">
        ${jStats.disc ? `<span class="syschip sc-first">★ ${esc(jStats.disc)} first-disc</span>` : ""}
        ${jStats.mapped ? `<span class="syschip sc-you">${esc(jStats.mapped)} mapped</span>` : ""}
        ${jStats.foot ? `<span class="syschip sc-you-full">👣 ${esc(jStats.foot)}</span>` : ""}
        ${leftovers && leftovers.unmapped ? `<span class="syschip sc-first" title="Someone else logged this system, then left without firing a probe. First-mapped is awarded per body and is still open on ${esc(leftovers.unmapped)} of them${leftovers.bioUnprobed ? `, including ${esc(leftovers.bioUnprobed)} carrying biological signals nobody has identified` : ""}.">⬡ ${esc(leftovers.unmapped)} unprobed by anyone</span>` : ""}
        <span class="muted">${rows.length} bodies</span>
        ${onlineNote}
      </div>
    </div>
    ${pinned}
    <div class="sysinfo-boxes">
      ${statsBox}
      ${bioBox}
      ${valueBox}
    </div>
    ${mapStrip ? `<div class="sysinfo-mainmap">${mapStrip}${orreryBox}</div>` : ""}
    ${sysChannelsBox(rec.channels)}`;

  const inline = $("#sysinfo-online-inline");
  if (inline) inline.addEventListener("click", loadSystemOnline);
  wireOrrery();
  if (mapStrip) wireMapStrip();

  $("#sysinfo-bodies").innerHTML = `<h3 class="sysinfo-bodies-head">Bodies <span class="muted">(${rows.length})</span></h3>${bodyRowsHtml(rows)}`;
  $("#sysinfo-signals").innerHTML = signalPanel;
  BodyGlobe.show(journal ? name : null);
}

// Render a list of merged body rows (rings, physical, bio, status) — shared by
// the System Info tab and the click-through system modal.
function bodyRowsHtml(rows) {
  return rows.map((row) => {
    const dist = row.distance != null ? `${Math.round(row.distance).toLocaleString()} ls` : "";
    const v = bodyValue(row), full = bodyValueMapped(row);
    const val = v.total ? `<span class="sysinfo-val" title="${v.est ? "estimated" : "EDSM/Spansh"} value as it stands${full > v.total ? ` — ${full.toLocaleString()} Cr once probed` : ""}">${esc(v.total >= 1e6 ? (v.total / 1e6).toFixed(2) + "M" : v.total.toLocaleString())}${full > v.total ? ` <span class="muted">→ ${esc(full >= 1e6 ? (full / 1e6).toFixed(2) + "M" : full.toLocaleString())}</span>` : ""}${v.est ? "*" : ""}</span>` : "";
    const terra = stripTerraformable(row) ? ` · <span class="body-terra">${esc(row.terraform.replace(/ Terraformable/i, ""))}</span>` : "";
    const phys = bodyPhysical(row);
    const bio = bodyBioDetail(row);
    const rarity = bodyRarityChips(row);
    const depth = row._depth || 0;
    return `<div class="sysinfo-row-wrap ${row.j ? "" : "sysinfo-unscanned"} ${depth > 0 ? "sysinfo-row-moon" : ""}" ${depth > 0 ? `style="--depth:${esc(depth)}"` : ""} data-body="${esc(row.name)}">
      <div class="row sysinfo-row">
        <span class="sysinfo-body"><strong>${esc(row.name || "?")}</strong><span class="muted"> — ${esc(row.type || (isBeltClusterRow(row) ? "Belt Cluster" : "?"))}${terra}${esc(dist ? " · " + dist : "")}</span></span>
        <span class="sysinfo-chips">${bodyStatusChips(row)} ${bodySignalChips(row)}${rarity ? " " + rarity : ""}</span>
        ${val}
      </div>
      ${phys}${bio}
    </div>`;
  }).join("");
}

// Build merged body rows from a journal record's per-body map, nested and
// name-sorted (see hierarchicalBodyRows). (The modal has no online data, so
// `o` stays null — journal-only detail.)
function journalBodyRows(rec) {
  return hierarchicalBodyRows(Object.values(rec.bodies || {})
    .map((b) => ({
      name: b.name, type: b.star_type || b.planet_class,
      distance: b.distance_ls, terraform: b.terraform, j: b, o: null,
    })));
}

// --- system modal ---
// Copy a system name to the clipboard for pasting into the in-game galaxy map.
async function copyToClipboard(text, btn, restLabel = "⧉") {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch {}
    ta.remove();
  }
  if (btn) {
    const original = btn.textContent;
    btn.textContent = "✓";
    btn.classList.add("copied");
    setTimeout(() => { btn.textContent = restLabel ?? original; btn.classList.remove("copied"); }, 1200);
  }
}

// Small copy button, as a DOM node (for injection) or an HTML string (inline).
function makeCopyBtn(name) {
  const b = document.createElement("button");
  b.className = "copy-name";
  b.type = "button";
  b.dataset.copy = name;
  b.title = `Copy “${name}”`;
  b.textContent = "⧉";
  return b;
}
function copyBtnHtml(name) {
  const safe = esc(name);
  return `<button type="button" class="copy-name" data-copy="${safe}" title="Copy name">⧉</button>`;
}

function sysInfoBtnHtml(name) {
  const safe = esc(name);
  return `<button type="button" class="sysinfo-open" data-sysinfo-open="${safe}" title="Open full System Info page">⤢</button>`;
}

// Jump from the (quick, cache-only) system modal to the full System Info tab
// for the same system — the modal is a peek, this map/body view is the
// whole picture.
function openSystemInfoPage(name) {
  $("#system-modal").classList.add("hidden");
  switchTab("system");
  const input = $("#sysinfo-search");
  if (input) input.value = name;
  loadSystemInfo(name);
}
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-sysinfo-open]");
  if (!btn) return;
  openSystemInfoPage(btn.dataset.sysinfoOpen);
});

document.addEventListener("click", (e) => {
  const el = e.target.closest("[data-cgid]");
  if (!el) return;
  openCommunityGoalInTrading(el.dataset.cgid, el.dataset.cgname);
});

// One delegated handler covers every copy button, injected or inline.
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".copy-name");
  if (!btn) return;
  e.stopPropagation();
  if (btn.dataset.copy) copyToClipboard(btn.dataset.copy, btn);
});

// Called after every render, and every tab's markup stays in the DOM once
// visited — so this walks the whole app's worth of names, not just the list
// that changed. `_systemWired` short-circuits the entire body for a name that
// has already been through here: the per-element `querySelector` for an
// existing copy button used to run again on every one of them, on every
// keystroke in a search box. Names are only ever wired once, and re-rendered
// markup is new elements without the flag, so one gate covers both jobs.
function wireSystemClicks(root = document) {
  root.querySelectorAll("[data-system]").forEach((el) => {
    if (el._systemWired || !el.dataset.system) return;
    el.addEventListener("click", (e) => {
      // Let the copy button handle its own clicks without opening the modal.
      if (e.target.closest(".copy-name")) return;
      e.stopPropagation();
      const name = el.dataset.system;
      if (name) showSystem(name);
    });
    el.style.cursor = "pointer";
    el._systemWired = true;
    // Append the copy button inside the name element (keeps grid columns intact).
    if (!el.querySelector(":scope > .copy-name")) {
      el.appendChild(makeCopyBtn(el.dataset.system));
    }
  });
}

let currentSystemRec = null;
async function showSystem(name) {
  let rec;
  try {
    rec = await api(`/api/system/${encodeURIComponent(name)}`);
  } catch {
    rec = null;
  }
  currentSystemRec = rec;
  const body = $("#modal-body");
  if (!rec || rec.error) {
    let unvisitedNote = null;
    try { unvisitedNote = (await api(`/api/system/${encodeURIComponent(name)}/note`)).note; }
    catch { /* leave null — note section still offers "+ add note" */ }
    body.innerHTML = `
      <h2 class="modal-title">${esc(name)} ${copyBtnHtml(name)} ${starBtnHtml(name)} ${sysInfoBtnHtml(name)}</h2>
      <p class="muted">No journal data — not yet visited in this app. Cross-referencing EDSM &amp; Spansh…</p>
      <div class="resolved-banner">
        <span class="muted">Already covered on a prior commander or another machine?</span>
        <button class="btn-link" data-resolve-set="${esc(name)}">mark complete</button>
      </div>
      ${noteSectionHtml(name, unvisitedNote)}
      <div id="edsm-slot"></div>
      <div id="spansh-slot"></div>`;
    wireResolveButtons();
    wireNoteButtons(unvisitedNote);
  } else {
    const res = rec.resolution;
    const resolvedLine = rec.manually_resolved
      ? `<div class="resolved-banner">
           <span class="tag good">✓ manually marked complete</span>
           <span class="muted">${res?.fully_fss ? "FSS " : ""}${res?.fully_mapped ? "· mapped " : ""}· set ${esc(tsShort(res?.set_at))}${esc(res?.note ? " · " + res.note : "")}</span>
           <button class="btn-link" data-resolve-clear="${esc(rec.name)}">clear override</button>
         </div>`
      : `<div class="resolved-banner">
           <span class="muted">Pre-app history? Mark this system as already done so anomalies stop flagging it.</span>
           <button class="btn-link" data-resolve-set="${esc(rec.name)}">mark complete</button>
         </div>`;
    body.innerHTML = `
      <h2 class="modal-title">${esc(rec.name)} ${copyBtnHtml(rec.name)} ${starBtnHtml(rec.name)} ${sysInfoBtnHtml(rec.name)}${rec.manually_resolved ? ' <span class="tag good">resolved</span>' : ""}</h2>
      <div class="modal-chips">${systemChips(systemRecChipModel(rec))}</div>
      ${resolvedLine}
      ${rareFindCardHtml(rec)}
      <div class="kv">
        <div class="k">Distance from ${esc(frameLabel())}</div><div class="v">${esc((() => { const d = rowDistance(rec); return d != null ? fmt(d, 2) + " LY" : "—"; })())}</div>
        <div class="k">Star pos</div><div class="v">${esc(rec.star_pos ? rec.star_pos.map(n => fmt(n, 1)).join(", ") : "—")}</div>
        <div class="k">Visits</div><div class="v">${esc(rec.visits)}</div>
        <div class="k">First seen</div><div class="v">${esc(tsShort(rec.first_seen))}</div>
        <div class="k">Last seen</div><div class="v">${esc(tsShort(rec.last_seen))}</div>
        <div class="k">FSS</div><div class="v">${rec.fully_fss ? "✓ complete" : rec.honked ? `${(rec.fss_progress * 100).toFixed(0)}% honked` : "not honked"}</div>
        <div class="k">First discovery</div><div class="v">${esc(firstDiscoveryText(rec))}${rec.first_disc_bodies ? ` · ★ first to scan ${esc(rec.first_disc_bodies)} ${rec.first_disc_bodies === 1 ? "body" : "bodies"}` : ""}</div>
        <div class="k">Biology</div><div class="v">${rec.bio_total ? `${esc(rec.bio_analysed)}/${esc(rec.bio_total)} genera analysed${rec.bio_total === rec.bio_analysed ? " ✓" : ""}` : "none recorded"}</div>
        <div class="k">Body count</div><div class="v">${esc(rec.scanned_bodies?.length || 0)} scanned / ${esc(rec.body_count)} total</div>
        <div class="k">Star types</div><div class="v">${esc(rec.star_types?.join(", ") || "—")}</div>
        <div class="k">Neutron / black hole</div><div class="v">${esc(rec.neutron_count)} / ${esc(rec.black_hole_count)}</div>
        <div class="k">Earth-like / Ammonia</div><div class="v">${esc(rec.earthlike_count)} / ${esc(rec.ammonia_count)}</div>
        <div class="k">Codex entries</div><div class="v">${esc(rec.codex?.length || 0)}</div>
        <div class="k">Signals</div><div class="v">${rec.signal_summary ? `${esc(rec.signal_summary.interesting)} useful of ${esc(rec.signal_summary.total)}` : (esc(rec.signals?.length) || 0)}</div>
        <div class="k">Unresolved USS</div><div class="v">${esc(rec.unresolved_uss)}</div>
      </div>
      ${sysChannelsBox(rec.channels)}
      ${sysSignalsHtml(rec)}
      ${noteSectionHtml(rec.name, rec.note)}
      ${Object.keys(rec.bodies || {}).length ? `<h3>Bodies <span class="muted">(${Object.keys(rec.bodies).length})</span></h3><div class="modal-bodies">${bodyRowsHtml(journalBodyRows(rec))}</div>` : ""}
      <div id="edsm-slot"></div>
      <div id="spansh-slot"></div>
    `;
    wireResolveButtons();
    wireNoteButtons(rec.note);
  }
  $("#system-modal").classList.remove("hidden");
  // Cache-only on open. Opening a system used to fire up to 5 API requests
  // (EDSM info + bodies, Spansh search + dump + a second EDSM bodies call), so
  // browsing a dozen systems quietly cost ~60. Now the modal shows whatever is
  // already cached and offers a button to spend the calls deliberately.
  loadEDSM(name);
  loadSpansh(name);
}

// One button drives both slots so a pull costs a single deliberate click.
function onlinePullButton(name, label) {
  return `<button class="link-btn" data-pull-online="${encodeURIComponent(name)}">${esc(label)}</button>`;
}

document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-pull-online]");
  if (!btn) return;
  const name = decodeURIComponent(btn.dataset.pullOnline);
  loadEDSM(name, { fetch: true });
  loadSpansh(name, { fetch: true });
});

async function loadEDSM(name, { fetch: doFetch = false } = {}) {
  const slot = $("#edsm-slot");
  if (!slot) return;
  slot.innerHTML = `<h3>EDSM cross-reference</h3><p class="muted">${doFetch ? "Looking up…" : "Reading cache…"}</p>`;
  let edsm;
  try {
    edsm = await api(
      `/api/edsm/system/${encodeURIComponent(name)}${doFetch ? "?fetch=1" : ""}`
    );
  } catch (e) {
    slot.innerHTML = `<h3>EDSM cross-reference</h3><p class="muted">EDSM request failed.</p>`;
    return;
  }
  if (edsm?.unchecked) {
    slot.innerHTML =
      `<h3>EDSM cross-reference</h3>` +
      `<p class="muted">Not pulled yet — nothing cached for this system. ` +
      onlinePullButton(name, "Pull online data") + `</p>`;
    return;
  }
  const info = edsm?.info;
  const bodies = edsm?.bodies;
  if (!info || !info.name || info.error) {
    slot.innerHTML = `
      <h3>EDSM cross-reference</h3>
      <p class="muted">Not found on EDSM (${esc(info?.error || "unknown reason")}).</p>`;
    return;
  }
  const c = info.coords;
  const coordsStr = c ? `${c.x.toFixed(1)}, ${c.y.toFixed(1)}, ${c.z.toFixed(1)}` : "—";
  const popln = info.information?.population;
  const url = info.id
    ? `https://www.edsm.net/en/system/id/${info.id}/name/${encodeURIComponent(name)}`
    : `https://www.edsm.net/en/system?systemName=${encodeURIComponent(name)}`;
  const bodyCount = bodies?.bodies?.length ?? 0;
  const myCmdr = (state.summary?.commander || "").toLowerCase();
  const discoverers = new Set();
  (bodies?.bodies || []).forEach(b => {
    if (b.discovery?.commander) discoverers.add(b.discovery.commander);
  });
  // Highlight your own name in the discoverer list.
  const discovererHtml = discoverers.size
    ? Array.from(discoverers).slice(0, 6)
        .map((c) => c.toLowerCase() === myCmdr ? `<span class="tag good">★ ${esc(c)}</span>` : c)
        .join(", ")
    : "none";
  slot.innerHTML = `
    <h3>EDSM cross-reference</h3>
    <div class="edsm-panel">
      <div class="kv">
        <div class="k">EDSM coords</div><div class="v">${esc(coordsStr)}</div>
        <div class="k">Allegiance</div><div class="v">${esc(info.information?.allegiance || "—")}</div>
        <div class="k">Government</div><div class="v">${esc(info.information?.government || "—")}</div>
        <div class="k">Population</div><div class="v">${popln ? popln.toLocaleString() : "0 (uninhabited)"}</div>
        <div class="k">Primary star</div><div class="v">${esc(info.primaryStar?.type || "?")}${info.primaryStar?.isScoopable ? " · scoopable" : ""}</div>
        <div class="k">Bodies known to EDSM</div><div class="v">${esc(bodyCount)}</div>
        <div class="k">Permit-locked</div><div class="v">${esc(info.requirePermit ? "yes (" + (info.permitName || "?") + ")" : "no")}</div>
        <div class="k">Known discoverers</div><div class="v">${discovererHtml}</div>
      </div>
      <a class="edsm-link" href="${esc(url)}" target="_blank">View on EDSM →</a>
      ${currentSystemRec && currentSystemRec.body_count && bodyCount && currentSystemRec.body_count !== bodyCount
        ? `<div class="compare-warn">Body count mismatch — your journals: ${esc(currentSystemRec.body_count)}, EDSM: ${esc(bodyCount)}.</div>`
        : ""}
    </div>`;
}

async function loadSpansh(name, { fetch: doFetch = false } = {}) {
  const slot = $("#spansh-slot");
  if (!slot) return;
  const H = `<h3>Spansh — biology &amp; signals</h3>`;
  slot.innerHTML = `${H}<p class="muted">${doFetch ? "Looking up…" : "Reading cache…"}</p>`;
  let d;
  try {
    d = await api(
      `/api/spansh/system/${encodeURIComponent(name)}${doFetch ? "?fetch=1" : ""}`
    );
  } catch {
    slot.innerHTML = `${H}<p class="muted">Spansh request failed.</p>`;
    return;
  }
  if (d && d.unchecked) {
    slot.innerHTML =
      `${H}<p class="muted">Not pulled yet — nothing cached for this system. ` +
      onlinePullButton(name, "Pull online data") + `</p>`;
    return;
  }
  if (!d || !d.found) {
    slot.innerHTML = `${H}<p class="muted">Not found on Spansh${d && d.error ? ` (${esc(d.error)})` : ""}.</p>`;
    return;
  }
  const t = d.totals || {};
  const honk = d.body_count, rec = d.recorded;
  const noData = honk != null && rec != null ? Math.max(0, honk - rec) : null;

  // Bodies carrying any signal, biology first.
  const sigBodies = (d.bodies || [])
    .filter((b) => b.bio || b.geo || Object.keys(b.other_signals || {}).length)
    .sort((a, b) => (b.bio || 0) - (a.bio || 0) || (b.geo || 0) - (a.geo || 0));

  const genusChips = (t.genera || []).length
    ? t.genera.map((g) => `<span class="tag">${esc(g)}</span>`).join(" ")
    : '<span class="muted">none catalogued</span>';

  // Cross-reference the local journal biology if we've been here.
  let bioCompare = "";
  if (currentSystemRec && currentSystemRec.bio_total != null) {
    bioCompare = `<div class="compare-note">Your journals: ${esc(currentSystemRec.bio_analysed)}/${esc(currentSystemRec.bio_total)} genera analysed · Spansh reports ${esc(t.bio_signals || 0)} bio signals on ${esc(t.bio_bodies || 0)} bodies.</div>`;
  }

  const bodyRows = sigBodies.length
    ? sigBodies.map((b) => {
        const chips = [];
        if (b.mine) chips.push(`<span class="tag good" title="First discovered by you (${esc(b.discovered_by)})">★ yours</span>`);
        if (b.bio) chips.push(`<span class="tag high">✿ ${esc(b.bio)} bio</span>`);
        if (b.geo) chips.push(`<span class="tag">⛰ ${esc(b.geo)} geo</span>`);
        for (const [k, v] of Object.entries(b.other_signals || {})) chips.push(`<span class="tag">${esc(k)} ${esc(v)}</span>`);
        const g = b.genuses?.length ? ` · ${b.genuses.join(", ")}` : "";
        const dist = b.dist_to_arrival != null ? ` · ${Math.round(b.dist_to_arrival).toLocaleString()} ls` : "";
        return `<div class="row ${b.mine ? "row-mine" : ""}"><span class="detail"><strong>${esc(b.name || "?")}</strong> — ${esc(b.subtype || "?")}${b.landable ? " · landable" : ""}${esc(dist)}${esc(g)}</span><span>${chips.join(" ")}</span></div>`;
      }).join("")
    : `<p class="muted">No biological or geological signals recorded.</p>`;

  const mineLine = d.my_discoveries
    ? `<div class="k">Your discoveries</div><div class="v"><span class="tag good">★ ${esc(d.my_discoveries)}</span> of ${esc(d.edsm_discovered)} recorded bodies first-logged by you</div>`
    : (d.edsm_discovered ? `<div class="k">Your discoveries</div><div class="v muted">none — all first-logged by others</div>` : "");

  slot.innerHTML = `
    ${H}
    <div class="edsm-panel">
      <div class="kv">
        <div class="k">Bodies recorded</div><div class="v">${esc(rec ?? "—")} of ${esc(honk ?? "?")} (honk)${noData ? ` · <span class="warn-text">${esc(noData)} no data</span>` : ""}</div>
        ${mineLine}
        <div class="k">Biological signals</div><div class="v">${esc(t.bio_signals || 0)} on ${esc(t.bio_bodies || 0)} bodies</div>
        <div class="k">Geological signals</div><div class="v">${esc(t.geo_signals || 0)}</div>
        <div class="k">Genera detected</div><div class="v">${genusChips}</div>
        <div class="k">Est. scan / mapping</div><div class="v">${(d.est_scan || 0).toLocaleString()} / ${(d.est_map || 0).toLocaleString()} CR</div>
        <div class="k">Landmark value</div><div class="v">${esc(d.landmark_value ? d.landmark_value.toLocaleString() + " CR" : "—")}</div>
        <div class="k">Last updated</div><div class="v">${esc(d.updated_at ? d.updated_at.slice(0, 10) : "—")}</div>
      </div>
      ${bioCompare}
      <h4 class="sub">Signal sources</h4>
      ${bodyRows}
      <a class="edsm-link" href="${esc(d.url)}" target="_blank">View on Spansh →</a>
    </div>`;
}

// --- system notes: the author's own annotations, kept out of band from journal data ---
const NOTE_CATEGORY_LABELS = { cool: "😎 Looks cool", useful: "🔧 Useful", raxxla: "✦ Might be Raxxla" };
let noteEditState = { name: null, category: "cool" };

function noteSectionHtml(name, note) {
  const safe = esc(name);
  if (noteEditState.name === name) {
    const cat = noteEditState.category;
    return `<div class="note-section">
      <h3>Note</h3>
      <div class="note-cat-picker">
        ${Object.entries(NOTE_CATEGORY_LABELS).map(([k, label]) =>
          `<button type="button" class="note-cat-btn${cat === k ? " on" : ""}" data-note-cat="${esc(k)}">${esc(label)}</button>`).join("")}
      </div>
      <textarea id="note-text-input" rows="2" placeholder="Quick note…">${esc(note?.text)}</textarea>
      <div class="note-actions">
        <button data-note-save="${safe}">Save</button>
        <button type="button" class="btn-link" data-note-cancel="${safe}">cancel</button>
      </div>
    </div>`;
  }
  if (note && note.text) {
    return `<div class="note-section">
      <h3>Note <span class="tag${note.category === "raxxla" ? " high" : ""}">${esc(NOTE_CATEGORY_LABELS[note.category] || note.category)}</span></h3>
      <p class="note-text">${esc(note.text)}</p>
      <div class="note-actions">
        <span class="muted">updated ${esc(tsShort(note.updated_at))}</span>
        <button type="button" class="btn-link" data-note-edit="${safe}">edit</button>
        <button type="button" class="btn-link" data-note-clear="${safe}">delete</button>
      </div>
    </div>`;
  }
  return `<div class="note-section"><button type="button" class="btn-link" data-note-edit="${safe}">+ add note</button></div>`;
}

function wireNoteButtons(note) {
  $$('[data-note-cat]').forEach((btn) => btn.addEventListener('click', () => {
    noteEditState.category = btn.dataset.noteCat;
    $$('.note-cat-btn').forEach((b) => b.classList.toggle('on', b.dataset.noteCat === noteEditState.category));
  }));
  $$('[data-note-edit]').forEach((btn) => btn.addEventListener('click', () => {
    const name = btn.dataset.noteEdit;
    noteEditState = { name, category: note?.category || "cool" };
    showSystem(name);
  }));
  $$('[data-note-cancel]').forEach((btn) => btn.addEventListener('click', () => {
    const name = btn.dataset.noteCancel;
    noteEditState = { name: null, category: "cool" };
    showSystem(name);
  }));
  $$('[data-note-save]').forEach((btn) => btn.addEventListener('click', async () => {
    const name = btn.dataset.noteSave;
    const text = ($("#note-text-input").value || "").trim();
    if (!text) return;
    await fetch(`/api/system/${encodeURIComponent(name)}/note`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, category: noteEditState.category }),
    });
    noteEditState = { name: null, category: "cool" };
    state.notes = null;
    invalidateCachedTabs();
    showSystem(name);
  }));
  $$('[data-note-clear]').forEach((btn) => btn.addEventListener('click', async () => {
    const name = btn.dataset.noteClear;
    if (!confirm(`Delete the note on "${name}"?`)) return;
    await fetch(`/api/system/${encodeURIComponent(name)}/note`, { method: "DELETE" });
    noteEditState = { name: null, category: "cool" };
    state.notes = null;
    invalidateCachedTabs();
    showSystem(name);
  }));
}

const NOTES_CATEGORY_OPTS = [
  { value: "", label: "All" },
  { value: "cool", label: "😎 Looks cool" },
  { value: "useful", label: "🔧 Useful" },
  { value: "raxxla", label: "✦ Might be Raxxla" },
];
const NOTES_SORT_OPTS = [
  { value: "updated", label: "Most recently noted" },
  { value: "distance", label: "Closest to me" },
  { value: "name", label: "Name" },
];
async function loadNotes() {
  let d = state.notes;
  if (!d) {
    try { d = state.notes = await api("/api/notes"); }
    catch { $("#notes-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load notes right now.</p>`; return; }
  }
  if (!$("#notes-category").children.length) renderPillGroup("#notes-category", NOTES_CATEGORY_OPTS, "");
  if (!$("#notes-sort").children.length) renderPillGroup("#notes-sort", NOTES_SORT_OPTS, "updated");
  const category = pillGroupValue("#notes-category");
  let rows = d.notes || [];
  if (category) rows = rows.filter((r) => r.category === category);
  const sortKey = pillGroupValue("#notes-sort") === "updated" ? "updated" : pillGroupValue("#notes-sort");
  rows = sortRows(rows, sortKey);

  $("#notes-count").textContent = `${rows.length} note${rows.length === 1 ? "" : "s"}`;
  $("#notes-list").innerHTML = rows.length ? rows.map((r) => `
    <div class="note-section">
      <div class="note-row-head">
        <span class="system" data-system="${esc(r.system)}">${esc(r.system)}</span>
        <span class="tag${r.category === "raxxla" ? " high" : ""}">${esc(NOTE_CATEGORY_LABELS[r.category] || r.category)}</span>
        <span class="muted">${esc(distLabel(r))}</span>
      </div>
      <p class="note-text">${esc(r.text)}</p>
      <span class="muted">updated ${esc(tsShort(r.updated_at))}</span>
    </div>`).join("") : `<p class="muted" style="padding:0.6rem">No notes yet — add one from any system's popup (☰ the system name → + add note).</p>`;
  wireSystemClicks();
}
wirePillGroup("#notes-category", () => loadNotes());
wirePillGroup("#notes-sort", () => loadNotes());

// ---- Lighthouse, the front page: your squad, its systems and your jobs (lighthouse.py) ----
const LH_NEEDS = { scan: "Bodies", map: "Mapped", life: "Biology", rings: "Rings" };
const LH_CAREER = {
  hours: "Hours", systems: "Systems", jumps: "Jumps", light_years: "Light years", first_discoveries: "First discoveries",
  first_footfalls: "First footfalls", bio_samples: "Bio samples", bounties: "Bounties", combat_bonds: "Combat bonds", tons_mined: "Tons mined",
};
const LH_CHANGED = { ship: "ship", carrier: "carrier", ranks: "ranks", career: "career numbers", location: "your location", carrier_location: "carrier location" };
// Everything you can tick starts off, every time.
const LH_EXTRAS = { notes: false, deposits: false, location: false, carrier_location: false };
// `doing` is the button at work, and `at` the block its answer belongs to.
const lhState = { open: null, doc: null, picked: [], msg: "", bad: false, busy: false, doing: "", at: "link", ...LH_EXTRAS };

const lhCount = (n, word) => `${n} ${word}${n === 1 ? "" : word === "push" ? "es" : "s"}`;
const lhCr = (n) => `${Math.round(n).toLocaleString()} CR`;
const lhAgo = (ts) => `<span data-ago="${esc(ts)}" title="${esc(tsShort(ts))} UTC">${esc(ctAgo(ts))}</span>`;
const lhFact = (label, value, sub = "") => `<div class="ds-box"><div class="ds-label">${label}</div><div class="ds-value">${value}</div>${sub ? `<div class="ds-sub">${sub}</div>` : ""}</div>`;
const lhLink = (href, words) => `<a href="${esc(href)}" target="_blank" rel="noopener">${words}</a>`;

// A button that says it is working while it is.
function lhBtn(st, action, label, busy, { off = false, main = false } = {}) {
  const at = st.busy && st.doing === action;
  return `<button type="button" data-lh="${action}"${main ? ' class="lh-main"' : ""}${st.busy || off ? " disabled" : ""}${at ? ' aria-busy="true"' : ""}>${at ? `<span class="lh-spin"></span>${busy}` : label}</button>`;
}
function lhOpenBtn(st, what, label, main = false) {
  const at = st.busy && st.doing === `open:${what}`;
  return st.open === what && st.doc ? "" : `<button type="button" data-lh-open="${esc(what)}"${main ? ' class="lh-main"' : ""}${st.busy ? " disabled" : ""}>${at ? `<span class="lh-spin"></span>Loading…` : label}</button>`;
}
const lhSaid = (st, at) => (st.msg && st.at === at ? `<p class="lh-said ${st.bad ? "bad" : "ok"}" role="status">${st.bad ? "✕" : "✓"} ${esc(st.msg)}</p>` : "");
const lhReview = (st, action, body, words, off = false) => `<div class="lh-review">${body}
  <details><summary class="muted">Show the raw data</summary><pre class="lh-doc">${esc(JSON.stringify(st.doc, null, 2))}</pre></details>
  <div class="lh-row">${lhBtn(st, action, words, "Sending…", { off, main: true })} ${lhBtn(st, "cancel", "Cancel", "Cancel")}</div></div>`;

// What a check brought, in a few words.
const lhUnread = (d) => Object.values(d.chat || {}).reduce((sum, n) => sum + n, 0);

function lhNews(before, after) {
  const fresh = (k) => (after[k] || []).filter((x) => !(before[k] || []).some((y) => y.id === x.id)).length;
  const gone = (k) => (before[k] || []).filter((x) => !(after[k] || []).some((y) => y.id === x.id)).length;
  const added = [[fresh("pushes"), "push"], [fresh("orders"), "system"], [fresh("jobs"), "job"]].filter(([n]) => n).map(([n, w]) => lhCount(n, w));
  const less = [[gone("pushes"), "push"], [gone("orders"), "system"], [gone("jobs"), "job"]].filter(([n]) => n).map(([n, w]) => lhCount(n, w));
  const name = (d) => (d.faction ? d.faction.name : ""), chat = lhUnread(after);
  if (chat > lhUnread(before)) added.push(lhCount(chat, "unread message"));
  return [added.length && `New: ${added.join(", ")}.`, less.length && `Gone: ${less.join(", ")}.`,
    name(after) !== name(before) && (name(after) ? `Squad faction: ${name(after)}.` : "Your squad follows no faction now.")].filter(Boolean).join(" ") || "Checked. Nothing new.";
}

// What your squad's leader wants everyone on right now.
function lhPushHtml(p, st, site) {
  const at = `push:${p.id}`, working = st.busy && st.doing === at;
  const facts = [p.started_by && `Called by ${p.started_by}`, `${p.pilots} in`, p.posts && lhCount(p.posts, "message"), p.ends_on && `ends ${p.ends_on}`].filter(Boolean).map(esc).join(" · ");
  return `<div class="lh-job"><div class="lh-head"><strong>${esc(p.title)}</strong> <span class="system" data-system="${esc(p.system)}">${esc(p.system)}</span>${p.joined ? `<span class="tag good">You are in</span>` : ""}
      <span class="lh-end"><button type="button" data-lh-join="${esc(p.id)}"${p.joined ? "" : ' class="lh-main"'}${st.busy ? " disabled" : ""}${working ? ' aria-busy="true"' : ""}>${working ? `<span class="lh-spin"></span>Sending…` : p.joined ? "I'm Out" : "I'm In"}</button>${lhLink(`${site}/squads/pushes/${encodeURIComponent(p.id)}`, "Open thread")}</span></div>
    ${p.note ? `<div class="lh-note">${esc(p.note)}</div>` : ""}<div class="muted">${facts}</div>${lhSaid(st, at)}</div>`;
}

// Your squad's faction: what you have seen since the squad last heard, and whether it goes by itself.
function lhFactionHtml(d, st) {
  const f = d.faction, open = st.open === "faction" && st.doc, n = f ? f.news.length : 0, name = f ? f.name : d.squadron_faction;
  if (!name || !d.checked_at) return "";
  const card = (pill, body) => `<div class="section-card${open ? " lh-wide" : ""}"><div class="lh-head"><h3>Squad Faction</h3>${pill}</div>
    <div class="lh-big">${esc(name)}</div>${body}${lhSaid(st, "faction")}</div>`;
  if (!f) return card(`<span class="tag warn">Not set</span>`, `<div class="lh-row">${lhLink(`${d.site}/squads?faction=${encodeURIComponent(name)}`, "Set in squad settings")}<span class="muted">leader only</span></div>`);
  const pill = f.problem ? `<span class="tag warn">Not sending</span>` : n ? `<span class="tag warn">${lhCount(n, "system")} to send</span>` : `<span class="tag good">Up to date</span>`;
  return card(pill, `
    ${f.problem ? `<p class="lh-said bad">${esc(f.problem)}</p>` : ""}
    <div class="lh-row">${n ? lhOpenBtn(st, "faction", `Send ${lhCount(n, "system")}`, true) : ""}
      <label title="Only systems where ${esc(f.name)} is, or just was"><input type="checkbox" id="lh-auto"${f.auto ? " checked" : ""}${st.busy ? " disabled" : ""}> Send automatically</label>
      ${lhLink(`${d.site}/squads/faction`, "Open faction page")}</div>
    <div class="muted lh-foot">${f.sent_at ? `Sent ${lhAgo(f.sent_at)}. ` : ""}Your squad sees your name and when you were there.</div>
    ${open ? lhReview(st, "faction", `<table class="lh-table"><thead><tr><th>System</th><th>You were there</th></tr></thead><tbody>${st.doc.systems.map((s) => `<tr><td>${esc(s.system)}</td><td>${lhAgo(s.seen_at)}</td></tr>`).join("")}</tbody></table>
      <p class="muted">Sends influence, states, wars, control and powers for each.</p>`, "Send to my squad", !st.doc.systems.length) : ""}`);
}

// Your profile on Lighthouse: whether it is up to date, and what is about to go on it.
function lhProfileHtml(d, st) {
  const p = d.profile || { now: { about: {} }, changed: null }, now = p.now.about, open = st.open === "profile" && st.doc && st.doc.about;
  const old = !d.profile_at || !p.changed || p.changed.length > 0;
  const pill = !d.profile_at ? `<span class="tag warn">Not sent</span>` : !p.changed ? `<span class="tag warn">Unknown</span>`
    : old ? `<span class="tag warn">Out of date</span>` : `<span class="tag good">Up to date</span>`;
  const why = d.profile_at && !p.changed ? "Update once and Hunter keeps track from then on."
    : d.profile_at && old ? `Changed: ${p.changed.map((k) => LH_CHANGED[k] || k).map(esc).join(", ")}.` : "";
  let review = "";
  if (open) {
    const a = st.doc.about, join = (...parts) => parts.filter(Boolean).map(esc).join(" · ");
    const ranks = RANK_ORDER.filter((k) => st.doc.ranks[k.toLowerCase()]).map((k) => lhFact(esc(RANK_LABEL[k]), esc(rankName(k, st.doc.ranks[k.toLowerCase()]))));
    const career = Object.keys(LH_CAREER).filter((k) => st.doc.stats[k]).map((k) => lhFact(LH_CAREER[k], st.doc.stats[k].toLocaleString()));
    const tick = (key, label, place) => (place ? `<label><input type="checkbox" data-lh-extra="${key}"${st[key] ? " checked" : ""}${st.busy ? " disabled" : ""}> ${label}: ${esc(place)}</label>` : "");
    review = lhReview(st, "profile", `<p class="muted">Verified commanders who are signed in can see this.</p>
      <div class="lh-facts">${a.ship ? lhFact("Ship", esc(a.ship), join(a.ship_name, a.ship_ident)) : ""}${a.carrier_name || a.carrier_callsign ? lhFact("Carrier", join(a.carrier_name || a.carrier_callsign), a.carrier_name ? join(a.carrier_callsign) : "") : ""}${ranks.join("")}</div>
      <div class="lh-facts lh-small">${career.join("")}</div>
      <div class="lh-row">${tick("location", "Show my system", now.system)}${tick("carrier_location", "Show my carrier's system", now.carrier_system)}</div>
      <p class="muted">Not ticked means not shown, even if it was before.${a.carrier_callsign ? " Other sites can find a carrier by its callsign." : ""}</p>`, "Send to my profile");
  }
  return `<div class="section-card${open ? " lh-wide" : ""}"><div class="lh-head"><h3>My Profile</h3>${pill}</div>
    <div class="lh-big">${esc(now.ship || `CMDR ${d.commander}`)}${now.ship_name ? ` <span class="muted">${esc(now.ship_name)}</span>` : ""}</div>
    <div class="lh-row">${lhOpenBtn(st, "profile", "Update profile", old)}${lhLink(`${d.site}/profile`, "Open profile")}</div>
    ${d.profile_at || why ? `<div class="muted lh-foot">${d.profile_at ? `Sent ${lhAgo(d.profile_at)}. ` : ""}${why}</div>` : ""}
    ${review}${lhSaid(st, "profile")}</div>`;
}

// A job you are flying on: what you have for it, and what is about to go.
const LH_WAR = { war: "War", civilwar: "Civil war", election: "Election" }, LH_WAR_STATE = { pending: "starting soon", active: "under way", over: "over" };
const lhScore = (w) => (w.status === "pending" ? "0 – 0" : `${esc(w.ours)} – ${esc(w.theirs)}`);
const lhWarSub = (w) => `${LH_WAR_STATE[w.status]}${w.status === "over" && !w.final ? " when last seen" : ""} · seen ${lhAgo(w.seen_at)}`;
function lhKills(x) {
  const how = [[x.bonds - x.on_foot, "in a ship"], [x.on_foot, "on foot"]].filter(([n]) => n).map(([n, where]) => `${n} ${where}`).join(", ");
  return how || "none logged";
}
const LH_KIND = { any: "", ship: " in a ship", foot: " on foot" };
const lhPays = (j) => Object.keys(LH_KIND).filter((k) => j.rates[k]).map((k) => `${j.rates[k]}:1${LH_KIND[k]}`).join(", ");
const LH_WHY = {
  station: (j) => `Not cashed in at ${j.station}`,
  kind: (j) => `This job only pays for kills${j.rates.ship ? LH_KIND.ship : LH_KIND.foot}`,
  unknown: () => "No kills logged, so it cannot tell ship from on foot. Claim it by hand.",
};
function lhJobHtml(j, st) {
  const what = `job:${j.id}`, open = st.open === what && st.doc, free = j.cash_ins.filter((c) => !c.used), p = lhPays(j) && j.progress;
  const pays = lhPays(j), claims = pays && free.some((c) => c.counts), sum = (rows) => rows.reduce((n, c) => n + c.counts, 0), w = j.war;
  const pill = j.closed_at ? `<span class="tag muted-tag">Ended, late claims open</span>` : w && w.status === "over" ? `<span class="tag warn">${LH_WAR[w.type]} over</span>` : `<span class="tag good">Open</span>`;
  const facts = [
    lhFact("System", `<span class="system" data-system="${esc(j.system)}">${esc(j.system)}</span>`),
    lhFact("Fight For", esc(j.side), j.target ? `against ${esc(j.target)}` : ""),
    w ? lhFact(LH_WAR[w.type], lhScore(w), lhWarSub(w)) : lhFact("War", "Not seen", "Jump in to see the score"),
    pays ? lhFact("Pays", esc(pays), j.station ? `cash in at ${esc(j.station)}` : "") : "",
    pays ? lhFact("Ready to Send", lhCr(sum(free)), !free.length ? j.cash_ins.length ? "all sent" : "nothing cashed in for this war yet" : lhCount(free.filter((c) => c.counts).length, "cash-in") + (free.every((c) => c.counts) ? "" : `, ${free.filter((c) => !c.counts).length} do not count`)) : "",
    j.pending ? lhFact("Still Held", lhCr(j.pending.amount), `kills: ${lhKills(j.pending)} · cash in to count`) : "",
    p ? lhFact("You Added", lhCr(p.mine), !p.mine ? "" : p.approved >= p.mine ? "approved" : p.approved ? `${lhCr(p.approved)} approved` : "counted, not approved yet") : "",
    p ? lhFact("Job Total", `${lhCr(p.all)}${p.goal ? `<div class="lh-bar" aria-hidden="true"><i style="width:${Math.min(100, p.all / p.goal * 100)}%"></i></div>` : ""}`, p.goal ? `of ${lhCr(p.goal)}` : "everyone together") : "",
  ].join("");
  let review = "";
  if (open) {
    const rows = free.map((c) => `<tr><td><label><input type="checkbox" data-lh-cash="${esc(c.at)}"${st.picked.includes(c.at) ? " checked" : ""}${st.busy || !c.counts ? " disabled" : ""}> <strong>${lhCr(c.amount)}</strong></label>${c.why ? `<div class="warn-text">${esc(LH_WHY[c.why](j))}</div>` : c.counts < c.amount ? `<div class="muted">about ${lhCr(c.counts)} counts</div>` : ""}</td>
      <td>${esc(tsShort(c.at))}</td><td>${esc(c.station || c.system || "Unknown")}${c.here ? "" : `<div class="warn-text">In ${esc(c.system || "an unknown system")}, not ${esc(j.system)}</div>`}</td>
      <td>${lhKills(c)}${c.ship > 0 && c.ship < c.amount ? `<div class="muted">about ${lhCr(c.ship)} from the ship</div>` : ""}</td><td>${c.war ? `${lhScore(c.war)}` : `<span class="warn-text">No war seen</span>`}</td></tr>`).join("");
    review = lhReview(st, "bonds", claims ? `<table class="lh-table"><thead><tr><th>Cash-in</th><th>When</th><th>Where</th><th>Kills</th><th>Score then</th></tr></thead><tbody>${rows}</tbody></table>
      <p>Sends <strong>${lhCr(sum(free.filter((c) => st.doc.cash_ins.some((x) => x.at === c.at))))}</strong> from ${lhCount(st.doc.cash_ins.length, "cash-in")}${st.doc.war ? " and the war score" : ""}. Pays ${esc(pays)}, within the job's limits. It counts at once. The client approves the pay.</p>`
      : `<p>Sends the war score to everyone on the job.</p>`, "Send to the job", !(st.doc.cash_ins.length || st.doc.war));
  }
  return `<div class="lh-job">
    <div class="lh-head"><strong>${esc(j.title)}</strong> <span class="tag">${esc(j.ref)}</span>${pill}
      <span class="lh-end">${claims || w ? lhOpenBtn(st, what, !claims ? "Send war score" : "Send my bonds", !!claims) : ""}${lhLink(`${st.site}/jobs/${j.id}`, "Open job")}</span></div>
    <div class="lh-facts">${facts}</div>
    ${review}${lhSaid(st, what)}</div>`;
}

// The systems your squad wants, one row each.
function lhOrderHtml(o, st) {
  const cell = (k) => {
    if (!o.needs.includes(k)) return `<td class="muted">–</td>`;
    if (!o.have) return `<td>wanted</td>`;
    const [done, of] = o.have[k];
    return `<td class="${of !== null && done >= of ? "lh-good" : "warn-text"}">${of === 0 ? "none here" : of === null ? done : `${done} / ${of}`}</td>`;
  };
  const state = !o.have ? `<span class="tag muted-tag">No scans yet</span>` : !o.sent_at ? `<span class="tag warn">Ready to send</span>`
    : o.newer ? `<span class="tag warn">New data</span>` : `<span class="tag good">Up to date</span>`;
  const more = [st.open === o.id && st.doc ? lhOrderReview(o, st) : "", lhSaid(st, o.id)].join("");
  return `<tr><td><span class="system" data-system="${esc(o.system)}">${esc(o.system)}</span>${o.note ? `<div class="muted">${esc(o.note)}</div>` : ""}</td>
    <td class="muted">${esc(o.who)}</td>${Object.keys(LH_NEEDS).map(cell).join("")}
    <td>${state}${o.sent_at ? `<div class="muted">sent ${lhAgo(o.sent_at)}</div>` : ""}</td>
    <td class="lh-act">${o.have ? lhOpenBtn(st, o.id, o.sent_at ? "Update" : "Send", !o.sent_at || o.newer) : ""}</td></tr>${more ? `<tr><td colspan="8">${more}</td></tr>` : ""}`;
}
function lhOrderReview(o, st) {
  const d = st.doc, n = (f) => d.bodies.filter(f).length, off = st.busy ? " disabled" : "";
  return lhReview(st, "send", `<div class="lh-facts">${lhFact("Bodies", d.bodies.length)}${lhFact("Mapped", n((b) => b.mapped))}${lhFact("With Biology", n((b) => b.life || b.life_signals))}${lhFact("With Rings", n((b) => b.rings))}${lhFact("Sites", d.sites.length)}${lhFact("Stations", (d.system.stations || []).length)}${d.system.colony ? lhFact("Colony Score", d.system.colony.score) : ""}</div>
    ${o.in_contract ? `<p class="warn-text">You have delivered this system on a survey contract. Sending it here may give away what that client is paying for.</p>` : ""}
    <div class="lh-row"><label><input type="checkbox" data-lh-extra="notes"${st.notes ? " checked" : ""}${off}> Add my body notes${st.notes ? ` (${n((b) => b.note)})` : ""}</label>
      <label><input type="checkbox" data-lh-extra="deposits"${st.deposits ? " checked" : ""}${off}> Add exact deposit locations${st.deposits ? ` (${(d.deposits || []).length})` : ""}</label></div>
    <p class="muted">Your squad sees this under your name. Lighthouse can let another squad read it, and shows your squad which one.</p>`, "Send to my squad");
}

// Lighthouse won't take this version any more. u is the update that is ready, if one is (updateState.info).
function lhOldHtml(d, u) {
  if (!d.too_old) return "";
  const off = u && UPDATE_BUSY.includes(u.status) ? " disabled" : "";
  const act = !u || !u.app ? `<p>Get the newest one at ${lhLink(`${d.site}/hunter`, "raxxla.app/hunter")}.</p>`
    : `<div class="lh-row"><button type="button" class="lh-main" data-update="${u.newer ? "install" : "check"}"${off}>${off ? "Working…" : u.newer ? `Update to ${esc(u.newer.version)} and Restart` : "Check for Updates"}</button>${u.error ? `<span class="warn-text">${esc(u.error)}</span>` : ""}</div>`;
  return `<div class="section-card"><h2>Update to keep using Lighthouse</h2>
    <p>This Hunter is too old for Lighthouse. Everything else in it still works.</p>${act}</div>`;
}

function lighthouseHtml(d, st) {
  return lhOldHtml(d, st.update) + lhPageHtml(d, st);
}
function lhPageHtml(d, st) {
  if (d.blocked && !d.connected) return `<div class="section-card"><h2>Lighthouse</h2><p class="warn-text">${esc(d.blocked)}</p></div>`;
  if (!d.connected) return `<div class="section-card">
    <h2>Lighthouse</h2>
    <p>Your squad's faction, the systems it wants, your jobs and your profile, in one place.</p>
    <ol><li>On ${lhLink(`${d.site}/hunter`, "raxxla.app/hunter")}, press Make a Code.</li><li>Put it here:</li></ol>
    <div class="lh-row"><input id="lh-code" type="text" autocomplete="off" spellcheck="false" placeholder="HNT-XXXX-XXXX" maxlength="20" aria-label="One-time code">
      ${lhBtn(st, "connect", "Connect", "Connecting…", { main: true })}<span class="muted">as CMDR ${esc(d.commander)}</span></div>
    <p class="muted">Nothing goes until you press Send or Illuminate, unless you switch that on for your squad's faction. Lighthouse never sees where else you have been.</p>${lhSaid(st, "link")}</div>`;
  const jobs = d.jobs || [], pushes = d.pushes || [], ready = d.orders.filter((o) => o.have && (!o.sent_at || o.newer)).length;
  const empty = (text) => `<p class="muted">${d.checked_at ? text : "Press Check for orders."}</p>`;
  return `<div class="section-card sc-cyan">
      <div class="lh-head"><h2>Lighthouse</h2><span class="tag good">Connected</span>
        <span class="lh-end">${lhLink(d.site, "Open raxxla.app")}${lhBtn(st, "disconnect", "Disconnect", "Disconnecting…")}</span></div>
      <div class="lh-row">${lhBtn(st, "illuminate", "☼ Illuminate", "Illuminating…", { main: true, off: !!d.blocked })}${lhBtn(st, "check", "Check for orders", "Checking…")}
        <span class="muted">${d.checked_at ? `Checked ${lhAgo(d.checked_at)}` : "Not checked yet"}</span>${lhSaid(st, "link")}</div>
      <div class="muted lh-foot">Illuminate checks for orders and sends everything new. Your notes, deposits and location go only where you last ticked them.</div>
      ${d.chat ? `<div class="lh-row" style="margin-top:12px"><strong>Squad Chat</strong><span class="tag${lhUnread(d) ? " warn" : ""}">${lhUnread(d) ? `${lhUnread(d) >= 100 ? "99+" : lhUnread(d)} unread` : "all read"}</span>${lhLink(`${d.site}/squads/chat`, "Open chat")}</div>` : ""}
      ${d.blocked ? `<p class="warn-text">${esc(d.blocked)}</p>` : ""}</div>
    ${pushes.length ? `<div class="section-card"><div class="lh-head"><h3>Pushes</h3><span class="tag">${pushes.length}</span></div>
      ${pushes.map((p) => lhPushHtml(p, st, d.site)).join("")}</div>` : ""}
    <div class="dash-cols">${lhFactionHtml(d, st)}${lhProfileHtml(d, st)}</div>
    <div class="section-card"><div class="lh-head"><h3>My Jobs</h3><span class="tag">${jobs.length}</span></div>
      ${jobs.map((j) => lhJobHtml(j, { ...st, site: d.site })).join("") || empty("You are not on a job.")}</div>
    <div class="section-card"><div class="lh-head"><h3>Systems Wanted</h3><span class="tag">${d.orders.length}</span>${ready ? `<span class="tag warn">${ready} to send</span>` : ""}</div>
      ${d.orders.length ? `<div class="lh-scroll"><table class="lh-table"><thead><tr><th>System</th><th>For</th>${Object.values(LH_NEEDS).map((w) => `<th>${w}</th>`).join("")}<th>Status</th><th></th></tr></thead>
        <tbody>${d.orders.map((o) => lhOrderHtml(o, st)).join("")}</tbody></table></div>` : empty("Your squad wants no systems right now.")}</div>`;
}

// ---- Illuminate: everything new, in one go, and the lighthouse lights up ----
// To begin with, everything cashed in where the war is.
const lhPicks = (j) => (lhPays(j) ? j.cash_ins.filter((c) => !c.used && c.here && c.war && c.counts).map((c) => c.at) : []);
// What there is to send, right after a check. `skip` says why something is left to you.
function lhPlan(d) {
  const steps = [], f = d.faction, p = d.profile;
  if (f && f.news.length) steps.push({ name: "Squad faction", done: lhCount(f.news.length, "system"), action: "faction", times: Math.ceil(f.news.length / 100) });
  if (p && (!d.profile_at || !p.changed || p.changed.length)) steps.push({ name: "Commander profile", done: "Updated", action: "profile", body: p.shown });
  for (const o of d.orders.filter((x) => x.have && (!x.sent_at || x.newer))) {
    steps.push(o.in_contract ? { name: o.system, skip: "On a survey contract" } : { name: o.system, done: "Sent", action: "send", body: { ...o.extras, order: o.id } });
  }
  for (const j of d.jobs || []) {
    const picks = lhPicks(j);
    const total = j.cash_ins.filter((c) => picks.includes(c.at)).reduce((n, c) => n + c.counts, 0);
    if (picks.length) steps.push({ name: j.title, done: lhCr(total), action: "bonds", body: { job: j.id, cash_ins: picks } });
    else if (j.war && j.war.seen_at !== j.war_sent) steps.push({ name: j.title, done: `War ${lhScore(j.war)}`, action: "bonds", body: { job: j.id, cash_ins: [] } });
  }
  return steps;
}
const lhLitRows = (rows) => rows.map((r) => `<li class="${r.state}"><span>${esc(r.name)}</span><b>${r.state === "now" ? "Sending" : r.state === "wait" ? "" : r.said}</b></li>`).join("");
// The last words: how it went, and what is left for you.
function lhLitEnd(rows) {
  const n = (s) => rows.filter((r) => r.state === s).length, sent = n("ok") - 1;
  return `<div class="lit-title">${rows[0].state === "bad" ? "No signal" : n("bad") ? "Partly lit" : "Lighthouse illuminated"}</div>
    <p>${rows[0].state === "bad" ? "Nothing was sent." : sent ? `${lhCount(sent, "report")} sent.` : n("bad") ? "Nothing was sent." : "Already shining. Nothing new to send."}${n("bad") && rows[0].state !== "bad" ? ` ${n("bad")} did not go.` : ""}</p>
    <button type="button" class="lh-main" data-lit-close>Done</button>`;
}

async function loadLighthouse() {
  try { lhState.d = await api("/api/lighthouse"); }
  catch { $("#lighthouse-panel").innerHTML = `<p class="muted">Couldn't load this right now.</p>`; return; }
  drawLighthouse();
}
function drawLighthouse() {
  $("#lighthouse-panel").innerHTML = lighthouseHtml(lhState.d, { ...lhState, update: updateState.info });
  wireSystemClicks();
}
// While you fly: keep it current, but never redraw under something you are filling in.
async function refreshLighthouseLive() {
  const typed = $("#lh-code") && $("#lh-code").value;
  if (!lhState.busy && !lhState.open && !typed) await loadLighthouse();
}
setInterval(() => $$("#lighthouse-panel [data-ago]").forEach((el) => { el.textContent = ctAgo(el.dataset.ago); }), 30000);

async function lhPost(action, body) {
  const r = await fetch(`/api/lighthouse/${action}`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Raxxla-Control": "1" }, body: JSON.stringify(body || {}),
  });
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.error || "That did not work. Try again.");
  return out;
}
async function lhGetReview() {
  const flag = (k) => `${k}=${lhState[k] ? 1 : 0}`;
  const job = lhState.open.startsWith("job:") && lhState.open.slice(4);
  const r = await fetch(job ? `/api/lighthouse/bonds/${encodeURIComponent(job)}?${lhState.picked.map((at) => `at=${encodeURIComponent(at)}`).join("&")}` : lhState.open === "faction" ? "/api/lighthouse/faction" : lhState.open === "profile" ? `/api/lighthouse/profile?${flag("location")}&${flag("carrier_location")}`
    : `/api/lighthouse/survey/${encodeURIComponent(lhState.open)}?${flag("notes")}&${flag("deposits")}`);
  const doc = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(doc.error || "Couldn't put that together.");
  lhState.doc = doc;
}
function lhPick(open) {
  const j = open.startsWith("job:") && lhState.d.jobs.find((x) => x.id === open.slice(4));
  return j ? lhPicks(j) : [];
}
// A Hunter that stays open for days would miss a new version otherwise.
async function lhLookForUpdate() {
  if (!updateState.info || !updateState.info.app || UPDATE_BUSY.includes(updateState.info.status)) return;
  try { await folderPost("/api/update/check"); } catch { return; }
  loadUpdate();
}
async function lhIlluminate() {
  lhLookForUpdate();
  Object.assign(lhState, { open: null, doc: null, busy: true, doing: "illuminate", msg: "", bad: false });
  drawLighthouse();
  const box = document.createElement("div");
  box.id = "lh-lit";
  box.tabIndex = -1;
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-label", "Illuminate");
  // The beam turns by fading from one ray to the next, so it also works with animations switched off.
  box.innerHTML = `<div class="lit-lamp" aria-hidden="true">${Array.from({ length: 16 }, (_, i) => `<i class="lit-ray" style="--i:${i}"></i>`).join("")}
      <i class="lit-halo"></i><i class="lit-ring"></i><i class="lit-ring lit-on"></i><img src="icons/lighthouse.webp" alt=""><i class="lit-flash"></i></div>
    <ul class="lit-log" aria-live="polite"></ul><div class="lit-end" role="status"></div>`;
  document.body.append(box);
  box.focus();
  // A click or a key hurries it along, and once it is over, closes it.
  let hurry, over = false;
  const hurried = new Promise((ok) => { hurry = ok; });
  const beat = (ms) => Promise.race([hurried, new Promise((ok) => setTimeout(ok, ms))]);
  const close = () => { box.remove(); document.removeEventListener("keydown", key, true); const b = $('[data-lh="illuminate"]'); if (b) b.focus(); };
  const key = (e) => {
    if (e.key === "Tab" || e.ctrlKey || e.metaKey || e.altKey || (over && e.key !== "Escape" && e.target.closest("a, button"))) return;
    e.preventDefault(); e.stopPropagation();
    if (over) close(); else hurry();
  };
  document.addEventListener("keydown", key, true);
  box.addEventListener("click", (e) => { if (e.target.closest("a")) return; if (over) close(); else hurry(); });

  const rows = [{ name: "Lighthouse signal", state: "now" }];
  const show = () => {
    const lit = rows.filter((r) => r.state === "ok" || r.state === "skip").length;   // what failed stays dark
    box.style.setProperty("--lit", lit / rows.length);
    box.querySelector(".lit-log").innerHTML = lhLitRows(rows);
    const at = box.querySelector(".lit-log .now");
    if (at) at.scrollIntoView({ block: "nearest" });
  };
  const run = async (row, work) => {
    row.state = "now";
    show();
    const seen = beat(650);
    try { row.said = await work(); row.state = "ok"; } catch (e) { row.said = esc(e.message); row.state = "bad"; }
    await seen;
    show();
    await beat(180);
  };
  const fresh = async () => { lhState.d = await api("/api/lighthouse"); };
  await run(rows[0], async () => { await lhPost("check"); await fresh(); return "Locked"; });
  if (rows[0].state === "ok") {
    const steps = lhPlan(lhState.d).map((s) => ({ ...s, state: s.skip ? "skip" : "wait", said: s.skip }));
    rows.push(...steps);
    for (const s of steps.filter((x) => !x.skip)) {
      await run(s, async () => {
        try { for (let i = 0; i < (s.times || 1); i++) await lhPost(s.action, s.body); }
        catch (e) {
          // "Send automatically" may have been quicker.
          if (s.action === "faction") await fresh();
          if (s.action !== "faction" || !lhState.d.faction || lhState.d.faction.news.length) throw e;
        }
        return s.done;
      });
    }
  }
  lhState.busy = false;
  await loadLighthouse();
  over = true;
  box.classList.add(rows[0].state === "bad" ? "lit-dark" : "lit-over");
  box.querySelector(".lit-end").innerHTML = lhLitEnd(rows);
  box.querySelector("[data-lit-close]").focus();
}
// `done` is what to say after, or works it out from the page before and after.
async function lhRun(doing, work, done, at = lhState.open || "link") {
  Object.assign(lhState, { busy: true, msg: "", bad: false, doing, at });
  drawLighthouse();
  const before = lhState.d, seen = new Promise((ok) => setTimeout(ok, 400));   // long enough to see that it works
  let said = "";
  try { said = (await work()) || done || ""; if (doing === "check") await seen; }
  catch (e) { said = e.message; lhState.bad = true; }
  lhState.busy = false;
  await loadLighthouse();
  lhState.msg = typeof said === "function" ? said(before, lhState.d) : said;
  if (lhState.msg) drawLighthouse();
}
$("#lighthouse-panel").addEventListener("click", (e) => {
  const open = e.target.closest("[data-lh-open]"), btn = e.target.closest("[data-lh]"), join = e.target.closest("[data-lh-join]");
  if (join) {
    const id = join.dataset.lhJoin, on = !lhState.d.pushes.find((p) => p.id === id).joined;
    lhRun(`push:${id}`, async () => { await lhPost("join", { push: id, in: on }); }, on ? "You are in. Your squad sees it." : "You are out.", `push:${id}`);
    return;
  }
  if (open) {
    const what = open.dataset.lhOpen;
    Object.assign(lhState, { open: what, doc: null, picked: lhPick(what), ...LH_EXTRAS });
    lhRun(`open:${what}`, lhGetReview);
  } else if (btn) {
    const close = () => Object.assign(lhState, { open: null, doc: null });
    const code = $("#lh-code") && $("#lh-code").value;
    const act = btn.dataset.lh;
    ({
      connect: () => lhRun(act, async () => { await lhPost("connect", { code }); await lhPost("check"); }, "Connected."),
      illuminate: lhIlluminate,
      check: () => { close(); lhLookForUpdate(); lhRun(act, async () => { await lhPost("check"); }, lhNews); },
      send: () => lhRun(act, async () => { await lhPost("send", { order: lhState.open, notes: lhState.notes, deposits: lhState.deposits }); close(); }, "Sent to your squad."),
      bonds: () => lhRun(act, async () => {
        const filled = lhState.doc.cash_ins.length;
        await lhPost("bonds", { job: lhState.open.slice(4), cash_ins: lhState.picked });
        close();
        return filled ? "Sent. Your bonds count on the job now." : "War score sent.";
      }),
      faction: () => lhRun(act, async () => { await lhPost("faction"); close(); }, "Sent to your squad."),
      profile: () => lhRun(act, async () => { await lhPost("profile", { location: lhState.location, carrier_location: lhState.carrier_location }); close(); }, "Profile updated."),
      cancel: () => { close(); lhState.msg = ""; drawLighthouse(); },
      disconnect: () => { close(); lhRun(act, async () => ((await lhPost("disconnect")).told ? "Disconnected." : "Disconnected here, but Lighthouse could not be told. Disconnect it on the website too.")); },
    })[act]();
  }
});
$("#lighthouse-panel").addEventListener("change", (e) => {
  if (e.target.id === "lh-auto") {
    const on = e.target.checked;
    lhRun("auto", async () => { await lhPost("auto", { on }); }, on ? "On. New numbers go by themselves." : "Off. Nothing goes until you press Send.", "faction");
    return;
  }
  const extra = e.target.dataset.lhExtra, cash = e.target.dataset.lhCash;
  if (cash) {
    lhState.picked = e.target.checked ? [...lhState.picked, cash] : lhState.picked.filter((at) => at !== cash);
    lhRun("review", lhGetReview);
  }
  if (!extra) return;
  lhState[extra] = e.target.checked;
  lhRun("review", lhGetReview);
});

function wireResolveButtons() {
  $$('[data-resolve-set]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const name = btn.dataset.resolveSet;
      const note = prompt(
        `Mark "${name}" as manually complete?\n\nOptional note (e.g. "scanned on old commander, 2022"):`,
        ""
      );
      if (note === null) return;  // cancelled
      await fetch(`/api/system/${encodeURIComponent(name)}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fully_fss: true, fully_mapped: true, note }),
      });
      invalidateCachedTabs();
      showSystem(name);  // reopen with fresh state
      if (state.lore !== null) loadLore();  // refresh lore tab badges if it's been visited
    });
  });
  $$('[data-resolve-clear]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const name = btn.dataset.resolveClear;
      if (!confirm(`Clear the manual-complete override for "${name}"?\n\nAnomalies will start flagging it again.`)) return;
      await fetch(`/api/system/${encodeURIComponent(name)}/resolve`, { method: "DELETE" });
      invalidateCachedTabs();
      showSystem(name);
      if (state.lore !== null) loadLore();
    });
  });
}

function invalidateCachedTabs() {
  state.summary = state.jumps = state.systems = state.biology = state.galaxy = state.systemIndex = null;
}

$("#modal-close").addEventListener("click", () => $("#system-modal").classList.add("hidden"));
$("#system-modal").addEventListener("click", (e) => {
  if (e.target.id === "system-modal") $("#system-modal").classList.add("hidden");
});

// --- refresh ---
$("#refresh-btn").addEventListener("click", async () => {
  $("#refresh-btn").textContent = "↻ reading…";
  await fetch("/api/refresh", { method: "POST" });
  await refreshActiveTab();
  $("#refresh-btn").textContent = "↻ Refresh";
});

// --- server process control ---
//
// ↻ Refresh re-reads your journals. It cannot pick up a change to the Python,
// which was loaded when the process started — that needs a restart, and then a
// reload here for the new static files. Both halves happen on one click.
//
// There is no Start. A stopped server cannot serve the page that would start it.
const serverState = { startedAt: null };

async function loadServerInfo() {
  try {
    const s = await api("/api/server");
    serverState.startedAt = s.started_at;
    $("#server-controls").classList.toggle("hidden", !s.controls);
    $("#server-stop").classList.toggle("hidden", !!s.desktop);   // an app quits when you close its window
  } catch { $("#server-controls").classList.add("hidden"); }
}

// A restart is only proven by a NEWER start time. "Does it answer?" is satisfied
// by the old process still serving — exactly what happens when the new code
// fails to import — and the pid is no good either: `execv` replaces the image
// inside the same process, so the pid is identical on both sides of a restart
// that definitely happened. Measured, not assumed.
async function waitForRestart(startedBefore, timeoutMs = 40000) {
  return waitForServer((s) => s.mode === "running" && s.started_at > startedBefore, timeoutMs);
}

// Stop swaps this image for standby.py on the same port, so the finish line is
// a different `mode`, not a dead socket.
async function waitForStandby(timeoutMs = 40000) {
  return waitForServer((s) => s.mode === "standby", timeoutMs);
}

async function waitForServer(done, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 400));
    try {
      const s = await api("/api/server");
      if (done(s)) return s;
    } catch { /* mid-exec, nothing listening for a moment — keep waiting */ }
  }
  return null;
}

function serverBusy(busy, label) {
  $("#server-restart").disabled = busy;
  $("#server-stop").disabled = busy;
  $("#server-restart").textContent = label || "⟲ Restart";
}

// --- the game folder ---
// Asked for at the top of every tab when there is nothing to read, and changeable in Settings.
const folderState = { info: null, busy: false, msg: "", typed: "" };

function folderHtml(f, st, settings) {
  const off = st.busy ? " disabled" : "";
  const title = settings ? "Game folder" : f.exists ? "No journals yet" : "Where is Elite Dangerous?";
  const why = settings ? "" : f.exists
    ? "Hunter found the game's folder, but there are no journals in it. Fly once and this fills in by itself."
    : "Hunter reads the journals the game writes while you fly, and couldn't find them on this computer.";
  return `<h2>${title}</h2>${why ? `<p>${why}</p>` : ""}
    <p><span class="muted">Folder:</span> ${f.path ? `${esc(f.path)}${f.exists ? "" : " (missing)"}` : "Not found"}
      ${settings ? `<br><span class="muted">Journals:</span> ${f.files.toLocaleString()}` : ""}</p>
    <div class="filter-row">
      <button type="button" data-folder="browse"${off}>Choose Folder…</button>
      <input type="text" data-folder-path placeholder="or paste it here" size="44" aria-label="Journal folder" value="${esc(st.typed)}"${off}>
      <button type="button" data-folder="use"${off}>Use This Folder</button>
      ${f.picked ? `<button type="button" data-folder="forget"${off}>Find It for Me</button>` : ""}
    </div>
    ${settings ? "" : '<p class="muted">On Windows it is usually Saved Games \\ Frontier Developments \\ Elite Dangerous.</p>'}
    ${st.msg ? `<p class="warn-text" role="status">${esc(st.msg)}</p>` : ""}`;
}

function drawFolder() {
  const f = folderState.info;
  if (!f) return;
  $("#folder-ask").classList.toggle("hidden", f.files > 0);
  $("#folder-ask").innerHTML = f.files > 0 ? "" : folderHtml(f, folderState, false);
  $("#folder-settings").innerHTML = folderHtml(f, folderState, true);
}

async function loadFolder() {
  if (folderState.busy) return;
  try { folderState.info = await api("/api/journal-folder"); } catch { return; }
  drawFolder();
}

async function folderPost(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Raxxla-Control": "1" }, body: JSON.stringify(body || {}) });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d;
}

document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-folder]");
  if (!btn || folderState.busy) return;
  const what = btn.dataset.folder;
  let path = what === "forget" ? null : btn.parentElement.querySelector("[data-folder-path]").value.trim();
  if (what === "use" && !path) { folderState.msg = "Paste the folder first."; drawFolder(); return; }
  folderState.typed = path || "";
  folderState.busy = true;
  folderState.msg = what === "browse" ? "Pick the folder in the window that opened." : "";
  drawFolder();
  try {
    if (what === "browse") path = (await folderPost("/api/journal-folder/browse")).path;
    if (what === "browse" && !path) { folderState.msg = ""; return; }
    await folderPost("/api/journal-folder", { path });
    folderState.msg = "Saved. Starting again to read it…";
    drawFolder();
    await restartServer();
  } catch (err) {
    folderState.msg = err.message;
  } finally {
    folderState.busy = false;
    drawFolder();
  }
});

// --- updates (updates.py) ---
// An update is offered at the top of every tab, and in Settings with a button to look now.
const updateState = { info: null, later: localStorage.getItem("updateLater"), msg: "", timer: null };
const UPDATE_BUSY = ["checking", "downloading", "installing"];

function updateHtml(u, st, settings) {
  const busy = UPDATE_BUSY.includes(u.status), off = busy ? " disabled" : "";
  const list = (notes) => notes.length ? `<ul>${notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : "";
  const bad = st.msg || u.error;
  const now = `<p><span class="muted">Version:</span> ${esc(u.version)}</p>`;
  if (!settings && u.failed) return `<h2>You're back on ${esc(u.version)}</h2>
    <p>Version ${esc(u.failed)} wouldn't start, so Hunter opened this one again. Your saves are fine.</p>
    <div class="filter-row"><button type="button" data-update="seen">Got It</button></div>`;
  if (!settings && u.updated) return `<h2>Hunter is now ${esc(u.updated.version)}</h2>${list(u.updated.notes)}
    <div class="filter-row"><button type="button" data-update="seen">Got It</button></div>`;
  const said = bad ? `<p class="warn-text" role="status">${esc(bad)}</p>` : "";
  if (!u.app) return settings ? `<h2>Hunter</h2>${now}` : "";
  const others = settings && (u.others || []).length ? `<div class="filter-row"><span class="muted">Other versions here:</span>
    ${u.others.map((v) => `<button type="button" data-update="use/${esc(v)}"${off}>Use ${esc(v)}</button>`).join("")}</div>` : "";
  if (!u.newer) return settings ? `<h2>Hunter</h2>${now}
    <div class="filter-row"><button type="button" data-update="check"${off}>${u.status === "checking" ? "Checking…" : "Check for Updates"}</button>
      ${u.status === "newest" ? "<span>You have the newest version.</span>" : ""}</div>${said}${others}` : "";
  const doing = u.status === "downloading" ? `Downloading… ${Number(u.percent)}%` : u.status === "installing" ? "Restarting. Hunter opens again by itself." : "";
  return `<h2>${settings ? "Hunter" : "Update ready"}</h2>${settings ? now : ""}
    <p><span class="muted">New version:</span> ${esc(u.newer.version)} (${Math.max(1, Math.round(u.newer.size / 1e6))} MB)</p>
    ${list(u.newer.notes)}
    <div class="filter-row"><button type="button" data-update="install"${off}>${doing || "Update and Restart"}</button>
      ${settings || busy ? "" : '<button type="button" data-update="later">Later</button>'}</div>${said}${others}`;
}

function drawUpdate() {
  const u = updateState.info;
  if (!u) return;
  if (lhState.d && lhState.d.too_old) drawLighthouse();
  const top = updateState.later === u.newer?.version && !u.updated && !u.failed && !UPDATE_BUSY.includes(u.status) ? "" : updateHtml(u, updateState, false);
  $("#update-ask").classList.toggle("hidden", !top);
  $("#update-ask").innerHTML = top;
  $("#update-settings").innerHTML = updateHtml(u, updateState, true);
}

async function loadUpdate() {
  clearTimeout(updateState.timer);
  try { updateState.info = await api("/api/update"); } catch { return; }
  drawUpdate();
  if (UPDATE_BUSY.includes(updateState.info.status)) updateState.timer = setTimeout(loadUpdate, 500);
}

document.addEventListener("click", async (e) => {
  const what = e.target.closest("[data-update]")?.dataset.update;
  if (!what) return;
  updateState.msg = "";
  if (what === "later") { localStorage.setItem("updateLater", updateState.later = updateState.info.newer.version); drawUpdate(); return; }
  if (what === "check") { updateState.info.status = "checking"; drawUpdate(); }
  try { await folderPost(`/api/update/${what}`); } catch (err) { updateState.msg = err.message; }
  loadUpdate();
});

async function restartServer() {
  const startedBefore = serverState.startedAt;
  serverBusy(true, "⟲ restarting…");
  setLiveStatus("error", "restarting…");
  try {
    const r = await fetch("/api/server/restart",
                          { method: "POST", headers: { "X-Raxxla-Control": "1" } });
    if (!r.ok) throw new Error((await r.json()).error || `HTTP ${r.status}`);
  } catch (e) {
    serverBusy(false);
    setLiveStatus("error", "restart refused");
    alert(`Restart refused: ${e.message}`);
    return;
  }
  const fresh = await waitForRestart(startedBefore);
  if (fresh) { location.reload(); return; }
  // Either nothing came back (the new code doesn't import — check the terminal,
  // nothing is listening now) or the original process is still serving, meaning
  // the exec failed and you are still on the old code. Both are worth saying out
  // loud rather than spinning forever on a hopeful spinner.
  serverBusy(false);
  setLiveStatus("error", "restart failed");
  alert("The server never came back up on a fresh start. Check the terminal it " +
        "was started from — if the Python fails to import, nothing is listening now.");
}
$("#server-restart").addEventListener("click", restartServer);

$("#server-stop").addEventListener("click", async () => {
  if (!confirm("Stop the server?\n\nThe app unloads and this tab lands on the " +
               "launch page, where a Start button brings it back.")) return;
  serverBusy(true, "⟲ Restart");
  setLiveStatus("error", "stopping…");
  // The SSE stream dies with the app image; without this it spends the whole
  // standby period retrying a socket that answers as a different program.
  if (eventSource) eventSource.close();
  try {
    const r = await fetch("/api/server/stop",
                          { method: "POST", headers: { "X-Raxxla-Control": "1" } });
    if (!r.ok) throw new Error((await r.json()).error || `HTTP ${r.status}`);
  } catch (e) {
    serverBusy(false);
    connectLive();
    alert(`Stop refused: ${e.message}`);
    return;
  }
  if (await waitForStandby()) { location.href = "/"; return; }
  serverBusy(false);
  setLiveStatus("error", "stop failed");
  alert("The launch page never came up — check the terminal this was started from.");
});

// --- init ---
initTabs();
loadFolder();
loadUpdate();
initRailFit();
initSidebar();
initProfilePopout();
initAvatarImage();
loadServerInfo();
// Long explanatory paragraphs fold to their first line with an ⓘ that opens
// the rest. The explanation is still there for when you need it; it just stops
// standing between you and the data every time you open a tab. Only static
// prose: a paragraph with an id is rewritten by code, and one holding a
// control has to stay usable. A tab that writes its own explanations calls
// this after rendering, with withIds, so its filled-in paragraphs fold too.
const INTRO_FOLD_CHARS = 150;
function foldIntros(root = document, withIds = false) {
  root.querySelectorAll(".tab-panel p.muted").forEach((p) => {
    // no-fold: a paragraph that reads fine open (the Carrier hop-log note).
    if ((p.id && !withIds) || p.closest(".intro-fold, .cr-rail") || p.classList.contains("cr-note") || p.classList.contains("no-fold")) return;
    if (p.querySelector("input, select, button, textarea")) return;
    if (p.textContent.replace(/\s+/g, " ").trim().length <= INTRO_FOLD_CHARS) return;
    const wrap = document.createElement("div");
    wrap.className = "intro-fold";
    p.replaceWith(wrap);
    wrap.appendChild(p);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "intro-i";
    btn.title = "Show the full explanation";
    btn.textContent = "ⓘ";
    btn.setAttribute("aria-expanded", "false");
    wrap.appendChild(btn);
    btn.addEventListener("click", () => {
      const open = wrap.classList.toggle("open");
      btn.setAttribute("aria-expanded", String(open));
      btn.title = open ? "Fold it back to one line" : "Show the full explanation";
    });
  });
}
foldIntros();
updateWatchCount();
ensureBioValues();   // load the authoritative exobiology value table up front
// Restore the last tab you were on.
(async () => {
  let saved = store.get("active_tab");
  if (saved === "biology") saved = "biolog"; // Biology + Bio Log merged into one tab
  // Candidates, Watchlist and Lore are all the Raxxla hunt; they merged into
  // one tab with sub-modes. Without this, anyone whose last tab was one of
  // them opens to a blank app.
  if (saved === "candidates" || saved === "watchlist" || saved === "lore") saved = "raxxla";
  // Wings folded into Operations as its second view.
  if (saved === "wings") { saved = "operations"; operationsState.mode = "wings"; }
  // Only the summary first: the header wants the commander name off it, and the
  // Collection's ledger is the most expensive read in the app. Lighthouse is the
  // front page (it took over from the Dashboard, now the Collection tab).
  try { state.summary = await api("/api/summary"); applySummary(state.summary); } catch {}
  switchTab(saved && $(`.tab[data-tab="${saved}"]`) ? saved : "lighthouse");
})();
connectLive();


// --- Contacts alerts: a sound and a spoken callout when someone you track
// comes online, or their carrier turns up in a new system. Checked on every
// live change, whatever tab is open. The first check after loading only sets
// the baseline, so opening the app never fires an alert on its own.
const ctAlert = { online: null, carriers: null, ctx: null };
const ctAlertsOn = () => store.get("contact_alerts", "1") === "1";

// Browsers only allow sound after you've clicked something on the page, so
// the audio context is opened on the first click anywhere.
document.addEventListener("pointerdown", () => {
  if (!ctAlert.ctx) {
    try { ctAlert.ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch {}
  } else if (ctAlert.ctx.state === "suspended") ctAlert.ctx.resume();
}, { capture: true });

function ctBeep(kind) {
  const ctx = ctAlert.ctx;
  if (!ctx) return false;
  // Online: three rising pings. Carrier move: two low pulses.
  const notes = kind === "online" ? [[660, 0], [880, 0.16], [1320, 0.32]] : [[330, 0], [330, 0.28]];
  for (const [f, at] of notes) {
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.type = "triangle"; o.frequency.value = f;
    const t0 = ctx.currentTime + at;
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(0.35, t0 + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.22);
    o.connect(g).connect(ctx.destination);
    o.start(t0); o.stop(t0 + 0.25);
  }
  return true;
}

function ctSay(text) {
  try {
    const u = new SpeechSynthesisUtterance(text);
    u.rate = 1.05;
    setTimeout(() => speechSynthesis.speak(u), 600);
  } catch {}
}

function ctToast(text, kind) {
  let box = $("#ct-toasts");
  if (!box) { box = document.createElement("div"); box.id = "ct-toasts"; document.body.appendChild(box); }
  const el = document.createElement("div");
  el.className = `ct-toast ${kind}`;
  el.textContent = text;
  el.addEventListener("click", () => { el.remove(); switchTab("contacts"); });
  box.appendChild(el);
  setTimeout(() => el.remove(), 60000);
}

function ctFireAlert(kind, toast, spoken) {
  ctToast(toast, kind);
  if (!ctAlertsOn()) return;
  const played = ctBeep(kind);
  ctSay(spoken);
  if (!played) $("#ct-toasts").lastChild.title = "Click anywhere in the app once so the browser allows sound.";
}

async function checkContactAlerts() {
  let d;
  try { d = await api("/api/contacts?scope=tracked"); } catch { return; }
  const online = new Set((d.rows || []).filter((r) => r.online_now).map((r) => r.key));
  const names = Object.fromEntries((d.rows || []).map((r) => [r.key, r.name]));
  const carriers = d.tracked_carriers || {};
  if (ctAlert.online) {
    for (const k of online) if (!ctAlert.online.has(k)) {
      ctFireAlert("online", `● ${names[k] || k} is online`, `Target online. ${names[k] || k}.`);
    }
    for (const [k, c] of Object.entries(carriers)) {
      const was = ctAlert.carriers[k];
      if (was && was.system !== c.system) {
        ctFireAlert("carrier", `⬢ ${c.name}'s carrier ${c.callsign} is in ${c.system}`,
          `Target carrier moved. ${c.system}.`);
      }
    }
  }
  ctAlert.online = online;
  ctAlert.carriers = carriers;
}
checkContactAlerts();

// --- Contacts: other commanders, from your own journals (contacts.py) -------
const contactsState = { scope: "friends", q: "", list: null, sel: null, detail: null };

function ctAgo(ts) {
  if (!ts) return "never";
  const s = (Date.now() - Date.parse(ts)) / 1000;
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 129600) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}
function ctDur(a, b) {
  const m = Math.max(0, (Date.parse(b) - Date.parse(a)) / 60000);
  return m < 90 ? `${Math.round(m)} min` : `${(m / 60).toFixed(1)} h`;
}
const CT_HOW = { scanned: "you scanned them", chat: "spoke on the system channel", combat: "combat",
  logged: "you logged it", signal: "carrier on your scanner", docked: "you docked on it", jumped_aboard: "jumped with you aboard" };
const CT_PVP = { you_killed: "You killed them", killed_you: "They killed you", interdicted_you: "They interdicted you",
  you_interdicted: "You interdicted them", you_escaped: "You escaped their interdiction" };

// Codes sent to you in game, each as the line Lighthouse asks for.
function ctCodesHtml(codes) {
  if (!codes || !codes.length) return "";
  return `<div class="section-card ct-codes"><strong>Lighthouse codes sent to you</strong>
    <p class="cr-note">The game wrote the sender's name, so it can't be faked. Copy the line and paste it into Lighthouse's Surveyor Console.</p>
    ${codes.map((c) => `<div class="cr-sub"><b>${esc(c.name)}</b> <code>${esc(c.code)}</code> <span class="muted">${esc(ctAgo(c.at))}</span>
      <button type="button" class="copy-name" data-copy="${esc(c.line)}" title="Copy the line for Lighthouse">⧉</button></div>`).join("")}</div>`;
}

async function loadContacts() {
  if (!contactsState.list) {
    try { contactsState.list = await api(`/api/contacts?scope=all`); }
    catch { $("#contacts-list").innerHTML = `<p class="muted" style="padding:0.6rem">Couldn't load right now — will retry on the next journal update.</p>`; return; }
  }
  $("#contacts-codes").innerHTML = ctCodesHtml(contactsState.list.codes);
  renderContactsFilters();
  renderContactsList();
  updateContactsBadge();
  if (!contactsState.sel) {
    const first = (contactsState.list.rows || []).find((r) => r.tracked) || null;
    if (first) contactsState.sel = first.key;
  }
  await loadContactDetail();
}

function updateContactsBadge() {
  const rows = ((contactsState.list || {}).rows || []).filter((r) => r.tracked && r.online_now);
  const el = $("#contacts-tab-online");
  if (el) el.innerHTML = rows.length ? ` <span class="ct-dot on" title="${esc(rows.map((r) => r.name).join(", "))} online"></span>` : "";
}

function renderContactsFilters() {
  const d = contactsState.list || {};
  const c = d.counts || {};
  const chip = (v, label) => `<button type="button" class="rmode${contactsState.scope === v ? " on" : ""}" data-cts="${v}">${esc(label)}</button>`;
  $("#contacts-filters").innerHTML = `
    <div class="route-modes">${chip("tracked", `Tracked (${c.tracked || 0})`)}${chip("friends", `Friends (${c.friends || 0})`)}${chip("squadron", `${d.squadron_tag ? `[${d.squadron_tag}]` : "Squadron"} (${c.squadron || 0})`)}${chip("all", `Everyone (${(c.all || 0).toLocaleString()})`)}</div>
    <input id="contacts-q" class="cr-select" placeholder="Find a commander…" value="${esc(contactsState.q)}">
    <button type="button" id="ct-alerts" class="rmode${ctAlertsOn() ? " on" : ""}" title="A sound and a spoken callout when someone you track comes online or their carrier moves. Click anywhere in the app once after loading so the browser allows sound.">${ctAlertsOn() ? "🔔 Alerts on" : "🔕 Alerts off"}</button>
    <button type="button" id="ct-alert-test" class="rmode" title="Play the alert">Test</button>
    <span class="muted">${d.game_running ? "Your game is running: online status is live." : `Your game isn't running: online status is as of ${esc(tsShort(d.last_event_at))}.`}</span>`;
  $("#ct-alerts").addEventListener("click", () => {
    store.set("contact_alerts", ctAlertsOn() ? "0" : "1"); renderContactsFilters();
  });
  $("#ct-alert-test").addEventListener("click", () => {
    if (!ctAlertsOn()) { store.set("contact_alerts", "1"); renderContactsFilters(); }
    ctFireAlert("online", "● Test: a tracked commander is online", "Target online. Test.");
  });
  if (contactsState.scope === "squadron") {
    const roster = d.roster || [];
    $("#contacts-filters").insertAdjacentHTML("beforeend", `
      <details class="ct-track ct-roster"${roster.length ? "" : " open"}><summary>${roster.length
        ? `Roster: ${roster.length} pasted, plus anyone your journals place in the squadron — edit`
        : "Showing who spoke on squadron chat or wears your tag. Add your Inara roster"}</summary>
        <div class="ct-form">
          <label>One commander per line, or rows copied from your squadron's Inara roster page
            <textarea id="ct-roster" rows="8">${esc(roster.join("\n"))}</textarea></label>
          <div><button id="ct-roster-save" type="button">Save roster</button></div>
        </div>
      </details>`);
    $("#ct-roster-save").addEventListener("click", async () => {
      await api("/api/contacts/roster", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: $("#ct-roster").value }) });
      contactsState.list = null; await loadContacts();
    });
  }
  $$("#contacts-filters [data-cts]").forEach((b) => b.addEventListener("click", () => {
    contactsState.scope = b.dataset.cts; renderContactsFilters(); renderContactsList();
  }));
  $("#contacts-q").addEventListener("input", (e) => { contactsState.q = e.target.value; renderContactsList(); });
}

function renderContactsList() {
  const q = contactsState.q.trim().toLowerCase();
  let rows = (contactsState.list || {}).rows || [];
  if (contactsState.scope === "tracked") rows = rows.filter((r) => r.tracked);
  if (contactsState.scope === "friends") rows = rows.filter((r) => r.tracked || r.friend);
  if (contactsState.scope === "squadron") rows = rows.filter((r) => r.squadmate);
  if (q) rows = rows.filter((r) => r.key.includes(q));
  const shown = rows.slice(0, 300);
  // Slim rows: who, whether they're on, where they were last. Everything
  // else lives on the commander card beside the list.
  $("#contacts-list").innerHTML = shown.length ? shown.map((r) => {
    const status = r.online_now ? `<span class="ct-on">online now</span>`
      : r.online_unconfirmed ? `<span title="The game logged them coming online but no sign-off, and it often misses those">came on ${esc(ctAgo(r.online_ping))}, maybe gone</span>`
      : r.last_online ? `last on ${esc(ctAgo(r.last_online))}`
      : r.last_seen ? `seen ${esc(ctAgo(r.last_seen))}` : "no sightings";
    const tip = [r.friend && "friend", r.squadron && `[${r.squadron}]`, r.ship,
      r.scans && `${r.scans} scan${r.scans === 1 ? "" : "s"}`, r.messages && `${r.messages} msg`,
      r.wing && `winged ×${r.wing}`, r.pvp && `PvP ×${r.pvp}`].filter(Boolean).join(" · ");
    return `<div class="ct-row${r.key === contactsState.sel ? " sel" : ""}${r.tracked ? " tracked" : ""}" data-ct="${esc(r.key)}" title="${esc(tip)}">
      <div class="ct-row-top">
        <span class="ct-dot${r.online_now ? " on" : ""}"></span>
        <strong class="ct-row-name">${esc(r.name)}</strong>
        ${r.tracked ? `<span class="ct-star" title="Tracked">★</span>` : ""}
        ${r.squadmate ? `<span class="ct-sq" title="${[r.on_roster && "On your pasted roster", r.squad_msgs && `Spoke on your squadron channel ${r.squad_msgs}×`, !r.on_roster && !r.squad_msgs && "Last scanned wearing your squadron's tag"].filter(Boolean).join(" · ")}">squad</span>` : ""}
        ${r.pvp ? `<span class="ct-pvp" title="PvP encounters">⚔${esc(r.pvp)}</span>` : ""}
      </div>
      <div class="ct-row-sub">${status}${r.last_system ? ` · <span class="system" data-system="${esc(r.last_system)}">${esc(r.last_system)}</span>` : ""}</div>
    </div>`;
  }).join("") + (rows.length > shown.length ? `<p class="muted" style="padding:0.6rem">…and ${(rows.length - shown.length).toLocaleString()} more — search to narrow it down.</p>` : "")
    : `<p class="muted" style="padding:0.6rem">${contactsState.scope === "tracked" ? "No one tracked yet — pick a commander and press Track." : "No one matches."}</p>`;
  $$("#contacts-list [data-ct]").forEach((el) => el.addEventListener("click", (e) => {
    if (e.target.closest("[data-system]")) return;
    contactsState.sel = el.dataset.ct; contactsState.detail = null;
    renderContactsList(); loadContactDetail();
  }));
  wireSystemClicks($("#contacts-list"));
}

async function loadContactDetail() {
  const box = $("#contacts-detail");
  if (!contactsState.sel) { box.innerHTML = `<div class="section-card"><p class="muted">Pick a commander to see everything your journals hold on them.</p></div>`; return; }
  if (!contactsState.detail || contactsState.detail.key !== contactsState.sel) {
    try { contactsState.detail = await api(`/api/contacts/${encodeURIComponent(contactsState.sel)}`); }
    catch { box.innerHTML = `<div class="section-card"><p class="muted">Couldn't load that commander.</p></div>`; return; }
  }
  renderContactDetail(contactsState.detail);
}

function ctHeatmap(rate, mine) {
  if (!rate) return "";
  const tz = -new Date().getTimezoneOffset() / 60;
  let best = -1, bestH = null;
  rate.forEach((r, h) => { if (r != null && mine[h] >= 3 && r > best) { best = r; bestH = h; } });
  // Shaded against their own busiest hour, so the pattern shows even for
  // someone who's rarely on; the exact share is in each cell's tooltip.
  const peak = Math.max(0.01, ...rate.filter((r) => r != null));
  const cells = rate.map((r, h) => {
    const a = r == null ? 0 : Math.max(0.06, r / peak);
    return `<div class="ct-hcell${r == null ? " none" : ""}" style="--a:${a.toFixed(3)}" title="${String(h).padStart(2, "0")}:00 UTC — ${r == null ? "you've never played at this hour" : `online ${Math.round(r * 100)}% of the ${mine[h]} times you played then`}"></div>`;
  }).join("");
  const labels = rate.map((_, h) => `<span>${h % 3 === 0 ? String(h).padStart(2, "0") : ""}</span>`).join("");
  const localH = bestH == null ? null : ((bestH + tz) % 24 + 24) % 24;
  return `<h4>When they play <span class="muted">(UTC hour of day)</span></h4>
    <div class="ct-heat">${cells}</div><div class="ct-heat ct-heat-lab">${labels}</div>
    ${bestH != null ? `<p class="muted no-fold">Most likely on at <strong>${String(bestH).padStart(2, "0")}:00 UTC</strong> (${String(Math.floor(localH)).padStart(2, "0")}:00 your time): online ${Math.round(best * 100)}% of the times you were playing then.</p>` : ""}`;
}

const CT_SOURCE = { you: "your journal", spansh: "Spansh", eddn: "live feed" };
function ctSourceName(s) { return CT_SOURCE[s.source] || s.source || "your journal"; }
function ctSourceTag(s) {
  if (!s.source || s.source === "you") return "";
  return `<span class="tag${s.source === "eddn" ? " good" : ""}">${esc(ctSourceName(s))}</span>`;
}
function ctHowLabel(s) {
  if (!s.source || s.source === "you") return CT_HOW[s.how] || s.how;
  if (s.source === "spansh") return "last reported to Spansh";
  return { signal: "on another player's scanner", docked: "another player docked", carrierjump: "jumped with a player aboard",
    location: "a player logged in aboard", market: "another player opened its market" }[s.how] || s.how;
}
function ctWatchControls(d) {
  const w = d.carrier_watch || {};
  let state = "off";
  if (w.enabled && !w.network_enabled) state = "on, but the app is offline";
  else if (w.enabled && w.error) state = `reconnecting (${w.error})`;
  else if (w.enabled && w.connected) state = `listening · ${Number(w.messages || 0).toLocaleString()} messages checked${w.last_match ? ` · last match ${tsShort(w.last_match.ts)}` : ""}`;
  else if (w.enabled) state = "connecting…";
  const untracked = d.tracked ? "" : `<p class="muted no-fold">The live watch only follows carriers of commanders you track: press ☆ Track above to include this one.</p>`;
  return `${untracked}<div class="ct-watch">
    <button type="button" id="ct-locate">Where is it now? (Spansh)</button>
    <button type="button" id="ct-watch-toggle" class="${w.enabled ? "on" : ""}">${w.enabled ? "Stop live watch" : "Start live watch"}</button>
    <span class="muted" id="ct-watch-state">Live watch: ${esc(state)}</span>
  </div>
  <p class="muted no-fold">Spansh: one request, the last time anyone's uploader reported it. Live watch: listens to the feed EDMC and EDDiscovery users upload to, and logs it the moment anyone drops into its system, docks on it or opens its market. It receives the whole feed while on (filtered here, nothing stored but matches).</p>`;
}

// Suggestions for the log-location box: the same list as System Info's search
// (systems from your journals, plus lore systems). Arrow keys pick one;
// Enter logs whatever is in the box, so a system you've never visited can
// still be typed in full.
async function ctWireLogSuggest(logIt) {
  const input = $("#ct-log-system");
  const box = $("#ct-log-results");
  if (!input || !box) return;
  let sel = -1;
  const rows = () => [...box.querySelectorAll(".search-result")];
  const mark = () => rows().forEach((r, i) => r.classList.toggle("active", i === sel));
  const render = () => {
    const q = input.value.trim().toLowerCase();
    sel = -1;
    if (!q) { box.classList.add("hidden"); return; }
    const m = firstMatches(sweepState.centerOptions || [], q);
    box.innerHTML = m.length
      ? m.map((o) => `<div class="search-result" data-name="${esc(o.name)}"><span class="sr-name">${esc(o.name)}</span><span class="sr-meta">${o.visited ? "✓ visited" : o.source === "lore" ? "lore" : ""}</span></div>`).join("")
      : `<div class="search-empty">Not in your journals: type the full name and press Enter.</div>`;
    box.classList.remove("hidden");
  };
  const pick = (name) => { input.value = name; box.classList.add("hidden"); input.focus(); };
  input.addEventListener("input", render);
  input.addEventListener("keydown", (e) => {
    const rs = rows();
    if (e.key === "ArrowDown" && rs.length) { e.preventDefault(); sel = Math.min(sel + 1, rs.length - 1); mark(); }
    else if (e.key === "ArrowUp" && rs.length) { e.preventDefault(); sel = Math.max(sel - 1, 0); mark(); }
    else if (e.key === "Escape") box.classList.add("hidden");
    else if (e.key === "Enter") {
      e.preventDefault();
      if (sel >= 0 && rs[sel] && !box.classList.contains("hidden")) pick(rs[sel].dataset.name);
      else { box.classList.add("hidden"); logIt(); }
    }
  });
  box.addEventListener("mousedown", (e) => {
    const r = e.target.closest(".search-result");
    if (r) { e.preventDefault(); pick(r.dataset.name); }
  });
  input.addEventListener("blur", () => setTimeout(() => box.classList.add("hidden"), 150));
  if (!sweepState.centerOptions) await loadCenterOptions();
}

function renderContactDetail(d) {
  const info = d.info || {};
  const hasInfo = !!(info.carrier || info.inara || info.note);
  const scansNew = [...(d.scans || [])].reverse();
  const last = scansNew[0] || {};
  const status = d.online_now
    ? `<span class="tag good">● ONLINE since ${esc(tsShort(d.online_since))}</span>`
    : d.online_unconfirmed ? `<span class="tag warn" title="The game logs friends coming online far more reliably than going offline, so after 90 minutes an unanswered Online no longer counts">● Came online ${esc(tsShort(d.online_ping))} (${esc(ctAgo(d.online_ping))}), no sign-off logged; may have left</span>`
    : d.last_online ? `<span class="muted">Online until at least ${esc(tsShort(d.last_online))} (${esc(ctAgo(d.last_online))})</span>` : "";
  const sessions = [...(d.sessions || [])].reverse().slice(0, 12);
  const carrier = d.carrier;
  const carrierRows = carrier ? [...carrier.sightings].reverse() : [];
  const sightings = [...(d.sightings || [])].reverse().slice(0, 30);
  const pvp = [...(d.pvp || [])].reverse();
  const msgs = [...(d.messages || [])].reverse().slice(0, 15);

  $("#contacts-detail").innerHTML = `
  <div class="section-card sc-cyan">
    <div class="bio-head"><h3 style="margin:0">CMDR ${esc(d.name)}</h3> ${status}
      <button type="button" id="ct-track-toggle" class="ct-track-btn${d.tracked ? " on" : ""}" title="${d.tracked ? "Tracked: pinned to the top, and their carrier is followed by the live watch. Click to stop; saved info stays." : "Pin them to the top and follow their carrier on the live watch"}">${d.tracked ? "★ Tracking" : "☆ Track"}</button></div>
    <div class="bio-stats">
      ${d.friend ? `<span class="tag">friend${d.friended_at ? ` since ${esc(tsShort(d.friended_at).slice(0, 10))}` : ""}</span>` : ""}
      ${last.ship ? `<span class="tag">${esc(last.ship)}</span>` : ""}${last.rank ? `<span class="tag">${esc(last.rank)}</span>` : ""}
      ${last.squadron ? `<span class="tag">[${esc(last.squadron)}]</span>` : ""}${last.power ? `<span class="tag">${esc(last.power)}</span>` : ""}
      ${info.inara ? `<a class="ct-link" href="${esc(info.inara)}" target="_blank" rel="noopener">Inara ↗</a>` : ""}
    </div>
    <div class="lo-summary" style="margin-top:0.6rem">
      <div><span class="sb-big">${esc((d.online_sightings || 0).toLocaleString())}</span><span class="sb-cap">times seen online</span></div>
      <div><span class="sb-big">${esc(d.online_hours_seen || 0)}</span><span class="sb-cap">hours online while you played</span></div>
      <div><span class="sb-big">${esc((d.scans || []).length)}</span><span class="sb-cap">scans</span></div>
      <div><span class="sb-big${pvp.length ? " cr-owed" : ""}">${esc(pvp.length)}</span><span class="sb-cap">PvP encounters</span></div>
    </div>
    ${ctHeatmap(d.by_hour_rate, d.my_by_hour || [])}
    <details class="ct-track"${hasInfo ? "" : " open"}><summary>${hasInfo ? "Carrier, Inara & notes — edit" : "Add their carrier, Inara page or notes"}</summary>
      <div class="ct-form">
        <label>Their carrier callsign <input id="ct-carrier" placeholder="ABC-123" value="${esc(info.carrier || "")}"></label>
        <label>Inara page <input id="ct-inara" placeholder="https://inara.cz/elite/cmdr/…" value="${esc(info.inara || "")}"></label>
        <label>Notes <textarea id="ct-note" rows="2">${esc(info.note || "")}</textarea></label>
        <div><button id="ct-save" type="button">Save</button> <span class="muted">Saving doesn't change tracking.</span></div>
      </div>
    </details>
    ${info.note ? `<p class="note-text">${esc(info.note)}</p>` : ""}
  </div>

  ${carrier ? `<div class="section-card">
    <h4>Carrier ${esc(carrier.name || "")} ${esc(carrier.callsign)}</h4>
    ${carrierRows.length ? `<p class="muted no-fold">Last placed in <span class="system" data-system="${esc(carrierRows[0].system)}">${esc(carrierRows[0].system)}</span> ${esc(ctAgo(carrierRows[0].last))}${carrierRows[0].dist_from_here != null ? ` · ${esc(carrierRows[0].dist_from_here)} ly from you` : ""} (${esc(ctSourceName(carrierRows[0]))}). Carriers move: this is the last report, not a live position.</p>
      ${carrierRows.map((s) => `<div class="ct-line"><span><span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span> ${ctSourceTag(s)}</span><span class="muted">${esc(tsShort(s.first))}${s.last !== s.first ? ` → ${esc(tsShort(s.last))}` : ""} · ${esc(ctHowLabel(s))}${s.dist_from_here != null ? ` · ${esc(s.dist_from_here)} ly` : ""}</span></div>`).join("")}`
      : `<p class="muted no-fold">No sightings yet: not on your scanner, not from Spansh, not on the live feed.</p>`}
    ${ctWatchControls(d)}
  </div>` : (d.squadron_carriers || []).length ? `<div class="section-card">
    <h4>Carriers flying their squadron tag</h4>
    <p class="muted no-fold">Which carrier is theirs isn't journaled. These carry the [${esc(last.squadron || "")}] tag from their last scan — link one if you know it's theirs.</p>
    ${d.squadron_carriers.map((c) => `<div class="ct-line"><span>${esc(c.name || "")} <strong>${esc(c.callsign)}</strong></span><span class="muted">last in ${esc(c.last_system)} ${esc(ctAgo(c.last_seen))} <button type="button" data-ct-link="${esc(c.callsign)}">Link</button></span></div>`).join("")}
  </div>` : ""}

  ${sessions.length ? `<div class="section-card"><h4>Recent sessions <span class="muted">(seen while you were playing)</span></h4>
    ${sessions.map((s) => `<div class="ct-line"><span>${esc(tsShort(s.start))}</span><span class="muted">${s.open && d.online_now ? "still online" : `${esc(ctDur(s.start, s.end))}${s.end ? ` → ${esc(tsShort(s.end).slice(11))}` : ""}`}</span></div>`).join("")}
  </div>` : ""}

  <div class="section-card"><h4>Where you've seen them</h4>
    <div class="ct-log">
      <span class="ct-log-field"><input id="ct-log-system" placeholder="System from your friends panel" autocomplete="off"><div id="ct-log-results" class="search-results hidden"></div></span>
      <button id="ct-log-btn" type="button">Log location</button>
      <span class="muted" id="ct-log-msg">When they're in Open, the in-game friends panel shows their system. The game doesn't write it to the journal, so log it here.</span>
    </div>
    ${sightings.length ? sightings.map((s) => `<div class="ct-line"><span class="system" data-system="${esc(s.system)}">${esc(s.system)}</span><span class="muted">${esc(tsShort(s.last))} · ${esc(CT_HOW[s.how] || s.how)}${s.count > 1 ? ` ×${esc(s.count)}` : ""}${s.dist_from_here != null ? ` · ${esc(s.dist_from_here)} ly` : ""}${s.logged ? ` <button type="button" class="ct-unlog" data-at="${esc(s.first)}" title="Remove this logged location">×</button>` : ""}</span></div>`).join("")
      : `<p class="muted no-fold">Nowhere yet.</p>`}
  </div>

  ${scansNew.length ? `<div class="section-card"><h4>Scans</h4>
    ${scansNew.slice(0, 15).map((s) => `<div class="ct-line"><span>${esc(s.ship || "?")}${s.rank ? ` · ${esc(s.rank)}` : ""}${s.legal_status && s.legal_status !== "Clean" ? ` · <span class="tag warn">${esc(s.legal_status)}</span>` : ""}</span><span class="muted">${esc(tsShort(s.timestamp))}${s.system ? ` · ${esc(s.system)}` : ""}${s.power ? ` · ${esc(s.power)}` : ""}</span></div>`).join("")}
  </div>` : ""}

  ${pvp.length ? `<div class="section-card"><h4>PvP</h4>
    ${pvp.map((e) => `<div class="ct-line"><span>${esc(CT_PVP[e.kind] || e.kind)}${e.ship ? ` (${esc(e.ship)})` : ""}</span><span class="muted">${esc(tsShort(e.timestamp))}${e.system ? ` · ${esc(e.system)}` : ""}</span></div>`).join("")}
  </div>` : ""}

  ${(d.wing || []).length ? `<div class="section-card"><h4>Winged up <span class="muted">(${esc(d.wing.length)}×)</span></h4><p class="muted no-fold">Last ${esc(tsShort(d.wing[d.wing.length - 1].timestamp))}.</p></div>` : ""}

  ${msgs.length ? `<div class="section-card"><h4>Messages</h4>
    ${msgs.map((m) => `<div class="ct-line"><span>${esc(m.text)}</span><span class="muted">${esc(m.channel)} · ${esc(tsShort(m.timestamp))}${m.system ? ` · ${esc(m.system)}` : ""}</span></div>`).join("")}
  </div>` : ""}`;

  wireSystemClicks($("#contacts-detail"));
  const reload = async () => { contactsState.list = null; contactsState.detail = null; await loadContacts(); };
  const save = async (overrides = {}) => {
    const body = { carrier: $("#ct-carrier").value, inara: $("#ct-inara").value, note: $("#ct-note").value, ...overrides };
    await api(`/api/contacts/${encodeURIComponent(d.name)}/info`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    await reload();
  };
  $("#ct-save").addEventListener("click", () => save());
  const logIt = async () => {
    const sys = $("#ct-log-system").value.trim();
    if (!sys) return;
    const r = await fetch(`/api/contacts/${encodeURIComponent(d.name)}/location`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ system: sys }) });
    if (!r.ok) { $("#ct-log-msg").textContent = (await r.json().catch(() => ({}))).error || "Couldn't save"; return; }
    await reload();
  };
  $("#ct-log-btn").addEventListener("click", logIt);
  ctWireLogSuggest(logIt);
  for (const b of document.querySelectorAll("#contacts-detail .ct-unlog")) b.addEventListener("click", async () => {
    await fetch(`/api/contacts/${encodeURIComponent(d.name)}/location?at=${encodeURIComponent(b.dataset.at)}`, { method: "DELETE" });
    await reload();
  });
  $("#ct-track-toggle").addEventListener("click", async () => {
    await api(`/api/contacts/${encodeURIComponent(d.name)}/track`, { method: d.tracked ? "DELETE" : "POST" });
    await reload();
  });
  const loc = $("#ct-locate");
  if (loc) loc.addEventListener("click", async () => {
    loc.disabled = true; loc.textContent = "Asking Spansh…";
    const r = await fetch(`/api/contacts/${encodeURIComponent(d.name)}/carrier/locate`, { method: "POST" });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) { loc.disabled = false; loc.textContent = "Where is it now? (Spansh)"; $("#ct-watch-state").textContent = body.error || "Spansh lookup failed"; return; }
    contactsState.detail = null; await loadContactDetail();
  });
  const wt = $("#ct-watch-toggle");
  if (wt) wt.addEventListener("click", async () => {
    const on = !((d.carrier_watch || {}).enabled);
    await api("/api/carrier-watch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: on }) });
    contactsState.detail = null; await loadContactDetail();
    if (on) setTimeout(async () => { if (activeTab === "contacts") { contactsState.detail = null; await loadContactDetail(); } }, 6000);
  });
  $$("#contacts-detail [data-ct-link]").forEach((b) => b.addEventListener("click", () => save({ carrier: b.dataset.ctLink })));
}
