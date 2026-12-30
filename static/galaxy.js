// The Galaxy Map: everywhere you've been, flown like the map in the game.
//
// You are always over one point on a flat plane, level with the galaxy. Moving
// slides that point along the plane, zooming takes you toward it, and picking a
// system puts the plane at that system. So a system you've picked stays in the
// middle however you turn, and close in the same push of the mouse moves less.
//
// Canvas-2D on purpose: Brave's Shields block WebGL. The galaxy behind the dots
// is an illustration. Systems, regions and flights are real.
//
// Galaxy coordinates are the game's, in LY from Sol: +x right, +y up (north),
// +z toward the core. Seen from above with the core up the screen, x goes right.
const GalaxyMath = (() => {
  const LEVEL = Math.PI / 2, NEAR = 0.04, MIN = 3, MAX = 260000;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  const dot = (p, v) => p[0] * v[0] + p[1] * v[1] + p[2] * v[2];

  // Which way is right, up the screen and toward you. Tilt 0 looks straight down.
  function axes(cam) {
    const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), cp = Math.cos(cam.tilt), sp = Math.sin(cam.tilt);
    return { right: [cy, 0, sy], up: [-sy * cp, sp, cy * cp], near: [sy * sp, cp, -cy * sp], ahead: [-sy, 0, cy] };
  }
  const focal = (view) => 1.15 * Math.min(view.w, view.h);

  // Everything one frame needs, worked out once.
  function lens(cam, view) {
    const a = axes(cam), f = focal(view);
    const eye = (p) => {
      const d = [p[0] - cam.at[0], p[1] - cam.at[1], p[2] - cam.at[2]];
      return [dot(d, a.right), dot(d, a.up), cam.dist - dot(d, a.near)];
    };
    const flat = (e) => [view.w / 2 + e[0] * f / e[2], view.h / 2 - e[1] * f / e[2], e[2], f / e[2]];
    return { a, f, eye, flat, near: cam.dist * NEAR,
      // Screen x, y, distance from you, pixels per LY there. Null when it's behind you.
      project(p) { const e = eye(p); return e[2] > cam.dist * NEAR ? flat(e) : null; } };
  }

  // Slide along the plane by a drag in pixels. Height never changes.
  function slide(cam, view, dx, dy) {
    const { right, ahead } = axes(cam), ly = cam.dist / focal(view);
    const across = -dx * ly, along = dy * ly / Math.max(Math.cos(cam.tilt), 0.3);
    cam.at = [cam.at[0] + right[0] * across + ahead[0] * along, cam.at[1], cam.at[2] + right[2] * across + ahead[2] * along];
  }
  function turn(cam, yaw, tilt) { cam.yaw += yaw; cam.tilt = clamp(cam.tilt + tilt, 0, LEVEL); }

  // Back off and slide until every point is on screen, at the angle you're at.
  function fit(cam, view, points) {
    const mid = (i) => { let lo = Infinity, hi = -Infinity; for (const p of points) { lo = Math.min(lo, p[i]); hi = Math.max(hi, p[i]); } return [(lo + hi) / 2, hi - lo]; };
    const [x, wide] = mid(0), [z, deep] = mid(2);
    const out = { ...cam, at: [x, 0, z], dist: clamp(Math.max(wide, deep, 40) * 1.2, MIN, MAX) };
    for (let n = 0; n < 24; n++) {
      const l = lens(out, view), box = [Infinity, -Infinity, Infinity, -Infinity];
      let behind = false;
      for (const p of points) {
        const s = l.project(p);
        if (!s) { behind = true; break; }
        box[0] = Math.min(box[0], s[0]); box[1] = Math.max(box[1], s[0]); box[2] = Math.min(box[2], s[1]); box[3] = Math.max(box[3], s[1]);
      }
      if (behind) { out.dist = clamp(out.dist * 1.6, MIN, MAX); continue; }
      slide(out, view, view.w / 2 - (box[0] + box[1]) / 2, view.h / 2 - (box[2] + box[3]) / 2);
      out.dist = clamp(out.dist * Math.max((box[1] - box[0]) / (view.w * 0.84), (box[3] - box[2]) / (view.h * 0.72), 0.2), MIN, MAX);
    }
    return out;
  }

  // Cut a shape off at the plane just in front of you, so nothing wraps round from behind.
  function clip(shape, near) {
    const out = [];
    for (let i = 0; i < shape.length; i++) {
      const a = shape[i], b = shape[(i + 1) % shape.length], ina = a[2] >= near, inb = b[2] >= near;
      if (ina) out.push(a);
      if (ina !== inb) { const t = (near - a[2]) / (b[2] - a[2]); out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, near]); }
    }
    return out;
  }

  // One region's outline as rings of [x, z, x, z, ...], from the shared borders.
  function outline(region, borders) {
    return region.rings.map((ring) => {
      const out = [];
      for (const n of ring) {
        const line = borders[Math.abs(n) - 1], points = [];
        for (let i = 0; i < line.length; i += 2) points.push([line[i], line[i + 1]]);
        if (n < 0) points.reverse();
        out.push(...points.slice(0, -1));
      }
      return out;
    });
  }
  function inside(rings, x, z) {
    let hit = false;
    for (const ring of rings) for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [ax, az] = ring[i], [bx, bz] = ring[j];
      if ((az > z) !== (bz > z) && x < (bx - ax) * (z - az) / (bz - az) + ax) hit = !hit;
    }
    return hit;
  }

  // Flights in order. A leg is only drawn if it was really flown: a jump whose
  // length matches, or a carrier jump. Otherwise the journals have a gap there.
  function legs(jumps) {
    const out = [];
    let last = null;
    for (const j of jumps) {
      if (!j.star_pos) { last = null; continue; }
      const d = last && Math.hypot(...[0, 1, 2].map((i) => j.star_pos[i] - last.star_pos[i]));
      const carrier = j.event === "CarrierJump";
      const flown = last && d > 0 && (carrier ? d <= 505 : j.event === "FSDJump" && Math.abs(d - (j.jump_dist ?? d)) < 2);
      out.push({ to: j.star_pos, from: flown ? last.star_pos : null, carrier, system: j.system, at: j.timestamp });
      last = j;
    }
    return out;
  }

  // The made-up galaxy: four arms at the pitch astronomers give the Milky Way's, a bar, a core.
  function galaxy(cx, cz) {
    let seed = 20140916;
    const r = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
    const bell = () => (r() + r() + r() + r() - 2) / 1.15;
    const dust = [], stars = [];
    const arm = (spread) => {
      const k = Math.floor(r() * 4), rad = 5500 + 41000 * Math.pow(r(), 0.8);
      // Going out, the arms trail the way the galaxy turns. The Perseus arm passes 31,500 LY out behind Sol.
      const a = -Math.PI / 2 + Math.log(rad / (31500 * Math.pow(1.395, k))) / Math.tan(12 * Math.PI / 180);
      const off = bell() * spread * (0.5 + rad / 40000);
      return [cx + Math.cos(a) * (rad + off), bell() * 350, cz + Math.sin(a) * (rad + off), rad];
    };
    const middle = (size) => {
      const along = bell() * size * 1.5, across = bell() * size * 0.75, t = 1.1;   // the bar, leaning
      return [cx + along * Math.cos(t) - across * Math.sin(t), bell() * size * 0.28, cz + along * Math.sin(t) + across * Math.cos(t), Math.hypot(along, across)];
    };
    for (let i = 0; i < 900; i++) {
      const p = arm(1700), pick = r();
      dust.push({ p, size: 1500 + r() * 2600, tint: pick < 0.62 ? 0 : pick < 0.84 ? 1 : pick < 0.92 ? 2 : 3, a: (0.05 + 0.07 * r()) * clamp(1.25 - p[3] / 47000, 0.15, 1) });
    }
    for (let i = 0; i < 260; i++) { const p = middle(5200); dust.push({ p, size: 1400 + r() * 2600, tint: 3, a: 0.012 + 0.02 * r() }); }
    for (let i = 0; i < 3600; i++) { const p = r() < 0.2 ? middle(6500) : arm(r() < 0.3 ? 5200 : 2000); stars.push({ p, tint: Math.floor(r() * 4), a: 0.25 + 0.6 * r() * r() }); }
    return { dust, stars: stars.sort((a, b) => a.tint - b.tint) };
  }

  // How a system is drawn when the map is colored by power: whose colors, how big, how faded.
  // `only` is the one power you picked in the legend.
  const STRENGTH = { Stronghold: 1.45, Fortified: 1.15, Exploited: 0.9 };
  function powerMark(pp, now, only) {
    if (!pp) return { kind: "none", powers: [], size: 0.6, alpha: only ? 0.12 : 0.35 };
    const powers = pp.power ? [pp.power] : pp.leading;
    const kind = pp.power ? (pp.state === "Stronghold" ? "stronghold" : "held") : powers.length > 1 ? "contested" : powers.length ? "moving" : "open";
    const days = (now - Date.parse(pp.seen_at)) / 864e5;
    return { kind, powers, size: pp.power ? STRENGTH[pp.state] || 0.9 : 0.75,
      alpha: only && !powers.includes(only) ? 0.12 : days < 7 ? 1 : days < 30 ? 0.8 : 0.55 };
  }

  return { powerMark, LEVEL, MIN, MAX, clamp, axes, focal, lens, slide, turn, fit, clip, outline, inside, legs, galaxy };
})();

// The painted galaxy and the glows, shared by the map and the Raxxla story.
const GalaxyArt = (() => {
  const DUST = ["96,140,255", "150,110,255", "255,96,150", "255,186,110"], CORE = [25.2, -20.9, 25899.0], sprites = {};
  let backdrop = null;
  // A soft round glow, or a bright dot in one, drawn once per colour and stamped after that.
  function sprite(rgb, dot) {
    const key = rgb + dot;
    if (sprites[key]) return sprites[key];
    const c = sprites[key] = document.createElement("canvas"), n = c.width = c.height = 64, g = c.getContext("2d");
    const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    if (dot) { grad.addColorStop(0, "rgba(255,255,255,1)"); grad.addColorStop(0.16, `rgba(${rgb},1)`); grad.addColorStop(0.32, `rgba(${rgb},0.9)`); grad.addColorStop(0.42, `rgba(${rgb},0.25)`); }
    else { grad.addColorStop(0, `rgba(${rgb},1)`); grad.addColorStop(0.45, `rgba(${rgb},0.35)`); }
    grad.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = grad; g.fillRect(0, 0, n, n);
    return c;
  }
  const sky = () => Array.from({ length: 260 }, () => ({ x: Math.random(), y: Math.random(), r: Math.random() < 0.85 ? 1 : 2, a: 0.05 + Math.random() * 0.25 }));
  function stars(ctx, view, sky) {
    ctx.fillStyle = "#cdd8ee";
    sky.forEach((s) => { ctx.globalAlpha = s.a; ctx.fillRect(s.x * view.w, s.y * view.h, s.r, s.r); });
    ctx.globalAlpha = 1;
  }
  // The arms and the core. They fade away as you come in among the systems.
  function galaxy(ctx, l, view, dist) {
    const haze = GalaxyMath.clamp((dist - 2500) / 13500, 0, 1);
    if (haze <= 0) return;
    backdrop = backdrop || GalaxyMath.galaxy(CORE[0], CORE[2]);
    ctx.globalCompositeOperation = "lighter";
    for (const d of backdrop.dust) {
      const p = l.project(d.p); if (!p) continue;
      const r = d.size * p[3];
      if (p[0] < -r || p[0] > view.w + r || p[1] < -r || p[1] > view.h + r) continue;
      ctx.globalAlpha = d.a * haze; ctx.drawImage(sprite(DUST[d.tint], false), p[0] - r, p[1] - r, r * 2, r * 2);
    }
    const c = l.project(CORE);
    if (c) for (const [size, a] of [[9500, 0.2], [2600, 0.38]]) { const r = size * c[3]; ctx.globalAlpha = a * haze; ctx.drawImage(sprite("255,206,150", false), c[0] - r, c[1] - r * 0.8, r * 2, r * 1.6); }
    let tint = -1;
    for (const s of backdrop.stars) {
      const p = l.project(s.p); if (!p || p[0] < 0 || p[0] > view.w || p[1] < 0 || p[1] > view.h) continue;
      if (s.tint !== tint) { tint = s.tint; ctx.fillStyle = ["#c8dcff", "#aac4ff", "#ffecce", "#ffd6aa"][tint]; }
      ctx.globalAlpha = s.a * haze;
      ctx.fillRect(p[0], p[1], 1.1, 1.1);
    }
    ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
  }
  return { CORE, sprite, sky, stars, galaxy };
})();

const GalaxyMap = (() => {
  const M = GalaxyMath, { sprite, CORE } = GalaxyArt, el = (id) => document.getElementById(id);
  const SOL = [0, 0, 0];
  const VIEWS = { top: 0, tilted: 0.82, side: M.LEVEL - 0.03 };
  const CLOSE = 60;                 // how near picking a system takes you, in LY
  const MONO = "ui-monospace, monospace";
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

  let cv, ctx, view = { w: 0, h: 0, dpr: 1 };
  let cam = { at: [0, 0, 13000], yaw: 0, tilt: VIEWS.tilted, dist: 60000 }, want = cam.dist, started = false;
  let systems = [], byName = new Map(), refs = [], regions = [], borders = [], been = new Set(), here = "";
  let flights = [], firstSeen = new Map(), lastSeen = new Map(), upTo = null, playing = false;
  let you = null, carrier = null, colour = "status", show = { regions: true, trail: true, marks: true, squad: true, missions: true };
  let hover = null, picked = null, drag = null, fly = null, raf = 0, before = 0, hits = [], option = -1;
  let sky = [];
  const keys = new Set();
  // What's waiting out there (map_places.py), and the systems among them you've never been to.
  let places = new Map(), unseen = [], info = { places: [], missing: [], asked: 0, hidden_jobs: 0 }, pins = [], looking = false, said = "";
  const PINS = {      // most pressing first: where two pins would touch, the first one stays
    pushes: ["255,92,92", "Squad push", "squad"], jobs: ["255,134,214", "Job", "missions"],
    missions: ["255,232,120", "Mission", "missions"], open: ["112,178,255", "Open job", "missions"], orders: ["126,236,150", "Survey request", "squad"] };
  // One color for each power, picked to be told apart, close to the game's where that works.
  const POWERS = { "Aisling Duval": "110,200,255", "A. Lavigny-Duval": "190,95,255", "Zemina Torval": "75,115,255", "Denton Patreus": "85,240,235",
    "Edmund Mahon": "60,200,85", "Nakato Kaine": "180,245,105", "Felicia Winters": "255,150,45", "Jerome Archer": "255,115,195",
    "Archon Delaine": "255,65,65", "Li Yong-Rui": "35,165,145", "Pranav Antal": "255,228,85", "Yuri Grom": "196,150,105" };
  const powerRgb = (name) => POWERS[name] || "225,225,235";
  let only = null;                  // the one power picked in the legend
  const VIOLET = "178,134,255", READY = "126,236,150";
  // Which pins a place shows now, given what's switched on. During a replay the map shows the past, so none.
  const wanted = (place) => (upTo != null ? [] : Object.keys(PINS).filter((k) => show[PINS[k][2]] && place[k].length));
  const ringed = (place) => upTo == null && show.squad && !!place.faction;

  // --- data ---
  async function load() {
    const quiet = (p, or) => p.catch(() => or);
    const [galaxy, jumps, lore, summary, shapes, out] = await Promise.all([
      state.galaxy || api("/api/galaxy"), state.jumps || quiet(api("/api/jumps"), []),
      state.anchors || quiet(api("/api/lore").then((l) => l.anchors || []), []),
      state.summary || quiet(api("/api/summary"), null),
      regions.length ? null : quiet(fetch("regions.json").then((r) => r.json()), null),
      quiet(api("/api/map-places"), info)]);
    Object.assign(state, { galaxy, jumps, anchors: lore, summary });
    if (shapes) {
      borders = shapes.borders;
      regions = shapes.regions.map((r) => ({ ...r, outline: M.outline(r, shapes.borders) }));
    }
    systems = galaxy.filter((s) => s.star_pos);
    byName = new Map(systems.map((s) => [s.name.toLowerCase(), s]));
    settle(out);
    been = new Set(systems.map((s) => s.region).filter(Boolean));
    refs = [{ name: "Sol", p: SOL, color: "#ffe000", big: true }, { name: "Sagittarius A*", p: CORE, color: "#ff9ec4", big: true },
      ...(lore || []).map((a) => ({ name: a.name.replace(/\s*\(.*\)/, ""), p: a.coords, color: "#c79bff" }))];
    you = summary && summary.you; carrier = summary && summary.carrier;
    const atEnd = upTo == null;
    flights = M.legs(jumps || []);
    firstSeen = new Map(); lastSeen = new Map();
    flights.forEach((f, i) => { if (!firstSeen.has(f.system)) firstSeen.set(f.system, i); lastSeen.set(f.system, f.at); });
    if (!atEnd) upTo = Math.min(upTo, flights.length);
    if (picked) picked = byName.get(picked.name.toLowerCase()) || null;
  }

  function settle(out) {
    info = out;
    places = new Map(out.places.map((p) => [p.name.toLowerCase(), p]));
    unseen = out.places.filter((p) => { const s = byName.get(p.name.toLowerCase()); return !s || s.unseen; }).map((p) => ({ name: p.name, star_pos: p.star_pos, region: p.region, dist_from_sol: Math.hypot(...p.star_pos), unseen: true }));
    for (const s of unseen) byName.set(s.name.toLowerCase(), s);
  }
  async function lookUp() {
    looking = true; said = ""; bar();
    try {
      const r = await fetch("/api/map-places/find", { method: "POST", headers: { "X-Raxxla-Control": "1" } }), out = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(out.error || "That did not work. Try again.");
      const n = info.missing.length - out.missing.length;
      settle(out); said = n ? `${n} added.` : "EDSM doesn't know them either.";
    } catch (e) { said = e.message; }
    looking = false; paint(); card(); wake();
  }

  // --- moving ---
  const wake = () => { if (!raf) raf = requestAnimationFrame(frame); };
  function flyTo(at, dist, angle = {}) {
    const to = { at: at.slice(), dist: M.clamp(dist, M.MIN, M.MAX), yaw: angle.yaw ?? cam.yaw, tilt: angle.tilt ?? cam.tilt };
    want = to.dist;
    if (calm.matches) { cam = to; fly = null; wake(); return; }
    const from = { ...cam, at: cam.at.slice() };
    // Turn the short way round.
    from.yaw = to.yaw + Math.atan2(Math.sin(cam.yaw - to.yaw), Math.cos(cam.yaw - to.yaw));
    const far = Math.hypot(...at.map((v, i) => v - from.at[i]));
    fly = { from, to, t: 0, hop: M.clamp(far / Math.max(from.dist, to.dist) - 0.6, 0, 6) };
    wake();
  }
  function everything() { const c = M.fit({ ...cam, yaw: 0 }, view, [...systems.map((s) => s.star_pos), SOL, CORE]); flyTo(c.at, c.dist, { yaw: 0 }); }
  function squadView() { const c = M.fit({ ...cam, yaw: 0 }, view, info.places.map((p) => p.star_pos)); picked = null; card(); flyTo(c.at, c.dist, { yaw: 0 }); }
  function stop() { if (fly) { fly = null; want = cam.dist; } }

  function pick(s) {
    picked = s; card();
    flyTo(s.star_pos, Math.min(cam.dist, CLOSE));
  }

  function step(ms) {
    let busy = false;
    if (fly) {
      fly.t = Math.min(1, fly.t + ms / 1100);
      const t = fly.t, ease = t * t * (3 - 2 * t), lead = 1 - Math.pow(1 - ease, 2.2), { from, to } = fly;
      cam.at = from.at.map((v, i) => v + (to.at[i] - v) * lead);
      cam.dist = Math.exp(Math.log(from.dist) + Math.log(to.dist / from.dist) * ease) * (1 + fly.hop * Math.sin(Math.PI * t) * 0.6);
      cam.yaw = from.yaw + (to.yaw - from.yaw) * ease; cam.tilt = from.tilt + (to.tilt - from.tilt) * ease;
      if (t === 1) { fly = null; cam.at = to.at.slice(); cam.dist = to.dist; }
      busy = true;
    } else if (Math.abs(want / cam.dist - 1) > 0.002) {
      cam.dist *= Math.pow(want / cam.dist, calm.matches ? 1 : 1 - Math.exp(-ms / 70)); busy = true;
    } else cam.dist = want;
    if (keys.size) {
      const k = (c) => keys.has(c) ? 1 : 0, px = ms * 0.9, turnBy = ms * 0.0016;
      M.slide(cam, view, (k("a") - k("d")) * px, (k("w") - k("s")) * px);
      cam.at[1] += (k("r") - k("f")) * px * cam.dist / M.focal(view);
      M.turn(cam, (k("e") - k("q")) * turnBy, (k("t") - k("g")) * turnBy);
      if (k("z") || k("x")) want = M.clamp(want * Math.exp((k("x") - k("z")) * ms * 0.0022), M.MIN, M.MAX);
      busy = true;
    }
    if (playing) {
      upTo = Math.min(flights.length, (upTo ?? 0) + ms * flights.length / 45000);
      if (upTo >= flights.length) { playing = false; upTo = null; }
      timeline(); busy = true;
    }
    return busy;
  }
  function frame(now) {
    raf = 0;
    if (activeTab !== "map" || !view.w) { before = 0; return; }
    const ms = before ? Math.min(60, now - before) : 16;
    const busy = step(ms);
    draw();
    before = busy ? now : 0;
    if (busy) wake();
  }

  // --- drawing ---
  function colourOf(s) {
    if (colour === "first") return s.first_discovery ? "255,196,84" : "84,104,160";
    if (colour === "score") { const t = (s.score || 0) / 60; return t < 0.3 ? "70,118,170" : t < 0.5 ? "77,208,225" : t < 0.75 ? "255,140,26" : "255,70,70"; }
    if (s.first_discovery) return "255,196,84";
    if (s.generated_name && s.in_dump !== null) return "255,120,30";
    if (s.cache_only && !s.in_dump) return "112,146,168";
    return "77,208,225";
  }
  const LEGEND = {
    status: [["255,196,84", "First discovery"], ["255,120,30", "Uncharted"], ["77,208,225", "Known"], ["112,146,168", "Visited, no record here"]],
    first: [["255,196,84", "First discovery"], ["84,104,160", "Someone got there before you"]],
    score: [["70,118,170", "Low"], ["77,208,225", "Fair"], ["255,140,26", "Good"], ["255,70,70", "Best"]],
    power: [],      // built from what you've seen: powerLegend
  };
  const markOf = (s, now) => M.powerMark(s.powerplay, now, only);
  function powerLegend() {
    const count = new Map(), kinds = {};
    for (const s of systems) { const m = M.powerMark(s.powerplay, 0, null); kinds[m.kind] = (kinds[m.kind] || 0) + 1; for (const p of m.powers) count.set(p, (count.get(p) || 0) + 1); }
    if (only && !count.has(only)) only = null;
    return [...[...count].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).map(([p, n]) =>
        `<button type="button" data-gmpower="${esc(p)}" aria-pressed="${only === p}" title="${only === p ? "Show every power" : `Show only ${esc(p)}`}"><i style="background:rgb(${powerRgb(p)})"></i>${esc(p)}${info.power === p ? " (you)" : ""} ${n}</button>`),
      ...[["moving", "gm-hollow", "One power moving in"], ["contested", "gm-split", "Contested"], ["open", "gm-open", "Held by nobody"]].filter(([k]) => kinds[k]).map(([k, cls, name]) => `<span><i class="${cls}"></i>${name} ${kinds[k]}</span>`),
      `<span>${count.size ? "Bigger is stronger, faded is old news" : "No Powerplay systems in your journals yet"}</span>`].join("");
  }
  // Rings say what a color alone can't: a stronghold, one power moving in, or two at it.
  function drawPower(m, p, r) {
    ctx.globalAlpha = m.alpha;
    const at = r * m.size, dot = m.kind === "none" ? "84,98,136" : m.kind === "held" || m.kind === "stronghold" ? powerRgb(m.powers[0]) : "215,222,235";
    ctx.drawImage(sprite(dot, true), p[0] - at, p[1] - at, at * 2, at * 2);
    if (m.kind === "stronghold" || m.kind === "moving" || m.kind === "contested") {
      const n = m.powers.length, ring = m.kind === "stronghold" ? at * 0.62 : r * 0.7;
      ctx.lineWidth = 1.6;
      m.powers.forEach((name, i) => { ctx.beginPath(); ctx.arc(p[0], p[1], ring, i * 2 * Math.PI / n, (i + 1) * 2 * Math.PI / n); ctx.strokeStyle = `rgb(${powerRgb(name)})`; ctx.stroke(); });
      ctx.lineWidth = 1;
    }
    ctx.globalAlpha = 1;
  }
  const extras = () => [["squad", "faction", VIOLET, "Squad faction"], ...Object.entries(PINS).map(([k, [rgb, name, layer]]) => [layer, k, rgb, name])]
    .filter(([layer, k]) => show[layer] && info.places.some((p) => (k === "faction" ? p.faction : p[k].length)));
  const fade = (from, to) => M.clamp((cam.dist - from) / (to - from), 0, 1);   // 0 closer than from, 1 past to

  function path(points) { points.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1]))); }

  function drawRegions(l) {
    const a = fade(600, 5000);
    here = (regions.find((r) => M.inside(r.outline, cam.at[0], cam.at[2])) || {}).name || "";
    if (!show.regions || a <= 0) return;
    const eye = (x, z) => l.eye([x, 0, z]);
    for (const r of regions) {
      if (!been.has(r.name) && r.name !== here) continue;
      ctx.beginPath();
      for (const ring of r.outline) { const pts = M.clip(ring.map(([x, z]) => eye(x, z)), l.near).map(l.flat); if (pts.length) { path(pts); ctx.closePath(); } }
      ctx.fillStyle = r.name === here ? `rgba(255,140,26,${0.1 * a})` : `rgba(77,208,225,${0.055 * a})`;
      ctx.fill("evenodd");
    }
    ctx.beginPath();
    for (const line of borders) for (let i = 2; i < line.length; i += 2) {
      let p = eye(line[i - 2], line[i - 1]), q = eye(line[i], line[i + 1]);
      if (p[2] < l.near && q[2] < l.near) continue;
      [p, q] = M.clip([p, q], l.near); if (!q) continue;
      p = l.flat(p); q = l.flat(q); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]);
    }
    ctx.strokeStyle = `rgba(130,170,230,${0.3 * a})`; ctx.lineWidth = 1; ctx.stroke();
  }

  // Straight lines on the plane you're moving over, spaced to suit how close you are.
  function drawPlane(l) {
    const gap = Math.pow(10, Math.floor(Math.log10(cam.dist * 0.6))), [cx, cy, cz] = cam.at;
    const a = 1 - fade(9000, 30000), n = 14;
    if (a > 0) for (let i = -n; i <= n; i++) {
      const gx = (Math.round(cx / gap) + i) * gap, gz = (Math.round(cz / gap) + i) * gap, reach = gap * n;
      for (const [p, q, off] of [[[gx, cy, cz - reach], [gx, cy, cz + reach], gx - cx], [[cx - reach, cy, gz], [cx + reach, cy, gz], gz - cz]]) {
        const cut = M.clip([l.eye(p), l.eye(q)], l.near); if (cut.length < 2) continue;
        const s = l.flat(cut[0]), e = l.flat(cut[1]);
        ctx.strokeStyle = `rgba(110,150,215,${0.17 * a * (1 - Math.abs(off) / (reach + gap))})`;
        ctx.beginPath(); ctx.moveTo(s[0], s[1]); ctx.lineTo(e[0], e[1]); ctx.stroke();
      }
    }
    // The point you're over.
    ctx.beginPath();
    const r = cam.dist * 0.045, ring = [];
    for (let i = 0; i <= 40; i++) ring.push(l.project([cx + r * Math.cos(i * Math.PI / 20), cy, cz + r * Math.sin(i * Math.PI / 20)]));
    path(ring); ctx.strokeStyle = "rgba(255,140,26,0.75)"; ctx.lineWidth = 1.2; ctx.stroke(); ctx.lineWidth = 1;
    return gap;
  }

  function drawTrail(l) {
    if (!show.trail || !flights.length) return;
    const end = Math.floor(upTo ?? flights.length), bands = 24, strong = (0.45 + 0.55 * fade(40, 3000)) * (colour === "power" ? 0.3 : 1);   // calmer among the systems, and under the powers' colors
    for (let b = 0; b < bands; b++) {
      const from = Math.floor(end * b / bands), to = Math.floor(end * (b + 1) / bands), t = b / (bands - 1);
      for (const byCarrier of [false, true]) {
        ctx.beginPath();
        let any = false;
        for (let i = from; i < to; i++) {
          const f = flights[i];
          if (!f.from || f.carrier !== byCarrier) continue;
          const p = l.project(f.from), q = l.project(f.to);
          if (!p || !q || Math.max(p[0], q[0]) < 0 || Math.min(p[0], q[0]) > view.w || Math.max(p[1], q[1]) < 0 || Math.min(p[1], q[1]) > view.h) continue;
          ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); any = true;
        }
        if (!any) continue;
        // Old flights are blue and faint; the latest are orange and bright.
        ctx.strokeStyle = `rgba(${Math.round(80 + 175 * t)},${Math.round(130 + 20 * t)},${Math.round(230 - 180 * t)},${(0.22 + 0.5 * t * t) * strong})`;
        ctx.setLineDash(byCarrier ? [6, 5] : []); ctx.lineWidth = 1 + 0.6 * t; ctx.stroke();
      }
    }
    ctx.setLineDash([]); ctx.lineWidth = 1;
    if (upTo != null && end > 0) {
      const p = l.project(flights[end - 1].to);
      if (p) { ctx.globalCompositeOperation = "lighter"; ctx.drawImage(sprite("255,170,70", true), p[0] - 22, p[1] - 22, 44, 44); ctx.globalCompositeOperation = "source-over"; }
    }
  }

  function drawSystems(l) {
    const near = 1 - fade(150, 700), base = 5 + 11 * (1 - Math.pow(fade(60, 30000), 0.3));
    hits = [];
    for (const s of systems) {
      if (upTo != null && !((firstSeen.get(s.name) ?? Infinity) < upTo)) continue;
      const p = l.project(s.star_pos);
      if (p && p[0] > -30 && p[0] < view.w + 30 && p[1] > -30 && p[1] < view.h + 30) hits.push({ s, p });
    }
    for (const s of unseen) {
      const place = places.get(s.name.toLowerCase());
      if (s !== picked && !(place && (wanted(place).length || ringed(place)))) continue;
      const p = l.project(s.star_pos);
      if (p && p[0] > -30 && p[0] < view.w + 30 && p[1] > -30 && p[1] < view.h + 30) hits.push({ s, p });
    }
    hits.sort((a, b) => b.p[2] - a.p[2]);
    if (near > 0) {       // how far above or below the plane each one is
      ctx.beginPath();
      for (const { s, p } of hits) {
        if (p[2] > cam.dist * 3) continue;
        const foot = l.project([s.star_pos[0], cam.at[1], s.star_pos[2]]);
        if (foot) { ctx.moveTo(p[0], p[1]); ctx.lineTo(foot[0], foot[1]); ctx.moveTo(foot[0] + 2, foot[1]); ctx.arc(foot[0], foot[1], 2, 0, 6.3); }
      }
      ctx.strokeStyle = `rgba(120,170,220,${0.28 * near})`; ctx.stroke();
    }
    const now = Date.now();
    for (const { s, p } of hits) {
      if (colour === "power") { drawPower(markOf(s, now), p, M.clamp(base * Math.pow(cam.dist / p[2], 0.6) * 1.15, 5, 30)); continue; }
      const r = M.clamp(base * Math.pow(cam.dist / p[2], 0.6) * (1 + (s.score || 0) / 90), 4, 30);
      ctx.drawImage(sprite(s.unseen ? "150,160,190" : colourOf(s), true), p[0] - r, p[1] - r, r * 2, r * 2);
    }
    for (const { s, p } of hits) {      // your squad's faction: the ring fades as the news gets old
      const place = places.get(s.name.toLowerCase());
      if (!place || !ringed(place)) continue;
      const days = (now - Date.parse(place.faction.seen_at)) / 864e5;
      ctx.beginPath(); ctx.arc(p[0], p[1], M.clamp(base * 0.62, 4, 9), 0, 6.3);
      ctx.strokeStyle = `rgba(${VIOLET},${days < 2 ? 1 : days < 7 ? 0.7 : 0.4})`; ctx.lineWidth = 1.6; ctx.setLineDash(days < 7 ? [] : [2.5, 2.5]); ctx.stroke();
    }
    ctx.setLineDash([]); ctx.lineWidth = 1;
  }

  // A little picture of the work, drawn round 0,0 about 10 px across.
  const ICONS = {
    pushes: () => { ctx.moveTo(0, -5); ctx.lineTo(0, 1.5); ctx.moveTo(0, 4.4); ctx.lineTo(0, 5); },
    jobs: () => { ctx.moveTo(-4, -4.5); ctx.lineTo(4, 4.5); ctx.moveTo(4, -4.5); ctx.lineTo(-4, 4.5); ctx.moveTo(-5, 1.5); ctx.lineTo(-1.5, 5); ctx.moveTo(5, 1.5); ctx.lineTo(1.5, 5); },
    open: () => { ctx.moveTo(-4.8, 0); ctx.lineTo(4.8, 0); ctx.moveTo(0, -4.8); ctx.lineTo(0, 4.8); },
    orders: () => { ctx.arc(-1, -1, 3.4, 0, 6.3); ctx.moveTo(1.6, 1.6); ctx.lineTo(5, 5); },
    ready: () => { ctx.moveTo(-4.5, 0); ctx.lineTo(-1.2, 3.6); ctx.lineTo(4.8, -3.8); },
    fight: () => { ctx.arc(0, 0, 3.4, 0, 6.3); for (const [x, y] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { ctx.moveTo(x * 2, y * 2); ctx.lineTo(x * 5.5, y * 5.5); } },
    people: () => { ctx.arc(0, -2.6, 2, 0, 6.3); ctx.moveTo(-4, 5); ctx.quadraticCurveTo(0, -1.8, 4, 5); },
    box: () => { ctx.rect(-4.2, -3.6, 8.4, 7.6); ctx.moveTo(-4.2, -0.6); ctx.lineTo(4.2, -0.6); },
    scan: () => ICONS.orders(),
    note: () => { ctx.rect(-3.4, -4.6, 6.8, 9.2); ctx.moveTo(-1.6, -1.6); ctx.lineTo(1.6, -1.6); ctx.moveTo(-1.6, 1.4); ctx.lineTo(1.6, 1.4); },
  };
  const KIND = { combat: "fight", passenger: "people", exploration: "scan", courier: "note", other: "note", donation: "note" };
  const iconOf = (kind, list) => (kind !== "missions" ? kind : list.every((m) => m.ready) ? "ready" : KIND[(list.find((m) => !m.ready) || list[0]).category] || "box");

  function drawPins(l) {
    pins = [];
    if (upTo != null) return;
    const all = [];
    for (const place of info.places) {
      const kinds = wanted(place); if (!kinds.length) continue;
      const p = l.project(place.star_pos);
      if (p && p[0] > 0 && p[0] < view.w && p[1] > 0 && p[1] < view.h) kinds.forEach((k, i) => all.push({ place, k, i, of: kinds.length, p }));
    }
    const order = Object.keys(PINS), R = 10.5;
    all.sort((a, b) => order.indexOf(a.k) - order.indexOf(b.k) || a.p[2] - b.p[2]);
    for (const { place, k, i, of, p } of all) {
      const x = p[0] + (i - (of - 1) / 2) * 23, y = p[1] - 28, list = place[k], ready = k === "missions" && list.every((m) => m.ready);
      if (pins.some((o) => Math.hypot(o.x - x, o.y - y) < R * 2)) continue;
      pins.push({ x, y, s: byName.get(place.name.toLowerCase()) });
      const rgb = ready ? READY : PINS[k][0];
      ctx.beginPath(); ctx.moveTo(x - 5, y + R - 2); ctx.lineTo(p[0], p[1] - 7); ctx.lineTo(x + 5, y + R - 2); ctx.closePath(); ctx.fillStyle = `rgb(${rgb})`; ctx.fill();
      ctx.beginPath(); ctx.arc(x, y, R, 0, 6.3); ctx.fillStyle = "#0b1120"; ctx.fill(); ctx.strokeStyle = `rgb(${rgb})`; ctx.lineWidth = 1.8; ctx.stroke();
      ctx.save(); ctx.translate(x, y); ctx.lineCap = "round"; ctx.lineWidth = 1.6; ctx.beginPath(); ICONS[iconOf(k, list)](); ctx.stroke(); ctx.restore();
      if (list.length > 1) {
        ctx.beginPath(); ctx.arc(x + 9, y - 8, 6.5, 0, 6.3); ctx.fillStyle = `rgb(${rgb})`; ctx.fill();
        ctx.font = `bold 9px ${MONO}`; ctx.fillStyle = "#0b1120"; ctx.textAlign = "center"; ctx.fillText(list.length > 9 ? "9+" : list.length, x + 9, y - 4.8); ctx.textAlign = "left";
      }
    }
    ctx.lineWidth = 1;
  }

  // Words that won't fit are left out, so the ones that matter go first.
  let taken = [];
  function label(text, x, y, color, font = `11px ${MONO}`, force = false, centre = false) {
    ctx.font = font;
    const w = ctx.measureText(text).width, left = centre ? x - w / 2 : x, box = [left - 3, y - 10, w + 6, 14];
    if (!force && (left < 0 || left + w > view.w || taken.some((b) => box[0] < b[0] + b[2] && box[0] + box[2] > b[0] && box[1] < b[1] + b[3] && box[1] + box[3] > b[1]))) return;
    taken.push(box);
    ctx.lineWidth = 3; ctx.strokeStyle = "rgba(5,8,16,0.85)"; ctx.lineJoin = "round"; ctx.strokeText(text, left, y);
    ctx.fillStyle = color; ctx.fillText(text, left, y); ctx.lineWidth = 1;
  }

  function drawMarks(l) {
    taken = [...document.querySelectorAll("#galaxy-map .gm-over")].map((n) => [n.offsetLeft, n.offsetTop, n.offsetWidth, n.offsetHeight]);
    taken.push(...pins.map((o) => [o.x - 12, o.y - 12, 24, 24]));
    const me = you && you.star_pos && l.project(you.star_pos), hold = carrier && carrier.star_pos && l.project(carrier.star_pos);
    // Docked goes by system name, never by how near the marks land: zoomed out, a few pixels is a thousand LY.
    const docked = me && hold && carrier.system && carrier.system === you.name;
    const named = [];
    if (hold) {
      const r = docked ? 13 : 8;
      ctx.beginPath();
      for (let i = 0; i < 6; i++) { const a = Math.PI / 6 + i * Math.PI / 3; ctx[i ? "lineTo" : "moveTo"](hold[0] + r * Math.cos(a), hold[1] + r * Math.sin(a)); }
      ctx.closePath(); ctx.strokeStyle = "#ffd479"; ctx.lineWidth = 1.6; ctx.stroke(); ctx.lineWidth = 1;
    }
    if (me) {
      ctx.beginPath(); ctx.moveTo(me[0], me[1] - 8); ctx.lineTo(me[0] - 6, me[1] + 6); ctx.lineTo(me[0], me[1] + 2.5); ctx.lineTo(me[0] + 6, me[1] + 6); ctx.closePath();
      ctx.fillStyle = "#00e5ff"; ctx.strokeStyle = "#04222a"; ctx.fill(); ctx.stroke();
      label("YOU · " + (you.name || ""), me[0] + 17, me[1] + 3, "#bff6ff", `bold 11px ${MONO}`, true); named.push(you.name);
    }
    if (hold) {
      const crowded = me && Math.hypot(hold[0] - me[0], hold[1] - me[1]) < 16;
      label((carrier.callsign || "CARRIER") + (carrier.name ? " · " + carrier.name : ""), hold[0] + 17, hold[1] + (crowded ? -11 : 3), "#ffe6a8", `bold 11px ${MONO}`, true);
    }
    for (const h of [picked, hover]) if (h) {
      const p = l.project(h.star_pos); if (!p) continue;
      ctx.beginPath(); ctx.arc(p[0], p[1], h === picked ? 14 : 11, 0, 6.3); ctx.strokeStyle = h === picked ? "#ff8c1a" : "#fff"; ctx.lineWidth = 1.6; ctx.stroke(); ctx.lineWidth = 1;
      if (!named.includes(h.name)) { label(colour === "power" && h.powerplay && h.powerplay.power ? `${h.name} · ${h.powerplay.power}` : h.name, p[0] + 18, p[1] + 4, "#fff", `bold 12px ${MONO}`, h === hover); named.push(h.name); }
    }
    for (const o of pins) if (o.s && !named.includes(o.s.name)) { const p = l.project(o.s.star_pos); label(o.s.name, p[0] + 11, p[1] + 4, "#fff", `bold 11px ${MONO}`); named.push(o.s.name); }
    for (const r of refs) {
      if (!r.big && !show.marks) continue;
      const p = l.project(r.p); if (!p) continue;
      if (r.big) { ctx.globalCompositeOperation = "lighter"; ctx.drawImage(sprite(r.name === "Sol" ? "255,224,0" : "255,190,210", true), p[0] - 15, p[1] - 15, 30, 30); ctx.globalCompositeOperation = "source-over"; }
      else { ctx.save(); ctx.translate(p[0], p[1]); ctx.rotate(Math.PI / 4); ctx.strokeStyle = r.color; ctx.lineWidth = 1.4; ctx.strokeRect(-4, -4, 8, 8); ctx.restore(); }
      if (!named.includes(r.name)) label(r.name, p[0] + 10, p[1] + 4, r.color, r.big ? `bold 11px ${MONO}` : undefined);
      named.push(r.name);
    }
    const a = fade(1500, 7000);
    if (show.regions && a > 0) for (const r of [...regions].sort((x, y) => (been.has(y.name) - been.has(x.name)) || y.size - x.size)) {
      const p = l.project([r.at[0], 0, r.at[1]]);
      if (p && r.size * p[3] > 55) label(r.name.toUpperCase(), p[0], p[1], been.has(r.name) ? `rgba(170,226,240,${0.85 * a})` : `rgba(140,156,190,${0.5 * a})`, `600 10px ${MONO}`, false, true);
    }
    if (cam.dist < 900) {
      const mid = (h) => (h.p[0] - view.w / 2) ** 2 + (h.p[1] - view.h / 2) ** 2;
      for (const { s, p } of hits.filter((h) => h.p[2] < cam.dist * 2.5).sort((x, y) => mid(x) - mid(y)).slice(0, 60)) if (!named.includes(s.name)) label(s.name, p[0] + 10, p[1] + 4, "rgba(198,212,238,0.85)");
    }
  }

  function draw() {
    const l = M.lens(cam, view);
    ctx.setTransform(view.dpr, 0, 0, view.dpr, 0, 0);
    const bg = ctx.createRadialGradient(view.w / 2, view.h / 2, 0, view.w / 2, view.h / 2, Math.max(view.w, view.h) * 0.7);
    bg.addColorStop(0, "#0a1020"); bg.addColorStop(1, "#04060c");
    ctx.fillStyle = bg; ctx.fillRect(0, 0, view.w, view.h);
    GalaxyArt.stars(ctx, view, sky); GalaxyArt.galaxy(ctx, l, view, cam.dist); drawRegions(l);
    const gap = drawPlane(l);
    drawTrail(l); drawSystems(l); drawPins(l); drawMarks(l);
    if (!started) { el("gm-where").textContent = "Reading your journals…"; return; }
    const seen = upTo == null ? systems.length : systems.filter((s) => (firstSeen.get(s.name) ?? Infinity) < upTo).length;
    el("gm-where").textContent = here || "Outside the charted regions";
    el("gm-scale").textContent = `${seen.toLocaleString()} systems${cam.dist < 25000 ? ` · one square is ${gap.toLocaleString()} LY` : ""}`;
  }

  // --- the panels over the map ---
  const ly = (n) => (n == null ? "—" : `${n < 100 ? n.toFixed(1) : Math.round(n).toLocaleString()} LY`);
  function card() {
    const box = el("gm-card"), s = picked;
    box.classList.toggle("hidden", !s);
    if (!s) return;
    const status = s.unseen ? "You haven't been there" : s.first_discovery ? "First discovery" : s.generated_name && s.in_dump !== null ? "Uncharted" : s.cache_only && !s.in_dump ? "Visited, no record here" : "Known";
    const rows = [["Region", s.region], ["From you", ly(distTo(s.star_pos, youPos()))], ["From Sol", ly(s.dist_from_sol)], ["Status", status],
      ["Visits", s.visits || null], ["Last visit", lastSeen.has(s.name) ? lastSeen.get(s.name).slice(0, 10) : null], ["Scanned", s.fully_fss ? "Every body found" : s.honked ? "Honked" : null], ["Score", s.score || null]];
    box.innerHTML = `<div class="gm-card-head"><strong>${esc(s.name)}</strong>${copyBtnHtml(s.name)}<button type="button" class="gm-close" data-gm="close" aria-label="Close">✕</button></div>${waiting(s)}${powerBlock(s)}
      <dl>${rows.filter((r) => r[1] != null).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
      ${(s.poi_kinds || []).length ? `<div class="gm-tags">${s.poi_kinds.map((k) => `<span class="tag">${esc(String(k).replace(/_/g, " "))}</span>`).join("")}</div>` : ""}
      <button type="button" class="btn-link" data-gm="page">Open full page</button>`;
  }

  const WORK = { bond: ["Combat bonds"], bondship: ["Ship bonds"], bondfoot: ["On foot bonds"], bounty: ["Bounties"], fine: ["Fines on you, paid back"],
    warday: ["War days won", "day"], warwin: ["Winning the war", "win"], ore: ["Mined ore", "ton"], haul: ["Cargo", "ton"], spot: ["Good mining spots", "spot"],
    system: ["Systems scanned", "system"], map: ["Bodies mapped", "body"], bio: ["Bio samples", "sample"] };
  function powerBlock(s) {
    const pp = s.powerplay; if (!pp) return "";
    const m = markOf(s, 0), sub = (t) => `<div class="gm-sub">${esc(t)}</div>`, pct = (v) => (v > 0 && v < 0.01 ? "under 1%" : `${Math.round(v * 100)}%`);
    const rgb = m.powers.length ? powerRgb(m.powers[0]) : "150,160,190";
    const title = pp.power ? `${pp.power}${pp.power === info.power ? ", your power" : ""}` : m.kind === "contested" ? "Contested" : m.kind === "moving" ? `${m.powers[0]} is moving in` : "Held by nobody";
    const lines = pp.power ? [pp.state, (pp.reinforced || pp.undermined) && `Reinforced ${(pp.reinforced || 0).toLocaleString()} · Undermined ${(pp.undermined || 0).toLocaleString()}`]
      : pp.race.filter(([, v]) => v > 0).slice(0, 5).map(([name, v]) => `${name}${name === info.power ? " (you)" : ""} ${pct(v)}`);
    return `<div class="gm-job" style="border-color:rgb(${rgb})"><span class="gm-kind" style="color:rgb(${rgb})">Powerplay</span><div>${esc(title)}</div>${lines.filter(Boolean).map(sub).join("")}${sub(`As you saw it ${ctAgo(pp.seen_at)}`)}</div>`;
  }
  // What's waiting at a system, one block for each thing.
  function waiting(s) {
    const p = places.get(s.name.toLowerCase()); if (!p) return "";
    const line = (...bits) => bits.filter(Boolean).map((b) => `<div class="gm-sub">${esc(b)}</div>`).join("");
    const block = (k, title, sub, rgb = PINS[k][0], name = PINS[k][1]) => `<div class="gm-job" style="border-color:rgb(${rgb})"><span class="gm-kind" style="color:rgb(${rgb})">${esc(name)}</span><div>${esc(title)}</div>${sub}</div>`;
    // Pay is a multiple of what you earned, or a price for each.
    const rate = (w) => { const [name, one] = WORK[w.kind] || [w.kind, ""]; return `${name}${w.item ? `: ${w.item}` : ""}${one ? `, ${crShort(w.rate)} CR a ${one}` : ` × ${w.rate}`}`; };
    const about = (x) => [x.side && `Fight for ${x.side}`, x.target && `Against ${x.target}`, ...(x.work ? x.work.map(rate) : [pay(x.rates)]), x.station && `Cash in at ${x.station}`, x.ends_on && `Ends ${x.ends_on}`];
    const pay = (r) => Object.entries(r || {}).map(([k, v]) => `${{ any: "Bonds", ship: "Ship bonds", foot: "On foot bonds" }[k] || k} × ${v}`).join(", ");
    const out = [
      ...p.pushes.map((x) => block("pushes", x.title, line(x.note, [`${x.pilots} in`, x.joined && "you're in", x.ends_on && `ends ${x.ends_on}`].filter(Boolean).join(" · ")))),
      ...p.jobs.map((x) => block("jobs", x.title || x.ref, line(...about(x)))),
      ...p.open.map((x) => block("open", x.title || x.ref, `${line(...about(x))}<a class="gm-take" href="${esc(info.site)}/jobs/${encodeURIComponent(x.id)}" target="_blank" rel="noopener">See job</a>`)),
      ...p.missions.map((x) => block("missions", x.name || "Mission", line(x.ready ? "Done: hand it in here" : misCat(x.category), x.station, [x.reward && `${crShort(x.reward)} CR`, x.expiry && timeLeft(x.expiry)].filter(Boolean).join(" · ")), x.ready ? READY : PINS.missions[0])),
      ...p.orders.map((x) => block("orders", x.needs.map((n) => LH_NEEDS[n] || n).join(", ") || "Anything you have", line(x.note, x.sent_at && "You sent yours"))),
      p.faction && block("faction", p.faction.name, line(`Last seen by your squad ${ctAgo(p.faction.seen_at)}`), VIOLET, "Squad faction"),
    ].filter(Boolean).join("");
    return `${out}<div class="gm-go">${p.pushes.length || p.jobs.length || p.open.length || p.orders.length || p.faction ? `<button type="button" class="btn-link" data-gm="lighthouse">Lighthouse</button>` : ""}${p.missions.length ? `<button type="button" class="btn-link" data-gm="missions">Missions</button>` : ""}</div>`;
  }
  function timeLeft(at) { const h = (Date.parse(at) - Date.now()) / 36e5; return h <= 0 ? "expired" : h < 1 ? "under 1 h left" : h < 48 ? `${Math.floor(h)} h left` : `${Math.floor(h / 24)} days left`; }

  // Places with work whose position nobody here knows.
  function bar() {
    const n = info.missing.length, box = el("gm-missing"), few = info.missing.slice(0, 12).join(", ") + (n > 12 ? "…" : "");
    const more = show.missions ? info.hidden_jobs : 0;
    box.classList.toggle("hidden", !n && !said && !more);
    box.innerHTML = `${n ? `<span title="${esc(few)}">${n} system${n === 1 ? "" : "s"} with no known position</span><button type="button" data-gm="find"${looking ? " disabled" : ""} title="Sends the system names to EDSM, a public star database. Nothing about you or your squad.">${looking ? "Asking EDSM…" : info.asked === n ? "Ask EDSM again" : "Find on EDSM"}</button>` : ""}${said ? `<span role="status">${esc(said)}</span>` : ""}${more ? `<span title="The client shows the system once you are let in"><a href="${esc(info.site)}/jobs" target="_blank" rel="noopener">${more} more open job${more === 1 ? "" : "s"}</a> with a hidden system</span>` : ""}`;
  }

  function timeline() {
    const bar = el("gm-time"), n = flights.length, i = Math.floor(upTo ?? n);
    el("gm-foot").classList.toggle("hidden", !n);
    bar.max = n; bar.value = i;
    bar.setAttribute("aria-valuetext", i ? flights[i - 1].at.slice(0, 10) : "start");
    el("gm-play").textContent = playing ? "❚❚" : "▶";
    el("gm-play").setAttribute("aria-label", playing ? "Pause" : "Replay your travels");
    el("gm-date").textContent = !n ? "" : upTo == null ? "All your travels" : i ? flights[i - 1].at.slice(0, 10) : "The start";
  }

  // Search: your systems, landmarks and regions.
  function find(q) {
    q = q.trim().toLowerCase();
    if (!q) return [];
    const all = [...refs.map((r) => ({ name: r.name, kind: "Landmark", go: () => { picked = byName.get(r.name.toLowerCase()) || null; card(); flyTo(r.p, r.name === "Sagittarius A*" ? 9000 : CLOSE); } })),
      ...regions.map((r) => ({ name: r.name, kind: been.has(r.name) ? "Region" : "Region, not visited", go: () => { picked = null; card(); flyTo([r.at[0], 0, r.at[1]], r.size * 1.7); } })),
      ...unseen.map((s) => ({ name: s.name, kind: "Not visited", go: () => pick(s) })),
      ...systems.map((s) => ({ name: s.name, kind: "System", go: () => pick(s) }))];
    const seen = new Set(), rank = (n) => (n === q ? 0 : n.startsWith(q) ? 1 : n.includes(q) ? 2 : 3);
    return all.map((o) => ({ ...o, at: rank(o.name.toLowerCase()) })).filter((o) => o.at < 3).sort((a, b) => a.at - b.at || a.name.localeCompare(b.name, "en", { numeric: true }))
      .filter((o) => { const k = o.name.toLowerCase(); return !seen.has(k) && seen.add(k); }).slice(0, 8);
  }
  let found = [];
  function suggest() {
    const input = el("gm-search"), list = el("gm-found");
    found = find(input.value); option = found.length ? M.clamp(option, 0, found.length - 1) : -1;
    list.innerHTML = found.length ? found.map((o, i) => `<li role="option" id="gm-opt-${i}" data-gmopt="${i}" aria-selected="${i === option}">${esc(o.name)}<span>${esc(o.kind)}</span></li>`).join("")
      : input.value.trim() ? `<li class="gm-none">You haven't been there yet.</li>` : "";
    list.classList.toggle("hidden", !list.innerHTML);
    input.setAttribute("aria-expanded", String(found.length > 0));
    if (option >= 0) input.setAttribute("aria-activedescendant", `gm-opt-${option}`); else input.removeAttribute("aria-activedescendant");
  }
  function choose(i) {
    const o = found[i]; if (!o) return;
    el("gm-search").value = ""; option = -1; suggest(); el("gm-search").blur(); o.go();
  }

  function paint() {      // the buttons, as they stand
    el("gm-colour").value = colour;
    document.querySelectorAll("[data-gmshow]").forEach((b) => b.setAttribute("aria-pressed", String(show[b.dataset.gmshow])));
    el("gm-legend").innerHTML = (colour === "power" ? powerLegend() : "") + [...LEGEND[colour].map(([rgb, name]) => `<span><i style="background:rgb(${rgb})"></i>${esc(name)}</span>`),
      ...extras().map(([, , rgb, name]) => `<span><i class="gm-hollow" style="border-color:rgb(${rgb})"></i>${esc(name)}</span>`)].join("");
    document.querySelector('[data-gmgo="work"]').classList.toggle("hidden", !info.places.length);
    document.querySelector('[data-gmshow="squad"]').classList.toggle("hidden", !info.connected);
    bar();
    document.querySelector('[data-gmgo="you"]').disabled = !(you && you.star_pos);
    document.querySelector('[data-gmgo="carrier"]').disabled = !(carrier && carrier.star_pos);
  }

  function resize() {
    const r = el("galaxy-map").getBoundingClientRect();
    if (!r.width) return;
    view = { w: r.width, h: r.height, dpr: window.devicePixelRatio || 1 };
    el("gm-card").style.top = `${document.querySelector(".gm-bar").offsetHeight + 20}px`;
    cv.width = Math.round(view.w * view.dpr); cv.height = Math.round(view.h * view.dpr);
    wake();
  }

  function under(e) {
    const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    const pin = pins.find((o) => o.s && Math.hypot(o.x - x, o.y - y) < 12); if (pin) return pin.s;
    let best = null, near = 13 * 13;
    for (const { s, p } of hits) { const d = (p[0] - x) ** 2 + (p[1] - y) ** 2; if (d <= near) { near = d; best = s; } }
    return best;
  }

  function wire() {
    cv = el("galaxy-canvas"); ctx = cv.getContext("2d");
    sky = GalaxyArt.sky();
    colour = LEGEND[store.get("map_colour")] ? store.get("map_colour") : "status";
    for (const k of Object.keys(show)) show[k] = store.get("map_" + k, "1") === "1";

    cv.addEventListener("pointerdown", (e) => {
      stop(); cv.focus({ preventScroll: true });
      drag = { x: e.clientX, y: e.clientY, moved: 0, how: e.button === 2 ? "turn" : e.button === 1 || e.shiftKey ? "height" : "slide" };
      if (e.button === 1) e.preventDefault();
      cv.setPointerCapture(e.pointerId); cv.classList.add("dragging");
    });
    cv.addEventListener("pointermove", (e) => {
      if (!drag) { const s = under(e); if (s !== hover) { hover = s; cv.style.cursor = s ? "pointer" : ""; wake(); } return; }
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.x = e.clientX; drag.y = e.clientY; drag.moved += Math.abs(dx) + Math.abs(dy);
      if (drag.moved < 4) return;
      hover = null;
      if (drag.how === "turn") M.turn(cam, -dx * 0.006, -dy * 0.006);
      else if (drag.how === "height") cam.at[1] += dy * cam.dist / M.focal(view);
      else M.slide(cam, view, dx, dy);
      wake();
    });
    const end = (e) => {
      const click = e.type === "pointerup" && drag && drag.moved < 4 && drag.how === "slide";
      drag = null; cv.classList.remove("dragging");
      if (!click) return;
      const s = under(e);
      if (s) pick(s); else { picked = null; card(); wake(); }
    };
    cv.addEventListener("pointerup", end); cv.addEventListener("pointercancel", end);
    cv.addEventListener("pointerleave", () => { if (hover && !drag) { hover = null; wake(); } });
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    cv.addEventListener("wheel", (e) => {
      e.preventDefault(); stop();
      want = M.clamp(want * Math.exp(M.clamp(e.deltaY * (e.deltaMode ? 30 : 1), -240, 240) * 0.0022), M.MIN, M.MAX); wake();
    }, { passive: false });

    const typing = (e) => /^(input|select|textarea)$/i.test(e.target.tagName) && e.target.type !== "range";
    window.addEventListener("keydown", (e) => {
      if (activeTab !== "map" || typing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "escape" && picked && el("system-modal").classList.contains("hidden")) { picked = null; card(); wake(); return; }
      if (k.length !== 1 || !"wasdqertfgzx".includes(k)) return;
      e.preventDefault(); stop(); keys.add(k); wake();
    });
    window.addEventListener("keyup", (e) => keys.delete(e.key.toLowerCase()));
    window.addEventListener("blur", () => keys.clear());

    const input = el("gm-search");
    input.addEventListener("input", () => { option = 0; suggest(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") choose(option);
      else if (e.key === "Escape") { input.value = ""; suggest(); input.blur(); }
      else if (e.key === "ArrowDown" || e.key === "ArrowUp") { option += e.key === "ArrowDown" ? 1 : -1; suggest(); } else return;
      e.preventDefault();
    });
    input.addEventListener("blur", () => setTimeout(() => el("gm-found").classList.add("hidden"), 150));
    input.addEventListener("focus", suggest);
    el("gm-found").addEventListener("pointerdown", (e) => { const li = e.target.closest("[data-gmopt]"); if (li) { e.preventDefault(); choose(Number(li.dataset.gmopt)); } });

    el("galaxy-map").addEventListener("click", (e) => {
      const go = e.target.closest("[data-gmgo]"), angle = e.target.closest("[data-gmview]"), layer = e.target.closest("[data-gmshow]"), act = e.target.closest("[data-gm]"), power = e.target.closest("[data-gmpower]");
      if (power) {
        const name = power.dataset.gmpower;
        only = only === name ? null : name; paint(); wake();
        const again = [...document.querySelectorAll("[data-gmpower]")].find((b) => b.dataset.gmpower === name); if (again) again.focus();
        return;
      }
      if (go) {
        const to = go.dataset.gmgo, near = (p, name) => { const s = byName.get((name || "").toLowerCase()); if (s) pick(s); else flyTo(p, CLOSE); };
        if (to === "all" || to === "core") { picked = null; card(); }
        if (to === "all") everything();
        else if (to === "work") squadView();
        else if (to === "core") flyTo(CORE, 14000);
        else if (to === "sol") near(SOL, "Sol");
        else if (to === "you" && you) near(you.star_pos, you.name);
        else if (to === "carrier" && carrier) near(carrier.star_pos, carrier.system);
      } else if (angle) flyTo(cam.at, want, { yaw: 0, tilt: VIEWS[angle.dataset.gmview] });
      else if (layer) { const k = layer.dataset.gmshow; show[k] = !show[k]; store.set("map_" + k, show[k] ? "1" : "0"); paint(); wake(); }
      else if (act) { const what = act.dataset.gm; if (what === "page") showSystem(picked.name); else if (what === "find") lookUp(); else if (what === "lighthouse" || what === "missions") switchTab(what); else { picked = null; card(); wake(); } }
    });
    el("gm-colour").addEventListener("change", (e) => { colour = e.target.value; store.set("map_colour", colour); paint(); wake(); });
    el("gm-play").addEventListener("click", () => { playing = !playing; if (playing && upTo == null) upTo = 0; timeline(); wake(); });
    el("gm-time").addEventListener("input", (e) => { const v = Number(e.target.value); playing = false; upTo = v >= flights.length ? null : v; timeline(); wake(); });
    new ResizeObserver(resize).observe(el("galaxy-map"));
  }

  // Called when the tab opens and whenever the journals change. Your view is kept.
  async function open() {
    if (!cv) { wire(); resize(); }
    await load();
    paint(); card(); timeline(); resize();
    if (!started && view.w) {
      started = true;
      // Opens where you are, like the map in the game. Everything, when the journals don't say.
      if (you && you.star_pos) cam = { ...cam, at: you.star_pos.slice(), dist: CLOSE * 5 };
      else cam = M.fit(cam, view, [...systems.map((s) => s.star_pos), SOL, CORE]);
      want = cam.dist;
    }
    wake();
  }
  return { open, state: () => ({ cam, want, view, picked, hover, here, flying: !!fly, systems, flights, upTo, hits, pins, info }), draw };
})();
