// The one-line answer on top of the unrecorded popup (static/app.js).
// Run via ./run_tests.sh, or directly:  node tests/test_unrecorded_verdict.js
//
// It must never say "nothing missing" while gaps are still unanswered.

const fs = require("fs");
const path = require("path");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("function unrecordedVerdict(un)");
const end = src.indexOf("function openUnrecordedDialog(d)");
if (start < 0 || end <= start) {
  console.error("could not locate unrecordedVerdict in static/app.js");
  process.exit(1);
}
const verdict = eval(`(function () { ${src.slice(start, end)}; return unrecordedVerdict; })()`);

let pass = 0, fail = 0;
function check(name, got, want) {
  if (got === want) { pass++; return; }
  fail++;
  console.error(`FAIL ${name}\n  got:  ${got}\n  want: ${want}`);
}
const cov = { b: { slots: 25, missing: 0 }, d: { slots: 111, missing: 0 } };
check("all recorded", verdict({ total: 0, coverage: cov, spansh_state: "complete" }),
  "Nothing missing here: all 136 systems it could check are already recorded.");
check("some found", verdict({ total: 229, coverage: cov, estimated_total: 6, spansh_state: "complete" }),
  "Yes: 229 systems exist here that no database has. 6 guesses below might be worth a try.");
check("one found", verdict({ total: 1, coverage: cov }), "Yes: 1 system exists here that no database has.");
check("unanswered gaps", verdict({ total: 0, coverage: cov, unchecked: 24 }),
  "Nothing missing found yet. 24 gaps still need checking.");
check("incomplete Spansh", verdict({ total: 4, coverage: cov, spansh_state: "partial" }),
  "Maybe: 4 systems look unrecorded, but Spansh's list is incomplete.");
check("nothing to check", verdict({}), "Can't tell: too little is known here to check for missing systems.");

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
