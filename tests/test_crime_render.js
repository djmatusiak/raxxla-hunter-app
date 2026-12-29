// Crime dashboard helpers (static/app.js: crimeJobs / crimeFilterJobs /
// crimeGroupJobs / crimeTickStatus / crimeBarcode).
//
// Run via ./run_tests.sh, or directly:  node tests/test_crime_render.js
//
// The point of the dashboard is that you never scroll 400 mixed rows: recent
// jobs show, older ones fold by month, and any filter unfolds everything so
// a match can't hide inside a closed month.

const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("const CRIME_TYPE_LABEL");
const end = src.indexOf("function crimeRaidPill");
if (start < 0 || end < 0) {
  console.error("could not locate the crime helpers in static/app.js");
  process.exit(1);
}

const ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const tsShort = (s) => (s || "").replace("T", " ").slice(0, 16);
const crimeState = { faction: null, open: new Set() };
const h = new Function("esc", "tsShort", "crimeState", src.slice(start, end) +
  "return { crimeJobs, crimeFilterJobs, crimeFilterActive, crimeGroupJobs, crimeTickStatus, crimeBarcode, crimeJobOutcomeGroup };")(
  esc, tsShort, crimeState);

let pass = 0, fail = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) pass++; else { fail++; console.log(`  FAIL: ${name}\n    got  ${g}\n    want ${w}`); }
}

const part = (status) => ({ faction: "Elysia Transport Corporation", status, amount: 25000 });
const raid = (start, outcome, era = "4.5", extra = {}) => ({
  id: `raid-${start}`, start, outcome, era, factions: ["Elysia Transport Corporation"], crimes: [], ...extra });
const data = {
  raids: [raid("2026-12-13T05:18:09Z", "paid"), raid("2026-12-13T04:52:32Z", "clean"),
          raid("2026-10-06T10:00:00Z", "legacy", "legacy", { factions: ["The Dark Wheel"] })],
  smuggling: [{ id: "smuggle-1", end: "2026-12-13T01:52:14Z", scans: 0 }],
};

const jobs = h.crimeJobs(data);
eq("newest first, raids and smuggling mixed", jobs.map((j) => j.id),
  ["raid-2026-12-13T05:18:09Z", "raid-2026-12-13T04:52:32Z", "smuggle-1", "raid-2026-10-06T10:00:00Z"]);

const grouped = h.crimeGroupJobs(jobs, false);
eq("older than 30 days folds by month", [grouped.recent.length, grouped.months.map((m) => m.month)], [3, ["2026-10"]]);
eq("a filter unfolds everything", h.crimeGroupJobs(jobs, true).months, []);

const base = { kind: "all", outcome: "any", faction: "", era: "all" };
eq("default filter is inactive", h.crimeFilterActive(base), false);
eq("busted = confirmed raids however settled", h.crimeFilterJobs(jobs, { ...base, outcome: "busted" }).map((j) => j.id),
  ["raid-2026-12-13T05:18:09Z"]);
eq("unscanned smuggling counts as clean", h.crimeFilterJobs(jobs, { ...base, outcome: "clean" }).map((j) => j.id),
  ["raid-2026-12-13T04:52:32Z", "smuggle-1"]);
eq("faction filter keeps only its raids", h.crimeFilterJobs(jobs, { ...base, faction: "The Dark Wheel" }).length, 1);
eq("since 4.5 drops legacy raids, keeps smuggling", h.crimeFilterJobs(jobs, { ...base, era: "45" }).length, 3);

eq("confirmed beats cleared", h.crimeTickStatus({ parts: [part("cleared"), part("confirmed")] }), "confirmed");
eq("no parts is pending", h.crimeTickStatus({}), "pending");

const bar = h.crimeBarcode({
  confirmed_at: "2026-12-13T05:18:33Z", confirm_after: 2, confirm_s: 24,
  exit: { kind: "supercruise", timestamp: "2026-12-13T05:43:13Z" }, exit_s: 1504,
  crimes: [{ crime_type: "onFoot_assault", parts: [part("confirmed")] },
           { crime_type: "onFoot_murder", parts: [part("confirmed")] },
           { crime_type: "onFoot_murder", parts: [part("confirmed")] }],
});
const order = [...bar.matchAll(/class="(cr-loud|cr-tick[^"]*)"/g)].map((m) => m[1].split(" ")[0]);
eq("the loud line sits after the crimes before the confirm", order, ["cr-tick", "cr-tick", "cr-loud", "cr-tick"]);
eq("murders are tall ticks", (bar.match(/cr-kill/g) || []).length, 2);
eq("notes give confirm and exit times", /confirmed \+24s · supercruise \+25m/.test(bar), true);

const wanted = h.crimeBarcode({ already_wanted: true, confirmed_at: "x", confirm_after: 0,
  crimes: [{ crime_type: "onFoot_murder", parts: [part("confirmed")] }] });
eq("already wanted puts the line first", /^<div class="cr-barcode"><span class="cr-loud"/.test(wanted), true);
eq("victim names are escaped in tooltips", /&lt;b&gt;/.test(h.crimeBarcode({
  crimes: [{ crime_type: "murder", victim: "<b>x</b>", parts: [part("cleared")] }] })), true);

console.log(`crime render: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
