// Static check: every dataset property the JS reads is one the HTML emits.
//
// Run via ./run_tests.sh, or directly:  node tests/test_dom_contract.js
//
// This exists because of a real bug. A dashboard card was rendered with
// `data-goto=` while the click handler read `dataset.key`, so every card opened
// `/api/dashboard/undefined` and the panel said "Loading undefined…". Nothing
// threw — `dataset.key` is simply `undefined` — so it reached the browser.
//
// With no framework and no type checker, the template and its handler are only
// connected by a string. This walks both sides and demands they agree.

const fs = require("fs");
const path = require("path");

const FILES = ["app.js", "boxel3d.js", "globe.js", "galaxy.js", "elite84.js", "story.js"].map((f) =>
  path.join(__dirname, "..", "static", f));

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

// dataset.fooBar  <->  data-foo-bar="..."
const camelToKebab = (s) => s.replace(/[A-Z]/g, (m) => "-" + m.toLowerCase());

for (const file of FILES) {
  if (!fs.existsSync(file)) continue;
  const src = fs.readFileSync(file, "utf8");
  const name = path.basename(file);

  // Everything read as `X.dataset.prop` or destructured `dataset` access.
  const read = new Set();
  for (const m of src.matchAll(/\.dataset\.([A-Za-z][A-Za-z0-9]*)/g)) read.add(m[1]);

  // Everything written as data-foo=  (template literals and plain HTML alike),
  // plus anything set imperatively via .dataset.x = ...
  const written = new Set();
  for (const m of src.matchAll(/data-([a-z][a-z0-9-]*)\s*=/g)) written.add(m[1]);
  for (const m of src.matchAll(/\.dataset\.([A-Za-z][A-Za-z0-9]*)\s*=[^=]/g)) {
    written.add(camelToKebab(m[1]));
  }

  // The HTML file is the other half of the contract.
  const html = fs.readFileSync(
    path.join(__dirname, "..", "static", "index.html"), "utf8");
  for (const m of html.matchAll(/data-([a-z][a-z0-9-]*)\s*=/g)) written.add(m[1]);

  for (const prop of read) {
    const attr = camelToKebab(prop);
    check(`${name}: dataset.${prop} has a matching data-${attr}`,
          written.has(attr),
          `nothing in the templates emits data-${attr} — the handler will read undefined`);
  }
}

// Element ids wired at MODULE SCOPE must exist in the HTML.
//
// A handler bound inside a function fails alone; `$("#typo").addEventListener`
// at top level throws while app.js is still being evaluated, so every function
// defined after it is never created and the entire app dies silently on load.
// Top-level statements in this file are unindented, which is the whole test:
// look only at lines starting in column 0. Ids used inside functions are
// exempt because plenty of them are minted by templates at render time.
{
  const html = fs.readFileSync(path.join(__dirname, "..", "static", "index.html"), "utf8");
  const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map((m) => m[1]));
  for (const file of FILES) {
    if (!fs.existsSync(file)) continue;
    const name = path.basename(file);
    const top = fs.readFileSync(file, "utf8").split("\n")
      .filter((l) => /^[^\s]/.test(l)).join("\n");
    for (const m of top.matchAll(/\$\("#([A-Za-z0-9_-]+)"\)/g)) {
      check(`${name}: #${m[1]} is wired at load and exists in index.html`,
            ids.has(m[1]),
            `app.js throws during evaluation and everything defined below it never runs`);
    }
  }
}

// The specific regression: dashboard cards must carry the key their handler reads.
const app = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const cardTpl = app.slice(app.indexOf('class="dash-card"'),
                          app.indexOf('class="dash-card"') + 200);
check("dashboard card emits data-key", cardTpl.includes("data-key="),
      "cards opened /api/dashboard/undefined when this was data-goto=");
check("dashboard card emits data-label", cardTpl.includes("data-label="));

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
