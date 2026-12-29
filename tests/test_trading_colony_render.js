// Trading › Colony prices (static/app.js: colonyGoodsView / colonyGoodRows).
//
// Run via ./run_tests.sh, or directly:  node tests/test_trading_colony_render.js
//
// The list folds each good to its best offer; these checks pin the sort,
// filters, the Rhino tag, and that a folded good shows one row, not all.

const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("// Rhino update (4.4.1.0) goods");
const end = src.indexOf("function colonyViewOpts()", start);
if (start < 0 || end < 0) {
  console.error("could not locate the colony-prices helpers in static/app.js");
  process.exit(1);
}

const H = new Function(`${require("./app_escape")}
  const stripEsc = (s) => esc(s);
  const COL_FRESH_TAG = { fresh: "good", aging: "warn", stale: "high", unknown: "" };
  ${src.slice(start, end)}
  return { colonyGoodsView, colonyGoodRows };`)();

let pass = 0, fail = 0;
function check(name, cond, detail) {
  if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name + (detail ? "\n         " + detail : "")); }
}

const st = (station, system, price, extra = {}) => ({ station, system, price, pad: "L", demand: 100,
  freshness: "fresh", age_days: 1, x: 1, ...extra });
const GOODS = [
  { key: "monazite", name: "Monazite", stations: [st("Axon Relay", "HIP 17468", 420437, { x: 1.8, freshness: "stale", age_days: 30 }),
                                                 st("Hunt Prospect", "Synuefai HR-T d4-7", 385558, { x: 1.7, demand: 18567 })] },
  { key: "iridium", name: "Iridium", stations: [st("Morgan Arsenal", "HIP 14480", 90000, { pad: "M", x: 2.5, hot: true })] },
  { key: "platinum", name: "Platinum", stations: [st("Nightingale", "HIP 17468", 250000, { demand: 50 })] },
];

{
  const v = H.colonyGoodsView(GOODS, { sort: "price" });
  check("price sort: best first", v.map((g) => g.key).join() === "monazite,platinum,iridium");
  check("best offer is the top station", v[0].top.station === "Axon Relay" && v[0].best === 420437);
  check("rhino goods tagged", v.find((g) => g.key === "iridium").rhino && !v[0].rhino);
}
{
  check("name sort", H.colonyGoodsView(GOODS, { sort: "name" }).map((g) => g.key).join() === "iridium,monazite,platinum");
  check("vs-usual sort", H.colonyGoodsView(GOODS, { sort: "x" })[0].key === "iridium");
  check("demand sort", H.colonyGoodsView(GOODS, { sort: "demand" })[0].key === "monazite");
}
{
  const large = H.colonyGoodsView(GOODS, { large: true });
  check("large pads drop medium-only goods", !large.some((g) => g.key === "iridium"));
  const fresh = H.colonyGoodsView(GOODS, { fresh: true });
  check("hide stale moves best offer to the next station", fresh[0].top.station === "Hunt Prospect");
  check("filter by good", H.colonyGoodsView(GOODS, { q: "irid" }).length === 1);
  check("filter by system", H.colonyGoodsView(GOODS, { q: "synuefai" }).map((g) => g.key).join() === "monazite");
}
{
  const [mon] = H.colonyGoodsView(GOODS, { sort: "price" });
  const folded = H.colonyGoodRows(mon, false);
  const open = H.colonyGoodRows(mon, true);
  check("folded good is one row", (folded.match(/<tr/g) || []).length === 1);
  check("folded row names best station and count", folded.includes("best at Axon Relay · 2 stations"));
  check("open good lists every station", (open.match(/<tr class="col-st/g) || []).length === 2);
  check("nothing renders undefined or NaN", !/undefined|NaN/.test(open));
  const ir = H.colonyGoodsView(GOODS, { q: "irid" })[0];
  check("rhino tag rendered", H.colonyGoodRows(ir, false).includes(">Rhino<"));
}

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
