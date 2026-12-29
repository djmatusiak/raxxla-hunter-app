"""/api/stats — covers only the community_goals bio_match/trade_match
enrichment added alongside community_goal_scoring.py; the rest of the payload
is exercised elsewhere (test_dashboard.py, etc.)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app


class TestStatsCommunityGoals(unittest.TestCase):

    def test_bio_match_attached_when_organic_sales_match(self):
        model = fixture_model()
        model["community_goals"] = {
            1: {"cgid": 1, "name": "Lhou Mans Evacuation", "system": "Lhou Mans",
                "market": "Ryman Enterprise", "joined_at": "2026-05-02T06:18:28Z",
                "expiry": "2026-05-14T08:00:00Z"},
        }
        model["sales"] = [
            {"kind": "organic", "system": "Lhou Mans", "station": "Ryman Enterprise",
             "timestamp": "2026-05-05T00:00:00Z", "earnings": 1000000},
        ]
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/stats").get_json()
            cg = body["community_goals"][0]
            self.assertEqual(cg["bio_match"]["sale_count"], 1)
            self.assertEqual(cg["bio_match"]["total_earnings"], 1000000)

    def test_bio_match_none_when_nothing_matches(self):
        model = fixture_model()
        model["community_goals"] = {
            1: {"cgid": 1, "name": "Unrelated CG", "system": "Sol",
                "market": "Some Station", "joined_at": "t1", "expiry": "t9"},
        }
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/stats").get_json()
            self.assertIsNone(body["community_goals"][0]["bio_match"])

    def test_no_community_goals_at_all(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            body = client.get("/api/stats").get_json()
            self.assertEqual(body["community_goals"], [])

    def test_trade_match_attached_when_market_deliveries_match(self):
        model = fixture_model()
        model["community_goals"] = {
            1: {"cgid": 1, "name": "Randgnid Calls", "system": "Randgnid",
                "market": "Templar Barracks", "joined_at": "2026-07-30T00:00:00Z",
                "expiry": "2026-08-05T00:00:00Z"},
        }
        model["trading_log"] = [
            {"kind": "buy", "commodity": "Curated Commodity Package", "count": 1280,
             "unit_price": 347, "total": 444_160, "system": "Colonia",
             "station": "Jaques Station", "timestamp": "2026-08-01T04:00:00Z"},
            {"kind": "sell", "commodity": "Curated Commodity Package", "count": 1280,
             "unit_price": 15_750, "total": 20_160_000, "system": "Randgnid",
             "station": "Templar Barracks", "timestamp": "2026-08-01T05:07:00Z"},
        ]
        with isolated_app(model) as (client, _tmp):
            cg = client.get("/api/stats").get_json()["community_goals"][0]
            self.assertEqual(cg["trade_match"]["units"], 1280)
            self.assertEqual(cg["trade_match"]["revenue"], 20_160_000)
            self.assertEqual(cg["trade_match"]["delivery_count"], 1)
            self.assertEqual(cg["trade_match"]["profit"], 1280 * (15_750 - 347))
            self.assertTrue(cg["trade_match"]["profit_complete"])

    def test_trade_match_none_when_nothing_matches(self):
        model = fixture_model()
        model["community_goals"] = {
            1: {"cgid": 1, "name": "Unrelated CG", "system": "Sol",
                "market": "Some Station", "joined_at": "t1", "expiry": "t9"},
        }
        model["trading_log"] = [
            {"kind": "sell", "commodity": "Gold", "count": 10, "unit_price": 100,
             "total": 1000, "system": "Lave", "station": "Elsewhere",
             "timestamp": "t2"},
        ]
        with isolated_app(model) as (client, _tmp):
            self.assertIsNone(client.get("/api/stats").get_json()["community_goals"][0]["trade_match"])

    def test_missing_trading_log_key_does_not_break_stats(self):
        model = fixture_model()  # no "trading_log" key at all
        model["community_goals"] = {
            1: {"cgid": 1, "name": "A CG", "system": "Sol", "market": "S",
                "joined_at": "t1", "expiry": "t9"},
        }
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/stats")
            self.assertEqual(resp.status_code, 200)
            self.assertIsNone(resp.get_json()["community_goals"][0]["trade_match"])
            self.assertIsNone(resp.get_json()["community_goals"][0]["voucher_match"])
            self.assertIsNone(resp.get_json()["community_goals"][0]["mission_match"])

    def test_voucher_and_mission_matches_attached(self):
        model = fixture_model()
        model["community_goals"] = {
            1: {"cgid": 1, "name": "Lhou Mans Evacuation", "system": "Lhou Mans",
                "market": "Ryman Enterprise", "joined_at": "2026-05-02T06:18:28Z",
                "expiry": "2026-05-14T08:00:00Z"},
        }
        model["voucher_log"] = [
            {"timestamp": "2026-05-05T00:00:00Z", "type": "combatbond", "amount": 500,
             "system": "Lhou Mans", "station": "Ryman Enterprise"},
        ]
        model["mission_log"] = [
            {"kind": "accepted", "mission_id": 7, "reward": 50000000, "passenger_count": 99,
             "category": "passenger", "system": "Lhou Mans", "station": "Ryman Enterprise",
             "timestamp": "2026-05-07T01:41:56Z"},
            {"kind": "completed", "mission_id": 7, "reward": 50000000,
             "timestamp": "2026-05-07T01:49:02Z"},
        ]
        with isolated_app(model) as (client, _tmp):
            cg = client.get("/api/stats").get_json()["community_goals"][0]
            self.assertEqual(cg["voucher_match"]["by_type"]["combatbond"]["amount"], 500)
            self.assertEqual(cg["mission_match"]["credited"], 50000000)
            self.assertEqual(cg["mission_match"]["passengers"], 99)


if __name__ == "__main__":
    unittest.main()
