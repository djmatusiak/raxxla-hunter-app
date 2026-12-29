#!/usr/bin/env python3
"""
Build data/colonisation_facilities.json — the System Colonisation facility
catalogue (colonisation_data.py).

Facility tiers, points, economies and score effects are hand-entered below
from Frontier's notes, cross-checked against RavenColonial and BGS-Tally.
Bills of materials come from RavenColonial's colonization-costs2.json, which
is downloaded at build time (dev only — the app itself never calls RC) unless
a local copy is passed. Re-run after a game update changes costs.

Usage:
    python scripts/build_colonisation_facilities.py [path/to/colonization-costs2.json]
"""
import json
import sys
from pathlib import Path

E = lambda pop=0, mpop=0, sec=0, tech=0, wealth=0, sol=0, dev=0: dict(
    pop=pop, mpop=mpop, sec=sec, tech=tech, wealth=wealth, sol=sol, dev=dev)

T1 = dict(needs=dict(t2=0, t3=0), gives=dict(t2=1, t3=0))
def T2(give3=1, cost=1): return dict(needs=dict(t2=cost, t3=0), gives=dict(t2=0, t3=give3))
T3 = dict(needs=dict(t2=0, t3=6), gives=dict(t2=0, t3=0))

TON = {  # tonnes: (as primary, as a later build); None = cannot be primary
    "outpost": (21835, 18473), "t2orb": (70533, 53723), "t3orb": (242742, 211132),
    "dodec": (269640, 236304), "pout": (None, 36829), "lpp": (None, 216030),
    "inst1": (None, 6721), "inst2": (None, 10080), "hub": (None, 9650),
    "setS": (None, 2840), "setM": (None, 5600), "setL": (None, 8538),
}

rows = []
def add(id, name, category, location, tier, tiers, economy, effects, tonclass,
        pad=None, layouts=(), prereq=None, port=False, notes=None):
    prim, later = TON[tonclass]
    rows.append(dict(id=id, name=name, layouts=list(layouts), category=category,
                     location=location, tier=tier, pad=pad, port=port,
                     primary_ok=prim is not None, **tiers, economy=economy,
                     effects=effects, prereq=prereq,
                     tonnage=dict(primary=prim, later=later, tonclass=tonclass),
                     **({"notes": notes} if notes else {})))

# --- Orbital ports
add("outpost_civilian", "Civilian Outpost", "port", "orbital", 1, T1, "colony", E(1,1,-1,0,1,2,1), "outpost", "M", ["Vesta"], port=True)
add("outpost_commercial", "Commercial Outpost", "port", "orbital", 1, T1, "colony", E(1,1,-1,0,3,5,0), "outpost", "M", ["Plutus"], port=True)
add("outpost_industrial", "Industrial Outpost", "port", "orbital", 1, T1, "Industrial", E(1,1,0,3,0,0,3), "outpost", "M", ["Vulcan"], port=True)
add("outpost_military", "Military Outpost", "port", "orbital", 1, T1, "Military", E(1,1,2,0,0,0,0), "outpost", "M", ["Nemesis"], port=True)
add("outpost_scientific", "Scientific Outpost", "port", "orbital", 1, T1, "High Tech", E(1,1,0,3,0,0,0), "outpost", "M", ["Prometheus"], port=True)
add("outpost_pirate", "Pirate Outpost", "port", "orbital", 1, T1, "Contraband", E(1,1,-2,0,3,0,0), "outpost", "M", ["Dysnomia"], port=True)
add("coriolis", "Coriolis Starport", "port", "orbital", 2, T2(1, 3), "colony", E(1,1,-2,2,3,3,3), "t2orb", "L", ["No truss", "Dual truss", "Quad truss"], port=True)
add("asteroid", "Asteroid Base", "port", "orbital", 2, T2(1, 3), "Extraction", E(1,1,-1,3,5,-4,7), "t2orb", "L", ["Asteroid"], port=True,
    notes="Needs an asteroid belt or ring slot")
add("orbis", "Orbis Starport", "port", "orbital", 3, T3, "colony", E(5,1,-3,7,8,5,9), "t3orb", "L", ["Apollo", "Artemis"], port=True)
add("ocellus", "Ocellus Starport", "port", "orbital", 3, T3, "colony", E(5,1,-3,7,8,5,9), "t3orb", "L", ["Ocellus"], port=True)
add("dodec", "Dodec Starport", "port", "orbital", 3, T3, "colony", E(8,4,-4,8,9,7,10), "dodec", "L", ["No truss", "Quint truss", "Dec truss"], port=True,
    notes="Human Tech Broker")

# --- Orbital installations
add("inst_satellite", "Satellite", "installation", "orbital", 1, T1, None, E(wealth=1, sol=2, dev=1), "inst1")
add("inst_comms", "Communication Station", "installation", "orbital", 1, T1, None, E(sec=1, tech=3), "inst1")
add("inst_spacefarm", "Space Farm", "installation", "orbital", 1, T1, "Agriculture", E(sol=5, dev=1), "inst1")
add("inst_pirate", "Pirate Base", "installation", "orbital", 1, T1, "Contraband", E(sec=-4, wealth=4), "inst1")
add("inst_mining", "Mining Outpost", "installation", "orbital", 1, T1, "Extraction", E(wealth=4, sol=-2), "inst1")
add("inst_relay", "Relay Station", "installation", "orbital", 1, T1, "High Tech", E(sec=1, dev=1), "inst1")
add("inst_military", "Military Installation", "installation", "orbital", 2, T2(), "Military", E(sec=7), "inst2", prereq="set_military")
add("inst_security", "Security Station", "installation", "orbital", 2, T2(), "Military", E(sec=9, sol=3, dev=3), "inst2", prereq="inst_relay")
add("inst_government", "Government Installation", "installation", "orbital", 2, T2(), None, E(sec=2, sol=7, dev=3), "inst2")
add("inst_medical", "Medical Installation", "installation", "orbital", 2, T2(), "High Tech", E(tech=3, sol=5), "inst2")
add("inst_research", "Research Station", "installation", "orbital", 2, T2(), "High Tech", E(tech=8, dev=3), "inst2", prereq="set_bio")
add("inst_tourist", "Tourist Installation", "installation", "orbital", 2, T2(), "Tourism", E(sec=-3, wealth=6, dev=3), "inst2", prereq="set_tourism")
add("inst_spacebar", "Space Bar", "installation", "orbital", 2, T2(), "Tourism", E(sec=-2, wealth=3, sol=3), "inst2")

# --- Surface ports
add("pout_civilian", "Civilian Planetary Outpost", "port", "surface", 1, T1, "colony", E(2,1,-2,0,0,3,0), "pout", "L", port=True)
add("pout_industrial", "Industrial Planetary Outpost", "port", "surface", 1, T1, "Industrial", E(1,1,-1,0,3,0,0), "pout", "L", port=True)
add("pout_scientific", "Scientific Planetary Outpost", "port", "surface", 1, T1, "High Tech", E(1,1,-1,5,0,0,1), "pout", "L", port=True)
add("lpp", "Large Planetary Port", "port", "surface", 3, T3, "colony", E(10,10,-3,5,5,7,10), "lpp", "L", ["Zeus", "Hera", "Poseidon", "Aphrodite"], port=True)

# --- Settlements (small / medium / large)
SET = [  # id, name, economy, (tierS, tierM, tierL), giveT3 for T2 sizes, effects per size, prereq
    ("agriculture", "Agriculture", "Agriculture", (1, 1, 2), (0, 0, 2),
     [E(sol=3), E(sol=7), E(sol=10)], None),
    ("extraction", "Extraction", "Extraction", (1, 1, 2), (0, 0, 2),
     [E(wealth=3), E(wealth=5), E(wealth=8, tech=2, sol=-2)], None),
    ("industrial", "Industrial", "Industrial", (1, 1, 2), (0, 0, 2),
     [E(dev=3), E(dev=6), E(dev=9, wealth=3)], None),
    ("military", "Military", "Military", (1, 1, 2), (0, 0, 2),
     [E(sec=2), E(sec=4), E(sec=7, dev=3)], None),
    ("bio", "Bio Research", "High Tech", (2, 2, 2), (1, 1, 2),
     [E(tech=3, dev=1), E(tech=7, dev=1), E(tech=10, dev=3)], None),
    ("tourism", "Tourism", "Tourism", (2, 2, 2), (1, 1, 2),
     [E(wealth=1, sec=-1), E(wealth=3, sec=-1), E(wealth=5, sec=-2)], "inst_satellite"),
]
for key, name, econ, tiers, give3, effs, prereq in SET:
    for i, (size, tc) in enumerate((("Small", "setS"), ("Medium", "setM"), ("Large", "setL"))):
        tier = tiers[i]
        t = T1 if tier == 1 else T2(give3[i])
        sid = f"set_{key}" if i == 0 else f"set_{key}_{size.lower()}"
        add(sid, f"{name} Settlement ({size})", "settlement", "surface", tier, t, econ, effs[i], tc,
            prereq=prereq)

# --- Surface hubs (all T2: 1 T2 -> +1 T3)
HUBS = [
    ("hub_extraction", "Extraction Hub", "Extraction", E(wealth=10, sol=-4, dev=3), "set_extraction"),
    ("hub_civilian", "Civilian Hub", None, E(sec=-3, sol=3, dev=3), "set_agriculture"),
    ("hub_exploration", "Exploration Hub", "Tourism", E(tech=7, dev=3), "inst_comms"),
    ("hub_outpost", "Outpost Hub", None, E(sol=3, dev=3), "inst_spacefarm"),
    ("hub_scientific", "Scientific Hub", "High Tech", E(tech=10), None),
    ("hub_military", "Military Hub", "Military", E(sec=10), "inst_military"),
    ("hub_refinery", "Refinery Hub", "Refinery", E(wealth=5, tech=3, dev=7, sol=-2), None),
    ("hub_hightech", "High Tech Hub", "High Tech", E(tech=10, wealth=3, sec=-2), None),
    ("hub_industrial", "Industrial Hub", "Industrial", E(wealth=5, tech=3, sol=-4, dev=3), "inst_mining"),
]
for hid, name, econ, eff, prereq in HUBS:
    add(hid, name, "hub", "surface", 2, T2(), econ, eff, "hub", prereq=prereq)

# --- Bills of materials (as a later, non-primary build), from RavenColonial's
# colonization-costs2.json, keyed by its layout buildType. Verified exactly
# against real depots: inst1 6721, LPP 216030, tourist large 8538.
RC_TO_ID = {
    "no_truss": "coriolis", "asteroid": "asteroid", "dodec": "dodec", "ocellus": "ocellus",
    "apollo": "orbis", "plutus": "outpost_commercial", "vulcan": "outpost_industrial",
    "dysnomia": "outpost_pirate", "vesta": "outpost_civilian", "prometheus": "outpost_scientific",
    "nemesis": "outpost_military", "hermes": "inst_satellite", "pistis": "inst_comms",
    "demeter": "inst_spacefarm", "apate": "inst_pirate", "euthenia": "inst_mining",
    "enodia": "inst_relay", "vacuna": "inst_military", "dicaeosyne": "inst_security",
    "harmonia": "inst_government", "asclepius": "inst_medical", "astraeus": "inst_research",
    "hedone": "inst_tourist", "dionysus": "inst_spacebar", "hestia": "pout_civilian",
    "hephaestus": "pout_industrial", "necessitas": "pout_scientific", "zeus": "lpp",
    "consus": "set_agriculture", "picumnus": "set_agriculture_medium", "ceres": "set_agriculture_large",
    "ourea": "set_extraction", "mantus": "set_extraction_medium", "erebus": "set_extraction_large",
    "fontus": "set_industrial", "meteope": "set_industrial_medium", "gaea": "set_industrial_large",
    "ioke": "set_military", "bellona": "set_military_medium", "minerva": "set_military_large",
    "pheobe": "set_bio", "asteria": "set_bio_medium", "chronos": "set_bio_large",
    "aergia": "set_tourism", "comus": "set_tourism_medium", "fufluns": "set_tourism_large",
    "tartarus": "hub_extraction", "aegle": "hub_civilian", "tellus": "hub_exploration",
    "io": "hub_outpost", "athena": "hub_scientific", "alala": "hub_military",
    "silenus": "hub_refinery", "janus": "hub_hightech", "molae": "hub_industrial",
}
RC_URL = ("https://raw.githubusercontent.com/njthomson/RavenColonialWeb/main/"
          "src/assets/colonization-costs2.json")
if len(sys.argv) > 1:
    RC_PATH = sys.argv[1]
else:
    import tempfile
    import urllib.request
    RC_PATH = Path(tempfile.gettempdir()) / "colonization-costs2.json"
    urllib.request.urlretrieve(RC_URL, RC_PATH)
bills = {RC_TO_ID[x["buildType"]]: dict(sorted(x["cargo"].items(), key=lambda kv: -kv[1]))
         for x in json.load(open(RC_PATH, encoding="utf-8"))}
assert set(bills) == {r["id"] for r in rows}, set(r["id"] for r in rows) ^ set(bills)
for r in rows:
    r["bill"] = bills[r["id"]]
    r["tonnage"]["later"] = sum(r["bill"].values())

# --- DaftMav's Colonization Construction v3.4 (data/raw/daftmav_v3_colonisation.json,
# extracted from the sheet's ODS). Taken from it, because it is better than
# what we had:
#   * exact primary-port bills — the Ocellus one matches two real depots
#     commodity for commodity (we used to scale the later-build bill);
#   * the Military Outpost bill (RavenColonial's 10,080 t is an installation's
#     bill copied over; v3 has the 18,473 t every other outpost has);
#   * +1 / +1 population on every settlement and hub (v3.4.1), and the
#     security penalty on the Exploration, Outpost and Refinery hubs;
#   * service unlocks split into system-wide and strong-link-only (a
#     Satellite only brings Universal Cartographics / Vista Genomics to a port
#     on its own body), plus which facilities each one enables.
# Not taken: six small later-build bill differences (two hubs missing a
# commodity, etc.) where v3 disagrees with RavenColonial *and* its own Stats
# totals — RavenColonial's stand.
_V3_FILE = Path(__file__).resolve().parent.parent / "data" / "raw" / "daftmav_v3_colonisation.json"
if not _V3_FILE.exists():
    raise SystemExit("This needs an extract of DaftMav's spreadsheet, which isn't ours to share. "
                     "Hunter doesn't need it: data/colonisation_facilities.json is already built.")
V3 = json.load(open(Path(__file__).resolve().parent.parent / "data" / "raw" / "daftmav_v3_colonisation.json",
                    encoding="utf-8"))
ABBREV = {"UC & VG": "Universal Cartographics & Vista Genomics", "UC ": "Universal Cartographics ",
          "VG ": "Vista Genomics "}


def _expand(text):
    for a, b in ABBREV.items():
        if text.startswith(a) or text == a.strip():
            text = b + text[len(a):] if text.startswith(a) else b.strip()
    return text


by_id_rows = {r["id"]: r for r in rows}
for fid, bill in V3["primary_bills"].items():
    by_id_rows[fid]["bill_primary"] = dict(sorted(bill.items(), key=lambda kv: -kv[1]))
    by_id_rows[fid]["tonnage"]["primary"] = sum(bill.values())
for fid, bill in V3["later_bill_overrides"].items():
    by_id_rows[fid]["bill"] = dict(sorted(bill.items(), key=lambda kv: -kv[1]))
    by_id_rows[fid]["tonnage"]["later"] = sum(bill.values())
for fid, eff in V3["effects_overrides"].items():
    by_id_rows[fid]["effects"].update(eff)
for r in rows:
    u = V3["unlocks"].get(r["id"], {})
    r["unlocks"] = [_expand(x) for x in u.get("system", [])]
    r["strong_unlocks"] = [_expand(x) for x in u.get("strong", [])]
    r["enables"] = list(u.get("enables", []))
# Which economies produce / consume each construction commodity — drives the
# planner's market forecast and the generator's "markets" goal.
COMMODITY_ECONOMIES = V3["commodity_economies"]
# The Dodec update's headline: the only way a colony gets a tech broker.
# Material traders don't appear at player-built stations at all.
by_id_rows["dodec"]["unlocks"] = ["Human Tech Broker"]

COMMODITY_NAMES = {
    "advancedcatalysers": "Advanced Catalysers", "agriculturalmedicines": "Agri-Medicines",
    "aluminium": "Aluminium", "animalmeat": "Animal Meat", "autofabricators": "Auto-Fabricators",
    "basicmedicines": "Basic Medicines", "battleweapons": "Battle Weapons", "beer": "Beer",
    "bioreducinglichen": "Bioreducing Lichen", "biowaste": "Biowaste",
    "buildingfabricators": "Building Fabricators", "ceramiccomposites": "Ceramic Composites",
    "cmmcomposite": "CMM Composite", "coffee": "Coffee", "combatstabilisers": "Combat Stabilisers",
    "computercomponents": "Computer Components", "copper": "Copper",
    "cropharvesters": "Crop Harvesters", "emergencypowercells": "Emergency Power Cells",
    "evacuationshelter": "Evacuation Shelter", "fish": "Fish", "foodcartridges": "Food Cartridges",
    "fruitandvegetables": "Fruit and Vegetables", "geologicalequipment": "Geological Equipment",
    "grain": "Grain", "hazardousenvironmentsuits": "H.E. Suits",
    "heliostaticfurnaces": "Microbial Furnaces", "insulatingmembrane": "Insulating Membrane",
    "liquidoxygen": "Liquid oxygen", "liquor": "Liquor",
    "medicaldiagnosticequipment": "Medical Diagnostic Equipment", "microcontrollers": "Micro Controllers",
    "militarygradefabrics": "Military Grade Fabrics", "mineralextractors": "Mineral Extractors",
    "mutomimager": "Muon Imager", "nonlethalweapons": "Non-Lethal Weapons", "pesticides": "Pesticides",
    "polymers": "Polymers", "powergenerators": "Power Generators", "reactivearmour": "Reactive Armour",
    "resonatingseparators": "Resonating Separators", "robotics": "Robotics",
    "semiconductors": "Semiconductors", "steel": "Steel", "structuralregulators": "Structural Regulators",
    "superconductors": "Superconductors", "surfacestabilisers": "Surface Stabilisers",
    "survivalequipment": "Survival Equipment", "tea": "Tea",
    "terrainenrichmentsystems": "Land Enrichment Systems", "thermalcoolingunits": "Thermal Cooling Units",
    "titanium": "Titanium", "water": "Water", "waterpurifiers": "Water Purifiers", "wine": "Wine",
}
for x in json.load(open(RC_PATH, encoding="utf-8")):
    for k in x["cargo"]:
        assert k in COMMODITY_NAMES, k

doc = {
    "_about": "System Colonisation facility catalogue for raxxla-hunter. Game values, "
              "hand-entered; see colonisation_model.py for how they are used.",
    "_sources": [
        "https://www.elitedangerous.com/news/system-colonisation-guide",
        "https://www.elitedangerous.com/update-notes/4-1-2-0 (economy overrides and links)",
        "https://www.elitedangerous.com/update-notes/4-2-2-0 (score multipliers)",
        "RavenColonial site-data (github.com/njthomson/RavenColonialWeb) and BGS-Tally "
        "base_types/base_costs (github.com/aussig/BGS-Tally) — cross-checked values",
        "Bills of materials (later builds): RavenColonial src/assets/colonization-costs2.json "
        "(2025-12-01), copied as data. Verified exactly against real ColonisationConstructionDepot "
        "events: T1 installation 6721, Large Planetary Port 216030, Tourist settlement (large) 8538",
        "Primary-port bills, population on settlements/hubs, hub security, unlock split: "
        "DaftMav's Colonization Construction v3.4 (data/raw/daftmav_v3_colonisation.json); "
        "Ocellus primary bill verified exactly against two real depots",
    ],
    "_verified": "2026-10-23",
    "facilities": rows,
    "commodities": COMMODITY_NAMES,
    "commodity_economies": COMMODITY_ECONOMIES,
    # Station economy model, calibrated on real StationEconomies proportions
    # from the author's journals (2026-10-23):
    #   Nightingale Prospect (LPP, HIP 17468 1): Extraction 3.00, Industrial
    #     2.60, High Tech 1.30, Refinery 1.20 = its body's economies at 1.2
    #     each, plus the full weight of each settlement on the same body:
    #     Matsuda (Extraction) 1.8, Stride (Industrial) 1.4, Huntley's (High
    #     Tech) 1.4 — added unboosted, though that body is volcanic and
    #     pristine.
    #   Nigh Landing (outpost, HIP 17465 1, volcanic): Extraction 1.80 (1.2 x
    #     the volcanism boost), Tourism 0.10 from a large Tourism settlement on
    #     another body, High Tech 0.05 from two relays elsewhere — weak links
    #     are ~5% of a strong one.
    #   Settlements weigh 1.4 (medium) / 1.8 (large, e.g. Altadonna 1.80).
    #   Brittany Nicole (Ocellus, Synuefai HR-T d4-7 9, 2026-11-02): Space
    #     Farm (inst1) on the same body took Agriculture 1.85 -> 3.05 (+1.20);
    #     Security Station (inst2) took Military 0.10 -> 0.90 (+0.80). Its
    #     Tourism is 1.40 with no Tourism facilities — the model's 1.8
    #     (orbits_water boost) overshoots; unexplained, left as is.
    # A port sells an economy's goods once that economy reaches market_min.
    "economy_model": {
        "base": 1.2, "base_boost": 1.5, "base_reduce": 0.5,
        "weak": 0.05, "market_min": 1.0,
        "facility_weight": {"setS": 1.0, "setM": 1.4, "setL": 1.8, "hub": 1.4,
                            "inst1": 1.2, "inst2": 0.8},
        "_unverified": "small settlements and hubs; installations from one of each; whether links are ever boosted",
        # A body economy that comes at a fixed weight, not base x boost:
        # Tourism at a port orbiting a water world is 1.40 at 8 of 9 such
        # colony ports on Spansh (2026-11-06; the ninth had Tourism
        # facilities), Brittany Nicole included — not 1.2 x 1.5.
        "base_override": {"water": {"Tourism": 1.4}},
    },
    # Body type -> economies a "colony" port takes on (4.1.2.0). Keys are
    # colonisation_model.body_kind() outputs.
    "body_economies": {
        "exotic_star": ["High Tech", "Tourism"],
        "star": ["Military"],
        "elw": ["Agriculture", "High Tech", "Military", "Tourism"],
        "water": ["Agriculture", "Tourism"],
        "ammonia": ["High Tech", "Tourism"],
        "gas_giant": ["High Tech", "Industrial"],
        # Observed: Nightingale Prospect on a high metal content body has
        # Refinery 1.20 (a body economy's base weight); Nigh Landing on a
        # metal-rich body has only Extraction.
        "hmc": ["Extraction", "Refinery"],
        "metal_rich": ["Extraction"],
        "rocky_ice": ["Industrial", "Refinery"],
        "rocky": ["Refinery"],
        "icy": ["Industrial"],
    },
    "feature_economies": {
        "rings": ["Extraction"],
        "bio": ["Agriculture", "Terraforming"],
        "geo": ["Extraction", "Industrial"],
    },
    # Strong-link modifiers: what boosts / reduces a supporting facility's
    # economy contribution to the port on (or orbiting) the same body.
    "link_modifiers": {
        "Agriculture": {"boost": ["orbits_elw", "terraformable", "bio"],
                        "reduce": ["icy", "tidal_to_star"]},
        "Extraction": {"boost": ["rich_reserves", "volcanism"], "reduce": ["poor_reserves"]},
        "High Tech": {"boost": ["orbits_ammonia", "orbits_elw", "geo", "bio"], "reduce": []},
        "Industrial": {"boost": ["rich_reserves"], "reduce": ["poor_reserves"]},
        "Refinery": {"boost": ["rich_reserves"], "reduce": ["poor_reserves"]},
        "Tourism": {"boost": ["orbits_ammonia", "orbits_elw", "orbits_water", "exotic_in_system",
                              "geo", "bio"], "reduce": []},
    },
    # 4.2.2.0: primary port effects boosted, later facilities reduced.
    "score_multipliers": {
        "primary": {"dev": 1.4, "sec": 1.4, "sol": 1.4, "wealth": 1.4, "tech": 1.2},
        "later": {"dev": 0.9, "sec": 0.9, "sol": 0.8, "wealth": 0.75, "tech": 0.75},
    },
    # Community-derived (RavenColonial applyTax; matches forum reports) — not
    # published by Frontier. Counts non-primary T2/T3 *ports* in build order,
    # orbital and surface together; the first `free` cost base price.
    "escalation": {"free": 2, "t3_base": 6, "t3_step": 6, "t2_base": 3, "t2_step": 2.25,
                   "confidence": "community"},
    "claim_range_ly": 15,
    # Landables hotter than this show no surface construction sites in game.
    # Observed, not published: Synuefai HR-T d4-7 (2026-10-17) has surface
    # slots at 576 K and none at 779 K / 1023 K. Tighten as more are read.
    "hot_surface_k": 700,
    "hot_surface_evidence": {"has_slots_max_k": 576, "no_slots_min_k": 779},
    "primary_deadline_days": 28,
}
OUT = Path(__file__).resolve().parent.parent / "data" / "colonisation_facilities.json"
json.dump(doc, open(OUT, "w", encoding="utf-8"), indent=1)
print(len(rows), "facilities")
