// The Raxxla story: a film played over the real galaxy, with your flights in it.
//
// Every frame is worked out from the chapter and the time alone, so it can be
// paused, dragged and replayed. The first chart is the 1984 game's own
// (elite84.js), laid flat where those systems are today. What's told comes from
// the 1984 novella and the game's Codex, in our own words, and says which.
const StoryMath = (() => {
  const M = GalaxyMath, LAVE = [75.75, 48.75, 70.75], MOVE = 3200;
  const clamp = M.clamp, ease = (t) => { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); };
  // Where the 1984 chart puts a world, laid over today's galaxy with Lave on Lave.
  const onChart = (s) => [LAVE[0] + (s.x - 20) * 0.4, LAVE[1], LAVE[2] - (s.y - 173) * 0.2];
  const length = (chapter) => chapter.scenes.reduce((sum, s) => sum + s.ms, 0);

  // Which scene is on at a time, how long it's been on, and how far through it is.
  function scene(chapter, time) {
    let from = 0;
    for (let i = 0; i < chapter.scenes.length; i++) {
      const s = chapter.scenes[i];
      if (time < from + s.ms || i === chapter.scenes.length - 1) return { i, s, from, in: clamp(time - from, 0, s.ms), part: clamp((time - from) / s.ms, 0, 1) };
      from += s.ms;
    }
  }
  // A shot says how much it wants in view, in LY across and deep, so it fits any window.
  function shot(s, view) {
    const f = M.focal(view), [wide, deep] = s.span;
    return { at: s.at, dist: Math.max(wide * f / (view.w * 0.86), deep * f / (view.h * 0.62)), yaw: s.yaw || 0, tilt: s.tilt || 0 };
  }
  function camera(chapter, time, view, cut) {
    const { i, s, in: on } = scene(chapter, time), to = shot(s, view), from = i ? shot(chapter.scenes[i - 1], view) : to;
    const t = cut ? 1 : ease(on / Math.min(MOVE, s.ms)), lead = 1 - Math.pow(1 - t, 2.2);
    const far = Math.hypot(...to.at.map((v, k) => v - from.at[k])), hop = clamp(far / Math.max(from.dist, to.dist) - 0.6, 0, 4);
    const drift = (k) => (cut || !chapter.scenes[k].drift ? 0 : chapter.scenes[k].drift);
    // The slow turn of the last shot carries on from where it had got to.
    const was = i ? from.yaw + drift(i - 1) * chapter.scenes[i - 1].ms / 1000 : to.yaw, now = to.yaw + drift(i) * on / 1000;
    return { at: from.at.map((v, k) => v + (to.at[k] - v) * lead), dist: Math.exp(Math.log(from.dist) + Math.log(to.dist / from.dist) * t) * (1 + hop * Math.sin(Math.PI * t) * 0.5),
      yaw: was + (now - was) * t, tilt: from.tilt + (to.tilt - from.tilt) * t };
  }
  return { LAVE, MOVE, ease, onChart, length, scene, shot, camera };
})();

const RaxxlaStory = (() => {
  const S = StoryMath, M = GalaxyMath, el = (id) => document.getElementById(id), calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  const FONT = "ui-monospace, monospace", INK = "255,217,160", HOT = "255,140,26", CYAN = "77,208,225";
  const CHART = S.onChart({ x: 128, y: 128 }), WIDE = [108, 56], GALAXY = { at: [0, 0, 17000], span: [84000, 62000], tilt: 0.75 };
  const TAU = [-0.375, -11.40625, -3.5], SHIN = [55.71875, 17.59375, 27.15625], TIONISLA = [82.25, 48.75, 68.15625];
  let cv, ctx, view = { w: 0, h: 0, dpr: 1 }, info = { old_worlds: [], codex: [], moons: [] }, flights = [], sky = [], worlds = [];
  let chapters = [], c = 0, time = 0, playing = false, ended = false, covered = true, raf = 0, before = 0, told = "";

  // --- what it says ---
  const say = (n) => n.toLocaleString();
  function moonShot() {
    const m = info.moons; if (!m.length) return { at: [0, 0, 0], span: [900, 700], tilt: 0.8 };
    const mid = (k) => { const v = m.map((o) => o.star_pos[k]).sort((a, b) => a - b); return [v[Math.floor(v.length * 0.05)], v[Math.ceil(v.length * 0.95) - 1]]; };
    const [x, z] = [mid(0), mid(2)];
    return { at: [(x[0] + x[1]) / 2, 0, (z[0] + z[1]) / 2], span: [Math.max(300, (x[1] - x[0]) * 1.3), Math.max(300, (z[1] - z[0]) * 1.3)], tilt: 0.7 };
  }
  function write() {
    const n = info.moons.length;
    chapters = [
      { name: "1984", from: "The Dark Wheel, the novella that came with Elite in 1984, and the game's own star chart.", scenes: [
        { ms: 10000, at: CHART, span: WIDE, chart: 1, plot: 1, say: "1984. A game called Elite packs eight galaxies into a home computer, 256 worlds in each. They all grow from three numbers." },
        { ms: 8500, at: S.LAVE, span: [30, 20], chart: 1, mark: ["Lave"], say: "In the box is a short book, The Dark Wheel by Robert Holdstock. Jason Ryder, a trader, leaves Lave with his son Alex." },
        { ms: 7500, at: [74.2, 48.75, 69.5], span: [15, 10], chart: 1, mark: ["Lave", "Leesti"], way: ["Lave", "Leesti"], ship: 1, say: "On the run to Leesti, a pirate in a Cobra tears their ship apart." },
        { ms: 7500, at: [74.2, 48.75, 69.5], span: [8, 6], chart: 1, word: 1, say: "Jason gets Alex into an escape pod. He has time for one last word." },
        { ms: 9500, at: CHART, span: WIDE, chart: 1, say: "His old friend Rafe Zetter explains. Jason was in the Dark Wheel. And Raxxla is a ghost world, with a gateway to other universes." },
        { ms: 8000, at: TIONISLA, span: [16, 11], chart: 1, mark: ["Tionisla"], say: "In the graveyard in orbit at Tionisla, Alex steals a Cobra out of a tomb and goes after the killer." },
        { ms: 9500, at: [79, 50, 69], span: [52, 40], tilt: 0.95, yaw: 0.35, drift: 0.02, chart: 1, melt: 1, say: "Thirty years later the galaxy is built again, at full size. The old worlds are in it." },
        { ms: 9500, at: [75, 48.75, 70.6], span: [18, 9], tilt: 1.3, yaw: 0.6, drift: 0.035, chart: 1, real: 1, mark: ["Lave", "Diso", "Leesti", "Zaonce", "Reorte", "Tionisla", "Riedquat", "Uszaa", "Orrere", "Orerve"], say: "Ten of them hardly moved: within 2 LY of their place on the old chart, and still on one flat sheet." },
        { ms: 9000, ...GALAXY, drift: 0.02, flights: 1, say: "Around them there are now 400 billion systems. One of them may be Raxxla." } ] },
      { name: "The Dark Wheel", from: "The Codex in Elite Dangerous, in our words.", scenes: [
        { ms: 7500, ...GALAXY, yaw: -0.3, drift: 0.02, flights: 1, say: "In Elite Dangerous the story is a legend, and the Codex keeps what's left of it." },
        { ms: 9000, at: TAU, span: [44, 30], tilt: 0.9, drift: 0.03, spot: "Tau Ceti", say: "Tau Ceti, 2296. The journal of Art Tornqvist, a ship's mechanic, holds the oldest mention of Raxxla anyone has found." },
        { ms: 8500, at: TAU, span: [16, 11], tilt: 0.7, yaw: 0.3, drift: 0.03, spot: "Tau Ceti", say: "Cora came home drunk with a map to pirate treasure. And after that, why not go and find Raxxla too?" },
        { ms: 8500, at: [20, 0, 20], span: [420, 300], tilt: 0.8, yaw: 0.6, drift: 0.03, flights: 1, say: "The Dark Wheel never stopped looking: explorers and treasure hunters, said to be as old as star travel itself." },
        { ms: 10500, at: [20, 0, 20], span: [420, 300], tilt: 0.8, yaw: 0.6, station: 1, say: "Lyta Crane, who collects these stories, says they met in an old ring-shaped station. A ring, so a wheel. Running on almost no power, so dark." },
        { ms: 9000, at: [20, 0, 20], span: [420, 300], tilt: 0.8, yaw: 0.6, station: 2, say: "It circled the eighth moon of a gas giant. Which one, the Codex doesn't say. Nobody has ever found it." },
        { ms: 9500, at: SHIN, span: [40, 28], tilt: 0.9, drift: 0.03, spot: "Shinrarta Dezhra", say: "3300. A group calling itself the Dark Wheel appears at Shinrarta Dezhra, and only Elite pilots get in. The real ones? The Codex can't tell." },
        { ms: 9500, ...moonShot(), drift: 0.03, flights: 1, moons: 1, say: n ? `You have scanned ${say(n)} eighth moon${n === 1 ? "" : "s"} of gas giants. A dark station would be easy to fly past.` : "Every gas giant with eight moons is a place to look." } ] },
    ];
  }

  // --- drawing ---
  const on = (from, to, t) => S.ease((t - from) / (to - from));
  function text(words, x, y, rgb, a, font, centre) {
    ctx.globalAlpha = a; ctx.font = font || `12px ${FONT}`; ctx.textAlign = centre ? "center" : "left"; ctx.lineWidth = 3; ctx.lineJoin = "round";
    ctx.strokeStyle = "rgba(5,8,16,0.85)"; ctx.strokeText(words, x, y); ctx.fillStyle = `rgb(${rgb})`; ctx.fillText(words, x, y);
    ctx.textAlign = "left"; ctx.lineWidth = 1; ctx.globalAlpha = 1;
  }
  function glow(p, r, rgb, a) { ctx.globalCompositeOperation = "lighter"; ctx.globalAlpha = a; ctx.drawImage(GalaxyArt.sprite(rgb, true), p[0] - r, p[1] - r, r * 2, r * 2); ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over"; }

  function drawFlights(l, a) {
    ctx.beginPath();
    for (const f of flights) {
      if (!f.from) continue;
      const p = l.project(f.from), q = l.project(f.to);
      if (!p || !q || Math.max(p[0], q[0]) < 0 || Math.min(p[0], q[0]) > view.w || Math.max(p[1], q[1]) < 0 || Math.min(p[1], q[1]) > view.h) continue;
      ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]);
    }
    ctx.strokeStyle = `rgba(${HOT},${0.5 * a})`; ctx.stroke();
  }

  // The 1984 chart, and the worlds sliding from it to where they are now.
  function drawChart(l, s, t, dist) {
    const melt = s.real ? 1 : s.melt ? on(0.3, 0.85, t) : 0, plot = s.plot ? Math.min(1, t * 1.9) : 1, corner = (x, y) => S.onChart({ x, y });
    const edge = [[0, 0], [256, 0], [256, 256], [0, 256]].map(([x, y]) => l.project(corner(x, y)));
    if (melt < 1 && edge.every(Boolean)) {
      ctx.globalAlpha = 0.6 * (1 - melt); ctx.strokeStyle = `rgb(${INK})`; ctx.beginPath(); edge.forEach((p, k) => ctx[k ? "lineTo" : "moveTo"](p[0], p[1])); ctx.closePath(); ctx.stroke(); ctx.globalAlpha = 1;
      if (s.plot) {
        text("GALACTIC CHART 1", (edge[0][0] + edge[1][0]) / 2, edge[0][1] - 14, INK, 1, `600 14px ${FONT}`, true);
        const typed = Elite84.SEEDS.map((v) => v.toString(16).toUpperCase().padStart(4, "0")).join("  ");
        text(typed.slice(0, Math.floor(t * 60)), (edge[0][0] + edge[1][0]) / 2, edge[2][1] + 24, HOT, 1, `600 15px ${FONT}`, true);
      }
    }
    if (melt > 0) {      // the sheet they still lie on
      ctx.beginPath();
      for (let i = -6; i <= 6; i++) for (const line of [[[i * 4, -24], [i * 4, 24]], [[-24, i * 4], [24, i * 4]]]) {
        const [p, q] = M.clip(line.map(([x, z]) => l.eye([S.LAVE[0] + x, S.LAVE[1], S.LAVE[2] + z])), l.near).map(l.flat); if (q) { ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); }
      }
      ctx.strokeStyle = `rgba(${HOT},${(s.real ? 0.32 : 0.16) * melt})`; ctx.stroke();
    }
    const spots = new Map(), size = M.clamp(Math.sqrt(l.f / dist), 2.4, 7);
    for (const w of worlds) {
      if (w.i / 256 > plot) break;
      const home = w.now ? w.at.map((v, k) => v + (w.now[k] - v) * melt) : w.at, p = l.project(home), a = w.now ? 1 : 1 - melt;
      if (!p || a <= 0) continue;
      spots.set(w.name, p);
      if (melt > 0.5 && w.now) { const foot = l.project([home[0], S.LAVE[1], home[2]]); if (foot) { ctx.strokeStyle = `rgba(${CYAN},${s.real ? 0.14 : 0.35})`; ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(foot[0], foot[1]); ctx.stroke(); } }
      if (melt > 0 && w.now) glow(p, 6 + 7 * melt, "255,214,150", s.real && !s.mark.includes(w.name) ? 0.35 : melt);
      if (melt < 1) { ctx.globalAlpha = a; ctx.fillStyle = `rgb(${INK})`; ctx.fillRect(p[0] - size / 2, p[1] - size / 2, size, size); ctx.globalAlpha = 1; }
      if (s.plot && plot < 1 && w.i / 256 > plot - 0.03) glow(p, 14, "255,190,110", 0.9);
    }
    if (s.way) {
      const [p, q] = s.way.map((k) => spots.get(k)), far = on(0.05, 0.55, t);
      if (p && q) { ctx.setLineDash([4, 4]); ctx.strokeStyle = `rgb(${HOT})`; ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(p[0] + (q[0] - p[0]) * far, p[1] + (q[1] - p[1]) * far); ctx.stroke(); ctx.setLineDash([]); }
    }
    const taken = [];
    for (const name of s.mark || []) {
      const p = spots.get(name); if (!p) continue;
      const a = on(0.2, 0.4, t), y = p[1] + 5 + (taken.filter((o) => Math.abs(o[0] - p[0]) < 90 && Math.abs(o[1] - p[1]) < 15).length ? 18 : 0); taken.push([p[0], y]);
      ctx.globalAlpha = a; ctx.strokeStyle = `rgb(${HOT})`; ctx.beginPath(); ctx.arc(p[0], p[1], 11, 0, 6.3); ctx.stroke(); text(name, p[0] + 17, y, "255,255,255", a, `bold 13px ${FONT}`);
    }
  }

  // Line drawings, turned in the round like the ships of 1984.
  function wire(points, lines, x, y, size, turn, tip, rgb, a) {
    const at = points.map(([px, py, pz]) => {
      const [cx, sx, cy, sy] = [Math.cos(tip), Math.sin(tip), Math.cos(turn), Math.sin(turn)], u = px * cy + pz * sy, w = pz * cy - px * sy, v = py * cx - w * sx, d = 4 / (4 + py * sx + w * cx);
      return [x + u * size * d, y - v * size * d];
    });
    ctx.globalAlpha = a; ctx.strokeStyle = `rgb(${rgb})`; ctx.lineWidth = 1.5; ctx.beginPath();
    for (const [p, q] of lines) { ctx.moveTo(at[p][0], at[p][1]); ctx.lineTo(at[q][0], at[q][1]); }
    ctx.stroke(); ctx.lineWidth = 1; ctx.globalAlpha = 1;
  }
  const HULL = [[-0.3, 0, 0.8], [0.3, 0, 0.8], [0, 0.28, 0.2], [-1.2, -0.03, -0.35], [1.2, -0.03, -0.35], [-0.85, 0.17, -0.45], [0.85, 0.17, -0.45], [0, 0.28, -0.45], [-0.3, -0.26, -0.45], [0.3, -0.26, -0.45]];
  const RIBS = [[0, 1], [0, 2], [1, 2], [0, 3], [1, 4], [2, 5], [2, 6], [2, 7], [3, 5], [4, 6], [5, 7], [6, 7], [3, 8], [4, 9], [8, 9], [0, 8], [1, 9], [0, 5], [1, 6]];
  const RING = [], SPOKES = [];
  for (let i = 0; i < 24; i++) for (let k = 0; k < 6; k++) {
    const a = i * Math.PI / 12, b = k * Math.PI / 3, r = 1 + 0.2 * Math.cos(b);
    RING.push([r * Math.cos(a), 0.2 * Math.sin(b), r * Math.sin(a)]);
    SPOKES.push([i * 6 + k, ((i + 1) % 24) * 6 + k]); if (i % 2 === 0) SPOKES.push([i * 6 + k, i * 6 + (k + 1) % 6]);
  }

  function drawShip(s, t, ms) {
    const small = Math.min(view.w, view.h), x = view.w * (0.86 - 0.18 * S.ease(t)), y = view.h * 0.33;
    wire(HULL, RIBS, x, y, small * (0.07 + 0.08 * t), 2.75 + Math.sin(ms / 1500) * 0.5, 0.75, INK, on(0.02, 0.15, t));
    if (t > 0.45 && t < 0.85 && !calm.matches) for (const off of [-1, 1]) {      // its lasers
      if (Math.floor(ms / 140) % 2) continue;
      ctx.strokeStyle = `rgb(${HOT})`; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(x + off * 5, y); ctx.lineTo(view.w * 0.3, view.h * 0.62); ctx.stroke(); ctx.lineWidth = 1;
    }
    if (t > 0.8) glow([view.w * 0.3, view.h * 0.62], small * 0.5 * on(0.8, 1, t), "255,150,70", 1 - on(0.86, 1, t));
  }
  function drawWord(t) {
    ctx.fillStyle = `rgba(3,5,10,${0.75 * on(0, 0.3, t)})`; ctx.fillRect(0, 0, view.w, view.h);
    const size = Math.min(view.w * 0.13, 130), gap = size * 0.98;
    [..."RAXXLA"].forEach((ch, i) => {
      const a = on(0.25 + i * 0.07, 0.42 + i * 0.07, t); if (!a) return;
      const x = view.w / 2 + (i - 2.5) * gap, y = view.h * 0.45 + size * 0.35;
      ctx.globalAlpha = a * 0.5; ctx.globalCompositeOperation = "lighter"; ctx.drawImage(GalaxyArt.sprite(HOT, false), x - size, y - size * 1.35, size * 2, size * 2); ctx.globalCompositeOperation = "source-over";
      text(ch, x, y, "255,196,120", a, `700 ${Math.round(size)}px ${FONT}`, true);
    });
  }
  // A gas giant and its moons, with the ring by the eighth.
  function drawStation(s, t, ms) {
    const a = s.station === 1 ? on(0.02, 0.2, t) : 1, close = s.station === 1 ? 1 : 1 - on(0, 0.35, t), small = Math.min(view.w, view.h);
    ctx.fillStyle = `rgba(4,6,12,${0.9 * a})`; ctx.fillRect(0, 0, view.w, view.h); GalaxyArt.stars(ctx, view, sky);
    const R = small * (0.2 + 0.5 * close), gx = view.w * (0.26 - 0.16 * close), gy = view.h * (0.4 + 0.1 * close);
    ctx.save(); ctx.globalAlpha = a; ctx.beginPath(); ctx.arc(gx, gy, R, 0, 6.3); ctx.clip();
    for (let i = 0; i < 26; i++) { const v = Math.sin(i * 2.3) * 0.5 + Math.sin(i * 0.9) * 0.5; ctx.fillStyle = `rgb(${176 + 40 * v},${116 + 34 * v},${70 + 24 * v})`; ctx.fillRect(gx - R, gy - R + i * R / 13, R * 2, R / 13 + 1); }
    const dark = ctx.createRadialGradient(gx - R * 0.45, gy - R * 0.4, R * 0.2, gx, gy, R * 1.05); dark.addColorStop(0, "rgba(4,6,12,0)"); dark.addColorStop(0.6, "rgba(4,6,12,0.45)"); dark.addColorStop(1, "rgba(4,6,12,0.96)");
    ctx.fillStyle = dark; ctx.fillRect(gx - R, gy - R, R * 2, R * 2); ctx.restore();
    let eighth;
    for (let i = 1; i <= 8; i++) {
      const orbit = R * (1.18 + 0.2 * i), turn = i === 8 ? 0.12 : i * 2.1 + ms / (2500 + 900 * i), flat = 0.26, x = gx + orbit * Math.cos(turn), y = gy + orbit * flat * Math.sin(turn);
      ctx.globalAlpha = a * (0.3 * (1 - close) + 0.08); ctx.strokeStyle = `rgb(${INK})`; ctx.beginPath(); ctx.ellipse(gx, gy, orbit, orbit * flat, 0, 0, 6.3); ctx.stroke();
      if (Math.sin(turn) < 0 && Math.abs(x - gx) < R) continue;
      const r = i === 8 ? small * (0.014 + 0.05 * close) : small * 0.009 * (1 + (i % 3) * 0.4);
      const shade = ctx.createRadialGradient(x - r * 0.4, y - r * 0.4, 0, x, y, r); shade.addColorStop(0, i === 8 ? "#cfd8ea" : "#9aa4b8"); shade.addColorStop(1, "#161b28");
      ctx.globalAlpha = a; ctx.fillStyle = shade; ctx.beginPath(); ctx.arc(x, y, r, 0, 6.3); ctx.fill();
      if (i === 8) eighth = [x, y]; else if (close < 0.5) text(String(i), x, y - r - 6, INK, 0.7 * (1 - close), null, true);
    }
    ctx.globalAlpha = 1;
    const [x, y] = eighth, size = small * (0.02 + 0.13 * close), flicker = 0.75 + 0.2 * Math.sin(ms / 310) * Math.sin(ms / 97), lit = s.station === 1 ? on(0.2, 0.45, t) : 1 - 0.75 * on(0.45, 0.9, t);
    const rx = x + small * 0.24 * close + 12 * (1 - close), ry = y - small * 0.13 * close - 10 * (1 - close);
    wire(RING, SPOKES, Math.min(rx, view.w - size * 1.3), ry, size, ms / 5200, 0.62, HOT, a * lit * (calm.matches ? 0.8 : flicker));
    if (close < 0.5) { ctx.globalAlpha = 1 - close * 2; ctx.strokeStyle = `rgb(${HOT})`; ctx.beginPath(); ctx.arc(x, y, 26, 0, 6.3); ctx.stroke(); text("8", x, y - 34, HOT, 1 - close * 2, `bold 15px ${FONT}`, true); }
  }
  function drawSpot(l, name, pos, ms) {
    const p = l.project(pos); if (!p) return;
    glow(p, 26, "255,196,120", 1);
    if (!calm.matches) for (let i = 0; i < 2; i++) { const k = (ms / 2400 + i / 2) % 1; ctx.globalAlpha = 1 - k; ctx.strokeStyle = `rgb(${HOT})`; ctx.beginPath(); ctx.arc(p[0], p[1], 10 + 50 * k, 0, 6.3); ctx.stroke(); }
    text(name, p[0] + 20, p[1] + 5, "255,255,255", 1, `bold 15px ${FONT}`);
  }

  // Behind the title: the galaxy, and everywhere you've flown.
  function cover() {
    const cam = S.shot({ ...GALAXY, yaw: 0.25 }, view), l = M.lens(cam, view);
    ctx.setTransform(view.dpr, 0, 0, view.dpr, 0, 0); ctx.fillStyle = "#05070d"; ctx.fillRect(0, 0, view.w, view.h);
    GalaxyArt.stars(ctx, view, sky); GalaxyArt.galaxy(ctx, l, view, cam.dist); drawFlights(l, 1);
  }
  function draw() {
    if (!view.w || !chapters.length) return;
    if (covered) return cover();
    const now = S.scene(chapters[c], time), { s, part: t } = now, cam = S.camera(chapters[c], time, view, calm.matches), l = M.lens(cam, view);
    ctx.setTransform(view.dpr, 0, 0, view.dpr, 0, 0); ctx.fillStyle = "#05070d"; ctx.fillRect(0, 0, view.w, view.h);
    GalaxyArt.stars(ctx, view, sky); GalaxyArt.galaxy(ctx, l, view, cam.dist);
    if (!s.chart && !s.station) {
      if (s.flights) drawFlights(l, on(0, 0.35, t));
      const seen = flights.length && cam.dist < 900 ? nearby(l) : [];
      for (const p of seen) glow(p, 7, "140,170,230", 0.55);
      const sol = l.project([0, 0, 0]); if (sol && s.spot !== "Tau Ceti") { glow(sol, 11, "255,224,0", 0.9); text("Sol", sol[0] + 12, sol[1] + 4, "255,224,0", 0.8); }
      if (cam.dist > 9000) { const core = l.project([25, -21, 25899]); if (core) text("Sagittarius A*", core[0] + 12, core[1] + 4, "255,158,196", 0.8); }
    }
    if (s.chart) drawChart(l, s, t, cam.dist);
    if (s.ship) drawShip(s, t, now.in);
    if (s.word) drawWord(t);
    if (s.station) drawStation(s, t, now.in + (s.station === 2 ? 10500 : 0));
    if (s.spot) drawSpot(l, s.spot, s.at, now.in);
    if (s.moons) info.moons.forEach((m, i) => { const p = l.project(m.star_pos), a = on(0.15 + 0.4 * i / info.moons.length, 0.25 + 0.4 * i / info.moons.length, t); if (p && a) glow(p, 13 + 14 * (1 - a), HOT, a); });
    // Fade in at the start and out at the end.
    const black = Math.max(1 - on(0, 900, time), ended ? 0.6 : 0); if (black > 0) { ctx.fillStyle = `rgba(3,5,10,${black})`; ctx.fillRect(0, 0, view.w, view.h); }
    el("rs-say").classList.toggle("over", ended);
    if (told !== s.say) { told = s.say; el("rs-say").textContent = s.say; el("rs-say").classList.remove("in"); void el("rs-say").offsetWidth; el("rs-say").classList.add("in"); }
  }
  function nearby(l) { const out = [], had = new Set(); for (const f of flights) { if (had.has(f.system)) continue; had.add(f.system); const p = l.project(f.to); if (p && p[0] > 0 && p[0] < view.w && p[1] > 0 && p[1] < view.h) out.push(p); } return out; }

  // --- playing ---
  const showing = () => activeTab === "raxxla" && cv && cv.clientWidth > 0;
  function frame(at) {
    raf = 0;
    if (!showing()) { playing = false; before = 0; return; }
    if (playing) { time += before ? Math.min(1000, at - before) : 0; before = at; }
    const all = S.length(chapters[c]);
    if (time >= all) { time = all; playing = false; ended = true; places(); }
    draw(); controls();
    if (playing) raf = requestAnimationFrame(frame); else before = 0;
  }
  const uncover = () => { covered = false; el("rs-cover").classList.add("hidden"); };
  const wake = () => { if (!raf) raf = requestAnimationFrame(frame); };
  function play(yes = !playing) { if (yes && ended) return start(c); playing = yes; before = 0; uncover(); wake(); }
  function start(k) { c = k; time = 0; ended = false; told = ""; el("rs-end").classList.add("hidden"); uncover(); playing = true; before = 0; wake(); }
  function seek(to) { ended = false; el("rs-end").classList.add("hidden"); uncover(); time = M.clamp(to, 0, S.length(chapters[c]) - 1); wake(); }
  function step(by) { const now = S.scene(chapters[c], time), k = M.clamp(now.i + by, 0, chapters[c].scenes.length - 1); seek(chapters[c].scenes.slice(0, by < 0 && now.in > 2000 ? now.i : k).reduce((a, s) => a + s.ms, 0)); }

  function controls() {
    const bar = el("rs-time"), all = S.length(chapters[c]), now = S.scene(chapters[c], time);
    bar.max = all; bar.value = time; bar.setAttribute("aria-valuetext", `Part ${now.i + 1} of ${chapters[c].scenes.length}`);
    el("rs-play").textContent = playing ? "❚❚" : "▶"; el("rs-play").setAttribute("aria-label", playing ? "Pause" : "Play");
    document.querySelectorAll("[data-rschapter]").forEach((b) => b.setAttribute("aria-pressed", String(Number(b.dataset.rschapter) === c)));
  }

  // Each chapter ends on its places: how many you've checked, and the nearest one left.
  function places() {
    const from = youPos(), ly = (p) => (from ? `${Math.round(distTo(p, from)).toLocaleString()} LY` : ""), far = (p) => distTo(p.star_pos, from) ?? 0;
    const list = (title, rows, done, yes, no) => {
      const left = rows.filter((r) => !done(r)).sort((a, b) => far(a) - far(b)), next = left[0];
      const shown = [...rows].sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }));
      return `<section><h3>${title}</h3><p class="rs-count"><strong>${rows.length - left.length}</strong> of ${rows.length} ${yes.toLowerCase()}</p>
        ${next ? `<p>Nearest left: <span class="system" data-system="${esc(next.system || next.name)}">${esc(next.name)}</span> <span class="muted">${ly(next.star_pos)}</span></p>` : rows.length ? `<p>You've done them all.</p>` : ""}
        <ul>${shown.map((r) => `<li class="${done(r) ? "done" : ""}"><span class="system" data-system="${esc(r.system || r.name)}">${esc(r.name)}</span><span>${done(r) ? yes : no}</span><span class="muted">${ly(r.star_pos)}</span></li>`).join("")}</ul></section>`;
    };
    const been = (r) => r.been;
    el("rs-end-body").innerHTML = c === 0 ? list("The old worlds", info.old_worlds, been, "Been there", "Not yet")
      : list("In the Codex", info.codex, been, "Been there", "Not yet") + (info.moons.length ? list("Eighth moons you've scanned", info.moons, (m) => m.mapped, "Mapped", "Not mapped") : `<section><h3>Eighth moons</h3><p>None scanned yet. Look for a gas giant with a moon whose name ends in h.</p></section>`);
    el("rs-from").textContent = `Told from: ${chapters[c].from}`;
    el("rs-next").classList.toggle("hidden", c + 1 >= chapters.length); if (chapters[c + 1]) el("rs-next").textContent = `Next: ${chapters[c + 1].name}`;
    el("rs-end").classList.remove("hidden"); el("rs-end").scrollTop = 0; wireSystemClicks(el("rs-end"));
  }

  function resize() {
    const r = cv.getBoundingClientRect(); if (!r.width) return;
    view = { w: r.width, h: r.height, dpr: window.devicePixelRatio || 1 };
    cv.width = Math.round(view.w * view.dpr); cv.height = Math.round(view.h * view.dpr); draw();
  }
  function wireUp() {
    cv = el("rs-canvas"); ctx = cv.getContext("2d"); sky = GalaxyArt.sky();
    el("rs-chapters").innerHTML = chapters.map((k, i) => `<button type="button" data-rschapter="${i}" aria-pressed="false">${i + 1}. ${esc(k.name)}</button>`).join("");
    el("raxxla-story").addEventListener("click", (e) => {
      const chapter = e.target.closest("[data-rschapter]"), act = e.target.closest("[data-rs]"), what = act && act.dataset.rs;
      if (chapter) start(Number(chapter.dataset.rschapter));
      else if (what === "play") play(); else if (what === "back") step(-1); else if (what === "on") step(1);
      else if (what === "again") start(c); else if (what === "next") start(c + 1); else if (what === "places") { playing = false; time = S.length(chapters[c]); ended = true; uncover(); places(); wake(); }
      else if (what === "full") { if (document.fullscreenElement) document.exitFullscreen(); else el("raxxla-story").requestFullscreen().catch(() => {}); }
      else if (e.target === cv) play();
    });
    el("rs-time").addEventListener("input", (e) => seek(Number(e.target.value)));
    el("raxxla-story").addEventListener("keydown", (e) => {
      if (e.target.closest("button, input, .system, #rs-end")) return;
      if (e.key === " ") play(); else if (e.key === "ArrowLeft") step(-1); else if (e.key === "ArrowRight") step(1); else return;
      e.preventDefault();
    });
    new ResizeObserver(resize).observe(cv);
  }

  async function open(rows, jumps) {
    info = rows; flights = M.legs(jumps || []); write();
    const now = new Map(info.old_worlds.map((w) => [w.name, w.star_pos]));
    worlds = Elite84.galaxy(1).map((w) => ({ i: w.i, name: w.name, at: S.onChart(w), now: now.get(w.name) }));
    if (!cv) wireUp();
    resize(); controls(); if (ended) places();
  }
  return { open, start, seek, state: () => ({ c, time, playing, ended, chapters, view }) };
})();
