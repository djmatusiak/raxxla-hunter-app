"""/api/operations — thin route wrapper over operations_scoring.summary(),
composing wing_scoring sessions and the merged combat log the same way
/api/combat/stats already does."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app


class TestOperationsRoute(unittest.TestCase):

    def test_missing_keys_return_empty_summary_not_error(self):
        model = fixture_model()  # no operations_log/wing_log/combat_log at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/operations")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["session_count"], 0)
            self.assertIsNone(body["merccoins"]["current"])

    def test_solo_session_with_attributed_bounty(self):
        model = fixture_model()
        model["operations_log"] = [
            {"timestamp": "2026-09-02T04:30:00Z", "kind": "site_drop",
             "system": "Pennsylvania", "site": "Hijacked Megaship"},
        ]
        model["combat_log"] = [
            {"timestamp": "2026-09-02T04:33:00Z", "kind": "bounty",
             "system": "Pennsylvania", "total_reward": 99717},
        ]
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/operations").get_json()
            self.assertEqual(body["session_count"], 1)
            self.assertEqual(body["solo_sessions"], 1)
            self.assertEqual(body["bounty_total"], 99717)

    def test_squad_session_built_from_wing_log(self):
        model = fixture_model()
        model["wing_log"] = [
            {"timestamp": "2026-08-30T20:00:00Z", "kind": "joined", "others": ["Wingmate"]},
            {"timestamp": "2026-08-30T20:30:00Z", "kind": "left"},
        ]
        model["operations_log"] = [
            {"timestamp": "2026-08-30T20:05:00Z", "kind": "site_drop",
             "system": "G 188-9", "site": "Hijacked Megaship"},
        ]
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/operations").get_json()
            self.assertEqual(body["squad_sessions"], 1)
            self.assertEqual(body["sessions"][0]["members"], ["Wingmate"])

    def test_merccoins_snapshot_passed_through(self):
        model = fixture_model()
        model["statistics"] = {"MercCoins_Current": 179, "MercCoins_Total_Spent": 1190}
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/operations").get_json()
            self.assertEqual(body["merccoins"]["current"], 179)
            self.assertEqual(body["merccoins"]["total_spent"], 1190)

    def test_gap_out_of_range_rejected(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            resp = client.get("/api/operations?gap=0")
            self.assertEqual(resp.status_code, 400)

    def test_min_duration_out_of_range_rejected(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            resp = client.get("/api/operations?min_duration=99")
            self.assertEqual(resp.status_code, 400)

    def test_non_numeric_gap_rejected_not_500(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            resp = client.get("/api/operations?gap=banana")
            self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
