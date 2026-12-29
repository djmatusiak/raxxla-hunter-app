// Unclaimed credit in a system somebody else already found (static/app.js).
//
// Run via ./run_tests.sh, or directly:  node tests/test_system_claims.js
//
// The bug this pins down: the System Info value box printed the sum of every
// body's CURRENT worth under the caption "full scan + map". In Thailooe YP-X
// e1-17 — 41 bodies, all discovered by someone else, not one of them ever
// probed — that read 0.42M when flying the probes in pays 4.15M. The 3.7M
// difference IS the first-mapped bonus, and the panel that was supposed to
// point at it was quietly reporting the picked-over number instead.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("const BODY_VALUE_EST = {");
const end = src.indexOf("// Authoritative Vista Genomics values");
// `end <= start`, not `end < 0`: markers that are both present but reversed
// otherwise slice to "" and surface as a confusing TDZ error downstream.
if (start < 0 || end <= start) {
  console.error("could not locate the value helpers in static/app.js");
  process.exit(1);
}
const { bodyValue, bodyValueMapped, systemClaims, probeOpen, firstDiscoveredByYou,
        isGasGiant, isTerrestrial } =
  eval(`(function () { ${src.slice(start, end)}
    return { bodyValue, bodyValueMapped, systemClaims, probeOpen, firstDiscoveredByYou,
             isGasGiant, isTerrestrial };
  })()`);

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

// A body as the journal records it. Defaults describe the Thailooe case:
// someone else's discovery, no probe ever fired at it.
function jbody(o = {}) {
  return { name: "b", j: Object.assign({
    was_discovered: true, was_mapped: false, mapped: false,
    planet_class: "High metal content body",
    value_est: 24869, value_if_mapped: 251671,
  }, o) };
}

// --- the two values are genuinely different numbers ---

check("as it stands uses the exact journal value",
  bodyValue(jbody()).total === 24869);
check("probed uses the journal's if-mapped value",
  bodyValueMapped(jbody()) === 251671);
check("the journal beats EDSM/Spansh, which knows nothing about this body's state",
  bodyValue({ j: jbody().j, o: { scan_value: 999, mapping_value: 999 } }).total === 24869);
check("an online-only body (never scanned by you) still prices from EDSM/Spansh",
  bodyValueMapped({ o: { scan_value: 1000, mapping_value: 4000 } }) === 5000);
check("an unmappable body is worth the same either way",
  bodyValueMapped(jbody({ value_est: 1287, value_if_mapped: 1287 })) === 1287);

// --- what is still unclaimed ---

const thailooe = systemClaims([
  jbody({ value_est: 1287, value_if_mapped: 1287 }),   // the arrival star
  jbody(), jbody(), jbody(),
]);
check("counts every body no probe has touched", thailooe.unmapped === 4);
check("totals what the system is worth as it stands",
  thailooe.valueNow === 1287 + 24869 * 3, String(thailooe.valueNow));
check("totals what it pays once probed",
  thailooe.valueMapped === 1287 + 251671 * 3, String(thailooe.valueMapped));
check("the gap between them is the unclaimed first-mapped bonus",
  thailooe.unmappedValue === (251671 - 24869) * 3, String(thailooe.unmappedValue));

check("a body someone has already probed is not going spare",
  systemClaims([jbody({ was_mapped: true })]).unmapped === 0);
check("a body YOU probed is not going spare either — the credit is already yours",
  systemClaims([jbody({ mapped: true })]).unmapped === 0);
check("your own unprobed body still counts: the first-map bonus is real either way",
  systemClaims([jbody({ was_discovered: false })]).unmapped === 1);

// --- biology ---
//
// Genera only appear on a DSS scan. A body nobody has probed is a body whose
// biology nobody has seen, so the x5 first-logged bonus is almost certainly
// still there — even though someone else's name is on the system.

const bio = systemClaims([
  jbody({ biological_count: 1 }),
  jbody({ biological_count: 3 }),
  jbody(),                                    // no signals
  jbody({ biological_count: 2, was_mapped: true }),  // probed: genera are public
]);
check("counts bodies with unseen biology", bio.bioUnprobed === 2);
check("sums the signals on them", bio.bioSignals === 4);
check("a probed body's biology is not counted as unseen",
  bio.bioSignals === 4 && bio.bioUnprobed === 2);

// A body known only from EDSM/Spansh has no journal record, so there is no
// WasMapped to reason from. Silence is not a claim — it must not inflate.
const onlineOnly = systemClaims([{ o: { scan_value: 1000, mapping_value: 4000, bio: 2 } }]);
check("an online-only body claims nothing", onlineOnly.unmapped === 0 && onlineOnly.bioUnprobed === 0);
check("but its value still lands in both totals",
  onlineOnly.valueNow === 5000 && onlineOnly.valueMapped === 5000);

// The Leftovers tab's sort/filter tests lived here. The tab was folded into
// Jump Log (commit 100e7c7) and leftoverRows/LEFTOVER_SORTS/loadLeftovers no
// longer exist in static/app.js, so the marker lookup below them failed and
// process.exit(1) killed the rest of this file before it ran. Dropped.
// The backend half is alive and still covered: claims.leftovers() and
// GET /api/leftovers have no frontend caller left, but tests/test_claims.py
// exercises them directly.

// --- the predicates must agree with claims.py, body for body ---

check("a star is never an unprobed body",
  !probeOpen(jbody({ planet_class: null, star_type: "B" }).j));
check("nor is a belt cluster",
  !probeOpen(jbody({ planet_class: null }).j));
check("a planet is",
  probeOpen(jbody().j));
check("stars stay out of the count",
  systemClaims([jbody({ planet_class: null, star_type: "B" }), jbody()]).unmapped === 1);

check("a map lost with the ship reopens the body",
  probeOpen(jbody({ mapped: true, map_lost: true }).j));
check("a map you banked does not",
  !probeOpen(jbody({ mapped: true }).j));

check("was_discovered false alone is NOT your first discovery",
  !firstDiscoveredByYou(jbody({ was_discovered: false, was_mapped: true }).j));
check("a genuine deep-space find is",
  firstDiscoveredByYou(jbody({ was_discovered: false }).j));
check("a find you died before selling is not",
  !firstDiscoveredByYou(jbody({ was_discovered: false, scan_lost: true }).j));
check("someone else's find is not yours",
  !firstDiscoveredByYou(jbody({ was_discovered: true }).j));
// Size and gravity extremes are terrestrial-only: a gas giant wins on radius
// every time, and its g-force is unreachable — Thailooe's "high-g!" 6.98 g was a
// Sudarsky class IV giant nobody can land on.
check("a gas giant is not terrestrial", isGasGiant({ planet_class: "Sudarsky class IV gas giant" })
  && !isTerrestrial({ planet_class: "Sudarsky class IV gas giant" }));
check("a water giant counts as a giant too", isGasGiant({ planet_class: "Water giant" }));
check("an HMC world is terrestrial", isTerrestrial({ planet_class: "High metal content body" }));
check("a star is neither", !isTerrestrial({ star_type: "M" }) && !isGasGiant({ star_type: "M" }));

check("nothing in charted space is your find — Earth included",
  !firstDiscoveredByYou(jbody({ was_discovered: false, charted_space: true }).j));

console.log(`system claims: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
