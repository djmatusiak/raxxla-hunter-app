// The page-wide HTML escaper (`esc`) from static/app.js, as source text.
//
// The render tests lift individual functions out of app.js and run them with
// `new Function(harness)`; every render function now escapes its data through
// `esc`, so each harness prepends this. Read from app.js rather than copied, so
// the tests exercise the real escaper.

const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("const ESC_MAP");
const end = src.indexOf("\n", src.indexOf("function esc("));
if (start < 0 || end < 0) throw new Error("could not locate esc() in static/app.js");

module.exports = src.slice(start, end) + "\n";
