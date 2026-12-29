// The Lighthouse codes box on Contacts (static/app.js: ctCodesHtml).
//
// Run via ./run_tests.sh, or directly:  node tests/test_contacts_codes_render.js

const fs = require("fs");
const path = require("path");
const escSrc = require("./app_escape.js");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const a = src.indexOf("function ctCodesHtml("), b = src.indexOf("async function loadContacts()", a);
if (a < 0 || b < 0) { console.error("could not locate ctCodesHtml in static/app.js"); process.exit(1); }
const draw = new Function(`${escSrc}; const ctAgo = () => "just now"; ${src.slice(a, b)} return ctCodesHtml;`)();

let pass = 0, fail = 0;
function check(name, cond) { if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); } }
check("nothing sent, no box", draw([]) === "" && draw(undefined) === "");
const html = draw([{ name: 'A<b>"', code: "LOR-7K2M-9XQP", at: "2026-12-27T01:23:45Z", line: 'CMDR A<b>" | LOR-7K2M-9XQP | 2026-12-27T01:23:45Z' }]);
check("the whole line is what gets copied", html.includes('data-copy="CMDR A&lt;b&gt;&quot; | LOR-7K2M-9XQP | 2026-12-27T01:23:45Z"'));
check("names are escaped", !html.includes("<b>\"") && html.includes("A&lt;b&gt;"));
console.log(`contact codes: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
