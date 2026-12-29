// System Info's grouped signals panel (static/app.js: systemSignalGroups,
// sysSignalsHtml).
//
// Run via ./run_tests.sh, or directly:  node tests/test_system_signals_render.js

const fs = require("fs");
const path = require("path");
const escSrc = require("./app_escape.js");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("const LANDMARK_ICONS");
const end = src.indexOf("// Colour a body dot in the orrery by type.");
if (start < 0 || end < 0) { console.error("could not locate the signals panel in static/app.js"); process.exit(1); }

let onClick = null;
const { groups, html } = new Function("document", `${escSrc}
  const POI_LABEL = { scenic: "Scenic" };
  const tsShort = (s) => s;
  ${src.slice(start, end)}
  return { groups: systemSignalGroups, html: sysSignalsHtml };`)({ addEventListener: (_, fn) => { onClick = fn; } });

let pass = 0, fail = 0;
function check(name, cond) { if (cond) { pass++; } else { fail++; console.log("  FAIL: " + name); } }

const s = (category, label, signal_name, last_seen, more = {}) =>
  ({ category, label, signal_name, last_seen, timestamp: "2026-12-01T00:00:00Z", times_seen: 1, ...more });
const site = (body, lat, last_seen) =>
  ({ body, lat, lon: 2, kind: "site", label: "Impact Site [Threat 1]", last_seen });

const rec = {
  name: "Home",
  signals: [
    s("station", "Station", "Morgan Arsenal", "2026-12-17T00:00:00Z"),
    s("installation", "Installation", "Park <b>Town", "2026-12-05T00:00:00Z"),
    s("construction", "Construction Site", "Planetary Construction Site: Avery's Forge", "2026-12-05T00:00:00Z"),
    s("combat", "Conflict Zone", "Conflict Zone [High Intensity]", "2026-12-25T00:00:00Z"),
    s("carrier", "Fleet Carrier", "J9J-K1K", "2026-12-26T00:00:00Z"),
    s("carrier", "Fleet Carrier", "slow express J9J-K1K", "2026-12-05T00:00:00Z"),
    s("carrier", "Fleet Carrier", "MOONMOTH L2L-M3M", "2026-12-02T00:00:00Z", { carrier_of: "Who", carrier_tracked: true }),
    s("nav_beacon", "Nav Beacon", "Nav Beacon", "2026-12-05T00:00:00Z"),
    s("non_human", "Non-human", "Thargoid thing", "2026-12-05T00:00:00Z"),
  ],
  surface_pois: [site("Home A 6", 1, "2026-12-05T00:00:00Z"), site("Home A 6", 40, "2026-12-09T00:00:00Z"),
    site("Home B 1", 3, "2026-12-05T00:00:00Z")],
};
const g = groups(rec);

check("stations and installations share a group", g.stations.length === 2);
check("construction prefix is dropped", g.construction[0].name === "Avery's Forge" && g.construction[0].meta === "Planetary");
check("one carrier under two names is one entry, fuller name and latest date",
  g.carriers.length === 2 && g.carriers[1].name === "slow express J9J-K1K"
  && g.carriers[1].last === "2026-12-26T00:00:00Z" && g.carriers[1].n === 2);
check("tracked carrier leads even when seen longer ago", g.carriers[0].meta === "★ Who's carrier");
check("surface sites group by body", g.surface.length === 2 && g.surface[0].name === "A 6: Impact Site · Threat 1"
  && g.surface[0].n === 2 && g.surface[0].sub.length === 2 && g.surface[0].last === "2026-12-09T00:00:00Z");
check("nav beacon is a landmark", g.landmarks.length === 1);

const rest = html(rec, "rest"), pinned = html(rec, "pinned"), all = html(rec);
check("anomalies render only in the pinned panel", pinned.includes("Thargoid thing") && !rest.includes("Thargoid thing"));
check("the popup gets everything", all.includes("Thargoid thing") && all.includes("Morgan Arsenal"));
check("names are escaped", rest.includes("Park &lt;b&gt;Town") && !rest.includes("<b>Town"));
check("last-seen date is shown", rest.includes("last seen 2026-12-25"));
check("nothing recorded renders nothing", html({ name: "Empty" }) === "");
check("raw &NBSP; from an old parse is still cleaned",
  groups({ name: "H", surface_pois: [{ body: "H 1", kind: "site", label: "Impact Site [Threat&NBSP;1]" }] })
    .surface[0].name === "1: Impact Site · Threat 1");

const isOpen = (h, key) => new RegExp(`data-sig-key="${key}" open`).test(h);
const cs = groups({ name: "H", signals: [
  s("carrier", "Fleet Carrier", "[T3ST] Saucepan E5E-F6F", "2026-12-26T00:00:00Z", { carrier_of: "Red", my_squadron: true }),
  s("carrier", "Fleet Carrier", "[T3ST] NORTH STAR C3C-D4D", "2026-12-26T00:00:00Z", { my_carrier: true, my_squadron: true })] }).carriers;
check("your own carrier leads and says so", cs[0].meta === "Your carrier" && cs[0].cls === "sig-mine");
check("a linked commander is named without tracking them", cs[1].meta === "Red's carrier");
check("carriers open when one is tracked", isOpen(rest, "carriers"));
check("carriers start closed otherwise", !isOpen(html({ name: "H", signals: [rec.signals[4]] }), "carriers"));
onClick({ target: { closest: () => ({ parentElement: { dataset: { sigKey: "stations" }, open: true } }) } });
check("a group you closed stays closed on re-render", isOpen(rest, "stations") && !isOpen(html(rec, "rest"), "stations"));

console.log(`${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
