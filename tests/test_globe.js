// The planet view's sums and its made-up surface (static/globe.js).
//
// Run via ./run_tests.sh, or directly:  node tests/test_globe.js

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "globe.js"), "utf8");
const { M, S, N } = new Function(`${src.slice(0, src.indexOf("const BodyGlobe ="))} return { M: GlobeMath, S: GlobeSurface, N: landingName };`)();

let pass = 0, fail = 0;
function check(name, cond) { if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); } }
const close = (a, b, by = 1e-6) => Math.abs(a - b) <= by;

const mid = M.project(20, 30, 20, 30);
check("the middle of the view is the middle of the disc", close(mid.x, 0) && close(mid.y, 0) && close(mid.z, 1));
check("east is right", M.project(0, 10, 0, 0).x > 0 && M.project(0, -10, 0, 0).x < 0);
check("north is up", M.project(10, 0, 0, 0).y > 0 && M.project(50, 0, 40, 0).y > 0);
check("the far side faces away", M.project(0, 180, 0, 0).z < 0 && M.project(0, 91, 0, 0).z < 0);
check("across the date line", close(M.project(0, -175, 0, 175).x, Math.sin(Math.PI / 18)));
let worst = 0;
for (const [la, lo] of [[0, 0], [34.66, -32.29], [-60, 170], [80, -179]]) for (const [dx, dy] of [[0, 0], [0.5, 0.2], [-0.7, 0.6], [0.1, -0.9]]) {
  const g = M.unproject(dx, dy, la, lo), p = M.project(g.lat, g.lon, la, lo);
  worst = Math.max(worst, Math.abs(p.x - dx), Math.abs(p.y - dy));
}
check("a click finds the place drawn there", worst < 1e-9);
check("off the disc is nowhere", M.unproject(0.8, 0.8, 0, 0) === null);

// The same answer as deposit_shape.py's to_local for HIP 14480 B 5 a, rig 1 to rig 2.
const [e, n] = M.toLocal(34.660034, -32.289711, 34.66222, -32.290646, 1840609.5);
check("metres match the deposit code", close(e, 24.71, 0.01) && close(n, -70.22, 0.01));
const back = M.toLatLon(e, n, 34.66222, -32.290646, 1840609.5);
check("and back", close(back[0], 34.660034, 1e-9) && close(back[1], -32.289711, 1e-9));

const from = { lat: 10, lon: 170, width: 5e6 }, to = { lat: -20, lon: -170, width: 200 };
const start = M.flight(from, to, 0), end = M.flight(from, to, 1), half = M.flight(from, to, 0.45);
check("a flight starts where you are", close(start.lat, 10) && close(start.lon, 170) && close(start.width, 5e6, 1));
check("and ends on the spot", close(end.lat, -20) && close(end.lon, -170) && close(end.width, 200, 1e-3));
check("the short way round, turned before it's low", close(half.lon, -170) && half.width > 5e5);

const one = S.make("HIP 14480 B 4", "High metal content body", true), same = S.make("HIP 14480 B 4", "High metal content body", true);
const other = S.make("HIP 14480 B 5 a", "Rocky body", false);
check("a planet always looks the same", Buffer.compare(Buffer.from(one.rgb), Buffer.from(same.rgb)) === 0);
check("two planets look different", Buffer.compare(Buffer.from(one.rgb), Buffer.from(other.rgb)) !== 0);
const { w, h, rgb } = other;
const step = (x0, x1) => { let s = 0; for (let j = 40; j < h - 40; j++) s += Math.abs(rgb[(j * w + x0) * 3] - rgb[(j * w + x1) * 3]); return s / (h - 80); };
check("no seam down the back", step(w - 1, 0) < 2.5 * step(300, 301) + 3);
let sum = 0, sq = 0;
for (let i = 0; i < rgb.length; i += 3) { sum += rgb[i]; sq += rgb[i] ** 2; }
const mean = sum / (rgb.length / 3), spread = Math.sqrt(sq / (rgb.length / 3) - mean ** 2);
check("neither black, white nor flat", mean > 50 && mean < 200 && spread > 10);
check("a colour for every corner", [[90, 180], [-90, -180], [0, 0]].every(([a, b]) => S.colorAt(other, a, b).every(Number.isFinite)));
const g = S.relief(256), jump = (f) => { let t = 0; for (let k = 0; k < 256; k++) t += f(k); return t / 256; };
check("the ground tiles without a join", jump((k) => Math.abs(g[k * 256 + 255] - g[k * 256])) < 2 * jump((k) => Math.abs(g[k * 256 + 99] - g[k * 256 + 100])) + 0.02
  && jump((k) => Math.abs(g[255 * 256 + k] - g[k])) < 2 * jump((k) => Math.abs(g[99 * 256 + k] - g[100 * 256 + k])) + 0.02);
check("haze only with air", S.haze(null) === null && S.haze("No atmosphere") === null && S.haze("thin carbon dioxide atmosphere")[0] === 240 && S.haze("thin sulfur dioxide atmosphere")[0] === 232);

check("a landing is named after what you sampled", N({ bio: ["Tussock Cultro"], near: "Camp" }) === "Tussock Cultro" && N({ bio: ["A b", "C d", "E f"] }) === "A b +2");
check("or what it was near", N({ bio: [], near: "Camp" }) === "Camp" && N({ bio: [], near: null }) === "Landing");

console.log(`globe: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
