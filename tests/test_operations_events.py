"""operations_events.parse_events() — pure function over raw journal event
dicts, no journal I/O and no dependency on parser.py's internals."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import operations_events


class TestSiteDrop(unittest.TestCase):

    def test_operations_site_drop_kept(self):
        ev = {"timestamp": "t", "event": "SupercruiseDestinationDrop",
              "Type": "$Operations_CounterAttack_Megaship_name:#index=1;",
              "Type_Localised": "Hijacked Megaship", "_system": "G 188-9"}
        row = operations_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "site_drop")
        self.assertEqual(row["site"], "Hijacked Megaship")
        self.assertEqual(row["system"], "G 188-9")

    def test_ordinary_drop_dropped(self):
        # The overwhelming majority of drops: a USS, a station, a planet —
        # none of them "$Operations_"-prefixed.
        ev = {"timestamp": "t", "event": "SupercruiseDestinationDrop",
              "Type": "$USS_ThreatLevel;", "Type_Localised": "High Threat"}
        self.assertEqual(operations_events.parse_events([ev]), [])

    def test_missing_type_does_not_crash(self):
        ev = {"timestamp": "t", "event": "SupercruiseDestinationDrop"}
        self.assertEqual(operations_events.parse_events([ev]), [])


class TestSiteDocked(unittest.TestCase):

    def test_operations_site_docked_kept(self):
        ev = {"timestamp": "t", "event": "Docked",
              "StationName": "$Operations_Runner_Name:#index=1;",
              "StationName_Localised": "Frontline Runner", "_system": "Akandi"}
        row = operations_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "site_docked")
        self.assertEqual(row["site"], "Frontline Runner")
        self.assertEqual(row["system"], "Akandi")

    def test_ordinary_station_docked_dropped(self):
        ev = {"timestamp": "t", "event": "Docked", "StationName": "Jaques Station"}
        self.assertEqual(operations_events.parse_events([ev]), [])


class TestClues(unittest.TestCase):

    def kinds(self, *events):
        return [(r["kind"], r["site"]) for r in operations_events.parse_events([{"timestamp": "t", **e} for e in events])]

    def test_clues_kept(self):
        self.assertEqual(self.kinds(
            {"event": "FSSSignalDiscovered", "SignalName": "$Operations_ExtremeCZ_BodySite_Name:#index=1;",
             "SignalName_Localised": "Compromised Cargo Depot"},
            {"event": "ApproachSettlement", "Name": "Schmidt Mine"},
            {"event": "Docked", "StationName": "Rescue Ship"},
            {"event": "Disembark", "OnPlanet": True}),
            [("signal", "Compromised Cargo Depot"), ("settlement", "Schmidt Mine"),
             ("rescue_dock", "Rescue Ship"), ("on_foot", None)])

    def test_lookalikes_dropped(self):
        self.assertEqual(self.kinds(
            {"event": "FSSSignalDiscovered", "SignalName": "Rescue Ship Yoshida"},
            {"event": "Docked", "StationName": "Rescue Ship Yoshida"},
            {"event": "Disembark", "OnPlanet": False}), [])

    def test_ordinary_signals_not_even_collected(self):
        self.assertFalse(operations_events.is_relevant({"event": "FSSSignalDiscovered", "SignalName": "Sol"}))
        self.assertTrue(operations_events.is_relevant({"event": "FSSSignalDiscovered", "SignalName": "$Operations_X;"}))
        self.assertTrue(operations_events.is_relevant({"event": "Docked"}))


class TestSequenceAndOrdering(unittest.TestCase):

    def test_irrelevant_events_ignored(self):
        self.assertEqual(operations_events.parse_events(
            [{"timestamp": "t", "event": "FSDJump", "StarSystem": "Sol"}]), [])

    def test_empty_input(self):
        self.assertEqual(operations_events.parse_events([]), [])


if __name__ == "__main__":
    unittest.main()
