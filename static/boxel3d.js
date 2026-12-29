// Boxel 3D — vanilla-JS + Three.js port of the boxel-viewer.jsx artifact.
// Fed by /api/boxel-survey (offline: boxel.explore + catalog.db GEC + bio),
// NOT the artifact's network EDSM/GEC clients. Renders one boxel — the current
// system's cube by default, following it live on SSE journal changes, with a
// survey/probe control to inspect any other system or raw id64.
//
// Honesty note vs the artifact: our "unvisited" means PROVEN to exist (Elite
// numbers a boxel 0..N contiguously) and YOU have never been — never the
// artifact's network-only "virgin / nobody has it". The status legend below is
// worded to match, so the map never overclaims.
(function () {
  "use strict";

  const C = {
    void_: "#080B10", panel: "#0F141B", panel2: "#131A23",
    amber: "#FF8A1E", amberDim: "#B35F13", cyan: "#3FC6D6",
    red: "#E0524A", ink: "#D9DDE3", inkDim: "#8A929E", line: "#232C38",
    slate: "#4A5B70", virgin: "#F2F5FA",
  };
  const MONO = "'Share Tech Mono', ui-monospace, monospace";

  // Status vocabulary shared with boxel_survey.py. Labels are deliberately
  // honest about what the offline engine can and cannot prove.
  const STATUS_META = {
    scanned:             { color: C.amber,    label: "SCANNED (YOU)" },
    partial:             { color: C.amberDim, label: "VISITED · PARTIAL (YOU)" },
    edsm_known:          { color: C.cyan,     label: "KNOWN · NOT YOU" },       // community has it
    unvisited_candidate: { color: C.virgin,   label: "VIRGIN · NOBODY" },       // you & EDSM both lack
    unknown_community:   { color: C.slate,    label: "UNVISITED (YOU) · COMM ?" }, // EDSM unchecked
    gec_only:            { color: C.slate,    label: "POI (catalogued)" },
    notable:             { color: "#F2C14E",  label: "NOTABLE FIND" },
  };
  const STATUS_ORDER = ["scanned", "partial", "edsm_known", "unvisited_candidate",
                        "unknown_community", "gec_only"];

  const GEC_COLORS = {
    "Stellar Features": "#F2C14E", "Planetary Features": "#E0524A",
    "Planetary Circumnavigation": "#C77DFF", "Sights and Scenery": "#4EE1A0",
    "Green Gas Giants": "#5CDB5C", "Deep Space Outpost": "#8A929E",
    "Organic": "#7FD8A4", "Mystery and Xenology": "#B968E8",
    "Historical": "#D9A441", "Tourist Beacons": "#3FC6D6",
    "Memorials": "#9AA5B1", "Legacy": "#6E7B8C", "Community": "#FF8A1E",
    "Notable Stellar Phenomena": "#41D6E8", "Nebulae": "#E86FCB",
    "Inhabited System": "#F2F5FA",
  };
  const GEC_DEFAULT_COLOR = "#3FC6D6";
  const catColor = (c) => GEC_COLORS[c] || GEC_DEFAULT_COLOR;

  // deterministic scatter for systems with no in-cube coordinate (all of them
  // offline — siblings share the boxel's centre, id64 encodes no within-cube
  // position). Mirrors the artifact so placement is stable across refreshes.
  function mulberry32(seed) {
    return function () {
      let t = (seed += 0x6d2b79f5);
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function hashPos(name) {
    let h = 2166136261;
    for (let i = 0; i < name.length; i++) { h ^= name.charCodeAt(i); h = Math.imul(h, 16777619); }
    const r = mulberry32(h >>> 0);
    return [r(), r(), r()];
  }
  const posOf = (s) => s.pos || hashPos(s.name);

  // ---------------------------------------------------------------- 2D view
  // Canvas-2D orbit renderer — NO WebGL, so it works in Brave (whose Shields
  // block WebGL, the same reason the Galaxy Map is Canvas-2D). Reuses the
  // galaxyMap projection: yaw/pitch orbit around the cube centre, painter's
  // depth sort, nearest-point picking. Same public interface as the old
  // Three.js view — makeView(mount,onSelect) -> {setData, applyFilters,
  // setSelected, resize, dispose} — so the tab code below is unchanged.
  function makeView(mount, onSelect) {
    const S = 100;                          // cube lives in [-S/2, S/2]^3
    const cv = document.createElement("canvas");
    cv.style.cssText = "width:100%;height:100%;display:block;cursor:grab";
    mount.appendChild(cv);
    const ctx = cv.getContext("2d");
    let dpr = 1, w = 0, h = 0;
    let yaw = Math.PI / 4, pitch = -0.5, zoom = 1;
    let systems = [], filters = {}, selectedCats = [], showGec = true, selected = null;
    let interacted = false, dirty = true, raf = 0, hover = null;
    const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // 8 cube corners + the 12 edges (corner pairs differing on exactly one axis)
    const corners = [];
    for (const x of [-S / 2, S / 2]) for (const y of [-S / 2, S / 2]) for (const z of [-S / 2, S / 2]) corners.push([x, y, z]);
    const edges = [];
    for (let i = 0; i < corners.length; i++) for (let j = i + 1; j < corners.length; j++) {
      const a = corners[i], b = corners[j];
      if ((a[0] !== b[0]) + (a[1] !== b[1]) + (a[2] !== b[2]) === 1) edges.push([a, b]);
    }

    function resize() {
      const r = mount.getBoundingClientRect();
      dpr = window.devicePixelRatio || 1;
      w = r.width || 600; h = r.height || 360;
      cv.width = w * dpr; cv.height = h * dpr;
      dirty = true;
    }
    const baseScale = () => 0.62 * Math.min(w, h) / S;

    // yaw/pitch orbit about the cube centre — galaxyMap.project with pivot=0.
    // Canvas Y grows DOWNWARD, so world-up (+Y) must SUBTRACT from centre — the
    // equivalent of galaxyMap's flip=-1. Returns [screenX, screenY, depth].
    function project(p) {
      const cy = Math.cos(yaw), sy = Math.sin(yaw);
      const x1 = p[0] * cy + p[2] * sy, z1 = -p[0] * sy + p[2] * cy, y1 = p[1];
      const cp = Math.cos(pitch), sp = Math.sin(pitch);
      const sx = x1, syv = z1 * cp - y1 * sp, depth = z1 * sp + y1 * cp;
      const s = baseScale() * zoom;
      return [w / 2 + sx * s, h / 2 - syv * s, depth];
    }
    const worldOf = (s) => { const P = posOf(s); return [(P[0] - 0.5) * S, (P[1] - 0.5) * S, (P[2] - 0.5) * S]; };

    // Each system contributes a status mark plus one mark per GEC category it
    // holds, so a catalogued system shows its status colour AND its category
    // colour on top — the same layering the old multi-group scene did.
    const STATUS_PX = { notable: 5.5, scanned: 3.2, partial: 3.2, edsm_known: 2.8,
                        unvisited_candidate: 3.6, unknown_community: 2.4, gec_only: 2.8 };
    function marks() {
      const out = [];
      for (const s of systems) {
        const world = worldOf(s);
        const key = (s.finds && s.finds.length) ? "notable" : s.status;
        if (filters[key] !== false) {
          out.push({ s, world, color: (STATUS_META[key] || {}).color || C.ink, r: STATUS_PX[key] || 3, layer: 0 });
        }
        if (showGec && s.gec && s.gec.length) {
          for (const cat of [...new Set(s.gec.map((p) => p.category))]) {
            if (selectedCats.length && !selectedCats.includes(cat)) continue;
            out.push({ s, world, color: catColor(cat), r: 4.5, layer: 1, gec: true });
          }
        }
      }
      return out;
    }

    function draw() {
      if (!ctx) return;
      ctx.save(); ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = C.void_; ctx.fillRect(0, 0, w, h);

      // floor grid on the −Y face (depth cue)
      ctx.strokeStyle = C.line; ctx.globalAlpha = 0.5; ctx.lineWidth = 1; ctx.beginPath();
      const N = 8;
      for (let i = 0; i <= N; i++) {
        const t = -S / 2 + (S * i / N);
        let p1 = project([t, -S / 2, -S / 2]), p2 = project([t, -S / 2, S / 2]);
        ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]);
        p1 = project([-S / 2, -S / 2, t]); p2 = project([S / 2, -S / 2, t]);
        ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]);
      }
      ctx.stroke(); ctx.globalAlpha = 1;

      // cube wireframe
      ctx.strokeStyle = C.amberDim; ctx.globalAlpha = 0.85; ctx.beginPath();
      for (const [a, b] of edges) { const pa = project(a), pb = project(b); ctx.moveTo(pa[0], pa[1]); ctx.lineTo(pb[0], pb[1]); }
      ctx.stroke(); ctx.globalAlpha = 1;

      // corner markers: START (min) cyan, END (max) amber
      for (const [corner, col] of [[[-S / 2, -S / 2, -S / 2], C.cyan], [[S / 2, S / 2, S / 2], C.amber]]) {
        const p = project(corner);
        ctx.beginPath(); ctx.arc(p[0], p[1], 3, 0, 6.283); ctx.fillStyle = col; ctx.fill();
      }

      // points, back-to-front (status under GEC where they overlap)
      const ms = marks().map((m) => { m.p = project(m.world); return m; });
      ms.sort((a, b) => a.p[2] - b.p[2] || a.layer - b.layer);
      for (const m of ms) {
        const x = m.p[0], y = m.p[1];
        if (x < -10 || x > w + 10 || y < -10 || y > h + 10) continue;
        ctx.beginPath(); ctx.arc(x, y, m.r, 0, 6.283);
        ctx.fillStyle = m.color; ctx.globalAlpha = 0.9; ctx.fill();
        if (m.gec) { ctx.globalAlpha = 0.35; ctx.beginPath(); ctx.arc(x, y, m.r + 2.5, 0, 6.283); ctx.strokeStyle = m.color; ctx.lineWidth = 1; ctx.stroke(); }
      }
      ctx.globalAlpha = 1;

      // selection ring
      if (selected) {
        const p = project(worldOf(selected));
        ctx.beginPath(); ctx.arc(p[0], p[1], 8, 0, 6.283); ctx.strokeStyle = C.cyan; ctx.lineWidth = 1.5; ctx.stroke();
      }

      // hover tooltip
      if (hover) {
        const p = project(hover.world);
        const label = hover.s.name + " · " + ((STATUS_META[hover.s.status] || {}).label || hover.s.status);
        ctx.font = "12px ui-sans-serif, system-ui";
        const tw = ctx.measureText(label).width;
        const bx = Math.min(p[0] + 10, w - tw - 16), by = Math.max(p[1] - 26, 4);
        ctx.fillStyle = "rgba(10,14,26,0.92)"; ctx.strokeStyle = C.line; ctx.lineWidth = 1;
        ctx.fillRect(bx, by, tw + 12, 22); ctx.strokeRect(bx, by, tw + 12, 22);
        ctx.fillStyle = C.ink; ctx.fillText(label, bx + 6, by + 15);
      }
      ctx.restore();
      dirty = false;
    }

    function loop() {
      raf = requestAnimationFrame(loop);
      if (mount.offsetParent === null) return;         // tab hidden — idle cheaply
      if (!interacted && !reduce) { yaw += 0.0015; dirty = true; }
      if (dirty) draw();
    }

    // ---- interaction (pointer drag = orbit, wheel/pinch = zoom, tap = select)
    let drag = null, moved = false;
    cv.addEventListener("pointerdown", (e) => {
      interacted = true; drag = { x: e.clientX, y: e.clientY }; moved = false;
      cv.setPointerCapture && cv.setPointerCapture(e.pointerId); cv.style.cursor = "grabbing";
    });
    const onMove = (e) => {
      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
        yaw -= dx * 0.006; pitch = Math.max(-1.5, Math.min(1.5, pitch - dy * 0.006));
        drag.x = e.clientX; drag.y = e.clientY; dirty = true; return;
      }
      const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      if (mx < 0 || my < 0 || mx > w || my > h) { if (hover) { hover = null; dirty = true; } return; }
      const best = pick(mx, my);
      if ((best && (!hover || best.s !== hover.s)) || (!best && hover)) { hover = best; dirty = true; }
    };
    const onUp = (e) => {
      if (drag && !moved) {
        const r = cv.getBoundingClientRect();
        const best = pick(e.clientX - r.left, e.clientY - r.top);
        if (best) onSelect(best.s);
      }
      drag = null; cv.style.cursor = "grab";
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    const onWheel = (e) => { interacted = true; e.preventDefault();
      zoom = Math.max(0.3, Math.min(6, zoom * Math.exp(-e.deltaY * 0.0012))); dirty = true; };
    cv.addEventListener("wheel", onWheel, { passive: false });
    let pinchD = 0;
    cv.addEventListener("touchstart", (e) => {
      interacted = true;
      if (e.touches.length === 2) pinchD = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
    }, { passive: true });
    cv.addEventListener("touchmove", (e) => {
      if (e.touches.length === 2) {
        const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
        if (pinchD) zoom = Math.max(0.3, Math.min(6, zoom * (d / pinchD)));
        pinchD = d; dirty = true; e.preventDefault();
      }
    }, { passive: false });

    function pick(mx, my) {
      let best = null, bd = 144;                        // 12px radius²
      for (const m of marks()) {
        const p = project(m.world);
        const d = (p[0] - mx) ** 2 + (p[1] - my) ** 2;
        if (d < bd) { bd = d; best = { s: m.s, world: m.world }; }
      }
      return best;
    }

    // ---- public interface (unchanged from the Three.js view)
    function setData(sys) { systems = sys || []; dirty = true; }
    function applyFilters(f, cats, sg) { filters = f || {}; selectedCats = cats || []; showGec = sg !== false; dirty = true; }
    function setSelected(sel) { selected = sel; dirty = true; }
    function dispose() {
      cancelAnimationFrame(raf);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      if (mount.contains(cv)) mount.removeChild(cv);
    }

    resize(); loop();
    return { setData, applyFilters, setSelected, resize, dispose };
  }


  // ---------------------------------------------------------------- tab state
  const St = {
    payload: null, boxel: null, view: null, built: false, loading: false, error: null,
    target: { mode: "current" },            // {mode:"current"} | {system} | {id64}
    mass: "d",                              // mass code used when a name resolves via coords
    massNote: "",                           // status line for the "nearest mass cube" jump
    filters: { scanned: true, partial: true, edsm_known: true,
               unvisited_candidate: true, unknown_community: true, gec_only: true, notable: true },
    selectedCats: [], showGec: true, showBio: true, selected: null,
    gridLayer: 0,                           // neighbour-grid Y layer (-1/0/+1)
    sysSort: "serial",                      // in-cube system-list sort key
  };
  const SYS_SORT_COLS = [
    { key: "serial", label: "Serial" },
    { key: "status", label: "Effort" },
    { key: "notable", label: "Notable" },
    { key: "bio", label: "Bio" },
  ];
  // Ranked "which cube next" panel — a separate fetch (/api/boxel-scan) from
  // the survey itself, since it answers "where near ME" not "what's in THIS
  // cube". Phase 4 folds Routes' old Radius-scan mode in here.
  const Near = { data: null, sort: "unvisited", radius: "500", mass: "all", center: "" };
  const NEAR_SORT_COLS = [
    { key: "unvisited", label: "Most unvisited" },
    { key: "distance", label: "Nearest" },
  ];

  const fmtCoord = (a) => (a ? a.map((v) => Number(v).toFixed(0)).join(", ") : "unknown");
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function targetQuery() {
    if (St.target.id64) return "id64=" + encodeURIComponent(St.target.id64);
    if (St.target.system) return "system=" + encodeURIComponent(St.target.system) +
        "&mass=" + encodeURIComponent(St.mass);
    return "system=current";
  }

  // explicit=true (a Survey/search/Here click) permits an EDSM lookup so
  // community-known vs virgin can separate and catalogue names resolve. The
  // passive tab-open / live SSE refresh calls with explicit=false — cache-only.
  async function fetchSurvey(explicit) {
    St.loading = true; St.error = null; renderShell();
    try {
      const q = "/api/boxel-survey?" + targetQuery() + "&limit=128" + (explicit ? "&fetch=1" : "");
      const j = await api(q);
      St.payload = j;
      St.boxel = (j.boxels && j.boxels[0]) || null;
      St.selected = null;
    } catch (e) {
      St.error = String(e.message || e);
      St.payload = null; St.boxel = null;
    } finally {
      St.loading = false;
      renderShell();
      mountView();
    }
  }

  function panel() { return document.getElementById("tab-boxel3d"); }

  // Build the static shell once; dynamic regions are re-filled by renderShell.
  function buildShell() {
    const p = panel();
    if (!p) return;
    const massOpts = [..."abcdefgh"].map((c, i) =>
      `<option value="${c}"${c === St.mass ? " selected" : ""}>${c.toUpperCase()} · ${10 * (1 << i)} ly</option>`).join("");
    p.innerHTML = `
      <div class="b3d-controls">
        <span class="b3d-lead">BOXEL SURVEY</span>
        <input id="b3d-input" placeholder="system name or id64 · blank = current" />
        <select id="b3d-mass" title="Cube size for a name that resolves by coordinates">${massOpts}</select>
        <button id="b3d-survey" type="button" title="Survey (checks EDSM)">Survey</button>
        <button id="b3d-here" type="button" title="Follow my current in-game system">⦿ Here</button>
        <button id="b3d-edsm" type="button" title="Re-check this boxel against EDSM">↻ EDSM</button>
        <label class="b3d-follow"><input type="checkbox" id="b3d-follow" checked /> follow current</label>
      </div>
      <div id="b3d-header" class="b3d-header"></div>
      <div id="b3d-massref" class="b3d-massref"></div>
      <div id="b3d-status" class="b3d-chips"></div>
      <div id="b3d-gec" class="b3d-gec"></div>
      <div class="b3d-canvas-wrap">
        <div id="b3d-canvas"></div>
        <div id="b3d-corner-start" class="b3d-corner b3d-corner-start"></div>
        <div id="b3d-corner-end" class="b3d-corner b3d-corner-end"></div>
        <div class="b3d-corner b3d-hint">drag · wheel/pinch · tap point</div>
      </div>
      <div id="b3d-selected"></div>
      <div id="b3d-bio" class="b3d-bio"></div>

      <div class="b3d-section-head">Systems in this cube</div>
      <div id="b3d-sys-sort-head" class="sort-head"></div>
      <div id="b3d-syslist" class="scroll-area"></div>

      <div class="b3d-section-head">Locator &amp; neighbouring cubes</div>
      <div id="b3d-map" class="boxel-map">
        <div class="bx-pane">
          <div class="bx-pane-head">Locator</div>
          <canvas id="b3d-locator" width="560" height="560"></canvas>
          <div id="b3d-locator-cap" class="bx-cap"></div>
        </div>
        <div class="bx-pane bx-grid-pane">
          <div class="bx-pane-head">Neighbouring cubes
            <span class="bx-layers" id="b3d-layers"></span>
          </div>
          <div id="b3d-grid" class="bx-grid"></div>
          <div id="b3d-grid-cap" class="bx-cap"></div>
        </div>
      </div>

      <div class="b3d-section-head">Nearby boxels — which cube next?</div>
      <p class="muted">Ranks every boxel around a point by how many systems it provably contains that you've never visited. Mass code is a star-class filter — the cube is sized to its primary's rarity, so <code>h</code> cubes are where the black holes are and <code>a</code> cubes are brown dwarfs. Only cubes with at least one record can be scored; a cube with nothing on record is absent here, which is <em>not</em> the same as empty.</p>
      <div class="b3d-controls">
        <label>Centre <input id="b3d-near-center" placeholder="current system" autocomplete="off" spellcheck="false" /></label>
        <label>Radius
          <select id="b3d-near-radius">
            <option value="100">100 ly</option>
            <option value="250">250 ly</option>
            <option value="500" selected>500 ly</option>
            <option value="1000">1,000 ly</option>
            <option value="5000">5,000 ly</option>
            <option value="20000">everywhere</option>
          </select>
        </label>
        <label>Mass code <select id="b3d-near-mass"></select></label>
        <button id="b3d-near-go" type="button">Scan</button>
      </div>
      <div id="b3d-near-tiles" class="route-tiles"></div>
      <div id="b3d-near-sort-head" class="sort-head"></div>
      <div id="b3d-near-list" class="route-strip scroll-area"></div>`;
    const doSurvey = () => {
      const v = p.querySelector("#b3d-input").value.trim();
      St.mass = p.querySelector("#b3d-mass").value;
      p.querySelector("#b3d-follow").checked = false;
      if (!v) { St.target = { mode: "current" }; }
      else if (/^\d{5,}$/.test(v)) { St.target = { id64: v }; }
      else { St.target = { system: v }; }
      fetchSurvey(true);                    // explicit -> EDSM allowed
    };
    p.querySelector("#b3d-survey").addEventListener("click", doSurvey);
    p.querySelector("#b3d-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") doSurvey();
    });
    p.querySelector("#b3d-mass").addEventListener("change", (e) => {
      St.mass = e.target.value;
      if (St.target.system) fetchSurvey(true);   // re-resolve the cube at the new size
    });
    p.querySelector("#b3d-here").addEventListener("click", () => {
      p.querySelector("#b3d-follow").checked = true;
      p.querySelector("#b3d-input").value = "";
      St.target = { mode: "current" };
      fetchSurvey(true);
    });
    p.querySelector("#b3d-edsm").addEventListener("click", () => fetchSurvey(true));

    p.querySelector("#b3d-layers").addEventListener("click", (e) => {
      const btn = e.target.closest("button[data-dy]");
      if (!btn) return;
      St.gridLayer = Number(btn.dataset.dy);
      if (St.payload) renderNeighborGrid();
    });
    p.querySelector("#b3d-near-go").addEventListener("click", () => loadNearby());
    p.querySelector("#b3d-near-center").addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadNearby();
    });
    ["#b3d-near-radius", "#b3d-near-mass"].forEach((id) =>
      p.querySelector(id).addEventListener("change", () => { if (Near.data) loadNearby(); }));
    St.built = true;
  }

  function follows() {
    const f = panel()?.querySelector("#b3d-follow");
    return f ? f.checked : true;
  }

  function renderShell() {
    const p = panel();
    if (!p || !St.built) return;

    const hdr = p.querySelector("#b3d-header");
    if (St.loading && !St.boxel) { hdr.innerHTML = `<div class="b3d-note">Surveying…</div>`; }
    else if (St.error) { hdr.innerHTML = `<div class="b3d-note b3d-err">${esc(St.error)}</div>`; }
    else if (St.boxel) {
      const b = St.boxel;
      const origin = b.origin, end = origin ? origin.map((v) => v + b.edge) : null;
      const checked = St.payload.edsmChecked;
      hdr.innerHTML = `
        <div class="b3d-eyebrow">${esc(St.payload.center || "")}${b.probed ? ' · <span class="b3d-recon">RECON (never visited)</span>' : ""}
          · <span style="color:${checked ? "#7FD8A4" : C.inkDim}">${checked ? "EDSM checked" : "cache-only · Survey to check EDSM"}</span></div>
        <div class="b3d-title">${esc(b.name)}·xx</div>
        ${St.payload.resolvedNote ? `<div class="b3d-note" style="color:${C.cyan}">${esc(St.payload.resolvedNote)}</div>` : ""}
        <div class="b3d-meta">
          EDGE ${b.edge} LY · MASS ${String(b.massCode || "?").toUpperCase()} · MIN ${b.totalSysMin} SYSTEMS<br/>
          <span style="color:${C.cyan}">START</span> [${fmtCoord(origin)}] →
          <span style="color:${C.amber}">END</span> [${fmtCoord(end)}] LY<br/>
          <span style="color:${C.amber}">YOU ${b.visited}</span> (${b.fullScan} full) ·
          <span style="color:${C.cyan}">KNOWN·NOT YOU ${b.edsmKnown ?? 0}</span> ·
          <span style="color:${C.virgin}">VIRGIN ${b.unvisited ?? 0}</span> ·
          <span style="color:${C.slate}">UNCHECKED ${b.unknownCommunity ?? 0}</span> ·
          <span style="color:#F2C14E">${b.notables} NOTABLE</span> ·
          <span style="color:#7FD8A4">${b.gecTotal ?? 0} GEC POI</span>
        </div>`;
    } else { hdr.innerHTML = ""; }

    renderMassRef();

    // status chips
    const sc = p.querySelector("#b3d-status");
    sc.innerHTML = "";
    for (const key of [...STATUS_ORDER, "notable"]) {
      const m = STATUS_META[key];
      const on = St.filters[key] !== false;
      const btn = document.createElement("button");
      btn.className = "b3d-chip" + (on ? " on" : "");
      btn.style.borderColor = on ? m.color : C.line;
      btn.innerHTML = `<span class="b3d-dot" style="background:${on ? m.color : C.line}"></span>${m.label}`;
      btn.addEventListener("click", () => { St.filters[key] = !on; applyToView(); renderShell(); });
      sc.appendChild(btn);
    }

    // GEC facet
    const gc = p.querySelector("#b3d-gec");
    const cats = (St.payload && St.payload.gecCategories) || [];
    const byCat = (St.boxel && St.boxel.gecByCategory) || {};
    gc.innerHTML = "";
    const bar = document.createElement("div"); bar.className = "b3d-gec-bar";
    const toggle = document.createElement("button");
    toggle.className = "b3d-chip" + (St.showGec ? " on" : "");
    toggle.style.borderColor = St.showGec ? "#7FD8A4" : C.line;
    toggle.textContent = (St.showGec ? "◾ " : "◽ ") + "GEC POI LAYER";
    toggle.addEventListener("click", () => { St.showGec = !St.showGec; applyToView(); renderShell(); });
    bar.appendChild(toggle);
    if (St.selectedCats.length) {
      const clr = document.createElement("button");
      clr.className = "b3d-chip"; clr.textContent = `CLEAR CATEGORIES (${St.selectedCats.length})`;
      clr.addEventListener("click", () => { St.selectedCats = []; applyToView(); renderShell(); });
      bar.appendChild(clr);
    }
    gc.appendChild(bar);
    const chips = document.createElement("div"); chips.className = "b3d-gec-chips";
    for (const cat of cats) {
      const col = catColor(cat), on = St.selectedCats.includes(cat), n = byCat[cat] || 0;
      const btn = document.createElement("button");
      btn.className = "b3d-chip b3d-gec-chip" + (on ? " on" : "");
      btn.style.borderColor = on ? col : C.line;
      btn.style.opacity = n ? "1" : "0.5";
      btn.innerHTML = `<span class="b3d-dot" style="background:${col}"></span>${esc(cat)}${n ? " (" + n + ")" : ""}`;
      btn.addEventListener("click", () => {
        St.selectedCats = on ? St.selectedCats.filter((c) => c !== cat) : [...St.selectedCats, cat];
        applyToView(); renderShell();
      });
      chips.appendChild(btn);
    }
    gc.appendChild(chips);

    // corners overlay
    if (St.boxel) {
      const o = St.boxel.origin, e = o ? o.map((v) => v + St.boxel.edge) : null;
      p.querySelector("#b3d-corner-start").textContent = "◆ START [" + fmtCoord(o) + "]";
      p.querySelector("#b3d-corner-end").textContent = "END [" + fmtCoord(e) + "] ◆";
    }

    renderSelected();
    renderBio();
    renderSysList();
    drawLocator();
    renderNeighborGrid();
  }

  const STATUS_NOTE = {
    unvisited_candidate: "No record in your journals OR EDSM. It provably exists (Elite numbers this boxel 0…N contiguously) and no commander has logged it — first-discovery territory.",
    unknown_community: "Provably exists and you have never been — but EDSM wasn't checked, so whether the community has it is unknown. Hit Survey / ↻ EDSM to find out.",
    edsm_known: "The community has recorded this (EDSM or the local catalogue). You haven't been yet.",
  };

  function renderSelected() {
    const host = panel().querySelector("#b3d-selected");
    const s = St.selected;
    if (!s) { host.innerHTML = ""; return; }
    const accent = s.gec?.length ? catColor(s.gec[0].category)
      : s.finds?.length ? "#F2C14E" : (STATUS_META[s.status]?.color || C.amber);
    const placed = s.pos ? "real EDSM coords" : "scatter-placed (no in-cube coords)";
    let html = `<div class="b3d-sel" style="border-left-color:${accent}">
      <div class="b3d-sel-top">
        <span class="b3d-sel-name system" data-system="${esc(s.name)}">${esc(s.name)}</span>
        <button id="b3d-sel-close" type="button">✕</button>
      </div>
      <div class="b3d-sel-status">STATUS: <span style="color:${STATUS_META[s.status]?.color || C.ink}">${esc((STATUS_META[s.status]?.label || s.status))}</span>
        <span style="color:${C.inkDim}"> · SERIAL ${s.serial ?? "—"} · ${placed}</span></div>`;
    if (STATUS_NOTE[s.status]) {
      const col = s.status === "unvisited_candidate" ? C.virgin : C.inkDim;
      html += `<div class="b3d-sel-note" style="color:${col}">${STATUS_NOTE[s.status]}</div>`;
    }
    if (s.gec?.length) {
      html += s.gec.map((pp) => `<div class="b3d-sel-row">
        <span class="b3d-dot" style="background:${catColor(pp.category)}"></span>
        <b>${esc(pp.name)}</b> <span class="b3d-mono">[${esc(pp.category)}]</span>
        ${pp.url ? `<a href="${esc(pp.url)}" target="_blank" rel="noopener noreferrer" class="b3d-link">view on GEC ↗</a>` : ""}
      </div>`).join("");
    }
    if (s.finds?.length) {
      html += s.finds.map((f) => `<div class="b3d-sel-row"><span class="b3d-mono" style="color:${C.cyan}">◇ ${esc(f.cat)}</span> <span style="color:${C.inkDim}">${esc(f.detail)}</span></div>`).join("");
    }
    if (s.bio?.length) {
      html += s.bio.map((b) => `<div class="b3d-sel-bio"><span style="color:#7FD8A4">✦</span> ${esc(b.species)}${b.count ? " ×" + b.count : ""}</div>`).join("");
    }
    html += `</div>`;
    host.innerHTML = html;
    host.querySelector("#b3d-sel-close").addEventListener("click", () => {
      St.selected = null; St.view?.setSelected(null); renderSelected(); renderSysList();
    });
    // Reuse the app's system-name convention: appends a ⧉ copy button and
    // wires click -> System Info modal, exactly like every other tab.
    if (typeof wireSystemClicks === "function") wireSystemClicks();
  }

  // The a-h mass-code cube-size reference for what's around this boxel — sizes
  // plus how many such cubes near here you have a record of / haven't visited.
  function renderMassRef() {
    const host = panel().querySelector("#b3d-massref");
    if (!host) return;
    const ref = (St.payload && St.payload.massReference) || [];
    if (!ref.length) { host.innerHTML = ""; return; }
    const here = St.boxel && St.boxel.massCode;
    const r = St.payload.nearbyRadius || 1000;
    host.innerHTML =
      `<div class="b3d-massref-head">NEARBY BOXEL SIZES · within ${r} ly · a–h by primary mass · <span style="color:${C.cyan}">click a mass to jump to its nearest cube</span></div>` +
      `<div class="b3d-massref-row">` + ref.map((m) => `
        <button class="b3d-mass-cell${m.code === here ? " here" : ""}" data-mass="${m.code}" ${m.cubes ? "" : "disabled"}
          title="Survey the nearest ${m.code.toUpperCase()} (${m.size} ly · ${esc(m.note)}) cube to you${m.cubes ? " · " + m.cubes + " recorded, " + m.unvisited + " unvisited nearby" : " · none on record nearby"}">
          <span class="b3d-mass-code">${m.code.toUpperCase()}</span>
          <span class="b3d-mass-size">${m.size} ly</span>
          <span class="b3d-mass-note">${esc(m.note)}</span>
          <span class="b3d-mass-near">${m.cubes ? m.cubes + " cubes · " + m.unvisited + " unvis" : "—"}</span>
        </button>`).join("") + `</div>` +
      `<div id="b3d-massref-note" class="b3d-note">${esc(St.massNote || "")}</div>`;
    host.querySelectorAll(".b3d-mass-cell[data-mass]").forEach((btn) =>
      btn.addEventListener("click", () => surveyNearestMass(btn.dataset.mass)));
  }
  function setMassNote(txt) {
    St.massNote = txt;
    const n = panel() && panel().querySelector("#b3d-massref-note");
    if (n) n.textContent = txt;
  }

  // Find the nearest recorded cube of mass `code` to your CURRENT in-game system
  // and survey it — the "jump to a B-mass boxel and go discover" loop. Reuses
  // /api/boxel-scan (mass filter + distance sort), preferring a cube that still
  // has unvisited systems to find.
  async function surveyNearestMass(code) {
    setMassNote(`finding nearest ${code.toUpperCase()}-mass cube to you…`);
    try {
      const j = await api(`/api/boxel-scan?center=current&mass=${encodeURIComponent(code)}&sort=distance&radius=2000&limit=16`);
      const cubes = j.cubes || [];
      if (!cubes.length) {
        setMassNote(`No recorded ${code.toUpperCase()}-mass cube within 2000 ly of you.`);
        return;
      }
      const pick = cubes.find((c) => (c.unvisited || 0) > 0) || cubes[0];
      setMassNote(`Nearest ${code.toUpperCase()}: ${pick.label} · ${pick.dist} LY${(pick.unvisited || 0) ? ` · ${pick.unvisited} unvisited` : ""} — surveying (checking EDSM)…`);
      St.mass = code;
      St.target = { id64: String(pick.id64) };
      const follow = panel().querySelector("#b3d-follow");
      if (follow) follow.checked = false;
      const input = panel().querySelector("#b3d-input");
      if (input) input.value = pick.label;
      await fetchSurvey(true);
      setMassNote(`Nearest ${code.toUpperCase()}-mass cube: ${pick.label} · ${pick.dist} LY from you.`);
    } catch (e) {
      setMassNote(`Couldn't reach the boxel scanner: ${e.message || e}`);
    }
  }

  function renderBio() {
    const host = panel().querySelector("#b3d-bio");
    const entries = Object.entries((St.boxel && St.boxel.bioDistribution) || {});
    const max = entries.length ? Math.max(...entries.map(([, v]) => v)) : 1;
    let html = `<div class="b3d-bio-head" id="b3d-bio-head">BIO DISTRIBUTION · ${entries.length} TAXA ${St.showBio ? "▾" : "▸"}</div>`;
    if (St.showBio) {
      if (entries.length) {
        html += `<div class="b3d-bio-list">` + entries.slice(0, 14).map(([sp, n]) => `
          <div class="b3d-bio-row">
            <div class="b3d-bio-name">${esc(sp)}</div>
            <div class="b3d-bio-track"><div class="b3d-bio-fill" style="width:${(n / max) * 100}%"></div></div>
            <div class="b3d-bio-n">${n}</div>
          </div>`).join("") +
          (entries.length > 14 ? `<div class="b3d-note">+${entries.length - 14} more taxa</div>` : "") + `</div>`;
      } else {
        html += `<div class="b3d-note">No biological signals logged in this boxel yet.</div>`;
      }
    }
    host.innerHTML = html;
    host.querySelector("#b3d-bio-head").addEventListener("click", () => { St.showBio = !St.showBio; renderBio(); });
  }

  // A boxel-survey system's `status` collapses honked/partial-FSS into one
  // "partial" bucket (the offline roster can't tell them apart for a sibling
  // you haven't scanned), so the effort-pip ladder is coarser here than
  // Sweep's — still honest, just at the resolution this payload actually has.
  function surveySystemChipModel(s) {
    const st = s.status;
    return {
      visited: st === "scanned" || st === "partial",
      honked: st === "scanned" || st === "partial",
      fssState: st === "scanned" ? "full" : st === "partial" ? "partial" : null,
      community: (st === "edsm_known" || st === "gec_only") ? "known"
        : st === "unvisited_candidate" ? "uncharted" : null,
    };
  }

  // The in-cube system list — same row shape as Spiral Sweep (renderSystemRow,
  // from app.js), filtered by the same status chips that drive the 3D view so
  // toggling one hides/shows both together.
  function renderSysList() {
    const host = panel().querySelector("#b3d-syslist");
    const head = panel().querySelector("#b3d-sys-sort-head");
    if (!host || !head) return;
    const all = (St.boxel && St.boxel.systems) || [];
    const shown = all.filter((s) => {
      const key = (s.finds && s.finds.length) ? "notable" : s.status;
      return St.filters[key] !== false;
    });
    const SYS_SORT_FNS = {
      serial: (a, b) => (a.serial ?? 0) - (b.serial ?? 0),
      status: (a, b) => STATUS_ORDER.indexOf(b.status) - STATUS_ORDER.indexOf(a.status),
      notable: (a, b) => (b.finds || []).length - (a.finds || []).length,
      bio: (a, b) => (b.bio || []).length - (a.bio || []).length,
    };
    shown.sort(SYS_SORT_FNS[St.sysSort] || SYS_SORT_FNS.serial);

    head.innerHTML = sortHeaderHtml(SYS_SORT_COLS, St.sysSort);
    wireSortHeader("#b3d-sys-sort-head", (key) => { St.sysSort = key; renderSysList(); });

    if (!shown.length) {
      host.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">No systems match the enabled status filters above.</p>`;
      return;
    }
    host.innerHTML = shown.map((s) => {
      const m = surveySystemChipModel(s);
      const extra = [];
      if (s.gec && s.gec.length) extra.push(...s.gec.map((g) => sc("poi", g.category)));
      if (s.finds && s.finds.length) extra.push(sc("notable", `✦ ${s.finds.length} notable`));
      if (s.bio && s.bio.length) extra.push(sc("gap", `bio ×${s.bio.length}`));
      return renderSystemRow({
        name: s.name, lead: s.serial, model: m,
        sub: (STATUS_META[s.status] || {}).label || s.status,
        chipsHtml: extra.join(" "),
        isCurrent: St.selected && St.selected.serial === s.serial,
        extraClass: s.status === "unvisited_candidate" ? "claim" : "",
      });
    }).join("");
    // Clicking anywhere on a row selects it in the 3D view too; the system
    // name's own click (stopPropagation'd by wireSystemClicks) still opens the
    // System Info modal instead.
    host.querySelectorAll(".sweep-row").forEach((row, i) => {
      row.addEventListener("click", () => {
        const s = shown[i];
        St.selected = s; St.view && St.view.setSelected(s); renderSelected(); renderSysList();
      });
    });
    if (typeof wireSystemClicks === "function") wireSystemClicks();
  }

  // Survey an arbitrary cube by raw id64 — the "jump to this cube" action
  // shared by the neighbour grid and the nearby-boxels panel below.
  async function surveyId64(id64v, label) {
    const follow = panel().querySelector("#b3d-follow");
    if (follow) follow.checked = false;
    St.target = { id64: String(id64v) };
    const input = panel().querySelector("#b3d-input");
    if (input && label) input.value = label;
    await fetchSurvey(true);
  }

  // Ported from the old Routes/Boxel mode's minimap, along with drawLocator
  // below — that mode's own copies were removed with it, so these live here
  // now as the locator's only caller.
  const SAG_A_XZ = [25.2, 25899.0];
  const GALAXY_R = 50000;
  // Markers can land on top of each other, so every label gets a dark outline.
  function locLabel(ctx, text, x, y, color, align) {
    ctx.textAlign = align || "left";
    ctx.lineWidth = 3;
    ctx.strokeStyle = "rgba(6,9,18,0.9)";
    ctx.strokeText(text, x, y);
    ctx.fillStyle = color;
    ctx.fillText(text, x, y);
    ctx.textAlign = "left";
  }

  // Top-down (X/Z) locator — where this cube sits relative to Sol, Sag A*, and
  // you. Ported from the old Routes/Boxel mode's minimap (same math), reading
  // St.boxel.origin/edge and St.payload.you instead of /api/boxel's field names.
  function drawLocator() {
    const cv = panel() && panel().querySelector("#b3d-locator");
    const b = St.boxel;
    if (!cv || !b || !b.origin) { if (cv) cv.getContext("2d").clearRect(0, 0, cv.width, cv.height); return; }
    const ctx = cv.getContext("2d");
    const W = cv.width, H = cv.height;
    ctx.clearRect(0, 0, W, H);
    const coords = { x: b.origin[0], z: b.origin[2] };
    const you = St.payload.you;

    const marks = [[0, 0, "Sol"], [coords.x, coords.z, "boxel"]];
    if (you) marks.push([you.x, you.z, "you"]);
    const xs = marks.map((m) => m[0]), zs = marks.map((m) => m[1]);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
    const cz = (Math.min(...zs) + Math.max(...zs)) / 2;
    const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...zs) - Math.min(...zs), 300) * 1.5;
    const s = W / span;
    const px = (x) => W / 2 + (x - cx) * s;
    const py = (z) => H / 2 - (z - cz) * s;

    const dist = Math.hypot(coords.x, coords.z);
    ctx.font = "11px ui-monospace, Menlo, monospace";
    for (const r of [100, 250, 500, 1000, 2500, 5000, 10000, 25000]) {
      if (r * s < 22 || r * s > W * 0.95) continue;
      ctx.beginPath();
      ctx.arc(px(0), py(0), r * s, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(77,208,225,0.13)"; ctx.lineWidth = 1; ctx.stroke();
      locLabel(ctx, `${r.toLocaleString()} ly`, px(0) + 4, py(0) - r * s - 3, "rgba(122,138,175,0.75)");
    }

    ctx.beginPath();
    ctx.moveTo(px(0), py(0)); ctx.lineTo(px(coords.x), py(coords.z));
    ctx.strokeStyle = "rgba(255,140,26,0.45)"; ctx.setLineDash([4, 4]); ctx.lineWidth = 1; ctx.stroke();
    ctx.setLineDash([]);

    const ang = Math.atan2(-(SAG_A_XZ[1] - coords.z), SAG_A_XZ[0] - coords.x);
    const kx = 34, ky = 34;
    ctx.save();
    ctx.translate(kx, ky); ctx.rotate(ang);
    ctx.beginPath(); ctx.moveTo(-13, 0); ctx.lineTo(9, 0);
    ctx.strokeStyle = "rgba(255,140,26,0.6)"; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(15, 0); ctx.lineTo(7, -4); ctx.lineTo(7, 4); ctx.closePath();
    ctx.fillStyle = "rgba(255,140,26,0.85)"; ctx.fill();
    ctx.restore();
    ctx.font = "10px ui-monospace, Menlo, monospace";
    locLabel(ctx, "Sag A*", kx, ky + 26, "rgba(255,140,26,0.85)", "center");

    ctx.beginPath(); ctx.arc(px(0), py(0), 3.5, 0, Math.PI * 2); ctx.fillStyle = "#4dd0e1"; ctx.fill();
    ctx.font = "11px ui-monospace, Menlo, monospace";
    locLabel(ctx, "Sol", px(0) + 6, py(0) + 4, "#4dd0e1");

    if (you && !you.same_boxel) {
      const yx = px(you.x), yz = py(you.z);
      ctx.beginPath(); ctx.arc(yx, yz, 3, 0, Math.PI * 2); ctx.fillStyle = "rgba(107,209,107,0.95)"; ctx.fill();
      const above = yz < py(coords.z);
      locLabel(ctx, "you", yx + 6, yz + (above ? -6 : 14), "rgba(107,209,107,0.95)");
    }

    const bx = px(coords.x), bz = py(coords.z);
    const cubePx = Math.max(b.edge * s, 7);
    ctx.strokeStyle = "#ff8c1a"; ctx.lineWidth = 1.6;
    ctx.strokeRect(bx - cubePx / 2, bz - cubePx / 2, cubePx, cubePx);
    ctx.fillStyle = "rgba(255,140,26,0.22)";
    ctx.fillRect(bx - cubePx / 2, bz - cubePx / 2, cubePx, cubePx);

    const iR = 46, iX = W - iR - 12, iY = H - iR - 12;
    ctx.beginPath(); ctx.arc(iX, iY, iR + 4, 0, Math.PI * 2); ctx.fillStyle = "#060912"; ctx.fill();
    ctx.beginPath(); ctx.arc(iX, iY, iR, 0, Math.PI * 2); ctx.fillStyle = "rgba(77,208,225,0.07)"; ctx.fill();
    ctx.strokeStyle = "rgba(77,208,225,0.3)"; ctx.lineWidth = 1; ctx.stroke();
    const gs = iR / GALAXY_R;
    const gx = (x) => iX + (x - SAG_A_XZ[0]) * gs;
    const gy = (z) => iY - (z - SAG_A_XZ[1]) * gs;
    ctx.beginPath(); ctx.arc(gx(SAG_A_XZ[0]), gy(SAG_A_XZ[1]), 2, 0, Math.PI * 2); ctx.fillStyle = "rgba(255,255,255,0.7)"; ctx.fill();
    ctx.beginPath(); ctx.arc(gx(coords.x), gy(coords.z), 2.6, 0, Math.PI * 2); ctx.fillStyle = "#ff8c1a"; ctx.fill();
    ctx.font = "9px ui-monospace, Menlo, monospace";
    locLabel(ctx, "galaxy", iX - iR, iY - iR - 3, "rgba(122,138,175,0.8)");

    const cap = panel().querySelector("#b3d-locator-cap");
    if (cap) cap.innerHTML =
      `<strong>${Math.round(dist).toLocaleString()} ly</strong> from Sol · ` +
      `<strong>${Math.round(Math.hypot(coords.x - SAG_A_XZ[0], coords.z - SAG_A_XZ[1])).toLocaleString()} ly</strong> from Sag A* · ` +
      `x ${coords.x} y ${b.origin[1]} z ${coords.z}` +
      `<br><span style="opacity:0.75">Top-down (X/Z), core up. The square is the cube at true scale — ` +
      `the id64 fixes the cube, not where each star sits inside it.</span>`;
  }

  // The 3x3 slice of cubes around this one, at the chosen Y layer — same mass
  // code only, so neighbours are the next cubes of the same size over.
  function renderNeighborGrid() {
    const p = panel();
    const n = St.payload && St.payload.neighborhood;
    const grid = p && p.querySelector("#b3d-grid");
    if (!grid) return;
    if (!n) { grid.innerHTML = ""; return; }
    const layer = St.gridLayer || 0;
    p.querySelector("#b3d-layers").innerHTML = [1, 0, -1]
      .map((dy) => `<button type="button" data-dy="${dy}" class="${dy === layer ? "on" : ""}" ` +
        `title="${dy === 0 ? "This cube's layer" : `${Math.abs(dy)} cube ${dy > 0 ? "above" : "below"} (galactic Y)`}">` +
        `${dy > 0 ? "+Y" : dy < 0 ? "−Y" : "·"}</button>`).join("");

    const cells = n.cells.filter((c) => c.d[1] === layer);
    const at = (dx, dz) => cells.find((c) => c.d[0] === dx && c.d[2] === dz);
    const html = [];
    for (let dz = 1; dz >= -1; dz--) {
      for (let dx = -1; dx <= 1; dx++) {
        const c = at(dx, dz);
        if (!c) { html.push(`<div class="bx-cell unrecorded" style="cursor:default"><span class="bx-sub">off-grid</span></div>`); continue; }
        const cls = ["bx-cell", c.unvisited > 0 ? "has-unvisited" : "", !c.recorded ? "unrecorded" : "", c.is_here ? "is-here" : ""]
          .filter(Boolean).join(" ");
        const body = c.recorded
          ? `<div><span class="bx-n">${c.unvisited}</span><div class="bx-sub">unvisited of ${c.proven} proven${c.visited ? ` · ${c.visited} yours` : ""}</div></div>`
          : `<div><span class="bx-n">—</span><div class="bx-sub">no record — unscored</div></div>`;
        html.push(
          `<button class="${cls}" data-id64="${c.id64}" data-label="${esc(c.label || "")}" title="${
            (c.recorded
              ? `${c.label}: highest sequence number on record is ${c.proven - 1}, so ${c.proven} systems exist. You have never visited ${c.unvisited} of them.`
              : `${c.label}: nobody has recorded anything in this cube, so there's nothing to infer a roster from. Not proof it's empty.`) +
            (c.ha_likely ? " Name is a hand-authored-region guess — unverified." : "")
          }">` +
          (c.is_here ? `<span class="bx-here-tag">HERE</span>` : "") +
          `<span class="bx-stem">${esc(c.label || "?")}${c.ha_likely ? " ?" : ""}</span>${body}</button>`);
      }
    }
    grid.innerHTML = html.join("");
    grid.querySelectorAll(".bx-cell[data-id64]").forEach((el) =>
      el.addEventListener("click", () => surveyId64(el.dataset.id64, el.dataset.label)));

    const scored = n.cells.filter((c) => c.recorded).length;
    const unvisitedTotal = n.cells.reduce((a, c) => a + c.unvisited, 0);
    const cap = p.querySelector("#b3d-grid-cap");
    const mc = (St.boxel && St.boxel.massCode) || "?";
    if (cap) cap.innerHTML =
      `<strong>${unvisitedTotal}</strong> unvisited across the ${scored} scored cube${scored === 1 ? "" : "s"} of ${n.cells.length}. ` +
      `Click any cube to survey it.<br><span style="opacity:0.75">Dashed = nothing on record, so no roster can be inferred — ` +
      `that is <em>not</em> the same as empty. Same mass code only: neighbours of a <code>${mc}</code> cube are the next ` +
      `<code>${mc}</code> cubes over.</span>`;
  }

  // ---------------------------------------------------------- nearby boxels
  // "Which cube next?" — ranks boxels around a point by unvisited count.
  // Separate fetch from the survey (a different question: near a POINT, not
  // in THIS cube), folding in what used to be Routes' Radius-scan mode.
  function fillNearMass(s) {
    const sel = panel().querySelector("#b3d-near-mass");
    if (!sel || sel.dataset.filled) return;
    const prof = (s && s.mass_profile) || {};
    const notes = (s && s.mass_notes) || {};
    const opts = ['<option value="all">All mass codes</option>'];
    "abcdefgh".split("").forEach((mc, i) => {
      const p = prof[mc];
      const mix = p && p.top && p.top.length
        ? ` · your ${p.n}: ${p.top.slice(0, 2).map((t) => `${t.type} ${t.pct}%`).join(", ")}` : "";
      opts.push(`<option value="${mc}">${mc} — ${10 * (1 << i)} ly · ${notes[mc] || ""}${mix}</option>`);
    });
    sel.innerHTML = opts.join("");
    sel.dataset.filled = "1";
  }

  async function loadNearby() {
    const p = panel();
    const raw = p.querySelector("#b3d-near-center").value.trim();
    Near.center = raw;
    Near.radius = p.querySelector("#b3d-near-radius").value;
    Near.mass = p.querySelector("#b3d-near-mass").value;
    const q = new URLSearchParams({
      center: raw || "current", radius: Near.radius, mass: Near.mass, sort: Near.sort,
    });
    p.querySelector("#b3d-near-tiles").innerHTML = "";
    p.querySelector("#b3d-near-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Scanning cubes…</p>`;
    try {
      const r = await fetch(`/api/boxel-scan?${q}`);
      const body = await r.json();
      if (!r.ok) throw new Error(body.error || `error ${r.status}`);
      Near.data = body;
    } catch (e) {
      Near.data = null;
      p.querySelector("#b3d-near-list").innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">${esc(e.message)}</p>`;
      return;
    }
    renderNearby();
  }

  function renderNearby() {
    const p = panel();
    const s = Near.data;
    const list = p.querySelector("#b3d-near-list");
    if (!s) {
      p.querySelector("#b3d-near-tiles").innerHTML = "";
      list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">Pick a centre, radius and mass code, then <strong>Scan</strong> — every scoreable cube in range, ranked by how many proven systems you've never visited.</p>`;
      return;
    }
    fillNearMass(s);
    p.querySelector("#b3d-near-sort-head").innerHTML = sortHeaderHtml(NEAR_SORT_COLS, Near.sort);
    wireSortHeader("#b3d-near-sort-head", (key) => { Near.sort = key; loadNearby(); });
    const cubes = s.cubes || [];
    const best = cubes[0];
    routeTiles([
      { k: s.total_cubes, u: "cubes", cap: `scoreable within ${fmtLy(s.radius)} ly` },
      { k: fmtLy(s.total_unvisited), u: "unvisited", cap: "proven to exist · you've not been", hot: s.total_unvisited > 0 },
      { k: best ? fmtLy(best.unvisited) : 0, u: "best cube", cap: best ? `${best.label} · ${fmtLy(best.dist)} ly` : "—" },
      { k: s.mass === "all" ? "a–h" : s.mass, u: "mass code", cap: s.mass === "all" ? "every star class" : (s.mass_notes && s.mass_notes[s.mass]) || "" },
    ], "#b3d-near-tiles");
    if (!cubes.length) {
      list.innerHTML = `<p class="muted" style="padding:0.6rem 0.8rem">No scoreable cubes in range for this mass code.</p>`;
      return;
    }
    list.innerHTML = cubes.map((c) => navRow({
      idx: c.mass_code,
      name: c.label,
      sub: `${Math.round(c.boxel_size)} ly cube · ${c.proven} proven · ${c.visited} yours`,
      chips: sc("uncharted", `${fmtLy(c.unvisited)} unvisited`, "Proven to exist by contiguous numbering, and you've never been there.") +
        (c.ha_likely ? sc("warn", "name?", "Hand-authored-region name guess — unverified") : ""),
      right: `${fmtLy(c.dist)} ly`,
      claim: c.unvisited > 0,
    })).join("");
    list.querySelectorAll(".nav-row").forEach((row, i) => {
      const el = row.querySelector(".system");
      if (el) el.addEventListener("click", (e) => {
        e.stopPropagation();
        surveyId64(cubes[i].id64, cubes[i].label);
      });
    });
  }

  function applyToView() {
    if (!St.view || !St.boxel) return;
    // "notable" filter maps onto the notable point group (finds), which is a
    // separate group from status groups; fold it into the same filter map.
    const f = { ...St.filters };
    St.view.applyFilters(f, St.selectedCats, St.showGec);
  }

  function mountView() {
    const host = panel()?.querySelector("#b3d-canvas");
    if (!host) return;
    if (!St.boxel) {
      if (St.view) { St.view.dispose(); St.view = null; }
      return;
    }
    // renderShell() never touches #b3d-canvas, so an existing view's mount
    // node is still live — reuse it via setData() rather than dispose+rebuild
    // on every data refresh. Disposing here was resetting yaw/pitch/zoom to
    // makeView's hardcoded defaults on every SSE-triggered live refresh,
    // silently killing an in-progress drag.
    if (St.view) {
      St.view.setData(St.boxel.systems || []);
      applyToView();
      return;
    }
    St.view = makeView(host, (sys) => { St.selected = sys; St.view.setSelected(sys); renderSelected(); renderSysList(); });
    St.view.setData(St.boxel.systems || []);
    applyToView();
    // canvas sizes to its container only after layout; nudge once.
    requestAnimationFrame(() => St.view && St.view.resize && St.view.resize());
  }

  // ------------------------------------------------------------- public hooks
  // Called by app.js switchTab when the Boxel 3D tab is opened. Passive load ->
  // cache-only (no EDSM fetch); the user hits Survey/↻ EDSM to check EDSM.
  window.activateBoxel3dTab = function () {
    if (!St.built) buildShell();
    if (!St.boxel && !St.loading) fetchSurvey(false);
    else { renderShell(); requestAnimationFrame(() => St.view && St.view.resize && St.view.resize()); }
    // Nearby-boxels has sensible defaults (here, 500 ly, all mass codes) and is
    // a pure local index lookup, so run it on arrival — same reasoning the old
    // Radius-scan mode used.
    if (!Near.data) loadNearby();
  };

  // Called by app.js refreshActiveTab on an SSE journal change. Cache-only —
  // fetchSurvey(false) never passes edsm=1, so a journal write triggers no
  // network call. Only re-surveys when following the current system.
  window.refreshBoxel3dLive = async function () {
    if (!St.built) buildShell();
    if (follows()) St.target = { mode: "current" };
    await fetchSurvey(false);
  };
})();
