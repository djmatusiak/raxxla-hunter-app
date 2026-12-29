"""trading_events.parse_events() — pure function over raw journal event
dicts, same contract as mining_events/combat_events.parse_events(). Each
event is expected to already carry an injected `_system` key, since
MarketBuy/MarketSell have no location field of their own (see
plans/combat-trading-mining-tabs.md, Phase 8)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import trading_events


class TestMarketBuy(unittest.TestCase):

    def test_fields_captured(self):
        ev = {
            "timestamp": "2016-06-10T14:32:03Z", "event": "MarketBuy",
            "Type": "foodcartridges", "Type_Localised": "Food Cartridges",
            "Count": 10, "BuyPrice": 39, "TotalCost": 390, "_system": "Sol",
        }
        row = trading_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "buy")
        self.assertEqual(row["system"], "Sol")
        self.assertEqual(row["commodity"], "Food Cartridges")
        self.assertEqual(row["count"], 10)

    def test_station_carried_from_injected_field(self):
        ev = {"timestamp": "t", "event": "MarketBuy", "Type": "tea", "_station": "Farseer Inc"}
        row = trading_events.parse_events([ev])[0]
        self.assertEqual(row["station"], "Farseer Inc")

    def test_commodity_falls_back_to_raw_type_when_no_localised_name(self):
        ev = {"timestamp": "t", "event": "MarketBuy", "Type": "foodcartridges", "_system": "Sol"}
        row = trading_events.parse_events([ev])[0]
        self.assertEqual(row["commodity"], "foodcartridges")

    def test_missing_system_is_none_not_a_crash(self):
        row = trading_events.parse_events([{"timestamp": "t", "event": "MarketBuy"}])[0]
        self.assertIsNone(row["system"])


class TestMarketSell(unittest.TestCase):

    def test_fields_captured(self):
        ev = {
            "timestamp": "t", "event": "MarketSell", "Type": "agriculturalmedicines",
            "Type_Localised": "Agricultural Medicines", "Count": 3, "SellPrice": 1360,
            "TotalSale": 4080, "AvgPricePaid": 304, "_system": "Lave",
        }
        row = trading_events.parse_events([ev])[0]
        self.assertEqual(row["kind"], "sell")
        self.assertEqual(row["system"], "Lave")
        self.assertEqual(row["total"], 4080)
        self.assertEqual(row["avg_price_paid"], 304)

    def test_station_carried_from_injected_field(self):
        ev = {"timestamp": "t", "event": "MarketSell", "Type": "tea", "_station": "Ryman Enterprise"}
        row = trading_events.parse_events([ev])[0]
        self.assertEqual(row["station"], "Ryman Enterprise")
        self.assertFalse(row["illegal"])
        self.assertFalse(row["stolen"])
        self.assertFalse(row["black_market"])

    def test_illegal_stolen_black_market_flags_captured(self):
        ev = {"timestamp": "t", "event": "MarketSell", "Type": "narcotics",
              "IllegalGoods": True, "StolenGoods": True, "BlackMarket": True, "_system": "Sol"}
        row = trading_events.parse_events([ev])[0]
        self.assertTrue(row["illegal"])
        self.assertTrue(row["stolen"])
        self.assertTrue(row["black_market"])

    def test_flags_default_false_when_absent(self):
        row = trading_events.parse_events([{"timestamp": "t", "event": "MarketSell", "Type": "gold"}])[0]
        self.assertFalse(row["illegal"])
        self.assertFalse(row["stolen"])
        self.assertFalse(row["black_market"])


class TestSequenceAndOrdering(unittest.TestCase):

    def test_buy_then_sell_sequence(self):
        events = [
            {"timestamp": "2026-07-20T01:00:00Z", "event": "MarketBuy",
             "Type": "gold", "Count": 10, "BuyPrice": 100, "TotalCost": 1000, "_system": "Sol"},
            {"timestamp": "2026-07-20T02:00:00Z", "event": "MarketSell",
             "Type": "gold", "Count": 10, "SellPrice": 150, "TotalSale": 1500, "_system": "Lave"},
        ]
        log = trading_events.parse_events(events)
        self.assertEqual([r["kind"] for r in log], ["buy", "sell"])
        self.assertEqual(log[0]["system"], "Sol")
        self.assertEqual(log[1]["system"], "Lave")

    def test_irrelevant_events_ignored(self):
        self.assertEqual(trading_events.parse_events([{"timestamp": "t", "event": "FSDJump"}]), [])

    def test_empty_input(self):
        self.assertEqual(trading_events.parse_events([]), [])


if __name__ == "__main__":
    unittest.main()
