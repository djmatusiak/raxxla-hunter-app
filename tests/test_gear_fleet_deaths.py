"""Gear (Loadout's Modules), fleet (StoredShips), and the death log
(Died, alongside the existing `deaths` timestamp list).

Each of these is a Profile-page addition, and none of them may disturb the
existing `deaths` mechanism `_lost_to_death` relies on (see its docstring in
parser.py) — that's covered here by asserting `deaths` is untouched, not just
that `death_records` is right.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parser as parser_mod


def _events(*evs):
    saved = (parser_mod.journal_files, parser_mod.iter_events,
             parser_mod.merge_visited_cache)
    parser_mod.journal_files = lambda: []
    parser_mod.iter_events = lambda paths: [("Journal.test.log", e) for e in evs]
    parser_mod.merge_visited_cache = lambda systems: 0
    try:
        return parser_mod.parse_all()
    finally:
        (parser_mod.journal_files, parser_mod.iter_events,
         parser_mod.merge_visited_cache) = saved


def loadout(ts="2026-07-20T03:00:00Z", modules=None):
    return {"timestamp": ts, "event": "Loadout", "Ship": "krait_mkii", "ShipID": 1,
            "ShipName": "ENIGMA", "ShipIdent": "CMDR-1", "HullValue": 1_000_000,
            "ModulesValue": 2_000_000, "MaxJumpRange": 45.6, "CargoCapacity": 64,
            "Rebuy": 150_000, "Modules": modules or []}


def fsd_jump(system="Sol", ts="2026-07-19T00:00:00Z"):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": system,
            "SystemAddress": 10477373803, "StarPos": [0.0, 0.0, 0.0]}


def stored_ships(ts="2026-07-21T10:01:36Z", here=None, remote=None, system="Blu Thua IS-B c13-6"):
    return {"timestamp": ts, "event": "StoredShips", "StationName": "C3C-D4D",
            "MarketID": 1, "StarSystem": system,
            "ShipsHere": here or [], "ShipsRemote": remote or []}


def died(ts="2026-07-22T06:07:45Z", killer_name=None, killer_ship=None, killer_rank=None,
         killers=None):
    ev = {"timestamp": ts, "event": "Died"}
    if killers is not None:
        ev["Killers"] = killers
    elif killer_name or killer_ship:
        ev["KillerName"] = killer_name
        ev["KillerName_Localised"] = killer_name
        ev["KillerShip"] = killer_ship
        ev["KillerRank"] = killer_rank
    return ev


class TestGear(unittest.TestCase):
    def test_cosmetic_slots_excluded(self):
        """Real cosmetic slots seen in the wild — bobbleheads and weapon/engine
        colour in particular didn't match the first cut of prefixes."""
        d = _events(loadout(modules=[
            {"Slot": "PaintJob", "Item": "paintjob_krait_mkii_metallic_gold", "On": True, "Health": 1.0},
            {"Slot": "Decal1", "Item": "decal_trade_elite05", "On": True, "Health": 1.0},
            {"Slot": "Bobble01", "Item": "bobble_ship_thargoid", "On": True, "Health": 1.0},
            {"Slot": "WeaponColour", "Item": "weaponcustomisation_yellow", "On": True, "Health": 1.0},
            {"Slot": "EngineColour", "Item": "enginecustomisation_white", "On": True, "Health": 1.0},
            {"Slot": "ShipCockpit", "Item": "krait_mkii_cockpit", "On": True, "Health": 1.0},
            {"Slot": "CargoHatch", "Item": "modularcargobaydoor", "On": True, "Health": 1.0},
            {"Slot": "TinyHardpoint1", "Item": "hpt_heatsinklauncher_turret_tiny", "On": True, "Health": 1.0},
        ]))
        slots = [m["slot"] for m in d["ship_modules"]]
        for cosmetic in ("PaintJob", "Decal1", "Bobble01", "WeaponColour",
                        "EngineColour", "ShipCockpit", "CargoHatch"):
            self.assertNotIn(cosmetic, slots)
        self.assertIn("TinyHardpoint1", slots)

    def test_engineered_module_surfaces_blueprint(self):
        d = _events(loadout(modules=[
            {"Slot": "Armour", "Item": "krait_mkii_armour_grade1", "On": True, "Health": 1.0,
             "Engineering": {"BlueprintName": "Armour_Advanced", "Level": 5, "Quality": 1.0,
                             "ExperimentalEffect_Localised": "Deep Plating"}},
        ]))
        m = d["ship_modules"][0]
        self.assertTrue(m["engineered"])
        self.assertEqual(m["blueprint"], "Armour_Advanced")
        self.assertEqual(m["blueprint_name"], "Lightweight Armour")
        self.assertEqual(m["level"], 5)
        self.assertEqual(m["experimental"], "Deep Plating")
        self.assertEqual(m["category"], "Core internal")

    def test_blueprint_name_uses_curated_dict_over_camelcase_guess(self):
        """Confirmed on the author's outfitting screen (2026-12-17): the internal ID
        humanizes to "High Frequency", but the game calls it "Charge Enhanced
        Power" — the curated dict must win over the generic guess."""
        d = _events(loadout(modules=[
            {"Slot": "PowerDistributor", "Item": "int_powerdistributor_size6_class2",
             "On": True, "Health": 1.0,
             "Engineering": {"BlueprintName": "PowerDistributor_HighFrequency", "Level": 5}},
        ]))
        self.assertEqual(d["ship_modules"][0]["blueprint_name"], "Charge Enhanced Power")

    def test_blueprint_camelcase_fallback_for_unmapped(self):
        """The leading segment (module category — here 'Misc') is dropped:
        it's redundant with the module already shown next to the badge, and
        keeping it produced things like "Power Plant Armoured" for a
        blueprint that's just called "Armoured" in-game."""
        d = _events(loadout(modules=[
            {"Slot": "Sensors", "Item": "int_sensors_size8_class2", "On": True, "Health": 1.0,
             "Engineering": {"BlueprintName": "Misc_SomeFutureThing", "Level": 1}},
        ]))
        self.assertEqual(d["ship_modules"][0]["blueprint_name"], "Some Future Thing")

    def test_blueprint_camelcase_fallback_keeps_acronyms_together(self):
        """A naive 'split before every capital' regex turns FSD into 'F S D' —
        must only split at real word boundaries, not inside a run of caps.
        (FSD itself is the dropped category prefix here.)"""
        d = _events(loadout(modules=[
            {"Slot": "FrameShiftDrive", "Item": "int_hyperdrive_size6_class5", "On": True, "Health": 1.0,
             "Engineering": {"BlueprintName": "FSD_NewFSDThing", "Level": 5}},
        ]))
        self.assertEqual(d["ship_modules"][0]["blueprint_name"], "New FSD Thing")

    def test_blueprint_name_correction_shield_generator(self):
        d = _events(loadout(modules=[
            {"Slot": "Slot05_Size5", "Item": "int_shieldgenerator_size5_class2", "On": True, "Health": 1.0,
             "Engineering": {"BlueprintName": "ShieldGenerator_Optimised", "Level": 5}},
        ]))
        self.assertEqual(d["ship_modules"][0]["blueprint_name"], "Enhanced Low Power Shields")

    def test_module_size_class_notation_matches_elite_convention(self):
        """Elite's real notation is size+rating (e.g. "6D"), and the class
        digit runs backwards from a literal reading — class2 is rating D, not
        literally '2'. A prior version showed the raw 'Size6 Class2' string."""
        d = _events(loadout(modules=[
            {"Slot": "PowerDistributor", "Item": "int_powerdistributor_size6_class2",
             "On": True, "Health": 1.0},
        ]))
        self.assertEqual(d["ship_modules"][0]["item_name"], "Power Distributor (6D)")

    def test_module_size_only_notation(self):
        """Some modules (Guardian FSD boosters) carry a size but no rating."""
        d = _events(loadout(modules=[
            {"Slot": "Slot04_Size5", "Item": "int_guardianfsdbooster_size5", "On": True, "Health": 1.0},
        ]))
        self.assertEqual(d["ship_modules"][0]["item_name"], "Guardian FSD Booster (Size 5)")

    def test_module_name_override_heat_sink_launcher(self):
        # Confirmed wrong in the wild: "heatsinklauncher" has no underscore
        # or case boundary to de-snake on, and there's no fixed/gimballed/
        # turreted choice for a heat sink launcher, so no suffix is shown —
        # unlike a weapon, where mount type is real, user-facing information.
        d = _events(loadout(modules=[
            {"Slot": "TinyHardpoint1", "Item": "hpt_heatsinklauncher_turret_tiny", "On": True, "Health": 1.0},
        ]))
        self.assertEqual(d["ship_modules"][0]["item_name"], "Heatsink Launcher")

    def test_outfitting_names_not_internal_ids(self):
        # The names the author flagged against the outfitting screen, 2026-12-17.
        d = _events(loadout(modules=[
            {"Slot": "MediumHardpoint1", "Item": "hpt_drunkmissilerack_fixed_medium", "On": True},
            {"Slot": "LargeHardpoint1", "Item": "hpt_multicannon_gimbal_large", "On": True},
            {"Slot": "Slot01_Size8", "Item": "int_largecargorack_size8_class1", "On": True},
            {"Slot": "Slot02_Size7", "Item": "int_shieldgenerator_size7_class3_fast", "On": True},
            {"Slot": "Slot09_Size2", "Item": "int_largebuggybay_size2_class3_free", "On": True},
            {"Slot": "Slot10_Size1", "Item": "int_detailedsurfacescanner_tiny", "On": True},
            {"Slot": "FrameShiftDrive", "Item": "int_hyperdrive_overcharge_size7_class5", "On": True},
            {"Slot": "Armour", "Item": "panthermkii_armour_grade1", "On": True},
        ]))
        names = [m["item_name"] for m in d["ship_modules"]]
        self.assertEqual(names, [
            "Pack-Hound Missile Rack (Medium, Fixed)", "Multi-Cannon (Large, Gimballed)",
            "Mk II Cargo Rack (8E)", "Bi-Weave Shield Generator (7C)",
            "Large Planetary Vehicle Hangar (2C)", "Detailed Surface Scanner",
            "Frame Shift Drive (SCO) (7A)", "Lightweight Alloy"])

    def test_journal_name_fills_unknown_module(self):
        # A module the table hasn't caught up with reads as the journal names it.
        d = _events(
            loadout(modules=[{"Slot": "Slot03_Size4", "Item": "int_newthing_size4_class2", "On": True}]),
            {"timestamp": "2026-07-01T00:00:00Z", "event": "ModuleBuy", "Slot": "Slot03_Size4",
             "BuyItem": "$int_newthing_size4_class2_name;", "BuyItem_Localised": "Shiny New Thing"})
        self.assertEqual(d["ship_modules"][0]["item_name"], "Shiny New Thing (4D)")

    def test_journal_armour_name_only_wins_when_hull_specific(self):
        d = _events(
            loadout(modules=[{"Slot": "Armour", "Item": "anacondamkii_armour_reactive", "On": True},
                             {"Slot": "Armour", "Item": "dolphin_armour_grade1", "On": True}]),
            {"timestamp": "2026-07-01T00:00:00Z", "event": "StoredModules", "Items": [
                {"Name": "$anacondamkii_armour_reactive_name;", "Name_Localised": "Mk II Ablative Reactive Surface Composite"},
                {"Name": "$dolphin_armour_grade1_name;", "Name_Localised": "Lightweight Alloys"}]})
        self.assertEqual([m["item_name"] for m in d["ship_modules"]],
                         ["Mk II Ablative Reactive Surface Composite", "Lightweight Alloy"])

    def test_dedicated_slots_sit_with_optional_internals(self):
        d = _events(loadout(modules=[
            {"Slot": "Military01", "Item": "int_hullreinforcement_size5_class2", "On": True},
            {"Slot": "Cargo01", "Item": "int_largecargorack_size6_class1", "On": True},
            {"Slot": "Passenger02", "Item": "int_passengercabin_size6_class1", "On": True},
            {"Slot": "PlanetaryApproachSuite", "Item": "int_planetapproachsuite_advanced", "On": True},
            {"Slot": "Hologram", "Item": "smallcombat01_nx_holograma_02", "On": True},
        ]))
        mods = d["ship_modules"]
        self.assertEqual([m["slot_label"] for m in mods], ["Military 1", "Cargo 1", "Cabin 2", "Approach suite"])
        self.assertTrue(all(m["category"] == "Optional internal" for m in mods))

    def test_numbered_slot_labels_are_humanized(self):
        # Raw "Slot04_Size5"/"TinyHardpoint1" have no in-game meaning of
        # their own — the module's own name already carries its size.
        d = _events(loadout(modules=[
            {"Slot": "TinyHardpoint1", "Item": "hpt_heatsinklauncher_turret_tiny", "On": True, "Health": 1.0},
            {"Slot": "Slot04_Size5", "Item": "int_guardianfsdbooster_size5", "On": True, "Health": 1.0},
            {"Slot": "MediumHardpoint2", "Item": "hpt_multicannon_gimbal_medium", "On": True, "Health": 1.0},
        ]))
        labels = {m["slot"]: m["slot_label"] for m in d["ship_modules"]}
        self.assertEqual(labels["TinyHardpoint1"], "Utility 1")
        self.assertEqual(labels["Slot04_Size5"], "Optional internal 4")
        self.assertEqual(labels["MediumHardpoint2"], "Medium 2")

    def test_core_slot_labels_still_use_curated_names(self):
        d = _events(loadout(modules=[
            {"Slot": "PowerPlant", "Item": "int_powerplant_size6_class5", "On": True, "Health": 1.0},
        ]))
        self.assertEqual(d["ship_modules"][0]["slot_label"], "Power plant")

    def test_unengineered_module_not_flagged(self):
        d = _events(loadout(modules=[
            {"Slot": "MediumHardpoint1", "Item": "hpt_multicannon_gimbal_medium", "On": True, "Health": 1.0},
        ]))
        m = d["ship_modules"][0]
        self.assertFalse(m["engineered"])
        self.assertIsNone(m["blueprint"])
        self.assertEqual(m["category"], "Hardpoint")

    def test_no_loadout_means_no_modules(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music", "MusicTrack": "MainMenu"})
        self.assertIsNone(d["ship_modules"])


class TestFleet(unittest.TestCase):
    def test_no_stored_ships_event(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music", "MusicTrack": "MainMenu"})
        self.assertIsNone(d["fleet"])

    def test_here_and_remote_both_included(self):
        d = _events(stored_ships(
            here=[{"ShipID": 1, "ShipType": "sidewinder", "Value": 5000}],
            remote=[{"ShipID": 2, "ShipType": "cutter", "Name": "Big Boat",
                     "Value": 200_000_000, "StarSystem": "Sol"}],
        ))
        types = {s["type"] for s in d["fleet"]}
        self.assertEqual(types, {"sidewinder", "cutter"})
        remote = next(s for s in d["fleet"] if s["type"] == "cutter")
        self.assertEqual(remote["name"], "Big Boat")
        self.assertEqual(remote["system"], "Sol")
        self.assertEqual(remote["type_name"], "Imperial Cutter")

    def test_most_recent_snapshot_wins_not_a_merge(self):
        """A ship sold between two snapshots must not linger — this is a
        snapshot, not an accumulated history."""
        d = _events(
            stored_ships(ts="2026-07-19T00:00:00Z",
                        here=[{"ShipID": 1, "ShipType": "hauler", "Value": 1000}]),
            stored_ships(ts="2026-07-20T00:00:00Z",
                        here=[{"ShipID": 2, "ShipType": "cutter", "Value": 200_000_000}]),
        )
        types = [s["type"] for s in d["fleet"]]
        self.assertEqual(types, ["cutter"])

    def test_fleet_entries_carry_ship_id_for_gear_lookup(self):
        d = _events(stored_ships(here=[{"ShipID": 7, "ShipType": "hauler", "Value": 1000}]))
        self.assertEqual(d["fleet"][0]["ship_id"], 7)

    def test_game_localised_type_name_beats_the_table(self):
        """SHIP_NAMES will always lag Frontier's ship releases, so the game's own
        ShipType_Localised wins whenever the journal supplies it."""
        d = _events(stored_ships(here=[
            {"ShipID": 1, "ShipType": "somethingbrandnew", "Value": 1,
             "ShipType_Localised": "Shiny New Hull"}]))
        self.assertEqual(d["fleet"][0]["type_name"], "Shiny New Hull")


class TestFleetSwapReconciliation(unittest.TestCase):
    """StoredShips omits the ship you're sat in and only fires at a shipyard, so
    a snapshot is stale the moment you swap seats. The ship you parked must not
    vanish from the fleet until the next shipyard visit."""

    def swap(self, ts, new_id, old_id, old_type):
        return {"timestamp": ts, "event": "ShipyardSwap", "ShipID": new_id,
                "StoreShipID": old_id, "StoreOldShip": old_type, "MarketID": 1}

    def test_parked_ship_reappears_after_the_snapshot(self):
        d = _events(
            # Snapshot taken while flying #48; it therefore lists only #49.
            stored_ships(ts="2026-07-31T19:17:19Z",
                         here=[{"ShipID": 49, "ShipType": "explorer_nx", "Value": 42}]),
            # …then swap back into #49, parking #48 eleven seconds later.
            self.swap("2026-07-31T19:17:30Z", new_id=49, old_id=48, old_type="PantherMkII"),
        )
        by_id = {s["ship_id"]: s for s in d["fleet"]}
        self.assertIn(48, by_id, "the ship you parked must not stay invisible")
        self.assertNotIn(49, by_id, "the ship you're flying isn't in storage")
        self.assertEqual(by_id[48]["type"], "panthermkii")
        self.assertEqual(by_id[48]["type_name"], "Panther Clipper Mk II")

    def test_parked_ship_keeps_name_and_value_from_an_older_snapshot(self):
        """ShipyardSwap carries no name or value, so they're recovered from any
        earlier snapshot that did see the ship in storage."""
        d = _events(
            stored_ships(ts="2026-07-30T00:00:00Z",
                         here=[{"ShipID": 48, "ShipType": "panthermkii",
                                "Name": "Last Collection", "Value": 451_669_799},
                               {"ShipID": 49, "ShipType": "explorer_nx", "Value": 42}]),
            stored_ships(ts="2026-07-31T19:17:19Z",
                         here=[{"ShipID": 49, "ShipType": "explorer_nx", "Value": 42}]),
            self.swap("2026-07-31T19:17:30Z", new_id=49, old_id=48, old_type="PantherMkII"),
        )
        panther = next(s for s in d["fleet"] if s["ship_id"] == 48)
        self.assertEqual(panther["name"], "Last Collection")
        self.assertEqual(panther["value"], 451_669_799)

    def test_swaps_older_than_the_snapshot_are_ignored(self):
        """The snapshot already reflects them — replaying would resurrect a ship
        that has since been sold or transferred away."""
        d = _events(
            self.swap("2026-07-30T00:00:00Z", new_id=49, old_id=48, old_type="PantherMkII"),
            stored_ships(ts="2026-07-31T19:17:19Z",
                         here=[{"ShipID": 49, "ShipType": "explorer_nx", "Value": 42}]),
        )
        self.assertEqual([s["ship_id"] for s in d["fleet"]], [49])

    def test_repeated_swaps_leave_exactly_one_ship_out_of_storage(self):
        d = _events(
            stored_ships(ts="2026-07-31T10:00:00Z",
                         here=[{"ShipID": 1, "ShipType": "hauler", "Value": 1},
                               {"ShipID": 2, "ShipType": "adder", "Value": 2}]),
            # Board #1 (parking #3, which was active), then board #2, parking #1.
            self.swap("2026-07-31T11:00:00Z", new_id=1, old_id=3, old_type="Sidewinder"),
            self.swap("2026-07-31T12:00:00Z", new_id=2, old_id=1, old_type="Hauler"),
        )
        by_id = {s["ship_id"]: s for s in d["fleet"]}
        self.assertEqual(set(by_id), {1, 3}, "only the ship you're flying (#2) is out")


class TestShipLoadouts(unittest.TestCase):
    """Per-ShipID Loadout history — not just the current ship — so a stored
    ship you've flown before can show full Gear detail when clicked."""

    def test_no_loadout_means_no_ship_loadouts(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music", "MusicTrack": "MainMenu"})
        self.assertEqual(d["ship_loadouts"], {})

    def test_current_ship_id_present_in_ship_loadouts(self):
        d = _events(loadout(modules=[
            {"Slot": "PowerPlant", "Item": "int_powerplant_size6_class5", "On": True, "Health": 1.0},
        ]))
        self.assertIn(1, d["ship_loadouts"])
        self.assertEqual(len(d["ship_loadouts"][1]["modules"]), 1)

    def test_raw_event_kept_verbatim_for_export(self):
        # Coriolis/EDSY's import expects the exact original journal event
        # (internal item/blueprint names, not our humanized display strings).
        raw_modules = [{"Slot": "PowerPlant", "Item": "int_powerplant_size6_class5", "On": True, "Health": 1.0}]
        d = _events(loadout(modules=raw_modules))
        self.assertEqual(d["ship_loadouts"][1]["raw"]["event"], "Loadout")
        self.assertEqual(d["ship_loadouts"][1]["raw"]["Modules"], raw_modules)

    def test_a_second_ship_keeps_its_own_loadout(self):
        # Flying two ships across two Loadout events must not clobber either
        # one's module list — each ShipID tracks independently.
        d = _events(
            {"timestamp": "2026-07-19T00:00:00Z", "event": "Loadout", "Ship": "hauler", "ShipID": 1,
             "Modules": [{"Slot": "PowerPlant", "Item": "int_powerplant_size2_class1", "On": True, "Health": 1.0}]},
            {"timestamp": "2026-07-20T00:00:00Z", "event": "Loadout", "Ship": "krait_mkii", "ShipID": 2,
             "Modules": [{"Slot": "PowerPlant", "Item": "int_powerplant_size6_class5", "On": True, "Health": 1.0}]},
        )
        self.assertEqual(len(d["ship_loadouts"]), 2)
        self.assertEqual(d["ship_loadouts"][1]["modules"][0]["item"], "int_powerplant_size2_class1")
        self.assertEqual(d["ship_loadouts"][2]["modules"][0]["item"], "int_powerplant_size6_class5")
        # The current ship (most recent overall) is ShipID 2.
        self.assertEqual(d["ship"]["ship_id"], 2)

    def test_most_recent_loadout_per_ship_id_wins(self):
        d = _events(
            {"timestamp": "2026-07-19T00:00:00Z", "event": "Loadout", "Ship": "hauler", "ShipID": 1,
             "Modules": [{"Slot": "PowerPlant", "Item": "int_powerplant_size2_class1", "On": True, "Health": 1.0}]},
            {"timestamp": "2026-07-20T00:00:00Z", "event": "Loadout", "Ship": "hauler", "ShipID": 1,
             "Modules": [{"Slot": "PowerPlant", "Item": "int_powerplant_size2_class3", "On": True, "Health": 1.0}]},
        )
        self.assertEqual(d["ship_loadouts"][1]["modules"][0]["item"], "int_powerplant_size2_class3")


class TestDeathLog(unittest.TestCase):
    def test_no_deaths_at_all(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music", "MusicTrack": "MainMenu"})
        self.assertEqual(d["death_records"], [])

    def test_death_with_no_killer_fields_is_honestly_unrecorded(self):
        """2 of 5 real-world deaths carry no Killer* fields at all — an
        environmental/unknown cause must read as 'not recorded', never as a
        guessed or blank killer."""
        d = _events(fsd_jump("Sol"), died(killer_name=None, killer_ship=None))
        rec = d["death_records"][0]
        self.assertIsNone(rec["killer"])
        self.assertEqual(rec["system"], "Sol")

    def test_death_with_killer_ship_is_humanized(self):
        d = _events(
            fsd_jump("Thailooe VF-Z b19-6"),
            died(killer_name="$UNKNOWN;", killer_ship="scout", killer_rank="Elite"),
        )
        rec = d["death_records"][0]
        self.assertEqual(rec["system"], "Thailooe VF-Z b19-6")
        self.assertEqual(len(rec["killer"]), 1)
        k = rec["killer"][0]
        self.assertEqual(k["ship"], "scout")
        self.assertEqual(k["rank"], "Elite")

    def test_multi_killer_wing_death(self):
        d = _events(died(killers=[
            {"Name": "Cmdr Foo", "Ship": "anaconda", "Rank": "Dangerous"},
            {"Name": "Cmdr Bar", "Ship": "python", "Rank": "Deadly"},
        ]))
        self.assertEqual(len(d["death_records"][0]["killer"]), 2)

    def test_killed_by_own_carrier_is_flagged(self):
        """The author's own logs: killed by C3C-D4D / carrierdockb — their own fleet
        carrier, not an NPC or another commander. CarrierStats can fire
        anywhere in the journal relative to the death (a session might not
        get one until well after), so this must work as a post-pass over
        the whole parse, not just a same-loop-iteration check."""
        d = _events(
            died(killer_name="C3C-D4D", killer_ship="carrierdockb"),
            {"timestamp": "2026-07-23T00:00:00Z", "event": "CarrierStats",
             "CarrierID": 3706922240, "CarrierType": "FleetCarrier",
             "Callsign": "C3C-D4D", "Name": "[T3ST] NORTH STAR"},
        )
        k = d["death_records"][0]["killer"][0]
        self.assertTrue(k.get("own_carrier"))

    def test_killed_by_someone_elses_carrier_not_flagged(self):
        d = _events(
            died(killer_name="ABC-123", killer_ship="carrierdockb"),
            {"timestamp": "2026-07-23T00:00:00Z", "event": "CarrierStats",
             "CarrierID": 3706922240, "CarrierType": "FleetCarrier",
             "Callsign": "C3C-D4D", "Name": "[T3ST] NORTH STAR"},
        )
        k = d["death_records"][0]["killer"][0]
        self.assertFalse(k.get("own_carrier"))

    def test_no_carrier_ever_seen_does_not_crash(self):
        d = _events(died(killer_name="C3C-D4D", killer_ship="carrierdockb"))
        k = d["death_records"][0]["killer"][0]
        self.assertFalse(k.get("own_carrier"))

    def test_existing_deaths_list_is_untouched(self):
        """The legacy exploration-data-loss mechanism must keep working
        exactly as before — same bare-timestamp shape, same count."""
        d = _events(died(ts="2026-07-22T06:07:45Z"))
        # deaths isn't part of parse_all()'s return dict (internal only to
        # _lost_to_death); death_records is the new, additive, public one.
        self.assertEqual(len(d["death_records"]), 1)
        self.assertNotIn("deaths", d)


class TestHangar(unittest.TestCase):
    """The buggy/fighter carried in the ship's vehicle bays — the journal
    never lists them in Loadout at all, only at the moment they're launched."""

    def test_no_launch_events_at_all(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music", "MusicTrack": "MainMenu"})
        self.assertIsNone(d["srv"])
        self.assertIsNone(d["fighter"])

    def test_srv_type_captured(self):
        d = _events({"timestamp": "2026-07-07T00:52:24Z", "event": "LaunchSRV",
                     "SRVType": "testbuggy", "SRVType_Localised": "SRV Scarab",
                     "Loadout": "starter", "ID": 90, "PlayerControlled": True})
        self.assertEqual(d["srv"]["type"], "testbuggy")
        self.assertEqual(d["srv"]["type_name"], "SRV Scarab")

    def test_most_recent_srv_wins(self):
        d = _events(
            {"timestamp": "2026-07-01T00:00:00Z", "event": "LaunchSRV",
             "SRVType": "testbuggy", "SRVType_Localised": "SRV Scarab"},
            {"timestamp": "2026-07-07T00:00:00Z", "event": "LaunchSRV",
             "SRVType": "combat_multicrew_srv_01", "SRVType_Localised": "SRV Scorpion"},
        )
        self.assertEqual(d["srv"]["type_name"], "SRV Scorpion")

    def test_fighter_loadout_captured(self):
        d = _events({"timestamp": "2026-07-22T03:19:15Z", "event": "LaunchFighter",
                     "Loadout": "base", "ID": 89, "PlayerControlled": True})
        self.assertEqual(d["fighter"]["loadout"], "base")

    def test_fighter_hull_resolved_from_restock_vehicle(self):
        # LaunchFighter never names the hull — only RestockVehicle does,
        # keyed by bay ID (confirmed against a real journal: a "Nomad" bay
        # launches through LaunchFighter, not LaunchSRV).
        d = _events(
            {"timestamp": "2026-07-02T00:41:24Z", "event": "RestockVehicle",
             "Type": "lander01", "Type_Localised": "Nomad", "Loadout": "base", "ID": 89, "Cost": 0, "Count": 1},
            {"timestamp": "2026-07-22T03:19:15Z", "event": "LaunchFighter",
             "Loadout": "base", "ID": 89, "PlayerControlled": True},
        )
        self.assertEqual(d["fighter"]["type"], "lander01")
        self.assertEqual(d["fighter"]["type_name"], "Nomad")
        self.assertEqual(d["fighter"]["loadout"], "base")

    def test_fighter_hull_unknown_without_matching_restock(self):
        # Classic fighter restocks don't always carry an ID in the wild —
        # falls back to loadout-only rather than guessing a hull.
        d = _events({"timestamp": "2026-07-22T03:19:15Z", "event": "LaunchFighter",
                     "Loadout": "one", "ID": 42, "PlayerControlled": True})
        self.assertIsNone(d["fighter"]["type"])
        self.assertIsNone(d["fighter"]["type_name"])
        self.assertEqual(d["fighter"]["loadout"], "one")

    def test_fighter_hull_uses_most_recent_restock_for_bay(self):
        # A bay gets restocked with a different vehicle over time — the
        # latest RestockVehicle for that ID should win, same
        # most-recent-wins pattern as everything else in this app.
        d = _events(
            {"timestamp": "2026-05-01T00:00:00Z", "event": "RestockVehicle",
             "Type": "federation_fighter", "Type_Localised": "F63 Condor", "Loadout": "one", "ID": 89},
            {"timestamp": "2026-07-02T00:41:24Z", "event": "RestockVehicle",
             "Type": "lander01", "Type_Localised": "Nomad", "Loadout": "base", "ID": 89},
            {"timestamp": "2026-07-22T03:19:15Z", "event": "LaunchFighter",
             "Loadout": "base", "ID": 89, "PlayerControlled": True},
        )
        self.assertEqual(d["fighter"]["type_name"], "Nomad")


def _loadout(ts, ship_id, ship="panthermkii", bays=()):
    mods = [{"Slot": "PowerPlant", "Item": "int_powerplant_size8_class5"}]
    mods += [{"Slot": f"Slot0{i + 1}_Size2", "Item": b} for i, b in enumerate(bays)]
    return {"timestamp": ts, "event": "Loadout", "Ship": ship, "ShipID": ship_id, "Modules": mods}


class TestShipVehicles(unittest.TestCase):
    """Which vehicle is in which ship's hangar. The journal never lists hangar
    contents (and the livery screen's vehicle pick writes nothing), so only a
    launch/dock/restock while in that ship counts — never one from elsewhere."""

    RHINO = {"event": "LaunchSRV", "SRVType": "mev_rhino", "SRVType_Localised": "SRV Rhino",
             "Loadout": "base", "ID": 104, "PlayerControlled": True}

    def test_launch_is_credited_to_the_ship_you_were_in(self):
        d = _events(_loadout("2026-09-01T00:00:00Z", 48, bays=["int_largebuggybay_size2_class3_free"]),
                    {"timestamp": "2026-09-01T01:00:00Z", **self.RHINO})
        self.assertEqual(d["ship_vehicles"][48]["planetary"]["type_name"], "SRV Rhino")
        self.assertEqual(d["ship_vehicles"][48]["planetary"]["how"], "launched")

    def test_ship_without_hangar_gets_nothing(self):
        # Launched from the Clipper, then swapped to a hangar-less Anaconda Mk II:
        # the Anaconda must not inherit the Rhino.
        d = _events(_loadout("2026-09-01T00:00:00Z", 48, bays=["int_largebuggybay_size2_class3_free"]),
                    {"timestamp": "2026-09-01T01:00:00Z", **self.RHINO},
                    {"timestamp": "2026-09-02T00:00:00Z", "event": "ShipyardSwap", "ShipID": 105,
                     "StoreShipID": 48, "StoreOldShip": "PantherMkII"},
                    _loadout("2026-09-02T00:00:01Z", 105, ship="anacondamkii"))
        self.assertNotIn(105, d["ship_vehicles"])
        self.assertIn(48, d["ship_vehicles"])

    def test_hangar_refit_voids_the_evidence(self):
        # Hangar removed then refitted: what's in it now is unknown, even if
        # the same module came back (the livery pick writes no event).
        d = _events(_loadout("2026-09-01T00:00:00Z", 48, bays=["int_largebuggybay_size2_class3_free"]),
                    {"timestamp": "2026-09-01T01:00:00Z", **self.RHINO},
                    _loadout("2026-12-17T21:13:46Z", 48),
                    _loadout("2026-12-17T21:14:22Z", 48, bays=["int_largebuggybay_size2_class3_free"]))
        self.assertNotIn(48, d["ship_vehicles"])

    def test_refit_of_one_hangar_kind_keeps_the_other(self):
        bays = ["int_fighterbaymk2_size5_class1_free", "int_mkiilargebuggybay_size4_class3_free"]
        d = _events(_loadout("2026-08-01T00:00:00Z", 49, ship="explorer_nx", bays=bays),
                    {"timestamp": "2026-08-01T01:00:00Z", "event": "LaunchFighter", "Loadout": "base", "ID": 89},
                    _loadout("2026-09-01T00:00:00Z", 49, ship="explorer_nx",
                             bays=bays + ["int_mkiilargebuggybay_size2_class3"]))
        self.assertIn("fighter", d["ship_vehicles"][49])

    def test_nomad_dock_in_srv_loadout_still_credits_the_mothership(self):
        # The Nomad writes its own Loadout ("Lander01") while you fly it; that
        # mustn't be mistaken for the ship you'll dock it back into.
        d = _events(_loadout("2026-12-08T00:00:00Z", 49, ship="explorer_nx",
                             bays=["int_fighterbaymk2_size5_class1_free"]),
                    {"timestamp": "2026-12-08T00:10:00Z", "event": "LaunchFighter", "Loadout": "base", "ID": 89},
                    {"timestamp": "2026-12-08T00:10:05Z", "event": "Loadout", "Ship": "Lander01", "ShipID": 89, "Modules": []},
                    {"timestamp": "2026-12-08T00:30:00Z", "event": "DockSRV", "SRVType": "lander01",
                     "SRVType_Localised": "Nomad", "ID": 89})
        v = d["ship_vehicles"][49]["fighter"]
        self.assertEqual(v["type_name"], "Nomad")
        self.assertEqual(v["how"], "docked")

    def test_unresolvable_fighter_stays_typeless(self):
        d = _events(_loadout("2026-05-01T00:00:00Z", 80, ship="federation_corvette",
                             bays=["int_fighterbay_size7_class1"]),
                    {"timestamp": "2026-05-01T01:00:00Z", "event": "LaunchFighter", "Loadout": "three", "ID": 42})
        v = d["ship_vehicles"][80]["fighter"]
        self.assertIsNone(v["type"])
        self.assertEqual(v["loadout"], "three")


if __name__ == "__main__":
    unittest.main()
