"""combat_contacts.build_roster() — pure function over an already-merged
combat log, independent of parsing/merging (see combat_contacts.py's module
docstring for exactly which event kinds count as a confirmed player, and
why Died/CommitCrime are deliberately excluded)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import combat_contacts


class TestContactSources(unittest.TestCase):

    def test_pvp_kill_always_counts(self):
        log = [{"kind": "pvp_kill", "victim": "CMDR Foo", "timestamp": "t"}]
        roster = combat_contacts.build_roster(log)
        self.assertEqual(len(roster), 1)
        self.assertEqual(roster[0]["name"], "CMDR Foo")
        self.assertEqual(roster[0]["kills"], 1)

    def test_interdicted_only_counts_when_is_player_true(self):
        log = [{"kind": "interdicted", "interdictor": "CMDR Bar", "is_player": True, "timestamp": "t"}]
        roster = combat_contacts.build_roster(log)
        self.assertEqual(roster[0]["name"], "CMDR Bar")
        self.assertEqual(roster[0]["times_interdicted_you"], 1)

    def test_interdicted_by_npc_is_excluded(self):
        log = [{"kind": "interdicted", "interdictor": "Pirate Lord", "is_player": False, "timestamp": "t"}]
        self.assertEqual(combat_contacts.build_roster(log), [])

    def test_interdiction_only_counts_when_is_player_true(self):
        log = [{"kind": "interdiction", "interdicted": "CMDR Baz", "is_player": True, "timestamp": "t"}]
        roster = combat_contacts.build_roster(log)
        self.assertEqual(roster[0]["name"], "CMDR Baz")
        self.assertEqual(roster[0]["times_you_interdicted"], 1)

    def test_interdiction_of_npc_is_excluded(self):
        log = [{"kind": "interdiction", "interdicted": "Some NPC", "is_player": False, "timestamp": "t"}]
        self.assertEqual(combat_contacts.build_roster(log), [])

    def test_died_and_crime_never_produce_contacts(self):
        """Neither event reliably distinguishes an NPC from a player in the
        raw journal — must never risk misattributing an NPC's name."""
        log = [
            {"kind": "died", "killer": [{"name": "CMDR Suspicious"}], "timestamp": "t"},
            {"kind": "crime", "victim": "CMDR Also Suspicious", "timestamp": "t"},
        ]
        self.assertEqual(combat_contacts.build_roster(log), [])

    def test_bounty_and_combat_bond_never_produce_contacts(self):
        log = [
            {"kind": "bounty", "target": "Asp Scout", "timestamp": "t"},
            {"kind": "combat_bond", "victim_faction": "Some Faction", "timestamp": "t"},
        ]
        self.assertEqual(combat_contacts.build_roster(log), [])


class TestRosterAggregation(unittest.TestCase):

    def test_multiple_encounters_with_the_same_cmdr_grouped(self):
        log = [
            {"kind": "interdicted", "interdictor": "CMDR Nemesis", "is_player": True, "timestamp": "2026-07-20T01:00:00Z"},
            {"kind": "pvp_kill", "victim": "CMDR Nemesis", "timestamp": "2026-07-20T02:00:00Z"},
        ]
        roster = combat_contacts.build_roster(log)
        self.assertEqual(len(roster), 1)
        c = roster[0]
        self.assertEqual(c["encounter_count"], 2)
        self.assertEqual(c["kills"], 1)
        self.assertEqual(c["times_interdicted_you"], 1)
        self.assertEqual(c["first_seen"], "2026-07-20T01:00:00Z")
        self.assertEqual(c["last_seen"], "2026-07-20T02:00:00Z")
        self.assertEqual(len(c["encounters"]), 2)

    def test_different_cmdrs_kept_separate(self):
        log = [
            {"kind": "pvp_kill", "victim": "CMDR A", "timestamp": "t"},
            {"kind": "pvp_kill", "victim": "CMDR B", "timestamp": "t"},
        ]
        roster = combat_contacts.build_roster(log)
        self.assertEqual({c["name"] for c in roster}, {"CMDR A", "CMDR B"})

    def test_roster_sorted_by_last_seen_descending(self):
        log = [
            {"kind": "pvp_kill", "victim": "CMDR Old", "timestamp": "2026-07-20T01:00:00Z"},
            {"kind": "pvp_kill", "victim": "CMDR New", "timestamp": "2026-07-20T05:00:00Z"},
        ]
        roster = combat_contacts.build_roster(log)
        self.assertEqual([c["name"] for c in roster], ["CMDR New", "CMDR Old"])

    def test_encounters_within_a_contact_sorted_chronologically(self):
        log = [
            {"kind": "pvp_kill", "victim": "CMDR X", "timestamp": "2026-07-20T03:00:00Z"},
            {"kind": "interdicted", "interdictor": "CMDR X", "is_player": True, "timestamp": "2026-07-20T01:00:00Z"},
        ]
        roster = combat_contacts.build_roster(log)
        self.assertEqual([e["kind"] for e in roster[0]["encounters"]], ["interdicted", "pvp_kill"])

    def test_empty_log(self):
        self.assertEqual(combat_contacts.build_roster([]), [])


if __name__ == "__main__":
    unittest.main()
