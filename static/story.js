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
  // Stars as seen from Sol: near and far ones flattened into one figure. Turning
  // flies round them, and the figure falls apart. Always fitted to the window.
  function figure(stars, turn, view) {
    const mid = [0, 1, 2].map((k) => stars.reduce((a, s) => a + s[k], 0) / stars.length), far = Math.hypot(...mid), way = Math.atan2(mid[0], mid[2]) + turn, up = Math.asin(mid[1] / far), back = far * (1 + 1.6 * Math.abs(turn));
    const f = [Math.cos(up) * Math.sin(way), Math.sin(up), Math.cos(up) * Math.cos(way)], r = [Math.cos(way), 0, -Math.sin(way)], u = [f[1] * r[2] - f[2] * r[1], f[2] * r[0] - f[0] * r[2], f[0] * r[1] - f[1] * r[0]];
    const flat = stars.map((s) => { const d = s.map((v, k) => v - mid[k] + f[k] * back), on = (a) => d[0] * a[0] + d[1] * a[1] + d[2] * a[2]; return [on(r) / on(f), on(u) / on(f)]; });
    const [lx, hx, ly, hy] = [0, 1].flatMap((k) => [Math.min(...flat.map((p) => p[k])), Math.max(...flat.map((p) => p[k]))]), size = Math.min(view.w * 0.62 / (hx - lx), view.h * 0.46 / (hy - ly));
    return flat.map(([x, y]) => [view.w / 2 + (x - (lx + hx) / 2) * size, view.h * 0.39 - (y - (ly + hy) / 2) * size]);
  }
  return { LAVE, MOVE, ease, onChart, length, scene, shot, camera, figure };
})();

const RaxxlaStory = (() => {
  const S = StoryMath, M = GalaxyMath, el = (id) => document.getElementById(id), calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  const FONT = "ui-monospace, monospace", INK = "255,217,160", HOT = "255,140,26", CYAN = "77,208,225";
  const CHART = S.onChart({ x: 128, y: 128 }), WIDE = [108, 56], GALAXY = { at: [0, 0, 17000], span: [84000, 62000], tilt: 0.75 };
  const TAU = [-0.375, -11.40625, -3.5], SHIN = [55.71875, 17.59375, 27.15625], TIONISLA = [82.25, 48.75, 68.15625];
  const GAMMA = [-455.3125, -17.9375, -306.4375], ALPHERATZ = [-75.46875, -52.40625, -31.21875], DELPHI = [-63.59375, -147.40625, -319.09375], PARECO = [-77.3125, 12.3125, 21.40625], ARTEMIS = [14.28125, -63.1875, -24.875], SIREN = [14.4375, -24.84375, 25895.25];
  const FIGURES = {
    Cassiopeia: [["Caph", [-48.3125, -2.9375, -25.59375]], ["Schedar", [-192.875, -24.03125, -119.6875]], ["27 Gamma Cassiopeiae", GAMMA], ["Ruchbah", [-78.78125, -3.5625, -60.5625]], ["Segin", [-314.5, 14.21875, -265.53125]]],
    Andromeda: [["Alpheratz", ALPHERATZ], ["Delta Andromedae", [-77.34375, -55.4375, -45.65625]], ["Mirach", [-139.4375, -89, -107.84375]], ["Almach", [-228, -110.65625, -248.5]]],
  };
  const PLEIADES = { Alcyone: [-82.9375, -156.78125, -362.09375], Asterope: [-80.15625, -144.09375, -333.375], Atlas: [-76.71875, -147.34375, -344.4375], Celaeno: [-81.09375, -148.3125, -337.09375], Electra: [-86.0625, -159.9375, -361.65625],
    Maia: [-81.78125, -149.4375, -343.375], Merope: [-78.59375, -149.625, -340.53125], Pleione: [-77, -146.78125, -344.125], Taygeta: [-88.5, -159.6875, -366.28125] };
  // Pareco's stations, and the part of the toast one pilot matched each to.
  const STATIONS = [["Crown Orbital", "the brow"], ["Asire Dock", "the whisper"], ["Webb Station", "the deep void"], ["Neville Ring", "the parents"], ["Phillips Market", "the lovers"], ["Garden Ring", "the wanderers"]];
  let cv, ctx, view = { w: 0, h: 0, dpr: 1 }, info = { old_worlds: [], codex: [], moons: [], toast: [], clues: [] }, flights = [], sky = [], worlds = [];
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
    const n = info.moons.length, flown = new Set(flights.map((f) => f.system)).size;
    const been = ["Been there", "Not yet", (r) => r.been], codex = "From the Codex", theory = "Pilots' theory", mapped = ["Mapped", "Not mapped", (r) => r.mapped];
    chapters = [
      { name: "1984", ends: [["The old worlds", info.old_worlds, ...been]], from: "The Dark Wheel, the novella that came with Elite in 1984, and the game's own star chart.", scenes: [
        { ms: 10000, at: CHART, span: WIDE, chart: 1, plot: 1, say: "1984. A game called Elite packs eight galaxies into a home computer, 256 worlds in each. They all grow from three numbers." },
        { ms: 8500, at: S.LAVE, span: [30, 20], chart: 1, mark: ["Lave"], say: "In the box is a short book, The Dark Wheel by Robert Holdstock. Jason Ryder, a trader, leaves Lave with his son Alex." },
        { ms: 7500, at: [74.2, 48.75, 69.5], span: [15, 10], chart: 1, mark: ["Lave", "Leesti"], way: ["Lave", "Leesti"], ship: 1, say: "On the run to Leesti, a pirate in a Cobra tears their ship apart." },
        { ms: 7500, at: [74.2, 48.75, 69.5], span: [8, 6], chart: 1, word: 1, say: "Jason gets Alex into an escape pod. He has time for one last word." },
        { ms: 9500, at: CHART, span: WIDE, chart: 1, say: "His old friend Rafe Zetter explains. Jason was in the Dark Wheel. And Raxxla is a ghost world, with a gateway to other universes." },
        { ms: 8000, at: TIONISLA, span: [16, 11], chart: 1, mark: ["Tionisla"], say: "In the graveyard in orbit at Tionisla, Alex steals a Cobra out of a tomb and goes after the killer." },
        { ms: 9500, at: [79, 50, 69], span: [52, 40], tilt: 0.95, yaw: 0.35, drift: 0.02, chart: 1, melt: 1, say: "Thirty years later the galaxy is built again, at full size. The old worlds are in it." },
        { ms: 9500, at: [75, 48.75, 70.6], span: [18, 9], tilt: 1.3, yaw: 0.6, drift: 0.035, chart: 1, real: 1, mark: ["Lave", "Diso", "Leesti", "Zaonce", "Reorte", "Tionisla", "Riedquat", "Uszaa", "Orrere", "Orerve"], say: "Ten of them hardly moved: within 2 LY of their place on the old chart, and still on one flat sheet." },
        { ms: 9000, ...GALAXY, drift: 0.02, flights: 1, say: "Around them there are now 400 billion systems. One of them may be Raxxla." } ] },
      { name: "The Dark Wheel", ends: [["In the Codex", info.codex, ...been], ["Eighth moons you've scanned", info.moons, ...mapped, "None scanned yet. Look for a gas giant with a moon whose name ends in h."]], from: "The Codex in Elite Dangerous, in our words.", scenes: [
        { ms: 7500, ...GALAXY, yaw: -0.3, drift: 0.02, flights: 1, say: "In Elite Dangerous the story is a legend, and the Codex keeps what's left of it." },
        { ms: 9000, at: TAU, span: [44, 30], tilt: 0.9, drift: 0.03, spot: "Tau Ceti", say: "Tau Ceti, 2296. The journal of Art Tornqvist, a ship's mechanic, holds the oldest mention of Raxxla anyone has found." },
        { ms: 8500, at: TAU, span: [16, 11], tilt: 0.7, yaw: 0.3, drift: 0.03, spot: "Tau Ceti", say: "Cora came home drunk with a map to pirate treasure. And after that, why not go and find Raxxla too?" },
        { ms: 8500, at: [20, 0, 20], span: [420, 300], tilt: 0.8, yaw: 0.6, drift: 0.03, flights: 1, say: "The Dark Wheel never stopped looking: explorers and treasure hunters, said to be as old as star travel itself." },
        { ms: 10500, at: [20, 0, 20], span: [420, 300], tilt: 0.8, yaw: 0.6, station: 1, say: "Lyta Crane, who collects these stories, says they met in an old ring-shaped station. A ring, so a wheel. Running on almost no power, so dark." },
        { ms: 9000, at: [20, 0, 20], span: [420, 300], tilt: 0.8, yaw: 0.6, station: 2, say: "It circled the eighth moon of a gas giant. Which one, the Codex doesn't say. Nobody has ever found it." },
        { ms: 9500, at: SHIN, span: [40, 28], tilt: 0.9, drift: 0.03, spot: "Shinrarta Dezhra", say: "3300. A group calling itself the Dark Wheel appears at Shinrarta Dezhra, and only Elite pilots get in. The real ones? The Codex can't tell." },
        { ms: 9500, ...moonShot(), drift: 0.03, flights: 1, moons: 1, say: n ? `You have scanned ${say(n)} eighth moon${n === 1 ? "" : "s"} of gas giants. A dark station would be easy to fly past.` : "Every gas giant with eight moons is a place to look." } ] },
      { name: "The toast", ends: [["Where the toast has been read", info.toast, ...been]], from: "The toast is in the Codex, told here in our words. What it means is pilots' guesswork, not the game's.", scenes: [
        { ms: 8000, ...GALAXY, yaw: 0.3, drift: 0.02, flights: 1, tag: codex, say: "The Codex keeps one more thing: a toast, said to be the Dark Wheel's own. Four lines. Many pilots read it as a map." },
        { ms: 11000, at: GAMMA, span: [900, 700], tilt: 0.8, sky: ["Cassiopeia"], tag: theory, say: "First, a jewel on the brow of the mother of galaxies. Cassiopeia, maybe: the mother of Andromeda, who has a galaxy named after her." },
        { ms: 11000, at: GAMMA, span: [900, 700], tilt: 0.8, sky: ["Cassiopeia"], turn: 1.15, star: "27 Gamma Cassiopeiae", tag: theory, say: "The jewel would be the star in the middle of the W. But there's only a W from Earth. Fly round it, and it falls apart." },
        { ms: 9000, at: GAMMA, span: [60, 42], tilt: 0.9, trio: 1, tag: "What's really there", say: "Pilots have been to look. A blue star, a black hole and a neutron star. No planets, no moons, no Raxxla." },
        { ms: 9500, at: GAMMA, span: [60, 42], tilt: 0.9, witch: 1, tag: theory, say: "Second, a whisper in witchspace, and a siren in the deepest void. You hear witchspace on every jump. Some think the whisper is the clue." },
        { ms: 10500, ...GALAXY, siren: 1, tag: theory, say: "And there is a siren. The Landscape Signal comes from the heart of the galaxy, and you can hear it from anywhere if you face it." },
        { ms: 10500, ...GALAXY, sky: ["Cassiopeia", "Andromeda"], tag: theory, say: "Third, grieving parents, unhappy lovers and wandering hearts. Cassiopeia again? She had to chain her daughter to a rock for a sea monster." },
        { ms: 10500, at: [0, 0, 0], span: [30, 20], tilt: 0.8, cold: 1, tag: theory, say: "Or Demeter, who lost Persephone to the underworld. Sol has a Persephone: a world of ice, five and a half days out at the speed of light." },
        { ms: 8500, at: [0, 0, 0], span: [30, 20], tilt: 0.8, word: 1, tag: codex, say: "The last line only drinks to Raxxla. No star, no number, no direction." } ] },
      { name: "Where to look", ends: [["Where the clues point", info.clues, ...been]], from: "The Codex, and the notes of pilots who went looking. Theories are marked as theories.", scenes: [
        { ms: 8000, ...GALAXY, yaw: -0.2, drift: 0.02, tag: "From the makers", say: "So where is it? In the Milky Way, said Michael Brookes, who helped make the game. He wouldn't say where." },
        { ms: 9500, ...GALAXY, yaw: -0.2, rift: 1, tag: codex, say: "The Codex has a name for what might be there: the Omphalos Rift, an alien tunnel between universes." },
        { ms: 10500, ...GALAXY, yaw: -0.2, rift: 2, tag: codex, say: "It sounded so much like a children's book, about Princess Astrophel and the spiralling stars, that people stopped believing it. Or is the book the clue?" },
        { ms: 10000, at: ALPHERATZ, span: [90, 60], tilt: 0.8, sky: ["Andromeda"], star: "Alpheratz", tag: theory, say: "Omphalos is Greek for navel. The star at Andromeda's head, Alpheratz, has an old Arabic name that means the mare's navel." },
        { ms: 9500, at: [-80, -150, -341], span: [66, 62], tilt: 0.8, drift: 0.03, spot: "Delphi", star: DELPHI, near: PLEIADES, flights: 1, tag: theory, say: "The Greeks kept a stone called the omphalos at Delphi. There's a Delphi in the Pleiades, and thousands of ships have been to look." },
        { ms: 12500, at: PARECO, span: [60, 42], tilt: 0.8, six: 1, tag: theory, say: "Then there's Pareco. Six stations round a lone young star, and one pilot matched every station's name to a piece of the toast." },
        { ms: 9000, at: ARTEMIS, span: [70, 48], tilt: 0.85, drift: 0.03, spot: "Artemis", flights: 1, tag: theory, say: "Or Artemis, where Michael Brookes set his own Elite novel. Some pilots still have it high on their list." },
        { ms: 9500, ...GALAXY, yaw: 0.15, drift: 0.02, flights: 1, say: flown ? `These are your own flights: ${say(flown)} system${flown === 1 ? "" : "s"} so far. Only 400 billion to go.` : "None of these is your flight yet. There are 400 billion systems to choose from." },
        { ms: 10500, ...GALAXY, yaw: 0.35, drift: 0.02, flights: 1, tag: codex, say: "The oldest stories agree on two things. Raxxla is a real place, and it holds a secret. The rest is up to you, Commander." } ] },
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
  // A picture of its own over the galaxy: it fades in and out, but not between two scenes that share it.
  function veil(now, kind) {
    const all = chapters[c].scenes, t = now.in, ms = now.s.ms, a = (all[now.i - 1]?.[kind] ? 1 : on(0, 1100, t)) * (all[now.i + 1]?.[kind] || !all[now.i + 1] ? 1 : 1 - on(ms - 700, ms, t));
    ctx.globalAlpha = a; ctx.fillStyle = "#04060c"; ctx.fillRect(0, 0, view.w, view.h); ctx.globalAlpha = 1;
    return a;
  }
  // Constellations as they look from Sol, and what happens to them when you leave.
  function drawSky(now) {
    const s = now.s, a = veil(now, "sky"), t = now.part, rows = s.sky.flatMap((k) => FIGURES[k]), turn = (s.turn || 0) * on(0.35, 0.95, t), spots = S.figure(rows.map((r) => r[1]), turn, view);
    ctx.globalAlpha = a; GalaxyArt.stars(ctx, view, sky); ctx.globalAlpha = 1;
    const fresh = !chapters[c].scenes[now.i - 1]?.sky; let from = 0;
    for (const [n, who] of s.sky.entries()) {
      const mine = spots.slice(from, from += FIGURES[who].length), drawn = (fresh ? on(0.12 + n * 0.2, 0.42 + n * 0.2, t) : 1) * (mine.length - 1);
      ctx.globalAlpha = a * (0.75 - 0.35 * Math.min(1, turn)); ctx.strokeStyle = `rgb(${n ? CYAN : INK})`; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(...mine[0]);
      for (let i = 1; i < mine.length && i - 1 < drawn; i++) { const k = Math.min(1, drawn - i + 1); ctx.lineTo(mine[i - 1][0] + (mine[i][0] - mine[i - 1][0]) * k, mine[i - 1][1] + (mine[i][1] - mine[i - 1][1]) * k); }
      ctx.stroke(); ctx.lineWidth = 1; ctx.globalAlpha = 1;
      if (s.sky.length > 1) text(who.toUpperCase(), mine.reduce((v, p) => v + p[0], 0) / mine.length, Math.max(...mine.map((p) => p[1])) + 40, n ? CYAN : INK, a * on(0.25 + n * 0.2, 0.45 + n * 0.2, t), `600 14px ${FONT}`, true);
    }
    rows.forEach(([name], i) => {
      const p = spots[i], hit = name === s.star, k = hit ? on(0.05, 0.25, t) : 0;
      glow(p, 15 + 20 * k, hit ? "255,190,110" : "190,210,255", a);
      if (hit) { ctx.globalAlpha = a * k; ctx.strokeStyle = `rgb(${HOT})`; ctx.beginPath(); ctx.arc(p[0], p[1], 18, 0, 6.3); ctx.stroke(); ctx.globalAlpha = 1; }
      if (hit || s.sky.length < 2) text(name, p[0], p[1] + (hit ? -28 : 26), hit ? "255,255,255" : INK, a * (hit ? Math.max(0.6, k) : 0.6), `${hit ? "bold 14px" : "12px"} ${FONT}`, true);
    });
  }
  const chance = (i) => { const v = Math.sin(i * 127.1 + 11.7) * 43758.5453; return v - Math.floor(v); };
  // The tunnel between two stars, with something in it.
  function drawWitch(now) {
    const a = veil(now, "witch"), ms = calm.matches ? 4000 : now.in, x = view.w / 2 + Math.sin(ms / 2100) * 30, y = view.h * 0.42 + Math.cos(ms / 1700) * 18, big = Math.hypot(view.w, view.h) * 0.62;
    ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
    for (let i = 0; i < 260; i++) {
      const k = (chance(i) + ms / (1500 + 1800 * chance(i + 500))) % 1, d = k * k * k, turn = chance(i + 900) * 6.283 + ms / 9000, near = 14 + big * d, next = 14 + big * Math.min(1.1, d + 0.015 + 0.14 * d);
      ctx.globalAlpha = a * Math.min(1, k * 2.2) * 0.75; ctx.strokeStyle = `hsl(${chance(i + 300) < 0.2 ? 28 : 205 + 65 * chance(i + 100)} 90% ${55 + 20 * chance(i + 200)}%)`; ctx.lineWidth = 0.6 + 3.2 * d;
      ctx.beginPath(); ctx.moveTo(x + near * Math.cos(turn), y + near * Math.sin(turn)); ctx.lineTo(x + next * Math.cos(turn + 0.05), y + next * Math.sin(turn + 0.05)); ctx.stroke();
    }
    ctx.lineCap = "butt"; ctx.lineWidth = 1; ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
    glow([x, y], 90, "150,180,255", a);
    wave(x, y, Math.min(view.w * 0.6, 640), 34 * on(0.35, 0.6, now.part), ms, "255,235,205", a * on(0.35, 0.5, now.part));
  }
  function wave(x, y, wide, high, ms, rgb, a) {
    ctx.globalAlpha = a; ctx.strokeStyle = `rgb(${rgb})`; ctx.lineWidth = 1.6; ctx.beginPath();
    for (let i = 0; i <= 160; i++) { const k = i / 80 - 1, v = Math.sin(i * 0.31 + ms / 190) * Math.sin(i * 0.083 - ms / 610) + 0.45 * Math.sin(i * 0.9 - ms / 130); ctx[i ? "lineTo" : "moveTo"](x + k * wide / 2, y + v * high * Math.pow(1 - k * k, 1.5)); }
    ctx.stroke(); ctx.lineWidth = 1; ctx.globalAlpha = 1;
  }
  // The signal from the core, spreading over the whole disc.
  function drawSiren(l, t, ms) {
    const a = on(0.12, 0.3, t), p = l.project(SIREN); if (!p) return;
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < 6; i++) {
      const k = ((calm.matches ? 0.1 : ms / 7200) + i / 6) % 1; ctx.globalAlpha = a * (1 - k) * 0.8; ctx.strokeStyle = `rgb(${CYAN})`; ctx.lineWidth = 2.4 - 1.6 * k; ctx.beginPath(); let pen = false;
      for (let j = 0; j <= 72; j++) { const g = j * Math.PI / 36, q = l.project([SIREN[0] + 42000 * k * Math.cos(g), 0, SIREN[2] + 42000 * k * Math.sin(g)]); if (q) ctx[pen ? "lineTo" : "moveTo"](q[0], q[1]); pen = Boolean(q); }
      ctx.stroke();
    }
    ctx.lineWidth = 1; ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
    glow(p, 34, CYAN, a); wave(view.w / 2, view.h * 0.12, Math.min(view.w * 0.55, 560), 24, ms, CYAN, a);
    const you = l.project(youPos() || [0, 0, 0]), who = youPos() ? "You" : "Sol";
    if (you) { ctx.globalAlpha = a * 0.8; ctx.strokeStyle = `rgb(${CYAN})`; ctx.setLineDash([3, 5]); ctx.lineDashOffset = calm.matches ? 0 : -ms / 45; ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(you[0], you[1]); ctx.stroke(); ctx.setLineDash([]); ctx.lineDashOffset = 0; ctx.globalAlpha = 1; glow(you, 12, "255,224,0", a); if (who === "You") text(who, you[0] + 14, you[1] + 20, "255,224,0", a); }
  }
  // Persephone, with the Sun reduced to a star.
  function drawCold(now) {
    const a = veil(now, "cold"), t = now.part, small = Math.min(view.w, view.h), R = small * (0.2 + 0.05 * t), x = view.w * (0.64 - 0.05 * t), y = view.h * 0.4, sun = [view.w * (0.2 + 0.02 * t), view.h * 0.24];
    ctx.globalAlpha = a; GalaxyArt.stars(ctx, view, sky); glow(sun, 34, "255,236,190", a); glow(sun, 9, "255,255,255", a); text("Sol", sun[0] + 16, sun[1] + 22, "255,224,0", a * on(0.15, 0.3, t));
    ctx.save(); ctx.beginPath(); ctx.arc(x, y, R, 0, 6.3); ctx.clip(); ctx.globalAlpha = a; ctx.fillStyle = "#aebfd0"; ctx.fillRect(x - R, y - R, R * 2, R * 2);
    for (let i = 0; i < 42; i++) {      // cracks and frost
      const u = (chance(i) * 2 - 1) * R, v = (chance(i + 50) * 2 - 1) * R, r = R * (0.05 + 0.22 * chance(i + 90)); ctx.globalAlpha = a * 0.16; ctx.fillStyle = i % 2 ? "#e8f3ff" : "#5d7188"; ctx.beginPath(); ctx.ellipse(x + u, y + v, r, r * 0.45, chance(i + 70) * 3, 0, 6.3); ctx.fill();
    }
    ctx.globalAlpha = a; const dark = ctx.createRadialGradient(x - R * 0.95, y - R * 0.45, R * 0.15, x - R * 0.6, y - R * 0.3, R * 1.6); dark.addColorStop(0, "rgba(4,6,12,0.15)"); dark.addColorStop(0.45, "rgba(4,6,12,0.72)"); dark.addColorStop(0.75, "rgba(4,6,12,0.97)"); dark.addColorStop(1, "rgb(4,6,12)");
    ctx.fillStyle = dark; ctx.fillRect(x - R, y - R, R * 2, R * 2); ctx.restore();
    text("Persephone", x, y + R + 24, "255,255,255", a * on(0.2, 0.4, t), `bold 14px ${FONT}`, true);
  }
  // A ring of light with other stars behind it; then the stars themselves spiral in.
  function drawRift(now) {
    const s = now.s, a = veil(now, "rift"), t = now.part, ms = now.in + (s.rift === 2 ? chapters[c].scenes[now.i - 1].ms : 0), spin = calm.matches ? 0.6 : ms / 5200, x = view.w / 2, y = view.h * 0.4, small = Math.min(view.w, view.h), R = small * 0.21 * (s.rift === 1 ? on(0.05, 0.5, t) : 1), swirl = s.rift === 2 ? on(0, 0.35, t) : 0;
    ctx.globalAlpha = a; GalaxyArt.stars(ctx, view, sky); ctx.globalAlpha = 1; if (R < 1) return;
    ctx.save(); ctx.beginPath(); ctx.arc(x, y, R, 0, 6.3); ctx.clip(); ctx.globalAlpha = a;
    const deep = ctx.createRadialGradient(x, y, 0, x, y, R); deep.addColorStop(0, "#d6f6ff"); deep.addColorStop(0.12, "#2f8fb0"); deep.addColorStop(0.5, "#1b2f6b"); deep.addColorStop(1, "#0a0820"); ctx.fillStyle = deep; ctx.fillRect(x - R, y - R, R * 2, R * 2);
    for (let i = 0; i < 90; i++) { const k = (chance(i) + spin * 0.35) % 1, g = chance(i + 40) * 6.283 + spin * 0.5; ctx.globalAlpha = a * Math.min(1, k * 3); ctx.fillStyle = "#e4fbff"; const z = 1 + 2 * k; ctx.fillRect(x + R * k * k * Math.cos(g), y + R * k * k * Math.sin(g), z, z); }
    ctx.restore();
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < 5; i++) { ctx.globalAlpha = a * (0.7 - i * 0.12); ctx.strokeStyle = `rgb(${i % 2 ? CYAN : HOT})`; ctx.lineWidth = 3.5 - i * 0.5; ctx.beginPath(); ctx.arc(x, y, R * (1 + i * 0.035), spin * (i % 2 ? -1 : 1) + i, spin * (i % 2 ? -1 : 1) + i + 4.4); ctx.stroke(); }
    ctx.lineWidth = 1; ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
    if (swirl) for (let i = 0; i < 150; i++) {
      const arm = i % 3, k = ((Math.floor(i / 3) + chance(i) * 0.7) / 50 + spin * 0.12) % 1, d = R * 1.12 * Math.exp(Math.log(small * 0.95 / (R * 1.12)) * (1 - k)), g = arm * 2.094 + k * 5.2 + spin * 0.25;
      glow([x + d * Math.cos(g), y + d * 0.8 * Math.sin(g)], 3 + 9 * chance(i + 7), i % 4 ? "255,214,150" : "170,205,255", a * swirl * Math.min(1, k * 5, (1 - k) * 8));
    }
  }
  // What is really at the jewel: a blue star, a black hole and a neutron star.
  function drawTrio(now) {
    const a = veil(now, "trio"), t = now.part, ms = calm.matches ? 2000 : now.in, small = Math.min(view.w, view.h), y = view.h * 0.38, wide = Math.min(view.w * 0.31, small * 0.62), label = (name, x, k) => text(name, x, y + small * 0.21, "255,255,255", a * k, `bold ${view.w < 620 ? 11 : 13}px ${FONT}`, true);
    ctx.globalAlpha = a; GalaxyArt.stars(ctx, view, sky);
    const [bx, hx, nx] = [-1, 0, 1].map((k) => view.w / 2 + k * wide), [k1, k2, k3] = [on(0.02, 0.18, t), on(0.25, 0.42, t), on(0.48, 0.64, t)];
    glow([bx, y], small * 0.3, "90,140,255", a * k1); glow([bx, y], small * 0.13, "190,215,255", a * k1); label("Blue star", bx, k1);
    const r = small * 0.05;      // light bent round nothing
    ctx.globalCompositeOperation = "lighter";
    for (let i = 0; i < 26; i++) { ctx.globalAlpha = a * k2 * (0.5 - i * 0.018); ctx.strokeStyle = i < 5 ? "#fff1d6" : "rgb(255,150,60)"; ctx.lineWidth = 1.6; ctx.beginPath(); ctx.ellipse(hx, y, r * (1.5 + i * 0.075), r * (0.3 + i * 0.016), -0.18, 0, 6.3); ctx.stroke(); }
    ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = a * k2; ctx.fillStyle = "#000"; ctx.beginPath(); ctx.arc(hx, y, r, 0, 6.3); ctx.fill(); ctx.strokeStyle = "#ffe2b0"; ctx.lineWidth = 2; ctx.stroke();
    ctx.globalCompositeOperation = "lighter"; for (let i = 0; i < 14; i++) { ctx.globalAlpha = a * k2 * 0.3; ctx.strokeStyle = "rgb(255,170,80)"; ctx.beginPath(); ctx.ellipse(hx, y, r * (1.5 + i * 0.12), r * (0.3 + i * 0.026), -0.18, 0, Math.PI); ctx.stroke(); }
    ctx.lineWidth = 1; ctx.globalAlpha = 1; label("Black hole", hx, k2);
    for (const side of [0, Math.PI]) {      // the neutron star's jets, sweeping
      const g = 1.15 + 0.35 * Math.sin(ms / 900) + side, long = small * 0.24, w = 0.09, beam = ctx.createRadialGradient(nx, y, 0, nx, y, long); beam.addColorStop(0, "rgba(190,235,255,0.95)"); beam.addColorStop(1, "rgba(80,150,255,0)");
      ctx.globalAlpha = a * k3; ctx.fillStyle = beam; ctx.beginPath(); ctx.moveTo(nx, y); ctx.lineTo(nx + long * Math.cos(g - w), y + long * Math.sin(g - w)); ctx.lineTo(nx + long * Math.cos(g + w), y + long * Math.sin(g + w)); ctx.closePath(); ctx.fill();
    }
    ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over"; glow([nx, y], small * 0.06, "220,245,255", a * k3); label("Neutron star", nx, k3);
  }
  // Pareco: one young star and six stations.
  function drawSix(now) {
    const a = veil(now, "six"), t = now.part, ms = now.in, small = Math.min(view.w, view.h), x = view.w / 2, y = view.h * 0.37, wide = Math.min(view.w * 0.36, small * 0.78), high = small * 0.25, narrow = view.w < 620;
    ctx.globalAlpha = a; GalaxyArt.stars(ctx, view, sky); ctx.globalAlpha = 1; glow([x, y], small * 0.2, "255,150,80", a); glow([x, y], small * 0.06, "255,240,220", a); text("Pareco", x, y + small * 0.1, "255,255,255", a, `bold 14px ${FONT}`, true);
    STATIONS.forEach(([name, part], i) => {
      const g = (i - 2.5) * Math.PI / 3, k = on(0.08 + i * 0.085, 0.2 + i * 0.085, t), sx = x + wide * Math.sin(g), sy = y - high * Math.cos(g);
      if (!k) return;
      wire(RING, SPOKES, sx, sy, small * 0.045 * (2 - k), (calm.matches ? 0 : ms / 3000) + i, 0.6, HOT, a * k);
      text(name, sx, sy + small * 0.045 + 24, "255,255,255", a * k, `bold ${narrow ? 11 : 13}px ${FONT}`, true); text(part, sx, sy + small * 0.045 + 41, CYAN, a * k, `${narrow ? 11 : 13}px ${FONT}`, true);
    });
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
    if (s.sky) drawSky(now);
    if (s.witch) drawWitch(now);
    if (s.siren) drawSiren(l, t, now.in);
    if (s.cold) drawCold(now);
    if (s.rift) drawRift(now);
    if (s.six) drawSix(now);
    if (s.station) drawStation(s, t, now.in + (s.station === 2 ? 10500 : 0));
    if (s.trio) drawTrio(now);
    const named = [];
    if (s.near) for (const [name, pos] of Object.entries(s.near)) { const p = l.project(pos), a = on(0.15, 0.4, t); if (p) { glow(p, 24, "150,190,255", a); if (view.w > 620 && !named.some((o) => Math.abs(o[0] - p[0]) < 90 && Math.abs(o[1] - p[1]) < 16)) { named.push(p); text(name, p[0] + 13, p[1] + 4, "190,210,255", a * 0.7); } } }
    if (s.spot) drawSpot(l, s.spot, s.near ? s.star : s.at, now.in);
    if (s.moons) info.moons.forEach((m, i) => { const p = l.project(m.star_pos), a = on(0.15 + 0.4 * i / info.moons.length, 0.25 + 0.4 * i / info.moons.length, t); if (p && a) glow(p, 13 + 14 * (1 - a), HOT, a); });
    if (s.tag) text(s.tag.toUpperCase(), 18, 28, s.tag === "Pilots' theory" ? CYAN : INK, 0.9, `600 12px ${FONT}`);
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
    const list = ([title, rows, yes, no, done, none]) => {
      if (!rows.length) return `<section><h3>${title}</h3><p>${none}</p></section>`;
      const left = rows.filter((r) => !done(r)).sort((a, b) => far(a) - far(b)), next = left[0];
      const shown = [...rows].sort((a, b) => a.name.localeCompare(b.name, "en", { numeric: true }));
      return `<section><h3>${title}</h3><p class="rs-count"><strong>${rows.length - left.length}</strong> of ${rows.length} ${yes.toLowerCase()}</p>
        ${next ? `<p>Nearest left: <span class="system" data-system="${esc(next.system || next.name)}">${esc(next.name)}</span> <span class="muted">${ly(next.star_pos)}</span></p>` : `<p>You've done them all.</p>`}
        <ul>${shown.map((r) => `<li class="${done(r) ? "done" : ""}"><span class="system" data-system="${esc(r.system || r.name)}">${esc(r.name)}</span><span>${done(r) ? yes : no}</span><span class="muted">${ly(r.star_pos)}</span>${r.why ? `<span class="rs-why muted">${esc(r.why)}</span>` : ""}</li>`).join("")}</ul></section>`;
    };
    el("rs-end-body").innerHTML = chapters[c].ends.map(list).join("");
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
