// The game folder block (static/app.js: folderHtml).
const fs = require("fs");
const path = require("path");
const escSrc = require("./app_escape.js");
const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const a = src.indexOf("function folderHtml("), b = src.indexOf("function drawFolder()", a);
if (a < 0 || b < 0) { console.error("could not locate folderHtml in static/app.js"); process.exit(1); }
const draw = new Function(`${escSrc}; ${src.slice(a, b)}; return folderHtml;`)();

let pass = 0, fail = 0;
function check(name, cond) { if (cond) pass++; else { fail++; console.log("  FAIL: " + name); } }
const bad = '<img src=x onerror="1">';
const st = { busy: false, msg: "", typed: "" };
const none = { path: null, exists: false, files: 0, picked: false };

check("asks where the game is", draw(none, st, false).includes("Where is Elite Dangerous?") && draw(none, st, false).includes("Not found"));
check("an empty folder is not called missing", draw({ ...none, path: "C:/x", exists: true }, st, false).includes("No journals yet"));
check("says a picked folder has gone", draw({ ...none, path: "D:/x" }, st, false).includes("(missing)"));
check("settings show the count", draw({ path: "C:/x", exists: true, files: 12, picked: false }, st, true).includes("12"));
check("going back to finding it needs a pick", !draw(none, st, true).includes('"forget"') && draw({ ...none, picked: true }, st, true).includes('"forget"'));
check("nothing can be pressed while busy", !/<(button|input)(?![^>]* disabled)[^>]*>/.test(draw(none, { ...st, busy: true }, false)));
check("escapes", !draw({ ...none, path: bad }, { ...st, msg: bad, typed: bad }, false).includes("<img"));
console.log(`game folder: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
