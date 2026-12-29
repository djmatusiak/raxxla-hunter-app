"""suit_events.parse_events() / build_state() — pure functions over raw
journal event dicts, same contract as combat_events.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import suit_events


def _suit_loadout(**overrides):
    ev = {
        "timestamp": "2026-08-08T22:43:34Z", "event": "SuitLoadout",
        "SuitID": 1864341362870299, "SuitName": "utilitysuit_class5",
        "SuitName_Localised": "$UtilitySuit_Class1_Name;",
        "SuitMods": ["suit_increasedammoreserves"],
        "LoadoutID": 4293000002, "LoadoutName": "G5 Maverick",
        "Modules": [
            {"SlotName": "PrimaryWeapon1", "SuitModuleID": 1850558902744358,
             "ModuleName": "wpn_m_assaultrifle_plasma_fauto",
             "ModuleName_Localised": "Manticore Oppressor", "Class": 5,
             "WeaponMods": ["weapon_suppression_pressurised"]},
        ],
    }
    ev.update(overrides)
    return ev


class TestSuitLabel(unittest.TestCase):

    def test_known_prefixes_map_to_brand_names(self):
        self.assertEqual(suit_events.suit_label("explorationsuit_class5"), "Artemis Suit")
        self.assertEqual(suit_events.suit_label("tacticalsuit_class3"), "Dominator Suit")
        self.assertEqual(suit_events.suit_label("utilitysuit_class2"), "Maverick Suit")

    def test_unrecognised_prefix_falls_back_to_the_internal_name(self):
        self.assertEqual(suit_events.suit_label("mysterysuit_class1"), "mysterysuit_class1")

    def test_none_is_handled(self):
        self.assertEqual(suit_events.suit_label(None), "Unknown Suit")


class TestParseEvents(unittest.TestCase):

    def test_suit_loadout_captures_brand_name_not_the_placeholder(self):
        row = suit_events.parse_events([_suit_loadout()])[0]
        self.assertEqual(row["kind"], "suit_loadout")
        self.assertEqual(row["suit_name"], "Maverick Suit")
        self.assertEqual(row["suit_class"], 5)
        self.assertEqual(row["loadout_name"], "G5 Maverick")
        self.assertEqual(row["modules"][0]["name"], "Manticore Oppressor")
        self.assertEqual(row["modules"][0]["class"], 5)

    def test_switch_suit_loadout_uses_its_own_kind(self):
        row = suit_events.parse_events(
            [_suit_loadout(event="SwitchSuitLoadout")])[0]
        self.assertEqual(row["kind"], "switch_suit_loadout")

    def test_upgrade_weapon_captures_new_class_and_cost(self):
        ev = {"timestamp": "t", "event": "UpgradeWeapon",
              "Name": "wpn_s_pistol_plasma_charged", "Name_Localised": "Manticore Tormentor",
              "SuitModuleID": 1850375004638195, "Class": 5, "Cost": 2500000}
        row = suit_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "upgrade_weapon")
        self.assertEqual(row["weapon_name"], "Manticore Tormentor")
        self.assertEqual(row["weapon_class"], 5)
        self.assertEqual(row["cost"], 2500000)

    def test_upgrade_suit_captures_new_class(self):
        ev = {"timestamp": "t", "event": "UpgradeSuit",
              "Name": "tacticalsuit_class4", "SuitID": 42, "Class": 5, "Cost": 7500000}
        row = suit_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "upgrade_suit")
        self.assertEqual(row["suit_name"], "Dominator Suit")
        self.assertEqual(row["suit_class"], 5)

    def test_consecutive_identical_suit_loadouts_are_collapsed_to_the_first(self):
        rows = suit_events.parse_events([
            _suit_loadout(timestamp="t1"),
            _suit_loadout(timestamp="t2"),
            _suit_loadout(timestamp="t3"),
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["timestamp"], "t1")

    def test_a_switch_back_to_the_same_loadout_is_also_collapsed(self):
        rows = suit_events.parse_events([
            _suit_loadout(timestamp="t1"),
            _suit_loadout(timestamp="t2", event="SwitchSuitLoadout"),
        ])
        self.assertEqual(len(rows), 1)

    def test_an_actual_change_still_logs_after_a_run_of_duplicates(self):
        rows = suit_events.parse_events([
            _suit_loadout(timestamp="t1"),
            _suit_loadout(timestamp="t2"),
            _suit_loadout(timestamp="t3", LoadoutName="G6 Maverick", LoadoutID=999),
        ])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["loadout_name"], "G6 Maverick")

    def test_switching_to_a_different_loadout_with_identical_gear_still_logs(self):
        """Two differently-named loadouts that happen to carry the same
        modules are a real switch, not a re-declaration — LoadoutID is part
        of the dedup signature specifically so this isn't collapsed."""
        rows = suit_events.parse_events([
            _suit_loadout(timestamp="t1", LoadoutID=1, LoadoutName="A"),
            _suit_loadout(timestamp="t2", LoadoutID=2, LoadoutName="B"),
        ])
        self.assertEqual(len(rows), 2)

    def test_create_suit_loadout_uses_its_own_kind(self):
        row = suit_events.parse_events([_suit_loadout(event="CreateSuitLoadout")])[0]
        self.assertEqual(row["kind"], "loadout_created")

    def test_delete_suit_loadout_captures_id_and_name(self):
        ev = {"timestamp": "t", "event": "DeleteSuitLoadout", "SuitID": 42,
              "SuitName": "utilitysuit_class3", "LoadoutID": 4293000004,
              "LoadoutName": "g2 maverick NV"}
        row = suit_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "loadout_deleted")
        self.assertEqual(row["loadout_id"], 4293000004)
        self.assertEqual(row["loadout_name"], "g2 maverick NV")

    def test_loadout_equip_module_captures_the_slot_and_weapon(self):
        ev = {"timestamp": "t", "event": "LoadoutEquipModule",
              "LoadoutName": "BlackOp Dominator", "LoadoutID": 4293000000,
              "SuitID": 1, "SuitName": "tacticalsuit_class3",
              "SlotName": "PrimaryWeapon2", "ModuleName": "wpn_m_shotgun_plasma_doublebarrel",
              "ModuleName_Localised": "Manticore Intimidator", "Class": 3,
              "SuitModuleID": 999}
        row = suit_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "loadout_equip_module")
        self.assertEqual(row["slot"], "PrimaryWeapon2")
        self.assertEqual(row["weapon_name"], "Manticore Intimidator")

    def test_sell_weapon_captures_price(self):
        ev = {"timestamp": "t", "event": "SellWeapon", "Name": "wpn_x",
              "Name_Localised": "Old Gun", "SuitModuleID": 99, "Price": 135000}
        row = suit_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "sell_weapon")
        self.assertEqual(row["price"], 135000)


class TestBuildState(unittest.TestCase):

    def test_loadout_reflects_latest_suit_loadout(self):
        state = suit_events.build_state([_suit_loadout()])
        self.assertEqual(len(state["loadouts"]), 1)
        lo = state["loadouts"][0]
        self.assertEqual(lo["loadout_name"], "G5 Maverick")
        self.assertEqual(lo["suit_name"], "Maverick Suit")
        self.assertEqual(lo["modules"][0]["name"], "Manticore Oppressor")

    def test_upgrade_weapon_bumps_the_class_of_a_weapon_already_seen_in_a_loadout(self):
        events = [
            _suit_loadout(),  # introduces SuitModuleID 1850558902744358 at Class 5
            {"timestamp": "t2", "event": "UpgradeWeapon",
             "Name": "wpn_m_assaultrifle_plasma_fauto", "Name_Localised": "Manticore Oppressor",
             "SuitModuleID": 1850558902744358, "Class": 5, "Cost": 6250000},
        ]
        state = suit_events.build_state(events)
        weapon = next(w for w in state["weapons"] if w["suit_module_id"] == 1850558902744358)
        self.assertEqual(weapon["class"], 5)

    def test_sell_weapon_removes_it_from_current_state(self):
        events = [
            {"timestamp": "t1", "event": "BuyWeapon", "Name": "wpn_x", "Name_Localised": "Karma C-44",
             "SuitModuleID": 111, "Class": 3, "Price": 5625000},
            {"timestamp": "t2", "event": "SellWeapon", "Name": "wpn_x", "Name_Localised": "Karma C-44",
             "SuitModuleID": 111, "Price": 135000},
        ]
        state = suit_events.build_state(events)
        self.assertEqual(state["weapons"], [])

    def test_sell_suit_removes_it_from_current_state(self):
        events = [
            {"timestamp": "t1", "event": "BuySuit", "Name": "tacticalsuit_class3",
             "SuitID": 42, "SuitMods": [], "Price": 150000},
            {"timestamp": "t2", "event": "SellSuit", "Name": "tacticalsuit_class3",
             "SuitID": 42, "SuitMods": [], "Price": 450000},
        ]
        state = suit_events.build_state(events)
        self.assertEqual(state["suits"], [])

    def test_suits_still_owned_after_buying_and_selling_a_different_one(self):
        events = [
            {"timestamp": "t1", "event": "BuySuit", "Name": "explorationsuit_class5",
             "SuitID": 1, "SuitMods": [], "Price": 150000},
            {"timestamp": "t2", "event": "BuySuit", "Name": "tacticalsuit_class3",
             "SuitID": 2, "SuitMods": [], "Price": 150000},
            {"timestamp": "t3", "event": "SellSuit", "Name": "tacticalsuit_class3",
             "SuitID": 2, "SuitMods": [], "Price": 450000},
        ]
        state = suit_events.build_state(events)
        self.assertEqual([s["suit_id"] for s in state["suits"]], [1])

    def test_deleted_loadout_is_removed_from_current_state(self):
        events = [
            _suit_loadout(LoadoutID=4293000004, LoadoutName="g2 maverick NV"),
            {"timestamp": "t2", "event": "DeleteSuitLoadout", "SuitID": 1864341362870299,
             "SuitName": "utilitysuit_class5", "LoadoutID": 4293000004,
             "LoadoutName": "g2 maverick NV"},
        ]
        state = suit_events.build_state(events)
        self.assertEqual(state["loadouts"], [])

    def test_deleted_loadout_id_can_be_reused_by_a_later_create(self):
        events = [
            _suit_loadout(LoadoutID=2, LoadoutName="Maverick"),
            {"timestamp": "t2", "event": "DeleteSuitLoadout", "SuitID": 1,
             "SuitName": "x", "LoadoutID": 2, "LoadoutName": "Maverick"},
            _suit_loadout(event="CreateSuitLoadout", LoadoutID=2, LoadoutName="G5 Maverick"),
        ]
        state = suit_events.build_state(events)
        self.assertEqual(len(state["loadouts"]), 1)
        self.assertEqual(state["loadouts"][0]["loadout_name"], "G5 Maverick")

    def test_loadout_equip_module_patches_the_slot_in_place(self):
        events = [
            _suit_loadout(LoadoutID=1, LoadoutName="BlackOp Dominator"),
            {"timestamp": "t2", "event": "LoadoutEquipModule",
             "LoadoutName": "BlackOp Dominator", "LoadoutID": 1,
             "SuitID": 1864341362870299, "SuitName": "utilitysuit_class5",
             "SlotName": "PrimaryWeapon1", "ModuleName": "wpn_m_shotgun_plasma_doublebarrel",
             "ModuleName_Localised": "Manticore Intimidator", "Class": 5,
             "WeaponMods": [], "SuitModuleID": 777},
        ]
        state = suit_events.build_state(events)
        lo = state["loadouts"][0]
        slots = {m["slot"]: m["name"] for m in lo["modules"]}
        self.assertEqual(slots["PrimaryWeapon1"], "Manticore Intimidator")
        weapon = next(w for w in state["weapons"] if w["suit_module_id"] == 777)
        self.assertEqual(weapon["name"], "Manticore Intimidator")

    def test_loadout_equip_module_for_an_unknown_loadout_still_records_the_weapon(self):
        """The loadout it targets was never seen in a full SuitLoadout dump
        (journal history starts mid-loadout) — the weapon should still enter
        the owned-weapons pool even though there's no loadout to patch."""
        events = [
            {"timestamp": "t1", "event": "LoadoutEquipModule",
             "LoadoutName": "Unknown", "LoadoutID": 999,
             "SuitID": 1, "SuitName": "x", "SlotName": "SecondaryWeapon",
             "ModuleName": "wpn_s_pistol_plasma_charged",
             "ModuleName_Localised": "Manticore Tormentor", "Class": 4,
             "WeaponMods": [], "SuitModuleID": 555},
        ]
        state = suit_events.build_state(events)
        self.assertEqual(state["loadouts"], [])
        weapon = next(w for w in state["weapons"] if w["suit_module_id"] == 555)
        self.assertEqual(weapon["name"], "Manticore Tormentor")

    def test_empty_input_yields_empty_state(self):
        state = suit_events.build_state([])
        self.assertEqual(state, {"current_loadout_id": None, "loadouts": [], "suits": [], "weapons": []})

    def test_usage_counts_changes_into_a_loadout_not_refires(self):
        events = [
            _suit_loadout(timestamp="t1", LoadoutID=1, LoadoutName="A"),
            _suit_loadout(timestamp="t2", LoadoutID=1, LoadoutName="A"),  # panel refire
            _suit_loadout(timestamp="t3", event="SwitchSuitLoadout", LoadoutID=2, LoadoutName="B"),
            _suit_loadout(timestamp="t4", event="SwitchSuitLoadout", LoadoutID=1, LoadoutName="A"),
        ]
        state = suit_events.build_state(events)
        by = {lo["loadout_id"]: lo for lo in state["loadouts"]}
        self.assertEqual((by[1]["switches"], by[1]["last_used"]), (2, "t4"))
        self.assertEqual((by[2]["switches"], by[2]["last_used"]), (1, "t3"))
        self.assertEqual(state["current_loadout_id"], 1)

    def test_tailoring_a_loadout_does_not_mark_it_used(self):
        events = [
            _suit_loadout(timestamp="t1", LoadoutID=1, LoadoutName="A"),
            _suit_loadout(timestamp="t2", event="SwitchSuitLoadout", LoadoutID=2, LoadoutName="B"),
            {"timestamp": "t3", "event": "LoadoutEquipModule", "LoadoutName": "A", "LoadoutID": 1,
             "SuitID": 1864341362870299, "SuitName": "utilitysuit_class5", "SlotName": "SecondaryWeapon",
             "ModuleName": "wpn_s_pistol_plasma_charged", "ModuleName_Localised": "Manticore Tormentor",
             "Class": 5, "WeaponMods": [], "SuitModuleID": 9},
        ]
        state = suit_events.build_state(events)
        a = next(lo for lo in state["loadouts"] if lo["loadout_id"] == 1)
        self.assertEqual(a["last_used"], "t1")
        self.assertEqual(state["current_loadout_id"], 2)

    def test_loadout_takes_the_suit_class_after_an_upgrade(self):
        events = [
            _suit_loadout(SuitName="utilitysuit_class3"),
            {"timestamp": "t2", "event": "UpgradeSuit", "SuitID": 1864341362870299,
             "Name": "utilitysuit_class4", "Class": 4, "Cost": 1},
        ]
        self.assertEqual(suit_events.build_state(events)["loadouts"][0]["suit_class"], 4)

    def test_loadout_weapon_takes_the_class_after_an_upgrade(self):
        events = [
            _suit_loadout(),
            {"timestamp": "t2", "event": "UpgradeWeapon", "SuitModuleID": 1850558902744358,
             "Name": "wpn_m_assaultrifle_plasma_fauto", "Name_Localised": "Manticore Oppressor",
             "Class": 3, "Cost": 1},
        ]
        mods = suit_events.build_state(events)["loadouts"][0]["modules"]
        self.assertEqual(mods[0]["class"], 3)

    def test_deleted_then_recreated_id_starts_fresh(self):
        events = [
            _suit_loadout(LoadoutID=7, LoadoutName="X"),
            {"timestamp": "t2", "event": "DeleteSuitLoadout", "SuitID": 1, "SuitName": "x",
             "LoadoutID": 7, "LoadoutName": "X"},
            _suit_loadout(event="CreateSuitLoadout", LoadoutID=7, LoadoutName="Y"),
        ]
        state = suit_events.build_state(events)
        self.assertEqual(state["loadouts"][0]["switches"], 1)
        self.assertEqual(state["current_loadout_id"], 7)


if __name__ == "__main__":
    unittest.main()
