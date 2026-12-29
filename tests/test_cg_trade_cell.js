// Community Goals "Turned in" cell (static/app.js: cgTradeCell + voucher/mission cells).
//
// Run via ./run_tests.sh, or directly:  node tests/test_cg_trade_cell.js
//
// The cell reports two things with very different confidence: tonnage and
// revenue are exact, profit is FIFO-matched and therefore only knowable for
// cargo the log also saw you buy. The whole point of these assertions is that
// a partial or absent profit never renders as though it were the full picture
// — that's the failure that would quietly understate a CG run.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("function cgTradeCell");
const end = src.indexOf("function renderCommunityGoalsSection");
if (start < 0 || end < 0) {
  console.error("could not locate cgTradeCell in static/app.js");
  process.exit(1);
}

const harness = `${require("./app_escape")}
  const stripEsc = (s) => String(s || "").replace(/"/g, "&quot;");
  function abbrevNum(n) {
    if (n == null) return "—";
    const a = Math.abs(n);
    if (a >= 1e12) return (n / 1e12).toFixed(2) + " T";
    if (a >= 1e9) return (n / 1e9).toFixed(2) + " B";
    if (a >= 1e6) return (n / 1e6).toFixed(1) + " M";
    return n.toLocaleString();
  }
  ${src.slice(start, end)}
  return { cgTradeCell, cgContributionCell };
`;
const { cgTradeCell, cgContributionCell } = new Function(harness)();

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

// A fully-bought run: every tonne has a purchase behind it, so profit is real.
const bought = cgTradeCell({
  cgid: 726, name: "Randgnid Calls for Assistance",
  trade_match: {
    name: "Randgnid Calls for Assistance", delivery_count: 4, units: 5120,
    revenue: 80640000, commodities: ["Curated Commodity Package"],
    profit: 78863360, profit_units: 5120, profit_complete: true,
    first_delivery: "2026-08-01T05:07:00Z", last_delivery: "2026-08-01T05:40:00Z",
  },
});
check("nothing renders undefined or NaN", !/undefined|NaN/.test(bought));
check("tonnage shown", bought.includes("5,120 t"));
check("revenue shown", bought.includes("80.6 M"));
check("delivery count pluralised", bought.includes("4 deliveries"));
check("commodity named", bought.includes("Curated Commodity Package"));
check("complete profit is stated plainly", bought.includes("78.9 M Cr profit"));
check("complete profit carries no coverage caveat", !bought.includes(" of 5,120 t"));
check("cell is clickable through to Trading", bought.includes('data-cgid="726"'));

// A mined run: revenue is exact, profit is unknowable. Must not read as 0 Cr.
const mined = cgTradeCell({
  cgid: 9, name: "Ore CG",
  trade_match: {
    name: "Ore CG", delivery_count: 1, units: 340, revenue: 68000000,
    commodities: ["Platinum"], profit: 0, profit_units: 0, profit_complete: false,
  },
});
check("mined cargo keeps its exact tonnage", mined.includes("340 t"));
check("mined cargo keeps its exact revenue", mined.includes("68.0 M"));
check("mined cargo says profit is unknown, not zero", mined.includes("profit unknown"),
      "'0 Cr profit' would read as a break-even run rather than an unpriced one");
check("mined cargo does not print a 0 Cr profit", !mined.includes("0 Cr profit"));

// A partly-bought run: the number is real but covers only part of the tonnage.
const partial = cgTradeCell({
  cgid: 10, name: "Mixed CG",
  trade_match: {
    name: "Mixed CG", delivery_count: 2, units: 1280, revenue: 20160000,
    commodities: ["Gold", "Painite"], profit: 7701500, profit_units: 500,
    profit_complete: false,
  },
});
check("partial profit states its coverage", partial.includes("on 500 of 1,280 t"),
      "a bare profit here would understate the run");
check("partial profit still shows the number", partial.includes("7.7 M Cr profit"));
check("multiple commodities joined", partial.includes("Gold, Painite"));
check("singular delivery wording", cgTradeCell({
  cgid: 1, trade_match: { delivery_count: 1, units: 10, revenue: 100, commodities: [],
                          profit: 0, profit_units: 0, profit_complete: false },
}).includes("1 delivery"));

// Agreement with the journal's own PlayerContribution. Confirmed one way only:
// a mismatch normally means the CG counts something other than tonnes, so it
// must not render as a discrepancy.
const confirmed = cgTradeCell({
  cgid: 1, name: "Lhou Mans Starport Repairs", player_contribution: 19952,
  trade_match: { delivery_count: 16, units: 19952, revenue: 733086360,
                 commodities: ["Power Generators", "titanium"], profit: 666628742,
                 profit_units: 19952, profit_complete: true },
});
check("exact agreement with the journal tally is confirmed",
      confirmed.includes("matches journal tally"));
const differentUnit = cgTradeCell({
  cgid: 2, name: "A combat-scored CG", player_contribution: 4200000,
  trade_match: { delivery_count: 1, units: 10, revenue: 1000, commodities: [],
                 profit: 0, profit_units: 0, profit_complete: false },
});
check("a contribution in another unit raises no discrepancy",
      !differentUnit.includes("matches journal tally") && !/mismatch|discrepan/i.test(differentUnit),
      "PlayerContribution has no stated unit — disagreement is not evidence of an error");
check("no contribution recorded raises nothing", !cgTradeCell({
  cgid: 3, trade_match: { delivery_count: 1, units: 10, revenue: 100, commodities: [],
                          profit: 0, profit_units: 0, profit_complete: false },
}).includes("matches journal tally"));

// No match at all — the common case for a CG you fought or explored for.
const none = cgTradeCell({ cgid: 5, name: "Combat CG", trade_match: null });
check("no trade match renders a dash", none.includes("—"));
check("no trade match invents no numbers", !/\d+ t/.test(none));
check("no trade match is not clickable", !none.includes("data-cgid"));

// A CG with no cgid can't be filtered in Trading, so it must not pretend to be
// clickable — the same guard the goal-name cell already applies.
const noId = cgTradeCell({
  name: "Unidentified", trade_match: { delivery_count: 1, units: 10, revenue: 100,
    commodities: [], profit: 0, profit_units: 0, profit_complete: false },
});
check("missing cgid renders no click target", !noId.includes("data-cgid"));
check("missing cgid still shows the numbers", noId.includes("10 t"));

// Combat CG: bonds counted, a bounty at the same counter not. Real Redonesses
// numbers — the bond total is exactly the journal's PlayerContribution.
const combat = cgContributionCell({
  cgid: 860, name: "Defeat Criminal Pilots in Redonesses", player_contribution: 53368621,
  voucher_match: { by_type: {
    combatbond: { count: 11, amount: 53368621 },
    bounty: { count: 1, amount: 3339874 },
  } },
});
check("combat: nothing renders undefined or NaN", !/undefined|NaN/.test(combat));
check("combat: bonds named and counted", combat.includes("11 combat bonds"));
check("combat: bond total confirmed", combat.includes("matches journal tally"));
check("combat: uncounted bounty flagged", /1 bounty voucher[^<]*not counted/.test(combat));
// The empty-trade placeholder is a bare dash cell; tooltips may use em dashes.
check("combat: no trade dash alongside", !combat.includes(">—</span>"));

// Evacuation CG: credited (not paid) is what the tally checks.
const evac = cgContributionCell({
  cgid: 847, player_contribution: 905580252,
  mission_match: { mission_count: 27, credited: 905580252, offered: 905100252,
                   paid: 875334048, passengers: 3195, categories: ["passenger"] },
});
check("missions: count and passengers shown", evac.includes("27 missions") && evac.includes("3,195 passengers"));
check("missions: credited total confirmed", evac.includes("matches journal tally"));
check("missions: lower payout shown separately", evac.includes("875.3 M Cr paid"));

const nothing = cgContributionCell({ cgid: 1, trade_match: null, voucher_match: null, mission_match: null });
check("no match of any kind renders a dash", nothing.includes("—"));

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
