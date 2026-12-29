"""combat_scoring.py — pure aggregation over an already-merged combat log
(combat_events.py's records + parser.py's death_records, as app.py's
_merged_combat_log builds it), independent of parsing (Phase 6, see
plans/combat-trading-mining-tabs.md)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import combat_scoring


class TestEarnings(unittest.TestCase):

    def test_bounty_earnings_summed(self):
        log = [{"kind": "bounty", "total_reward": 5000}, {"kind": "bounty", "total_reward": 3000},
               {"kind": "combat_bond", "reward": 10000}]
        self.assertEqual(combat_scoring.bounty_earnings(log), 8000)

    def test_combat_bond_earnings_summed(self):
        log = [{"kind": "combat_bond", "reward": 10000}, {"kind": "combat_bond", "reward": 2000}]
        self.assertEqual(combat_scoring.combat_bond_earnings(log), 12000)

    def test_empty_log(self):
        self.assertEqual(combat_scoring.bounty_earnings([]), 0)
        self.assertEqual(combat_scoring.combat_bond_earnings([]), 0)

    def test_missing_reward_field_treated_as_zero(self):
        log = [{"kind": "bounty", "total_reward": None}]
        self.assertEqual(combat_scoring.bounty_earnings(log), 0)


class TestKillDeathRatio(unittest.TestCase):

    def test_bounties_and_pvp_kills_both_count_as_kills(self):
        log = [{"kind": "bounty"}, {"kind": "bounty"}, {"kind": "pvp_kill"}, {"kind": "died"}]
        out = combat_scoring.kill_death_ratio(log)
        self.assertEqual(out, {"kills": 3, "deaths": 1, "ratio": 3.0})

    def test_no_deaths_gives_none_ratio_not_divide_by_zero(self):
        out = combat_scoring.kill_death_ratio([{"kind": "bounty"}])
        self.assertEqual(out, {"kills": 1, "deaths": 0, "ratio": None})

    def test_other_kinds_not_counted_as_kills_or_deaths(self):
        log = [{"kind": "interdiction"}, {"kind": "crime"}]
        out = combat_scoring.kill_death_ratio(log)
        self.assertEqual(out, {"kills": 0, "deaths": 0, "ratio": None})


class TestInterdictionSummary(unittest.TestCase):

    def test_as_attacker_success_rate(self):
        log = [{"kind": "interdiction", "success": True}, {"kind": "interdiction", "success": False}]
        out = combat_scoring.interdiction_summary(log)
        self.assertEqual(out["as_attacker"], {"attempts": 2, "successes": 1, "rate": 0.5})

    def test_as_target_submit_rate(self):
        log = [{"kind": "interdicted", "submitted": True}, {"kind": "interdicted", "submitted": False}]
        out = combat_scoring.interdiction_summary(log)
        self.assertEqual(out["as_target"], {"times_interdicted": 2, "submitted": 1, "submit_rate": 0.5})

    def test_no_events_gives_none_rates_not_divide_by_zero(self):
        out = combat_scoring.interdiction_summary([])
        self.assertIsNone(out["as_attacker"]["rate"])
        self.assertIsNone(out["as_target"]["submit_rate"])

    def test_attacker_and_target_kept_separate(self):
        """Being interdicted and interdicting are different events — a
        commander who's only ever been the target must show zero attempts as
        attacker, not have the two conflated."""
        log = [{"kind": "interdicted", "submitted": True}]
        out = combat_scoring.interdiction_summary(log)
        self.assertEqual(out["as_attacker"]["attempts"], 0)
        self.assertEqual(out["as_target"]["times_interdicted"], 1)


class TestCqcSummary(unittest.TestCase):

    def test_fields_captured(self):
        out = combat_scoring.cqc_summary(
            {"CQC": 0}, {"CQC": 3},
            {"CQC": {"CQC_Credits_Earned": 262, "CQC_Time_Played": 450,
                     "CQC_KD": 0, "CQC_Kills": 0, "CQC_WL": 0}})
        self.assertEqual(out["rank"], 0)
        self.assertEqual(out["rank_progress_pct"], 3)
        self.assertEqual(out["credits_earned"], 262)
        self.assertEqual(out["time_played_s"], 450)

    def test_no_statistics_yet_degrades_gracefully(self):
        out = combat_scoring.cqc_summary(None, None, None)
        self.assertIsNone(out["rank"])
        self.assertIsNone(out["kills"])

    def test_statistics_missing_cqc_block(self):
        out = combat_scoring.cqc_summary({"Combat": 5}, {"Combat": 10}, {"Combat": {}})
        self.assertIsNone(out["rank"])  # CQC rank specifically absent, not Combat's
        self.assertIsNone(out["kd"])


class TestSummary(unittest.TestCase):

    def test_summary_bundles_all_four(self):
        log = [{"kind": "bounty", "total_reward": 1000}, {"kind": "died"}]
        out = combat_scoring.summary(log)
        self.assertEqual(set(out.keys()),
                          {"bounty_earnings", "combat_bond_earnings", "kd", "interdictions"})
        self.assertEqual(out["bounty_earnings"], 1000)
        self.assertEqual(out["kd"]["deaths"], 1)


if __name__ == "__main__":
    unittest.main()
