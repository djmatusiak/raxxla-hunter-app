// Conflict zone receipt (static/app.js: czFilter/czTotals/czReceiptText/renderCzZone).
//
// Run via ./run_tests.sh, or directly:  node tests/test_conflict_zones_render.js
//
// The receipt is what a squad gets paid against, so the numbers in it must
// only count zones actually fought (kills > 0), and a cash-in only shows when
// it's to a side you fought for, no earlier than the first zone.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("const czState");
const end = src.indexOf("function czCurrentFilter");
if (start < 0 || end < 0) {
  console.error("could not locate the conflict zone helpers in static/app.js");
  process.exit(1);
}

const harness = `${require("./app_escape")}
  const tsShort = (s) => !s ? "" : s.replace("T", " ").replace("Z", "").slice(0, 16);
  ${src.slice(start, end)}
  return { czFilter, czTotals, czReceiptText, renderCzZone, czRedemptions };
`;
const { czFilter, czTotals, czReceiptText, renderCzZone, czRedemptions } = new Function(harness)();

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

const SIDE = "Tsetiaci Pirates", ENEMY = "The Ken'Tarii Mandate";
const zones = [
  { start: "2026-09-24T13:48:36Z", end: "2026-09-24T14:12:56Z", system: "Tsetiaci", intensity: "High",
    kills: 21, bond_total: 971963, side: SIDE, enemy: ENEMY, died: false, bonds: [] },
  { start: "2026-09-18T09:01:23Z", end: "2026-09-18T09:21:23Z", system: "Tsetiaci", intensity: "Medium",
    kills: 13, bond_total: 503273, side: SIDE, enemy: ENEMY, died: false, bonds: [] },
  { start: "2026-09-20T10:00:00Z", end: "2026-09-20T10:01:00Z", system: "Tsetiaci", intensity: "Low",
    kills: 0, bond_total: 0, side: null, enemy: null, died: false, bonds: [] },
  { start: "2026-09-19T10:00:00Z", end: "2026-09-19T10:30:00Z", system: "Elsewhere", intensity: "High",
    kills: 5, bond_total: 100, side: "Other", enemy: "Them", died: true, bonds: [] },
];
const redemptions = [
  { timestamp: "2026-09-24T14:18:53Z", amount: 3532508, factions: [{ faction: SIDE, amount: 3532508 }] },
  { timestamp: "2026-09-10T10:00:00Z", amount: 999, factions: [{ faction: SIDE, amount: 999 }] },
  { timestamp: "2026-09-24T14:20:00Z", amount: 7, factions: [{ faction: "Unrelated", amount: 7 }] },
];

{
  const f = czFilter(zones, { system: "Tsetiaci" });
  check("system filter", f.length === 3 && f.every((z) => z.system === "Tsetiaci"));
  const d = czFilter(zones, { from: "2026-09-19", to: "2026-09-20" });
  check("date filter is inclusive on both ends", d.length === 2, JSON.stringify(d.map((z) => z.start)));
}

{
  const t = czTotals(czFilter(zones, { system: "Tsetiaci" }));
  check("zero-kill zone left out of the count", t.zones === 2);
  check("kills summed", t.kills === 34);
  check("bonds summed", t.bonds === 971963 + 503273);
  check("by intensity", t.byIntensity.High === 1 && t.byIntensity.Medium === 1 && !t.byIntensity.Low);
  check("minutes summed from fought zones only", Math.round(t.minutes) === 44, String(t.minutes));
}

{
  const tset = czFilter(zones, { system: "Tsetiaci" }).filter((z) => z.kills > 0);
  const cashed = czRedemptions(redemptions, [SIDE], {}, tset);
  check("cash-in before the first zone dropped", !cashed.some((r) => r.amount === 999));
  check("cash-in to an unrelated faction dropped", !cashed.some((r) => r.amount === 7));
  check("matching cash-in kept", cashed.some((r) => r.amount === 3532508));
}

{
  const text = czReceiptText(czFilter(zones, { system: "Tsetiaci" }), redemptions, { system: "Tsetiaci" }, "Quillfeather");
  check("fenced for Discord", text.startsWith("```\n") && text.endsWith("\n```"));
  check("names the commander", text.includes("CMDR Quillfeather"));
  check("headline totals", text.includes("2 zones (1 High, 1 Medium) · 34 kills · 1,475,236 Cr in bonds · 44m in zones"), text);
  check("date range oldest to newest", text.includes("2026-09-18 to 2026-09-24 (UTC)"));
  check("zones listed oldest first", text.indexOf("2026-09-18 09:01") < text.indexOf("2026-09-24 13:48"));
  check("zone line carries side, enemy, kills, bonds",
    text.includes(`for ${SIDE} vs ${ENEMY} · 21 kills · 971,963 Cr`));
  check("zero-kill zone not on the receipt", !text.includes("2026-09-20"));
  check("cash-in listed", text.includes("Bonds cashed in: 3,532,508 Cr (Tsetiaci Pirates, 2026-09-24 14:18)"));
}

{
  const foot = { ...zones[0], intensity: null, ground: true, settlement: "Ledesma <b>" };
  const html = renderCzZone(foot, 0, false);
  check("on-foot row says so, with its settlement", html.includes(">On foot</span>") && html.includes("Ledesma &lt;b&gt;") && !html.includes("null"));
  const paid = { ...foot, turned_in: 5972021, bond_total: 1595108 };
  check("turned-in amount shown beside the logged bonds", renderCzZone(paid, 0, false).includes("5,972,021 Cr turned in") && renderCzZone(paid, 0, false).includes("1,595,108 Cr logged as kill bonds"));
  check("turned-in amount on the receipt", czReceiptText([paid], [], {}, "").includes("1,595,108 Cr in kill bonds, 5,972,021 Cr turned in"));
  const medium = { ...foot, intensity: "Medium" }, disputed = { ...medium, counter_intensity: "High" };
  check("on-foot intensity shown", renderCzZone(medium, 0, false).includes(">Medium intensity</span>"));
  check("counter disagreement shown", renderCzZone(disputed, 0, false).includes(">Medium intensity (game counter says High)</span>"));
  check("on-foot intensity on the receipt", czReceiptText([disputed], [], {}, "").includes("(Medium intensity (game counter says High))"));
  const text = czReceiptText([foot, zones[1]], [], {}, "");
  check("on-foot zone counted and named on the receipt", text.includes("2 zones (1 Medium, 1 On foot)") && text.includes("On foot  Tsetiaci, Ledesma <b>"), text);
}

{
  const html = renderCzZone(zones[0], 0, false);
  check("row shows intensity", html.includes("High intensity"));
  check("row shows side", html.includes(`for ${SIDE}`));
  check("row has a per-zone copy button", html.includes(`class="btn-link cz-copy-one" data-cz-idx="0"`));
  const died = renderCzZone(zones[3], 3, false);
  check("death flagged", died.includes(`<span class="tag warn">died</span>`));
  const open = renderCzZone({ ...zones[0], bonds: [{ timestamp: "2026-09-24T13:50:07Z", reward: 47025, victim_faction: ENEMY }] }, 0, true);
  check("expanded row lists each kill", open.includes("47,025 Cr"));
}

{
  // Faction and system names arrive from the journal and EDDN — not ours to
  // trust. Rendered into innerHTML they must come out as text, never markup.
  const evil = `<img src=x onerror="alert(1)">`;
  const html = renderCzZone({ ...zones[0], enemy: evil, side: "Tom & Jerry's", system: evil }, 0, true);
  check("hostile name is escaped", !html.includes("<img") && html.includes("&lt;img src=x onerror=&quot;alert(1)&quot;&gt;"));
  check("ampersand / apostrophe escaped once", html.includes("Tom &amp; Jerry&#39;s") && !html.includes("&amp;amp;"));
  const text = czReceiptText([{ ...zones[0], enemy: "Tom & Jerry's" }], [], {}, "Quillfeather");
  check("plain-text receipt is not HTML-escaped", text.includes("vs Tom & Jerry's"));
}

console.log(`conflict zones render: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
