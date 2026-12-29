"""colonisation_stock.py — ship hold exact; carriers from your starting point.

Shapes copied from real journals (2026-10-17): a CargoTransfer carries no
carrier id (the dock does), and the carrier's MarketID is its CarrierID.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_stock as cs
from tests.support import fixture_model, isolated_app, system_record

OWN, SQUAD = 3706922240, 3713404672


def transfer(ts, direction, kind, n):
    return {"timestamp": ts, "event": "CargoTransfer",
            "Transfers": [{"Type": kind, "Count": n, "Direction": direction}]}


def stats(ts, cid, ctype, callsign, cargo):
    return {"timestamp": ts, "event": "CarrierStats", "CarrierID": cid, "CarrierType": ctype,
            "Callsign": callsign, "Name": callsign, "SpaceUsage": {"Cargo": cargo}}


def records(*pairs):
    out = []
    for ev, dock in pairs:
        cs.append(out, ev, dock)
    return out


class TestCollect(unittest.TestCase):

    def test_srv_transfer_without_dock_is_ignored(self):
        self.assertIsNone(cs.collect(transfer("t", "toship", "ancientcasket", 1), None))

    def test_only_newest_ship_and_carrier_stats_kept(self):
        r = records(({"timestamp": "1", "event": "Cargo", "Vessel": "Ship", "Count": 1,
                      "Inventory": [{"Name": "steel", "Count": 1}]}, None),
                    ({"timestamp": "2", "event": "Cargo", "Vessel": "Ship", "Count": 2,
                      "Inventory": [{"Name": "steel", "Count": 2}]}, None),
                    (stats("1", OWN, "FleetCarrier", "C3C-D4D", 10), None),
                    (stats("2", OWN, "FleetCarrier", "C3C-D4D", 20), None))
        self.assertEqual([x["k"] for x in r], ["ship", "carrier"])
        self.assertEqual(r[0]["hold"], {"steel": 2})
        self.assertEqual(r[1]["cargo"], 20)


class TestFold(unittest.TestCase):

    def setUp(self):
        self.recs = records(
            (stats("2026-10-17T00:00:00Z", OWN, "FleetCarrier", "C3C-D4D", 5000), None),
            (stats("2026-10-17T00:00:00Z", SQUAD, "SquadronCarrier", "T3ST", 3), None),
            (transfer("2026-10-17T01:00:00Z", "tocarrier", "steel", 700), OWN),     # before start
            (transfer("2026-10-17T03:00:00Z", "tocarrier", "steel", 784), OWN),
            (transfer("2026-10-17T04:00:00Z", "tocarrier", "titanium", 784), SQUAD),
            ({"timestamp": "2026-10-17T05:00:00Z", "event": "MarketSell", "MarketID": OWN,
              "Type": "steel", "Count": 16}, OWN),
            (transfer("2026-10-17T06:00:00Z", "toship", "steel", 100), OWN),
            ({"timestamp": "2026-10-17T07:00:00Z", "event": "Cargo", "Vessel": "Ship", "Count": 100,
              "Inventory": [{"Name": "steel", "Count": 100}]}, OWN),
        )

    def test_nothing_counted_on_carriers_until_started(self):
        st = cs.fold(self.recs, {})
        self.assertEqual(st["ship"], {"steel": 100})
        self.assertEqual([c["hold"] for c in st["carriers"]], [{}, {}])

    def test_counts_moves_after_start_per_carrier(self):
        st = cs.fold(self.recs, {"since": "2026-10-17T02:00:00Z"})
        own, squad = st["carriers"]
        self.assertEqual((own["callsign"], own["kind"]), ("C3C-D4D", "own"))
        self.assertEqual(own["hold"], {"steel": 784 + 16 - 100})
        self.assertEqual(own["reported_total"], 5000)
        self.assertEqual(squad["hold"], {"titanium": 784})
        held = cs.holdings_by_commodity(st)
        self.assertEqual(held["steel"]["total"], 700 + 100)
        self.assertEqual({b["where"] for b in held["steel"]["by"]}, {"Ship", "C3C-D4D"})

    def test_set_count_replaces_ledger_from_that_moment(self):
        store = {"since": "2026-10-17T02:00:00Z",
                 "counts": {str(OWN): {"steel": {"count": 5000, "at": "2026-10-17T05:30:00Z"}}}}
        own = cs.fold(self.recs, store)["carriers"][0]
        self.assertEqual(own["hold"]["steel"], 5000 - 100)    # only the 06:00 toship applies

    def test_ledger_never_negative(self):
        recs = records((stats("t", OWN, "FleetCarrier", "X", 1), None),
                       (transfer("2026-10-17T03:00:00Z", "toship", "steel", 50), OWN))
        self.assertEqual(cs.fold(recs, {"since": "2026-10-17T00:00:00Z"})["carriers"][0]["hold"], {})

    def test_cargo_json_newer_than_journal_wins(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "Cargo.json").write_text(json.dumps({
                "timestamp": "2026-10-17T09:00:00Z", "event": "Cargo", "Vessel": "Ship", "Count": 5,
                "Inventory": [{"Name": "titanium", "Count": 5}]}), encoding="utf-8")
            st = cs.fold(self.recs, {}, cs.read_cargo_json(Path(d)))
        self.assertEqual(st["ship"], {"titanium": 5})


class TestRoutes(unittest.TestCase):

    def test_plan_materials_carry_holdings(self):
        model = fixture_model({"Sys": system_record("Sys", bodies={})})
        model["colonisation_stock_log"] = records(
            ({"timestamp": "2026-10-17T07:00:00Z", "event": "Cargo", "Vessel": "Ship", "Count": 1000,
              "Inventory": [{"Name": "steel", "Count": 1000}]}, None))
        with isolated_app(model) as (client, _tmp):
            client.put("/api/colonisation/plan/Sys", json={"sites": [{"facility": "coriolis"}]})
            fc = client.get("/api/colonisation/plan/Sys").get_json()["forecast"]
            steel = next(r for r in fc["haul"]["buy_list"] if r["key"] == "steel")
            self.assertEqual(steel["have"], 1000)
            self.assertEqual(steel["have_by"], [{"where": "Ship", "count": 1000}])
            self.assertEqual(steel["short_next"], steel["next"] - 1000)
            self.assertEqual(fc["haul"]["next_collected"], 1000)
            # Shared down the build order: the next site claims the steel first.
            site_steel = next(i for i in fc["sites"][0]["need"] if i["key"] == "steel")
            self.assertEqual(site_steel["have"], 1000)
            self.assertEqual(fc["sites"][0]["collected"], 1000)
            r = client.post("/api/colonisation/stock/count", json={"carrier": "x", "commodity": "steel"})
            self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
