"""conflict_zones.py — space CZ reconstruction from drop, bonds, and leaving.

Event shapes are copied from a real High CZ in Tsetiaci (2026-09-24)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import conflict_zones


def drop(ts, type_="$Warzone_PointRace_High:#index=1;", loc="Conflict Zone [High Intensity]", system="Tsetiaci"):
    return {"timestamp": ts, "event": "SupercruiseDestinationDrop", "Type": type_,
            "Type_Localised": loc, "Threat": 0, "_system": system}


def bond(ts, reward=47025, side="Tsetiaci Pirates", enemy="The Ken'Tarii Mandate"):
    return {"timestamp": ts, "event": "FactionKillBond", "Reward": reward,
            "AwardingFaction": side, "VictimFaction": enemy, "_system": "Tsetiaci"}


def leave(ts, event="SupercruiseEntry"):
    return {"timestamp": ts, "event": event, "_system": "Tsetiaci"}


class TestIntensity(unittest.TestCase):

    def test_suffixes(self):
        self.assertEqual(conflict_zones._intensity("$Warzone_PointRace_High:#index=1;"), "High")
        self.assertEqual(conflict_zones._intensity("$Warzone_PointRace_Med:#index=1;"), "Medium")
        self.assertEqual(conflict_zones._intensity("$Warzone_PointRace_Low:#index=1;"), "Low")

    def test_not_a_cz(self):
        self.assertIsNone(conflict_zones._intensity("Elgin Colony"))
        self.assertIsNone(conflict_zones._intensity("$Operations_ExtremeCZ_BodySite_Name:#index=1;"))
        self.assertIsNone(conflict_zones._intensity("$Warzone_TG_High:#index=1;"))
        self.assertIsNone(conflict_zones._intensity(None))

    def test_unknown_suffix_still_a_cz(self):
        self.assertEqual(conflict_zones._intensity("$Warzone_PointRace_VeryHigh:#index=1;"), "Unknown")


def deploy(ts, on_planet=True):
    return {"timestamp": ts, "event": "DropshipDeploy", "StarSystem": "HIP 14480",
            "Body": "HIP 14480 A 3", "OnStation": False, "OnPlanet": on_planet, "_system": "HIP 14480"}


def approach(ts, name="Ledesma Extraction Complex"):
    return {"timestamp": ts, "event": "ApproachSettlement", "Name": name, "_system": "HIP 14480"}


def book(ts, retreat):
    return {"timestamp": ts, "event": "BookDropship", "Retreat": retreat, "_system": "HIP 14480"}


class TestGround(unittest.TestCase):
    """Order copied from Ledesma Extraction Complex, 2026-12-25."""

    def test_one_zone_across_redeploys(self):
        out = conflict_zones.parse_events([
            book("t0", False), leave("t1"), approach("t2"),
            deploy("t3"), bond("t4", 39642), deploy("t5"), bond("t6", 65358), deploy("t7"),
            book("t8", True), leave("t9"), bond("u0"),
        ])
        [z] = out["zones"]
        self.assertTrue(z["ground"])
        self.assertEqual(z["intensity"], "High")
        self.assertEqual((z["system"], z["settlement"]), ("HIP 14480", "Ledesma Extraction Complex"))
        self.assertEqual((z["start"], z["end"], z["end_reason"]), ("t3", "t8", "BookDropship"))
        self.assertEqual((z["kills"], z["bond_total"]), (2, 105000))

    def test_taxi_or_relog_closes_it(self):
        for closer in ("BookTaxi", "LoadGame"):
            [z] = conflict_zones.parse_events([deploy("t1"), bond("t2"), leave("t3", closer), bond("t4")])["zones"]
            self.assertEqual((z["end_reason"], z["kills"]), (closer, 1))

    def test_settlement_not_carried_to_the_next_zone(self):
        out = conflict_zones.parse_events([
            approach("t1"), deploy("t2"), book("t3", True), leave("t4"), deploy("t5")])
        self.assertIsNone(out["zones"][1]["settlement"])

    def test_deploy_off_planet_opens_nothing(self):
        self.assertEqual(conflict_zones.parse_events([deploy("t1", False), bond("t2")])["zones"], [])

    def test_localised_faction_name(self):
        b = {**bond("t2", side="$faction_FrontlineSolutions;"), "AwardingFaction_Localised": "Frontline Solutions"}
        [z] = conflict_zones.parse_events([deploy("t1"), b])["zones"]
        self.assertEqual(z["side"], "Frontline Solutions")

    def test_space_zone_unchanged_by_approach(self):
        [z] = conflict_zones.parse_events([drop("t1"), approach("t2"), bond("t3"), leave("t4")])["zones"]
        self.assertEqual((z["ground"], z["settlement"], z["kills"]), (False, None, 1))


def stats(low=0, med=0, high=0):
    return {"timestamp": "s", "event": "Statistics", "Combat": {
        "ConflictZone_Low": low, "ConflictZone_Medium": med, "ConflictZone_High": high}}


class TestGroundIntensity(unittest.TestCase):

    def zones(self, rewards, before=None, after=None):
        """One ground zone per entry in rewards (None = no kills)."""
        evs = [before]
        for r in rewards:
            evs += [deploy("t1"), bond("t2", r) if r else None, book("t3", True)]
        out = conflict_zones.parse_events([e for e in evs + [after] if e])["zones"]
        return [(z["intensity"], z["counter_intensity"]) for z in out]

    def test_bond_size_needs_no_login(self):
        # Lowest and highest amounts seen at each intensity.
        for name, rewards in (("Low", (1896, 4172)), ("Medium", (11858, 33762)), ("High", (39642, 87362))):
            self.assertEqual(self.zones(rewards), [(name, None)] * 2)

    def test_most_bonds_decide(self):
        evs = [deploy("t1"), bond("t2", 13682), bond("t3", 40000), bond("t4", 18788)]
        [z] = conflict_zones.parse_events(evs)["zones"]     # still in the zone
        self.assertEqual(z["intensity"], "Medium")

    def test_counter_agrees(self):
        self.assertEqual(self.zones([13682], stats(2), stats(2, 2)), [("Medium", None)])

    def test_counter_disagrees(self):
        self.assertEqual(self.zones([13682], stats(2), stats(2, 0, 2)), [("Medium", "High")])

    def test_counter_too_vague_to_disagree(self):
        self.assertEqual(self.zones([13682, 13682], stats(), stats(2)), [("Medium", None)] * 2)
        self.assertEqual(self.zones([13682], stats(), stats(2, 0, 2)), [("Medium", None)])
        self.assertEqual(self.zones([13682], stats(4), stats(0, 0, 2)), [("Medium", None)])

    def test_no_bonds_falls_back_to_counter(self):
        self.assertEqual(self.zones([None], stats(), stats(2)), [("Low", None)])
        self.assertEqual(self.zones([None], stats(), stats()), [(None, None)])
        self.assertEqual(self.zones([None]), [(None, None)])

    def test_reading_without_counts_is_skipped(self):
        empty = {"timestamp": "s", "event": "Statistics", "Combat": {}}
        [z] = conflict_zones.parse_events(
            [stats(), deploy("t1"), book("t2", True), empty, stats(2)])["zones"]
        self.assertEqual(z["intensity"], "Low")

    def test_space_zone_keeps_its_own(self):
        [z] = conflict_zones.parse_events([stats(), drop("t1"), leave("t2"), stats(2)])["zones"]
        self.assertEqual(z["intensity"], "High")


def cash(ts, amount, faction="Tsetiaci Pirates"):
    return {"timestamp": ts, "event": "RedeemVoucher", "Type": "CombatBond", "Amount": amount, "Faction": faction}


class TestTurnedIn(unittest.TestCase):

    def paid(self, *events):
        return [z["turned_in"] for z in conflict_zones.parse_events(list(events))["zones"]]

    def ground(self, *bonds):
        return [deploy("t1"), *bonds, book("t3", True)]

    def test_only_source_gets_the_cash_in(self):
        self.assertEqual(self.paid(*self.ground(bond("t2", 100)), cash("t4", 500)), [500])
        self.assertEqual(self.paid(*self.ground(bond("t2", 100))), [None])

    def test_each_cash_in_goes_to_its_own_zone(self):
        one = self.ground(bond("t2"))
        self.assertEqual(self.paid(*one, cash("t4", 500), *one, cash("t5", 700)), [500, 700])

    def test_shared_cash_in_goes_to_nobody(self):
        one = self.ground(bond("t2"))
        self.assertEqual(self.paid(*one, *one, cash("t4", 500)), [None, None])
        self.assertEqual(self.paid(bond("t0"), *one, cash("t4", 500)), [None])
        self.assertEqual(self.paid(drop("t0"), bond("t0"), *one, cash("t4", 500)), [None, None])

    def test_other_faction_does_not_count(self):
        one = self.ground(bond("t2"))
        self.assertEqual(self.paid(bond("t0", side="Else"), *one, cash("t4", 9, "Else"), cash("t5", 500)), [500])
        self.assertEqual(self.paid(*one, cash("t4", 9, "Else")), [None])

    def test_unlogged_sources_cloud_it(self):
        one = self.ground(bond("t2"))
        self.assertEqual(self.paid(*one, drop("t4", "$Operations_Depot:#index=1;"), cash("t5", 500)), [None])
        self.assertEqual(self.paid(*one, leave("t4", "Died"), cash("t5", 500)), [None])
        self.assertEqual(self.paid(*one, *self.ground(), cash("t5", 500)), [None, None])

    def test_space_zone_never_claims_one(self):
        self.assertEqual(self.paid(drop("t1"), bond("t2"), leave("t3"), cash("t4", 500)), [None])


class TestParse(unittest.TestCase):

    def test_one_zone_from_drop_to_supercruise(self):
        out = conflict_zones.parse_events([
            drop("2026-09-24T13:48:36Z"),
            bond("2026-09-24T13:50:07Z", 47025),
            bond("2026-09-24T13:50:50Z", 27034),
            leave("2026-09-24T14:12:56Z"),
        ])
        [z] = out["zones"]
        self.assertEqual(z["start"], "2026-09-24T13:48:36Z")
        self.assertEqual(z["end"], "2026-09-24T14:12:56Z")
        self.assertEqual(z["end_reason"], "SupercruiseEntry")
        self.assertEqual(z["system"], "Tsetiaci")
        self.assertEqual(z["intensity"], "High")
        self.assertEqual(z["kills"], 2)
        self.assertEqual(z["bond_total"], 74059)
        self.assertEqual(z["side"], "Tsetiaci Pirates")
        self.assertEqual(z["enemy"], "The Ken'Tarii Mandate")
        self.assertFalse(z["died"])

    def test_bonds_outside_a_zone_are_ignored(self):
        out = conflict_zones.parse_events([
            bond("t0"),
            drop("t1"), bond("t2"), leave("t3"),
            bond("t4"),
        ])
        self.assertEqual(out["zones"][0]["kills"], 1)

    def test_death_closes_and_flags(self):
        out = conflict_zones.parse_events([drop("t1"), bond("t2"), leave("t3", "Died")])
        z = out["zones"][0]
        self.assertTrue(z["died"])
        self.assertEqual(z["end_reason"], "Died")

    def test_next_drop_closes_previous_zone(self):
        out = conflict_zones.parse_events([
            drop("t1"), bond("t2"),
            drop("t3", "$Warzone_PointRace_Med:#index=1;", "Conflict Zone [Medium Intensity]"),
            bond("t4"), bond("t5"), leave("t6"),
        ])
        self.assertEqual([(z["intensity"], z["kills"], z["end_reason"]) for z in out["zones"]],
                         [("High", 1, "next_drop"), ("Medium", 2, "SupercruiseEntry")])

    def test_ordinary_drop_closes_zone_without_opening_one(self):
        out = conflict_zones.parse_events([drop("t1"), bond("t2"), drop("t3", "Elgin Colony", None), bond("t4")])
        self.assertEqual(len(out["zones"]), 1)
        self.assertEqual(out["zones"][0]["kills"], 1)

    def test_still_in_zone_has_no_end(self):
        out = conflict_zones.parse_events([drop("t1"), bond("t2")])
        z = out["zones"][0]
        self.assertIsNone(z["end"])
        self.assertEqual(z["kills"], 1)

    def test_zero_kill_zone_is_kept(self):
        out = conflict_zones.parse_events([drop("t1"), leave("t2")])
        z = out["zones"][0]
        self.assertEqual(z["kills"], 0)
        self.assertIsNone(z["side"])

    def test_bonds_kept_per_kill(self):
        out = conflict_zones.parse_events([drop("t1"), bond("t2", 100), leave("t3")])
        self.assertEqual(out["zones"][0]["bonds"][0]["reward"], 100)


class TestRedemptions(unittest.TestCase):

    def test_single_faction_shape(self):
        # The shape the game wrote on 2026-09-24.
        out = conflict_zones.parse_events([{
            "timestamp": "2026-09-24T14:18:53Z", "event": "RedeemVoucher", "Type": "CombatBond",
            "Amount": 3532508, "Faction": "Tsetiaci Pirates", "_system": "Tsetiaci"}])
        [r] = out["redemptions"]
        self.assertEqual(r["amount"], 3532508)
        self.assertEqual(r["factions"], [{"faction": "Tsetiaci Pirates", "amount": 3532508}])

    def test_factions_list_shape(self):
        out = conflict_zones.parse_events([{
            "timestamp": "t", "event": "RedeemVoucher", "Type": "CombatBond", "Amount": 10,
            "Factions": [{"Faction": "A", "Amount": 4}, {"Faction": "B", "Amount": 6}]}])
        self.assertEqual([f["faction"] for f in out["redemptions"][0]["factions"]], ["A", "B"])

    def test_bounty_vouchers_ignored(self):
        out = conflict_zones.parse_events([{
            "timestamp": "t", "event": "RedeemVoucher", "Type": "bounty", "Amount": 10,
            "Factions": [{"Faction": "", "Amount": 10}]}])
        self.assertEqual(out["redemptions"], [])


class TestSummary(unittest.TestCase):

    def test_newest_first(self):
        parsed = conflict_zones.parse_events([
            drop("2026-09-18T09:00:00Z"), bond("2026-09-18T09:05:00Z"), leave("2026-09-18T09:20:00Z"),
            drop("2026-09-24T13:48:36Z"), bond("2026-09-24T13:50:00Z"), leave("2026-09-24T14:12:56Z"),
        ])
        out = conflict_zones.summary(parsed)
        self.assertEqual([z["start"][:10] for z in out["zones"]], ["2026-09-24", "2026-09-18"])

    def test_empty(self):
        self.assertEqual(conflict_zones.summary(None), {"zones": [], "redemptions": []})


if __name__ == "__main__":
    unittest.main()
