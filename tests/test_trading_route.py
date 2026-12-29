"""/api/trading/log — thin route wrapper over the parsed model's trading_log key."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app


class TestTradingLogRoute(unittest.TestCase):

    def test_returns_the_parsed_trading_log(self):
        model = fixture_model()
        model["trading_log"] = [
            {"timestamp": "2026-07-20T01:00:00Z", "kind": "buy", "system": "Sol",
             "commodity": "Gold", "count": 10, "unit_price": 100, "total": 1000},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), model["trading_log"])

    def test_missing_key_returns_empty_list_not_error(self):
        model = fixture_model()  # no "trading_log" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


class TestTradingStatsRoute(unittest.TestCase):

    def test_returns_scoring_summary(self):
        model = fixture_model()
        model["trading_log"] = [
            {"kind": "buy", "commodity": "Gold", "count": 10, "unit_price": 100,
             "system": "Sol", "timestamp": "2026-07-20T01:00:00Z"},
            {"kind": "sell", "commodity": "Gold", "count": 10, "unit_price": 150,
             "system": "Lave", "timestamp": "2026-07-20T02:00:00Z"},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["total_profit"], 500)
            self.assertEqual(body["trip_count"], 1)

    def test_missing_key_returns_empty_summary_not_error(self):
        model = fixture_model()  # no "trading_log" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["total_profit"], 0)
            self.assertIsNone(body["avg_margin_per_unit"])

    def test_round_trips_tagged_against_community_goals(self):
        model = fixture_model()
        model["trading_log"] = [
            {"kind": "buy", "commodity": "Void Opals", "count": 10, "unit_price": 100,
             "system": "Sol", "station": "A", "timestamp": "2026-05-01T00:00:00Z"},
            {"kind": "sell", "commodity": "Void Opals", "count": 10, "unit_price": 200,
             "system": "Lhou Mans", "station": "Ryman Enterprise", "timestamp": "2026-05-05T00:00:00Z"},
        ]
        model["community_goals"] = {
            1: {"cgid": 1, "name": "Lhou Mans Evacuation", "system": "Lhou Mans",
                "market": "Ryman Enterprise", "joined_at": "2026-05-02T06:18:28Z",
                "expiry": "2026-05-14T08:00:00Z"},
        }
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/trading/stats").get_json()
            self.assertEqual(body["round_trips"][0]["community_goal"]["cgid"], 1)
            self.assertEqual(body["community_goal_totals"]["1"]["quantity"], 10)


class TestTradingRoutesRoute(unittest.TestCase):

    def test_returns_repeated_routes(self):
        model = fixture_model()
        model["trading_log"] = [
            {"kind": "buy", "commodity": "Gold", "count": 10, "unit_price": 100,
             "system": "Sol", "timestamp": "2026-07-20T01:00:00Z"},
            {"kind": "sell", "commodity": "Gold", "count": 10, "unit_price": 150,
             "system": "Lave", "timestamp": "2026-07-20T02:00:00Z"},
            {"kind": "buy", "commodity": "Gold", "count": 10, "unit_price": 100,
             "system": "Sol", "timestamp": "2026-07-20T03:00:00Z"},
            {"kind": "sell", "commodity": "Gold", "count": 10, "unit_price": 150,
             "system": "Lave", "timestamp": "2026-07-20T04:00:00Z"},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/routes")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(len(body), 1)
            self.assertEqual(body[0]["buy_system"], "Sol")
            self.assertEqual(body[0]["sell_system"], "Lave")

    def test_missing_key_returns_empty_list_not_error(self):
        model = fixture_model()  # no "trading_log" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/routes")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


class TestTradingOresRoute(unittest.TestCase):

    ORE_LOG = [
        {"kind": "buy", "commodity": "tritium", "count": 1236, "unit_price": 2565,
         "total": 3_170_340, "system": "Athaiwyg GY-Z d13-8", "station": "G7G-H8H",
         "timestamp": "2026-04-29T02:02:44Z"},
        {"kind": "sell", "commodity": "platinum", "count": 34, "unit_price": 200_000,
         "total": 6_800_000, "system": "Sol", "station": "Abraham Lincoln",
         "timestamp": "2026-05-01T00:00:00Z"},
        {"kind": "buy", "commodity": "Power Generators", "count": 100, "unit_price": 100,
         "total": 10_000, "system": "Sol", "station": "Abraham Lincoln",
         "timestamp": "2026-05-02T00:00:00Z"},
    ]

    def test_high_value_ores_only_by_default(self):
        model = fixture_model()
        model["trading_log"] = self.ORE_LOG
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/ores")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            names = [r["commodity"] for r in body["rows"]]
            self.assertIn("Tritium", names)
            self.assertIn("Platinum", names)
            self.assertNotIn("Power Generators", names)
            self.assertEqual(body["totals"]["net_cr"], 6_800_000 - 3_170_340)

    def test_all_flag_includes_every_commodity(self):
        model = fixture_model()
        model["trading_log"] = self.ORE_LOG
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/trading/ores?all=1").get_json()
            names = [r["commodity"] for r in body["rows"]]
            self.assertIn("Power Generators", names)
            self.assertTrue(body["include_all"])

    def test_missing_key_returns_empty_ledger_not_error(self):
        model = fixture_model()  # no "trading_log" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/trading/ores")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["rows"], [])
            self.assertEqual(body["totals"]["net_cr"], 0)


if __name__ == "__main__":
    unittest.main()
