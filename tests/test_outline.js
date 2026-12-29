// Deposit outline detection (static/app.js: "outline detection" helpers and the
// saved outline's drawing). Synthetic pictures only, no canvas needed.
//
// Run via ./run_tests.sh, or directly:  node tests/test_outline.js
const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const cut = (a, b) => {
  const s = src.indexOf(a), e = src.indexOf(b, s);
  if (s < 0 || e < 0) { console.error(`could not locate ${a}`); process.exit(1); }
  return src.slice(s, e);
};
const H = new Function(`${require("./app_escape")}
  ${cut("function fmtMetres(", "const fmtHeading")}
  const fmtHeading = (h) => String(h);
  ${cut("function depositRange(", "// Parked, an old timestamp")}
  ${cut("const SPOT_NAMES", "// The spots, with live")}
  ${cut("// --- outline detection:", "// A shot is identified by its time")}
  ${cut("const OUTLINE_MAX_ZOOM", "function outlineClick(")}
  return { outlineThreshold, outlineRegion, outlineLoops, outlineSimplify, paintOutline, shapeBlock, shapeSvg, depositPicture, shapeCheckText, spotGuide, layoutText, outlineView, outlineZoomed };`)();
module.exports = H;

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) pass++; else { fail++; console.log("  FAIL: " + name + (detail === undefined ? "" : "\n         " + detail)); }
}

const W = 200, HT = 120, GROUND = [31, 13, 7], PURPLE = [54, 12, 38];
function picture(isPurple, ground = GROUND, purple = PURPLE) {
  const d = new Uint8ClampedArray(W * HT * 4);
  for (let y = 0; y < HT; y++) for (let x = 0; x < W; x++) d.set([...(isPurple(x, y) ? purple : ground), 255], (y * W + x) * 4);
  return d;
}
{
  const near = (a, b) => Math.abs(a - b) < 1e-9, all = { z: 1, x: 0, y: 0 };
  const v = H.outlineZoomed(all, 4, [300, 200], 1280, 720);
  check("zooming keeps the point under the cursor still", v.z === 4 && near((300 - v.x) * v.z, 300) && near((200 - v.y) * v.z, 200));
  const back = H.outlineZoomed(v, 0, [900, 500], 1280, 720);
  check("fit shows the whole picture", back.z === 1 && back.x === 0 && back.y === 0);
  check("zoom stops at the limit", H.outlineZoomed(all, 1e6, [5, 5], 1280, 720).z === 12);
  const far = H.outlineView(2, 9999, -50, 1280, 720);
  check("panning stops at the picture's edge", far.x === 640 && far.y === 0);
}
const disc = (cx, cy, r) => (x, y) => (x - cx) ** 2 + (y - cy) ** 2 <= r * r;
const area = (p) => Math.abs(p.reduce((s, a, i) => { const b = p[(i + 1) % p.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0)) / 2;
const trace = (rgba, seed, t = 14, paint) => {
  const f = H.outlineRegion(rgba, W, HT, seed, t, paint);
  return f && { ...f, loops: H.outlineLoops(f.region, W, HT) };
};

{
  const big = disc(80, 60, 40), rgba = picture(big);
  check("bare ground is not purple", H.outlineThreshold(rgba, W, HT, 5, 5) === null);
  check("the click sets the rule", H.outlineThreshold(rgba, W, HT, 80, 60) === 14, H.outlineThreshold(rgba, W, HT, 80, 60));
  const t = trace(rgba, [80, 60]);
  check("one loop, right area", t.loops.length === 1 && Math.abs(area(t.loops[0]) - Math.PI * 1600) < 40, area(t.loops[0]));
  const s = H.outlineSimplify(t.loops[0], 1);
  check("simplified keeps the area", s.length < 60 && Math.abs(area(s) / (Math.PI * 1600) - 1) < 0.03, `${s.length} ${area(s)}`);
  check("fully inside is not clipped", t.clipped === false);
  check("clicking far outside finds nothing", trace(rgba, [195, 5]) === null);
}
{
  const lit = picture(disc(80, 60, 40), [190, 150, 120], [205, 130, 185]);
  const t0 = H.outlineThreshold(lit, W, HT, 80, 60);
  check("works on bright ground", Math.abs(area(trace(lit, [80, 60], t0).loops[0]) - Math.PI * 1600) < 40);
}
{
  const other = picture((x, y) => disc(60, 60, 30)(x, y) || disc(160, 60, 20)(x, y));
  check("only the clicked deposit is traced", Math.abs(trace(other, [160, 60]).pixels - Math.PI * 400) < 40);
  const line = picture((x, y) => disc(80, 60, 40)(x, y) && Math.abs(x - 80) > 1);
  check("a thin break is bridged", trace(line, [60, 60]).loops.length === 1 && trace(line, [60, 60]).pixels > 4900);
}
{
  const rock = picture((x, y) => disc(80, 60, 40)(x, y) && !disc(80, 60, 4)(x, y));
  const t = trace(rock, [80, 60]);
  check("a rock is filled, and clicking it works", t.filled === 1 && t.loops.length === 1);
  const real = picture((x, y) => disc(80, 60, 40)(x, y) && !disc(80, 60, 15)(x, y));
  check("a big gap stays a hole", trace(real, [50, 60]).loops.length === 2);
}
{
  const cut = trace(picture(disc(80, 0, 40)), [80, 10]);
  check("running off the edge is reported", cut.clipped === true);
  check("the edge isn't eaten back", Math.abs(area(cut.loops[0]) - Math.PI * 800) < 60, area(cut.loops[0]));
}
{
  const rgba = picture(disc(80, 60, 40)), paint = new Uint8Array(W * HT);
  H.paintOutline(paint, W, HT, [[80, 60]], 5, 2);
  check("an erased spot is not filled back in", trace(rgba, [60, 60], 14, paint).loops.length === 2);
  paint.fill(0);
  H.paintOutline(paint, W, HT, [[110, 60], [150, 60]], 6, 1);
  const t = trace(rgba, [80, 60], 14, paint);
  check("a painted stroke is added, without gaps", Math.max(...t.loops[0].map((p) => p[0])) >= 156 && t.loops.length === 1);
}
{
  const corner = new Uint8Array(W * HT);
  [[10, 10], [11, 11], [11, 10], [12, 12], [12, 11]].forEach(([x, y]) => { corner[y * W + x] = 1; });
  check("loops close on awkward corners", H.outlineLoops(corner, W, HT).reduce((s, l) => s + area(l), 0) === 5);
}
{
  const S = (over = {}) => ({ outline: [[0, 0], [100, 0], [100, 80]], holes: [], area_m2: 4000, longest_m: 128.1, m_per_px: 0.2,
    rigs_m: { 1: [0, 0], 2: [100, 0] }, check: { state: "unchecked", error_m: null, tolerance_m: null }, clipped: false, stale: false, ...over });
  check("unchecked says so", /Scale unchecked/.test(H.shapeBlock(S())) && /check rig/.test(H.shapeCheckText(S())));
  const tilt = S({ check: { state: "tilted", error_m: 9.4, tolerance_m: 4 } });
  check("a slight miss is usable, and shows the metres", /9\.4 m/.test(H.shapeBlock(tilt)) && /Size is rough/.test(H.shapeBlock(tilt)) && !/new shot/.test(H.shapeBlock(tilt)));
  const wrong = H.shapeBlock(S({ check: { state: "tilted", error_m: 45.2, tolerance_m: 4.4 } }));
  check("a big miss points at the clicks first", /Doesn't fit/.test(wrong) && /right rig/.test(wrong));
  const lean = H.shapeBlock(S({ check: { state: "ok", by: "all", error_m: 0.6, tolerance_m: 4.4, lean_deg: 15, tried: true } }));
  check("a straightened outline says so", /Straightened/.test(lean) && /15° off/.test(lean) && /0\.6 m/.test(lean) && !/rough/.test(lean));
  check("and says when it couldn't", /clearly help/.test(H.shapeBlock(S({ check: { state: "tilted", error_m: 9, tolerance_m: 4.4, lean_deg: null, tried: true } }))));
  const L = (over = {}) => ({ spots: [[10, 10], [90, 20]], spacing_m: 80, margin_m: 2, certain: true, ...over });
  const map = H.shapeSvg(S({ layout: L() }));
  check("spots are lettered, apart from the numbered rigs", />A</.test(map) && />B</.test(map) && />1</.test(map));
  check("a tight layout says so", /2 rigs/.test(H.layoutText(L())) && /Only just: at 84 m/.test(H.layoutText(L())));
  check("a roomy one says how roomy", /still fit 100 m/.test(H.layoutText(L({ margin_m: 20 }))));
  check("one rig, and an unfinished search", /1 rig</.test(H.layoutText(L({ spots: [[1, 1]], margin_m: null }))) && /At least 2/.test(H.layoutText(L({ certain: false }))));
  const G = (over = {}) => ({ distance_m: 12, bearing: 90, turn: 30, ahead_m: 10.4, right_m: -6, ...over });
  check("close in, it says how far each way", H.spotGuide(G(), "srv") === "10.4 m ahead · 6 m left");
  check("behind you is back", H.spotGuide(G({ ahead_m: -4.2, right_m: 0.1 }), "srv") === "4.2 m back");
  check("there", H.spotGuide(G({ distance_m: 0.6 }), "srv") === "drop it here" && H.spotGuide(G({ distance_m: 0.6 }), "foot") === "you're on it");
  check("far off it gives a range", /340 m/.test(H.spotGuide(G({ distance_m: 340 }), "srv")));
  check("no position, no guidance", H.spotGuide(undefined, undefined) === "");
  const rhino = H.shapeCheckText(S({ check: { state: "ok", by: "rhino", error_m: 1.7, tolerance_m: 3.7 } }));
  check("a Rhino check names the Rhino", /The Rhino is 1\.7 m/.test(rhino));
  check("clipped and stale are flagged", /bigger/.test(H.shapeBlock(S({ clipped: true }))) && /marked again/.test(H.shapeBlock(S({ stale: true }))));
  check("north is up", H.shapeSvg(S()).includes("100,-80"));
}

{
  const shape = { outline: [[0, 0], [100, 0], [100, 80], [0, 80]], holes: [], rigs_m: { 1: [0, 0] }, longest_m: 128, area_m2: 8000,
    check: { state: "ok" }, layout: { spots: [[0, 0], [100, 0]], at: [[-9.622487, -83.318261], [-9.622376, -83.320178]], spacing_m: 80 } };
  const dep = (over = {}, s = {}) => ({ uid: "u", name: "Gold", body: "HIP 14480 B 4", system: "HIP 14480", location_no: 20,
    lat: -9.623865, lon: -83.318748, notes: "private note", ...over, shape: { ...shape, ...s } });
  const ore = (t) => ({ tons_by_commodity: t });
  const pic = H.depositPicture(dep(), ore({ Gold: 33 }));
  check("picture has the place, spots, coordinates and tons", ["HIP 14480 B 4 · mining location 20", ">Rig A<", ">Rig B<", "-9.622487, -83.318261",
    "-9.623865, -83.318748", "33 t Gold"].every((t) => pic.includes(t)));
  check("picture leaves out notes and calibration rigs", !pic.includes("private note") && !pic.includes("mn-svgrig"));
  check("a good outline carries no doubt", !/rough/.test(pic));
  check("a bad one says why", /rough: the real deposit is bigger, size not confirmed/.test(H.depositPicture(dep({}, { clipped: true, check: { state: "unchecked" } }), null)));
  check("no tons is said", /No tons recorded yet/.test(H.depositPicture(dep(), undefined)));
  check("many commodities are cut short", /and 2 more/.test(H.depositPicture(dep(), ore({ a: 1, b: 2, c: 3, d: 4, e: 5, f: 6 }))));
  check("a body not named after its system shows both", H.depositPicture(dep({ body: "Morgan" })).includes("HIP 14480 · Morgan"));
  const evil = H.depositPicture(dep({ name: "<b>&\u0001" + "x".repeat(90) }), ore({ "<i>": 1 }));
  check("picture text is safe and fits", !evil.includes("<b>") && !evil.includes("<i>") && !evil.includes("\u0001") && !evil.includes("x".repeat(60)));
}

console.log(`${pass} passed, ${fail} failed`);
if (require.main === module) process.exit(fail ? 1 : 0);
