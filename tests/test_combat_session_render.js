// Combat dashboard helpers (static/app.js: combatFilterSessions /
// combatFoldMonths / combatKillStrip / combatEventRuns / combatSessionCard).
//
// Run via ./run_tests.sh, or directly:  node tests/test_combat_session_render.js
//
// The point of the dashboard is that you never scroll 5,000 mixed events:
// one card per engagement, older months folded, raw events only in an
// expanded card and compacted into runs there.

const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("// --- pure helpers (tests/test_combat_session_render.js) ---");
const end = src.indexOf("// --- end combat pure helpers ---");
if (start < 0 || end < 0) {
  console.error("could not locate the combat helpers in static/app.js");
  process.exit(1);
}

const ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const tsShort = (s) => (s || "").replace("T", " ").replace("Z", "").slice(0, 16);
const crShort = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)} k` : String(n));
const h = new Function("esc", "tsShort", "crShort",
  'const SHIP_ICON = "S"; const ON_FOOT_ICON = "F";\n' + src.slice(start, end) +
  "return { combatFilterSessions, combatFilterActive, combatFoldMonths, combatDur, combatKillStrip, combatEventRuns, combatRunLine, combatSessionCard, combatRowDetail, combatIsFoot };")(
  esc, tsShort, crShort);

let pass = 0, fail = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) pass++; else { fail++; console.log(`  FAIL: ${name}\n    got  ${g}\n    want ${w}`); }
}
function ok(name, cond) { eq(name, !!cond, true); }

const bounty = (ts, target, cr, extra = {}) => ({ kind: "bounty", timestamp: ts, target, total_reward: cr, on_foot: false, ...extra });
const sess = (id, start, kind, extra = {}) => ({
  id, start, end: start, kind, kills: 1, ship_kills: 1, foot_kills: 0, pvp_kills: 0, total_cr: 1000, bounty_cr: 1000, bond_cr: 0,
  duration_s: 900, cr_per_h: 4000, deaths: 0, ship: "Python Mk II", place: "Nav Beacon", place_type: "Nav Beacon",
  system: "Lhou Mans", events: [], factions_paid: [], victim_factions: [], targets: [], places: [], ...extra });

// --- filters ---
const list = [sess("a", "2026-12-14T04:00:00Z", "hunt"), sess("b", "2026-12-10T00:00:00Z", "cz", { ship: "Corsair", place_type: "Conflict Zone [High Intensity]" }),
  sess("c", "2026-11-20T00:00:00Z", "death", { deaths: 1, kills: 0 }), sess("d", "2026-09-01T00:00:00Z", "hunt", { deaths: 2 }),
  sess("e", "2026-09-03T00:00:00Z", "ground")];
eq("all", h.combatFilterSessions(list, { kind: "all", ship: "", place: "" }).map((s) => s.id), ["a", "b", "c", "d", "e"]);
eq("kind", h.combatFilterSessions(list, { kind: "hunt", ship: "", place: "" }).map((s) => s.id), ["a", "d"]);
eq("deaths: any engagement you died in", h.combatFilterSessions(list, { kind: "deaths", ship: "", place: "" }).map((s) => s.id), ["c", "d"]);
eq("ship", h.combatFilterSessions(list, { kind: "all", ship: "Corsair", place: "" }).map((s) => s.id), ["b"]);
eq("place type", h.combatFilterSessions(list, { kind: "all", ship: "", place: "Nav Beacon" }).map((s) => s.id), ["a", "c", "d", "e"]);
eq("filter active", [h.combatFilterActive({ kind: "all", ship: "", place: "" }), h.combatFilterActive({ kind: "all", ship: "", place: "X" })], [false, true]);

// --- on-foot conflict zones: both an on-foot fight and a conflict zone ---
{
  const foot = sess("f", "2026-12-26T07:22:00Z", "ground", { foot_cz: true, intensity: "High", side: "Azimuth Biotech", enemy: "The Fatherhood",
    bounty_cr: 0, bond_cr: 5972021, total_cr: 5972021, turned_in_cr: 5972021, bond_logged_cr: 1595108, factions_paid: [{ faction: "Azimuth Biotech", cr: 5972021 }] });
  for (const kind of ["cz", "ground"]) eq(`shown under ${kind}`, h.combatFilterSessions([...list, foot], { kind, ship: "", place: "" }).some((s) => s.id === "f"), true);
  const html = h.combatSessionCard(foot, false, false);
  ok("tagged both ways", html.includes(">On foot</span>") && html.includes(">Conflict zone</span>") && html.includes(">High intensity</span>"));
  ok("turned in, with what was logged", html.includes("6.0 M turned in (1.6 M logged as kill bonds)"));
  ok("payer not repeated", !html.includes("Paid by"));
  ok("not turned in yet", h.combatSessionCard({ ...foot, turned_in_cr: null, bond_cr: 1595108 }, false, false).includes("1.6 M logged as kill bonds"));
  ok("plain raid gets no zone tag", !h.combatSessionCard(sess("g", "2026-12-26T07:22:00Z", "ground"), false, false).includes("Conflict zone"));
}

// --- fights inside an Operations run ---
{
  const op = { types: ["Tactical Takedown"], start: "2026-12-18T10:00:00Z" };
  const ship = sess("o1", "2026-12-18T10:05:00Z", "ops", { operation: op });
  const foot = sess("o2", "2026-12-18T10:20:00Z", "ground", { operation: op, foot_kills: 3 });
  const both = sess("o3", "2026-12-18T10:30:00Z", "ops", { operation: op, foot_kills: 1 });
  const under = (kind) => h.combatFilterSessions([...list, ship, foot, both], { kind, ship: "", place: "" }).map((s) => s.id).filter((id) => id[0] === "o");
  eq("operation fights", under("ops"), ["o1", "o2", "o3"]);
  eq("on-foot ones also under On foot", under("ground"), ["o2", "o3"]);
  eq("not under Bounty hunting", under("hunt"), []);
  const html = h.combatSessionCard(foot, false, false);
  ok("tagged on foot, operation and type", [">On foot<", ">Operations<", ">Tactical Takedown<"].every((x) => html.includes(x)));
  eq("Operations tag not doubled", h.combatSessionCard(ship, false, false).split(">Operations<").length, 2);
}

// --- folding: >30 days before the newest folds by month; a filter unfolds ---
const fold = h.combatFoldMonths(list, false);
eq("recent", fold.recent.map((s) => s.id), ["a", "b", "c"]);
eq("months", fold.months.map((m) => [m.month, m.sessions.length, m.deaths]), [["2026-09", 2, 2]]);
eq("filtered: nothing folds", h.combatFoldMonths(list, true).months.length, 0);
eq("empty", h.combatFoldMonths([], false), { recent: [], months: [] });

// --- duration ---
eq("dur", [h.combatDur(30), h.combatDur(600), h.combatDur(4500)], ["<1m", "10m", "1h 15m"]);

// --- foot detection ---
ok("foot bounty", h.combatIsFoot({ kind: "bounty", on_foot: true }));
ok("ground bond via settlement", h.combatIsFoot({ kind: "combat_bond", settlement: "Fry Territories" }));
ok("ground bond via on-foot state", h.combatIsFoot({ kind: "combat_bond", on_foot_state: true }));
ok("ship bond", !h.combatIsFoot({ kind: "combat_bond" }));

// --- kill strip: one tick per event, by order; deaths and interdictions marked ---
const evs = [bounty("2026-12-14T04:00:00Z", "Vulture", 100), { kind: "interdicted", timestamp: "2026-12-14T04:01:00Z", interdictor: "Bob", submitted: true },
  bounty("2026-12-14T04:02:00Z", "Python", 200), { kind: "died", timestamp: "2026-12-14T04:03:00Z", ship: "Corsair", killer: [{ name: "Ace" }] }];
const strip = h.combatKillStrip({ events: evs });
eq("ticks", (strip.match(/cb-tick /g) || []).length, 4);
ok("death tick", strip.includes("cb-death"));
ok("interdiction tick", strip.includes("cb-int"));
const big = h.combatKillStrip({ events: Array.from({ length: 300 }, (_, i) => bounty(`2026-12-14T04:${String(i % 60).padStart(2, "0")}:00Z`, "X", 1)) });
ok("strip capped", big.includes("+60 more"));

// --- runs: consecutive same-kind kills collapse, others break the run ---
const runs = h.combatEventRuns([bounty("2026-12-14T04:00:00Z", "Vulture", 100), bounty("2026-12-14T04:05:00Z", "Vulture", 100),
  bounty("2026-12-14T04:06:00Z", "Python", 300), evs[3], bounty("2026-12-14T04:10:00Z", "Eagle", 50)]);
eq("runs", runs.map((r) => [r.kind, r.count, r.cr]), [["bounty", 3, 500], ["died", 1, 0], ["bounty", 1, 50]]);
eq("run targets", runs[0].what, { Vulture: 2, Python: 1 });
const line = h.combatRunLine(runs[0]);
ok("run line", line.includes("Bounty ×3") && line.includes("Vulture ×2, Python") && line.includes("04:00–04:06"));
const footRun = h.combatEventRuns([bounty("2026-12-14T04:00:00Z", "Soldier", 10, { on_foot: true }), bounty("2026-12-14T04:01:00Z", "Vulture", 10)]);
eq("foot and ship kills are separate runs", footRun.length, 2);

// --- cards ---
const card = h.combatSessionCard(sess("x", "2026-12-14T04:00:00Z", "hunt", {
  total_cr: 3400000, kills: 12, ship_kills: 12, cr_per_h: 5100000, events: evs, deaths: 1,
  place: "Resource Extraction Site [Hazardous]", factions_paid: [{ faction: "Azimuth <Biotech>", cr: 3400000 }] }), false, false);
ok("card place", card.includes("Resource Extraction Site [Hazardous]"));
ok("card pill", card.includes("3.4 M Cr"));
ok("card rate", card.includes("5.1 M Cr/h"));
ok("card death note", card.includes("died ×1"));
ok("card escapes", card.includes("Azimuth &lt;Biotech&gt;") && !card.includes("<Biotech>"));
ok("collapsed: no raw events", !card.includes("mn-timeline"));
const openCard = h.combatSessionCard(sess("x", "2026-12-14T04:00:00Z", "hunt", { events: evs }), true, true);
ok("open: runs and raw events", openCard.includes("mn-timeline") && openCard.includes("All 4 events"));
ok("selected", openCard.includes("cr-sel"));
const noRate = h.combatSessionCard(sess("y", "2026-12-14T04:00:00Z", "hunt", { cr_per_h: null }), false, false);
ok("no rate under 10 min", !noRate.includes("Cr/h"));
const died = h.combatSessionCard(sess("z", "2026-12-14T04:00:00Z", "death", { events: [evs[3]] }), false, false);
ok("death card", died.includes("cb-died") && died.includes("killed by Ace"));
const cz = h.combatSessionCard(sess("w", "2026-12-14T04:00:00Z", "cz", { side: "Elysia", enemy: "The Dark Wheel" }), false, false);
ok("cz side", cz.includes("for Elysia vs The Dark Wheel"));

console.log(`combat session render: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
