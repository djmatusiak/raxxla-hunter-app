// Shared sortable-list logic (static/app.js).
//
// Run via ./run_tests.sh, or directly:  node tests/test_sort.js
// Skipped automatically if node isn't installed — the Python suite is the
// baseline and must never depend on a JS runtime being present.
//
// The behaviour worth pinning is how UNKNOWNS sort. A missing distance is not
// zero and a missing score is not the worst score; if either sorted as a value,
// systems with incomplete data would lead the list in one direction and look
// deliberately ranked. Unknown must fall to the bottom regardless of direction.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

// Pull just the sorting helpers out of app.js so this needs no DOM.
const start = src.indexOf("function youPos()");
const end = src.indexOf("// Remembers the choice per list");
if (start < 0 || end < 0) {
  console.error("could not locate the sort helpers in static/app.js");
  process.exit(1);
}
const state = { summary: { you: { star_pos: [1000, 0, 0] } } };
const store = { get: () => null, set: () => {} };
const $ = () => null;

// `const` declared inside eval does not leak to module scope, so evaluate the
// block inside a function and hand back the bindings under test.
const { sortRows, distLabel, rowDistance, SORT_KEYS } =
  eval(`(function () { ${src.slice(start, end)}
    return { sortRows, distLabel, rowDistance, SORT_KEYS };
  })()`);

let pass = 0, fail = 0;
function check(name, cond) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); }
}

// --- numeric, descending: unknown must STILL be last, not first ---
let r = sortRows([{ score: 5 }, { score: null }, { score: 90 }], "score");
check("descending numeric order", r[0].score === 90 && r[1].score === 5);
check("unknown score sorts last (descending)", r[2].score === null);

// --- strings ---
r = sortRows([{ name: "Zeta" }, { name: "alpha" }, { name: "Mu" }], "name");
check("string sort ignores case", r[0].name === "alpha" && r[2].name === "Zeta");

r = sortRows([{ underlay: "b" }, { underlay: "" }, { underlay: "a" }], "engine");
check("blank engine name sorts last", r[2].underlay === "");

// --- distance is always measured from you ---
r = sortRows([{ star_pos: [1010, 0, 0] }, { star_pos: [1000, 0, 0] }, { star_pos: null }], "distance");
check("nearest to YOU wins", r[0].star_pos[0] === 1000);
check("missing position sorts last", r[2].star_pos === null);
check("rowDistance ignores any dist_from_sol field and needs a position",
      rowDistance({ dist_from_sol: 42 }) === null);

// --- booleans ---
r = sortRows([{ visited: false }, { visited: true }], "found");
check("found sorts visited first", r[0].visited === true);

// --- purity ---
const input = [{ score: 1 }, { score: 2 }];
sortRows(input, "score");
check("input array is not mutated", input[0].score === 1);

// --- the displayed distance must match the distance sorted on ---
state.summary.you.star_pos = [0, 0, 0];
const row = { star_pos: [3, 4, 0], dist_from_sol: 999 };
check("label always measures from you, ignoring any dist_from_sol field",
      distLabel(row) === "5 LY from you");
check("no distance at all renders empty", distLabel({}) === "");
state.summary.you.star_pos = [1000, 0, 0];

// --- unknown key is a no-op rather than a crash ---
r = sortRows([{ name: "a" }], "nonexistent-key");
check("unknown sort key returns rows unchanged", r.length === 1);

// --- Catalogued POI table -------------------------------------------------
// One row per POI, so type/rating/description are the row's own. 3,520 of 4,146
// POIs carry no rating and 548 no position; both must sort LAST whichever way
// the column is pointing, or an unrated tourist beacon leads "best rated".
r = sortRows([{ stars: 3.9 }, { stars: null }, { stars: 4.8 }], "rating");
check("rating sorts best first", r[0].stars === 4.8 && r[1].stars === 3.9);
check("unrated sorts last, not as zero", r[2].stars === null);

r = sortRows([{ system: "Zeta" }, { system: "Alpha" }], "system");
check("system sorts alphabetically", r[0].system === "Alpha");

r = sortRows([{ kind_label: "Thargoid" }, { kind_label: "GEC Scenic" }], "kind");
check("type sorts alphabetically", r[0].kind_label === "GEC Scenic");

r = sortRows([{ detail: "zebra" }, { detail: null, label: "abacus" }], "what");
check("description falls back to the POI label", r[0].label === "abacus");

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
