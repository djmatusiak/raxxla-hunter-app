"""combat_events.parse_events() — pure function over raw journal event dicts,
same contract as mining_events.parse_events() (see
plans/combat-trading-mining-tabs.md, Phase 5)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import combat_events


class TestThargoidBonds(unittest.TestCase):
    """The journal never names the Thargoid; the bond's fixed value does."""

    def bond(self, reward, faction="$faction_Thargoid;"):
        return combat_events.parse_events([{
            "timestamp": "2026-06-20T03:47:00Z", "event": "FactionKillBond",
            "Reward": reward, "AwardingFaction": "$faction_PilotsFederation;",
            "VictimFaction": faction}])[0]

    def test_value_names_the_variant(self):
        for reward, kind in [(80_000, "Scout"), (8_000_000, "Cyclops"), (24_000_000, "Basilisk"),
                             (40_000_000, "Medusa"), (60_000_000, "Hydra"), (15_000_000, "Orthrus")]:
            self.assertEqual(self.bond(reward)["thargoid"], kind)

    def test_unknown_value_is_still_a_thargoid(self):
        self.assertEqual(self.bond(123_456)["thargoid"], "Thargoid")

    def test_human_bond_has_no_type(self):
        self.assertIsNone(self.bond(80_000, "Some Faction")["thargoid"])

    def test_faction_reads_as_words(self):
        self.assertEqual(self.bond(80_000)["victim_faction"], "Thargoids")


class TestBounty(unittest.TestCase):

    def test_fields_captured(self):
        ev = {
            "timestamp": "2018-04-17T11:11:02Z", "event": "Bounty",
            "Rewards": [{"Faction": "Some Faction", "Reward": 5000}],
            "Target": "eagle", "TotalReward": 5000, "VictimFaction": "Enemy Faction",
        }
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "bounty")
        self.assertEqual(row["target"], "eagle")
        self.assertEqual(row["total_reward"], 5000)
        self.assertEqual(row["victim_faction"], "Enemy Faction")
        self.assertEqual(row["rewards"], [{"faction": "Some Faction", "reward": 5000}])
        self.assertFalse(row["on_foot"])

    def test_ship_targets_are_not_on_foot(self):
        for target in ("eagle", "python_nx", "viper_mkiv", "cobramkiii", "typex_2", "krait_light"):
            ev = {"timestamp": "t", "event": "Bounty", "Target": target, "TotalReward": 1}
            self.assertFalse(combat_events.parse_events([ev])[0]["on_foot"], target)

    def test_suit_targets_are_on_foot(self):
        # The 5 Odyssey suit archetypes, each seen at multiple grades in a
        # real journal — every one contains "suitai".
        for target in ("assaultsuitai_class2", "closesuitai_class1",
                       "heavysuitai_class3", "lightassaultsuitai_class4",
                       "rangedsuitai_class5"):
            ev = {"timestamp": "t", "event": "Bounty", "Target": target, "TotalReward": 1}
            self.assertTrue(combat_events.parse_events([ev])[0]["on_foot"], target)

    def test_missing_target_is_not_on_foot(self):
        ev = {"timestamp": "t", "event": "Bounty", "TotalReward": 1}
        self.assertFalse(combat_events.parse_events([ev])[0]["on_foot"])

    def test_missing_rewards_list_is_empty_not_a_crash(self):
        row = combat_events.parse_events([{"timestamp": "t", "event": "Bounty"}])[0]
        self.assertEqual(row["rewards"], [])


class TestFactionKillBond(unittest.TestCase):

    def test_fields_captured(self):
        ev = {"timestamp": "t", "event": "FactionKillBond", "Reward": 12000,
              "AwardingFaction": "Ours", "VictimFaction": "Theirs"}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "combat_bond")
        self.assertEqual(row["reward"], 12000)
        self.assertEqual(row["awarding_faction"], "Ours")
        self.assertEqual(row["victim_faction"], "Theirs")


class TestPVPKill(unittest.TestCase):

    def test_fields_captured(self):
        ev = {"timestamp": "t", "event": "PVPKill", "Victim": "CMDR Somebody", "CombatRank": 5}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "pvp_kill")
        self.assertEqual(row["victim"], "CMDR Somebody")
        self.assertEqual(row["combat_rank"], 5)


class TestInterdicted(unittest.TestCase):

    def test_fields_captured_as_the_target(self):
        ev = {"timestamp": "t", "event": "Interdicted", "Submitted": False,
              "Interdictor": "CMDR Attacker", "IsPlayer": True}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "interdicted")
        self.assertFalse(row["submitted"])
        self.assertEqual(row["interdictor"], "CMDR Attacker")
        self.assertTrue(row["is_player"])

    def test_npc_faction_and_power_optional_fields(self):
        ev = {"timestamp": "t", "event": "Interdicted", "Submitted": True,
              "Interdictor": "Pirate Lord", "IsPlayer": False,
              "Faction": "Some Pirates", "Power": "Some Power"}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["faction"], "Some Pirates")
        self.assertEqual(row["power"], "Some Power")


class TestInterdiction(unittest.TestCase):

    def test_fields_captured_as_the_attacker(self):
        ev = {"timestamp": "t", "event": "Interdiction", "Success": True,
              "Interdicted": "CMDR Target", "IsPlayer": True}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "interdiction")
        self.assertTrue(row["success"])
        self.assertEqual(row["interdicted"], "CMDR Target")


class TestCommitCrime(unittest.TestCase):

    def test_fine_type_crime(self):
        ev = {"timestamp": "t", "event": "CommitCrime", "CrimeType": "fireInNoFireZone",
              "Faction": "Jarildekald Public Industry", "Fine": 100}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "crime")
        self.assertEqual(row["crime_type"], "fireInNoFireZone")
        self.assertEqual(row["fine"], 100)
        self.assertIsNone(row["bounty"])

    def test_murder_type_crime_has_victim_and_bounty(self):
        ev = {"timestamp": "t", "event": "CommitCrime", "CrimeType": "murder",
              "Faction": "Brihasatsa Exchange", "Victim": "$ShipName_Police_Federation;",
              "Bounty": 130400}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual(row["victim"], "$ShipName_Police_Federation;")
        self.assertEqual(row["bounty"], 130400)
        self.assertIsNone(row["fine"])
        self.assertIsNone(row["confirmed"])   # pre-4.5: confirmation didn't exist

    def test_45_empty_jurisdictions_duplicate_is_dropped(self):
        ev = {"timestamp": "2026-12-14T05:25:12Z", "event": "CommitCrime",
              "CrimeType": "onFoot_recklessEndangerment", "Jurisdictions": []}
        self.assertEqual(combat_events.parse_events([ev]), [])

    def test_45_jurisdictions_shape(self):
        # Real event, 2026-12-13 Indongo Resolve: faction/bounty moved into
        # Jurisdictions[] with a per-faction Confirmed flag.
        ev = {"timestamp": "2026-12-13T04:09:38Z", "event": "CommitCrime", "CrimeType": "onFoot_murder",
              "Victim": "Carlee Pickett", "Jurisdictions": [
                  {"Type": "Faction", "Name": "Elysia Transport Corporation", "FactionID": 633809572570,
                   "Bounty": 25000, "Confirmed": False, "Hostile": False}],
              "_place": {"settlement": "Indongo Resolve", "body": "Synuefai HR-T d4-7 6"}}
        row = combat_events.parse_events([ev])[0]
        self.assertEqual((row["faction"], row["bounty"], row["fine"], row["confirmed"]),
                         ("Elysia Transport Corporation", 25000, None, False))
        self.assertEqual((row["settlement"], row["body"]), ("Indongo Resolve", "Synuefai HR-T d4-7 6"))
        self.assertEqual(row["jurisdictions"][0]["confirmed"], False)


class TestSystemAttribution(unittest.TestCase):
    """None of these events carry a system field of their own — parser.py
    injects `_system` (see module docstring); every kind must pass it
    through as `system`."""

    def test_system_carried_for_every_kind(self):
        cases = [
            {"event": "Bounty", "Target": "eagle", "TotalReward": 1},
            {"event": "FactionKillBond", "Reward": 1},
            {"event": "PVPKill", "Victim": "CMDR X"},
            {"event": "Interdicted", "Interdictor": "X", "IsPlayer": True},
            {"event": "Interdiction", "Interdicted": "X", "IsPlayer": True},
            {"event": "CommitCrime", "CrimeType": "murder"},
        ]
        for ev in cases:
            with self.subTest(event=ev["event"]):
                row = combat_events.parse_events(
                    [{"timestamp": "t", "_system": "Deciat", **ev}])[0]
                self.assertEqual(row["system"], "Deciat")

    def test_missing_system_is_none_not_a_crash(self):
        row = combat_events.parse_events(
            [{"timestamp": "t", "event": "Bounty", "Target": "eagle", "TotalReward": 1}])[0]
        self.assertIsNone(row["system"])


class TestSequenceAndOrdering(unittest.TestCase):

    def test_interdiction_then_kill_sequence(self):
        events = [
            {"timestamp": "2026-07-20T01:00:00Z", "event": "Interdicted",
             "Submitted": True, "Interdictor": "Pirate", "IsPlayer": False},
            {"timestamp": "2026-07-20T01:01:00Z", "event": "Bounty",
             "Target": "pirate", "TotalReward": 5000},
        ]
        log = combat_events.parse_events(events)
        self.assertEqual([r["kind"] for r in log], ["interdicted", "bounty"])

    def test_irrelevant_events_ignored(self):
        self.assertEqual(combat_events.parse_events([{"timestamp": "t", "event": "FSDJump"}]), [])

    def test_empty_input(self):
        self.assertEqual(combat_events.parse_events([]), [])


if __name__ == "__main__":
    unittest.main()
