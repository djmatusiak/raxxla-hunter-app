// Trading tab's ore ledger renderer (static/app.js: renderTradingOres).
//
// Run via ./run_tests.sh, or directly:  node tests/test_ore_ledger_render.js
//
// The Python side is covered by test_trading_scoring.py; this is the other
// half — that the render actually consumes the shape the API emits. It exists
// because the ledger's headline numbers are money, and a renderer that reads a
// key the API doesn't send produces a confident "undefined Cr" rather than an
// error. Every assertion here is against the real response shape.

const fs = require("fs");
const path = require("path");

const APP = path.join(__dirname, "..", "static", "app.js");
const src = fs.readFileSync(APP, "utf8");

const start = src.indexOf("// --- trading: high-value ore ledger");
const end = src.indexOf("async function loadTradingRoutes");
if (start < 0 || end < 0) {
  console.error("could not locate the ore ledger renderer in static/app.js");
  process.exit(1);
}

// Minimal DOM: each $("#id") hands back a stub that records what was written.
const written = {};
function stubEl(id) {
  return {
    get innerHTML() { return written[id] || ""; },
    set innerHTML(v) { written[id] = v; },
    set textContent(v) { written[id] = v; },
    get textContent() { return written[id] || ""; },
  };
}
const harness = `${require("./app_escape")}
  const written = arguments[0];
  const stubEl = arguments[1];
  const $ = (sel) => stubEl(sel.replace("#", ""));
  const $$ = () => [];
  const wireSystemClicks = () => {};
  const stripEsc = (s) => String(s || "").replace(/"/g, "&quot;");
  function abbrevNum(n) {
    if (n == null) return "—";
    const a = Math.abs(n);
    if (a >= 1e12) return (n / 1e12).toFixed(2) + " T";
    if (a >= 1e9) return (n / 1e9).toFixed(2) + " B";
    if (a >= 1e6) return (n / 1e6).toFixed(1) + " M";
    return n.toLocaleString();
  }
  const tradingState = { oresExpanded: new Set() };
  ${src.slice(start, end)}
  return { renderTradingOres, oreBalanceCell, tradingState };
`;
const { renderTradingOres, oreBalanceCell, tradingState } =
  new Function(harness)(written, stubEl);

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

// The exact shape /api/trading/ores returns, with the author's real tritium/platinum
// numbers — a bought-but-never-sold fuel and a mined-and-sold ore, the two
// imbalance cases the ledger exists to show.
const RESPONSE = {
  include_all: false,
  category_order: ["Fuel", "Precious metals", "Core minerals", "Industrial ores"],
  totals: {
    commodities: 2, bought_units: 19727, bought_cost: 424592336,
    sold_units: 1281, sold_revenue: 76121724, net_cr: -348470612,
    buy_trades: 16, sell_trades: 3,
  },
  rows: [
    {
      commodity: "Tritium", category: "Fuel", high_value: true,
      bought_units: 19727, bought_cost: 424592336, avg_buy_price: 21523.1,
      sold_units: 1247, sold_revenue: 69944230, avg_sell_price: 56089.999,
      buy_trades: 16, sell_trades: 1, net_cr: -354648106,
      unsold_units: 18480, unbought_units: 0, turnover: 494536566,
      first_traded: "2026-04-29T02:02:44Z", last_traded: "2026-08-01T03:46:15Z",
      buy_venues: [{ system: "Athaiwyg GY-Z d13-8", station: "G7G-H8H", units: 12080,
                     total: 30985200, trades: 10, best_price: 2565, worst_price: 2565 }],
      sell_venues: [],
    },
    {
      commodity: "Platinum", category: "Precious metals", high_value: true,
      bought_units: 0, bought_cost: 0, avg_buy_price: null,
      sold_units: 34, sold_revenue: 6177494, avg_sell_price: 181691.0,
      buy_trades: 0, sell_trades: 1, net_cr: 6177494,
      unsold_units: 0, unbought_units: 34, turnover: 6177494,
      first_traded: "2026-05-01T00:00:00Z", last_traded: "2026-05-01T00:00:00Z",
      buy_venues: [],
      sell_venues: [{ system: "Sol", station: "Abraham Lincoln", units: 34,
                      total: 6177494, trades: 1, best_price: 181691, worst_price: 181691 }],
    },
  ],
};

renderTradingOres(RESPONSE);
const list = written["trading-ores-list"];
const summary = written["trading-ores-summary"];

check("nothing renders as undefined or NaN", !/undefined|NaN/.test(list + summary),
      "a key the API doesn't send was read");
check("both commodities present", list.includes("Tritium") && list.includes("Platinum"));
check("category headings rendered", list.includes("Fuel") && list.includes("Precious metals"));
check("empty categories omitted", !list.includes("Core minerals"),
      "a heading with no rows under it is noise");
check("summary shows tonnes bought", summary.includes("19,727"));
check("summary shows net as a negative", summary.includes("-348.5 M"));
check("negative net gets the loss class", list.includes("ore-neg"));
check("positive net gets the gain class", list.includes("ore-pos"));
check("avg buy price rounded, not raw float", list.includes("21,523") && !list.includes("21523.1"));
check("missing avg buy price renders as a dash, not 'null'",
      !list.includes("null"), "Platinum has no purchases at all");

// The balance cell is the ledger's whole point: never call unbought revenue
// profit, never call unsold fuel a loss.
check("mined ore reads as unbought", oreBalanceCell(RESPONSE.rows[1]).includes("34 t unbought"));
check("unburnt fuel reads as not resold", oreBalanceCell(RESPONSE.rows[0]).includes("18,480 t not resold"));
check("balanced commodity says so",
      oreBalanceCell({ unsold_units: 0, unbought_units: 0 }).includes("balanced"));

// Venue detail only when the row is expanded.
check("venues hidden while collapsed", !list.includes("G7G-H8H"));
tradingState.oresExpanded.add("Tritium");
renderTradingOres(RESPONSE);
const expanded = written["trading-ores-list"];
check("expanded row shows its buy venue", expanded.includes("G7G-H8H"));
check("expanded row shows the venue system", expanded.includes("Athaiwyg GY-Z d13-8"));
check("expanded row has no undefined", !/undefined|NaN/.test(expanded));
tradingState.oresExpanded.clear();

// Empty and all-commodities states.
renderTradingOres({ rows: [], totals: {}, category_order: [], include_all: false });
check("empty high-value ledger points at the show-everything toggle",
      written["trading-ores-list"].includes("tick the box"));
renderTradingOres({ rows: [], totals: {}, category_order: [], include_all: true });
check("empty all-commodities ledger says no trades at all",
      written["trading-ores-list"].includes("No market trades"));

renderTradingOres({
  include_all: true, category_order: ["Fuel"], totals: { commodities: 1 },
  rows: [{ commodity: "Power Generators", category: "Other", high_value: false,
           bought_units: 7482, bought_cost: 10000, avg_buy_price: 1.3,
           sold_units: 7482, sold_revenue: 20000, avg_sell_price: 2.7,
           buy_trades: 1, sell_trades: 1, net_cr: 10000, unsold_units: 0,
           unbought_units: 0, turnover: 30000, buy_venues: [], sell_venues: [] }],
});
check("uncatalogued commodity groups under Other",
      written["trading-ores-list"].includes("Other") && written["trading-ores-list"].includes("Power Generators"));
check("all-commodities count says 'commodities', not 'ores'",
      written["trading-ores-count"].includes("commodities"));

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
