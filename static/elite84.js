// The galaxies of the 1984 game, grown again from the three numbers it started with.
//
// Elite had no room to store its worlds, so it worked each one out from the last
// with sums. The same sums here give the same worlds: Elite84.galaxy(1)[7] is Lave.
// The charts are drawn by Charts84, and the Raxxla story uses the first one too.
const Elite84 = (() => {
  const SEEDS = [0x5A4A, 0x0248, 0xB753], FUEL = 7;
  const PAIRS = "..LEXEGEZACEBISOUSESARMAINDIREA.ERATENBERALAVETIEDORQUANTEISRION";
  const ECONOMY = ["Rich industrial", "Average industrial", "Poor industrial", "Mainly industrial", "Mainly agricultural", "Rich agricultural", "Average agricultural", "Poor agricultural"];
  const GOVERNMENT = ["Anarchy", "Feudal", "Multi-government", "Dictatorship", "Communist", "Confederacy", "Democracy", "Corporate state"];
  const roll = (b) => ((b << 1) & 255) | (b >> 7), rollBoth = (w) => (roll(w >> 8) << 8) | roll(w & 255);
  const kept = {};

  // One of the eight galaxies: 256 worlds, always in the same order.
  function galaxy(n) {
    if (kept[n]) return kept[n];
    let s = SEEDS;
    for (let i = 1; i < n; i++) s = s.map(rollBoth);
    const next = () => { s = [s[1], s[2], (s[0] + s[1] + s[2]) & 65535]; };
    const out = [];
    for (let i = 0; i < 256; i++) {
      const [a, b, c] = s, x = b >> 8, y = a >> 8, gov = (b >> 3) & 7;
      const eco = gov < 2 ? (y & 7) | 2 : y & 7;      // the lawless are never rich
      const tech = (x & 3) + (eco ^ 7) + (gov >> 1) + (gov & 1), people = 4 * tech + eco + gov + 1;
      let name = "";
      for (let k = 0; k < 4; k++) { const at = 2 * ((s[2] >> 8) & 31); if (k < 3 || a & 64) name += PAIRS.substr(at, 2); next(); }
      name = name.replace(/\./g, "");
      out.push({ i, x, y, name: name[0] + name.slice(1).toLowerCase(), economy: ECONOMY[eco], government: GOVERNMENT[gov], tech: tech + 1,
        population: people / 10, productivity: ((eco ^ 7) + 3) * (gov + 4) * people * 8, radius: 256 * (((c >> 8) & 15) + 11) + x, species: species(c, x, y) });
    }
    return (kept[n] = out);
  }
  function species(c, x, y) {
    if (!(c & 128)) return "Human colonials";
    const h = c >> 8, look = (x ^ y) & 7;
    const words = [["Large", "Fierce", "Small"][(h >> 2) & 7], ["Green", "Red", "Yellow", "Blue", "Black", "Harmless"][h >> 5],
      ["Slimy", "Bug-eyed", "Horned", "Bony", "Fat", "Furry"][look], ["Rodents", "Frogs", "Lizards", "Lobsters", "Birds", "Humanoids", "Felines", "Insects"][(look + (h & 3)) & 7]];
    const text = words.filter(Boolean).join(" ").toLowerCase();
    return text[0].toUpperCase() + text.slice(1);
  }
  // LY, as the game counted them: the chart is twice as wide as it is deep.
  const apart = (a, b) => 0.4 * Math.floor(Math.hypot(a.x - b.x, Math.floor(Math.abs(a.y - b.y) / 2)));

  // The fewest jumps between two worlds, or null when no chain of 7 LY jumps gets there.
  function route(n, from, to) {
    const all = galaxy(n), came = new Map([[from.i, null]]);
    for (let edge = [from]; edge.length && !came.has(to.i);) {
      const beyond = [];
      for (const a of edge) for (const b of all) if (!came.has(b.i) && apart(a, b) <= FUEL) { came.set(b.i, a); beyond.push(b); }
      edge = beyond;
    }
    if (!came.has(to.i)) return null;
    const out = [];
    for (let at = to; at; at = came.get(at.i)) out.unshift(at);
    return out;
  }
  return { SEEDS, FUEL, galaxy, apart, route };
})();

// The two charts on the Raxxla page. Click a world to read it, jump there if you have the fuel.
const Charts84 = (() => {
  const E = Elite84, el = (id) => document.getElementById(id), calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  const INK = "#ffd9a0", DIM = "#8a6a40", HOT = "#ff8c1a", STILL = "#4dd0e1", FONT = "ui-monospace, monospace";
  let big, near, n = 1, at = E.galaxy(1)[7], pick = at, flown = [at], today = new Map(), jump = 0, raf = 0;

  function fit(cv, ratio) {
    const w = cv.clientWidth, h = Math.round(w * ratio), dpr = window.devicePixelRatio || 1;
    cv.style.height = `${h}px`;
    if (cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.fillStyle = "#05070d"; g.fillRect(0, 0, w, h);
    return { g, w, h };
  }
  const still = (s) => n === 1 && today.has(s.name);
  function cross(g, x, y, r) { g.beginPath(); for (const [a, b] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { g.moveTo(x + a * r * 0.35, y + b * r * 0.35); g.lineTo(x + a * r, y + b * r); } g.stroke(); }

  // The whole galaxy, 256 across and 128 deep.
  function drawBig() {
    const { g, w, h } = fit(big, 0.5), k = w / 256, spot = (s) => [s.x * k, s.y * k / 2];
    for (const s of E.galaxy(n)) { const [x, y] = spot(s), r = still(s) ? 3 : 2; g.fillStyle = still(s) ? STILL : INK; g.fillRect(Math.round(x - r / 2), Math.round(y - r / 2), r, r); }
    const way = E.route(n, at, pick);
    g.lineWidth = 1; g.strokeStyle = DIM; g.beginPath(); flown.forEach((s, i) => g[i ? "lineTo" : "moveTo"](...spot(s))); g.stroke();
    if (way) { g.strokeStyle = HOT; g.setLineDash([3, 3]); g.beginPath(); way.forEach((s, i) => g[i ? "lineTo" : "moveTo"](...spot(s))); g.stroke(); g.setLineDash([]); }
    g.strokeStyle = INK; const [hx, hy] = spot(at), r = E.FUEL / 0.4 * k;
    g.beginPath(); g.ellipse(hx, hy, r, r, 0, 0, 6.3); g.stroke();
    g.strokeStyle = HOT; g.lineWidth = 2; cross(g, ...spot(pick), 12);
    g.strokeStyle = DIM; g.lineWidth = 1; g.strokeRect(0.5, 0.5, w - 1, h - 1);
  }

  // What's within reach of where you are, with names.
  const scale = (w) => w / 60;
  function drawNear() {
    const { g, w, h } = fit(near, 0.72), k = scale(w), taken = [];
    const spot = (s) => [w / 2 + (s.x - at.x) * k, h / 2 + (s.y - at.y) * k / 2];
    g.strokeStyle = DIM; g.beginPath(); g.arc(w / 2, h / 2, E.FUEL / 0.4 * k, 0, 6.3); g.stroke(); cross(g, w / 2, h / 2, 14);
    if (jump) { g.strokeStyle = HOT; for (let i = 0; i < 9; i++) { const r = ((i / 9 + jump * 1.6) % 1) ** 2 * w * 0.8; g.globalAlpha = 1 - jump; g.beginPath(); g.arc(w / 2, h / 2, r, 0, 6.3); g.stroke(); } g.globalAlpha = 1; }
    g.font = `12px ${FONT}`;
    for (const s of [...E.galaxy(n)].sort((a, b) => (b === pick) - (a === pick) || (b === at) - (a === at) || E.apart(at, a) - E.apart(at, b))) {
      const [x, y] = spot(s); if (x < 0 || x > w || y < 0 || y > h) continue;
      const reach = E.apart(at, s) <= E.FUEL, r = 2 + ((s.radius >> 8) - 11) / 5;
      g.fillStyle = still(s) ? STILL : reach ? INK : DIM; g.beginPath(); g.arc(x, y, r, 0, 6.3); g.fill();
      const wide = g.measureText(s.name).width, left = x + 9 + wide > w ? x - 9 - wide : x + 9;
      if (taken.some(([l, t, m]) => left < l + m && left + wide > l && Math.abs(y - t) < 13)) continue;
      taken.push([left, y, wide]); g.fillStyle = s === pick ? HOT : g.fillStyle; g.fillText(s.name, left, y + 4);
    }
    g.strokeStyle = HOT; g.lineWidth = 2; cross(g, ...spot(pick), 13); g.lineWidth = 1;
    g.strokeStyle = DIM; g.strokeRect(0.5, 0.5, w - 1, h - 1);
  }

  function data() {
    const s = pick, ly = E.apart(at, s), way = s === at ? null : E.route(n, at, s), now = still(s) ? today.get(s.name) : null;
    const rows = [["Distance", s === at ? "You are here" : `${ly.toFixed(1)} LY`], ["Jumps", s === at ? null : way ? way.length - 1 : "No way there"], ["Economy", s.economy], ["Government", s.government], ["Tech level", s.tech],
      ["Population", `${s.population.toFixed(1)} billion`], ["People", s.species], ["Productivity", `${s.productivity.toLocaleString()} M CR`], ["Radius", `${s.radius.toLocaleString()} km`]];
    el("e84-data").innerHTML = `<h3>${esc(s.name)}</h3><dl>${rows.filter((r) => r[1] != null).map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      <button type="button" class="e84-go" data-e84="jump"${s !== at && way ? "" : " disabled"}>${way && way.length > 2 ? "Next jump" : "Jump"}</button>
      ${now ? `<div class="e84-now"><strong>Still there today</strong><dl><dt>You</dt><dd>${now.been ? "Been there" : "Not yet"}</dd>${youPos() ? `<dt>From you</dt><dd>${Math.round(distTo(now.star_pos, youPos())).toLocaleString()} LY</dd>` : ""}</dl><span class="system" data-system="${esc(s.name)}">Open ${esc(s.name)}</span></div>` : ""}`;
    wireSystemClicks(el("e84-data"));
    el("e84-at").textContent = `Docked at ${at.name}`;
  }
  function paint() { if (!big || !big.clientWidth) return; drawBig(); drawNear(); }
  function choose(s) { pick = s; data(); paint(); }
  function go() {
    const way = E.route(n, at, pick); if (raf || !way || way.length < 2) return;
    const land = () => { raf = 0; jump = 0; at = way[1]; flown.push(at); data(); paint(); };
    if (calm.matches) return land();
    const from = performance.now();
    const spin = (t) => { jump = Math.max(0.01, (t - from) / 700); if (jump >= 1) return land(); drawNear(); raf = requestAnimationFrame(spin); };
    raf = requestAnimationFrame(spin);
  }
  function setGalaxy(k) { if (raf) cancelAnimationFrame(raf); raf = 0; jump = 0; const i = at.i; n = k; at = pick = E.galaxy(n)[i]; flown = [at]; el("e84-galaxy").value = n; data(); paint(); }

  function wire() {
    big = el("e84-big"); near = el("e84-near");
    const nearest = (x, y) => E.galaxy(n).reduce((best, s) => { const d = Math.hypot(s.x - x, (s.y - y) / 2); return d < best[0] ? [d, s] : best; }, [Infinity, null])[1];
    const spot = (e, cv) => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left), (e.clientY - r.top), r.width, r.height]; };
    big.addEventListener("click", (e) => { const [x, y, w] = spot(e, big); choose(nearest(x * 256 / w, y * 512 / w)); });
    near.addEventListener("click", (e) => { const [x, y, w, h] = spot(e, near), k = scale(w); choose(nearest(at.x + (x - w / 2) / k, at.y + (y - h / 2) * 2 / k)); });
    // Arrow keys step to the nearest world that way.
    for (const cv of [big, near]) cv.addEventListener("keydown", (e) => {
      const way = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      if (e.key === "Enter") { e.preventDefault(); go(); }
      if (!way) return;
      e.preventDefault();
      const cost = (s) => { const dx = s.x - pick.x, dy = (s.y - pick.y) / 2, along = dx * way[0] + dy * way[1]; return along <= 0 ? Infinity : along + 2 * Math.abs(dx * way[1] + dy * way[0]); };
      const best = E.galaxy(n).reduce((a, s) => (cost(s) < cost(a) ? s : a), pick); if (best !== pick) choose(best);
    });
    el("e84-galaxy").addEventListener("change", (e) => setGalaxy(Number(e.target.value)));
    el("e84-find").addEventListener("input", (e) => { const q = e.target.value.trim().toLowerCase(), s = q && E.galaxy(n).find((w) => w.name.toLowerCase().startsWith(q)); if (s) choose(s); });
    el("e84-find").addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    el("e84-data").addEventListener("click", (e) => { if (e.target.closest("[data-e84]")) go(); });
    new ResizeObserver(paint).observe(big);
  }
  function open(rows) { if (!big) wire(); today = new Map(rows.map((r) => [r.name, r])); data(); paint(); }
  return { open, state: () => ({ n, at, pick, flown }) };
})();
