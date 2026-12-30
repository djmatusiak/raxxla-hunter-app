// The update block (static/app.js: updateHtml).
const fs = require("fs");
const path = require("path");
const escSrc = require("./app_escape.js");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const a = src.indexOf("const UPDATE_BUSY"), b = src.indexOf("function drawUpdate()", a);
const m = src.indexOf("function mdInline(");
if (a < 0 || b < 0 || m < 0) { console.error("could not locate updateHtml in static/app.js"); process.exit(1); }
const draw = new Function(`${escSrc}; ${src.slice(m, src.indexOf("\n}", m) + 2)}; ${src.slice(a, b)}; return updateHtml;`)();

let pass = 0, fail = 0;
function check(name, cond) { if (cond) pass++; else { fail++; console.log("  FAIL: " + name); } }
const bad = '<img src=x onerror="1">';
const st = { msg: "" };
const u = { version: "1.0.0", app: true, status: "newest", newer: null, updated: null, error: null, percent: 0 };
const newer = { version: "1.1.0", notes: ["Faster"], size: 19e6 };

check("quiet at the top when there is nothing new", draw(u, st, false) === "");
check("settings offer a check", draw(u, st, true).includes('"check"') && draw(u, st, true).includes("newest version"));
check("a failed check doesn't claim you're up to date", !draw({ ...u, status: "failed", error: "No luck" }, st, true).includes("newest version"));
check("offers the update with what's new", /1\.1\.0.*19 MB[\s\S]*Faster[\s\S]*"install"[\s\S]*"later"/.test(draw({ ...u, status: "available", newer }, st, false)));
check("no second press while it downloads", / disabled>Downloading… 40%/.test(draw({ ...u, status: "downloading", percent: 40, newer }, st, false)));
check("a copy run from Python can't update itself", draw({ ...u, app: false, status: "available", newer }, st, false) === "" && !draw({ ...u, app: false }, st, true).includes("button"));
check("says what changed afterwards", /now 1\.0\.0[\s\S]*Shiny[\s\S]*"seen"/.test(draw({ ...u, updated: { version: "1.0.0", notes: ["Shiny"] } }, st, false)));
check("bold is bold", draw({ ...u, updated: { version: "1.0.0", notes: ["Press **Send** " + bad] } }, st, false).includes("<strong>Send</strong> &lt;img"));
check("says when a version wouldn't start", /back on 1\.0\.0[\s\S]*1\.1\.0 wouldn't start/.test(draw({ ...u, failed: "1.1.0" }, st, false)));
check("settings switch versions, the top doesn't", draw({ ...u, others: ["0.9.0"] }, st, true).includes('"use/0.9.0"') && draw({ ...u, others: ["0.9.0"] }, st, false) === "");
check("escapes", !draw({ ...u, version: bad, status: "available", error: bad, newer: { version: bad, notes: [bad], size: 1 } }, st, true).includes("<img"));
console.log(`updates: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
