// The 1984 galaxies (static/elite84.js) and the story's timing and camera (static/story.js).
//
// Run via ./run_tests.sh, or directly:  node tests/test_raxxla_story.js
const fs = require("fs"), path = require("path");
const read = (f) => fs.readFileSync(path.join(__dirname, "..", f), "utf8");
const until = (f, mark) => { const s = read(f), end = s.indexOf(mark); if (end < 0) { console.error("could not find " + mark); process.exit(1); } return s.slice(0, end); };
const { M, E, S } = new Function(until("static/galaxy.js", "// The painted galaxy") + until("static/elite84.js", "// The two charts") + until("static/story.js", "const RaxxlaStory = ") + "; return { M: GalaxyMath, E: Elite84, S: StoryMath };")();

let pass = 0, fail = 0;
function check(name, cond, detail) { if (cond) pass++; else { fail++; console.log("  FAIL: " + name + (detail === undefined ? "" : " " + JSON.stringify(detail))); } }

// Lave as the 1984 game showed it.
const one = E.galaxy(1), by = (n) => one.find((s) => s.name === n), lave = by("Lave");
check("Lave is the eighth world", lave.i === 7 && lave.x === 20 && lave.y === 173, lave);
check("Lave reads as it did", lave.economy === "Rich agricultural" && lave.government === "Dictatorship" && lave.tech === 5 && lave.population === 2.5 && lave.productivity === 7000 && lave.radius === 4116 && lave.species === "Human colonials", lave);
check("Diso has its cats", by("Diso").species === "Black furry felines", by("Diso").species);
for (let n = 1; n <= 8; n++) check(`galaxy ${n} has 256 worlds`, E.galaxy(n).length === 256 && E.galaxy(n).every((s) => s.name.length > 1));
check("the galaxies differ", E.galaxy(2)[7].name !== "Lave");
check("Lave to Diso is 3.6 LY", Math.abs(E.apart(lave, by("Diso")) - 3.6) < 1e-9);
const way = E.route(1, lave, by("Tionisla"));
check("every jump on a route is within the fuel", way.length > 1 && way.every((s, i) => !i || E.apart(way[i - 1], s) <= 7));
check("staying put is no jumps", E.route(1, lave, lave).length === 1);

// The story says ten worlds are within 2 LY of the old chart, on one flat sheet.
const table = [...read("raxxla_story.py").matchAll(/"([A-Z][a-z]+)": \[([-\d., ]+)\]/g)].map((m) => [m[1], m[2].split(",").map(Number)]).filter(([n]) => by(n));
check("every old world is on the first chart", table.length === 29, table.length);
const held = table.filter(([n, p]) => { const c = S.onChart(by(n)); return Math.hypot(p[0] - c[0], p[2] - c[2]) < 2; });
check("ten hardly moved", held.length === 10, held.map((h) => h[0]));
check("on one flat sheet", held.every(([, p]) => p[1] === 48.75));
const marked = read("static/story.js").match(/real: 1, mark: \[([^\]]+)\]/)[1].match(/[A-Z][a-z]+/g);
check("the story marks those ten", marked.sort().join() === held.map((h) => h[0]).sort().join(), marked);

// Timing and camera.
const view = { w: 1100, h: 620 }, chapter = { scenes: [{ ms: 5000, at: [0, 0, 0], span: [100, 50] }, { ms: 6000, at: [500, 0, 900], span: [20, 10], tilt: 1, drift: 0.1 }, { ms: 5000, at: [0, 0, 0], span: [100, 50] }] };
check("length adds up", S.length(chapter) === 16000);
check("the first scene comes first", S.scene(chapter, 0).i === 0 && S.scene(chapter, 4999).i === 0 && S.scene(chapter, 5000).i === 1);
check("the end stays on the last scene", S.scene(chapter, 99999).i === 2 && S.scene(chapter, 99999).part === 1);
let worst = 0, last = S.camera(chapter, 0, view), jump = 0;
for (let t = 16; t < 16000; t += 16) {
  const cam = S.camera(chapter, t, view);
  if (![...cam.at, cam.dist, cam.yaw, cam.tilt].every(Number.isFinite) || cam.dist <= 0) worst++;
  jump = Math.max(jump, Math.abs(cam.yaw - last.yaw), Math.abs(Math.log(cam.dist / last.dist)));
  last = cam;
}
check("the camera is always somewhere", worst === 0);
check("the camera never jumps", jump < 0.06, jump);
for (const v of [view, { w: 360, h: 640 }, { w: 1900, h: 500 }]) {
  const l = M.lens(S.camera({ scenes: [{ ms: 1000, at: [0, 0, 0], span: [108, 56] }] }, 0, v), v), a = l.project([-54, 0, 28]), b = l.project([54, 0, -28]);
  check(`a shot fits ${v.w} by ${v.h}`, a[0] >= 0 && a[1] >= 0 && b[0] <= v.w && b[1] <= v.h, [a, b]);
}
// Constellations: a W from Sol, not mirrored, and something else from the side.
const stars = [...read("static/story.js").match(/Cassiopeia: (\[\[.*\]\]\]),/)[1].replace("GAMMA", "[-455.3125, -17.9375, -306.4375]").matchAll(/\[(-?[\d.]+), (-?[\d.]+), (-?[\d.]+)\]/g)].map((m) => m.slice(1).map(Number));
const w = S.figure(stars, 0, view), xs = w.map((p) => p[0]);
check("Cassiopeia has five stars", stars.length === 5);
check("they run right to left, as in the sky", xs.every((x, i) => !i || x < xs[i - 1]), xs);
check("they zigzag like a W", [1, 2, 3].every((i) => Math.sign(w[i][1] - w[i - 1][1]) !== Math.sign(w[i + 1][1] - w[i][1])), w);
for (let turn = 0; turn <= 1.15; turn += 0.05) check("the figure stays in the window", S.figure(stars, turn, view).every((p) => p[0] >= 0 && p[0] <= view.w && p[1] >= 0 && p[1] <= view.h * 0.7), turn);
const side = S.figure(stars, 1.15, view).map((p) => p[0]);
check("from the side it's no longer a W", !side.every((x, i) => !i || x < side[i - 1]), side);
// The places on the end cards are where the film shows them.
const film = read("static/story.js"), py = read("raxxla_story.py");
for (const n of ["GAMMA", "SIREN", "ALPHERATZ", "DELPHI", "PARECO", "ARTEMIS"]) { const at = film.match(new RegExp(`\\b${n} = (\\[[^\\]]+\\])`))[1]; check(`${n} is the same in both files`, py.includes(at), at); }
check("cut goes straight there", S.camera(chapter, 5001, view, true).at[0] === 500);

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
