// Static check: every field the Biology "Regions" view reads is one the
// backend actually emits.
//
// Run via ./run_tests.sh, or directly:  node tests/test_bio_region_contract.js
//
// This exists for the same reason as test_dom_contract.js. With no framework and
// no type checker, `_biology_log` in app.py and the template in app.js are joined
// only by string field names. A rename on the Python side doesn't throw in JS —
// `r.elsewhere_not_here` simply becomes `undefined`, and `.length` on it takes
// the whole tab down while `.map` silently renders nothing. Either way the first
// person to notice is the commander.
//
// So: pull the field names the JS reads off each roll-up, and demand app.py
// builds a dict containing them.

const fs = require("fs");
const path = require("path");

const appJs = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const appPy = fs.readFileSync(path.join(__dirname, "..", "app.py"), "utf8");

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; }
  else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

// The region view's template block, so we only inspect the code under test.
const view = appJs.slice(
  appJs.indexOf('if (groupBy === "regions")'),
  appJs.indexOf("// ---- Species / Genera roll-up views"));
check("regions view block found", view.length > 400, `got ${view.length} chars`);

// Fields read off a region row inside that block.
const readRegion = new Set();
for (const m of view.matchAll(/\br\.([a-z_][a-z0-9_]*)/g)) readRegion.add(m[1]);

// Every key app.py puts on a region roll-up entry.
const regionRoll = appPy.slice(
  appPy.indexOf("region_roll.append({"),
  appPy.indexOf("region_roll.sort("));
const emitted = new Set();
for (const m of regionRoll.matchAll(/"([a-z_]+)":/g)) emitted.add(m[1]);

check("region roll-up keys found in app.py", emitted.size >= 10,
      `found ${emitted.size}: ${[...emitted].join(", ")}`);

for (const f of readRegion) {
  check(`by_region emits "${f}"`, emitted.has(f),
        `app.js reads r.${f} in the regions view; app.py emits: ${[...emitted].sort().join(", ")}`);
}

// The species view gained a per-species region breakdown; pin that too.
const speciesFields = ["regions", "region_count"];
const speciesRoll = appPy.slice(appPy.indexOf("for sr in species_roll:"),
                                appPy.indexOf("# Per-region ledger"));
for (const f of speciesFields) {
  check(`by_species emits "${f}"`, speciesRoll.includes(`sr["${f}"]`),
        `app.js reads it on species rows`);
}

// Body rows carry the region and how it was decided; the tag renders both.
for (const f of ["region", "region_source"]) {
  check(`body rows emit "${f}"`, appPy.includes(`"${f}":`),
        "app.js renders the region tag from these");
}

// The inferred-vs-stated distinction must survive to the UI: if the template
// stops branching on it, an inference silently reads as game truth.
check("regions view distinguishes stated from inferred",
      view.includes("region_stated"),
      "the 'game-named' vs 'inferred' badge is the honesty guarantee here");

// app.js isn't the only consumer of the region roll-up: dashboard.py's Biology
// card reads it too, via .get(key, []) — which means a rename there reports
// "nothing missing" instead of raising. That is exactly what happened when
// `elsewhere_not_here` became `not_found_here` in 4b27fbe: the card returned []
// for weeks, and its own tests passed because their fixtures used the old key.
// So pin the Python-to-Python hop as well, not just the Python-to-JS one.
const dashboardPy = fs.readFileSync(path.join(__dirname, "..", "dashboard.py"), "utf8");
const brief = dashboardPy.slice(
  dashboardPy.indexOf("def biology_brief("),
  dashboardPy.indexOf("def ", dashboardPy.indexOf("def biology_brief(") + 10));

const readByDashboard = new Set();
for (const m of brief.matchAll(/\(here or \{\}\)\.get\("([a-z_]+)"/g)) readByDashboard.add(m[1]);
check("dashboard reads region fields", readByDashboard.size >= 3,
      `found ${readByDashboard.size}: ${[...readByDashboard].join(", ")}`);

for (const f of readByDashboard) {
  check(`by_region emits "${f}" (read by dashboard.py)`, emitted.has(f),
        `dashboard.py reads it off a region row; app.py emits: ${[...emitted].sort().join(", ")}`);
}

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
