// The planet view on System Info: a planet you can spin, with saved deposits
// and landings pinned where they really are, and a flight down to the ground.
//
// Canvas-2D on purpose, like the Galaxy Map: Brave's Shields block WebGL. The
// globe is worked out pixel by pixel at a fixed small size and scaled up, so
// zooming in costs nothing extra.
//
// The surface is made up from the planet's type and name. The game never says
// what a planet looks like. Pins are real.
//
// The view is orthographic, north up, east to the right.
const GlobeMath = (() => {
  const RAD = Math.PI / 180;
  const wrap = (lon) => ((lon + 540) % 360 + 360) % 360 - 180;

  // Where a spot lands on the disc: x right, y up, both -1 to 1. z > 0 faces you.
  function project(lat, lon, lat0, lon0) {
    const a = lat * RAD, a0 = lat0 * RAD, d = (lon - lon0) * RAD;
    return { x: Math.cos(a) * Math.sin(d),
      y: Math.cos(a0) * Math.sin(a) - Math.sin(a0) * Math.cos(a) * Math.cos(d),
      z: Math.sin(a0) * Math.sin(a) + Math.cos(a0) * Math.cos(a) * Math.cos(d) };
  }
  // The other way round, or null off the disc.
  function unproject(x, y, lat0, lon0) {
    const r2 = x * x + y * y;
    if (r2 > 1) return null;
    const z = Math.sqrt(1 - r2), a0 = lat0 * RAD;
    return { lat: Math.asin(Math.max(-1, Math.min(1, y * Math.cos(a0) + z * Math.sin(a0)))) / RAD,
      lon: wrap(lon0 + Math.atan2(x, z * Math.cos(a0) - y * Math.sin(a0)) / RAD) };
  }
  // Metres east and north of a spot, and back. Same sums as deposit_shape.py.
  const toLocal = (lat, lon, lat0, lon0, radius) => [
    wrap(lon - lon0) * RAD * radius * Math.cos((lat + lat0) / 2 * RAD), (lat - lat0) * RAD * radius];
  function toLatLon(east, north, lat0, lon0, radius) {
    const lat = lat0 + north / radius / RAD;
    return [lat, wrap(lon0 + east / (radius * Math.cos((lat + lat0) / 2 * RAD)) / RAD)];
  }
  // A flight: turn to the spot, then drop. t runs 0 to 1.
  function flight(from, to, t) {
    const ease = (v) => (v < 0.5 ? 2 * v * v : 1 - (2 - 2 * v) ** 2 / 2);
    const turn = ease(Math.min(1, t / 0.45)), drop = ease(Math.max(0, (t - 0.3) / 0.7));
    return { lat: from.lat + (to.lat - from.lat) * turn, lon: wrap(from.lon + wrap(to.lon - from.lon) * turn),
      width: Math.exp(Math.log(from.width) + (Math.log(to.width) - Math.log(from.width)) * drop) };
  }
  return { wrap, project, unproject, toLocal, toLatLon, flight };
})();

const GlobeSurface = (() => {
  const W = 1024, H = 512;
  // [low ground, middle, high ground], how cratered, how rough
  const LOOKS = [
    [/^metal[- ]rich/i, [[52, 46, 48], [104, 92, 88], [168, 150, 136]], 90, 1.1],
    [/^high metal/i, [[72, 48, 38], [134, 94, 70], [194, 156, 122]], 70, 1],
    [/^rocky ice/i, [[84, 96, 112], [142, 154, 166], [206, 216, 224]], 70, 0.8],
    [/^icy/i, [[112, 142, 170], [176, 200, 218], [236, 244, 250]], 50, 0.7],
    [/^rocky/i, [[66, 60, 56], [122, 112, 102], [184, 172, 156]], 130, 1],
  ];
  const look = (type) => (LOOKS.find(([re]) => re.test(type || "")) || LOOKS[4]).slice(1);

  function seedOf(text) {
    let h = 2166136261;
    for (let i = 0; i < text.length; i++) h = Math.imul(h ^ text.charCodeAt(i), 16777619);
    return h >>> 0;
  }
  function random(seed) {
    return () => {
      let t = (seed = (seed + 0x6d2b79f5) | 0);
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // {w, h, rgb}: an unwrapped map, the same every time for the same planet.
  function make(name, type, thinAir) {
    const seed = seedOf(name), rand = random(seed), [colors, craterCount, rough] = look(type);
    const at = (x, y, z) => {
      let h = Math.imul(x, 374761393) ^ Math.imul(y, 668265263) ^ Math.imul(z, 2147483647) ^ seed;
      h = Math.imul(h ^ (h >>> 13), 1274126177);
      return ((h ^ (h >>> 16)) >>> 0) / 4294967295;
    };
    const noise = (x, y, z) => {
      const xi = Math.floor(x), yi = Math.floor(y), zi = Math.floor(z);
      let u = x - xi, v = y - yi, w = z - zi;
      u = u * u * (3 - 2 * u); v = v * v * (3 - 2 * v); w = w * w * (3 - 2 * w);
      const mix = (a, b, t) => a + (b - a) * t;
      return mix(mix(mix(at(xi, yi, zi), at(xi + 1, yi, zi), u), mix(at(xi, yi + 1, zi), at(xi + 1, yi + 1, zi), u), v),
        mix(mix(at(xi, yi, zi + 1), at(xi + 1, yi, zi + 1), u), mix(at(xi, yi + 1, zi + 1), at(xi + 1, yi + 1, zi + 1), u), v), w);
    };
    const height = new Float32Array(W * H), X = new Float32Array(W * H), Y = new Float32Array(H), Z = new Float32Array(W * H);
    for (let j = 0; j < H; j++) {
      const lat = (0.5 - (j + 0.5) / H) * Math.PI, c = Math.cos(lat);
      Y[j] = Math.sin(lat);
      for (let i = 0; i < W; i++) {
        const lon = ((i + 0.5) / W - 0.5) * 2 * Math.PI, k = j * W + i;
        X[k] = c * Math.sin(lon); Z[k] = c * Math.cos(lon);
        let sum = 0, size = 0.5, f = 1.7;
        for (let o = 0; o < 6; o++) { sum += size * noise(X[k] * f + 9, Y[j] * f + 9, Z[k] * f + 9); size *= 0.52; f *= 2.1; }
        height[k] = sum;
      }
    }
    // Air wears craters away.
    for (let n = Math.round(craterCount * (thinAir ? 0.45 : 1)); n > 0; n--) {
      const y = rand() * 2 - 1, turn = rand() * 2 * Math.PI, c = Math.sqrt(1 - y * y), x = c * Math.sin(turn), z = c * Math.cos(turn);
      const size = 0.015 + 0.12 * rand() ** 4, reach = size * 1.5, lat = Math.asin(y), deep = 0.05 + size * 0.7;
      const top = Math.max(0, Math.floor((0.5 - (lat + reach) / Math.PI) * H)), end = Math.min(H - 1, Math.ceil((0.5 - (lat - reach) / Math.PI) * H));
      for (let j = top; j <= end; j++) for (let i = 0; i < W; i++) {
        const k = j * W + i, dot = X[k] * x + Y[j] * y + Z[k] * z;
        if (dot < 0.98 && dot < Math.cos(reach)) continue;
        const d = Math.acos(Math.min(1, dot)) / size;
        if (d < 1) height[k] += deep * (d * d - 0.75);
        else if (d < 1.5) height[k] += deep * 0.25 * (1.5 - d) * 2;
      }
    }
    const rgb = new Uint8ClampedArray(W * H * 3);
    for (let j = 0; j < H; j++) {
      const stretch = Math.max(0.15, Math.sqrt(1 - Y[j] * Y[j]));
      for (let i = 0; i < W; i++) {
        const k = j * W + i, h = height[k], east = height[j * W + (i + 1) % W], south = height[Math.min(H - 1, j + 1) * W + i];
        // Lit from the upper left, so ground that drops away to the south-east is bright.
        const slope = 1 + rough * 7 * ((h - south) * -0.6 + (east - h) / stretch);
        const t = Math.max(0, Math.min(1, (h - 0.22) / 0.5)) * 2, a = colors[t < 1 ? 0 : 1], b = colors[t < 1 ? 1 : 2], m = t < 1 ? t : t - 1;
        const light = Math.max(0.45, Math.min(1.5, slope));
        for (let q = 0; q < 3; q++) rgb[k * 3 + q] = (a[q] + (b[q] - a[q]) * m) * light;
      }
    }
    return { w: W, h: H, rgb };
  }

  // A square of rough ground lit from the upper left, -1 dark to 1 bright, that
  // tiles without a join.
  function relief(size) {
    const h = new Float32Array(size * size);
    for (let cells = 4, high = 1; cells <= 64; cells *= 2, high *= 0.55) {
      const rand = random(cells), grid = Array.from({ length: cells * cells }, rand), smooth = (v) => v * v * (3 - 2 * v);
      for (let j = 0; j < size; j++) for (let i = 0; i < size; i++) {
        const x = i / size * cells, y = j / size * cells, a = x | 0, b = y | 0, u = smooth(x - a), v = smooth(y - b);
        const a1 = (a + 1) % cells, b1 = ((b + 1) % cells) * cells, b0 = b * cells;
        h[j * size + i] += high * ((grid[b0 + a] * (1 - u) + grid[b0 + a1] * u) * (1 - v) + (grid[b1 + a] * (1 - u) + grid[b1 + a1] * u) * v);
      }
    }
    return Array.from(h, (v, k) => {
      const i = k % size, j = (k - i) / size;
      return Math.max(-1, Math.min(1, 9 * (h[((j + 1) % size) * size + (i + 1) % size] - v)));
    });
  }

  function colorAt(map, lat, lon) {
    const i = Math.floor((lon / 360 + 0.5) * map.w) % map.w, j = Math.max(0, Math.min(map.h - 1, Math.floor((0.5 - lat / 180) * map.h)));
    return [0, 1, 2].map((q) => map.rgb[(j * map.w + (i + map.w) % map.w) * 3 + q]);
  }

  // Colour of the haze at the edge, or null with no air.
  function haze(atmosphere) {
    if (!atmosphere || /^no /i.test(atmosphere)) return null;
    const known = [[/sul(ph|f)ur/i, [232, 208, 96]], [/carbon dioxide/i, [240, 164, 104]], [/ammonia/i, [190, 170, 240]], [/methane/i, [96, 190, 200]],
      [/water/i, [170, 214, 240]], [/oxygen|nitrogen/i, [110, 170, 255]], [/neon|argon|helium/i, [226, 130, 170]]];
    return (known.find(([re]) => re.test(atmosphere)) || [0, [140, 180, 240]])[1];
  }
  return { make, relief, colorAt, haze, random };
})();

// What you sampled there says more than what it was near.
const landingName = (l) => l.bio.length ? l.bio[0] + (l.bio.length > 1 ? ` +${l.bio.length - 1}` : "") : l.near || "Landing";

const BodyGlobe = (() => {
  const SIZE = 460;               // the globe is worked out this many pixels across
  const DEPOSIT = "#d66bd6", LANDING = "#4dd0e1", BIO = "#6bd16b", RIG = "#ffd479";
  const GROUND_M = 60000;         // narrower than this and you're looking at the ground
  const NARROWEST_M = 40;
  // With animations off in the system's settings nothing moves, until you press
  // Spin. That choice is remembered; Stop goes back to following the system.
  const MOVES = "raxxla_globe_moves";
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  let wantsMotion = false;
  try { wantsMotion = localStorage.getItem(MOVES) === "1"; } catch { /* private window */ }
  const still = () => calm.matches && !wantsMotion;
  function allowMotion(on) {
    wantsMotion = on;
    try { if (on) localStorage.setItem(MOVES, "1"); else localStorage.removeItem(MOVES); } catch { /* lasts until reload */ }
  }
  const el = (id) => document.getElementById(id);
  const maps = new Map();

  let name = null, bodies = [], body = null, map = null, picked = null, seq = 0;
  // Everything on screen follows from this: the middle of the view, and how many
  // metres of planet fit across the shorter side.
  let view = { lat: 0, lon: 0, width: 1 };
  let spinning = true, fly = null, frame = 0, last = 0, drag = null, hover = null, pins = [], wired = false, onScreen = true;
  let small = null, table = null;

  const whole = () => body.radius_m * 2.5;            // the planet with a margin
  const grounded = () => view.width < GROUND_M;
  const marks = () => [...body.deposits.map((d) => ({ ...d, kind: "deposit", key: `d${d.uid}` })),
    ...body.landings.map((l) => ({ ...l, kind: "landing", name: landingName(l), key: `l${l.lat},${l.lon},${l.near}` }))];
  const flightWidth = (m) => m.kind === "deposit" ? Math.max(180, (m.span_m || 150) * 1.9) : 1500;

  // --- drawing the planet ---
  function globe(ctx, w, h, per) {          // per: screen pixels per metre
    const r = body.radius_m * per, side = Math.min(2 * r, Math.hypot(w, h)), step = side / SIZE;
    const sizeKey = `${view.lat}|${step / r}`;
    if (!small) { small = document.createElement("canvas"); small.width = small.height = SIZE; }
    const sctx = small.getContext("2d");
    if (!table || table.key !== sizeKey) table = lookup(sizeKey, step / r);
    const img = table.img, out = img.data, src = map.rgb, W = map.w, H = map.h, turn = (GlobeMath.wrap(view.lon) / 360 + 0.5) * W - 0.5 + W;
    for (let n = 0; n < table.count; n++) {
      const u = table.u[n] + turn, v = table.v[n], u0 = Math.floor(u), v0 = v | 0, fu = u - u0, fv = v - v0;
      const a = u0 % W, b = (u0 + 1) % W, top = v0 * W, low = Math.min(H - 1, v0 + 1) * W, light = table.light[n], at = table.at[n];
      const p = (top + a) * 3, q = (top + b) * 3, s = (low + a) * 3, t = (low + b) * 3;
      const wa = (1 - fu) * (1 - fv) * light, wb = fu * (1 - fv) * light, wc = (1 - fu) * fv * light, wd = fu * fv * light;
      out[at] = src[p] * wa + src[q] * wb + src[s] * wc + src[t] * wd;
      out[at + 1] = src[p + 1] * wa + src[q + 1] * wb + src[s + 1] * wc + src[t + 1] * wd;
      out[at + 2] = src[p + 2] * wa + src[q + 2] * wb + src[s + 2] * wc + src[t + 2] * wd;
    }
    sctx.putImageData(img, 0, 0);
    const haze = GlobeSurface.haze(body.atmosphere);
    if (haze) {
      const glow = ctx.createRadialGradient(w / 2, h / 2, r * 0.96, w / 2, h / 2, r * 1.09);
      glow.addColorStop(0, `rgba(${haze},0.55)`); glow.addColorStop(1, `rgba(${haze},0)`);
      ctx.fillStyle = glow; ctx.beginPath(); ctx.arc(w / 2, h / 2, r * 1.09, 0, 7); ctx.fill();
    }
    ctx.imageSmoothingQuality = "high";
    ctx.drawImage(small, w / 2 - side / 2, h / 2 - side / 2, side, side);
    if (haze) {
      const rim = ctx.createRadialGradient(w / 2, h / 2, r * 0.8, w / 2, h / 2, r);
      rim.addColorStop(0, `rgba(${haze},0)`); rim.addColorStop(1, `rgba(${haze},0.35)`);
      ctx.fillStyle = rim; ctx.beginPath(); ctx.arc(w / 2, h / 2, r, 0, 7); ctx.fill();
    }
  }

  // Which bit of the map each pixel shows, before the planet's turn is added.
  // Only a tilt or a zoom changes it, so a spinning planet reuses it.
  function lookup(key, unit) {
    const img = new ImageData(SIZE, SIZE), n = SIZE * SIZE;
    const t = { key, img, count: 0, u: new Float32Array(n), v: new Float32Array(n), light: new Float32Array(n), at: new Int32Array(n) };
    const a0 = view.lat * Math.PI / 180, sin0 = Math.sin(a0), cos0 = Math.cos(a0);
    for (let j = 0; j < SIZE; j++) for (let i = 0; i < SIZE; i++) {
      const x = (i + 0.5 - SIZE / 2) * unit, y = (SIZE / 2 - j - 0.5) * unit, r2 = x * x + y * y;
      if (r2 > 1) continue;
      const z = Math.sqrt(1 - r2), k = t.count++, at = (j * SIZE + i) * 4;
      t.u[k] = Math.atan2(x, z * cos0 - y * sin0) / (2 * Math.PI) * map.w;
      t.v[k] = Math.max(0, Math.min(map.h - 1, (0.5 - Math.asin(Math.max(-1, Math.min(1, y * cos0 + z * sin0))) / Math.PI) * map.h - 0.5));
      t.light[k] = 0.16 + 1.02 * Math.max(0, x * -0.45 + y * 0.4 + z * 0.8);
      t.at[k] = at;
      img.data[at + 3] = 255 * Math.min(1, (1 - Math.sqrt(r2)) / unit + 0.3);
    }
    return t;
  }

  // --- drawing the ground ---
  let grain = null;
  function ground(ctx, w, h, per, alpha) {
    if (!grain) {
      const N = 256, relief = GlobeSurface.relief(N);
      grain = document.createElement("canvas"); grain.width = grain.height = N;
      const g = grain.getContext("2d"), img = g.createImageData(N, N);
      relief.forEach((v, i) => { img.data.fill(v > 0 ? 255 : 0, i * 4, i * 4 + 3); img.data[i * 4 + 3] = Math.min(90, Math.abs(v) * 90); });
      g.putImageData(img, 0, 0);
    }
    const c = GlobeSurface.colorAt(map, view.lat, view.lon);
    ctx.globalAlpha = alpha;
    ctx.fillStyle = `rgb(${c.map((v) => Math.round(v * 0.55))})`; ctx.fillRect(0, 0, w, h);
    // The same texture at every scale, fading between sizes, so a drop never runs out of detail.
    const level = Math.log2(per * 1000), part = level - Math.floor(level);
    const anchor = GlobeMath.toLocal(view.lat, view.lon, ground.lat, ground.lon, body.radius_m);
    for (let i = -1; i <= 2; i++) {
      const scale = 2 ** (i + part), fade = Math.min(1, i === -1 ? part : i === 2 ? 1 - part : 1), tile = 256 * scale;
      const x = ((w / 2 - anchor[0] * per) % tile + tile) % tile, y = ((h / 2 + anchor[1] * per) % tile + tile) % tile;
      ctx.globalAlpha = alpha * fade;
      for (let px = x - tile; px < w; px += tile) for (let py = y - tile; py < h; py += tile) ctx.drawImage(grain, px, py, tile, tile);
    }
    ctx.globalAlpha = 1;
  }

  function outline(ctx, d, screen, per, alpha) {
    const o = d.outline;
    ctx.globalAlpha = alpha;
    if (o) {
      const [cx, cy] = screen(o.origin[0], o.origin[1]);
      ctx.beginPath();
      for (const ring of [o.points, ...o.holes]) { ring.forEach(([e, n], i) => ctx[i ? "lineTo" : "moveTo"](cx + e * per, cy - n * per)); ctx.closePath(); }
      ctx.fillStyle = "rgba(199,80,199,0.35)"; ctx.fill("evenodd");
      ctx.strokeStyle = DEPOSIT; ctx.lineWidth = 2; ctx.stroke();
    }
    if (per * 80 > 26) for (const r of d.rigs) {
      const [x, y] = screen(r.lat, r.lon);
      ctx.beginPath(); ctx.arc(x, y, 12, 0, 7); ctx.fillStyle = "#0a0e1a"; ctx.fill(); ctx.strokeStyle = RIG; ctx.lineWidth = 2; ctx.stroke();
      ctx.fillStyle = RIG; ctx.font = "700 13px 'Segoe UI', sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(r.name, x, y + 0.5);
    }
    ctx.globalAlpha = 1;
  }

  function draw() {
    const cv = el("globe-canvas"), w = cv.clientWidth, h = cv.clientHeight, dpr = Math.min(2, window.devicePixelRatio || 1);
    if (!body || !map || !w || !h) return;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const ctx = cv.getContext("2d"), per = Math.min(w, h) / view.width;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const rand = GlobeSurface.random(3);
    for (let i = 0; i < 150; i++) { ctx.fillStyle = `rgba(216,225,242,${(0.15 + 0.55 * rand()).toFixed(2)})`; ctx.fillRect(rand() * w, rand() * h, 1.2, 1.2); }

    // From space the planet, close up flat ground, and a fade between them.
    const down = Math.max(0, Math.min(1, Math.log(GROUND_M * 4 / view.width) / Math.log(4)));
    if (down < 1) globe(ctx, w, h, per);
    if (down > 0) ground(ctx, w, h, per, down);
    const screen = (lat, lon) => {
      if (down === 1) { const [e, n] = GlobeMath.toLocal(lat, lon, view.lat, view.lon, body.radius_m); return [w / 2 + e * per, h / 2 - n * per, 1]; }
      const p = GlobeMath.project(lat, lon, view.lat, view.lon), r = body.radius_m * per;
      return [w / 2 + p.x * r, h / 2 - p.y * r, p.z];
    };
    for (const d of body.deposits) { const p = screen(d.lat, d.lon); if (down > 0 && p[2] > 0 && p[0] > -4000 && p[0] < w + 4000) outline(ctx, d, screen, per, down); }

    pins = [];
    const shown = marks().map((m) => ({ m, p: screen(m.lat, m.lon) })).filter(({ p }) => p[2] > 0.02 && p[0] > -20 && p[0] < w + 20 && p[1] > -20 && p[1] < h + 20);
    const rank = ({ m }) => (m.key === picked ? 0 : m === hover || m.key === hover ? 1 : m.kind === "deposit" ? 2 : 3);
    shown.sort((a, b) => rank(a) - rank(b));
    for (const { m, p } of [...shown].reverse()) {
      const on = m.key === picked || m.key === hover, color = m.kind === "deposit" ? DEPOSIT : m.bio.length ? BIO : LANDING, big = m.kind === "deposit";
      pins.unshift({ m, x: p[0], y: p[1] });
      // Close up, the outline says where it is.
      if (big && m.outline && per * m.span_m > 40) continue;
      const pulse = on || big ? 1 + 0.25 * Math.sin(last / 350) * (still() ? 0 : 1) : 1, r = big ? 5.5 : 3.5;
      const glow = ctx.createRadialGradient(p[0], p[1], 0, p[0], p[1], r * 3.4 * pulse);
      glow.addColorStop(0, `${color}aa`); glow.addColorStop(1, `${color}00`);
      ctx.fillStyle = glow; ctx.beginPath(); ctx.arc(p[0], p[1], r * 3.4 * pulse, 0, 7); ctx.fill();
      ctx.fillStyle = color; ctx.beginPath(); ctx.arc(p[0], p[1], r, 0, 7); ctx.fill();
      ctx.strokeStyle = on ? "#fff" : "#0a0e1a"; ctx.lineWidth = on ? 2 : 1; ctx.stroke();
    }
    // Names go on in order of interest, and one that would cover another is left off.
    const taken = [[w - 330, 0, 330, 44]];
    ctx.font = "600 12.5px 'Segoe UI', 'Noto Sans', sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "middle";
    for (const { m, p } of shown) {
      if (big(m) && down === 1 && m.outline && per * m.span_m > 40) continue;
      const text = m.name.length > 34 ? `${m.name.slice(0, 33)}…` : m.name, tw = ctx.measureText(text).width + 10;
      const x = p[0] + 10 + tw > w ? p[0] - 10 - tw : p[0] + 10, box = [x, p[1] - 9, tw, 18];
      if (taken.some((t) => box[0] < t[0] + t[2] && t[0] < box[0] + box[2] && box[1] < t[1] + t[3] && t[1] < box[1] + box[3])) continue;
      taken.push(box);
      ctx.fillStyle = "rgba(10,14,26,0.72)"; ctx.fillRect(...box);
      ctx.fillStyle = m.key === picked ? "#ffffff" : m.kind === "deposit" ? "#f0b4f0" : m.bio.length ? "#b9ecb9" : "#a6e8f0"; ctx.fillText(text, x + 5, p[1] + 0.5);
    }
    if (down === 1) scaleBar(ctx, w, h, per);
    el("globe-back").classList.toggle("hidden", view.width > whole() * 0.75);
    el("globe-spin").classList.toggle("hidden", view.width <= whole() * 0.75);
  }
  const big = (m) => m.kind === "deposit";

  function scaleBar(ctx, w, h, per) {
    const most = w * 0.25 / per, ten = 10 ** Math.floor(Math.log10(most)), len = [5, 2, 1].map((n) => n * ten).find((n) => n <= most);
    ctx.strokeStyle = ctx.fillStyle = "#d8e1f2"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(16, h - 18); ctx.lineTo(16 + len * per, h - 18); ctx.stroke();
    ctx.font = "13px 'Segoe UI', sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "alphabetic"; ctx.fillText(len < 1000 ? `${len} m` : `${(len / 1000).toLocaleString()} km`, 16, h - 25);
    ctx.beginPath(); ctx.moveTo(26, 16); ctx.lineTo(33, 36); ctx.lineTo(26, 32); ctx.lineTo(19, 36); ctx.closePath(); ctx.fill();
    ctx.textAlign = "center"; ctx.fillText("N", 26, 50);
  }

  // --- moving ---
  function tick(now) {
    frame = 0;
    const dt = Math.min(60, now - last); last = now;
    if (!el("globe-canvas").offsetParent || !onScreen || document.hidden) return;     // wakes again when it's back in sight
    if (fly) {
      const t = Math.min(1, (now - fly.start) / fly.ms);
      view = GlobeMath.flight(fly.from, fly.to, t);
      if (t >= 1) { const done = fly.done; fly = null; if (done) done(); }
    } else if (spinning && !drag && !hover && view.width > whole() * 0.75) view.lon = GlobeMath.wrap(view.lon - dt * 0.006);
    draw();
    wake();
  }
  // Keep going only while something moves.
  function wake(once) {
    if (!frame && (once || fly || (spinning && body) || (picked && !still()))) frame = requestAnimationFrame(tick);
  }
  function goTo(to, done) {
    if (still()) { view = { ...to }; if (done) done(); }
    else fly = { from: { ...view }, to, start: performance.now(), ms: 2600, done };
    if (fly) last = fly.start;
    wake(true);
  }
  function pick(key) {
    const m = marks().find((x) => x.key === key);
    if (!m) return;
    picked = key; hover = null; setSpin(false);
    ground.lat = m.lat; ground.lon = m.lon;
    side();
    goTo({ lat: m.lat, lon: m.lon, width: flightWidth(m) });
  }
  function back() {
    picked = null; side();
    goTo({ lat: Math.max(-35, Math.min(35, view.lat)), lon: view.lon, width: whole() });
  }
  function zoom(by) {
    fly = null;
    view.width = Math.max(NARROWEST_M, Math.min(whole(), view.width * by));
    if (!grounded() || ground.lat == null) { ground.lat = view.lat; ground.lon = view.lon; }
    wake(true);
  }
  function setSpin(on) {
    spinning = on;
    el("globe-spin").textContent = on ? "Stop spinning" : "Spin";
    if (on) wake(true);
  }
  function slide(dx, dy) {              // screen pixels, as a drag
    const cv = el("globe-canvas"), per = Math.min(cv.clientWidth, cv.clientHeight) / view.width;
    const deg = 180 / Math.PI / body.radius_m / per;
    view.lat = Math.max(-89, Math.min(89, view.lat + dy * deg));
    view.lon = GlobeMath.wrap(view.lon - dx * deg / Math.max(0.2, Math.cos(view.lat * Math.PI / 180)));
    fly = null;
    wake(true);
  }

  // --- the list beside it ---
  const spot = (m) => `${m.lat.toFixed(4)}, ${m.lon.toFixed(4)}`;
  function card() {
    const m = picked && marks().find((x) => x.key === picked);
    const copy = (text) => `${esc(text)} <button type="button" class="copy-name" data-copy="${esc(text)}" title="Copy coordinates">⧉</button>`;
    if (!m) {
      const facts = [body.type, `${fmtMetres(body.radius_m)} radius`, body.gravity_g != null && `${body.gravity_g} g`, body.temperature_k != null && `${body.temperature_k} K`].filter(Boolean);
      const named = new Set(body.landings.map((l) => l.near).filter((n) => /^Mining location/.test(n || ""))).size;
      return `<h4>${esc(body.name)}</h4><p>${esc(facts.join(" · "))}</p>${body.atmosphere ? `<p class="muted">${esc(capName(body.atmosphere))}</p>` : ""}`
        + (body.locations ? `<p class="muted">${esc(body.locations)} mining locations. ${named ? `You've landed near ${esc(named)}; the scan doesn't say where the rest are.` : "The scan doesn't say where they are."}</p>` : "");
    }
    if (m.kind === "landing") return `<h4>${esc(m.bio.length ? m.bio.join(", ") : m.near || "Landing")}</h4><p>${copy(spot(m))}</p>`
      + `<p class="muted">${m.bio.length ? `Your ship's spot. You sampled ${m.bio.length > 1 ? "these" : "this"} from here${m.near ? `, near ${esc(m.near)}` : ""}.` : m.near ? "Your ship's spot. This was the nearest thing to it." : "Your ship's spot."}</p>`
      + `<p class="muted">${m.times > 1 ? `Landed ${esc(m.times)} times, ${esc((m.first || "").slice(0, 10))} to ${esc((m.last || "").slice(0, 10))}` : `Landed ${esc((m.last || "").slice(0, 10))}`}</p>`;
    const tons = Object.entries(m.tons).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${v.toLocaleString()} t ${k}`).join(", ");
    return `<h4>${esc(m.name)}</h4><p>${copy(spot(m))}</p>`
      + `<p>${m.span_m ? `${esc(fmtMetres(m.span_m))} across, ${esc(m.area_m2.toLocaleString())} m²` : "No outline yet"}</p>`
      + (tons ? `<p>${esc(tons)} mined</p>` : "") + m.rigs.map((r) => `<p>Rig ${esc(r.name)} ${copy(`${r.lat.toFixed(6)}, ${r.lon.toFixed(6)}`)}</p>`).join("")
      + (m.outline && m.outline.doubts.length ? `<p class="muted">Outline is rough: ${esc(m.outline.doubts.join(", "))}</p>` : "");
  }
  function list() {
    const row = (m, extra) => `<button type="button" data-globe-pin="${esc(m.key)}"${m.key === picked ? ' class="on"' : ""}><span>${esc(m.name)}</span><span class="muted">${esc(extra)}</span></button>`;
    const all = marks(), d = all.filter(big), l = all.filter((m) => !big(m));
    return (d.length ? `<h5>Deposits</h5>${d.map((m) => row(m, m.location_no ? `Location ${m.location_no}` : "")).join("")}` : "")
      + (l.length ? `<h5>Landings</h5>${l.map((m) => row(m, m.times > 1 ? `${m.times} times` : (m.last || "").slice(0, 10))).join("")}` : "");
  }
  function side() {
    el("globe-bodies").innerHTML = bodies.map((b) => `<button type="button" class="btn-link cr-pill${b === body ? " on" : ""}" data-globe-body="${esc(b.id)}" aria-pressed="${b === body}">${esc(b.name)}</button>`).join("");
    el("globe-card").innerHTML = card();
    const box = el("globe-list"), top = box.scrollTop;
    box.innerHTML = list(); box.scrollTop = top;
    el("globe-canvas").setAttribute("aria-label", `${body.body}, with ${body.deposits.length} deposits and ${body.landings.length} landings. Arrow keys turn it, plus and minus zoom.`);
  }

  function open(b) {
    body = b; picked = null; hover = null; fly = null; table = null; ground.lat = null;
    const first = marks()[0];
    view = { lat: Math.max(-25, Math.min(25, first.lat)), lon: first.lon, width: whole() };
    side();
    const key = b.body;
    if (!maps.has(key)) {
      map = null;
      setTimeout(() => {                // lets the page show first; it takes a moment
        if (body !== b) return;
        if (maps.size > 7) maps.delete(maps.keys().next().value);
        maps.set(key, GlobeSurface.make(b.body, b.type, !!GlobeSurface.haze(b.atmosphere)));
        map = maps.get(key); wake(true);
      }, 30);
    } else map = maps.get(key);
    wake(true);
  }

  function wire() {
    wired = true;
    const cv = el("globe-canvas");
    setSpin(!still());
    el("globe-back").addEventListener("click", back);
    el("globe-spin").addEventListener("click", () => { if (calm.matches) allowMotion(!spinning); setSpin(!spinning); });
    el("globe-in").addEventListener("click", () => zoom(0.6));
    el("globe-out").addEventListener("click", () => zoom(1 / 0.6));
    el("globe-bodies").addEventListener("click", (e) => {
      const b = e.target.closest("[data-globe-body]");
      if (b) open(bodies.find((x) => String(x.id) === b.dataset.globeBody));
    });
    el("globe-list").addEventListener("click", (e) => { const b = e.target.closest("[data-globe-pin]"); if (b) pick(b.dataset.globePin); });
    const under = (e) => {
      const r = cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
      return pins.map((p) => ({ ...p, d: Math.hypot(p.x - x, p.y - y) - (big(p.m) ? 4 : 0) })).filter((p) => p.d < 13).sort((a, b) => a.d - b.d)[0];
    };
    cv.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, moved: 0 }; cv.setPointerCapture(e.pointerId); cv.classList.add("dragging"); });
    cv.addEventListener("pointermove", (e) => {
      if (!body) return;
      if (!drag) {
        const hit = under(e), key = hit ? hit.m.key : null;
        cv.style.cursor = key ? "pointer" : "";
        if (key !== hover) { hover = key; wake(true); }
        return;
      }
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.moved += Math.abs(dx) + Math.abs(dy); drag.x = e.clientX; drag.y = e.clientY;
      if (drag.moved > 4) { hover = null; slide(dx, dy); }
    });
    cv.addEventListener("pointerup", (e) => { const hit = drag && drag.moved <= 4 && under(e); drag = null; cv.classList.remove("dragging"); if (hit) pick(hit.m.key); else wake(true); });
    cv.addEventListener("pointercancel", () => { drag = null; cv.classList.remove("dragging"); wake(true); });
    cv.addEventListener("pointerleave", () => { if (hover) { hover = null; wake(true); } });
    // The page scrolls with the wheel too, so the planet only takes it once you've clicked it.
    cv.addEventListener("wheel", (e) => { if (document.activeElement !== cv || !body) return; e.preventDefault(); zoom(Math.exp(e.deltaY * 0.0015)); }, { passive: false });
    cv.addEventListener("keydown", (e) => {
      const by = { ArrowLeft: [40, 0], ArrowRight: [-40, 0], ArrowUp: [0, 40], ArrowDown: [0, -40] }[e.key];
      if (by) slide(...by); else if (e.key === "+" || e.key === "=") zoom(0.6); else if (e.key === "-") zoom(1 / 0.6); else if (e.key === "Escape") back(); else return;
      e.preventDefault();
    });
    new ResizeObserver(() => wake(true)).observe(cv);
    new IntersectionObserver((seen) => { onScreen = seen[seen.length - 1].isIntersecting; if (onScreen) wake(true); }).observe(cv);
    document.addEventListener("visibilitychange", () => wake(true));
  }

  // Called on every redraw of System Info. The same system keeps its view.
  async function show(system) {
    const mine = ++seq, box = el("sysinfo-globe");
    if (!system) { box.classList.add("hidden"); return; }
    let doc = null;
    try { doc = await api(`/api/system/${encodeURIComponent(system)}/globe`); } catch { /* handled below */ }
    if (mine !== seq) return;
    const found = (doc && doc.bodies) || [], same = system === name && body && found.find((b) => b.id === body.id);
    if (!doc || doc.error) { if (system !== name) box.classList.add("hidden"); return; }
    name = system; bodies = found;
    box.classList.toggle("hidden", !found.length);
    if (!found.length) { body = null; return; }
    if (!wired) wire();
    if (same) { body = same; if (picked && !marks().some((m) => m.key === picked)) picked = null; side(); wake(true); } else open(found[0]);
  }
  return { show, state: () => ({ view, body, picked, spinning, flying: !!fly, pins, down: grounded() }) };
})();
