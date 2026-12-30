"""Journal parser for Elite Dangerous logs (Linux/Proton prefix)."""
import csv
import json
import math
import re
from pathlib import Path
from collections import defaultdict
from typing import Iterable

import id64
import regions
import procgen
import resolved
import bond_ledger
import faction_watch
import faction_work
import body_value
import bio_values
import claims
import signals
import mining_events
import carrier_finance
import carrier_fuel
import carrier_log
import combat_events
import crime_events
import colonisation_events
import colonisation_stock
import suit_events
import trading_events
import wing_events
import contacts
import mission_events
import operations_events
import operations_runs
import powerplay
import conflict_zones
from config import CFG

# Per-install paths come from config.py (auto-detected, or config.toml /
# RAXXLA_* overrides). JOURNAL_DIR may be None if Elite isn't installed here —
# journal_files() treats that as "no journals", not an error.
JOURNAL_DIR = CFG.journal_dir or Path("/nonexistent/elite-journals")

# Recovered VisitedStarsCache export (SystemAddress,SystemName,X,Y,Z,Source).
# These are systems the commander has visited across his whole history —
# including pre-journal / pre-reformat eras the journals no longer cover.
# They carry location only (no scan detail), so they enrich the galaxy map,
# the visited count, location-based scoring, and the sweep cross-reference.
VISITED_CSV = CFG.visited_csv

# Local id64 -> real system name map (harvested from a Spansh dump). Used to name
# historical visited systems that the journals never covered, so recovered trail
# points read as real systems instead of raw id64s. No network — pure lookup.
ID64_NAMES = CFG.data_dir / "id64_names.json"

RARE_PLANET_CLASSES = {
    "Earthlike body",
    "Ammonia world",
    "Water world",
    "Helium rich gas giant",
    "Helium gas giant",
    "Water giant",
    "Gas giant with water based life",
    "Gas giant with ammonia based life",
}

NEUTRON = "N"
BLACK_HOLE = "H"
WHITE_DWARF_PREFIXES = ("D",)

# USSTypes worth flagging as "you should have investigated this".
# Everything else (Convoy, Salvage*, WeaponsFire, DistressSignal, Combat...)
# is random background spawn in inhabited space — pure noise for Raxxla hunting.
# Ceremonial was in that noise pile until the author pointed out it's rare enough (1 in
# a save with hundreds of thousands of signals) to be worth a second look, not
# assumed mundane just because it's USS-sourced.
INTERESTING_USS_TYPES = {
    "$USS_Type_Anomaly;",       # codex / phenomena
    "$USS_Type_NonHuman;",      # Thargoids — relevant near Pleiades / Witch Head
    "$USS_Type_Aftermath;",     # combat aftermath, occasionally hand-placed
    "$USS_Type_MissionTarget;", # mission-driven, sometimes lore-tied
    "$USS_Type_Ceremonial;",    # rare — worth a second look, not assumed noise
}

# Loadout's `Ship` internal key -> display name. Frontier adds ships over time,
# so an unrecognised key isn't an error — ship_display_name() below falls back
# to humanizing the raw string rather than failing.
SHIP_NAMES = {
    "sidewinder": "Sidewinder",
    "eagle": "Eagle",
    "hauler": "Hauler",
    "adder": "Adder",
    "viper": "Viper Mk III",
    "viper_mkiv": "Viper Mk IV",
    "cobramkiii": "Cobra Mk III",
    "cobramkiv": "Cobra Mk IV",
    "type6": "Type-6 Transporter",
    "dolphin": "Dolphin",
    "type7": "Type-7 Transporter",
    "asp": "Asp Explorer",
    "asp_scout": "Asp Scout",
    "vulture": "Vulture",
    "empire_trader": "Imperial Clipper",
    "federation_dropship_mkii": "Federal Assault Ship",
    "federation_dropship": "Federal Dropship",
    "orca": "Orca",
    "type9": "Type-9 Heavy",
    "belugaliner": "Beluga Liner",
    "ferdelance": "Fer-de-Lance",
    "federation_corvette": "Federal Corvette",
    "cutter": "Imperial Cutter",
    "diamondbackxl": "Diamondback Explorer",
    "empire_courier": "Imperial Courier",
    "diamondback": "Diamondback Scout",
    "empire_eagle": "Imperial Eagle",
    "federation_gunship": "Federal Gunship",
    "imperial_clipper": "Imperial Clipper",
    "type9_military": "Type-10 Defender",
    "python": "Python",
    "python_nx": "Python Mk II",
    "krait_mkii": "Krait Mk II",
    "krait_light": "Krait Phantom",
    "mamba": "Mamba",
    "typex": "Alliance Chieftain",
    "typex_2": "Alliance Crusader",
    "typex_3": "Alliance Challenger",
    "independant_trader": "Keelback",
    "type8": "Type-8 Transporter",
    "cobramkv": "Cobra Mk V",
    "lakonminer": "Type-11 Prospector",  # the author's correction
    "explorer_nx": "Caspian Explorer",  # the author's correction
    "smallcombat01_nx": "Kestrel Mk II",  # the author's best guess — unconfirmed, flag if wrong
    "mediumtransport01": "Lynx Highliner",  # confirmed via elitedangerous.com/equipment/starships/lynx-highliner
    "panthermkii": "Panther Clipper Mk II",
    "anacondamkii": "Anaconda Mk II",  # the game's own ShipType_Localised
}


def ship_display_name(internal: str | None) -> str | None:
    """SHIP_NAMES lookup with a graceful fallback for a ship this dict hasn't
    caught up with yet — humanize the raw key rather than showing it broken."""
    if not internal:
        return None
    if internal in SHIP_NAMES:
        return SHIP_NAMES[internal]
    # The journal isn't consistent about case: "AnacondaMkII" and "anacondamkii" both occur.
    if internal.lower() in SHIP_NAMES:
        return SHIP_NAMES[internal.lower()]
    return internal.replace("_", " ").title()


# Loadout's Modules array mixes actual gear with pure cosmetics (paint, decals,
# nameplates, ship kits) — the latter aren't "gear" in the functional sense the
# Profile page's Gear section cares about, so they're filtered out entirely
# rather than shown as unexplained rows.
_COSMETIC_SLOT_PREFIXES = (
    "PaintJob", "Decal", "Nameplate", "WeaponCustomisation", "WeaponColour",
    "ShipKit", "VesselVoice", "EngineCustomisation", "EngineColour", "StringLights",
    "SpecialEffect", "Bobble", "ShipID", "ShipName", "ShipCockpit", "CargoHatch",
    "Hologram",
)

# Core internals are named slots (one each); everything else is a numbered
# Hardpoint/Slot whose prefix says what kind of mount it is. Tiny hardpoints
# are Elite's "utility mounts" (heat sinks, chaff, shield boosters' cousins),
# not weapons, despite sharing the Hardpoint slot family.
_CORE_SLOT_LABELS = {
    "Armour": "Bulkheads", "PowerPlant": "Power plant", "MainEngines": "Thrusters",
    "FrameShiftDrive": "Frame Shift Drive", "LifeSupport": "Life support",
    "PowerDistributor": "Power distributor", "Radar": "Sensors", "FuelTank": "Fuel tank",
}
_SLOT_PREFIX_CATEGORIES = (
    ("TinyHardpoint", "Utility"),
    ("SmallHardpoint", "Hardpoint"), ("MediumHardpoint", "Hardpoint"),
    ("LargeHardpoint", "Hardpoint"), ("HugeHardpoint", "Hardpoint"),
    ("Slot", "Optional internal"),
    # Newer hulls' dedicated slots; the outfitting screen lists these
    # with the optional internals.
    ("Military", "Optional internal"), ("Cargo", "Optional internal"),
    ("FighterBay", "Optional internal"), ("Passenger", "Optional internal"), ("PlanetaryApproachSuite", "Optional internal"),
)


def is_cosmetic_module_slot(slot: str | None) -> bool:
    return bool(slot) and any(slot.startswith(p) for p in _COSMETIC_SLOT_PREFIXES)


def module_slot_category(slot: str | None) -> str:
    if not slot:
        return "Other"
    if slot in _CORE_SLOT_LABELS:
        return "Core internal"
    for prefix, category in _SLOT_PREFIX_CATEGORIES:
        if slot.startswith(prefix):
            return category
    return "Other"


# Numbered slots (Hardpoint*/Slot*) are a raw internal key with no in-game
# meaning of their own ("Slot04_Size5") — Coriolis/EDSY number them plainly
# per category instead ("Optional internal 4"), and the module's own name
# already carries its size, so the "_SizeN" half of the raw key is redundant.
_NUMBERED_SLOT_RE = re.compile(r"^(TinyHardpoint|SmallHardpoint|MediumHardpoint|LargeHardpoint|HugeHardpoint|Slot|Military|Cargo|FighterBay|Passenger)(\d+)")
_NUMBERED_SLOT_LABELS = {
    # Hardpoints are numbered per size, so they're labelled by size the way the
    # outfitting screen groups them (L/M/S) — "Hardpoint 1" repeated per size
    # read as duplicates.
    "TinyHardpoint": "Utility", "SmallHardpoint": "Small", "MediumHardpoint": "Medium",
    "LargeHardpoint": "Large", "HugeHardpoint": "Huge", "Slot": "Optional internal",
    "Military": "Military", "Cargo": "Cargo", "FighterBay": "Vessel bay", "Passenger": "Cabin",
}
_NAMED_SLOT_LABELS = {"PlanetaryApproachSuite": "Approach suite"}


def slot_display_label(slot: str | None) -> str | None:
    if not slot:
        return slot
    if slot in _CORE_SLOT_LABELS:
        return _CORE_SLOT_LABELS[slot]
    if slot in _NAMED_SLOT_LABELS:
        return _NAMED_SLOT_LABELS[slot]
    m = _NUMBERED_SLOT_RE.match(slot)
    if m:
        return f"{_NUMBERED_SLOT_LABELS[m.group(1)]} {int(m.group(2))}"
    return slot


# Elite's real module notation is "{size 1-8}{rating A-E}" (e.g. "5A"), but
# the internal name's _classN suffix runs backwards from a literal reading —
# class1 is the WORST rating (E), class5 the best (A) — so a plain de-snake
# was showing "Size6 Class5" instead of the "6A" any ED player expects.
_CLASS_TO_RATING = {"1": "E", "2": "D", "3": "C", "4": "B", "5": "A"}
_SIZE_CLASS_RE = re.compile(r"_size(\d+)(?:_class(\d+))?")


# The game's outfitting names, keyed by the internal item with its prefix,
# size/class, mount, hardpoint size and "_free" (ship-bundled) parts removed —
# "hpt_drunkmissilerack_fixed_medium" -> "drunkmissilerack" -> "Pack-Hound
# Missile Rack". The journal's own *_Localised strings are often a short form
# ("Pack-Hound", "Collector"), so they're only a fallback for anything this
# table hasn't caught up with (see apply_journal_module_names). Names marked
# against the author's outfitting screenshots, 2026-12-17; the rest are the standard
# outfitting names.
MODULE_NAMES = {
    # core
    "powerplant": "Power Plant", "guardianpowerplant": "Guardian Hybrid Power Plant",
    "engine": "Thrusters", "engine_fast": "Enhanced Performance Thrusters",
    "hyperdrive": "Frame Shift Drive", "hyperdrive_overcharge": "Frame Shift Drive (SCO)",
    "lifesupport": "Life Support",
    "powerdistributor": "Power Distributor", "guardianpowerdistributor": "Guardian Hybrid Power Distributor",
    "sensors": "Sensors", "fueltank": "Fuel Tank",
    "planetapproachsuite": "Planetary Approach Suite",
    "planetapproachsuite_advanced": "Advanced Planetary Approach Suite",
    # optional internal
    "cargorack": "Cargo Rack", "largecargorack": "Mk II Cargo Rack",
    "corrosionproofcargorack": "Corrosion Resistant Cargo Rack",
    "shieldgenerator": "Shield Generator", "shieldgenerator_fast": "Bi-Weave Shield Generator",
    "shieldgenerator_strong": "Prismatic Shield Generator",
    "shieldcellbank": "Shield Cell Bank",
    "hullreinforcement": "Hull Reinforcement Package",
    "modulereinforcement": "Module Reinforcement Package",
    "guardianhullreinforcement": "Guardian Hull Reinforcement Package",
    "guardianmodulereinforcement": "Guardian Module Reinforcement Package",
    "guardianshieldreinforcement": "Guardian Shield Reinforcement Package",
    "guardianfsdbooster": "Guardian FSD Booster",
    "fuelscoop": "Fuel Scoop", "refinery": "Refinery", "repairer": "Auto Field-Maintenance Unit",
    "fsdinterdictor": "Frame Shift Drive Interdictor",
    "detailedsurfacescanner": "Detailed Surface Scanner",
    "dockingcomputer_standard": "Standard Docking Computer",
    "dockingcomputer_advanced": "Advanced Docking Computer",
    "supercruiseassist": "Supercruise Assist",
    "buggybay": "Planetary Vehicle Hangar", "largebuggybay": "Large Planetary Vehicle Hangar",
    "mkiilargebuggybay": "Mk II Large Planetary Vehicle Hangar",
    "fighterbay": "Vessel Hangar",
    "passengercabin": "Passenger Cabin", "mkii_passengercabin": "Mk II Passenger Cabin",
    "dronecontrol_collection": "Collector Limpet Controller",
    "dronecontrol_prospector": "Prospector Limpet Controller",
    "dronecontrol_repair": "Repair Limpet Controller",
    "dronecontrol_fueltransfer": "Fuel Transfer Limpet Controller",
    "dronecontrol_resourcesiphon": "Hatch Breaker Limpet Controller",
    "dronecontrol_decontamination": "Decontamination Limpet Controller",
    "dronecontrol_recon": "Recon Limpet Controller",
    "dronecontrol_unkvesselresearch": "Research Limpet Controller",
    "multidronecontrol_mining": "Mining Multi-Limpet Controller",
    "multidronecontrol_miningv2": "Mk II Mining Multi-Limpet Controller",
    "multidronecontrol_operations": "Operations Multi-Limpet Controller",
    "multidronecontrol_rescue": "Rescue Multi-Limpet Controller",
    "multidronecontrol_xeno": "Xeno Multi-Limpet Controller",
    "multidronecontrol_universal": "Universal Multi-Limpet Controller",
    "expmodulestabiliser": "Experimental Weapon Stabiliser",
    # utility
    "plasmapointdefence": "Point Defence Turret", "heatsinklauncher": "Heatsink Launcher",
    "chafflauncher": "Chaff Launcher", "causticsinklauncher": "Caustic Sink Launcher",
    "scanjammer": "Scanner Scrambler",
    "shieldbooster": "Shield Booster", "electroniccountermeasure": "Electronic Countermeasure",
    "cargoscanner": "Manifest Scanner", "crimescanner": "Kill Warrant Scanner",
    "cloudscanner": "Frame Shift Wake Scanner", "mrascanner": "Pulse Wave Analyser",
    "antiunknownshutdown": "Shutdown Field Neutraliser",
    "xenoscanner_basic": "Xeno Scanner", "xenoscannermk2_basic": "Enhanced Xeno Scanner",
    "xenoscanner_advanced": "Pulse Wave Xeno Scanner",
    # weapons
    "multicannon": "Multi-Cannon", "atmulticannon": "AX Multi-Cannon",
    "drunkmissilerack": "Pack-Hound Missile Rack",
    "dumbfiremissilerack": "Missile Rack", "dumbfiremissilerack_advanced": "Advanced Missile Rack",
    "atdumbfiremissile": "AX Missile Rack", "advancedtorppylon": "Torpedo Pylon",
    "beamlaser": "Beam Laser", "pulselaser": "Pulse Laser", "pulselaser_disruptor": "Pulse Disruptor Laser",
    "pulselaserburst": "Burst Laser", "pulselaserburst_scatter": "Cytoscrambler Burst Laser",
    "cannon": "Cannon", "cannon_burst": "Concord Cannon",
    "railgun": "Rail Gun", "railgun_burst": "Imperial Hammer Rail Gun",
    "plasmaaccelerator": "Plasma Accelerator", "plasmaaccelerator_advanced": "Advanced Plasma Accelerator",
    "slugshot": "Fragment Cannon", "slugshot_range": "Pacifier Frag-Cannon",
    "plasmashockcannon": "Shock Cannon", "mkiiplasmashockautocannon": "Mk II Plasma Shock Accelerator",
    "flakmortar": "Remote Release Flak Launcher", "flechettelauncher": "Remote Release Flechette Launcher",
    "minelauncher": "Mine Launcher", "minelauncher_impulse": "Shock Mine Launcher",
    "guardian_gausscannon": "Guardian Gauss Cannon", "guardian_plasmalauncher": "Guardian Plasma Charger",
    "guardian_shardcannon": "Guardian Shard Cannon",
    "mininglaser": "Mining Laser", "miningtoolv2": "Mining Volley Repeater",
    "mining_abrblstr": "Abrasion Blaster", "mining_seismchrgwarhd": "Seismic Charge Launcher",
    "mining_subsurfdispmisle": "Sub-Surface Displacement Missile",
    # Newer Mk II modules the journal never localises. Named by the game's own
    # Mk II pattern ("Mk II Large Planetary Vehicle Hangar") — UNCONFIRMED
    # against an outfitting screen; correct them when one is seen.
    "fighterbaymk2": "Mk II Vessel Hangar",
    "engine_gravityoptimised_mkii": "Mk II Gravity Optimised Thrusters",
    "mkiiagileboost_engine": "Mk II Agile Boost Thrusters",
    "hyperdrive_overcharge_overchargebooster_mkii": "Mk II Frame Shift Drive (SCO)",
}
# Bulkheads are named by grade, whatever the ship ("panthermkii_armour_grade1"
# is the Clipper's "Lightweight Alloy"). The journal's own name wins for
# armour when it has one — newer hulls have their own ("Mk II Ablative ...").
ARMOUR_NAMES = {
    "grade1": "Lightweight Alloy", "grade2": "Reinforced Alloy",
    "grade3": "Military Grade Composite", "mirrored": "Mirrored Surface Composite",
    "reactive": "Reactive Surface Composite",
}
_MOUNT_NAMES = {"fixed": "Fixed", "gimbal": "Gimballed", "turret": "Turreted"}
_HARDPOINT_SIZES = {"small": "Small", "medium": "Medium", "large": "Large", "huge": "Huge"}
_ITEM_PREFIX_RE = re.compile(r"^(hpt_|int_)")
_MOUNT_RE = re.compile(r"_(fixed|gimbal|turret)(?=_|$)")
_HARDPOINT_SIZE_RE = re.compile(r"_(tiny|small|medium|large|huge)(?=_|$)")


def module_base_key(internal: str | None) -> str:
    """The MODULE_NAMES key for an internal item name."""
    name = _ITEM_PREFIX_RE.sub("", (internal or "").lower())
    name = _SIZE_CLASS_RE.sub("", name, count=1)
    name = _MOUNT_RE.sub("", name, count=1)
    name = _HARDPOINT_SIZE_RE.sub("", name, count=1)
    return re.sub(r"_free$", "", name)


def module_name_is_known(internal: str | None) -> bool:
    """True when module_display_name had a real name, not a de-snaked guess."""
    t = (internal or "").lower()
    if "_armour_" in t:
        return t.split("_armour_", 1)[1].replace("_default", "") in ARMOUR_NAMES
    return module_base_key(t) in MODULE_NAMES


def module_display_name(internal: str | None, base: str | None = None) -> str | None:
    """The outfitting name plus what the game shows beside it: "(8A)" size
    and rating for internals, "(Large, Gimballed)" for weapons. `base`
    replaces the looked-up name (a journal-supplied one); the suffix is the
    same either way. Unknown items de-snake as a last resort."""
    if not internal:
        return None
    t = internal.lower()
    if "_armour_" in t:
        grade = t.split("_armour_", 1)[1].replace("_default", "")
        return base or ARMOUR_NAMES.get(grade) or internal.replace("_", " ").title()
    name = _ITEM_PREFIX_RE.sub("", t)
    m = _SIZE_CLASS_RE.search(name)
    size = rating = None
    if m:
        size = m.group(1)
        if m.group(2):
            rating = _CLASS_TO_RATING.get(m.group(2), m.group(2))
    mount = _MOUNT_RE.search(name)
    hsize = _HARDPOINT_SIZE_RE.search(name)
    key = module_base_key(t)
    if base is None:
        base = MODULE_NAMES.get(key) or key.replace("_", " ").strip().title() or internal
    if size and rating:
        return f"{base} ({size}{rating})"
    if size:
        return f"{base} (Size {size})"
    # Weapons: size and mount are the real choice. Utility (tiny) mounts have
    # neither worth showing — a point defence turret is always a turret.
    if hsize and hsize.group(1) in _HARDPOINT_SIZES:
        bits = [_HARDPOINT_SIZES[hsize.group(1)]] + ([_MOUNT_NAMES[mount.group(1)]] if mount else [])
        return f"{base} ({', '.join(bits)})"
    return base


_MODULE_NAME_FIELDS = {
    "ModuleBuy": ("BuyItem", "SellItem", "StoredItem"), "ModuleSell": ("SellItem",),
    "ModuleSellRemote": ("SellItem",), "ModuleStore": ("StoredItem", "ReplacementItem"),
    "ModuleRetrieve": ("RetrievedItem", "SwapOutItem"), "ModuleSwap": ("FromItem", "ToItem"),
}


def _internal_item(raw) -> str:
    """'$int_cargorack_size6_class1_name;' -> 'int_cargorack_size6_class1'."""
    t = (raw or "").lower()
    m = re.match(r"^\$(.*)_name;$", t)
    return m.group(1) if m else t


def apply_journal_module_names(module_lists, localised: dict) -> None:
    """Fill names MODULE_NAMES doesn't know from the journal's own
    `*_Localised` strings (ModuleBuy/Sell/Store/Retrieve, StoredModules),
    collected over the whole parse — so a module added in a later game update
    reads as the game calls it rather than as a de-snaked ID. Unresolved
    "$..._name;" placeholders the journal sometimes writes are ignored."""
    for mods in module_lists:
        for m in mods or []:
            item = (m.get("item") or "").lower()
            loc = localised.get(item)
            if not loc or loc.startswith("$"):
                continue
            loc = re.sub(r"\s*\(Free\)$", "", loc)
            if "_armour_" in item:
                # Only a hull-specific armour name ("Mk II Ablative Reactive
                # Surface Composite") beats the table; the journal's plural
                # "Lightweight Alloys" is the same thing the outfitting screen
                # calls "Lightweight Alloy".
                if loc.lower().rstrip("s") == (module_display_name(item) or "").lower().rstrip("s"):
                    continue
            elif module_name_is_known(item):
                continue
            m["item_name"] = module_display_name(item, base=loc)


# Engineering blueprint internal IDs, unlike ship/module names, often DON'T
# humanize to their real in-game name (PowerDistributor_HighFrequency is
# "Charge Enhanced Power") — a plain de-snake would be confidently
# wrong rather than a reasonable guess. The game shows the long form
# ("Charge Enhanced Power", "Short-Range Blaster"); anything not in here yet
# falls back to a camelCase-aware de-snake.
BLUEPRINT_NAMES = {
    # Confirmed against the author's outfitting screenshots, 2026-12-17.
    "Armour_HeavyDuty": "Heavy Duty Armour",
    "PowerPlant_Armoured": "Armoured Power Plant",
    "Engine_Dirty": "Dirty Drive Tuning",
    "FSD_LongRange": "Increased FSD Range",
    "Misc_LightWeight": "Misc Lightweight",
    "PowerDistributor_HighFrequency": "Charge Enhanced Power",
    "Sensor_LongRange": "Long-Range Scanner",
    "Sensor_Expanded": "Expanded Probe Scanning Radius",
    "Misc_HeatSinkCapacity": "Heatsink Ammo Capacity",
    "ShieldGenerator_Reinforced": "Reinforced Shields",
    "CargoRack_IncreasedCapacity": "Expanded Cargo Rack",
    "CargoRackS6C1_Extended": "Extended Cargo Rack",
    "Weapon_ShortRange": "Short-Range Blaster",
    "Weapon_Sturdy": "Sturdy Mount",
    "Weapon_HighCapacity": "High Capacity Magazine",
    # Standard engineering names.
    "Armour_Advanced": "Lightweight Armour",
    "Armour_Explosive": "Blast Resistant Armour",
    "Armour_Kinetic": "Kinetic Resistant Armour",
    "Armour_Thermic": "Thermal Resistant Armour",
    "PowerPlant_Boosted": "Overcharged Power Plant",
    "PowerPlant_Stealth": "Low Emissions Power Plant",
    "Engine_Tuned": "Clean Drive Tuning",
    "Engine_Reinforced": "Drive Strengthening",
    "FSD_FastBoot": "Faster FSD Boot Sequence",
    "FSD_Shielded": "Shielded FSD",
    "FSDinterdictor_LongRange": "Long Range Interdictor",
    "FSDinterdictor_Expanded": "Expanded Capture Arc",
    "PowerDistributor_PriorityEngines": "Engine Focused",
    "PowerDistributor_PriorityWeapons": "Weapon Focused",
    "PowerDistributor_PrioritySystems": "System Focused",
    "PowerDistributor_HighCapacity": "High Charge Capacity",
    "Sensor_WideAngle": "Wide Angle Scanner",
    "Sensor_LightWeight": "Lightweight Scanner",
    "Sensor_FastScan": "Fast Scan",
    "ShieldGenerator_Optimised": "Enhanced Low Power Shields",
    "ShieldGenerator_Thermic": "Thermal Resistant Shields",
    "ShieldGenerator_Kinetic": "Kinetic Resistant Shields",
    "ShieldBooster_HeavyDuty": "Heavy Duty Shield Booster",
    "ShieldBooster_Resistive": "Resistance Augmented Shield Booster",
    "ShieldBooster_Thermic": "Thermal Resistant Shield Booster",
    "ShieldBooster_Kinetic": "Kinetic Resistant Shield Booster",
    "ShieldBooster_Explosive": "Blast Resistant Shield Booster",
    "ShieldCellBank_Specialised": "Specialised Shield Cell Bank",
    "ShieldCellBank_Rapid": "Rapid Charge Shield Cell Bank",
    "HullReinforcement_HeavyDuty": "Heavy Duty Hull Reinforcement",
    "HullReinforcement_Advanced": "Lightweight Hull Reinforcement",
    "HullReinforcement_Explosive": "Blast Resistant Hull Reinforcement",
    "HullReinforcement_Kinetic": "Kinetic Resistant Hull Reinforcement",
    "HullReinforcement_Thermic": "Thermal Resistant Hull Reinforcement",
    "Weapon_DoubleShot": "Double Shot",
    "Weapon_Efficient": "Efficient Weapon",
    "Weapon_Focused": "Focused Weapon",
    "Weapon_LightWeight": "Lightweight Mount",
    "Weapon_LongRange": "Long-Range Weapon",
    "Weapon_Overcharged": "Overcharged Weapon",
    "Weapon_RapidFire": "Rapid Fire Modification",
}
# Split only at real camelCase boundaries (lower→upper, or the last letter of
# a run of caps before a new capitalized word) — a naive "before every capital"
# split breaks acronyms like FSD into "F S D".
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def blueprint_display_name(blueprint: str | None) -> str | None:
    if not blueprint:
        return None
    if blueprint in BLUEPRINT_NAMES:
        return BLUEPRINT_NAMES[blueprint]
    parts = blueprint.split("_")
    # The leading segment is almost always the module category (Armour,
    # PowerPlant, Misc, FSD, Sensor, ...) — redundant since the module it's
    # on is already shown right next to this badge, and keeping it produced
    # "Power Plant Armoured" for a blueprint that's just called "Armoured".
    if len(parts) > 1:
        parts = parts[1:]
    return " ".join(_CAMEL_SPLIT_RE.sub(" ", p) for p in parts).strip() or blueprint


def alien_material_kind(name: str | None) -> str | None:
    """Classify a MaterialCollected Name as alien, or None if human.

    Collecting Thargoid (``tg_*`` / ``unknown*``) or Guardian (``guardian_*``)
    materials is the *only* journal trace of a **surface** non-human site — those
    signal sources are never logged as FSSSignalDiscovered / USSDrop / body
    signals. Prefix-matched so new material names are picked up automatically.
    """
    n = (name or "").lower()
    if n.startswith("guardian_"):
        return "Guardian"
    if n.startswith("tg_") or n.startswith("unknown"):
        return "Thargoid"
    return None


def _is_own_carrier(ev: dict, owned_id: int | None) -> bool:
    """Does this carrier event describe the carrier the commander owns?

    Journals report carrier positions for every carrier you have visibility of —
    notably your squadron's. Two independent signals distinguish them:

    * ``CarrierID`` — exact, once a ``CarrierStats`` has told us which is ours.
    * ``CarrierType`` — ``SquadronCarrier`` is never yours; used for events that
      appear before the first ``CarrierStats`` in the journal.

    Unknown on both counts is treated as ours, so a commander whose journals
    never contain ``CarrierStats`` still gets a tracked position.
    """
    if ev.get("CarrierType") == "SquadronCarrier":
        return False
    cid = ev.get("CarrierID")
    if owned_id is not None and cid is not None:
        return cid == owned_id
    return True


def journal_files() -> list[Path]:
    if not JOURNAL_DIR.exists():
        return []
    return sorted(JOURNAL_DIR.glob("Journal.*.log"))


# Events this app has no use for, but which the game writes in bulk: 35% of
# every journal line and 28% of the bytes, most of it `ShipLocker`/`Backpack`
# inventory dumps and `Music` cues. Decoding them cost most of a second on
# every reparse — and a reparse happens on every journal write while you fly —
# to build dicts nothing then looked at.
#
# **A name may only go in here if it appears nowhere else in the project.**
# The parser's own dispatch is one `if event == …` chain, but it also defers to
# the RELEVANT_EVENTS sets of the mining/carrier/combat/trading/wing/mission
# modules, and a name that turns up in any of those must not be skipped.
# `tests/test_ignored_events.py` enforces exactly that, so adding a handler for
# one of these later fails loudly instead of silently reading nothing.
IGNORED_EVENTS = frozenset({
    "Music", "Backpack", "ReservoirReplenished",
    "NavRoute", "NavRouteClear", "FSDTarget",
    "UnderAttack",
})

# ReceiveText is the bulk of it (station and NPC chatter, ~85% of all chat
# lines) but commanders' own chat feeds contacts.py, so only the NPC channel
# is skipped. The channel field is as fixed-shape as the event name.
_NPC_CHAT = '"Channel":"npc"'

# ShipLocker is written on nearly every on-foot action, but only the first full
# one after each login is read (operations_runs.py compares them).

# The event name sits in a fixed-shape field the game always writes the same
# way, so it can be read off the raw line without decoding the rest of it.
_EVENT_NAME_RE = re.compile(r'"event":"([A-Za-z_]+)"')


def iter_events(paths: Iterable[Path]):
    locker_due = False
    for p in paths:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    m = _EVENT_NAME_RE.search(line)
                    name = m.group(1) if m else None
                    skip = name in IGNORED_EVENTS or (name == "ReceiveText" and _NPC_CHAT in line)
                    if name == "LoadGame":
                        locker_due = True
                    elif name == "ShipLocker":
                        skip = not (locker_due and '"Items"' in line)
                        locker_due = locker_due and skip
                    if skip:
                        # Yield the name alone so `event_counts` still counts
                        # every line the game wrote — the tally is a diagnostic
                        # about the journals, not about what we parsed.
                        yield p.name, {"event": name}
                        continue
                    try:
                        yield p.name, json.loads(line)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue


def _lost_to_death(captured_at, deaths, sales) -> bool:
    """Was data captured at `captured_at` destroyed before it could be sold?

    Exploration data lives in the ship until you sell it to Universal
    Cartographics; blow the ship up and it is gone, and the body reverts to
    unclaimed for everyone. Only the FIRST death after the capture matters — if
    the data survived that (because a sale landed in between), no later death can
    reach it, and if it did not, everything after is moot.

    Verified against a real loss: 60 body scans and 6 DSS maps taken between a
    04:19 sale and a 06:07 crash, including maps of Thailooe YP-X e1-17 1, 3 a
    and 3 c that the app went on reporting as mapped by the commander.
    """
    if not captured_at:
        return False
    for d in deaths:
        if d <= captured_at:
            continue
        return not any(captured_at < s < d for s in sales)
    return False


def dist_from_sol(pos):
    if not pos or len(pos) != 3:
        return None
    return math.sqrt(pos[0] ** 2 + pos[1] ** 2 + pos[2] ** 2)


def clean_ring_class(raw: str | None) -> str | None:
    """'eRingClass_MetalRich' → 'Metal Rich'; None passthrough."""
    if not raw:
        return None
    s = raw.replace("eRingClass_", "")
    # Split CamelCase into words: MetalRich → Metal Rich.
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)


# Light-second in metres. Ring radii are metres in the journal; the game, EDAstro
# and every commander talk about ring width in light-seconds.
LS_METRES = 299_792_458.0


def parse_rings(ev: dict) -> list[dict]:
    """Extract ring/belt entries from a Scan event.

    → ``[{name, class, inner_rad, outer_rad, mass_mt, width}]`` (metres).

    The journal supplies ``InnerRad``/``OuterRad``/``MassMT`` on every ring of
    every ringed Scan — 648 entries in a real save, none missing — and this
    dropped all three for a long time, which is what made EDAstro's **Wide Ring**
    uncomputable. ``width`` is the derived Outer − Inner, since that is the number
    anyone actually quotes.

    Belt Clusters (asteroid belts) and true rings both appear here; telling them
    apart is the caller's job (see rarity_detectors, which must test the class
    **and** the name — a belt's class is an ordinary composition and only its
    "… A Belt" name gives it away).
    """
    out = []
    for r in ev.get("Rings") or []:
        inner, outer = r.get("InnerRad"), r.get("OuterRad")
        width = (outer - inner) if (inner is not None and outer is not None) else None
        out.append({
            "name": r.get("Name"),
            "class": clean_ring_class(r.get("RingClass")),
            "inner_rad": inner,
            "outer_rad": outer,
            "mass_mt": r.get("MassMT"),
            "width": width,
        })
    return out


def clean_signal_label(raw: str | None) -> str | None:
    """'$SAA_SignalType_Thargoid;' → 'Thargoid'; passthrough for plain labels."""
    if not raw:
        return None
    return raw.replace("$SAA_SignalType_", "").replace(";", "").strip() or None


# The game upper-cases these names after inserting the entity, so its own
# journals read "Impact Site [Threat&NBSP;1]" — which html.unescape won't touch.
_NBSP_RE = re.compile(r"&nbsp;|\u00a0", re.IGNORECASE)


def clean_place_label(raw: str | None) -> str | None:
    """'Impact Site [Threat&NBSP;1]' → 'Impact Site [Threat 1]'."""
    if not raw:
        return None
    return _NBSP_RE.sub(" ", raw).strip() or None


# Raw material grades (confirmed by the author, 2026): 1=Very Common, 2=Common,
# 3=Standard, 4=Rare. Raw materials cap at Grade 4 — there is no Grade 5 raw
# material (that's Encoded/Manufactured materials, a separate pool). The
# rest of this codebase used to call the rarest raw tier "G5" colloquially
# (matching community habit); fixed to "G4" throughout (2026) since the
# in-app label should say what's actually true, not repeat the mistake.
# Exactly 7 elements per grade, one per trade category (1-7) — the game's own
# structure, not a coincidence.
RAW_MATERIAL_GRADES = {
    "carbon": 1, "iron": 1, "lead": 1, "nickel": 1, "phosphorus": 1,
    "rhenium": 1, "sulphur": 1,
    "arsenic": 2, "chromium": 2, "germanium": 2, "manganese": 2,
    "vanadium": 2, "zinc": 2, "zirconium": 2,
    "boron": 3, "cadmium": 3, "mercury": 3, "molybdenum": 3, "niobium": 3,
    "tin": 3, "tungsten": 3,
    "antimony": 4, "polonium": 4, "ruthenium": 4, "selenium": 4,
    "technetium": 4, "tellurium": 4, "yttrium": 4,
}


def material_grade(name: str | None) -> int | None:
    return RAW_MATERIAL_GRADES.get((name or "").strip().lower())


# "Reactive" surface organisms — Fungal Life you both scan (Genus in a
# SAASignalsFound/FSSBodySignals Genuses[] entry, same as any exobiology) AND
# shoot with the SRV for raw materials. Correcting an earlier assumption in
# this file: these are BIOLOGICAL genera, not geological codex fires — Brain
# Tree's own in-game HUD category is Biology (canonn map: hud_category=Biology,
# sub_class=Brain+Tree), and community reporting is explicit that "brain trees
# are a type of biological signal". They read off `genera_present`
# (Genus_Localised), never off `geological_signals`.
#
# Brain Tree and Crystalline Shards additionally *guarantee* a Grade 4 raw
# material (canon.py tags both "G4"; Bark Mound/Amphora Plant do not — their
# yield follows the body's composition like any other raw-material harvest).
_HARVESTABLE_GENUS_HINTS = ("brain tree", "crystalline shard", "bark mound", "amphora plant")
_G4_GENUS_HINTS = ("brain tree", "crystalline shard")


def harvestable_genus(name: str | None) -> bool:
    low = (name or "").lower()
    return any(h in low for h in _HARVESTABLE_GENUS_HINTS)


def is_g4_genus(name: str | None) -> bool:
    low = (name or "").lower()
    return any(h in low for h in _G4_GENUS_HINTS)


def classify_surface_poi(raw: str | None):
    """Map a Touchdown/Liftoff ``NearestDestination`` scene id to (kind, default
    label). Returns None for player ships/carriers (their names aren't '$'-scene
    ids) and for bare body names, so only real ground POI are recorded."""
    if not raw or not raw.startswith("$"):
        return None
    low = raw.lower()
    if "wreckage_ua" in low or "unknownprobe" in low or "unknownartefact" in low:
        return ("thargoid", "Non-human signature")
    if "ancient" in low or "guardian" in low:
        return ("guardian", "Guardian structure")
    if "fixed_event_life" in low:
        return ("phenomena", "Notable stellar phenomena")
    if "trap" in low:
        return ("thargoid", "Thargoid trap site")
    if "crashed" in low or "wreckage" in low:
        return ("site", "Wreckage / crash site")
    return None


def apply_body_signals(b: dict, sigs, genuses) -> None:
    """Fold a SAASignalsFound / FSSBodySignals ``Signals[]`` + ``Genuses[]`` into a
    body record: biological / geological / planetary-mining-location counts, and
    every *other* surface signal type (Thargoid, Guardian, Human, …) kept in
    ``other_signals`` so non-human body signatures surface even when you only
    FSS'd the body (no DSS map yet)."""
    for sig in sigs or []:
        kind = sig.get("Type", "") + sig.get("Type_Localised", "")
        count = sig.get("Count", 0)
        if "Biolog" in kind:
            b["biological_count"] = max(b["biological_count"], count)
        elif "Geolog" in kind:
            b["geological_count"] = max(b["geological_count"], count)
        elif sig.get("Type") == "$PlanetaryMiningLocation_Name;":
            b["mining_location_count"] = max(b["mining_location_count"], count)
        else:
            label = sig.get("Type_Localised") or clean_signal_label(sig.get("Type"))
            if label:
                b["other_signals"][label] = max(b["other_signals"].get(label, 0), count)
    genera = [g.get("Genus_Localised") or g.get("Genus") for g in (genuses or [])]
    if genera:
        b["genera_present"] = genera


def note_system_state(rec: dict, ev: dict) -> None:
    """Copy the arrival event's economy / allegiance / government onto the
    system record — latest wins, journal order is time order."""
    if ev.get("SystemEconomy") is not None:
        rec["economy_raw"] = ev["SystemEconomy"]
        rec["economy"] = ev.get("SystemEconomy_Localised") or ev["SystemEconomy"]
    if "SystemAllegiance" in ev:
        rec["allegiance"] = ev.get("SystemAllegiance") or None
    if ev.get("SystemGovernment") is not None:
        rec["government"] = ev.get("SystemGovernment_Localised") or ev["SystemGovernment"]
    if ev.get("SystemSecurity") is not None:
        rec["security"] = ev.get("SystemSecurity_Localised") or ev["SystemSecurity"]


SAME_PLACE_DEG = 0.02       # finds of one kind this close on one body are one place


def note_place(rec: dict, kind: str, name: str | None, ev: dict) -> None:
    """Somewhere on the ground the game gave coordinates for: a settlement you
    came near, or something you logged in the codex while standing at it."""
    lat, lon, body_id = ev.get("Latitude"), ev.get("Longitude"), ev.get("BodyID")
    # A building site is renamed once it is built.
    if not name or name.startswith(("$", "Planetary Construction Site")) or lat is None or lon is None or body_id is None:
        return
    if not any(p["body_id"] == body_id and p["name"] == name and p["kind"] == kind and (
            kind == "settlement" or (abs(p["lat"] - lat) < SAME_PLACE_DEG and abs(p["lon"] - lon) < SAME_PLACE_DEG))
            for p in rec["places"]):
        rec["places"].append({"kind": kind, "name": name, "body_id": body_id, "lat": lat, "lon": lon})


# What a codex entry with coordinates is, by its subcategory.
CODEX_PLACES = {"Organic structures": "biology", "Geology and anomalies": "geology", "Guardian objects": "guardian"}


def note_station(rec: dict, ev: dict) -> None:
    """Remember a station you docked at, latest dock wins. Not carriers and megaships,
    which move, nor construction sites, which turn into something else."""
    kind = ev.get("StationType") or ""
    if ev.get("MarketID") is None or not ev.get("StationName") or kind in colonisation_events.NOT_BUILT_TYPES \
            or ev["StationName"].startswith("$"):
        return
    rec["stations"][ev["MarketID"]] = {
        "name": ev["StationName"], "type": kind, "distance_ls": ev.get("DistFromStarLS"),
        "economy": ev.get("StationEconomy_Localised"), "pads": colonisation_events._pads(ev.get("LandingPads"))}


def blank_record(name: str, addr: int | None = None) -> dict:
    """A fresh per-system record with all fields defaulted."""
    return {
        "name": name,
        "system_address": addr,
        "star_pos": None,
        "dist_from_sol": None,
        "visits": 0,
        "first_seen": None,
        "last_seen": None,
        "honked": False,
        # Journal-reported inhabited population. 0 / None = uninhabited.
        # An inhabited system is fully charted by definition, which is why
        # the unhonked anomaly ignores them — see _unhonked_pass.
        "population": 0,
        # Latest economy / allegiance / government the game reported on
        # arrival (FSDJump / Location). An unclaimed system reads "None"
        # economy and no allegiance; a new colony reads "$economy_Colony;".
        "economy": None,
        "economy_raw": None,
        "allegiance": None,
        "government": None,
        "security": None,
        "stations": {},          # market id -> a station you docked at (note_station)
        "region": None,          # galactic region (regions.py)
        "fully_fss": False,
        "fss_progress": 0.0,
        # The Progress the HONK itself reported. Distinct from fss_progress,
        # which FSSAllBodiesFound also drives to 1.0 — that conflates "I finished
        # the survey just now" with "it was already finished when I arrived".
        # honk_progress == 1.0 means the game already had you down as having
        # surveyed every body BEFORE this honk: prior work, done in a session
        # these journals may not cover.
        "honk_progress": 0.0,
        "body_count": 0,
        "scanned_bodies": [],
        "star_types": [],
        "rare_planets": [],
        "neutron_count": 0,
        "black_hole_count": 0,
        "earthlike_count": 0,
        "ammonia_count": 0,
        "codex": [],
        "signals": [],
        "unresolved_uss": 0,
        "investigated_uss": [],  # [{uss_type, label, threat, timestamp}] — interesting USS actually dropped into (Thargoid/Guardian/anomaly)
        "alien_materials": [],   # [{name, label, kind, count, timestamp}] — Thargoid/Guardian mats collected = surface non-human site (only trace of it)
        "barycentres": [],
        "places": [],        # with coordinates: [{kind, name, body_id, lat, lon}], see note_place
        "surface_pois": [],  # landed non-human/Guardian/phenomena sites: {body, lat, lon, label, kind}
        "visited_landmarks": [],  # curated waypoints dropped into but not landed at: {category, label, timestamp}
        "bodies": {},  # body_id -> per-body roll-up (biology, mapping, etc.)
        "missed_biology_count": 0,
        "bio_total": 0,
        "bio_analysed": 0,
        "first_discovery": None,  # True/False/None — None = pre-Odyssey or no FSDJump captured
        "manually_resolved": False,
        "resolution": None,  # {fully_fss, fully_mapped, note, set_at} when override is set
        "in_journals": False,      # True once any journal event references this system
        "in_visited_cache": False, # True if present in the recovered VisitedStarsCache export
        "cache_only": False,       # visited (per cache) but no journal coverage at all
        "generated_name": False,   # name was procedurally generated from id64 (lost id), not confirmed
        "ha_likely": False,        # name is a hand-authored-region best-guess, unverified
        "in_dump": None,           # True/False: id64 is/isn't in id64_names.json; None = no such file, so unknown
    }


def _load_visited_csv() -> dict[int, dict]:
    """Read the legacy VisitedStarsCache CSV export, keyed by SystemAddress.

    Kept as a secondary source: it carries human-readable names for older
    visits, and any rows unique to it are "lost ids" — systems visited but
    never uploaded, so a server-side resync of the .dat would drop them. We
    union rather than replace so those survive."""
    by_addr: dict[int, dict] = {}
    if not VISITED_CSV.exists():
        return by_addr
    try:
        with open(VISITED_CSV, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                name = (row.get("SystemName") or "").strip()
                try:
                    addr = int(row["SystemAddress"]) if row.get("SystemAddress") else None
                except (ValueError, TypeError):
                    addr = None
                if addr is None:
                    continue
                pos = None
                try:
                    if row.get("X") not in (None, ""):
                        pos = [float(row["X"]), float(row["Y"]), float(row["Z"])]
                except (ValueError, TypeError):
                    pos = None
                by_addr[addr] = {"name": name or None, "star_pos": pos}
    except OSError:
        return by_addr
    return by_addr


def _load_id64_names() -> dict[int, str]:
    """id64 -> real system name, from the local Spansh-harvested map (if present)."""
    if not ID64_NAMES.exists():
        return {}
    try:
        raw = json.loads(ID64_NAMES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {int(k): v for k, v in raw.items()}


def load_visited_cache() -> list[dict]:
    """The commander's full visit history as {name, system_address, star_pos}.

    Primary source is the game's binary ``VisitedStarsCache.dat`` (every system
    Frontier's servers know he's visited); the legacy CSV is unioned in for
    names and lost-id systems. Names for journal-less historical visits are
    recovered from the local id64->name map. Coordinates are decoded offline
    from the id64 for every system that lacks them, so the whole trail —
    including historical visits the journals never covered — can be mapped and
    distance-scored without any network calls."""
    csv_by_addr = _load_visited_csv()
    names_by_addr = _load_id64_names()

    dat_path = id64.find_visited_cache()
    dat_addrs: list[int] = []
    if dat_path is not None:
        try:
            dat_addrs = id64.read_visited_stars_cache(dat_path)
        except (OSError, ValueError):
            dat_addrs = []

    # Union of every visited SystemAddress from both sources.
    all_addrs = set(dat_addrs) | set(csv_by_addr)

    out: list[dict] = []
    for addr in all_addrs:
        meta = csv_by_addr.get(addr, {})
        name = meta.get("name") or names_by_addr.get(addr)
        pos = meta.get("star_pos")
        generated = False
        ha_likely = False
        if pos is None:
            # No stored coords (the CSV never had them) — decode from the id64.
            pos = list(id64.decode_coords(addr))
        if not name:
            # Truly lost id: visited but never uploaded, so no name in any dump.
            # Generate it offline from the id64. Confident procedural names first
            # (the safe gate); for hand-authored regions the gate refuses, so we
            # fall back to the region-override name marked *unverified*.
            gen = procgen.generate_name(addr)
            if gen:
                name, generated = gen, True
            else:
                likely = procgen.likely_ha_name(addr)
                if likely:
                    name, ha_likely = likely, True
                else:
                    name = f"[unmapped {addr}]"
        out.append({"name": name, "system_address": addr, "star_pos": pos,
                    "generated_name": generated, "ha_likely": ha_likely})
    return out


def merge_visited_cache(systems: dict) -> int:
    """Fold the recovered visited-systems export into the parsed systems map.

    For systems already known from journals: just flag them as cache-confirmed
    and backfill coords if the journal didn't carry StarPos. For systems the
    journals never saw: create a location-only stub (cache_only) so they still
    appear on the galaxy map, in the visited count, in location-based scoring,
    and as a 'visited' badge in the sweep cross-reference. Returns the number
    of brand-new (cache_only) systems added."""
    added = 0
    # Index existing systems by id64 so a cache entry whose real system is
    # already known under a catalogue/journal name merges in, rather than
    # spawning a phantom under a generated name. (The cache's generated
    # "Jastreb Sector HC-L a8-3" is really the journal's "WISE 0855-0714" —
    # same id64. Merging by name alone created a duplicate ghost.)
    by_addr = {rec["system_address"]: nm for nm, rec in systems.items()
               if rec.get("system_address")}
    for entry in load_visited_cache():
        name = entry["name"]
        addr = entry["system_address"]
        rec = systems.get(name)
        if rec is None and addr is not None and addr in by_addr:
            rec = systems[by_addr[addr]]  # same id64, already known under another name
        if rec is None:
            rec = blank_record(name, addr)
            rec["cache_only"] = True
            systems[name] = rec
            if addr is not None:
                by_addr[addr] = name
            added += 1
        rec["in_visited_cache"] = True
        # Only stamp the generated/likely flags onto a record that actually uses
        # the generated name — never mislabel a real journal/catalogue system.
        #
        # And never onto a system the journals name themselves: an FSDJump is
        # ground truth, so if we've been there the name is confirmed even when
        # our offline guess agreed with it. (Without this, a *correct* guess for
        # a system he later flew to stayed branded "likely" forever, because the
        # guessed name matched the real one and passed the name check above.)
        if rec["name"] == name and not rec.get("visits", 0):
            if entry.get("generated_name"):
                rec["generated_name"] = True
            if entry.get("ha_likely"):
                rec["ha_likely"] = True
        if addr and not rec["system_address"]:
            rec["system_address"] = addr
        if entry["star_pos"] and not rec["star_pos"]:
            rec["star_pos"] = entry["star_pos"]
            rec["dist_from_sol"] = dist_from_sol(entry["star_pos"])
    return added


def unhonked_anomalies(systems: dict, passed_through: dict) -> list[dict]:
    """One anomaly per system you flew through without surveying — where that
    is actually worth telling you about.

    Two filters, both from real complaints about noise:

    **Inhabited systems are excluded.** A system with a population is charted,
    stations and all; honking adds nothing you or anybody else lacks, and no
    first-discovery credit is possible. These are the systems you cross on trade
    and engineering runs — Lave, Zaonce, Shinrarta, Deciat — so they generate the
    most departures and the least value. `Population` comes straight from
    `FSDJump`, so this is the game's own answer, not a guess.

    **One row per system, not per transit.** The old inline emit fired on every
    departure, so a commuter route reported the same system eight times. The
    count is kept and shown instead.

    In a real save this cut 225 rows to 116 — 60 duplicates and 49 inhabited.
    """
    out = []
    for name, (transits, ts) in passed_through.items():
        rec = systems.get(name)
        if not rec or rec.get("honked"):
            continue
        if (rec.get("population") or 0) > 0:
            continue
        detail = "Jumped in and out without an FSS discovery scan."
        if transits > 1:
            detail += f" Passed through {transits} times."
        out.append({"type": "unhonked", "system": name,
                    "timestamp": ts, "detail": detail})
    return out


# Green codex EntryID -> the journal planet_class it corresponds to. Note 1200402:
# the game files an AMMONIA-based-life green giant under the water-based-life
# entry (a bug live since Dec 2018), so that id means ammonia here.
GREEN_ENTRY_CLASS = {
    1200102: "water giant",
    1200302: "gas giant with ammonia based life",
    1200402: "gas giant with ammonia based life",
    1200502: "sudarsky class i gas giant",
    1200602: "sudarsky class ii gas giant",
    1200702: "sudarsky class iii gas giant",
    1200802: "sudarsky class iv gas giant",
    1200902: "sudarsky class v gas giant",
}


def mark_green_giant(rec: dict) -> None:
    """Name *which* body is the green one, where the data allows it.

    The codex entry never says. Its ``BodyID`` is 0 — the arrival star — so all
    it tells you is the system and the class. But the class is enough whenever
    the system holds exactly **one** gas giant of that class: then the green one
    is identified by elimination, with no guessing.

    Blu Thua IS-B c13-6 is the worked example — codex says Green Class II, and
    there is precisely one Sudarsky class II giant in the system, so body 2 is
    the green one and System Info can say so.

    Where several bodies share the class, each is flagged ``green_candidate``
    instead: the green one is one of them and the journal cannot narrow it
    further. Nothing is ever marked green on a hunch.
    """
    classes = {GREEN_ENTRY_CLASS.get(e.get("entry_id"))
               for e in (rec.get("codex") or [])}
    classes.discard(None)
    if not classes:
        return
    for want in classes:
        matches = [b for b in (rec.get("bodies") or {}).values()
                   if (b.get("planet_class") or "").lower() == want]
        if len(matches) == 1:
            matches[0]["green_giant"] = True
        else:
            for b in matches:
                b["green_candidate"] = True


def survey_anomaly(name: str, rec: dict, resolved_fss: bool = False):
    """Classify a honked-but-unfinished system, or None if there's nothing to say.

    Two outcomes that look identical in the record and mean opposite things:

    ``pre_log_survey`` — ``FSSDiscoveryScan.Progress`` is the game's
    PER-COMMANDER survey record and it persists across sessions, so
    ``honk_progress == 1.0`` means every body was already surveyed *before you
    arrived* — in practice, in a session predating the journals. The game
    re-emits nothing for work already done: the entire visit produces
    ``StartJump``, ``FSDJump``, ``FSSDiscoveryScan`` and not one ``Scan``, not
    even the arrival star's auto-scan (verified in-game). So nothing is
    outstanding and revisiting recovers no data.

    ``partial_fss`` — genuine unfinished work.

    Reporting the first as the second turns a closed system into a to-do item.
    In a real save that was 94 of 163 such anomalies, so the work-list was mostly
    false. sweep.py already drew this distinction as ``pre_log_survey``; the
    anomaly pass did not, which is the drift duplicated status logic invites.
    """
    if not (rec.get("honked") and not rec.get("fully_fss")
            and not resolved_fss and (rec.get("body_count") or 0) > 0):
        return None

    if (rec.get("honk_progress") or 0) >= 1.0:
        return {
            "type": "pre_log_survey",
            "system": name,
            "timestamp": rec.get("last_seen"),
            "detail": (
                f"You had already surveyed all {rec['body_count']} bodies before your "
                f"journals began — the honk reported 100% and the game re-emitted "
                f"nothing. Nothing outstanding; revisiting recovers no data."
            ),
        }

    scanned = len(rec.get("scanned_bodies") or [])
    progress_pct = int(round((rec.get("fss_progress") or 0) * 100))
    if scanned == 0:
        detail = (f"Discovery scan saw {rec['body_count']} bodies "
                  f"({progress_pct}% surveyed) but none were individually identified via FSS.")
    else:
        detail = (f"Discovery scan {progress_pct}% — only "
                  f"{scanned}/{rec['body_count']} bodies individually identified.")
    return {"type": "partial_fss", "system": name,
            "timestamp": rec.get("last_seen"), "detail": detail}


# Vehicle types that ride in a ship-launched-vessel (fighter) hangar rather
# than a planetary vehicle hangar. The Nomad is one: it launches through
# LaunchFighter and docks back as DockSRV "lander01" (seen in real journals).
_FIGHTER_HANGAR_TYPES = {"lander01"}
_VEHICLE_SEEN = {"LaunchSRV": "launched", "LaunchFighter": "launched", "DockSRV": "docked",
                 "DockFighter": "docked", "RestockVehicle": "restocked"}
_NOT_A_MOTHERSHIP = {"lander01", "mev_rhino", "testbuggy", "combat_multicrew_srv_01"}


def _is_mothership(ship_type) -> bool:
    """True for a real ship — not an SRV, Nomad, fighter, suit or taxi, all of
    which write their own Loadout/LoadGame while you're in them."""
    t = (ship_type or "").lower()
    if not t or t in _NOT_A_MOTHERSHIP:
        return False
    return not any(k in t for k in ("suit", "taxi", "fighter"))


def _hangar_kind_for_vehicle(vtype) -> str:
    t = (vtype or "").lower()
    return "fighter" if t in _FIGHTER_HANGAR_TYPES or "fighter" in t else "planetary"


def hangar_kind_for_module(item) -> str | None:
    """Which hangar a Loadout module is, from its internal item name."""
    t = (item or "").lower()
    if "fighterbay" in t:
        return "fighter"
    if "buggybay" in t:
        return "planetary"
    return None


def _hangar_signature(loadout_event, kind=None) -> list:
    """The ship's hangar modules (of one kind, if given), order-free."""
    return sorted(m.get("Item", "").lower() for m in loadout_event.get("Modules") or []
                  if hangar_kind_for_module(m.get("Item")) and
                  (kind is None or hangar_kind_for_module(m.get("Item")) == kind))


def finish_ship_vehicles(ship_vehicles, ship_loadouts, vehicle_bay_types) -> dict:
    """Keep only evidence that still describes the ship as it's fitted now.

    Dropped when the ship no longer has that kind of hangar, or when its
    hangars of that kind changed after the vehicle was seen (a refit can mean a
    different vehicle). A LaunchFighter's hull is resolved from the ID map;
    one that can't be resolved stays typeless rather than guessed.
    """
    out = {}
    for sid, kinds in ship_vehicles.items():
        lo = ship_loadouts.get(sid)
        if not lo:
            continue
        kept = {}
        for kind, v in kinds.items():
            now = _hangar_signature(lo["raw"], kind)
            if not now or v.get("bays") != now:
                continue
            v = dict(v)
            v.pop("bays", None)
            if not v.get("type") and v.get("id") is not None:
                known = vehicle_bay_types.get(v["id"]) or {}
                v["type"], v["type_name"] = known.get("type"), known.get("type_name")
            kept[kind] = v
        if kept:
            out[sid] = kept
    return out


def reconcile_fleet(fleet, fleet_ts, fleet_system, shipyard_swaps, ship_index):
    """Bring a StoredShips snapshot up to date with the swaps that postdate it.

    StoredShips lists only what's *in storage* — never the ship you're sat in —
    and it's only emitted when you open a shipyard. So the snapshot goes stale the
    moment you swap seats and fly off: the ship you parked stays invisible, and
    the one you're flying lingers as though still stored. Replaying every later
    ShipyardSwap fixes both halves — board a ship and it leaves storage, park one
    and it rejoins — using `ship_index` (every ship ever seen in a snapshot) to
    recover the name/value the swap event itself doesn't carry.

    Returns the reconciled list, or `fleet` untouched when there's no snapshot."""
    if fleet is None:
        return None
    by_id = {s["ship_id"]: s for s in fleet}
    for sw in sorted(shipyard_swaps, key=lambda s: s["ts"]):
        if sw["ts"] <= (fleet_ts or ""):
            continue
        by_id.pop(sw["new_id"], None)
        old_id = sw["old_id"]
        if old_id is None or old_id in by_id:
            continue
        known = ship_index.get(old_id) or {}
        ship_type = known.get("type") or sw["old_type"]
        by_id[old_id] = {
            **known,
            "ship_id": old_id,
            "type": ship_type,
            "type_name": known.get("type_name") or ship_display_name(ship_type),
            "system": sw["system"] or fleet_system,
            "in_transit": False,
        }
    return list(by_id.values())


def parse_all():
    """Walk every journal, build the in-memory model."""
    systems: dict[str, dict] = {}
    jumps: list[dict] = []
    # "My own unfinished business" — unhonked systems, genuinely partial FSS
    # surveys, and unresolved USS. Distinct from Leftovers' claims.py sense
    # (someone *else's* unclaimed credit): this is your own to-do list, same
    # tab, different lens (see /api/leftovers' "mine" mode).
    survey_gaps: list[dict] = []
    codex_entries: list[dict] = []
    landings: defaultdict[str, list[dict]] = defaultdict(list)
    parked = None       # (system address, landing) from touching down until you take off yourself
    sessions: list[dict] = []
    raw_event_counts: dict[str, int] = defaultdict(int)

    commander = None
    last_jumped_system = None
    # {system: (transits, last_timestamp)} for the unhonked post-pass.
    passed_through: dict = {}
    credits = None                 # latest LoadGame balance
    statistics: dict | None = None # latest Statistics dump (lifetime totals)
    stats_ts = None
    ship: dict | None = None       # latest Loadout (current ship)
    ship_ts = None
    ship_modules: list | None = None   # latest Loadout's fitted (non-cosmetic) modules
    ship_loadouts: dict = {}       # ShipID -> {"modules": [...], "ts": ...} — every ship
                                    # that's ever produced a Loadout event, not just the
                                    # current one, so a stored ship can show full Gear too
    fleet: list | None = None      # latest StoredShips snapshot
    fleet_ts = None
    fleet_system = None            # system that snapshot was taken in
    ship_index: dict = {}          # ShipID -> last-known {name, value, hot, type} from any
                                    # snapshot, so a ship that has since left storage can
                                    # still be described when it's put back
    shipyard_swaps: list = []      # ShipyardSwap events, replayed onto the snapshot below
    srv: dict | None = None        # latest LaunchSRV (current buggy)
    fighter: dict | None = None    # latest LaunchFighter (current SLF loadout)
    vehicle_bay_types: dict = {}   # bay ID -> {"type", "type_name"} from RestockVehicle
    # Per-ship hangar evidence: ShipID -> {"planetary"|"fighter": {...}}. See
    # the vehicle block in the loop and the end-of-parse pass for the rules.
    ship_vehicles: dict = {}
    module_localised: dict = {}    # internal item -> the journal's *_Localised name
    mothership_id = None           # the ship you're in (not an SRV, fighter or suit)
    death_records: list = []       # {timestamp, system, ship, killer} — see deaths below
    ranks: dict = {}               # Combat/Trade/Explore/Exobiologist/… indices
    rank_progress: dict = {}       # % toward next rank
    community_goals: dict = {}     # CGID -> merged Join/progress-snapshot/Reward info
    sales: list = []               # {timestamp, kind, earnings} — exploration/organic turn-ins
    organic_analyses: list = []    # {timestamp, system, genus, species} — every completed
                                    # (Analyse) bio scan, in order, for the unsold-value tally
    sold_systems: dict[str, str] = {}  # system name -> latest exploration-data sale timestamp
    sold_events: dict[str, list[str]] = {}   # system name -> every sale timestamp
    deaths: list[str] = []                   # every Died event, in order
    # Dying destroys exploration data you have not sold. Both lists are
    # needed rather than just the latest sale: "was it banked" is a question
    # about the window between a scan and the next death, and the latest
    # sale may be on the far side of that death.
    carrier: dict = {}             # your fleet carrier's latest known position + name
    owned_carrier_id = None        # from CarrierStats — which carrier is actually yours
    awaiting_fss_for: dict[str, dict] = {}  # system -> jump_event_ref
    awaiting_signals: dict[str, list] = defaultdict(list)  # system -> [USS events]
    # id64 -> signals, resolved to system names after every event is read.
    pending_signals: dict[int, list] = defaultdict(list)
    # system name -> USS drops, applied after signals are resolved.
    uss_drops: dict[str, int] = defaultdict(int)
    carrier_finance_records: list[dict] = []  # balance snapshots + the few attributable
                                   # money events (see carrier_finance.py)
    carrier_log_records: list[dict] = []   # normalised carrier position/request records,
                                   # own-carrier filtered later (see carrier_log.py)
    carrier_fuel_records: list[dict] = []  # normalised tritium ledger records, in
                                   # journal order — folded on demand against the
                                   # commander's baseline (see carrier_fuel.py)
    mining_raw: list[dict] = []    # raw ProspectedAsteroid/MiningRefined/… events, each
                                    # enriched with _system/_ring below, handed to
                                    # mining_events.parse_events() once after the loop
    last_ring = None               # the planetary ring you're currently dropped into.
                                    # No mining event names a location — SupercruiseExit
                                    # with BodyType "PlanetaryRing" is the only journal
                                    # statement that you're *in* a ring, and supercruising
                                    # or jumping away is the only statement that you left.
    last_body = None                # the landable body your ship last approached — the
                                    # Rhino SRV's equivalent of last_ring, since surface
                                    # mining never sets a ring. ApproachBody/LeaveBody are
                                    # the only statements of "you're near this body".
    rhino_deployed = False          # True between a mev_rhino LaunchSRV and its DockSRV.
                                    # MaterialCollected fires constantly for on-foot loot
                                    # too, so it's only forwarded to mining_raw while this
                                    # is set — see mining_events.RHINO_SRV_TYPE.
    ship_cargo_count = None            # tons in the ship's hold per its last Cargo event
                                        # (Vessel "Ship"); None until one is seen. Stamped
                                        # onto each death as cargo_aboard.
    cargo_transfers: list[dict] = []   # {timestamp, commodity, count, direction} per
                                        # CargoTransfer line: where mined ore sits (aboard
                                        # vs carrier), so a death loses only what was aboard
                                        # — see mining_sessions.py FOLLOWING THE ORE OUT
    market_sell_raw: list[dict] = []   # raw MarketSell events, for mining's
                                        # sale cross-reference (see mining_events.SALE_EVENTS)
    hotspot_raw: list[dict] = []   # raw SAASignalsFound events, for mining's ring-hotspot
                                    # log (see mining_events.HOTSPOT_EVENTS) — a passive tee,
                                    # doesn't affect the planetary bio/geo handling below
    combat_raw: list[dict] = []    # raw Bounty/FactionKillBond/PVPKill/Interdicted/
                                    # Interdiction/CommitCrime events, handed to
                                    # combat_events.parse_events() once, after the loop
    crime_scans = crime_events.ScanBook(ship_display_name)  # latest ShipTargeted per pilot,
                                    # so each CommitCrime can say who the victim was
    crime_context_raw: list[dict] = []   # confirms, payoffs, exits, docks — see
                                    # crime_events.CONTEXT_EVENTS
    faction_snapshots: list[dict] = []   # Factions[] off every jump/login, filtered
                                    # to the factions you've wronged after the loop
    crime_place: dict = {}          # the settlement you last approached, for CommitCrime;
                                    # cleared once you leave the body
    combat_site: dict = {}          # the last supercruise drop in this system ({name, type,
                                    # since}), for placing combat events; cleared on leaving
    combat_ship: dict = {}          # the ship you're flying ({type, name}), off Loadout/LoadGame
    on_foot = False                 # between Disembark and Embark (or an on-foot login): the
                                    # last Loadout ship is parked, not flown
    suit_raw: list[dict] = []      # raw SuitLoadout/SwitchSuitLoadout/Buy·Sell·Upgrade
                                    # (Suit|Weapon) events, handed to suit_events once,
                                    # after the loop
    trading_raw: list[dict] = []   # raw MarketBuy/MarketSell events (each enriched with
                                    # _system below), handed to trading_events.parse_events()
    wing_raw: list[dict] = []      # raw WingAdd/WingInvite/WingJoin/WingLeave events
    operation_runs = operations_runs.Tracker()
    contact_book = contacts.Tracker(ship_display_name)  # other CMDRs: friends
                                    # list, scans, chat, PvP, carrier sightings
    mission_raw: list[dict] = []   # raw MissionAccepted/Completed/Failed/Abandoned events
                                    # (each enriched with _system below)
    operations_raw: list[dict] = []  # raw SupercruiseDestinationDrop/Docked events at an
                                      # "Operations" site (each enriched with _system below)
    bonds = bond_ledger.Ledger()
    factions_seen = faction_watch.Watch()
    faction_deeds = faction_work.Tracker()
    pledge = powerplay.Tracker()
    login = {"commander": None, "squadron": None}      # who is playing, by the journals alone
    cz_raw: list[dict] = []        # raw drop/leave/bond/Statistics events for
                                    # conflict_zones.parse_events() (each enriched with _system)
    shutdown_times: list[str] = []  # Shutdown event timestamps — wing_scoring uses these
                                     # to tell "you logged off" from "still unresolved"
    market_id_to_station: dict[int, str] = {}  # from Market events — MarketBuy/MarketSell
                                                # only carry a MarketID, never a station name
    docked_station: str | None = None  # where you're docked right now (Docked /
                                        # Location-while-docked, cleared on Undocked).
                                        # RedeemVoucher and the Mission* events carry
                                        # neither a station nor a MarketID, so this is
                                        # the only way to place them at a CG's market.
    voucher_log: list[dict] = []   # RedeemVoucher cash-ins, placed by docked_station
    docked_at: dict | None = None  # {market_id, station, system, system_address} of the
                                    # current dock — the Colonisation* depot events carry
                                    # only a MarketID
    colonisation_raw: list[dict] = []  # raw Colonisation* events (tagged with _dock /
                                        # _system), for colonisation_events.parse_events()
    colonisation_stock_log = colonisation_stock.StockLog()  # carrier moves + newest ship hold / CarrierStats
                                              # (colonisation_stock.append keeps it small)

    def system_record(name: str, addr: int | None = None) -> dict:
        rec = systems.get(name)
        if rec is None:
            rec = blank_record(name, addr)
            systems[name] = rec
        rec["in_journals"] = True
        if addr and not rec["system_address"]:
            rec["system_address"] = addr
        return rec

    def body_record(rec: dict, body_id, body_name=None) -> dict | None:
        if body_id is None:
            return None
        b = rec["bodies"].get(body_id)
        if b is None:
            b = {
                "id": body_id,
                "name": body_name,
                "star_type": None,
                "planet_class": None,
                "biological_count": 0,
                "geological_count": 0,
                # FSS/DSS (SAASignalsFound) only ever gives a geological *count* —
                # unlike biology it carries no Genuses breakdown, so the specific
                # type (Ice Fumarole, Gas Vent, Brain Tree, Crystalline Shards, …)
                # is unknown until a CodexEntry fires from surface proximity.
                # name -> {"category", "rare_g4"}. rare_g4 = Brain Tree / Crystalline
                # Shards, the two geological types known to yield Grade 4 raw materials.
                "geological_signals": {},
                "other_signals": {},  # non-bio/geo surface signals: Thargoid/Guardian/Human/…
                "genera_present": [],
                "mapped": False,          # you completed a DSS surface map
                "mapped_at": None,        # …when, for the death check below
                "scan_latest": None,      # most recent Scan (scanned_at is the earliest)
                "scan_lost": False,       # scanned, then died before selling it
                "map_lost": False,        # mapped, then died before selling it
                # Each of these is a SEPARATE Universal Cartographics claim with
                # its own bonus: first to scan, first to map, first footfall.
                "was_discovered": None,   # False = you were first to scan it
                "was_mapped": None,       # False = you were first to map it
                "footfall": False,        # you disembarked on the surface
                "scanned_at": None,       # first Scan timestamp — compared against
                                          # sale times to tell sold from unsold
                "sold": False,            # this system's data was sold after the scan
                "distance_ls": None,
                "terraform": None,
                "landable": None,
                "atmosphere": None,
                # Kept for the helium detectors: every gas giant is mostly
                # hydrogen and helium, and the fraction is the only way to see a
                # giant sitting just under the class boundary.
                "atmosphere_composition": None,
                "volcanism": None,
                # [{"name", "percent"}], sorted richest-first. Known exactly from
                # the Scan event — no DSS, no landing. This is what any geological
                # structure or harvestable organism on the body will yield.
                "materials": [],
                "gravity": None,          # m/s² (÷9.81 for g)
                "temperature": None,      # K
                "surface_pressure": None, # Pascals — journal's SurfacePressure
                "mass_em": None,          # Earth masses (planets) / solar (stars)
                "radius": None,           # metres
                "rings": [],              # [{name, class}] — ring/belt systems
                # Journal's Scan.ReserveLevel — Pristine/Major/Common/Low/Depleted.
                # Only present when the body has rings; None everywhere else.
                "reserve_level": None,
                # DSS-probed "Planetary Mining Location" count (SAASignalsFound's
                # "$PlanetaryMiningLocation_Name;" pseudo-signal) — the Rhino's
                # hunting grounds. Split out of other_signals into its own field
                # so it gets a dedicated chip instead of riding with Human/Thargoid.
                "mining_location_count": 0,
                # Orbital geometry for the System Info orrery:
                "semi_major": None,       # metres
                "orbital_period": None,   # seconds
                "eccentricity": None,
                "mean_anomaly": None,     # degrees — position along the orbit
                "periapsis": None,        # degrees
                "parents": None,          # [{Star|Planet|Null: bodyId}, …] hierarchy
                # Scan scalars the orrery never needed, kept for the Superlatives
                # records table — these are the attributes EDAstro leaderboards
                # by, so without them a personal-best can't be compared to the
                # galactic one at all.
                "axial_tilt": None,       # radians — journal's AxialTilt
                "rotation_period": None,  # seconds
                "orbital_inclination": None,  # degrees
                "age_my": None,           # millions of years (stars only)
                "absolute_magnitude": None,   # stars only
                # The other two thirds of a star's spectral label. The journal
                # spells "M3 Va" across three fields — StarType M, Subclass 3,
                # Luminosity Va — and without these the app could only ever say
                # "an M star", never *which* M star. See [stellar.py].
                "subclass": None,         # 0-9, hottest to coolest within class
                "luminosity": None,       # Roman numeral: 0/Ia/Ib/II…VII
                "organic": {},  # genus -> {log, sample, analyse, species: []}
            }
            rec["bodies"][body_id] = b
        if body_name and not b["name"]:
            b["name"] = body_name
        return b

    files = journal_files()
    for seq, (fname, ev) in enumerate(iter_events(files)):
        event = ev.get("event")
        ts = ev.get("timestamp")
        raw_event_counts[event] += 1

        # Ring tracking, before the mining tee below so a drop and the first
        # prospector launch in the same second attribute to the same ring.
        # SupercruiseExit/Location are the only events that say "you are in a
        # ring"; anything that moves you out of normal space clears it rather
        # than letting a stale ring name follow you across the galaxy.
        if event in ("SupercruiseExit", "Location"):
            last_ring = ev.get("Body") if ev.get("BodyType") == "PlanetaryRing" else None
        elif event in ("SupercruiseEntry", "FSDJump", "CarrierJump", "StartJump"):
            last_ring = None

        # Body tracking for Rhino surface mining, same idea as ring tracking
        # above: ApproachBody/LeaveBody are the only statements of "you're
        # near this body now" / "not anymore".
        if event == "ApproachBody":
            last_body = ev.get("Body")
        elif event == "LeaveBody":
            last_body = None

        if event == "LaunchSRV" and ev.get("SRVType") == mining_events.RHINO_SRV_TYPE:
            rhino_deployed = True
        elif event == "DockSRV" and ev.get("SRVType") == mining_events.RHINO_SRV_TYPE:
            rhino_deployed = False

        if event in mining_events.RELEVANT_EVENTS:
            # AsteroidCracked names its own Body and is trusted over the
            # tracked ring — a core-mining crack is unambiguous evidence of
            # where you actually are. MaterialCollected fires constantly for
            # on-foot loot too, so it's only forwarded while the Rhino is
            # actually out — see mining_events.RHINO_SRV_TYPE.
            if event == "MaterialCollected" and not rhino_deployed:
                pass
            else:
                mining_raw.append({
                    **ev, "_system": last_jumped_system,
                    "_ring": ev.get("Body") if event == "AsteroidCracked" else last_ring,
                    "_body": last_body,
                })
        if event in carrier_finance.RELEVANT_EVENTS:
            carrier_finance.append(carrier_finance_records, ev)

        if event in carrier_log.RELEVANT_EVENTS:
            # Own-carrier filtering is deferred to carrier_log.build — CarrierStats
            # can name the owned carrier later in the journal than the first
            # position report, so filtering here would drop the early history.
            carrier_log.append(carrier_log_records, ev)

        if event in carrier_fuel.RELEVANT_EVENTS:
            # Normalised and deduped at collection: Cargo/CarrierStats fire
            # constantly and mostly repeat, and these records stay in the model.
            carrier_fuel.append(carrier_fuel_records, ev)
        if event == "Cargo" and ev.get("Vessel") == "Ship" and ev.get("Count") is not None:
            ship_cargo_count = int(ev["Count"])
        if event == "CargoTransfer":
            for t in ev.get("Transfers") or []:
                cargo_transfers.append({"timestamp": ts, "commodity": t.get("Type_Localised") or t.get("Type"),
                                        "count": int(t.get("Count") or 0), "direction": t.get("Direction")})
        if event in mining_events.SALE_EVENTS:
            market_sell_raw.append(ev)
        if event in mining_events.HOTSPOT_EVENTS:
            hotspot_raw.append(ev)
        if event in crime_events.SCAN_EVENTS:
            crime_scans.note(ev)
        if event == "ApproachSettlement":
            here = systems.get(last_jumped_system or "")
            if here and here["system_address"] == ev.get("SystemAddress"):
                raw = ev.get("Name") or ""
                poi = classify_surface_poi(raw)
                note_place(here, poi[0] if poi else "site" if raw.startswith("$") else "settlement", ev.get("Name_Localised") or raw, ev)
            crime_place = {"settlement": ev.get("Name_Localised") or ev.get("Name"),
                           "body": ev.get("BodyName") or last_body}
        elif event in ("Docked", "Location") and ev.get("StationType") == "OnFootSettlement":
            # Docked at a settlement, or logged in at one (no ApproachSettlement then).
            crime_place = {"settlement": ev.get("StationName"), "body": ev.get("Body") or last_body}
        elif event == "Docked" or event in ("LeaveBody", "SupercruiseEntry", "FSDJump", "CarrierJump", "LoadGame", "Shutdown"):
            crime_place = {}
        if event in crime_events.CONTEXT_EVENTS:
            rec = crime_events.context_record(ev, last_jumped_system)
            if rec:
                # Journal order breaks ties: several events share a second.
                crime_context_raw.append({**rec, "seq": seq})
            snap = crime_events.faction_snapshot(ev)
            if snap:
                faction_snapshots.append(snap)
        if event == "SupercruiseDestinationDrop":
            combat_site = {"name": ev.get("Type_Localised") or ev.get("Type"),
                           "type": ev.get("Type"), "since": ts}
        elif event in ("SupercruiseEntry", "FSDJump", "CarrierJump", "LoadGame", "Shutdown"):
            combat_site = {}
        # The journal's own module names, for anything MODULE_NAMES lacks.
        if event in _MODULE_NAME_FIELDS:
            for field in _MODULE_NAME_FIELDS[event]:
                if ev.get(field + "_Localised"):
                    module_localised[_internal_item(ev.get(field))] = ev[field + "_Localised"]
        elif event == "StoredModules":
            for it in ev.get("Items") or []:
                if it.get("Name_Localised"):
                    module_localised[_internal_item(it.get("Name"))] = it["Name_Localised"]

        # --- Which vehicle sits in which ship's hangar ---
        # Loadout lists a ship's hangar *modules* but never what's in them, and
        # picking a vehicle on the livery screen writes no event at all
        # (checked against a real refit, 2026-12-17). The vehicle is only ever
        # named when it launches (LaunchSRV), is restocked (RestockVehicle), or
        # docks back (DockSRV); fighter launches/docks carry only an ID. So the evidence is credited to the ship you
        # were in at the time, and to no other ship.
        if event in ("Loadout", "LoadGame") and _is_mothership(ev.get("Ship")) and ev.get("ShipID") is not None:
            mothership_id = ev.get("ShipID")
            # Any fit that differs from the one a vehicle was seen in voids it,
            # even if a later refit puts the same module back: the vehicle
            # picked for the new hangar on the livery screen isn't logged.
            if event == "Loadout":
                seen = ship_vehicles.get(mothership_id) or {}
                for kind in [k for k, v in seen.items() if v.get("bays") != _hangar_signature(ev, k)]:
                    del seen[kind]
        elif event == "ShipyardSwap" and ev.get("ShipID") is not None:
            mothership_id = ev.get("ShipID")
        elif event in ("LaunchSRV", "DockSRV", "RestockVehicle") and (ev.get("SRVType") or ev.get("Type")) and ev.get("ID") is not None:
            # Every naming event teaches the ID -> type map, so a later (or
            # earlier) LaunchFighter for that ID can be resolved at the end.
            vehicle_bay_types[ev["ID"]] = {"type": ev.get("SRVType") or ev.get("Type"),
                                           "type_name": ev.get("SRVType_Localised") or ev.get("Type_Localised")}
        if event in _VEHICLE_SEEN and mothership_id is not None:
            vtype = ev.get("SRVType") or ev.get("Type")
            kind = "fighter" if event in ("LaunchFighter", "DockFighter") else _hangar_kind_for_vehicle(vtype)
            lo = ship_loadouts.get(mothership_id)
            prev = (ship_vehicles.get(mothership_id) or {}).get(kind) or {}
            same = prev.get("id") is not None and prev.get("id") == ev.get("ID")
            ship_vehicles.setdefault(mothership_id, {})[kind] = {
                "id": ev.get("ID"),
                "type": vtype or (prev.get("type") if same else None),
                "type_name": ev.get("SRVType_Localised") or ev.get("Type_Localised") or (prev.get("type_name") if same else None),
                # A dock names no preset; keep the one its launch gave.
                "loadout": ev.get("Loadout") or (prev.get("loadout") if same else None),
                "how": _VEHICLE_SEEN[event],
                "ts": ts or "",
                # The ship's hangar modules when this was seen; a later refit
                # that changes them voids it (end-of-parse pass).
                "bays": _hangar_signature(lo["raw"], kind) if lo else None,
            }

        if event == "Disembark":
            on_foot = True
        elif event == "Embark":
            on_foot = False
        elif event == "LoadGame":
            on_foot = "suit" in (ev.get("Ship") or "").lower()
        if event in ("Loadout", "LoadGame") and ev.get("Ship"):
            # LoadGame names the ship you're in before the first Loadout; an
            # on-foot login says "Suit…"/"TaxiDropship" rather than a ship.
            raw_ship = ev.get("Ship") or ""
            if "suit" not in raw_ship.lower() and "taxi" not in raw_ship.lower():
                combat_ship = {"type": ship_display_name(raw_ship),
                               "name": ev.get("ShipName") or None}
        if event in combat_events.RELEVANT_EVENTS:
            extra = ({"_scan": crime_scans.lookup(ev), "_seq": seq}
                     if event == "CommitCrime" else {})
            combat_raw.append({**ev, "_system": last_jumped_system,
                               "_place": crime_place or {"body": last_body},
                               "_site": combat_site, "_ship": {} if on_foot else combat_ship,
                               "_on_foot": on_foot, **extra})
        if event in suit_events.RELEVANT_EVENTS:
            suit_raw.append({**ev, "_system": last_jumped_system})
        if event in ("Docked", "Market") and ev.get("MarketID") is not None:
            # Docked fires on every dock, reliably — Market only if the
            # commodities screen is actually opened, which a run straight to
            # a service like Vista Genomics skips entirely (confirmed: real
            # SellOrganicData events with a MarketID no Market event ever
            # named, but Docked always had it).
            market_id_to_station[ev["MarketID"]] = ev.get("StationName")
        if event == "Docked" or (event == "Location" and ev.get("Docked")):
            docked_station = ev.get("StationName")
            docked_at = {"market_id": ev.get("MarketID"), "station": ev.get("StationName"),
                         "system": ev.get("StarSystem") or last_jumped_system,
                         "system_address": ev.get("SystemAddress"),
                         "station_type": ev.get("StationType")}
            if docked_at["system"]:
                note_station(system_record(docked_at["system"], ev.get("SystemAddress")), ev)
        elif event == "Undocked" or (event == "Location" and not ev.get("Docked")):
            docked_station = None
            docked_at = None
        if event in colonisation_stock.RELEVANT_EVENTS:
            colonisation_stock.append(colonisation_stock_log, ev,
                                      (docked_at or {}).get("market_id"))
        if event in colonisation_events.RELEVANT_EVENTS or event in colonisation_events.DOCK_EVENTS:
            colonisation_raw.append({**ev, "_system": last_jumped_system, "_dock": docked_at})
        if event == "RedeemVoucher":
            voucher_log.append({
                "timestamp": ts, "type": (ev.get("Type") or "").lower(),
                "amount": ev.get("Amount") or 0,
                "broker_pct": ev.get("BrokerPercentage") or 0,
                # Per-faction split: newer builds list Factions[], older a single Faction.
                # An empty Faction is real (AX and other Pilots' Federation pay-outs): kept as "".
                "factions": [{"faction": f.get("Faction"), "amount": f.get("Amount") or 0}
                             for f in ev.get("Factions") or []]
                            or ([{"faction": ev.get("Faction"), "amount": ev.get("Amount") or 0}]
                                if ev.get("Faction") else []),
                "system": last_jumped_system, "station": docked_station,
            })
        if event in trading_events.RELEVANT_EVENTS:
            trading_raw.append({
                **ev, "_system": last_jumped_system,
                "_station": market_id_to_station.get(ev.get("MarketID")),
            })
        if event in wing_events.RELEVANT_EVENTS:
            wing_raw.append(ev)
        contact_book.feed(ev, last_jumped_system)
        operation_runs.feed(ev)
        if event in mission_events.RELEVANT_EVENTS:
            mission_raw.append({**ev, "_system": last_jumped_system, "_station": docked_station})
        if operations_events.is_relevant(ev):
            operations_raw.append({**ev, "_system": last_jumped_system})
        if event in conflict_zones.RELEVANT_EVENTS:
            cz_raw.append({**ev, "_system": last_jumped_system})
        bonds.feed(ev, last_jumped_system, docked_station)
        factions_seen.feed(ev)
        faction_deeds.feed(ev, last_jumped_system)
        pledge.feed(ev, last_jumped_system)
        if event == "Shutdown":
            shutdown_times.append(ts)

        if event == "Fileheader":
            sessions.append({"file": fname, "start": ts, "part": ev.get("part")})

        elif event == "Commander":
            commander = ev.get("Name") or commander
            # The game names your squadron after each login, and says nothing when you have none.
            login = {"commander": ev.get("Name"), "squadron": None}

        elif event in ("SquadronStartup", "JoinedSquadron", "SquadronCreated"):
            login["squadron"] = ev.get("SquadronName")

        elif event in ("LeftSquadron", "KickedFromSquadron", "DisbandedSquadron"):
            login["squadron"] = None

        elif event == "LoadGame":
            commander = ev.get("Commander") or commander
            if ev.get("Credits") is not None:
                credits = ev.get("Credits")

        elif event == "Statistics":
            # Lifetime totals dump, written each load. Keep the most recent.
            if stats_ts is None or (ts or "") >= stats_ts:
                statistics = ev
                stats_ts = ts

        elif event == "Loadout":
            # Fires on load, station dock, and every module/ship change — the
            # most recent one is your current ship. Bank_Account-style Rebuy
            # is per-ship (loss insurance), not a lifetime total, so it's kept
            # alongside rather than summed anywhere.
            ship_id = ev.get("ShipID")
            modules = []
            for m in ev.get("Modules") or []:
                slot = m.get("Slot")
                if is_cosmetic_module_slot(slot):
                    continue
                eng = m.get("Engineering") or {}
                modules.append({
                    "slot": slot,
                    "slot_label": slot_display_label(slot),
                    "category": module_slot_category(slot),
                    "item": m.get("Item"),
                    "item_name": module_display_name(m.get("Item")),
                    "on": m.get("On", True),
                    "health": m.get("Health"),
                    "engineered": bool(eng),
                    "blueprint": eng.get("BlueprintName"),
                    "blueprint_name": blueprint_display_name(eng.get("BlueprintName")),
                    "level": eng.get("Level"),
                    "experimental": eng.get("ExperimentalEffect_Localised") or eng.get("ExperimentalEffect"),
                })

            # Tracked per ShipID (not just the current ship) so a stored ship
            # you've flown before — even if it's not the one you're in right
            # now — can still show full Gear detail when clicked in the Ships
            # list. Most-recent-per-ID wins, same pattern as everything else.
            # `raw` keeps the original event verbatim (internal item/blueprint
            # names, not our humanized display versions) — Coriolis/EDSY's
            # import feature expects exactly this shape, and only the
            # authentic journal event will paste in correctly.
            if ship_id is not None:
                prior = ship_loadouts.get(ship_id)
                if prior is None or (ts or "") >= prior["ts"]:
                    ship_loadouts[ship_id] = {"modules": modules, "ts": ts or "", "raw": ev}

            if ship_ts is None or (ts or "") >= ship_ts:
                ship = {
                    "ship_id": ship_id,
                    "type": ev.get("Ship"),
                    "type_name": ship_display_name(ev.get("Ship")),
                    "name": ev.get("ShipName") or None,
                    "ident": ev.get("ShipIdent") or None,
                    "jump_range": ev.get("MaxJumpRange"),
                    "cargo_capacity": ev.get("CargoCapacity"),
                    # None means the field was absent from this Loadout (seen for
                    # at least one ship type in the wild) — genuinely unknown,
                    # not worth zero. Keep that distinct rather than defaulting
                    # to 0, which would understate the ship's value as a lie.
                    "hull_value": ev.get("HullValue"),
                    "modules_value": ev.get("ModulesValue"),
                    "rebuy": ev.get("Rebuy"),
                }
                ship_ts = ts
                ship_modules = modules

        elif event == "StoredShips":
            # A snapshot of every ship parked in storage, fetched whenever the
            # commander opens a shipyard. Snapshot-based (not reconstructed from
            # ShipyardBuy/Sell/Swap history) so a sold or transferred ship can
            # never linger in the list — the latest snapshot is simply correct.
            # ShipType_Localised is the game's own display name, so it beats the
            # SHIP_NAMES table whenever it's present — a ship Frontier ships after
            # this table was last touched still renders correctly.
            def _stored(s, system):
                return {
                    "ship_id": s.get("ShipID"),
                    "type": s.get("ShipType"),
                    "type_name": (s.get("ShipType_Localised")
                                  or ship_display_name(s.get("ShipType"))),
                    "name": s.get("Name") or None,
                    "value": s.get("Value"),
                    "hot": bool(s.get("Hot")),
                    "system": system,
                    "in_transit": s.get("InTransit", False),
                }

            for s in (ev.get("ShipsHere") or []) + (ev.get("ShipsRemote") or []):
                if s.get("ShipID") is not None:
                    ship_index[s["ShipID"]] = _stored(s, None)
            if fleet_ts is None or (ts or "") >= fleet_ts:
                here_system = ev.get("StarSystem")
                fleet_system = here_system
                fleet = ([_stored(s, here_system) for s in ev.get("ShipsHere") or []]
                         + [_stored(s, s.get("StarSystem")) for s in ev.get("ShipsRemote") or []])
                fleet_ts = ts

        elif event == "ShipyardSwap":
            # Swapping seats mutates storage: the ship being boarded leaves it,
            # the one being parked joins it. Recorded here and replayed onto the
            # snapshot after the loop — see the reconciliation pass below.
            shipyard_swaps.append({
                "ts": ts or "",
                "new_id": ev.get("ShipID"),
                "old_id": ev.get("StoreShipID"),
                # StoreOldShip is the *display*-cased type ("PantherMkII"), unlike
                # ShipType's canonical lowercase — normalise so lookups match.
                "old_type": (ev.get("StoreOldShip") or "").lower() or None,
                "system": last_jumped_system,
            })

        elif event == "LaunchSRV":
            # The buggy carried in the ship's SRV bay — most-recent-launched
            # wins, same pattern as the current ship. No "which bay slot"
            # link back to Loadout's buggybay module; this is simply the
            # last type the commander actually deployed.
            srv = {"type": ev.get("SRVType"), "type_name": ev.get("SRVType_Localised")}

        elif event == "RestockVehicle":
            # The only place a fighter bay's actual vehicle type is named —
            # LaunchFighter itself carries just a bay ID and loadout preset,
            # never the hull. Keyed by bay ID so a later LaunchFighter can
            # look up what's actually sitting in that bay (a classic combat
            # fighter, or a newer type like the Nomad survey vessel).
            bay_id = ev.get("ID")
            if bay_id is not None:
                vehicle_bay_types[bay_id] = {"type": ev.get("Type"), "type_name": ev.get("Type_Localised")}

        elif event == "LaunchFighter":
            # Older fighter restocks don't always carry an ID (seen in the
            # wild for classic combat fighters), so the hull name isn't
            # always recoverable — falls back to loadout-only, honestly,
            # rather than guessing.
            bay = vehicle_bay_types.get(ev.get("ID")) or {}
            fighter = {"loadout": ev.get("Loadout"), "type": bay.get("type"), "type_name": bay.get("type_name")}

        elif event in ("Rank", "Promotion"):
            # Rank = full set at load; Promotion = the one(s) just earned. Applied
            # in chronological order so the latest wins per skill.
            ranks.update({k: v for k, v in ev.items() if k not in ("event", "timestamp")})

        elif event == "Progress":
            rank_progress.update({k: v for k, v in ev.items() if k not in ("event", "timestamp")})

        elif event == "CommunityGoalJoin":
            cgid = ev.get("CGID")
            if cgid is not None:
                cg = community_goals.setdefault(cgid, {})
                cg["cgid"] = cgid
                cg["name"] = ev.get("Name")
                cg["system"] = ev.get("System")
                cg["joined_at"] = ts

        elif event == "CommunityGoalReward":
            cgid = ev.get("CGID")
            if cgid is not None:
                cg = community_goals.setdefault(cgid, {})
                cg["cgid"] = cgid
                cg.setdefault("name", ev.get("Name"))
                cg.setdefault("system", ev.get("System"))
                cg["reward"] = ev.get("Reward")
                cg["reward_at"] = ts

        elif event == "CommunityGoal":
            # Fires repeatedly while any CG is active — most-recent-per-CGID
            # wins (chronological order, same trusted assumption as
            # everywhere else), so contribution/rank fields end up holding
            # their final tally rather than an early snapshot. The journal
            # never says what unit PlayerContribution is in (credits, tons,
            # bounties… varies by CG type), so it's surfaced as a bare
            # number rather than guessing a unit.
            for g in ev.get("CurrentGoals") or []:
                cgid = g.get("CGID")
                if cgid is None:
                    continue
                cg = community_goals.setdefault(cgid, {})
                cg["cgid"] = cgid
                cg.setdefault("name", g.get("Title"))
                cg["system"] = g.get("SystemName") or cg.get("system")
                cg["market"] = g.get("MarketName")
                cg["expiry"] = g.get("Expiry")
                cg["is_complete"] = g.get("IsComplete")
                cg["current_total"] = g.get("CurrentTotal")
                cg["player_contribution"] = g.get("PlayerContribution")
                cg["num_contributors"] = g.get("NumContributors")
                top_tier = g.get("TopTier") or {}
                cg["top_tier_name"] = top_tier.get("Name")
                cg["top_tier_bonus"] = top_tier.get("Bonus")
                cg["top_rank_size"] = g.get("TopRankSize")
                cg["player_in_top_rank"] = g.get("PlayerInTopRank")
                cg["tier_reached"] = g.get("TierReached")
                cg["player_percentile_band"] = g.get("PlayerPercentileBand")
                cg["bonus"] = g.get("Bonus")
                cg["last_seen"] = ts

        elif event in ("MultiSellExplorationData", "SellExplorationData"):
            earn = ev.get("TotalEarnings")
            if earn is None:
                earn = (ev.get("BaseValue") or 0) + (ev.get("Bonus") or 0)
            sales.append({"timestamp": ts, "kind": "exploration", "earnings": earn})
            # Remember WHICH systems this sale covered. `was_discovered` is locked
            # to the first scan (it must be — see the re-fly note above), so it
            # answers "was anyone ahead of me", not "have I cashed this in".
            # Without this the "first-disc, unsold" figure counts value you have
            # already banked, forever.
            #
            # MultiSellExplorationData lists {SystemName, NumBodies} under
            # `Discovered`; the single-system SellExplorationData uses `Systems`
            # (a list of names). Handle both.
            for entry in ev.get("Discovered") or []:
                nm = entry.get("SystemName") if isinstance(entry, dict) else entry
                if nm:
                    sold_systems[nm] = max(sold_systems.get(nm, ""), ts or "")
                    sold_events.setdefault(nm, []).append(ts or "")
            for nm in ev.get("Systems") or []:
                if isinstance(nm, str):
                    sold_systems[nm] = max(sold_systems.get(nm, ""), ts or "")
                    sold_events.setdefault(nm, []).append(ts or "")

        elif event == "Died":
            # Everything scanned since the last sale goes up with the ship.
            deaths.append(ts or "")

            # A parallel, richer record for the Profile page's death log — never
            # read by _lost_to_death, so it can't disturb that verified mechanism.
            # Multi-attacker deaths (wings, Thargoid squads) carry a `Killers`
            # array instead of singular Killer* fields; a lone attacker is the
            # common case both in general and in every death seen in the wild.
            killers_raw = ev.get("Killers")
            if killers_raw:
                killer = [{
                    "name": k.get("Name_Localised") or k.get("Name"),
                    "ship": k.get("Ship"),
                    "ship_name": ship_display_name(k.get("Ship")),
                    "rank": k.get("Rank"),
                } for k in killers_raw]
            elif ev.get("KillerName") or ev.get("KillerShip"):
                killer = [{
                    "name": ev.get("KillerName_Localised") or ev.get("KillerName"),
                    "ship": ev.get("KillerShip"),
                    "ship_name": ship_display_name(ev.get("KillerShip")),
                    "rank": ev.get("KillerRank"),
                }]
            else:
                killer = None  # environmental/unknown — genuinely not recorded, not "no killer"
            death_records.append({
                "timestamp": ts,
                "system": last_jumped_system,
                "ship": ship.get("type_name") if ship else None,
                "killer": killer,
                "on_foot": on_foot,
                # What the hold held as the ship went: the cap on ore a death
                # can cost (mining_sessions.py). None = no Cargo event seen yet.
                "cargo_aboard": ship_cargo_count,
            })

        elif event == "SellOrganicData":
            earn = sum((bd.get("Value") or 0) + (bd.get("Bonus") or 0)
                       for bd in ev.get("BioData") or [])
            sales.append({
                "timestamp": ts, "kind": "organic", "earnings": earn,
                "system": last_jumped_system,
                "station": market_id_to_station.get(ev.get("MarketID")),
            })

        elif event in ("FSDJump", "CarrierJump"):
            sys_name = ev.get("StarSystem")
            if not sys_name:
                continue
            star_pos = ev.get("StarPos")
            rec = system_record(sys_name, ev.get("SystemAddress"))
            rec["visits"] += 1
            rec["first_seen"] = rec["first_seen"] or ts
            rec["last_seen"] = ts
            if star_pos:
                rec["star_pos"] = star_pos
                rec["dist_from_sol"] = dist_from_sol(star_pos)
            jumps.append({
                "timestamp": ts,
                "system": sys_name,
                "star_pos": star_pos,
                "dist_from_sol": rec["dist_from_sol"],
                "jump_dist": ev.get("JumpDist"),
                "event": event,
            })
            # Note the departure; whether it deserves an anomaly is decided in a
            # post-pass, once we know the system's population and how many times
            # it was transited (see _unhonked_pass).
            if last_jumped_system and last_jumped_system != sys_name and event == "FSDJump":
                passed_through[last_jumped_system] = (
                    passed_through.get(last_jumped_system, (0, ts))[0] + 1, ts)
            if ev.get("Population") is not None:
                rec["population"] = max(rec.get("population") or 0, ev["Population"])
            note_system_state(rec, ev)
            if event == "CarrierJump":     # the carrier moved — remember where (exact StarPos)
                carrier.update({"system": sys_name, "system_address": ev.get("SystemAddress"),
                                "star_pos": star_pos, "timestamp": ts})
            last_jumped_system = sys_name

        elif event == "CarrierLocation":
            # Frequent carrier position report — system + address (no StarPos;
            # resolved to coords in the post-pass below).
            #
            # These fire for EVERY carrier you can see, not just yours: in a
            # squadron, your own and the squadron's report seconds apart. Taking
            # whichever is newest parks your carrier wherever the squadron's sits,
            # so match on identity, not recency.
            nm = ev.get("StarSystem")
            if nm and _is_own_carrier(ev, owned_carrier_id) and (
                    not carrier.get("timestamp") or ts >= carrier["timestamp"]):
                carrier.update({"system": nm, "system_address": ev.get("SystemAddress"),
                                "star_pos": None, "timestamp": ts})

        elif event == "CarrierStats":
            # Only ever emitted for the carrier you own, so its CarrierID is the
            # authoritative identity for filtering the events above.
            if ev.get("CarrierID") is not None:
                owned_carrier_id = ev["CarrierID"]
            if ev.get("Callsign"):
                carrier["callsign"] = ev["Callsign"]
            if ev.get("Name"):
                carrier["name"] = ev["Name"]
            finance = ev.get("Finance") or {}
            if finance:
                # Money on the carrier is just as spendable as personal credits
                # (transfer it back any time) — kept separate here so callers
                # decide whether to fold it into a "liquid" total or not.
                carrier["balance"] = finance.get("CarrierBalance")
                carrier["reserve_balance"] = finance.get("ReserveBalance")

        elif event == "Location":
            sys_name = ev.get("StarSystem")
            if sys_name:
                rec = system_record(sys_name, ev.get("SystemAddress"))
                rec["visits"] = max(rec["visits"], 1)
                rec["first_seen"] = rec["first_seen"] or ts
                rec["last_seen"] = ts
                if ev.get("StarPos"):
                    rec["star_pos"] = ev["StarPos"]
                    rec["dist_from_sol"] = dist_from_sol(ev["StarPos"])
                if ev.get("Population") is not None:
                    rec["population"] = max(rec.get("population") or 0, ev["Population"])
                note_system_state(rec, ev)
                last_jumped_system = sys_name

        elif event == "FSSDiscoveryScan":
            sys_name = ev.get("SystemName") or last_jumped_system
            if not sys_name:
                continue
            rec = system_record(sys_name, ev.get("SystemAddress"))
            rec["honked"] = True
            rec["fss_progress"] = max(rec["fss_progress"], ev.get("Progress", 0.0))
            rec["honk_progress"] = max(rec["honk_progress"], ev.get("Progress", 0.0))
            rec["body_count"] = max(rec["body_count"], ev.get("BodyCount", 0))

        elif event == "FSSAllBodiesFound":
            sys_name = ev.get("SystemName") or last_jumped_system
            if not sys_name:
                continue
            rec = system_record(sys_name, ev.get("SystemAddress"))
            rec["fully_fss"] = True
            rec["fss_progress"] = 1.0
            rec["body_count"] = max(rec["body_count"], ev.get("Count", 0))

        elif event == "Scan":
            sys_name = ev.get("StarSystem") or last_jumped_system
            if not sys_name:
                continue
            rec = system_record(sys_name, ev.get("SystemAddress"))
            # System-level "first discovered by you" = the ARRIVAL (main) star's
            # WasDiscovered flag — that's what Universal Cartographics credits at
            # the system level. Using any body's flag over-claims: you can be the
            # first to detail-scan an overlooked rock in a famous system (a real,
            # per-body bonus) without having discovered the *system*. The main
            # star sits at DistanceFromArrivalLS 0 (BodyID 0 as a fallback).
            is_main_star = ev.get("StarType") and (
                ev.get("DistanceFromArrivalLS") == 0 or ev.get("BodyID") == 0
            )
            # Lock to the FIRST main-star scan we ever saw, exactly as the
            # per-body flags below are locked. Re-scanning a system on a later
            # visit reports WasDiscovered=True once the data has been sold to
            # Universal Cartographics — including when *you* sold it — so an
            # unguarded assignment would flip your own first-discovery credit
            # to False the moment you fly back. That matters a lot during
            # re-fly recovery of systems whose journals were lost.
            if (is_main_star and "WasDiscovered" in ev
                    and rec["first_discovery"] is None):
                rec["first_discovery"] = not ev["WasDiscovered"]
            body = {
                "body_name": ev.get("BodyName"),
                "body_id": ev.get("BodyID"),
                "star_type": ev.get("StarType"),
                "planet_class": ev.get("PlanetClass"),
                "scan_type": ev.get("ScanType"),
                "terraform": ev.get("TerraformState"),
            }
            rec["scanned_bodies"].append(body)
            b = body_record(rec, ev.get("BodyID"), ev.get("BodyName"))
            if b is not None:
                b["star_type"] = b["star_type"] or ev.get("StarType")
                b["planet_class"] = b["planet_class"] or ev.get("PlanetClass")
                # Lock the first-seen discovery/mapping flags — later scans flip
                # WasDiscovered/WasMapped to True once anyone (incl. you) logs it.
                if b["was_discovered"] is None and "WasDiscovered" in ev:
                    b["was_discovered"] = ev["WasDiscovered"]
                if b["was_mapped"] is None and "WasMapped" in ev:
                    b["was_mapped"] = ev["WasMapped"]
                if b["scanned_at"] is None:
                    b["scanned_at"] = ts
                # `scanned_at` is locked to the earliest scan on purpose (re-fly
                # recovery). Loss-to-death needs the opposite: the most recent
                # capture, since re-scanning after a death restores the claim.
                b["scan_latest"] = ts
                if b["distance_ls"] is None and ev.get("DistanceFromArrivalLS") is not None:
                    b["distance_ls"] = ev.get("DistanceFromArrivalLS")
                if not b["terraform"] and ev.get("TerraformState"):
                    b["terraform"] = ev.get("TerraformState")
                # Physical detail (planets carry most of these; stars a subset).
                if b["landable"] is None and "Landable" in ev:
                    b["landable"] = ev.get("Landable")
                if not b["atmosphere"]:
                    b["atmosphere"] = ev.get("Atmosphere") or ev.get("AtmosphereType")
                if not b["atmosphere_composition"] and ev.get("AtmosphereComposition"):
                    b["atmosphere_composition"] = ev["AtmosphereComposition"]
                if not b["volcanism"]:
                    b["volcanism"] = ev.get("Volcanism")
                if not b["materials"] and ev.get("Materials"):
                    # Composition is exact and known the moment you Scan the body —
                    # no DSS needed. Canonn: "the materials which drop are the ones
                    # listed on the planet's details in the system map", so this is
                    # what any geological structure OR harvestable organism here
                    # will actually yield — not a guess, just surfacing known data.
                    b["materials"] = sorted(
                        ({"name": m.get("Name"), "percent": m.get("Percent"),
                          "grade": material_grade(m.get("Name"))}
                         for m in ev["Materials"]),
                        key=lambda m: -(m["percent"] or 0),
                    )
                if b["gravity"] is None and ev.get("SurfaceGravity") is not None:
                    b["gravity"] = ev.get("SurfaceGravity")
                if b["temperature"] is None and ev.get("SurfaceTemperature") is not None:
                    b["temperature"] = ev.get("SurfaceTemperature")
                if b["surface_pressure"] is None and ev.get("SurfacePressure") is not None:
                    b["surface_pressure"] = ev.get("SurfacePressure")
                if b["mass_em"] is None:
                    b["mass_em"] = ev.get("MassEM") or ev.get("StellarMass")
                if b["radius"] is None and ev.get("Radius") is not None:
                    b["radius"] = ev.get("Radius")
                if not b["rings"] and ev.get("Rings"):
                    b["rings"] = parse_rings(ev)
                if b["reserve_level"] is None and ev.get("ReserveLevel"):
                    b["reserve_level"] = ev.get("ReserveLevel")
                # Orbital geometry (planets/moons carry it; the primary star doesn't).
                if b["semi_major"] is None and ev.get("SemiMajorAxis") is not None:
                    b["semi_major"] = ev.get("SemiMajorAxis")
                    b["orbital_period"] = ev.get("OrbitalPeriod")
                    b["eccentricity"] = ev.get("Eccentricity")
                    b["mean_anomaly"] = ev.get("MeanAnomaly")
                    b["periapsis"] = ev.get("Periapsis")
                if b["parents"] is None and ev.get("Parents"):
                    b["parents"] = ev.get("Parents")
                # Superlatives scalars. Kept separate from the orbital block
                # above because AxialTilt/RotationPeriod appear on bodies with no
                # SemiMajorAxis at all (the primary star), and Age/AbsoluteMagnitude
                # only ever appear on stars — gating them on orbit would lose them.
                for field, key in (("axial_tilt", "AxialTilt"),
                                   ("rotation_period", "RotationPeriod"),
                                   ("orbital_inclination", "OrbitalInclination"),
                                   ("age_my", "Age_MY"),
                                   ("absolute_magnitude", "AbsoluteMagnitude"),
                                   ("subclass", "Subclass"),
                                   ("luminosity", "Luminosity")):
                    if b[field] is None and ev.get(key) is not None:
                        b[field] = ev.get(key)
            if ev.get("StarType"):
                st = ev["StarType"]
                rec["star_types"].append(st)
                if st == NEUTRON:
                    rec["neutron_count"] += 1
                elif st.startswith(BLACK_HOLE):
                    rec["black_hole_count"] += 1
            if ev.get("PlanetClass") in RARE_PLANET_CLASSES:
                rec["rare_planets"].append(ev["PlanetClass"])
                if ev["PlanetClass"] == "Earthlike body":
                    rec["earthlike_count"] += 1
                elif ev["PlanetClass"] == "Ammonia world":
                    rec["ammonia_count"] += 1

        elif event == "SAAScanComplete":
            sys_name = last_jumped_system
            if sys_name:
                rec = system_record(sys_name, ev.get("SystemAddress"))
                b = body_record(rec, ev.get("BodyID"), ev.get("BodyName"))
                if b is not None:
                    b["mapped"] = True
                    b["mapped_at"] = ts

        elif event == "Disembark":
            # On-foot surface disembark = you set foot on this body. Stepping out
            # onto a fleet carrier's deck also logs OnPlanet:true with the nearest
            # body (seen on a water world nobody can land on), so skip those.
            sys_name = ev.get("StarSystem") or last_jumped_system
            on_carrier = (docked_at or {}).get("station_type") == "FleetCarrier"
            if sys_name and ev.get("OnPlanet") and not on_carrier and ev.get("BodyID") is not None:
                rec = system_record(sys_name, ev.get("SystemAddress"))
                b = body_record(rec, ev.get("BodyID"), ev.get("Body"))
                if b is not None:
                    b["footfall"] = True

        elif event in ("Touchdown", "Liftoff"):
            # Every place you set down yourself (a ship sent off or called back
            # lands on its own), for the planet view.
            if (event == "Touchdown" and ev.get("PlayerControlled") and ev.get("BodyID") is not None
                    and ev.get("Latitude") is not None and ev.get("Longitude") is not None):
                spot = {"body_id": ev["BodyID"], "lat": ev["Latitude"], "lon": ev["Longitude"], "at": ts,
                        "raw": ev.get("NearestDestination"), "label": clean_place_label(ev.get("NearestDestination_Localised")),
                        "bio": []}
                landings[ev.get("StarSystem") or last_jumped_system].append(spot)
                parked = (ev.get("SystemAddress"), spot)
            elif event == "Liftoff" and ev.get("PlayerControlled"):
                parked = None
            # Landing at / lifting off from a ground POI records its exact spot —
            # the only place a non-human/Guardian/phenomena *surface* site's body +
            # lat/long is ever written. NearestDestination names the scene.
            poi_kind = classify_surface_poi(ev.get("NearestDestination"))
            if poi_kind and ev.get("Latitude") is not None and ev.get("Longitude") is not None:
                sys_name = ev.get("StarSystem") or last_jumped_system
                if sys_name:
                    rec = system_record(sys_name, ev.get("SystemAddress"))
                    kind, default_label = poi_kind
                    lat = round(ev.get("Latitude"), 4)
                    lon = round(ev.get("Longitude"), 4)
                    # Dedupe: same body + scene + ~same spot (Touchdown & Liftoff pair).
                    dup = next((
                        p for p in rec["surface_pois"]
                        if p["body_id"] == ev.get("BodyID")
                        and p["raw"] == ev.get("NearestDestination")
                        and abs((p["lat"] or 0) - lat) < 0.1
                        and abs((p["lon"] or 0) - lon) < 0.1
                    ), None)
                    if dup:
                        dup["last_seen"] = max(dup["last_seen"] or "", ts or "")
                    else:
                        rec["surface_pois"].append({
                            "body": ev.get("Body"),
                            "body_id": ev.get("BodyID"),
                            "lat": lat,
                            "lon": lon,
                            "label": clean_place_label(ev.get("NearestDestination_Localised")) or default_label,
                            "raw": ev.get("NearestDestination"),
                            "kind": kind,
                            "timestamp": ts,
                            "last_seen": ts,
                        })

        elif event in ("SAASignalsFound", "FSSBodySignals"):
            # SAASignalsFound = DSS-mapped signal breakdown; FSSBodySignals = the
            # same list surfaced earlier, from the honk/FSS (no DSS required). Both
            # carry bio/geo counts plus Thargoid/Guardian/Human surface signatures.
            sys_name = last_jumped_system
            if not sys_name:
                continue
            rec = system_record(sys_name, ev.get("SystemAddress"))
            b = body_record(rec, ev.get("BodyID"), ev.get("BodyName"))
            if b is not None:
                apply_body_signals(b, ev.get("Signals"), ev.get("Genuses"))

        elif event == "ScanOrganic":
            sys_name = last_jumped_system
            if not sys_name:
                continue
            rec = system_record(sys_name, ev.get("SystemAddress"))
            b = body_record(rec, ev.get("Body"))
            if b is None:
                continue
            genus = ev.get("Genus_Localised") or ev.get("Genus") or "?"
            species = ev.get("Species_Localised") or ev.get("Species")
            scan_type = ev.get("ScanType")
            # A sample has no position of its own; it belongs to the landing it was made from.
            if parked and parked[0] == ev.get("SystemAddress") and parked[1]["body_id"] == ev.get("Body"):
                if (species or genus) not in parked[1]["bio"]:
                    parked[1]["bio"].append(species or genus)
            g = b["organic"].setdefault(genus, {"log": 0, "sample": 0, "analyse": 0, "species": []})
            if scan_type == "Log":
                g["log"] += 1
            elif scan_type == "Sample":
                g["sample"] += 1
            elif scan_type == "Analyse":
                g["analyse"] += 1
                # Analyse is the payout event — Log/Sample are just the two
                # earlier steps toward it. Recorded in order so the unsold
                # tally can later ask "which of these came after my last sale".
                organic_analyses.append({
                    "timestamp": ts, "system": sys_name,
                    "genus": genus, "species": species,
                })
            if species and species not in g["species"]:
                g["species"].append(species)

        elif event == "ScanBaryCentre":
            sys_name = ev.get("StarSystem") or last_jumped_system
            if sys_name:
                rec = system_record(sys_name, ev.get("SystemAddress"))
                rec["barycentres"].append({
                    "body_id": ev.get("BodyID"),
                    "period": ev.get("OrbitalPeriod"),
                    "semi_major": ev.get("SemiMajorAxis"),
                })

        elif event == "FSSSignalDiscovered":
            # The game writes a destination's signals BEFORE the FSDJump that
            # names it — same second, wrong order — so attributing them to
            # "wherever we currently think we are" files them under the previous
            # system. That is how Sol's tourist beacons ended up on Barnard's
            # Star, 6 ly away.
            #
            # Every FSSSignalDiscovered carries its own SystemAddress (verified
            # across 30,882 events), so buffer by address and resolve names in a
            # post-pass once every FSDJump/Location has been read. That is
            # order-independent, unlike any amount of current-system tracking.
            addr = ev.get("SystemAddress")
            sig = {
                "signal_name": ev.get("SignalName_Localised") or ev.get("SignalName"),
                "signal_type": ev.get("SignalType"),
                "uss_type": ev.get("USSType"),
                "threat": ev.get("ThreatLevel"),
                "timestamp": ts,
                # Only ever present on USS signals (they're the only ones the BGS
                # spawn-weights actually govern) — the emissions grade itself is
                # already resolved in USSType, this is just the state that caused
                # it to spawn (e.g. "boom" -> high-grade emissions salvage).
                "spawning_state": ev.get("SpawningState_Localised") or None,
                "spawning_faction": ev.get("SpawningFaction"),
            }
            if addr is not None:
                pending_signals[int(addr)].append(sig)
            else:
                # Pre-3.3 journals had no address; fall back to position.
                sys_name = ev.get("SystemName") or last_jumped_system
                if not sys_name:
                    continue
                system_record(sys_name, None)["signals"].append(sig)
                if sig["signal_type"] == "USS" and ev.get("USSType") in INTERESTING_USS_TYPES:
                    awaiting_signals[sys_name].append(sig)

        elif event == "SupercruiseDestinationDrop":
            # Only dropping into a USS resolves an awaiting signal. Drops at
            # carriers, stations, planets, settlements etc. must NOT decrement
            # the count — that was silently zeroing out unresolved USS whenever
            # a system was actually explored. Real USS arrivals also emit a
            # dedicated USSDrop (handled below); this is the belt-and-braces path.
            # Signals are resolved in a post-pass (see FSSSignalDiscovered), so
            # awaiting_signals is still empty here. Count the drop instead and
            # apply it once the signals it cancels actually exist. Neither drop
            # event carries a SystemAddress, so position is all we have.
            drop_type = ev.get("Type") or ""
            sys_name = last_jumped_system
            if sys_name and "USS" in drop_type:
                uss_drops[sys_name] += 1
            # A curated waypoint drop-in (Notable Stellar Phenomenon, Listening
            # Post, generation ship, …) — the left-panel flag visible before any
            # FSS or landing. Reuses signals.classify_signal's existing name
            # table rather than re-curating a second list of the same strings.
            # This is often the ONLY journal trace of the visit: an already-
            # discovered NSP fires no fresh Codex entry, and a Listening Post
            # you drop at but never land on and enter never fires Touchdown —
            # classify_surface_poi (Touchdown-only) has no rule for it at all,
            # so without this, "listening_post" in the anomaly channel was
            # dead weight that could never actually fire.
            if sys_name:
                drop_label = ev.get("Type_Localised")
                cls = signals.classify_signal(None, None, drop_label)
                if cls["category"] in signals.LANDMARK_CATEGORIES:
                    rec = system_record(sys_name, None)
                    rec["visited_landmarks"].append(
                        {"category": cls["category"], "label": drop_label, "timestamp": ts})

        elif event == "USSDrop":
            # A USS the commander actually dropped into. Non-human (Thargoid /
            # Guardian) contacts reach the journal *only* as USSDrop — never as
            # FSSSignalDiscovered — so without this branch every real Thargoid
            # encounter was invisible to the tool. USSDrop has no SystemName, so
            # it belongs to the currently-loaded system.
            sys_name = last_jumped_system
            if not sys_name:
                continue
            uss_type = ev.get("USSType")
            if uss_type in INTERESTING_USS_TYPES:
                rec = system_record(sys_name, ev.get("SystemAddress"))
                rec["investigated_uss"].append({
                    "uss_type": uss_type,
                    "label": ev.get("USSType_Localised") or uss_type,
                    "threat": ev.get("USSThreat"),
                    "timestamp": ts,
                })
                # Investigating it clears any matching awaiting FSS signal.
                if awaiting_signals.get(sys_name):
                    awaiting_signals[sys_name].pop()

        elif event == "MaterialCollected":
            # Alien materials are the sole journal trace of a *surface* non-human
            # site — the "Nonhuman Signature" contacts that yield Sensor Fragments
            # etc. are never logged as signals. No SystemName field, so it belongs
            # to the current system (last_jumped_system tracks Location too).
            kind = alien_material_kind(ev.get("Name"))
            if kind and last_jumped_system:
                rec = system_record(last_jumped_system)
                rec["alien_materials"].append({
                    "name": ev.get("Name"),
                    "label": ev.get("Name_Localised") or ev.get("Name"),
                    "kind": kind,
                    "count": ev.get("Count", 1),
                    "timestamp": ts,
                })

        elif event == "CodexEntry":
            sys_name = ev.get("System") or last_jumped_system
            entry = {
                "timestamp": ts,
                "system": sys_name,
                "entry_id": ev.get("EntryID"),
                "name": ev.get("Name_Localised") or ev.get("Name"),
                "category": ev.get("Category_Localised") or ev.get("Category"),
                "subcategory": ev.get("SubCategory_Localised") or ev.get("SubCategory"),
                "region": ev.get("Region_Localised") or ev.get("Region"),
                "lat": ev.get("Latitude"),
                "lon": ev.get("Longitude"),
                "is_new": ev.get("IsNewEntry", False),
                "new_traits": ev.get("NewTraitsDiscovered", False),
            }
            codex_entries.append(entry)
            if sys_name:
                rec = system_record(sys_name, ev.get("SystemAddress"))
                rec["codex"].append(entry)
                if entry["subcategory"] in CODEX_PLACES:
                    note_place(rec, CODEX_PLACES[entry["subcategory"]], entry["name"], ev)
                # "Geology and anomalies" is the real SubCategory_Localised value
                # (confirmed live) for true geological codex fires — Lagrange
                # Clouds, Fumaroles, Gas Vents (inert, scan-only; no material
                # harvest). Unlike the green-giant codex fire, BodyID here is
                # the actual body (confirmed 2026: BodyID:1 on a Lagrange Cloud
                # entry), so this can be attributed per-body rather than
                # system-wide.
                if entry["subcategory"] == "Geology and anomalies":
                    b = body_record(rec, ev.get("BodyID"))
                    if b is not None:
                        b["geological_signals"][entry["name"]] = {
                            "category": entry["category"],
                        }
    # A `Died` whose KillerName is your own carrier's callsign (docking bay
    # collision, a stray weapon, …) is a real, if embarrassing, own-goal — the author's
    # own logs show it happening more than once. `carrier["callsign"]` isn't
    # reliably known yet at the point a death is recorded mid-loop (CarrierStats
    # can fire later in the same session), so this is a post-pass once the
    # whole journal has been read and the callsign is final.
    own_callsign = carrier.get("callsign")
    if own_callsign:
        for dr in death_records:
            for k in (dr.get("killer") or []):
                if k.get("name") == own_callsign:
                    k["own_carrier"] = True

    # Apply manual completion overrides BEFORE the anomaly post-pass, so the
    # partial_fss / missed_biology checks below naturally skip resolved systems.
    overrides = resolved.all_resolved()
    for sys_name, entry in overrides.items():
        rec = systems.get(sys_name)
        if rec is None:
            # System was marked complete but the user hasn't (re)visited since
            # this app started watching. Stub a record so it appears with the
            # resolved badge in the modal / lore tab.
            rec = system_record(sys_name)
        rec["manually_resolved"] = True
        rec["resolution"] = dict(entry)

    # Post-pass anomalies.
    missed_biology: list[dict] = []
    # Resolve buffered signals to their systems by id64. Doing this after every
    # event is read makes attribution order-independent: the game emits a
    # destination's signals before the FSDJump that names it, so any approach
    # based on "what system are we in right now" mis-files them onto the
    # previous system.
    addr_index = {}
    for nm, r in systems.items():
        a = r.get("system_address")
        if a is not None:
            addr_index[int(a)] = nm
    for addr, sigs in pending_signals.items():
        nm = addr_index.get(addr)
        if nm is None:
            # Signals for a system we never recorded a jump/location for. Decode
            # the id64 to a name offline rather than dropping real observations.
            nm = _load_id64_names().get(addr) or procgen.generate_name(addr)
            if not nm:
                continue
            addr_index[addr] = nm
        rec = system_record(nm, addr)
        rec["signals"].extend(sigs)
        for sig in sigs:
            if sig.get("signal_type") == "USS" and sig.get("uss_type") in INTERESTING_USS_TYPES:
                awaiting_signals[nm].append(sig)

    # Now that every awaiting USS exists, cancel the ones actually dropped into.
    for nm, n in uss_drops.items():
        for _ in range(n):
            if awaiting_signals.get(nm):
                awaiting_signals[nm].pop()

    survey_gaps.extend(unhonked_anomalies(systems, passed_through))

    for name, rec in systems.items():
        resolved_fss = bool(rec["manually_resolved"] and rec.get("resolution", {}).get("fully_fss", True))
        resolved_mapped = bool(rec["manually_resolved"] and rec.get("resolution", {}).get("fully_mapped", True))
        mark_green_giant(rec)
        survey = survey_anomaly(name, rec, resolved_fss)
        if survey:
            survey_gaps.append(survey)
        # System-level biology roll-up: sum across all bodies in the system.
        rec["bio_total"] = sum(
            b.get("biological_count", 0) for b in rec.get("bodies", {}).values()
        )
        rec["bio_analysed"] = sum(
            sum(1 for g in b.get("organic", {}).values() if g.get("analyse", 0) > 0)
            for b in rec.get("bodies", {}).values()
        )
        # Missed biology: for every body with a biological count > 0,
        # compare against the number of distinct genera you've Analysed.
        # Skipped entirely if the user marked the system as fully mapped.
        if not resolved_mapped:
            for body_id, b in rec.get("bodies", {}).items():
                bio_count = b.get("biological_count", 0)
                if bio_count <= 0:
                    continue
                analysed_genera = sum(
                    1 for g in b.get("organic", {}).values() if g.get("analyse", 0) > 0
                )
                missed = bio_count - analysed_genera
                if missed <= 0:
                    continue
                # Build per-genus status only for genera the game told us are present.
                genera_status = {}
                for g_name in b.get("genera_present", []) or []:
                    data = b.get("organic", {}).get(g_name, {})
                    if data.get("analyse", 0) > 0:
                        genera_status[g_name] = "complete"
                    elif data.get("sample", 0) > 0 or data.get("log", 0) > 0:
                        genera_status[g_name] = "partial"
                    else:
                        genera_status[g_name] = "missing"
                missed_biology.append({
                    "system": name,
                    "body": b.get("name") or f"BodyID {body_id}",
                    "body_id": body_id,
                    "total_biologicals": bio_count,
                    "analysed_genera": analysed_genera,
                    "missed": missed,
                    "genera_present": b.get("genera_present", []) or [],
                    "genera_status": genera_status,
                    "mapped": b.get("mapped", False),
                    "planet_class": b.get("planet_class"),
                    "dist_from_sol": rec.get("dist_from_sol"),
                })
                rec["missed_biology_count"] += missed
        # Odd orbits, non-human presence (Thargoid/Guardian), and CJ/binary-
        # neutron/earthlike/ammonia/black-hole counts are no longer logged
        # here — they're the ◈ anomaly channel and ✦ notable channel's job
        # (system_channels.py / rarity_detectors.py), computed once from the
        # same rec fields, not duplicated in a second pass.
        unresolved = len(awaiting_signals.get(name, []))
        rec["unresolved_uss"] = unresolved
        if unresolved > 0:
            survey_gaps.append({
                "type": "unresolved_uss",
                "system": name,
                "timestamp": rec["last_seen"],
                "detail": f"{unresolved} USS not investigated.",
            })

    # Fold in the recovered VisitedStarsCache export. Done last so it never
    # interferes with journal-driven anomaly detection — cache-only systems
    # carry location only and simply broaden the visited footprint.
    cache_added = merge_visited_cache(systems)

    # Stamp the galactic region on every system — AFTER the visited-cache merge,
    # which brings in ~2,600 systems the journals never covered. Stamping before
    # it left those blank, and the K10 hint (which only means anything in the
    # Galactic Centre and Ryker's Hope) could never fire, because every one of
    # the commander's Ryker's Hope systems came from the cache.
    try:
        _resolver = regions.Resolver(systems, codex_entries)
        for _name, _rec in systems.items():
            _rec["region"] = _resolver.region_of(_name, _rec.get("star_pos"))["region"]
    except Exception:
        pass

    # Flag community-dump presence. A system's id64 in the Spansh-harvested map
    # means the community has a record of it ("known"); absent + procedurally
    # named means nobody does ("uncharted"). This is what makes the discovery
    # chips trustworthy for systems you visited but may never have uploaded.
    _deaths_sorted = sorted(d for d in deaths if d)
    dump_addrs = set(_load_id64_names())
    for rec in systems.values():
        # Without the file (it's optional, and only covers its author's visits)
        # nobody was asked, so the answer stays None: never "uncharted".
        if dump_addrs:
            rec["in_dump"] = rec.get("system_address") in dump_addrs
        # Per-body first-scan / first-map credits (legit even in known systems —
        # a system can carry someone else's name just from them fuel-scooping the
        # arrival star, leaving every other body unclaimed).
        bodies = (rec.get("bodies") or {}).values()
        # Charted space claims nothing. Stamped per body so the predicate (and
        # its JS twin) stay single-argument, and applied to the SYSTEM verdict
        # too — `first_discovery` came straight off the arrival star's
        # WasDiscovered, which had the app announcing it discovered Sol.
        if claims.is_charted_space(rec):
            rec["charted_space"] = True
            if rec.get("first_discovery") is True:
                rec["first_discovery"] = False
            for b in bodies:
                b["charted_space"] = True

        # Mark what a death destroyed before it could be banked. Done before the
        # tallies below, because a lost scan is not a claim you hold.
        _sales_here = sorted(sold_events.get(rec.get("name") or "", []))
        for b in bodies:
            b["scan_lost"] = _lost_to_death(b.get("scan_latest") or b.get("scanned_at"),
                                            _deaths_sorted, _sales_here)
            b["map_lost"] = bool(b.get("mapped")) and _lost_to_death(
                b.get("mapped_at"), _deaths_sorted, _sales_here)

        # Split the census. "Body" covers four different things in the journal and
        # only planets carry a claim you can act on — a star arrives free with the
        # honk (that IS the system-level first-discovery flag, counting it again
        # per body double-counts it), and a belt cluster can be neither scanned
        # nor probed nor sold. Nyeakaa IU-M b8-0 read "4 bodies · 4 mapped ·
        # 4 unsold" for one M star and three belt clusters.
        rec.update(claims.census(rec))
        planets = [b for b in bodies if claims.is_planet(b)]

        rec["first_disc_bodies"] = sum(1 for b in planets if claims.first_discovered_by_you(b))
        rec["first_disc_stars"] = sum(1 for b in bodies
                                      if claims.is_star(b) and claims.first_discovered_by_you(b))
        rec["first_mapped_bodies"] = sum(1 for b in planets if b.get("was_mapped") is False)

        # Exact exploration value per body, offline — the real Frontier formula
        # (mass + first-discovery + first-mapped), verified to the credit against
        # EDDiscovery. `value_est` is the current worth in the body's actual
        # state; `value_if_mapped` answers "worth if I probe it" for unmapped
        # bodies. Replaces the old flat per-class guess.
        for b in bodies:
            b["value_est"] = body_value.body_value(b)
            b["value_if_mapped"] = body_value.body_value(b, assume_mapped=True)

        # Mark bodies whose data has since been sold. A sale covers everything
        # scanned up to that moment; anything scanned afterwards is unsold again.
        sold_at = sold_systems.get(rec.get("name") or "")
        rec["data_sold_at"] = sold_at
        if sold_at:
            for b in bodies:
                scanned = b.get("scanned_at")
                b["sold"] = bool(scanned and scanned <= sold_at)

        # What's actually still bankable, as opposed to what you were first to
        # find. These are separate claims with separate bonuses.
        rec["unsold_first_disc_bodies"] = sum(
            1 for b in planets if claims.first_discovered_by_you(b) and not b.get("sold"))
        rec["unsold_first_mapped_bodies"] = sum(
            1 for b in planets if b.get("was_mapped") is False and not b.get("sold"))

        # Credit total of everything scanned here and not yet sold — the
        # figure you'd see on the Universal Cartographics screen if you
        # docked right now. `value_est` is already 0 for anything without a
        # scan (belt clusters, barycentres, bodies you haven't reached).
        rec["unsold_value"] = sum(
            b.get("value_est", 0) for b in bodies if b.get("scanned_at") and not b.get("sold"))

    # Resolve the carrier's coordinates: prefer the exact StarPos of its system
    # if we've been there, else decode its SystemAddress (boxel centre) offline.
    if carrier.get("system"):
        pos = carrier.get("star_pos")
        known = systems.get(carrier["system"])
        if known and known.get("star_pos"):
            pos = known["star_pos"]
        if not pos and carrier.get("system_address"):
            try:
                import id64
                pos = list(id64.decode_coords(int(carrier["system_address"])))
            except Exception:
                pos = None
        carrier["star_pos"] = pos
        carrier["dist_from_sol"] = dist_from_sol(pos) if pos else None

    # Bio data has no per-system claim like exploration data does — it's
    # whatever genetic samples are sitting in your ship, sold in one lump at
    # any Vista Genomics terminal. So "unsold" is purely chronological: every
    # completed (Analyse) scan since the last SellOrganicData turn-in.
    last_organic_sale = max(
        (s["timestamp"] for s in sales if s.get("kind") == "organic" and s.get("timestamp")),
        default=None)
    unsold_organic_analyses = [
        a for a in organic_analyses
        if not last_organic_sale or (a["timestamp"] or "") > last_organic_sale]
    unsold_organic_value = sum(
        bio_values.species_value(a["species"] or a["genus"]) for a in unsold_organic_analyses)

    fleet = reconcile_fleet(fleet, fleet_ts, fleet_system, shipyard_swaps, ship_index)
    ship_vehicles = finish_ship_vehicles(ship_vehicles, ship_loadouts, vehicle_bay_types)
    apply_journal_module_names([lo["modules"] for lo in ship_loadouts.values()] + [ship_modules],
                               module_localised)

    return {
        # A configured commander wins over the journal-inferred one: on a shared
        # machine, or with a second account in the same prefix, the journals can
        # name someone else — and this feeds the "bodies YOU first-logged" join.
        "commander": CFG.commander or commander,
        "credits": credits,
        "ship": ship,
        "ship_modules": ship_modules,
        "ship_loadouts": ship_loadouts,
        "fleet": fleet,
        "srv": srv,
        "fighter": fighter,
        "ship_vehicles": ship_vehicles,
        "death_records": death_records,
        "cargo_transfers": cargo_transfers,
        "statistics": statistics,
        "ranks": ranks,
        "rank_progress": rank_progress,
        "community_goals": community_goals,
        "sales": sales,
        "organic_analyses": organic_analyses,
        "unsold_organic_analyses": unsold_organic_analyses,
        "unsold_organic_value": unsold_organic_value,
        "sessions": sessions,
        "current_system": last_jumped_system,  # most recent Location/FSDJump
        "carrier": carrier or None,             # your fleet carrier's latest position + name
        "systems": systems,
        "jumps": jumps,
        "cache_systems_added": cache_added,
        "survey_gaps": sorted(survey_gaps, key=lambda a: a["timestamp"] or "", reverse=True),
        "codex_entries": codex_entries,
        "landings": dict(landings),            # system name -> every touchdown you flew
        "missed_biology": sorted(missed_biology, key=lambda b: (-b["missed"], -(b["dist_from_sol"] or 0))),
        "event_counts": dict(raw_event_counts),
        "journal_files": [p.name for p in files],
        # Records, not a folded ledger: the reserve depends on a baseline the
        # commander can change without re-parsing, so it is folded on demand.
        "carrier_fuel_records": carrier_fuel_records,
        "carrier_log_records": carrier_log_records,
        "carrier_finance_records": carrier_finance_records,
        "owned_carrier_id": owned_carrier_id,
        "mining_log": mining_events.parse_events(mining_raw),
        "market_sell_log": mining_events.parse_market_sells(market_sell_raw),
        "mining_hotspots": mining_events.parse_hotspots(hotspot_raw),
        "planetary_mining_sites": mining_events.parse_planetary_mining_sites(hotspot_raw),
        "combat_log": combat_events.parse_events(combat_raw),
        "crime_context": crime_context_raw,
        "crime_faction_history": crime_events.faction_history(faction_snapshots, {
            f for ev in combat_raw if ev.get("event") == "CommitCrime"
            for f in crime_events.crime_factions(ev)}),
        "colonisation_log": colonisation_events.parse_events(colonisation_raw),
        "colonisation_stock_log": colonisation_stock_log,
        "loadout_log": suit_events.parse_events(suit_raw),
        "loadout_state": suit_events.build_state(suit_raw),
        "trading_log": trading_events.parse_events(trading_raw),
        "wing_log": wing_events.parse_events(wing_raw),
        "contacts": contact_book.result(),
        "mission_log": mission_events.parse_events(mission_raw),
        "voucher_log": voucher_log,
        "operations_log": operations_events.parse_events(operations_raw),
        "operations_runs": operation_runs.result(),
        "conflict_zones": conflict_zones.parse_events(cz_raw),
        "bond_ledger": bonds,
        "faction_watch": factions_seen,
        "faction_work": faction_deeds,
        "powerplay": pledge,
        "login": login,
        "shutdown_times": shutdown_times,
    }
