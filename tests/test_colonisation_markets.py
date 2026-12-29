"""colonisation_markets.py — your colony's real markets, and trade dividends.

Shapes copied from real data (2026-11-02): Market.json at Deshmukh Command
Outpost, Synuefai HR-T d4-7's Spansh dump, RedeemVoucher Type "trade".
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_markets as cm

SYS = "Synuefai HR-T d4-7"
NOW = datetime(2026, 11, 2, 14, 0, tzinfo=timezone.utc)
CAT = {"commodity_economies": {"steel": {}, "cmmcomposite": {}, "reactivearmour": {}, "liquidoxygen": {}}}


def market_json(ts, station="Deshmukh Command Outpost", stype="OnFootSettlement", items=None):
    return {"timestamp": ts, "event": "Market", "MarketID": 4399706371, "StationName": station,
            "StationType": stype, "StarSystem": SYS,
            "Items": items if items is not None else [
                {"Name": "$reactivearmour_name;", "Name_Localised": "Reactive Armour", "BuyPrice": 1720, "Stock": 13},
                {"Name": "$platinum_name;", "Name_Localised": "Platinum", "BuyPrice": 36325, "Stock": 0}]}


def spansh_station(name, stype, update, commodities, economies=None):
    return {"name": name, "type": stype, "economies": economies or {},
            "market": {"updateTime": update, "commodities": commodities}}


DUMP = {"stations": [
    spansh_station("Orbital Construction Site: Pak's Progress", "Space Construction Depot", "2026-11-02T12:28:32Z",
                   [{"symbol": "Steel", "name": "Steel", "supply": 0, "buyPrice": 0}]),
    spansh_station("C3C-D4D", "Drake-Class Carrier", "2026-11-02T12:31:31Z",
                   [{"symbol": "Steel", "name": "Steel", "supply": 5000, "buyPrice": 1}]),
], "bodies": [{"name": "9 a", "stations": [
    spansh_station("Openko Industries", "Settlement", "2026-10-24T01:04:51Z",
                   [{"symbol": "CMMComposite", "name": "CMM Composite", "supply": 919, "buyPrice": 3000},
                    {"symbol": "Steel", "name": "Steel", "supply": 0, "buyPrice": 0}], {"Industrial": 140.0}),
    spansh_station("Deshmukh Command Outpost", "Settlement", "2026-10-27T09:22:25Z",
                   [{"symbol": "ReactiveArmour", "name": "Reactive Armour", "supply": 4, "buyPrice": 1739}],
                   {"Military": 100.0}),
]}]}


class MarketsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(cm, "STORE", Path(self.tmp.name) / "markets.json")
        p.start()
        self.addCleanup(p.stop)

    def test_average_prices_keep_the_newest_and_survive_a_carriers_market(self):
        def board(at, **prices):
            doc = market_json(at, items=[{"Name": f"${k}_name;", "Name_Localised": k.title(), "MeanPrice": p}
                                         for k, p in prices.items()])
            (Path(self.tmp.name) / "Market.json").write_text(json.dumps(doc), encoding="utf-8")
            cm.capture(Path(self.tmp.name), set())
            return {k: v["price"] for k, v in cm.mean_prices().items()}
        board("2026-12-01T00:00:00Z", monazite=195083, gold=47609, junk=0)
        self.assertEqual(board("2026-12-02T00:00:00Z", monazite=200000), {"monazite": 200000, "gold": 47609})
        self.assertEqual(board("2026-11-01T00:00:00Z", monazite=5)["monazite"], 200000)

    def write_market(self, doc):
        (Path(self.tmp.name) / "Market.json").write_text(json.dumps(doc), encoding="utf-8")

    def test_market_json_keeps_only_goods_on_sale(self):
        rec = cm.from_market_json(market_json("2026-11-02T13:19:38Z"))
        self.assertEqual(rec["goods"], {"reactivearmour": {"name": "Reactive Armour", "supply": 13, "buy": 1720}})

    def test_depots_and_carriers_are_not_colony_markets(self):
        self.assertIsNone(cm.from_market_json(market_json("t", "Orbital Construction Site: X", "SpaceConstructionDepot")))
        self.assertIsNone(cm.from_market_json(market_json("t", "C3C-D4D", "FleetCarrier")))
        self.assertEqual(set(cm.from_spansh(DUMP)), {"Openko Industries", "Deshmukh Command Outpost"})

    def test_capture_only_planned_systems_and_only_newer(self):
        d = Path(self.tmp.name)
        self.write_market(market_json("2026-11-02T13:19:38Z"))
        self.assertFalse(cm.capture(d, {"Elsewhere"}))
        self.assertTrue(cm.capture(d, {SYS}))
        self.assertFalse(cm.capture(d, {SYS}))          # same snapshot again
        self.write_market(market_json("2026-11-01T00:00:00Z"))
        self.assertFalse(cm.capture(d, {SYS}))          # older than stored
        self.assertEqual(cm.load()[SYS]["Deshmukh Command Outpost"]["updated"], "2026-11-02T13:19:38Z")

    def test_newest_source_wins_and_keeps_spansh_economies(self):
        stored = {SYS: {"Deshmukh Command Outpost": cm.from_market_json(market_json("2026-11-02T13:19:38Z"))}}
        lm = cm.local(SYS, DUMP, stored, CAT, now=NOW)
        desh = next(s for s in lm["stations"] if s["station"] == "Deshmukh Command Outpost")
        self.assertEqual((desh["source"], desh["freshness"], desh["economies"]), ("journal", "fresh", {"Military": 100.0}))
        self.assertEqual(lm["sellers"]["reactivearmour"][0]["supply"], 13)

    def test_renamed_station_is_one_market(self):
        """Brittany Nicole became Hunt Prospect (MarketID 4399189507): an
        old-name snapshot stored before MarketID was kept, a Docked under the
        old name, and Spansh under the new — one row, the new name."""
        old = cm.from_market_json(market_json("2026-11-26T04:24:33Z", "Brittany Nicole", "Bernal"))
        del old["market_id"]
        dump = {"stations": [{**spansh_station("Hunt Prospect", "Ocellus Starport", "2026-12-04T14:50:16Z",
                                               [{"symbol": "Steel", "name": "Steel", "supply": 9, "buyPrice": 1}]),
                              "id": 4399189507}]}
        dock = {"kind": "dock", "timestamp": "2026-11-26T04:20:00Z", "market_id": 4399189507,
                "station": "Brittany Nicole", "system": SYS}
        lm = cm.local(SYS, dump, {SYS: {"Brittany Nicole": old}}, CAT, now=NOW, docks=[dock])
        self.assertEqual([s["station"] for s in lm["stations"]], ["Hunt Prospect"])
        # Alone, the journal's internal "Bernal" reads as the Ocellus it is.
        lm = cm.local(SYS, None, {SYS: {"Brittany Nicole": old}}, CAT, now=NOW)
        self.assertEqual(lm["stations"][0]["type"], "Ocellus Starport")

    def test_capture_replaces_old_name_snapshot(self):
        d = Path(self.tmp.name)
        self.write_market(market_json("2026-11-26T04:24:33Z", "Brittany Nicole", "Bernal"))
        self.assertTrue(cm.capture(d, {SYS}))
        self.write_market(market_json("2026-12-04T14:50:16Z", "Hunt Prospect", "Ocellus"))
        self.assertTrue(cm.capture(d, {SYS}))
        self.assertEqual(list(cm.load()[SYS]), ["Hunt Prospect"])

    def test_freshness_bands(self):
        lm = cm.local(SYS, DUMP, {}, CAT, now=NOW)
        by = {s["station"]: s["freshness"] for s in lm["stations"]}
        self.assertEqual(by, {"Deshmukh Command Outpost": "aging", "Openko Industries": "stale"})
        self.assertEqual(cm.freshness(3.0), "fresh")
        self.assertEqual(cm.freshness(7.0), "aging")
        self.assertEqual(cm.freshness(None), "unknown")

    def test_coverage_and_haul(self):
        lm = cm.local(SYS, DUMP, {}, CAT, [{"key": "cmmcomposite", "amount": 40000}, {"key": "steel", "amount": 60000}], now=NOW)
        self.assertEqual((lm["covered"], lm["of"]), (2, 4))
        self.assertEqual(lm["missing"], ["liquidoxygen", "steel"])
        self.assertEqual((lm["haul_local_t"], lm["haul_t"]), (40000, 100000))

    def test_other_goods_by_category(self):
        doc = market_json("2026-11-16T12:06:49Z", "Giger Beacon", "Dodec", [
            {"Name": "$gold_name;", "Name_Localised": "Gold", "Category_Localised": "Metals", "BuyPrice": 9000, "Stock": 300},
            {"Name": "$bauxite_name;", "Name_Localised": "Bauxite", "Category_Localised": "Minerals", "BuyPrice": 100, "Stock": 0},
            {"Name": "$steel_name;", "Name_Localised": "Steel", "Category_Localised": "Metals", "BuyPrice": 5000, "Stock": 50}])
        self.write_market(doc)
        cm.capture(Path(self.tmp.name), {SYS})
        stored = cm.load()
        self.assertEqual(stored[cm.CATEGORIES], {"gold": "Metals", "bauxite": "Minerals", "steel": "Metals"})
        lm = cm.local(SYS, DUMP, stored, CAT, now=NOW)
        self.assertEqual(set(lm["other"]), {"gold"})          # steel is construction, bauxite unstocked
        self.assertEqual((lm["other"]["gold"]["category"], lm["other"]["gold"]["sellers"][0]["supply"]), ("Metals", 300))
        giger = next(s for s in lm["stations"] if s["station"] == "Giger Beacon")
        self.assertEqual((giger["construction"], giger["goods"]), (["steel"], 2))

    def test_categories_learned_from_any_system(self):
        self.write_market({**market_json("t"), "StarSystem": "Elsewhere", "Items": [
            {"Name": "$silver_name;", "Category_Localised": "Metals", "Stock": 0}]})
        self.assertFalse(cm.capture(Path(self.tmp.name), {SYS}))
        self.assertEqual(cm.load()[cm.CATEGORIES], {"silver": "Metals"})
        self.assertEqual(cm.categories_from_spansh({"stations": [spansh_station("X", "Coriolis", "t", [
            {"symbol": "CMMComposite", "category": "Industrial Materials", "supply": 0}])]}),
            {"cmmcomposite": "Industrial materials"})

    def test_pads_boom_and_platinum_price(self):
        # Spansh dump shape (Reed's Rest, 2026-10-25): landingPads, controllingFactionState.
        port = {**spansh_station("Giger Beacon", "Coriolis Starport", "2026-11-01T10:00:00Z", [
            {"symbol": "Steel", "name": "Steel", "supply": 900, "buyPrice": 5000},
            {"symbol": "Platinum", "name": "Platinum", "supply": 0, "demand": 1200, "sellPrice": 224500}]),
            "landingPads": {"large": 2, "medium": 4, "small": 4}, "controllingFaction": "Brittany Nicole Co",
            "controllingFactionState": "Boom", "updateTime": "2026-11-01T10:00:00Z"}
        dump = {"stations": [port], "bodies": DUMP["bodies"]}
        lm = cm.local(SYS, dump, {}, CAT, now=NOW)
        giger = next(s for s in lm["stations"] if s["station"] == "Giger Beacon")
        self.assertEqual((giger["pad"], giger["boom"], giger["state_source"]), ("L", True, "spansh"))
        self.assertEqual(giger["buys"]["platinum"]["price"], 224500)
        self.assertEqual(lm["sellers"]["steel"][0]["pad"], "L")
        self.assertIsNone(next(s for s in lm["stations"] if s["station"] == "Openko Industries")["pad"])

        # A later dock of yours wins on state; its pads are the game's own.
        dock = {"kind": "dock", "system": SYS, "station": "Giger Beacon", "timestamp": "2026-11-02T09:00:00Z",
                "faction": "Brittany Nicole Co", "faction_state": "None", "pads": {"L": 0, "M": 2, "S": 4}}
        lm = cm.local(SYS, dump, {}, CAT, now=NOW, docks=[dock])
        giger = next(s for s in lm["stations"] if s["station"] == "Giger Beacon")
        self.assertEqual((giger["pad"], giger["boom"], giger["state_source"]), ("M", False, "journal"))
        # An older dock doesn't undo Spansh's newer state.
        lm = cm.local(SYS, dump, {}, CAT, now=NOW, docks=[{**dock, "timestamp": "2026-10-30T09:00:00Z"}])
        self.assertTrue(next(s for s in lm["stations"] if s["station"] == "Giger Beacon")["boom"])

    def test_boom_price_behind_another_state(self):
        # Nigh Landing, HIP 17465 (2026-11-21): Docked said Expansion, platinum paid 225,079.
        port = {**spansh_station("Nigh Landing", "Outpost", "2026-11-21T02:18:30Z", [
            {"symbol": "Platinum", "name": "Platinum", "supply": 0, "demand": 900, "sellPrice": 225079},
            {"symbol": "Painite", "name": "Painite", "supply": 0, "demand": 900, "sellPrice": 56000}]),
            "controllingFactionState": "Expansion"}
        lm = cm.local(SYS, {"stations": [port]}, {}, CAT, now=NOW, medians={"Platinum": 59675, "Painite": 56673})
        nigh = lm["stations"][0]
        self.assertEqual((nigh["state"], nigh["boom"], nigh["boom_price"]), ("Expansion", True, True))
        self.assertEqual((nigh["buys"]["platinum"]["x"], nigh["buys"]["painite"]["hot"]), (3.8, False))

    def test_sell_prices_across_colonies_best_first(self):
        st = lambda name, pad, price, hot=False: {"station": name, "pad": pad, "state": "None", "boom": hot,
                                                   "buys": {"platinum": {"name": "Platinum", "price": price,
                                                                         "demand": 50, "x": None, "hot": hot}}}
        out = cm.sell_prices({"A": {"stations": [st("Low", "L", 55000)]},
                              "B": {"stations": [st("Nigh Landing", "M", 225079, True), {"station": "Dry", "buys": {}}]}})
        self.assertEqual(out["systems"], ["A", "B"])
        [g] = out["goods"]
        self.assertEqual((g["best"], g["hot"]), (225079, True))
        self.assertEqual([(r["system"], r["station"], r["pad"]) for r in g["stations"]],
                         [("B", "Nigh Landing", "M"), ("A", "Low", "L")])

    def test_journal_snapshot_keeps_spansh_pads_and_reads_demand(self):
        port = {**spansh_station("Deshmukh Command Outpost", "Settlement", "2026-10-27T09:22:25Z", []),
                "landingPads": {"large": 1, "medium": 0, "small": 1}, "controllingFactionState": "Boom"}
        port["market"]["commodities"] = [{"symbol": "Steel", "supply": 1}]
        doc = market_json("2026-11-02T13:19:38Z", items=[
            {"Name": "$platinum_name;", "Name_Localised": "Platinum", "SellPrice": 59000, "Demand": 300, "Stock": 0}])
        stored = {SYS: {"Deshmukh Command Outpost": cm.from_market_json(doc)}}
        lm = cm.local(SYS, {"stations": [port]}, stored, CAT, now=NOW)
        desh = lm["stations"][0]
        self.assertEqual((desh["source"], desh["pad"], desh["boom"]), ("journal", "L", True))
        self.assertEqual(desh["buys"]["platinum"], {"name": "Platinum", "demand": 300, "price": 59000,
                                                  "x": None, "hot": False})


class DividendsTest(unittest.TestCase):
    def test_trade_vouchers_since_first_claim(self):
        log = [{"kind": "claim", "timestamp": "2026-10-17T11:18:16Z", "system": SYS}]
        vouchers = [
            {"timestamp": "2026-09-16T09:13:40Z", "type": "trade", "amount": 16668},   # before the claim
            {"timestamp": "2026-10-24T20:50:42Z", "type": "trade", "amount": 3143433},
            {"timestamp": "2026-10-25T10:00:00Z", "type": "bounty", "amount": 999},
            {"timestamp": "2026-11-02T13:26:38Z", "type": "trade", "amount": 150044, "station": "Deshmukh Command Outpost"},
        ]
        dv = cm.dividends(vouchers, log)
        self.assertEqual((dv["total"], dv["count"]), (3293477, 2))
        self.assertEqual(dv["payouts"][0]["amount"], 150044)

    def test_no_claim_no_dividends(self):
        self.assertEqual(cm.dividends([{"timestamp": "t", "type": "trade", "amount": 5}], [])["total"], 0)


if __name__ == "__main__":
    unittest.main()
