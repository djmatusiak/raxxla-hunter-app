"""/api/combat/log — merges combat_log with the existing death_records into
one timeline, sorted by timestamp (see app.py's api_combat_log)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app


class TestCombatLogRoute(unittest.TestCase):

    def test_returns_the_parsed_combat_log(self):
        model = fixture_model()
        model["combat_log"] = [
            {"timestamp": "2026-07-20T01:00:00Z", "kind": "bounty", "target": "eagle", "total_reward": 5000},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), model["combat_log"])

    def test_death_records_merged_in_as_died_kind(self):
        model = fixture_model()
        model["death_records"] = [
            {"timestamp": "2026-07-20T02:00:00Z", "system": "Sol", "ship": "Python", "killer": None},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/log")
            body = resp.get_json()
            self.assertEqual(len(body), 1)
            self.assertEqual(body[0]["kind"], "died")
            self.assertEqual(body[0]["system"], "Sol")

    def test_merged_log_is_sorted_by_timestamp(self):
        model = fixture_model()
        model["combat_log"] = [
            {"timestamp": "2026-07-20T03:00:00Z", "kind": "bounty", "target": "eagle", "total_reward": 5000},
        ]
        model["death_records"] = [
            {"timestamp": "2026-07-20T01:00:00Z", "system": "Sol", "ship": "Python", "killer": None},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/log")
            body = resp.get_json()
            self.assertEqual([r["kind"] for r in body], ["died", "bounty"])

    def test_missing_keys_return_empty_list_not_error(self):
        model = fixture_model()  # no "combat_log" or "death_records" keys at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


class TestCombatStatsRoute(unittest.TestCase):

    def test_returns_scoring_summary_over_the_merged_log(self):
        model = fixture_model()
        model["combat_log"] = [{"timestamp": "2026-07-20T01:00:00Z", "kind": "bounty", "total_reward": 5000}]
        model["death_records"] = [{"timestamp": "2026-07-20T02:00:00Z", "system": "Sol", "ship": "Python", "killer": None}]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["bounty_earnings"], 5000)
            self.assertEqual(body["kd"], {"kills": 1, "deaths": 1, "ratio": 1.0})

    def test_carries_a_cqc_snapshot(self):
        model = fixture_model()
        model["ranks"] = {"CQC": 2}
        model["rank_progress"] = {"CQC": 50}
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/combat/stats").get_json()
            self.assertEqual(body["cqc"]["rank"], 2)
            self.assertEqual(body["cqc"]["rank_progress_pct"], 50)

    def test_missing_keys_return_empty_summary_not_error(self):
        model = fixture_model()  # no combat_log / death_records at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["bounty_earnings"], 0)
            self.assertIsNone(body["cqc"]["rank"])
            self.assertIsNone(body["kd"]["ratio"])


class TestCombatContactsRoute(unittest.TestCase):

    def test_returns_roster_built_from_the_merged_log(self):
        model = fixture_model()
        model["combat_log"] = [
            {"timestamp": "2026-07-20T01:00:00Z", "kind": "pvp_kill", "victim": "CMDR Foo", "combat_rank": 5},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/contacts")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(len(body), 1)
            self.assertEqual(body[0]["name"], "CMDR Foo")

    def test_missing_keys_return_empty_list_not_error(self):
        model = fixture_model()  # no combat_log / death_records at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/contacts")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])



class TestConflictZonesRoute(unittest.TestCase):

    def test_returns_zones_newest_first_with_redemptions(self):
        model = fixture_model()
        model["conflict_zones"] = {
            "zones": [
                {"start": "2026-09-18T09:00:00Z", "end": "2026-09-18T09:20:00Z", "kills": 3},
                {"start": "2026-09-24T13:48:36Z", "end": "2026-09-24T14:12:56Z", "kills": 21},
            ],
            "redemptions": [{"timestamp": "2026-09-24T14:18:53Z", "amount": 3532508, "factions": []}],
        }
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/combat/conflict-zones")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual([z["kills"] for z in body["zones"]], [21, 3])
            self.assertEqual(body["redemptions"][0]["amount"], 3532508)

    def test_missing_key_returns_empty(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            body = client.get("/api/combat/conflict-zones").get_json()
            self.assertEqual(body, {"zones": [], "redemptions": []})


if __name__ == "__main__":
    unittest.main()
