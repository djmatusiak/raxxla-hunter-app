// Mining sessions dashboard (static/app.js: the "mining: sessions dashboard"
// pure helpers — cards, filters, month folding, places rail, event timeline).
//
// Run via ./run_tests.sh, or directly:  node tests/test_mining_session_render.js
//
// A card shows what became of mined ore — sold or burned as fuel (ore that
// was neither gets no chip: lost and still-aboard look the same) — and fuel is an *estimate* over a wide price range. These checks
// exist so a fuel figure never renders as though it were revenue, an
// unvaluable fuel tonnage never renders as 0 Cr, and a two-minute session
// never shows a headline rate.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("// --- pure helpers (tests/test_mining_session_render.js) ---");
const end = src.indexOf("// --- rendering ---", start);
if (start < 0 || end < 0) {
  console.error("could not locate the mining helpers in static/app.js");
  process.exit(1);
}

const harness = `${require("./app_escape")}
  const miningState = { sessionOpen: new Set() };
  const tsShort = (s) => !s ? "" : s.replace("T", " ").replace("Z", "").slice(0, 16);
  function abbrevNum(n) {
    if (n == null) return "—";
    const a = Math.abs(n);
    if (a >= 1e12) return (n / 1e12).toFixed(2) + " T";
    if (a >= 1e9) return (n / 1e9).toFixed(2) + " B";
    if (a >= 1e6) return (n / 1e6).toFixed(1) + " M";
    return n.toLocaleString();
  }
  ${src.slice(start, end)}
  return { miningState, fmtMins, miningRate, miningFilterSessions, miningFilterActive, miningFoldMonths,
           miningHotspotIndex, miningSessionHotspots, miningPlaces, miningCommodityBar, miningCommodityColour,
           miningEventBuckets, miningEventRuns, sessionFateChips, miningSessionPill, miningSessionCard,
           miningSessionDetail, miningMonthRow, miningPlaceRow, miningScopeView, miningBodiesView, miningBodyCard,
           fmtMetres, depositRange, positionLine, depositsInOrder, calibrationLines, depositCard, depositOreText };
`;
const H = new Function(harness)();

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

const BASIS = {
  commodity: "Tritium", unit_price: 21523.1, min_price: 2565, max_price: 53416,
  purchases: 16, units: 19727, source: "weighted_mean_of_your_own_purchases",
};

// the author's real 2026-07-14 Nessa session: tritium burned as fuel, LTDs never sold.
const NESSA = {
  index: 0, system: "Nessa", ring: "Nessa 7 A Ring", body: null, surface: false,
  started_at: "2026-07-14T10:29:00Z", ended_at: "2026-07-14T11:14:00Z",
  duration_minutes: 45, prospected: 45, prospect_hits: 20, hit_rate: 0.444,
  cracked: 0, tons: 308, tons_by_commodity: { Tritium: 269, "Low Temp. Diamonds": 39 },
  commodities: ["Low Temp. Diamonds", "Tritium"], tons_per_hour: 410.7,
  limpets: { Prospector: 45, Collection: 68 }, limpets_total: 113, raw_materials: {},
  materials_seen: { Tritium: 40, Water: 12 }, event_count: 466, limpet_only: false,
  sold_tons: 0, sold_value: 0, fuel_tons: 269, fuel_value: 5789798,
  unsold_tons: 39, sold_by_commodity: {}, sale_venues: [], total_value: 5789798,
  log_range: [0, 4],
};

// --- the card ---
{
  const card = H.miningSessionCard(NESSA, BASIS, {});
  check("card: nothing renders undefined or NaN", !/undefined|NaN/.test(card));
  check("card: ring named", card.includes("Nessa 7 A Ring"));
  check("card: system link", card.includes('data-system="Nessa"'));
  check("card: tonnage", card.includes("308 t"));
  check("card: duration humanised", card.includes("45m"));
  check("card: rate", card.includes("411 t/h"));
  check("card: prospect hit rate", card.includes("20/45 rocks worth mining (44%)"));
  check("card: commodity bar has a segment per commodity", (card.match(/class="mn-seg"/g) || []).length === 2);
  check("card: bar labels largest first", card.indexOf("Tritium 269 t") < card.indexOf("Low Temp. Diamonds 39 t"));
  check("card: fuel-only pill is approximate and not green", card.includes('<span class="tag  cr-pill">~5.8 M Cr fuel</span>'));
  check("card: collapsed hides detail", !card.includes("Rock contents"));
}

// A two-minute session: 2 t is "120 t/h", which is noise.
{
  const short = H.miningSessionCard({ ...NESSA, index: 9, duration_minutes: 2, tons: 2, tons_by_commodity: { Tritium: 2 } }, BASIS, {});
  check("short session shows no rate", !/t\/h/.test(short));
  check("miningRate refuses under 10 minutes", H.miningRate(2, 2) === null && H.miningRate(10, 30) === 20);
}

// Pills: green only for realised sales; unsold and limpet-only stay muted.
{
  const sold = { ...NESSA, sold_tons: 100, sold_value: 10000000, total_value: 15789798 };
  check("sold pill is green and marks the fuel part approximate",
    JSON.stringify(H.miningSessionPill(sold)) === JSON.stringify(["~15.8 M Cr", "good"]));
  check("sold-only pill has no ~", H.miningSessionPill({ ...sold, fuel_tons: 0, fuel_value: 0, total_value: 10000000 })[0] === "10.0 M Cr");
  check("unsold pill is muted tonnage, never 'held'", JSON.stringify(H.miningSessionPill({ ...NESSA, fuel_tons: 0, fuel_value: 0, unsold_tons: 308, total_value: 0 }))
    === JSON.stringify(["308 t", "muted-tag"]));
  check("limpet-only pill", H.miningSessionPill({ ...NESSA, limpet_only: true })[0] === "Limpets only");
  check("unvaluable fuel pill shows tonnage, not 0 Cr",
    H.miningSessionPill({ ...NESSA, fuel_value: null })[0] === "269 t fuel");
}

// Fuel must never be presented as revenue, and the basis must reach the user.
{
  const chips = H.sessionFateChips(NESSA, BASIS);
  check("fuel chip is not styled as earnings", !/tag good[^>]*>fuel/.test(chips));
  check("fuel tooltip states the valuation basis", chips.includes("21,523 Cr/t"));
  check("fuel tooltip states the price range", chips.includes("2,565") && chips.includes("53,416"));
  check("fuel tooltip admits it is an estimate", /not a precise figure/.test(chips));
  check("no still-held chip", !/held/.test(chips));
  const lost = H.sessionFateChips({ ...NESSA, fuel_tons: 0, fuel_value: 0, lost_tons: 206 }, BASIS);
  check("ore lost with the ship gets its own chip", lost.includes("lost 206 t"));
  check("lost chip is not styled as earnings", !/tag good[^>]*>lost/.test(lost));
  check("no lost chip without a loss", !chips.includes("lost"));
  const noBasis = H.sessionFateChips({ ...NESSA, fuel_value: null }, null);
  check("unvaluable fuel keeps its tonnage", noBasis.includes("fuel 269 t"));
  check("unvaluable fuel shows no credit figure", !noBasis.includes("Cr saved"));
  check("unvaluable fuel explains why", noBasis.includes("no tritium purchases on record"));
}

// --- expanded card: detail rows and the raw events behind it ---
{
  const LOG = [
    { timestamp: "2026-07-14T10:29:00Z", kind: "drone_launched", drone_type: "Prospector" },
    { timestamp: "2026-07-14T10:29:30Z", kind: "prospected", content: "Material Content: High", materials: [{ name: "Tritium", proportion: 31.2 }] },
    { timestamp: "2026-07-14T10:30:00Z", kind: "drone_launched", drone_type: "Collection" },
    { timestamp: "2026-07-14T10:30:05Z", kind: "drone_launched", drone_type: "Collection" },
    { timestamp: "2026-07-14T10:31:00Z", kind: "refined", commodity: "Tritium" }, // outside log_range [0,4)
  ];
  H.miningState.sessionOpen.add(NESSA.index);
  const loading = H.miningSessionCard(NESSA, BASIS, {});
  check("expanded card waits for the log", loading.includes("Loading journal events"));
  const open = H.miningSessionCard({ ...NESSA, sale_venues: [{ system: "Lhou Mans", station: "Ryman Enterprise", tons: 1, value: 60000 }] }, BASIS, { log: LOG });
  check("expanded: rock contents", open.includes("Rock contents"));
  check("expanded: limpet types", open.includes("Prospector ×45"));
  check("expanded: sale venue", open.includes("Ryman Enterprise"));
  check("expanded: raw events are exactly the session's log_range", open.includes("All 4 journal events (3 lines)"));
  check("expanded: consecutive identical events merge", open.includes("Collection ×2"));
  check("expanded: no undefined", !/undefined|NaN/.test(open));
  const rhino = H.miningSessionCard({ ...NESSA, surface: true, ring: null, body: "Deriso 1 a", raw_materials: { Iron: 12, Nickel: 4 } }, BASIS, { log: LOG });
  check("Rhino card is tagged", rhino.includes(">Rhino</span>"));
  check("Rhino card shows raw materials", rhino.includes("Raw materials") && rhino.includes("Iron ×12"));
  H.miningState.sessionOpen.clear();
}

// The ten-minute timeline: a quiet stretch (the unload run) reads as a gap.
{
  const recs = [
    { timestamp: "2026-07-14T10:01:00Z", kind: "prospected", content: "Material Content: Low" },
    { timestamp: "2026-07-14T10:02:00Z", kind: "prospected", content: "Material Content: High" },
    { timestamp: "2026-07-14T10:05:00Z", kind: "refined", commodity: "Platinum" },
    { timestamp: "2026-07-14T10:06:00Z", kind: "refined", commodity: "Platinum" },
    { timestamp: "2026-07-14T10:12:00Z", kind: "drone_launched", drone_type: "Collection" },
    { timestamp: "2026-07-14T10:44:00Z", kind: "refined", commodity: "Osmium" },
  ];
  const b = H.miningEventBuckets(recs);
  check("buckets: 10:00, 10:10, gap, 10:40", b.length === 4 && b[2].gap === 20, JSON.stringify(b.map((x) => x.gap ?? x.start)));
  check("buckets: hits counted only for non-Low content", b[0].prospected === 2 && b[0].hits === 1);
  check("buckets: refined by commodity", b[0].refined.Platinum === 2);
  check("buckets: limpets by type", b[1].limpets.Collection === 1);
  const runs = H.miningEventRuns(recs);
  check("runs merge back-to-back identical lines only", runs.length === 5 && runs[2].count === 2);
}

// --- filters and month folding ---
function mini(i, started_at, extra = {}) {
  return { ...NESSA, index: i, started_at, ended_at: started_at, ...extra };
}
{
  const S = [
    mini(0, "2026-10-29T00:16:00Z", { sold_tons: 10, sold_value: 1, total_value: 1 }),
    mini(1, "2026-10-22T15:30:00Z", { ring: null, surface: true, body: "Deriso 1 a" }),
    mini(2, "2026-10-20T00:00:00Z", { limpet_only: true, tons: 0 }),
    mini(3, "2026-09-06T06:50:00Z"),
    mini(4, "2026-08-01T06:50:00Z", { fuel_tons: 0, unsold_tons: 0 }),
  ];
  const none = { fate: "any", salvage: false };
  check("limpet-only hidden by default", H.miningFilterSessions(S, none, null).length === 4);
  check("limpet-only shown on request", H.miningFilterSessions(S, { ...none, salvage: true }, null).length === 5);
  const raw = { sessions: S, fuel_value_basis: BASIS, overview: { purchased_tons_sold: 9 } };
  const ring = H.miningScopeView(raw, "ring"), planetary = H.miningScopeView(raw, "planetary");
  check("every session is in exactly one scope", ring.sessions.length === 4 && planetary.sessions.length === 1);
  check("scope totals are re-counted", planetary.overview.tons === 308 && planetary.overview.surface_sites === 1
    && ring.overview.sessions === 3 && ring.overview.limpet_only_sessions === 1);
  check("a session with no ring and no body stays with the rings",
    H.miningScopeView({ sessions: [mini(9, "", { ring: null, surface: false })] }, "ring").sessions.length === 1);
  check("no fuel basis leaves fuel unvalued, not zero", H.miningScopeView({ sessions: S }, "ring").overview.fuel_value === null);
  const salvage = mini(7, "", { ring: null, surface: true, limpet_only: true, rhino: false });
  const dry = { ...salvage, index: 8, rhino: true };
  check("salvage near a planet is not planetary mining; a dry Rhino run is",
    H.miningScopeView({ sessions: [salvage, dry] }, "planetary").sessions.map((s) => s.index).join() === "8");
  check("pills tell a dry Rhino run from salvage",
    H.miningSessionPill(dry)[0] === "No ore" && H.miningSessionPill(salvage)[0] === "Limpets only");
  check("only the Rhino run gets the Rhino tag",
    H.miningSessionCard(dry, BASIS, {}).includes(">Rhino</span>") && !H.miningSessionCard(salvage, BASIS, {}).includes(">Rhino</span>"));
  check("scope view tolerates no data", H.miningScopeView(undefined, "ring") === null);
  check("fate: sold", H.miningFilterSessions(S, { ...none, fate: "sold" }, null).length === 1);
  check("fate: fuel", H.miningFilterSessions(S, { ...none, fate: "fuel" }, null).length === 3);
  check("place filter", H.miningFilterSessions(S, none, "Deriso 1 a").length === 1);
  check("salvage toggle alone is not a filter", !H.miningFilterActive({ ...none, salvage: true }, null));
  check("place counts as a filter", H.miningFilterActive(none, "x"));

  const visible = H.miningFilterSessions(S, none, null);
  const { recent, months } = H.miningFoldMonths(visible, false);
  check("last 30 days stay as cards", recent.length === 2);
  check("older sessions fold by month, newest first", months.map((m) => m.month).join() === "2026-09,2026-08");
  check("with a filter on nothing folds", H.miningFoldMonths(visible, true).months.length === 0);
  const row = H.miningMonthRow("2026-09", months[0].sessions, false);
  check("month row sums tons and marks fuel value approximate", row.includes("308 t") && row.includes("~5.8 M Cr"));
}

// --- hotspots join: by system + ring, deduped across repeat probes ---
{
  const idx = H.miningHotspotIndex([
    { system: "Bhagui", body: "Bhagui 3 A Ring", hotspots: [{ commodity: "Platinum", count: 1 }] },
    { system: "Bhagui", body: "Bhagui 3 A Ring", hotspots: [{ commodity: "Platinum", count: 2 }, { commodity: "Osmium", count: 1 }] },
    { system: "Elsewhere", body: "Nessa 7 A Ring", hotspots: [{ commodity: "Painite", count: 1 }] },
    // the author's real Synuefai ring: probed twice, spelled differently each time.
    { system: "Synuefai HR-T d4-7", body: "Synuefai HR-T d4-7 13 A Ring", hotspots: [{ commodity: "tritium", count: 2 }] },
    { system: "Synuefai HR-T d4-7", body: "Synuefai HR-T d4-7 13 A Ring", hotspots: [{ commodity: "Tritium", count: 2 }] },
    { system: "Nessa", body: "Nessa 7 A Ring", hotspots: [{ commodity: "tritium", count: 4 }] },
  ]);
  check("a lone lowercase spelling is capitalised",
    JSON.stringify(H.miningSessionHotspots(NESSA, idx)) === JSON.stringify([["Tritium", 4]]));
  check("spelling variants of one commodity merge, capitalised",
    JSON.stringify(H.miningSessionHotspots({ system: "Synuefai HR-T d4-7", ring: "Synuefai HR-T d4-7 13 A Ring" }, idx)) === JSON.stringify([["Tritium", 2]]));
  const hs = H.miningSessionHotspots({ system: "Bhagui", ring: "Bhagui 3 A Ring" }, idx);
  check("repeat probes merge, keeping the higher count", JSON.stringify(hs) === JSON.stringify([["Platinum", 2], ["Osmium", 1]]));
  check("same ring name in another system does not match",
    H.miningSessionHotspots({ ...NESSA, system: "Nowhere" }, idx).length === 0);
  const card = H.miningSessionCard({ ...NESSA, system: "Bhagui", ring: "Bhagui 3 A Ring" }, BASIS, { hotspots: idx });
  check("card lists probed hotspots", card.includes("Probed hotspots") && card.includes("Platinum ×2"));
}

// --- places rail ---
{
  const S = [
    mini(0, "2026-10-22T15:30:00Z", { system: "Bhagui", ring: "Bhagui 3 A Ring", tons: 369, duration_minutes: 46,
      total_value: 115561410, fuel_value: 0, fuel_tons: 0, unsold_tons: 0, tons_by_commodity: { Platinum: 362, Palladium: 7 } }),
    mini(1, "2026-10-29T00:16:00Z", { system: "Synuefai", ring: "Synuefai 13 A Ring", tons: 339, duration_minutes: 39,
      total_value: 9303039, fuel_value: 9303039, unsold_tons: 0, tons_by_commodity: { Tritium: 339 } }),
    mini(2, "2026-10-30T00:16:00Z", { system: "Synuefai", ring: "Synuefai 13 A Ring", tons: 100, duration_minutes: 21,
      total_value: 0, fuel_value: 0, unsold_tons: 100, tons_by_commodity: { Tritium: 100 } }),
    mini(3, "2026-10-22T16:23:00Z", { system: "Reorte", ring: null, tons: 5, duration_minutes: 2, total_value: 0, tons_by_commodity: { Osmium: 5 } }),
    mini(4, "2026-10-31T00:00:00Z", { limpet_only: true, tons: 0 }),
  ];
  const byCr = H.miningPlaces(S, "cr");
  check("limpet-only groups never make a place", byCr.length === 3);
  check("sessions at one place aggregate", byCr.find((p) => p.place === "Synuefai 13 A Ring").sessions === 2);
  check("Cr/h ranks platinum first", byCr[0].place === "Bhagui 3 A Ring");
  check("places under 10 min sink to the bottom, unrated", byCr[2].place === "Reorte" && !byCr[2].ranked && byCr[2].tons_per_hour === null);
  const byT = H.miningPlaces(S, "t");
  check("t/h ranks by tonnage rate", byT[0].place === "Bhagui 3 A Ring" && byT[1].tons_per_hour > 0);
  const row = H.miningPlaceRow(byCr[1], "cr", byCr[0].value_per_hour, true);
  check("place row marks fuel-inclusive Cr/h approximate", row.includes("~") && row.includes("Cr/h"));
  check("place row says nothing about held ore", !row.includes("held"));
  check("selected place is marked", row.includes("mn-place on"));
  check("unrated place says why", H.miningPlaceRow(byCr[2], "cr", 1, false).includes("too short to rate"));
  check("place rows have no undefined", !/undefined|NaN/.test(byCr.map((p) => H.miningPlaceRow(p, "cr", 1, false)).join("")));
}

check("commodity colours are stable", H.miningCommodityColour("Thing X") === H.miningCommodityColour("Thing X"));
check("empty commodity bar renders nothing", H.miningCommodityBar({}) === "");
check("fmtMins handles hours", H.fmtMins(114) === "1h 54m");
check("fmtMins handles minutes", H.fmtMins(45) === "45m");
check("fmtMins handles under a minute", H.fmtMins(0.3) === "<1m");
check("fmtMins handles nothing", H.fmtMins(null) === "—" && H.fmtMins(0) === "—");

// --- planetary bodies ---
{
  const B = (body, over = {}) => ({ system: "S", body, status: "candidate", lead: 0, locations: 10,
    planet_class: "Rocky body", volcanism: null, gravity_g: 0.1, distance_ls: 100, distance_ly: 5,
    deployments: 0, last_visit: null, ...over });
  const result = { sessions: 1, tons: 25, minutes: 40, sold_value: 5000000, fuel_value: 0, total_value: 5000000,
    lost_tons: 0, tons_by_commodity: { Monazite: 25 }, last: "2026-12-01T00:00:00Z" };
  const all = [B("dud", { status: "surveyed", deployments: 1 }), B("far", { distance_ly: null, locations: 30 }),
    B("lead", { lead: 2, distance_ly: 900, volcanism: "metallic magma volcanism" }),
    B("paid", { status: "proven", deployments: 2, distance_ly: 50, result })];
  const names = (f) => H.miningBodiesView(all, { status: "all", metallic: false, sort: "lead", ...f }).map((b) => b.body).join();
  check("best lead: paid, then leads, duds last", names({}) === "paid,lead,far,dud", names({}));
  check("duds sort last", names({}).endsWith("dud"));
  check("nearest puts unknown distance last", names({ sort: "near" }) === "dud,paid,lead,far", names({ sort: "near" }));
  check("most locations", names({ sort: "locations" }).startsWith("far"));
  check("status and metallic filters", names({ status: "proven" }) === "paid" && names({ metallic: true }) === "lead");
  const cards = all.map(H.miningBodyCard);
  check("body cards: nothing undefined or NaN", !/undefined|NaN|null/.test(cards.join("")));
  check("proven card shows credits and tons", cards[3].includes("Proven · 5.0 M Cr") && cards[3].includes("25 t in 40m"));
  check("body names are escaped", !H.miningBodyCard(B("<img>")).includes("<img>"));
}

// --- deposits ---
{
  const rig = (over = {}) => ({ lat: 1, lon: 2, heading: 99, at: "2026-12-26T12:11:03Z", source: "f10", locked: false, ...over });
  const D = (over = {}) => ({ uid: "u1", name: "Deposit 1", body: "S 1", system: "S", lat: 1, lon: 2, radius: 1e6,
    location_no: null, verdict: "untested", notes: "", created_at: "2026-12-26T12:00:00Z", rigs: {}, calibration: null, ...over });
  const C = (over = {}) => ({ distance_m: 73.9, bearing: 98, heading: 99, check_offset_m: null, warnings: [], ...over });
  check("metres then kilometres", H.fmtMetres(73.94) === "73.9 m" && H.fmtMetres(340.4) === "340 m" && H.fmtMetres(2345) === "2.35 km");
  check("range says which way to turn", H.depositRange({ distance_m: 340, bearing: 8, turn: -12 }) === "340 m · 008° · 12° left");
  check("close enough is dead ahead", H.depositRange({ distance_m: 340, bearing: 98, turn: 1 }).endsWith("dead ahead"));
  check("no bearing when you're on it", H.depositRange({ distance_m: 0, bearing: 0, turn: -101 }) === "you're here");
  check("says which rig is next", /Mark rig 1/.test(H.calibrationLines(D())) && /Mark rig 2/.test(H.calibrationLines(D({ rigs: { 1: rig() } }))));
  check("no range off the body", H.depositRange(undefined) === "");
  check("no position is said, not zeroed", /No surface position/.test(H.positionLine(null)));
  const P = { lat: 1, lon: 2, heading: 5, vehicle: "srv", age: 3 };
  check("a fresh position carries no warning", !/ago/.test(H.positionLine(P)));
  check("an old position is flagged", /10m ago/.test(H.positionLine({ ...P, age: 600 })));
  const order = H.depositsInOrder([D({ uid: "a" }), D({ uid: "b" }), D({ uid: "c" }), D({ uid: "d" })], [{ uid: "d" }, { uid: "b" }]);
  check("this body first, nearest first, then newest", order.map((d) => d.uid).join("") === "dbac");
  check("order works with no position", H.depositsInOrder([D()], null).length === 1);
  const marks = H.depositCard(D({ rigs: { 1: rig({ vehicle: "foot" }), 2: rig({ vehicle: "srv" }) }, calibration: C({ heading: null }) }), true, null, []);
  check("each mark says who made it", /on foot · F10/.test(marks) && /Rhino facing 099°/.test(marks));
  check("no heading is shown when there is none", !/calibration heading/.test(marks));
  check("a clean calibration has no warning", !/mn-warn/.test(H.calibrationLines(D({ calibration: C() }))));
  const locked = H.depositCard(D({ rigs: { 1: rig({ locked: true }), 2: rig() } }), true, null, []);
  check("a locked rig can only be unlocked", (locked.match(/data-dep-act="unlock"/g) || []).length === 1
    && (locked.match(/data-dep-act="clear"/g) || []).length === 1);
  const withShots = H.depositCard(D(), true, null, [{ at: "2026-12-26T12:11:03Z", body: "S 1", heading: 99 }, { at: "2026-12-26T12:12:03Z", body: "S 2", heading: 1 }]);
  check("only shots from this body are offered", withShots.includes("12:11:03") && !withShots.includes("12:12:03"));
  const evil = H.depositCard(D({ name: "<img>", notes: "</textarea><img>", body: '"><img>' }), true, null, []);
  check("no tracing before two rigs", !locked.includes('data-dep-act="outline"'));
  check("tracing offered once calibrated", H.depositCard(D({ calibration: C() }), true, null, []).includes('data-dep-act="outline"'));
  const O = (over = {}) => ({ tons: 33, tons_by_commodity: { Gold: 33 }, sold_tons: 0, sold_value: 0, fuel_tons: 0,
    lost_tons: 0, unsold_tons: 33, visits: 1, last: "2026-12-26T14:46:57Z", ...over });
  check("unsold ore says so", H.depositOreText(O()) === "33 t Gold · none sold yet", H.depositOreText(O()));
  check("part sold gives credits and the rest", H.depositOreText(O({ sold_tons: 20, sold_value: 1.2e6, unsold_tons: 13, visits: 2 }))
    === "33 t Gold · 1.2 M Cr from 20 t sold · 13 t not sold yet · 2 visits");
  const card = (dep, ores, open = true) => H.depositCard(D(dep), open, null, [], ores);
  check("tons on the card, open or shut", [true, false].every((o) => card({}, { u1: O() }, o).includes(">33 t</span>")));
  check("ore replaces an Untested tag", !/muted-tag/.test(card({}, { u1: O() }, false)));
  check("your verdict stays beside the tons", /Worth it/.test(card({ verdict: "paid" }, { u1: O() }, false)));
  check("no ore is explained, but not before it's known", /No ore credited/.test(card({}, {})) && !/No ore credited/.test(card({}, null)));
  check("deposit text is escaped", !evil.includes("<img>"));
}

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
