"""/api/mining/log — thin route wrapper over the parsed model's mining_log key."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.support import fixture_model, isolated_app, no_network, system_record


class TestMiningSessionsRoute(unittest.TestCase):

    MODEL_LOG = [
        {"timestamp": "2026-04-27T01:00:00Z", "kind": "refined", "commodity": "Tritium",
         "system": "Athaiwyg ZO-D c26-22", "ring": "Athaiwyg ZO-D c26-22 A 3 A Ring"},
        {"timestamp": "2026-04-27T01:01:00Z", "kind": "refined", "commodity": "Tritium",
         "system": "Athaiwyg ZO-D c26-22", "ring": "Athaiwyg ZO-D c26-22 A 3 A Ring"},
    ]

    def test_groups_the_log_into_sessions(self):
        model = fixture_model()
        model["mining_log"] = self.MODEL_LOG
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/sessions")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(len(body["sessions"]), 1)
            self.assertEqual(body["sessions"][0]["tons"], 2)
            self.assertEqual(body["overview"]["sessions"], 1)
            self.assertEqual(body["gap_minutes"], 45)

    def test_fuel_deposits_come_from_the_carrier_fuel_ledger(self):
        model = fixture_model()
        model["mining_log"] = self.MODEL_LOG
        # carrier_fuel.py's normalised record shape: deposit = tritium out of
        # the ship's hold and into the carrier's tank.
        model["carrier_fuel_records"] = [
            {"t": "2026-04-27T02:00:00Z", "k": "deposit", "v": 2},
            {"t": "2026-04-27T02:00:00Z", "k": "tank", "v": 900},
        ]
        model["trading_log"] = [
            {"timestamp": "2026-05-01T00:00:00Z", "kind": "buy", "commodity": "tritium",
             "count": 100, "unit_price": 50000, "total": 5000000},
        ]
        with isolated_app(model) as (client, _tmp):
            body = client.get("/api/mining/sessions").get_json()
            s = body["sessions"][0]
            self.assertEqual(s["fuel_tons"], 2)
            self.assertEqual(s["fuel_value"], 100000)
            self.assertEqual(body["fuel_value_basis"]["unit_price"], 50000)

    def test_rhino_flag_separates_a_dry_run_from_salvage_near_a_planet(self):
        model = fixture_model()
        where = {"system": "S", "ring": None, "surface_body": "S 1"}
        model["mining_log"] = [
            {"timestamp": "2026-04-27T01:00:00Z", "kind": "drone_launched",
             "drone_type": "Collection", **where},
            {"timestamp": "2026-04-28T01:00:00Z", "kind": "srv_deployed", **where},
        ]
        with isolated_app(model) as (client, _tmp):
            dry, salvage = client.get("/api/mining/sessions").get_json()["sessions"]
        self.assertTrue(dry["surface"] and salvage["surface"])
        self.assertEqual((dry["rhino"], salvage["rhino"]), (True, False))

    def test_gap_parameter_regroups(self):
        model = fixture_model()
        model["mining_log"] = [
            {"timestamp": "2026-04-27T01:00:00Z", "kind": "refined", "commodity": "Tritium",
             "system": "S", "ring": "R"},
            {"timestamp": "2026-04-27T01:20:00Z", "kind": "refined", "commodity": "Tritium",
             "system": "S", "ring": "R"},
        ]
        with isolated_app(model) as (client, _tmp):
            self.assertEqual(len(client.get("/api/mining/sessions?gap=15").get_json()["sessions"]), 2)
            self.assertEqual(len(client.get("/api/mining/sessions?gap=30").get_json()["sessions"]), 1)

    def test_bad_gap_is_rejected_not_silently_defaulted(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            self.assertEqual(client.get("/api/mining/sessions?gap=abc").status_code, 400)
            self.assertEqual(client.get("/api/mining/sessions?gap=0").status_code, 400)
            self.assertEqual(client.get("/api/mining/sessions?gap=99999").status_code, 400)

    def test_missing_keys_return_an_empty_result_not_an_error(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            resp = client.get("/api/mining/sessions")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["sessions"], [])
            self.assertEqual(body["overview"]["tons"], 0)


class TestMiningLogRoute(unittest.TestCase):

    def test_returns_the_parsed_mining_log(self):
        model = fixture_model()
        model["mining_log"] = [
            {"timestamp": "2026-07-20T01:00:00Z", "kind": "refined", "commodity": "Alexandrite"},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), model["mining_log"])

    def test_missing_key_returns_empty_list_not_error(self):
        model = fixture_model()  # no "mining_log" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/log")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


class TestMiningStatsRoute(unittest.TestCase):

    def test_returns_scoring_summary(self):
        model = fixture_model()
        model["mining_log"] = [
            {"kind": "prospected", "content": "Material Content: High"},
            {"kind": "refined", "commodity": "Alexandrite"},
        ]
        model["market_sell_log"] = [{"commodity": "Alexandrite", "total_sale": 195000}]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["tonnage_by_commodity"], {"Alexandrite": 1})
            self.assertEqual(body["sales"]["total"], 195000)

    def test_missing_keys_return_empty_summary_not_error(self):
        model = fixture_model()  # no mining_log / market_sell_log at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/stats")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(body["tonnage_by_commodity"], {})
            self.assertEqual(body["prospecting"]["rate"], None)


class TestMiningHotspotsRoute(unittest.TestCase):

    def test_returns_the_parsed_hotspot_log_enriched_with_system_name(self):
        model = fixture_model({"Hermitage 4": system_record("Hermitage 4", system_address=1)})
        model["mining_hotspots"] = [
            {"timestamp": "t", "body": "Hermitage 4 A Ring", "system_address": 1,
             "hotspots": [{"commodity": "Alexandrite", "count": 1}]},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/hotspots")
            self.assertEqual(resp.status_code, 200)
            body = resp.get_json()
            self.assertEqual(len(body), 1)
            self.assertEqual(body[0]["system"], "Hermitage 4")
            self.assertEqual(body[0]["body"], "Hermitage 4 A Ring")

    def test_unresolvable_address_falls_back_to_unknown_system(self):
        model = fixture_model()
        model["mining_hotspots"] = [
            {"timestamp": "t", "body": "Some Ring", "system_address": 999,
             "hotspots": [{"commodity": "Alexandrite", "count": 1}]},
        ]
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/hotspots")
            self.assertEqual(resp.get_json()[0]["system"], "Unknown system")

    def test_distance_computed_from_current_system_no_network_needed(self):
        model = fixture_model({
            "Sol": system_record("Sol", star_pos=[0.0, 0.0, 0.0], system_address=1),
            "Near": system_record("Near", star_pos=[5.0, 0.0, 0.0], system_address=2),
        })
        model["current_system"] = "Sol"
        model["mining_hotspots"] = [
            {"timestamp": "t", "body": "Near 1 A Ring", "system_address": 2,
             "hotspots": [{"commodity": "Alexandrite", "count": 1}]},
        ]
        with isolated_app(model) as (client, _tmp), no_network() as attempts:
            resp = client.get("/api/mining/hotspots")
            self.assertEqual(resp.get_json()[0]["distance_ly"], 5.0)
            self.assertEqual(attempts, [])

    def test_no_current_system_gives_null_distance_not_error(self):
        model = fixture_model()
        model["current_system"] = None
        model["mining_hotspots"] = [
            {"timestamp": "t", "body": "Some Ring", "system_address": 999,
             "hotspots": [{"commodity": "Alexandrite", "count": 1}]},
        ]
        with isolated_app(model) as (client, _tmp):
            self.assertIsNone(client.get("/api/mining/hotspots").get_json()[0]["distance_ly"])

    def test_missing_key_returns_empty_list_not_error(self):
        model = fixture_model()  # no "mining_hotspots" key at all
        with isolated_app(model) as (client, _tmp):
            resp = client.get("/api/mining/hotspots")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.get_json(), [])


if __name__ == "__main__":
    unittest.main()
