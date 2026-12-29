// Loadouts dashboard helpers (static/app.js: loModLabel / loWeaponInfo /
// loSlots / loProfiles / loFilterProfiles / loSpareWeapons / loSuitUse / loKpis).
//
// Run via ./run_tests.sh, or directly:  node tests/test_loadouts_render.js
//
// The tab is meant to read at a glance: in-game mod names instead of
// internal ids, the slots a suit really has, last-worn profile first, and
// the weapons no profile uses kept apart.

const fs = require("fs");
const path = require("path");

const src = fs.readFileSync(path.join(__dirname, "..", "static", "app.js"), "utf8");
const start = src.indexOf("const LO_MOD_LABEL");
const end = src.indexOf("function renderLoadoutsSummary");
if (start < 0 || end < 0) {
  console.error("could not locate the loadouts helpers in static/app.js");
  process.exit(1);
}

const ESC_MAP = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC_MAP[c]);
const tsShort = (s) => (s || "").replace("T", " ").replace("Z", "").slice(0, 16);
const h = new Function("esc", "tsShort", src.slice(start, end) +
  "return { loModLabel, loWeaponInfo, loSuitType, loSlots, loProfiles, loFilterProfiles, loSuitTypes, loSpareWeapons, loSuitUse, loKpis, loClassPill, loWeaponRow, loProfileCard };")(
  esc, tsShort);

let pass = 0, fail = 0;
function eq(name, got, want) {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) pass++; else { fail++; console.log(`  FAIL: ${name}\n    got  ${g}\n    want ${w}`); }
}

eq("known suit mod gets its in-game name", h.loModLabel("suit_quieterfootsteps"), "Quieter footsteps");
eq("known weapon mod gets its in-game name", h.loModLabel("weapon_suppression_unpressurised"), "Audio masking");
eq("unknown camelCase mod is split", h.loModLabel("suit_quieterFootstepsPlus"), "Quieter footsteps plus");
eq("unknown underscore mod is split", h.loModLabel("weapon_extra_thing"), "Extra thing");
eq("empty mod is empty", h.loModLabel(null), "");

eq("plasma sniper", h.loWeaponInfo("wpn_m_sniper_plasma_charged"), { kind: "Sniper rifle", damage: "plasma", damageLabel: "Plasma" });
eq("laser assault rifle is thermal", h.loWeaponInfo("wpn_m_assaultrifle_laser_fauto"), { kind: "Assault rifle", damage: "laser", damageLabel: "Thermal" });
eq("rocket launcher is explosive", h.loWeaponInfo("wpn_m_launcher_rocket_sauto"), { kind: "Rocket launcher", damage: "explosive", damageLabel: "Explosive" });
eq("kinetic SMG", h.loWeaponInfo("wpn_m_submachinegun_kinetic_fauto").kind, "SMG");
eq("unknown weapon has no kind", h.loWeaponInfo("wpn_x_mystery"), { kind: "", damage: "", damageLabel: "" });

const tormentor = { slot: "SecondaryWeapon", suit_module_id: 3, name: "Manticore Tormentor", internal: "wpn_s_pistol_plasma_charged", class: 5, mods: ["weapon_clipsize"] };
const aphelion = { slot: "PrimaryWeapon1", suit_module_id: 1, name: "TK Aphelion", internal: "wpn_m_assaultrifle_laser_fauto", class: 5, mods: [] };
eq("dominator has three slots, empty one kept",
  h.loSlots({ suit_name: "Dominator Suit", modules: [tormentor, aphelion] }).map((s) => [s.label, s.weapon && s.weapon.name]),
  [["Primary", "TK Aphelion"], ["Primary 2", null], ["Secondary", "Manticore Tormentor"]]);
eq("maverick has primary and secondary", h.loSlots({ suit_name: "Maverick Suit", modules: [] }).map((s) => s.slot),
  ["PrimaryWeapon1", "SecondaryWeapon"]);
eq("flight suit only has a sidearm", h.loSlots({ suit_name: "Flight Suit", modules: [tormentor] }).map((s) => s.slot), ["SecondaryWeapon"]);
eq("a slot the suit shouldn't have still shows", h.loSlots({ suit_name: "Flight Suit", modules: [aphelion] }).map((s) => s.slot),
  ["SecondaryWeapon", "PrimaryWeapon1"]);

const state = {
  current_loadout_id: 3,
  loadouts: [
    { loadout_id: 1, loadout_name: "BlackOp Dominator", suit_id: 10, suit_name: "Dominator Suit", suit_class: 5, last_used: "2026-12-06T03:00:46Z", switches: 9, modules: [aphelion, tormentor] },
    { loadout_id: 2, loadout_name: "Flightsuit", suit_id: 11, suit_name: "Flight Suit", suit_class: null, last_used: null, switches: 0, modules: [tormentor] },
    { loadout_id: 3, loadout_name: "Stealth maverick", suit_id: 12, suit_name: "Maverick Suit", suit_class: 5, last_used: "2026-12-14T08:04:38Z", switches: 4, modules: [tormentor] },
  ],
  suits: [{ suit_id: 10, name: "Dominator Suit", class: 5 }, { suit_id: 12, name: "Maverick Suit", class: 5 },
          { suit_id: 11, name: "Flight Suit", class: null }, { suit_id: 13, name: "Artemis Suit", class: 3 }],
  weapons: [{ suit_module_id: 1, class: 5 }, { suit_module_id: 3, class: 5 }, { suit_module_id: 7, name: "Karma C-44", class: 4 }],
};

const profiles = h.loProfiles(state);
eq("last worn first, never-worn last", profiles.map((p) => p.loadout_id), [3, 1, 2]);
eq("current one is flagged", profiles.map((p) => p.current), [true, false, false]);
eq("suit filter", h.loFilterProfiles(profiles, "Dominator").map((p) => p.loadout_id), [1]);
eq("all suits filter keeps everything", h.loFilterProfiles(profiles, "all").length, 3);
eq("suit types for the chips", h.loSuitTypes(profiles), ["Dominator", "Flight", "Maverick"]);
eq("spare weapons are the ones in no profile", h.loSpareWeapons(state).map((w) => w.suit_module_id), [7]);
eq("suits list the profiles that wear them", h.loSuitUse(state).map((s) => s.profiles),
  [["BlackOp Dominator"], ["Stealth maverick"], ["Flightsuit"], []]);

const k = h.loKpis(state);
eq("kpis", [k.current.loadout_name, k.profiles, k.most.loadout_name, k.suits, k.suitsMax, k.weapons, k.weaponsMax, k.spare],
  ["Stealth maverick", 3, "BlackOp Dominator", 4, 2, 3, 2, 1]);
eq("loadout id 0 still counts as current", h.loProfiles({ current_loadout_id: 0, loadouts: [{ loadout_id: 0 }] })[0].current, true);
eq("no switches means no most-worn", h.loKpis({ loadouts: [{ loadout_id: 1, switches: 0 }] }).most, null);

eq("no grade pill for a classless suit", h.loClassPill(null), "");
eq("G5 pill is green", /tag good.*G5/.test(h.loClassPill(5)), true);
const row = h.loWeaponRow("Secondary", tormentor);
eq("weapon row reads plasma pistol and the mod name", /Plasma<\/span> pistol/.test(row) && /Magazine size/.test(row), true);
eq("empty slot says so", /lo-empty.*empty/s.test(h.loWeaponRow("Primary 2", null)), true);
eq("names are escaped", /&lt;b&gt;/.test(h.loProfileCard({ loadout_name: "<b>x</b>", suit_name: "Flight Suit", modules: [] })), true);
eq("current card is highlighted", /cr-sel/.test(h.loProfileCard(profiles[0])) && /Wearing now/.test(h.loProfileCard(profiles[0])), true);

console.log(`loadouts render: ${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
