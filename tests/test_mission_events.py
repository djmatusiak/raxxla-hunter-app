"""mission_events.parse_events() — pure function over raw journal event
dicts, same contract as combat_events.py/trading_events.py. Field shapes
verified against the official journal manual and cross-checked against a
live journal's real MissionAccepted Name values."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mission_events


class TestCategory(unittest.TestCase):

    def test_known_patterns_matched(self):
        self.assertEqual(mission_events.category("Mission_Massacre"), "combat")
        self.assertEqual(mission_events.category("Mission_MassacreWing"), "combat")
        self.assertEqual(mission_events.category("Mission_Courier"), "courier")
        self.assertEqual(mission_events.category("Mission_AltruismCredits"), "donation")
        self.assertEqual(mission_events.category("Mission_PassengerBulk_Evacuation"), "passenger")

    def test_unrecognised_name_falls_back_to_other(self):
        self.assertEqual(mission_events.category("Mission_SomethingBrandNew"), "other")

    def test_none_name_falls_back_to_other(self):
        self.assertEqual(mission_events.category(None), "other")

    def test_case_insensitive(self):
        self.assertEqual(mission_events.category("mission_courier_rankemp"), "courier")


class TestMissionAccepted(unittest.TestCase):

    def test_fields_captured(self):
        ev = {
            "timestamp": "2018-02-28T12:06:37Z", "event": "MissionAccepted",
            "Faction": "Official i Bootis Liberty Party",
            "Name": "Mission_DeliveryWing_Agriculture",
            "LocalisedName": "Agricultural supply run: 2280 units of Tea",
            "Commodity": "$Tea_Name;", "Commodity_Localised": "Tea", "Count": 2280,
            "TargetFaction": "Ovid Vision & Co", "DestinationSystem": "Ovid",
            "DestinationStation": "Shriver Platform", "Expiry": "2018-03-01T12:05:53Z",
            "Wing": True, "Reward": 2686155, "MissionID": 65393626,
            "_system": "Sol",
        }
        row = mission_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "accepted")
        self.assertEqual(row["mission_id"], 65393626)
        self.assertEqual(row["name"], "Agricultural supply run: 2280 units of Tea")
        self.assertEqual(row["commodity"], "Tea")
        self.assertEqual(row["count"], 2280)
        self.assertEqual(row["destination_system"], "Ovid")
        self.assertEqual(row["reward"], 2686155)
        self.assertTrue(row["wing"])
        self.assertEqual(row["system"], "Sol")
        self.assertEqual(row["category"], "trade")

    def test_localised_name_falls_back_to_raw_name(self):
        ev = {"timestamp": "t", "event": "MissionAccepted", "Name": "Mission_Massacre"}
        row = mission_events.parse_events([ev])[0]
        self.assertEqual(row["name"], "Mission_Massacre")

    def test_missing_wing_defaults_false(self):
        row = mission_events.parse_events([{"timestamp": "t", "event": "MissionAccepted"}])[0]
        self.assertFalse(row["wing"])


class TestMissionCompleted(unittest.TestCase):

    def test_fields_captured(self):
        ev = {"timestamp": "t", "event": "MissionCompleted", "Faction": "Inara Nexus",
              "Name": "Mission_Courier_Elections_name", "MissionID": 442511682,
              "Reward": 10000, "PermitsAwarded": ["SomePermit"], "_system": "Deciat"}
        row = mission_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "completed")
        self.assertEqual(row["mission_id"], 442511682)
        self.assertEqual(row["reward"], 10000)
        self.assertEqual(row["permits_awarded"], ["SomePermit"])
        self.assertEqual(row["system"], "Deciat")
        self.assertEqual(row["category"], "courier")


class TestMissionFailed(unittest.TestCase):

    def test_fields_captured(self):
        ev = {"timestamp": "t", "event": "MissionFailed", "Name": "Mission_Massacre",
              "MissionID": 1, "Fine": 5000}
        row = mission_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "failed")
        self.assertEqual(row["fine"], 5000)
        self.assertEqual(row["category"], "combat")


class TestMissionAbandoned(unittest.TestCase):

    def test_fields_captured(self):
        ev = {"timestamp": "t", "event": "MissionAbandoned", "Name": "Mission_Collect_name",
              "MissionID": 65343025}
        row = mission_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "abandoned")
        self.assertEqual(row["mission_id"], 65343025)
        self.assertIsNone(row["fine"])


class TestSequenceAndOrdering(unittest.TestCase):

    def test_accepted_then_completed_sequence(self):
        events = [
            {"timestamp": "2026-07-20T01:00:00Z", "event": "MissionAccepted",
             "Name": "Mission_Courier", "MissionID": 1},
            {"timestamp": "2026-07-20T02:00:00Z", "event": "MissionCompleted",
             "Name": "Mission_Courier", "MissionID": 1, "Reward": 5000},
        ]
        log = mission_events.parse_events(events)
        self.assertEqual([r["kind"] for r in log], ["accepted", "completed"])

    def test_irrelevant_events_ignored(self):
        self.assertEqual(mission_events.parse_events([{"timestamp": "t", "event": "FSDJump"}]), [])

    def test_empty_input(self):
        self.assertEqual(mission_events.parse_events([]), [])


if __name__ == "__main__":
    unittest.main()
