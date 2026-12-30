// The Galaxy Map's sums (static/galaxy.js: GalaxyMath). The old map drew the galaxy
// mirrored, as if seen from underneath; the places here say which way round it goes.
//
// Run via ./run_tests.sh, or directly:  node tests/test_galaxy_map.js
const fs = require("fs");
const path = require("path");
const read = (f) => fs.readFileSync(path.join(__dirname, "..", "static", f), "utf8");
const src = read("galaxy.js"), end = src.indexOf("const GalaxyMap = ");
if (end < 0) { console.error("could not locate GalaxyMath"); process.exit(1); }
const M = new Function(src.slice(0, end) + "; return GalaxyMath;")();

let pass = 0, fail = 0;
function check(name, cond, detail) { if (cond) pass++; else { fail++; console.log("  FAIL: " + name + (detail === undefined ? "" : " " + JSON.stringify(detail))); } }
const close = (a, b, by = 1e-6) => a.every((v, i) => Math.abs(v - b[i]) <= by);

const SOL = [0, 0, 0], CORE = [25.2, -20.9, 25899], COLONIA = [-9530.5, -910.3, 19808.1], PLEIADES = [-81, -149, -343];
const view = { w: 1000, h: 600 }, places = [SOL, CORE, COLONIA, [20000, 500, 50000]];
const start = { at: [0, 0, 0], yaw: 0, tilt: 0.82, dist: 100 };
const on = (p) => p && p[0] >= 0 && p[0] <= view.w && p[1] >= 0 && p[1] <= view.h;

for (const tilt of [0, 0.82, M.LEVEL - 0.03]) {
  const cam = M.fit({ ...start, tilt }, view, places), l = M.lens(cam, view);
  check(`tilt ${tilt}: everything fits`, places.every((p) => on(l.project(p))));
  if (tilt > 1) { check("from the side, north is up", l.project([0, 1000, 0])[1] < l.project(SOL)[1]); continue; }
  const [sol, core, colonia, pleiades] = [SOL, CORE, COLONIA, PLEIADES].map(l.project);
  check(`tilt ${tilt}: the core is up the screen from Sol`, core[1] < sol[1]);
  check(`tilt ${tilt}: Colonia is left of the core and below it`, colonia[0] < core[0] && colonia[1] > core[1]);
  check(`tilt ${tilt}: the Pleiades are left of Sol, away from the core`, pleiades[0] < sol[0] && pleiades[1] > sol[1]);
}

// Moving like the game: along the plane, never off it.
const cam = { ...start, at: [10, -35.5, 20], yaw: 0.7 };
M.slide(cam, view, 120, -80);
check("a drag never changes your height", cam.at[1] === -35.5);
const flat = { ...start, tilt: 0 }, was = M.lens(flat, view).project([5, 0, 5]);
M.slide(flat, view, 30, 20);
const now = M.lens(flat, view).project([5, 0, 5]);
check("the map follows the pointer", close(now.slice(0, 2), [was[0] + 30, was[1] + 20]));
const far = { ...start, dist: 1000 }, near = { ...start, dist: 10 };
M.slide(far, view, 50, 0); M.slide(near, view, 50, 0);
check("closer in, the same drag moves you less", Math.abs(far.at[0] / near.at[0] - 100) < 1e-6);
const held = { ...start, at: PLEIADES.slice() };
M.turn(held, 1.3, -0.4); held.dist = 25;
check("what you picked stays in the middle when you turn, tilt and zoom", close(M.lens(held, view).project(PLEIADES).slice(0, 2), [500, 300]));
for (const by of [99, -99]) { M.turn(held, 0, by); check("never seen from underneath", M.axes(held).near[1] >= -1e-9); }
check("nothing behind you is drawn", M.lens(start, view).project([0, 500, -500]) === null);

// Regions: closed outlines that agree with where things are.
const shapes = JSON.parse(read("regions.json")), region = (x, z) => shapes.regions.filter((r) => M.inside(M.outline(r, shapes.borders), x, z)).map((r) => r.name);
check("all 42 regions", shapes.regions.length === 42);
check("Sol is in the Inner Orion Spur", close([region(0, 0).length], [1]) && region(0, 0)[0] === "Inner Orion Spur", region(0, 0));
check("Sagittarius A* is in the Galactic Centre", region(CORE[0], CORE[2])[0] === "Galactic Centre");
check("every region's name sits inside it", shapes.regions.every((r) => region(...r.at).join() === r.name), shapes.regions.filter((r) => region(...r.at).join() !== r.name).map((r) => r.name));
check("every outline is a closed ring", shapes.regions.every((r) => r.rings.every((ring) => {
  const ends = ring.map((n) => { const b = shapes.borders[Math.abs(n) - 1], e = [b.slice(0, 2), b.slice(-2)]; return n < 0 ? e.reverse() : e; });
  return ends.every((e, i) => close(e[1], ends[(i + 1) % ends.length][0]));
})));

// Flights: only what was really flown.
const jump = (system, star_pos, event = "FSDJump", jump_dist) => ({ system, star_pos, event, jump_dist, timestamp: "2026-01-01T00:00:00Z" });
const legs = M.legs([jump("A", [0, 0, 0], "Location"), jump("B", [30, 0, 0], "FSDJump", 30), jump("C", [900, 0, 0], "FSDJump", 40),
  jump("D", [900, 400, 0], "CarrierJump"), jump("E", [0, 0, 0], "Location"), jump("F", [0, 9000, 0], "CarrierJump")]);
check("a gap in the journals isn't drawn as a flight", legs.map((l) => (l.from ? 1 : 0)).join("") === "010100", legs.map((l) => !!l.from));
check("carrier jumps are known", legs[3].carrier && !legs[1].carrier);

// Colored by power: what each system looks like.
const NOW = Date.parse("2026-12-29T00:00:00Z"), pp = (more) => ({ power: null, state: "Unoccupied", seen_at: "2026-12-28T00:00:00Z", race: [], leading: [], ...more });
const mark = (more, only = null) => M.powerMark(more && pp(more), NOW, only);
check("the kinds of system", [null, {}, { leading: ["A"] }, { leading: ["A", "B"] }, { power: "A", state: "Exploited" }, { power: "A", state: "Stronghold" }].map((x) => mark(x).kind).join() === "none,open,moving,contested,held,stronghold");
check("stronger is bigger", mark({ power: "A", state: "Stronghold" }).size > mark({ power: "A", state: "Fortified" }).size && mark({ power: "A", state: "Fortified" }).size > mark({ power: "A", state: "Exploited" }).size);
check("old news fades", mark({ seen_at: "2026-12-28T00:00:00Z" }).alpha > mark({ seen_at: "2026-12-10T00:00:00Z" }).alpha && mark({ seen_at: "2026-12-10T00:00:00Z" }).alpha > mark({ seen_at: "2026-06-10T00:00:00Z" }).alpha);
check("picking a power dims the others", mark({ power: "A", state: "Exploited" }, "A").alpha === 1 && mark({ leading: ["A", "B"] }, "B").alpha === 1 && mark({ power: "B", state: "Exploited" }, "A").alpha < 0.2 && mark(null, "A").alpha < 0.2);

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
