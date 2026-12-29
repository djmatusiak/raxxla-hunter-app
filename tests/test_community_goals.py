"""Community Goal tracking: CommunityGoalJoin (which CGs you entered),
CommunityGoal (periodic progress/rank snapshots while active), and
CommunityGoalReward (payout on completion) — merged per CGID so the Profile
page can show what you joined, how you ranked, and what you got for it.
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


def cg_snapshot(cgid=851, ts="2026-07-23T04:09:23Z", **overrides):
    goal = {
        "CGID": cgid,
        "Title": "Colonia Council Calls for Anniversary Celebrations Support",
        "SystemName": "Facece",
        "MarketName": "Peters Base",
        "Expiry": "2026-07-23T10:00:00Z",
        "IsComplete": False,
        "CurrentTotal": 113266113,
        "PlayerContribution": 908,
        "NumContributors": 12866,
        "TopTier": {"Name": "Tier 5", "Bonus": ""},
        "TopRankSize": 10,
        "PlayerInTopRank": False,
        "TierReached": "Tier 3",
        "PlayerPercentileBand": 100,
        "Bonus": 45000000,
    }
    goal.update(overrides)
    return {"timestamp": ts, "event": "CommunityGoal", "CurrentGoals": [goal]}


class TestCommunityGoals(unittest.TestCase):
    def test_no_cg_events_at_all(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music", "MusicTrack": "MainMenu"})
        self.assertEqual(d["community_goals"], {})

    def test_join_captures_name_system_and_timestamp(self):
        d = _events({"timestamp": "2026-04-20T11:59:51Z", "event": "CommunityGoalJoin", "CGID": 845,
                     "Name": "Guardian Artefacts Requested by October Consortium", "System": "HIP 87621"})
        cg = d["community_goals"][845]
        self.assertEqual(cg["name"], "Guardian Artefacts Requested by October Consortium")
        self.assertEqual(cg["system"], "HIP 87621")
        self.assertEqual(cg["joined_at"], "2026-04-20T11:59:51Z")

    def test_reward_fills_name_and_system_when_never_joined(self):
        # A CG you contributed to before your retained journal history began
        # can show a Reward with no matching Join event — still worth
        # recording, not dropped for lacking a join timestamp.
        d = _events({"timestamp": "2026-05-13T03:07:07Z", "event": "CommunityGoalReward", "CGID": 845,
                     "Name": "Guardian Artefacts Requested by October Consortium", "System": "HIP 87621",
                     "Reward": 75000000})
        cg = d["community_goals"][845]
        self.assertEqual(cg["name"], "Guardian Artefacts Requested by October Consortium")
        self.assertEqual(cg["reward"], 75000000)
        self.assertEqual(cg["reward_at"], "2026-05-13T03:07:07Z")
        self.assertNotIn("joined_at", cg)

    def test_reward_does_not_clobber_an_earlier_join(self):
        d = _events(
            {"timestamp": "2026-04-20T11:59:51Z", "event": "CommunityGoalJoin", "CGID": 845,
             "Name": "Guardian Artefacts Requested by October Consortium", "System": "HIP 87621"},
            {"timestamp": "2026-05-13T03:07:07Z", "event": "CommunityGoalReward", "CGID": 845,
             "Name": "Guardian Artefacts Requested by October Consortium", "System": "HIP 87621",
             "Reward": 75000000},
        )
        cg = d["community_goals"][845]
        self.assertEqual(cg["joined_at"], "2026-04-20T11:59:51Z")
        self.assertEqual(cg["reward"], 75000000)

    def test_progress_snapshot_captures_contribution_and_rank_fields(self):
        d = _events(cg_snapshot())
        cg = d["community_goals"][851]
        self.assertEqual(cg["current_total"], 113266113)
        self.assertEqual(cg["player_contribution"], 908)
        self.assertEqual(cg["num_contributors"], 12866)
        self.assertEqual(cg["top_tier_name"], "Tier 5")
        self.assertEqual(cg["top_rank_size"], 10)
        self.assertFalse(cg["player_in_top_rank"])
        self.assertEqual(cg["tier_reached"], "Tier 3")
        self.assertEqual(cg["player_percentile_band"], 100)
        self.assertEqual(cg["bonus"], 45000000)
        self.assertEqual(cg["system"], "Facece")
        self.assertEqual(cg["name"], "Colonia Council Calls for Anniversary Celebrations Support")

    def test_most_recent_snapshot_per_cgid_wins(self):
        d = _events(
            cg_snapshot(ts="2026-07-20T00:00:00Z", PlayerContribution=100, PlayerPercentileBand=100),
            cg_snapshot(ts="2026-07-23T04:09:23Z", PlayerContribution=908, PlayerPercentileBand=40),
        )
        cg = d["community_goals"][851]
        self.assertEqual(cg["player_contribution"], 908)
        self.assertEqual(cg["player_percentile_band"], 40)

    def test_multiple_goals_in_one_snapshot_tracked_independently(self):
        ev = {"timestamp": "2026-07-23T04:09:23Z", "event": "CommunityGoal", "CurrentGoals": [
            {"CGID": 851, "Title": "Goal A", "SystemName": "Facece", "PlayerContribution": 908},
            {"CGID": 852, "Title": "Goal B", "SystemName": "Sol", "PlayerContribution": 12},
        ]}
        d = _events(ev)
        self.assertEqual(d["community_goals"][851]["player_contribution"], 908)
        self.assertEqual(d["community_goals"][852]["player_contribution"], 12)

    def test_join_snapshot_and_reward_all_merge_into_one_record(self):
        d = _events(
            {"timestamp": "2026-05-02T06:18:28Z", "event": "CommunityGoalJoin", "CGID": 847,
             "Name": "Lhou Mans Emergency Evacuation Effort", "System": "Lhou Mans"},
            {"timestamp": "2026-05-20T00:00:00Z", "event": "CommunityGoal", "CurrentGoals": [
                {"CGID": 847, "Title": "Lhou Mans Emergency Evacuation Effort", "SystemName": "Lhou Mans",
                 "PlayerContribution": 4200, "TierReached": "Tier 4", "PlayerInTopRank": True},
            ]},
            {"timestamp": "2026-05-24T18:14:51Z", "event": "CommunityGoalReward", "CGID": 847,
             "Name": "Lhou Mans Emergency Evacuation Effort", "System": "Lhou Mans", "Reward": 185000000},
        )
        cg = d["community_goals"][847]
        self.assertEqual(cg["joined_at"], "2026-05-02T06:18:28Z")
        self.assertEqual(cg["player_contribution"], 4200)
        self.assertTrue(cg["player_in_top_rank"])
        self.assertEqual(cg["reward"], 185000000)


if __name__ == "__main__":
    unittest.main()


class TestDockedStationPlacement(unittest.TestCase):
    """RedeemVoucher and Mission* carry no station — parser.py places them by
    the station you're docked at, which is what lets a combat or mission CG
    be matched at its market at all."""

    def test_voucher_placed_at_docked_station(self):
        d = _events(
            {"timestamp": "2026-10-02T00:40:00Z", "event": "Docked",
             "StationName": "Sword of Iustitia", "StarSystem": "Redonesses", "MarketID": 1},
            {"timestamp": "2026-10-02T00:43:14Z", "event": "RedeemVoucher", "Type": "CombatBond",
             "Amount": 2454231, "Faction": "Redonesses Defence Party"},
        )
        v = d["voucher_log"][0]
        self.assertEqual((v["type"], v["amount"], v["station"]), ("combatbond", 2454231, "Sword of Iustitia"))

    def test_undock_clears_station(self):
        d = _events(
            {"timestamp": "t1", "event": "Docked", "StationName": "Sword of Iustitia", "MarketID": 1},
            {"timestamp": "t2", "event": "Undocked", "StationName": "Sword of Iustitia"},
            {"timestamp": "t3", "event": "RedeemVoucher", "Type": "bounty", "Amount": 10},
        )
        self.assertIsNone(d["voucher_log"][0]["station"])

    def test_location_while_docked_sets_station(self):
        d = _events(
            {"timestamp": "t1", "event": "Location", "StarSystem": "Lhou Mans",
             "Docked": True, "StationName": "Ryman Enterprise"},
            {"timestamp": "t2", "event": "MissionAccepted", "MissionID": 1,
             "Name": "Mission_PassengerBulk_Evacuation_name", "Reward": 50000000, "PassengerCount": 99},
        )
        m = d["mission_log"][0]
        self.assertEqual((m["station"], m["passenger_count"]), ("Ryman Enterprise", 99))
