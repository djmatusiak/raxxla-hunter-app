"""/api/missions/log and /api/missions/stats — thin route wrappers."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app


class TestMissionsLogRoute(unittest.TestCase):

    def test_returns_the_parsed_mission_log(self):
        model = fixture_model()
        model["mission_log"] = [
            {"timestamp": "t", "kind": "accepted", "mission_id": 1, "category": "combat"},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/missions/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), model["mission_log"])

    def test_missing_key_returns_empty_list_not_error(self):
        model = fixture_model()
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/missions/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


class TestMissionsCardsRoute(unittest.TestCase):

    def test_merges_accepted_and_completed_into_one_card(self):
        model = fixture_model()
        model["mission_log"] = [
            {"kind": "accepted", "mission_id": 1, "timestamp": "t1", "reward": 5000, "system": "Sol"},
            {"kind": "completed", "mission_id": 1, "timestamp": "t2", "reward": 5500},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/missions/cards")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(len(body), 1)
            self.assertEqual(body[0]["outcome"], "completed")
            self.assertEqual(body[0]["reward_actual"], 5500)

    def test_missing_key_returns_empty_list_not_error(self):
        model = fixture_model()
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/missions/cards")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


class TestMissionsStatsRoute(unittest.TestCase):

    def test_returns_scoring_summary(self):
        model = fixture_model()
        model["mission_log"] = [
            {"kind": "accepted", "mission_id": 1, "category": "combat", "system": "Sol"},
            {"kind": "completed", "mission_id": 1, "category": "combat", "reward": 5000},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/missions/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["completion"]["completed"], 1)
            self.assertEqual(body["completion"]["total_reward"], 5000)
            self.assertEqual(body["by_system"]["Sol"], 1)

    def test_missing_key_returns_empty_summary_not_error(self):
        model = fixture_model()
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/missions/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["completion"]["accepted"], 0)


if __name__ == "__main__":
    unittest.main()
