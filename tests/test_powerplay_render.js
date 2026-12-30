// The Powerplay card on the Commander page (static/app.js: powerplayHtml).
// Run via ./run_tests.sh, or directly:  node tests/test_powerplay_render.js
const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("let ppWeek = null");
const end = src.indexOf("function wirePowerplay");
if (start < 0 || end < 0) { console.error("could not locate powerplayHtml in static/app.js"); process.exit(1); }
const { powerplayHtml } = new Function(`${require("./app_escape")}
  const tsLocal = (s) => s;
  ${src.slice(start, end)}
  return { powerplayHtml };`)();

let pass = 0, fail = 0;
const check = (name, cond) => { if (cond) pass++; else { fail++; console.log("  FAIL: " + name); } };

const weeks = Array.from({ length: 12 }, (_, i) => ({ start: new Date(Date.UTC(2026, 11, 24 - 7 * i, 7)).toISOString(), merits: 0, places: [] }));
weeks[1] = { ...weeks[1], merits: 500, places: [
  { system: "<b>Alpha", merits: 300, held: { power: "B Power", state: "Fortified", seen_at: "x" } },
  { system: null, merits: 150, held: null },
  { system: "Beta", merits: 40, held: { power: null, state: "Unoccupied", seen_at: "x" } },
  { system: "Gamma", merits: 10, held: { power: "A Power", state: "Stronghold", seen_at: "x" } }] };
const p = { power: "A Power", rank: 6, merits: 25000, pledged_at: "2026-01-01T00:00:00Z", next: { rank: 7, from: 23000, to: 31000 }, weeks };

check("nothing for someone who never pledged", powerplayHtml(null, null) === "");
let html = powerplayHtml(p, null);
check("distance to the next rank", html.includes(`${(6000).toLocaleString()} merits to rank 7`) && html.includes("width:25.0%"));
check("opens on the newest week with merits", html.includes('<h3 class="pp-title">Last week') && (html.match(/aria-pressed="true"/g) || []).length === 1);
check("a bar for every week, oldest first", (html.match(/class="pp-week/g) || []).length === 13 && html.indexOf(weeks[11].start) < html.indexOf(weeks[0].start));
check("places with who held them", html.includes("Fortified · B Power") && html.includes("Held by nobody") && html.includes("Stronghold · your power"));
check("merits from a closed game", html.includes("Arrived while the game was closed"));
check("names are escaped", !html.includes("<b>Alpha") && html.includes("&lt;b&gt;Alpha"));
html = powerplayHtml(p, weeks[0].start);
check("an empty week says so", html.includes('pp-title">This week') && html.includes("No merits logged that week."));
check("a week that has left the list falls back", powerplayHtml(p, "gone").includes("Last week <span"));
html = powerplayHtml({ ...p, power: null, rank: null, merits: null, pledged_at: null, next: null }, null);
check("after leaving a power", html.includes("Not pledged") && !html.includes("merits to rank") && !html.includes("rank-bar-fill"));

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
