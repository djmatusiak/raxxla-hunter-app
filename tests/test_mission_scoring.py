"""mission_scoring.py — pure aggregation over already-structured mission
records, independent of parsing."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mission_scoring


class TestOutcomesByMission(unittest.TestCase):

    def test_accepted_then_completed(self):
        log = [
            {"kind": "accepted", "mission_id": 1},
            {"kind": "completed", "mission_id": 1},
        ]
        self.assertEqual(mission_scoring.outcomes_by_mission(log), {1: "completed"})

    def test_accepted_with_no_later_event_is_in_progress(self):
        log = [{"kind": "accepted", "mission_id": 1}]
        self.assertEqual(mission_scoring.outcomes_by_mission(log), {1: "in_progress"})

    def test_records_without_mission_id_ignored(self):
        log = [{"kind": "accepted", "mission_id": None}]
        self.assertEqual(mission_scoring.outcomes_by_mission(log), {})


class TestCompletionSummary(unittest.TestCase):

    def test_counts_by_outcome(self):
        log = [
            {"kind": "accepted", "mission_id": 1}, {"kind": "completed", "mission_id": 1, "reward": 1000},
            {"kind": "accepted", "mission_id": 2}, {"kind": "failed", "mission_id": 2},
            {"kind": "accepted", "mission_id": 3}, {"kind": "abandoned", "mission_id": 3},
            {"kind": "accepted", "mission_id": 4},
        ]
        out = mission_scoring.completion_summary(log)
        self.assertEqual(out["accepted"], 4)
        self.assertEqual(out["completed"], 1)
        self.assertEqual(out["failed"], 1)
        self.assertEqual(out["abandoned"], 1)
        self.assertEqual(out["in_progress"], 1)
        self.assertAlmostEqual(out["completion_rate"], 1 / 3)
        self.assertEqual(out["total_reward"], 1000)

    def test_no_resolved_missions_gives_none_rate_not_divide_by_zero(self):
        log = [{"kind": "accepted", "mission_id": 1}]
        out = mission_scoring.completion_summary(log)
        self.assertIsNone(out["completion_rate"])

    def test_empty_log(self):
        out = mission_scoring.completion_summary([])
        self.assertEqual(out["accepted"], 0)
        self.assertEqual(out["total_reward"], 0)


class TestByCategory(unittest.TestCase):

    def test_accepted_counts_and_completed_rewards_grouped(self):
        log = [
            {"kind": "accepted", "category": "combat"},
            {"kind": "accepted", "category": "combat"},
            {"kind": "completed", "category": "combat", "reward": 5000},
            {"kind": "accepted", "category": "courier"},
        ]
        out = mission_scoring.by_category(log)
        self.assertEqual(out["combat"], {"accepted": 2, "total_reward": 5000})
        self.assertEqual(out["courier"], {"accepted": 1, "total_reward": 0})

    def test_missing_category_treated_as_other(self):
        log = [{"kind": "accepted", "category": None}]
        out = mission_scoring.by_category(log)
        self.assertIn("other", out)

    def test_empty_log(self):
        self.assertEqual(mission_scoring.by_category([]), {})


class TestBySystem(unittest.TestCase):

    def test_only_accepted_events_counted(self):
        log = [
            {"kind": "accepted", "system": "Sol"},
            {"kind": "accepted", "system": "Sol"},
            {"kind": "completed", "system": "Deciat"},  # not an accept location
        ]
        self.assertEqual(mission_scoring.by_system(log), {"Sol": 2})

    def test_missing_system_excluded(self):
        log = [{"kind": "accepted", "system": None}]
        self.assertEqual(mission_scoring.by_system(log), {})


class TestCards(unittest.TestCase):

    def test_accepted_and_completed_merged_into_one_card(self):
        log = [
            {"kind": "accepted", "mission_id": 1, "timestamp": "t1", "name": "Agri run",
             "category": "trade", "faction": "Some Faction", "system": "Sol",
             "destination_system": "Deciat", "destination_station": "Farseer Inc",
             "reward": 10000, "wing": False, "commodity": "Tea", "count": 5},
            {"kind": "completed", "mission_id": 1, "timestamp": "t2", "name": "Agri run",
             "category": "trade", "reward": 12000},
        ]
        cards = mission_scoring.cards(log)
        self.assertEqual(len(cards), 1)
        c = cards[0]
        self.assertEqual(c["mission_id"], 1)
        self.assertEqual(c["outcome"], "completed")
        self.assertEqual(c["accepted_at"], "t1")
        self.assertEqual(c["resolved_at"], "t2")
        self.assertEqual(c["reward_expected"], 10000)
        self.assertEqual(c["reward_actual"], 12000)
        self.assertEqual(c["system"], "Sol")
        self.assertEqual(c["destination_system"], "Deciat")
        self.assertEqual(c["commodity"], "Tea")

    def test_accepted_with_no_resolution_is_in_progress(self):
        log = [{"kind": "accepted", "mission_id": 1, "timestamp": "t1", "reward": 5000}]
        c = mission_scoring.cards(log)[0]
        self.assertEqual(c["outcome"], "in_progress")
        self.assertIsNone(c["reward_actual"])
        self.assertEqual(c["reward_expected"], 5000)

    def test_failed_mission_carries_fine_not_reward(self):
        log = [
            {"kind": "accepted", "mission_id": 1, "timestamp": "t1", "reward": 5000},
            {"kind": "failed", "mission_id": 1, "timestamp": "t2", "fine": 1000},
        ]
        c = mission_scoring.cards(log)[0]
        self.assertEqual(c["outcome"], "failed")
        self.assertEqual(c["fine"], 1000)
        self.assertIsNone(c["reward_actual"])

    def test_resolution_with_no_matching_accepted_still_gets_a_card(self):
        """An accept that fell outside retained journal history — only the
        resolution was captured. Must not be silently dropped."""
        log = [{"kind": "completed", "mission_id": 1, "timestamp": "t2",
                "name": "Old mission", "reward": 3000}]
        cards = mission_scoring.cards(log)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["name"], "Old mission")
        self.assertEqual(cards[0]["reward_actual"], 3000)
        self.assertIsNone(cards[0]["accepted_at"])

    def test_records_without_mission_id_excluded(self):
        log = [{"kind": "accepted", "mission_id": None, "timestamp": "t1"}]
        self.assertEqual(mission_scoring.cards(log), [])

    def test_sorted_most_recently_resolved_first(self):
        log = [
            {"kind": "accepted", "mission_id": 1, "timestamp": "t1"},
            {"kind": "completed", "mission_id": 1, "timestamp": "2026-01-01T00:00:00Z"},
            {"kind": "accepted", "mission_id": 2, "timestamp": "t2"},
            {"kind": "completed", "mission_id": 2, "timestamp": "2026-06-01T00:00:00Z"},
        ]
        cards = mission_scoring.cards(log)
        self.assertEqual([c["mission_id"] for c in cards], [2, 1])

    def test_in_progress_mission_sorts_by_accept_time(self):
        log = [{"kind": "accepted", "mission_id": 1, "timestamp": "2026-01-01T00:00:00Z"}]
        cards = mission_scoring.cards(log)
        self.assertEqual(cards[0]["accepted_at"], "2026-01-01T00:00:00Z")

    def test_empty_log(self):
        self.assertEqual(mission_scoring.cards([]), [])


class TestSummary(unittest.TestCase):

    def test_summary_bundles_all_three(self):
        log = [{"kind": "accepted", "mission_id": 1, "category": "combat", "system": "Sol"}]
        out = mission_scoring.summary(log)
        self.assertEqual(set(out.keys()), {"completion", "by_category", "by_system"})
        self.assertEqual(out["completion"]["accepted"], 1)
        self.assertEqual(out["by_category"]["combat"]["accepted"], 1)
        self.assertEqual(out["by_system"]["Sol"], 1)


if __name__ == "__main__":
    unittest.main()
