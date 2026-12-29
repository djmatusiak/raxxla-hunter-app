"""crime_scoring.py — totals, PvP cross-check, lifetime block, and the
/api/crime + /api/combat/log split."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import crime_scoring
from tests.support import fixture_model, isolated_app


def c(ts, crime_type="murder", system="HIP 17468", faction="The Dark Wheel",
      bounty=None, fine=None, victim="Evert", victim_kind="npc"):
    return {"timestamp": ts, "kind": "crime", "system": system, "crime_type": crime_type,
            "faction": faction, "victim": victim, "bounty": bounty, "fine": fine,
            "victim_kind": victim_kind}


class TestPvpCrossCheck(unittest.TestCase):

    def test_pvpkill_near_unscanned_murder_marks_cmdr(self):
        log = [c("2026-10-06T10:00:00Z", victim="netburnr", victim_kind=None),
               {"timestamp": "2026-10-06T10:00:02Z", "kind": "pvp_kill", "victim": "netburnr"}]
        out = crime_scoring.summary(log)
        self.assertEqual(out["totals"]["pvp_murders"], 1)
        self.assertEqual(out["raids"][0]["crimes"][0]["victim_kind"], "cmdr")

    def test_pvpkill_for_someone_else_does_not_mark(self):
        log = [c("2026-10-06T10:00:00Z", victim="Evert", victim_kind=None),
               {"timestamp": "2026-10-06T10:00:02Z", "kind": "pvp_kill", "victim": "netburnr"}]
        self.assertEqual(crime_scoring.summary(log)["totals"]["pvp_murders"], 0)


class TestLifetime(unittest.TestCase):

    def test_escaped_crimes_stamped_with_statistics_time(self):
        # 4.5 Statistics.Crime: no Notoriety, Total_Cleared_Unclaimed_Crimes instead.
        stats = {"timestamp": "2026-10-06T10:16:14Z", "Crime": {"Total_Cleared_Unclaimed_Crimes": 10, "Highest_Bounty": 401300}}
        life = crime_scoring.summary([], stats)["lifetime"]
        self.assertEqual((life["escaped_crimes"], life["as_of"]), (10, "2026-10-06T10:16:14Z"))

    def test_no_statistics_is_none(self):
        self.assertIsNone(crime_scoring.summary([])["lifetime"])


class TestRoutes(unittest.TestCase):

    def test_crime_route_and_combat_log_excludes_crimes(self):
        model = fixture_model()
        model["combat_log"] = [
            {"timestamp": "2026-10-06T10:00:00Z", "kind": "bounty", "total_reward": 5000},
            c("2026-10-06T10:01:00Z", bounty=426600),
        ]
        with isolated_app(model) as (client, _tmp):
            combat = client.get("/api/combat/log").get_json()
            self.assertEqual([r["kind"] for r in combat], ["bounty"])
            crime = client.get("/api/crime").get_json()
            self.assertEqual(crime["totals"]["murders"], 1)
            self.assertEqual(crime["totals"]["bounty_total"], 426600)
            self.assertEqual(len(crime["raids"]), 1)


if __name__ == "__main__":
    unittest.main()
