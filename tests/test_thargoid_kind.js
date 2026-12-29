// Death log's Thargoid scout/interceptor split (static/app.js: thargoidKind).
//
// Run via ./run_tests.sh, or directly:  node tests/test_thargoid_kind.js
//
// the author's own death log has both: two "scout"/"scout_q" kills and one
// "unknownsaucer_e" kill — he confirmed the saucer one is an Interceptor and
// asked whether the app could tell them apart, since the badge used to say
// generic "Thargoid kill" for either.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("const THARGOID_SCOUT_PREFIXES");
const end = src.indexOf("function renderDeathLogSection");
if (start < 0 || end < 0) {
  console.error("could not locate thargoidKind in static/app.js");
  process.exit(1);
}
const { thargoidKind } = eval(`(function () { ${src.slice(start, end)}
  return { thargoidKind };
})()`);

let pass = 0, fail = 0;
function check(name, cond) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); }
}

check("scout is a Scout", thargoidKind("scout") === "Scout");
check("scout_q is a Scout", thargoidKind("scout_q") === "Scout");
check("unknownsaucer_e is an Interceptor", thargoidKind("unknownsaucer_e") === "Interceptor");
check("basilisk is an Interceptor", thargoidKind("basilisk") === "Interceptor");
check("cyclops is an Interceptor", thargoidKind("cyclops") === "Interceptor");
check("a human ship key is neither", thargoidKind("krait_mkii") === null);
check("null/undefined ship key is neither", thargoidKind(null) === null && thargoidKind(undefined) === null);

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
