// Operations session rows (static/app.js: renderOperationsSession).
//
// Run via ./run_tests.sh, or directly:  node tests/test_operations_render.js
//
// Frontline Runner is the staging hub every squad launches from (Frontline
// Solutions' own text calls it the "Operation Runner", "anchors the flow of
// the Operation" — not the mission itself), and it shows up in nearly every
// session. Left as an ordinary tag it drowns out the actual objective site
// (Hijacked Megaship, Compromised Cargo Depot, …), so it's demoted to a
// separate muted "via" tag instead.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("const OPERATIONS_HUB_SITES");
const end = src.indexOf("async function loadOperations");
if (start < 0 || end < 0) {
  console.error("could not locate renderOperationsSession in static/app.js");
  process.exit(1);
}

const harness = `${require("./app_escape")}
  const tsShort = (s) => !s ? "" : s.replace("T", " ").replace("Z", "").slice(0, 16);
  const fmtDuration = (a, b) => "12m";
  const crShort = (n) => String(Math.round(n));
  ${src.slice(start, end)}
  return { renderOperationsSession, operationsByType, OPERATIONS_HUB_SITES };
`;
const { renderOperationsSession, operationsByType } = new Function(harness)();

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

function session(sites, extra = {}) {
  return { mode: "squad", start: "t1", end: "t2", duration_minutes: 12,
    members: [], kills: 0, bounty_total: 0, sites, ...extra };
}

{
  const html = renderOperationsSession(session(["Frontline Runner", "Hijacked Megaship"]));
  check("objective site rendered as a plain tag", html.includes(`<span class="tag">Hijacked Megaship</span>`));
  check("hub demoted to a muted via-tag", html.includes(`via Frontline Runner`));
  check("hub not also rendered as a plain tag", !html.includes(`<span class="tag">Frontline Runner</span>`));
}

{
  // Only the hub visited (a launch that never reached its objective, or the
  // objective site itself wasn't logged) — no via-tag with nothing to pair it with is fine either way.
  const html = renderOperationsSession(session(["Frontline Runner"]));
  check("hub-only session still renders the via-tag", html.includes("via Frontline Runner"));
}

{
  const html = renderOperationsSession(session(["Compromised Cargo Depot"]));
  check("session with no hub visit renders the objective plainly", html.includes(`<span class="tag">Compromised Cargo Depot</span>`));
  check("no stray via-tag when the hub was never visited", !html.includes("via Frontline Runner"));
}

{
  // Confirmed 2026-09-03 by the author actually playing them.
  const html = renderOperationsSession(session(["Research Vessel"], { operation_types: ["Biohazard Takedown"] }));
  check("confirmed operation type rendered as a headline tag", html.includes(`<span class="tag good">Biohazard Takedown</span>`));
}

{
  // The squadmate picked in the rail is highlighted on each card.
  const html = renderOperationsSession(session(["Research Vessel"], { members: ["Ann", "Bob"] }), "Bob");
  check("selected squadmate highlighted", html.includes(`<span class="tag good">Bob</span>`) && html.includes(`<span class="tag">Ann</span>`));
}

{
  // A site with no confirmed type must not render a guessed tag.
  const html = renderOperationsSession(session(["Some Unmapped Future Site"], { operation_types: [] }));
  check("no operation-type tag when unmapped", !html.includes(`class="tag good"`));
}

{
  const html = renderOperationsSession(session(["Frontline Runner"], { operation_types: ["Rapid Response"], clue: { site: "Schmidt <Mine>", why: "shuttled" } }));
  check("place from the clue, with how it was named", html.includes("Schmidt &lt;Mine&gt;") && html.includes("How this run was named: shuttled"));
}

{
  const mats = ["A", "B", "C", "D", "E", "<F>"].map((name) => ({ name, count: 2 }));
  const paid = session([], { operation_types: ["Under Siege"], bounty_total: 1000, reward: { paid: true, credits: 5000, merits: 1289, materials: mats, locker: [] } });
  const html = renderOperationsSession(paid);
  check("payout, merits and bounties listed", html.includes(`5000 Cr payout · ${(1289).toLocaleString()} merits · 1000 Cr bounties`));
  check("pill is payout plus bounties", html.includes(">6000 Cr</span>"));
  check("materials shortened, rest in the tooltip", html.includes("2 E · +1 more") && html.includes("2 &lt;F&gt;"));
  check("no line for an empty locker", !html.includes("On-foot materials"));
  const none = session([], { operation_types: ["Under Siege"], reward: { paid: false, credits: 0, merits: 0, materials: [], locker: [] } });
  check("unpaid run says so", renderOperationsSession(none).includes("No payout"));
  const open = { ...none, reward: { paid: null, credits: null, merits: 0, materials: null, locker: null } };
  check("unknown isn't called unpaid", renderOperationsSession(open).includes("not recorded yet") && !renderOperationsSession(open).includes("No payout"));
  const [r] = operationsByType([paid, none, open]);
  check("totals per operation", r.sessions === 3 && r.paid === 1 && r.judged === 2 && r.cr === 6000 && r.merits === 1289 && r.materials === 12 && r.cr_per_h === 6000 / 36 * 60, JSON.stringify(r));
}

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
