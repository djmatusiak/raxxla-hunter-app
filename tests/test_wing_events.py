"""wing_events.parse_events() — pure function over raw journal event dicts,
same contract as mining_events.py/combat_events.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import wing_events


class TestWingInvite(unittest.TestCase):

    def test_fields_captured(self):
        ev = {"timestamp": "t", "event": "WingInvite", "Name": "Wingmate"}
        row = wing_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "invited")
        self.assertEqual(row["name"], "Wingmate")


class TestWingJoin(unittest.TestCase):

    def test_others_captured(self):
        ev = {"timestamp": "t", "event": "WingJoin", "Others": ["A", "B"]}
        row = wing_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "joined")
        self.assertEqual(row["others"], ["A", "B"])

    def test_missing_others_is_empty_not_a_crash(self):
        row = wing_events.parse_events([{"timestamp": "t", "event": "WingJoin"}])[0]
        self.assertEqual(row["others"], [])


class TestWingAdd(unittest.TestCase):

    def test_name_captured(self):
        ev = {"timestamp": "t", "event": "WingAdd", "Name": "Wingmate"}
        row = wing_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "member_added")
        self.assertEqual(row["name"], "Wingmate")


class TestWingLeave(unittest.TestCase):

    def test_no_fields_needed(self):
        row = wing_events.parse_events([{"timestamp": "t", "event": "WingLeave"}])[0]
        self.assertEqual(row["kind"], "left")


class TestSequenceAndOrdering(unittest.TestCase):

    def test_real_sequence_from_a_live_journal(self):
        events = [
            {"timestamp": "2026-03-07T23:13:18Z", "event": "WingInvite", "Name": "Wingmate"},
            {"timestamp": "2026-03-07T23:13:28Z", "event": "WingJoin", "Others": ["Wingmate"]},
            {"timestamp": "2026-03-07T23:41:33Z", "event": "WingLeave"},
        ]
        log = wing_events.parse_events(events)
        self.assertEqual([r["kind"] for r in log], ["invited", "joined", "left"])

    def test_irrelevant_events_ignored(self):
        self.assertEqual(wing_events.parse_events([{"timestamp": "t", "event": "FSDJump"}]), [])

    def test_empty_input(self):
        self.assertEqual(wing_events.parse_events([]), [])


if __name__ == "__main__":
    unittest.main()
