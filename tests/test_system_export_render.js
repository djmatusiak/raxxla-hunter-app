// The resource export picture (static/app.js: resourceSheet) and the Mining
// tab's Systems list (miningSystemsView, miningSystemCard).
//
// Run via ./run_tests.sh, or directly:  node tests/test_system_export_render.js

const fs = require("fs");
const path = require("path");
const escSrc = require("./app_escape.js");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const part = (from, to) => {
  const a = src.indexOf(from), b = src.indexOf(to, a);
  if (a < 0 || b < 0) { console.error(`could not locate ${from} in static/app.js`); process.exit(1); }
  return src.slice(a, b);
};
const { marked, pictures, sheet, choices, sections, wrap, view, card } = new Function(`${escSrc}
  const orreryBodyColor = () => "#123456", capName = (s) => s;
  ${part("// --- mining systems: what to pick", "// --- end mining systems helpers")}
  ${part("// --- resource export: one system", "// --- end resource export drawing")}
  return { marked: markedPicture, pictures: resourcePictures, sheet: resourceSheet, choices: resourceChoices, sections: resourceSections, wrap: sxWrap, view: miningSystemsView, card: miningSystemCard };`)();

let pass = 0, fail = 0;
function check(name, cond) { if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); } }

const m = (name, tons, hotspots) => ({ name, tons, hotspots, price: 1 });
const place = (rank, name, label, minerals, more = {}) => ({ rank, kind: "planet", name, body: `S ${name}`, type: "Icy body",
  label, minerals, why: "Untried, minerals unknown", locations: 7, gravity_g: 0.5, distance_ls: 12345, mapped_deposits: 0, ...more });
const planet = (id, name, over) => ({ id, name, star: false, type: "Icy body", distance_ls: 10, radius_m: 1e6, orbits: null, around: 1, ranks: [], ...over });
const full = {
  detail: "full", exported_on: "2026-12-26", priced_on: "2026-12-25", surveyor: "X<Y",
  counts: { proven: 1, detected: 1, possible: 1, tried: 0 },
  system: { name: "S <b>1", from_sol_ly: 736.3, all_bodies_found: false },
  places: [place(1, "A 1", "proven", [m("Monazite", 1175, 0)], { mapped_deposits: 1, deposits: [{ name: "Ridge <1>", lat: 12.34567, lon: -98.7, span_m: 140.4, area_m2: 9000, rigs: [[1, 2], [3, 4]], survey: {}, tons: { Monazite: 900 } }] }),
    place(2, "A 2 A Ring", "detected", [m("Painite", 0, 3)], { kind: "ring", locations: 0 }), place(3, "A 1 a", "possible", [])],
  map: [{ id: 1, name: "A", star: true, type: "K", distance_ls: 0, radius_m: 1e9, orbits: null, around: null, ranks: [] },
    planet(2, "A 1", { ranks: [1] }), planet(3, "A 1 a", { orbits: 2, ranks: [3] }), planet(4, "A 2", { ranks: [2] }),
    ...Array.from({ length: 9 }, (_, i) => planet(10 + i, `P${i}`)), planet(30, "AB 1", { around: null })],
};
const f = sheet(full);
const texts = (svg) => (svg.match(/>[^<>]+</g) || []).map((t) => t.slice(1, -1));
check("names are escaped", f.svg.includes("S &lt;b&gt;1") && f.svg.includes("X&lt;Y") && !f.svg.includes("<b>1"));
check("every body is drawn once", full.map.every((b) => texts(f.svg).filter((t) => t === b.name).length === 1 + full.places.filter((p) => p.name === b.name).reduce((n, p) => n + 1 + (p.deposits || []).length, 0)));
check("tons and hotspots are listed", f.svg.includes("Monazite 1,175 t") && f.svg.includes("Painite ×3"));
check("a picked deposit is listed", ["MAPPED DEPOSITS", "Ridge &lt;1&gt;", "12.3457, -98.7000", "140 m across, 9,000 m²", "Monazite 900 t"].every((t) => f.svg.includes(t)));
check("no deposits, no section", !sheet({ ...full, places: full.places.map((p) => ({ ...p, deposits: [] })) }).svg.includes("DEPOSIT"));
const picks = choices([{ uid: 'u"1', name: "R<b>", place: "A 1", tons: { Gold: 5 } }, { uid: "u2", name: "Q", place: "A 1", tons: {} }], new Set(["u2"]));
check("choices are escaped and keep their ticks", picks.includes('data-sx-deposit="u&quot;1">') && picks.includes("R&lt;b&gt; (5 t)") && picks.includes('data-sx-deposit="u2" checked'));
check("says the scan is incomplete", f.svg.includes("not every body has been scanned"));
check("nothing is drawn past the bottom", Math.max(...[...f.svg.matchAll(/ y="([\d.]+)"/g)].map((x) => +x[1])) < f.h);
check("nothing is drawn past the side", Math.max(...[...f.svg.matchAll(/ x="([\d.]+)"/g)].map((x) => +x[1])) <= 1560);
check("a lone star is not labelled with the system name", texts(sheet({ ...full, map: [{ ...full.map[0], name: full.system.name }] }).svg).includes("Star"));
check("no undefined or NaN", !/undefined|NaN|\[object/.test(f.svg));

const preview = { detail: "preview", exported_on: "2026-12-26", priced_on: null, surveyor: "", counts: full.counts, from_sol: "501–1,000 ly",
  places: [{ rank: 1, kind: "planet", label: "proven", type: "Icy body", why: "Ore mined here", minerals: [{ name: "Monazite" }],
    locations: "11–20", gravity: "0.1–0.5 g", distance: "under 1,000 ls", mapped_deposits: 1 }] };
const p = sheet(preview);
check("a preview has no map", !p.svg.includes("SYSTEM MAP") && p.svg.includes("11–20") && p.svg.includes("501–1,000 ly from Sol"));
check("a preview only counts deposits", p.svg.includes("The full version adds 1 mapped deposit with coordinates."));
check("a preview draws no undefined", !/undefined|NaN|\[object/.test(p.svg));
check("an empty system says so", sheet({ ...full, counts: { proven: 0, detected: 0, possible: 0, tried: 0 }, places: [], map: [] }).svg.includes("Nothing to mine is known here"));

const extra = sheet({ ...full,
  biology: [{ name: "B 1", found: [{ name: "Bacterium <C>", status: "sampled", value: 1689800 }, { name: "Osseus", status: "probe only", value: null }], unidentified: 2 }],
  materials: [{ name: "A 1", rigs: { Cadmium: 1, Iron: 3, Nickel: 1160 }, rocks: { Tin: 3 }, rigs_per_100_t: 20.4, suspected: [{ name: "Yttrium", percent: 1.4 }], geological_sites: 3 },
    { name: "A 2", rigs: {}, rocks: {}, rigs_per_100_t: null, suspected: [{ name: "Selenium", percent: 3 }], geological_sites: 0 }],
  notes: [{ name: "B 5 a", text: `Needle <clusters> ${"near the ridge ".repeat(18)}end` }] });
check("biology is listed", ["BIOLOGY", "Bacterium &lt;C&gt;", "1,689,800 Cr", "Found by probe, species unknown", "2 more not identified"].every((t) => extra.svg.includes(t)));
check("found materials are split by where they came from", ["RAW MATERIALS FOUND", "Nickel 1,160, Iron 3, Cadmium 1", ">20.4<", ">Tin 3<"].every((t) => extra.svg.includes(t)));
check("suspected ones are kept apart", ["SUSPECTED RAW MATERIALS", "Yttrium 1.4% · 3 geological sites", "Selenium 3%"].every((t) => extra.svg.includes(t)) && texts(extra.svg).filter((t) => t === "Selenium 3%").length === 1);

const moon = (i) => ({ id: 100 + i, name: `A 1 ${String.fromCharCode(97 + i % 26)}${i > 25 ? "x" : ""}`, orbits: 50, around: 1, type: "Rocky body", distance_ls: 1000 + i, radius_m: 1e6, ranks: [i + 1] });
const moons = Array.from({ length: 34 }, (_, i) => moon(i));
const lots = { ...full, counts: { proven: 0, detected: 0, possible: 36, tried: 0 },
  map: [{ id: 1, name: "A", star: true, type: "F", ranks: [], distance_ls: 0 }, { id: 50, name: "A 1", orbits: null, around: 1, type: "Gas giant", distance_ls: 999, radius_m: 7e7, ranks: [35, 36] }, ...moons],
  places: [...moons.map((b, i) => ({ rank: i + 1, kind: "planet", label: "possible", name: b.name, type: b.type, why: "Untried, minerals unknown", minerals: [], locations: 30 - i % 20, gravity_g: 0.06, distance_ls: b.distance_ls, mapped_deposits: 0, deposits: [] })),
    ...[35, 36].map((rank) => ({ rank, kind: "ring", label: "possible", name: `A 1 ${rank === 35 ? "A" : "B"} Ring`, type: null, why: "Not probed, minerals unknown", minerals: [], locations: 0, gravity_g: null, distance_ls: 999, mapped_deposits: 0, deposits: [] }))] };
const big = sheet(lots), xs = [...big.svg.matchAll(/ x="([\d.]+)"/g)].map((x) => +x[1]);
check("a big system keeps every place", lots.places.every((q) => texts(big.svg).includes(q.name)) && big.svg.includes("30 loc. · 0.06 g · 1,000 ls"));
check("a big system stays compact", big.h < 1900 && Math.max(...xs) <= 1560 && !/undefined|NaN/.test(big.svg));
check("a planet's unprobed rings share a line", texts(big.svg).filter((t) => t === "2 rings").length === 1);
const order = (svg, names) => { const at = texts(svg.slice(svg.indexOf("WHERE TO START"))); return names.map((n) => at.indexOf(n)); };
const mixed = { ...lots, places: [...lots.places].reverse() }, up = (v) => v.every((n, i) => n >= 0 && (!i || n > v[i - 1]));
check("untried places go by name, whatever their rank", up(order(sheet(mixed).svg, ["A 1 A Ring", "A 1 B Ring", "A 1 a", "A 1 b", "A 1 z"])));
const tens = { ...full, map: [full.map[0], ...["A 10", "A 2", "A 1"].map((n, i) => planet(60 + i, n))], places: ["A 10", "A 2"].map((n, i) => place(i + 1, n, "possible", [])).concat(place(3, "A 11", "proven", [m("Gold", 5, 0)])) };
check("2 comes before 10, and mined places before either", up(order(sheet(tens).svg, ["A 11", "A 2", "A 10"])));
const mapped = texts(sheet(tens).svg); check("the map reads in name order too", up(["A 1", "A 2", "A 10"].map((n) => mapped.indexOf(n))));
check("no numbers to look up in a full one, but a preview has them", !texts(big.svg).includes("17") && texts(sheet({ ...preview, places: [{ ...preview.places[0], rank: 17 }] }).svg).includes("17"));
check("no column titles over an empty list", !big.svg.includes("From arrival"));
const lead = { ...lots, places: [{ ...lots.places[0], why: "Untried. Has metallic magma" }, ...lots.places.slice(1)] };
check("a lead worth reading keeps its own line", sheet(lead).svg.includes("Has metallic magma"));
check("a big preview is packed too", (() => { const q = sheet({ ...preview, places: lots.places.map((l) => ({ rank: l.rank, kind: l.kind, label: l.label, type: l.type, why: l.why, minerals: [], locations: "11–20", gravity: "Low", distance: "1,001–5,000 ls", mapped_deposits: 0 })) }); return q.h < 1000 && q.svg.includes("low gravity") && !/undefined|NaN|A 1/.test(q.svg); })());
check("a long note wraps and keeps its end", extra.svg.includes("Needle &lt;clusters&gt;") && extra.svg.includes("ridge end<") && !extra.svg.includes("…"));
check("the sections fit the page", !/undefined|NaN|\[object/.test(extra.svg) && Math.max(...[...extra.svg.matchAll(/ y="([\d.]+)"/g)].map((x) => +x[1])) < extra.h);
check("sections left out leave no heading", !/BIOLOGY|RAW MATERIALS|SEEN ON/.test(f.svg));
check("a preview names what the full version adds", sheet({ ...preview, full_adds: ["biology", "notes"] }).svg.includes("The full version also has biology, notes from the ground."));
check("outlines need no tick of their own", !sections({ deposits: 1 }, new Set()).includes("deposits"));
const sw = sections({ biology: 2, materials: 1, notes: 0 }, new Set(["biology", "notes"]));
check("switches: on, off, and nothing to show", /"biology" checked>/.test(sw) && /"materials">/.test(sw) && /"notes" disabled>/.test(sw));
check("wrapping loses no words", wrap("aa bb cc dd", 5).join("|") === "aa bb|cc dd");

const pic = { id: 'p"1', body: "S 1 A Ring <x>", title: "Over & out", width: 1920, height: 1080,
  marks: [{ x: 0.25, y: 0.5, kind: "hotspot", label: "Alexandrite <1>" }, { x: 0.9, y: 0, kind: "geology", label: "" }, { x: 0, y: 1, kind: "hotspot", label: "M" }] };
const mp = marked(pic, "data:x");
check("a picture keeps its shape", mp.h === 84 + 900 + 52 && mp.svg.includes('width="1600" height="900"'));
check("marks land where they were put", mp.svg.includes('cx="400" cy="534" r="17"') && mp.svg.includes('cx="0" cy="984" r="17"'));
check("labels are escaped, and default to the kind", mp.svg.includes("Alexandrite &lt;1&gt;") && mp.svg.includes(">Geology</text>") && mp.svg.includes("Over &amp; out"));
check("a label near the right edge goes on the left", /text-anchor="end"[^>]*>Geology</.test(mp.svg) && /text-anchor="start"[^>]*>Alexandrite/.test(mp.svg));
check("the legend counts what's marked", mp.svg.includes("Hotspot (2)") && mp.svg.includes("Geology (1)") && !mp.svg.includes("Biology"));
check("a picture has no style sheet to leak into the page", !mp.svg.includes("<style"));
const tick = pictures([pic], new Set());
check("pictures are off until ticked", tick.includes('data-sx-picture="p&quot;1">') && tick.includes("(3 marks)") && pictures([pic], new Set(['p"1'])).includes("checked"));
check("the sheet lists the pictures", sheet({ ...full, pictures: [{ name: "1 A Ring", title: "", file: "pictures/a.jpg", marks: pic.marks }] }).svg.includes("Hotspot 2, Geology 1"));

const row = (system, distance_ly, minerals, counts) => ({ system, distance_ly, minerals, locations: 1, deposits: 0, unprobed_rings: 0,
  all_bodies_found: true, counts: { proven: 0, detected: 0, possible: 0, tried: 0, ...counts } });
const rows = [row("Far", null, [m("Gold", 5, 0)], { proven: 1 }), row("Near", 3, [m("Gold", 90, 0), m("Painite", 0, 1)], { detected: 4 }), row("Mid", 9, [], { possible: 9 })];
const names = (over, stars = new Set()) => view(rows.slice(), { only: false, mineral: "", sort: "best", ...over }, stars).map((r) => r.system).join();
check("best first keeps the server's order", names({}) === "Far,Near,Mid");
check("an unknown distance goes last", names({ sort: "near" }) === "Near,Mid,Far");
check("most places known", names({ sort: "places" }) === "Near,Far,Mid");
check("one mineral, most of it first", names({ mineral: "Gold" }) === "Near,Far");
check("shortlist only", names({ only: true }, new Set(["Mid"])) === "Mid");
const c = card(row('A"<b>', 3, [m("Gold", 1200, 0)], { proven: 1 }), true);
check("the card escapes the system name", c.includes('data-sx-export="A&quot;&lt;b&gt;"') && !c.includes("<b>\""));
check("the card shows its star and tons", c.includes("★") && c.includes("1,200 t"));

console.log(`system export: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
