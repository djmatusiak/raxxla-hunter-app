"""mining_sessions.py — sessionizing the mining log and following the ore back
out to sales and carrier fuel. Pure functions over already-parsed records, so
none of this touches parser.py or a journal file."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mining_sessions

RING = "Athaiwyg ZO-D c26-22 A 3 A Ring"
OTHER_RING = "Nessa 7 A Ring"


def refined(ts, commodity="Tritium", ring=RING, system="Athaiwyg ZO-D c26-22"):
    return {"timestamp": ts, "kind": "refined", "commodity": commodity,
            "ring": ring, "system": system}


def prospected(ts, content="Material Content: High", ring=RING, materials=None,
               system="Athaiwyg ZO-D c26-22"):
    return {"timestamp": ts, "kind": "prospected", "content": content, "ring": ring,
            "system": system, "materials": materials or [{"name": "Tritium", "proportion": 20.0}]}


def drone(ts, drone_type="Collection", ring=RING, system="Athaiwyg ZO-D c26-22"):
    return {"timestamp": ts, "kind": "drone_launched", "drone_type": drone_type,
            "ring": ring, "system": system}


def refined_surface(ts, commodity="Silver", body="Colonia 3 c a", system="Colonia"):
    # Rhino surface mining: never has a ring, only a surface_body.
    return {"timestamp": ts, "kind": "refined", "commodity": commodity,
            "ring": None, "surface_body": body, "system": system}


def material_collected(ts, name="Iron", count=1, body="Colonia 3 c a", system="Colonia"):
    return {"timestamp": ts, "kind": "material_collected", "name": name, "count": count,
            "ring": None, "surface_body": body, "system": system}


def buy(ts, commodity="tritium", count=100, price=50000):
    return {"timestamp": ts, "kind": "buy", "commodity": commodity, "count": count,
            "unit_price": price, "total": count * price, "system": "Sol", "station": "Abraham Lincoln"}


def sell(ts, commodity="Tritium", count=100, price=60000, station="Ryman Enterprise",
         system="Lhou Mans"):
    return {"timestamp": ts, "kind": "sell", "commodity": commodity, "count": count,
            "unit_price": price, "total": count * price, "system": system, "station": station}


def deposit(ts, amount=100):
    return {"timestamp": ts, "amount": amount}


class TestSessionize(unittest.TestCase):

    def test_continuous_activity_is_one_session(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:05:00Z"),
               refined("2026-04-27T01:10:00Z")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 1)

    def test_a_long_gap_splits(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T03:00:00Z")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 2)

    def test_an_unload_run_to_the_carrier_stays_in_one_session(self):
        """The behaviour the 45-minute default exists for: the author's real logs show
        8-12 minute round trips to the carrier inside one mining trip, and a
        tighter threshold would shatter a session into fragments."""
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:12:00Z"),
               refined("2026-04-27T01:24:00Z")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 1)

    def test_changing_ring_splits_even_with_no_time_gap(self):
        log = [refined("2026-04-27T01:00:00Z", ring=RING),
               refined("2026-04-27T01:01:00Z", ring=OTHER_RING)]
        self.assertEqual(len(mining_sessions.sessionize(log)), 2)

    def test_unknown_ring_does_not_split_on_its_own(self):
        """A drop the log didn't catch must not fragment a real session on
        missing data alone."""
        log = [refined("2026-04-27T01:00:00Z", ring=RING),
               refined("2026-04-27T01:01:00Z", ring=None),
               refined("2026-04-27T01:02:00Z", ring=RING)]
        self.assertEqual(len(mining_sessions.sessionize(log)), 1)

    def test_changing_surface_body_splits_even_with_no_time_gap(self):
        # Rhino sessions never carry a ring, so the same kind of split has to
        # happen one level down, on surface_body, before falling to system.
        log = [refined_surface("2026-04-27T01:00:00Z", body="Colonia 3 c a"),
               refined_surface("2026-04-27T01:01:00Z", body="Colonia 3 c")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 2)

    def test_same_surface_body_stays_one_session(self):
        log = [refined_surface("2026-04-27T01:00:00Z"),
               material_collected("2026-04-27T01:00:05Z"),
               refined_surface("2026-04-27T01:05:00Z")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 1)

    def test_different_system_splits_when_neither_names_a_ring(self):
        log = [refined("2026-04-27T01:00:00Z", ring=None, system="Sol"),
               refined("2026-04-27T01:01:00Z", ring=None, system="Lave")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 2)

    def test_gap_threshold_is_configurable(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:20:00Z")]
        self.assertEqual(len(mining_sessions.sessionize(log, gap_minutes=15)), 2)
        self.assertEqual(len(mining_sessions.sessionize(log, gap_minutes=30)), 1)

    def test_empty_log(self):
        self.assertEqual(mining_sessions.sessionize([]), [])

    def test_unparseable_timestamps_do_not_crash_or_split(self):
        log = [refined("not-a-date"), refined("also-not-a-date")]
        self.assertEqual(len(mining_sessions.sessionize(log)), 1)


class TestSummarizeSession(unittest.TestCase):

    def test_tallies(self):
        records = [
            prospected("2026-04-27T01:00:00Z", content="Material Content: High"),
            prospected("2026-04-27T01:01:00Z", content="Material Content: Low"),
            drone("2026-04-27T01:02:00Z", "Prospector"),
            drone("2026-04-27T01:02:30Z", "Collection"),
            refined("2026-04-27T01:03:00Z"),
            refined("2026-04-27T01:04:00Z"),
            refined("2026-04-27T01:05:00Z", commodity="Low Temp. Diamonds"),
            {"timestamp": "2026-04-27T01:06:00Z", "kind": "cracked", "body": RING, "ring": RING},
        ]
        s = mining_sessions.summarize_session(records)
        self.assertEqual(s["ring"], RING)
        self.assertEqual(s["prospected"], 2)
        self.assertEqual(s["prospect_hits"], 1)
        self.assertEqual(s["hit_rate"], 0.5)
        self.assertEqual(s["tons"], 3)
        self.assertEqual(s["tons_by_commodity"], {"Tritium": 2, "Low Temp. Diamonds": 1})
        self.assertEqual(s["cracked"], 1)
        self.assertEqual(s["limpets"], {"Prospector": 1, "Collection": 1})
        self.assertEqual(s["limpets_total"], 2)
        self.assertEqual(s["duration_minutes"], 6.0)
        self.assertFalse(s["limpet_only"])

    def test_surface_session_reports_body_and_raw_materials(self):
        records = [
            refined_surface("2026-09-02T02:14:00Z", commodity="Silver"),
            material_collected("2026-09-02T02:14:05Z", name="Iron", count=1),
            material_collected("2026-09-02T02:14:10Z", name="Iron", count=1),
            material_collected("2026-09-02T02:14:15Z", name="Nickel", count=1),
        ]
        s = mining_sessions.summarize_session(records)
        self.assertIsNone(s["ring"])
        self.assertEqual(s["body"], "Colonia 3 c a")
        self.assertTrue(s["surface"])
        self.assertEqual(s["raw_materials"], {"Iron": 2, "Nickel": 1})
        self.assertEqual(s["rock_materials"], {})

    def test_materials_shot_from_rocks_come_in_threes(self):
        s = mining_sessions.summarize_session([
            material_collected("2026-12-22T03:30:00Z", name="Iron", count=1),
            material_collected("2026-12-22T03:30:38Z", name="Iron", count=3)])
        self.assertEqual((s["raw_materials"], s["rock_materials"]), ({"Iron": 4}, {"Iron": 3}))

    def test_ring_session_has_no_body_and_is_not_surface(self):
        s = mining_sessions.summarize_session([refined("2026-04-27T01:00:00Z")])
        self.assertIsNone(s["body"])
        self.assertFalse(s["surface"])
        self.assertEqual(s["raw_materials"], {})

    def test_missing_content_counts_toward_total_but_never_toward_hits(self):
        records = [prospected("2026-04-27T01:00:00Z", content=None)]
        s = mining_sessions.summarize_session(records)
        self.assertEqual(s["prospected"], 1)
        self.assertEqual(s["prospect_hits"], 0)

    def test_limpet_only_group_is_flagged(self):
        """Collection limpets doing salvage, not mining — real journal activity
        that must not be counted as a mining session."""
        s = mining_sessions.summarize_session([drone("2026-04-21T20:00:00Z"),
                                               drone("2026-04-21T20:01:00Z")])
        self.assertTrue(s["limpet_only"])
        self.assertEqual(s["tons"], 0)

    def test_rock_contents_counted_across_prospected_asteroids(self):
        records = [
            prospected("2026-04-27T01:00:00Z", materials=[{"name": "Tritium"}, {"name": "Water"}]),
            prospected("2026-04-27T01:01:00Z", materials=[{"name": "Tritium"}]),
        ]
        s = mining_sessions.summarize_session(records)
        self.assertEqual(s["materials_seen"]["Tritium"], 2)
        self.assertEqual(s["materials_seen"]["Water"], 1)

    def test_tons_per_hour(self):
        records = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:30:00Z")]
        s = mining_sessions.summarize_session(records)
        self.assertEqual(s["tons"], 2)
        self.assertAlmostEqual(s["tons_per_hour"], 4.0)


class TestBuildAttribution(unittest.TestCase):

    def test_mined_then_sold_credits_the_session(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:01:00Z")]
        out = mining_sessions.build(log, [sell("2026-04-28T00:00:00Z", count=2, price=60000)], [])
        s = out["sessions"][0]
        self.assertEqual(s["sold_tons"], 2)
        self.assertEqual(s["sold_value"], 120000)
        self.assertEqual(s["unsold_tons"], 0)

    def test_bought_tonnage_sold_on_is_never_mining_income(self):
        """The whole reason purchases enter the FIFO pool: a haul trader's
        tritium runs must not be credited to a mining session."""
        log = [refined("2026-04-27T01:00:00Z")]
        trading = [buy("2026-04-26T00:00:00Z", count=1000),
                   sell("2026-04-28T00:00:00Z", count=500, price=60000)]
        out = mining_sessions.build(log, trading, [])
        self.assertEqual(out["sessions"][0]["sold_tons"], 0)
        self.assertEqual(out["overview"]["purchased_tons_sold"], 500)

    def test_mined_tritium_burned_as_fuel_is_attributed_and_valued(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:01:00Z")]
        # The purchase lands *after* the deposit, so the only tritium on hand
        # when the tank is topped up is the mined tonnage. It still sets the
        # valuation basis, which is a price, not an inventory.
        trading = [buy("2026-05-20T00:00:00Z", count=100, price=50000)]
        out = mining_sessions.build(log, trading, [deposit("2026-04-27T02:00:00Z", amount=2)])
        s = out["sessions"][0]
        self.assertEqual(s["fuel_tons"], 2)
        self.assertEqual(s["fuel_value"], 100000)  # 2 t at the 50,000/t basis
        self.assertEqual(s["sold_tons"], 0)
        self.assertEqual(s["unsold_tons"], 0)

    def test_fuel_basis_is_tonnage_weighted_and_reports_its_range(self):
        trading = [buy("2026-04-01T00:00:00Z", count=1000, price=2565),
                   buy("2026-05-01T00:00:00Z", count=1000, price=50000)]
        out = mining_sessions.build([refined("2026-06-01T00:00:00Z")], trading, [])
        basis = out["fuel_value_basis"]
        self.assertAlmostEqual(basis["unit_price"], (1000 * 2565 + 1000 * 50000) / 2000)
        self.assertEqual(basis["min_price"], 2565)
        self.assertEqual(basis["max_price"], 50000)
        self.assertEqual(basis["purchases"], 2)

    def test_no_purchases_means_fuel_cannot_be_valued_at_all(self):
        """None, not zero — a zero would read as 'the fuel was worthless'."""
        out = mining_sessions.build([refined("2026-04-27T01:00:00Z")], [],
                                    [deposit("2026-04-27T02:00:00Z", amount=1)])
        self.assertIsNone(out["fuel_value_basis"])
        self.assertIsNone(out["sessions"][0]["fuel_value"])
        self.assertIsNone(out["overview"]["fuel_value"])
        self.assertEqual(out["sessions"][0]["fuel_tons"], 1)

    def test_journal_spelling_of_a_commodity_does_not_split_the_inventory(self):
        """MiningRefined says "Tritium"; MarketBuy says "tritium". Unnormalised,
        every fuel deposit would draw only on mined tonnage."""
        log = [refined("2026-04-27T01:00:00Z", commodity="Tritium")]
        trading = [buy("2026-04-26T00:00:00Z", commodity="tritium", count=1000, price=50000)]
        out = mining_sessions.build(log, trading, [deposit("2026-04-28T00:00:00Z", amount=900)])
        # The purchase is chronologically first, so FIFO burns it before the
        # mined ton — the mined ton is untouched, not charged with the lot.
        self.assertEqual(out["sessions"][0]["fuel_tons"], 0)
        self.assertEqual(out["sessions"][0]["unsold_tons"], 1)
        self.assertEqual(out["overview"]["unattributed_fuel_tons"], 0)

    def test_ore_neither_sold_nor_burned_is_still_held(self):
        out = mining_sessions.build([refined("2026-04-27T01:00:00Z",
                                              commodity="Low Temp. Diamonds")], [], [])
        self.assertEqual(out["sessions"][0]["unsold_tons"], 1)
        self.assertEqual(out["sessions"][0]["sold_tons"], 0)

    def test_disposal_with_nothing_on_hand_is_unattributed_not_invented(self):
        """Salvage sold with no purchase and no mining behind it — the author's Guardian
        artefacts. Must never be charged to a session that didn't mine it."""
        out = mining_sessions.build([refined("2026-04-27T01:00:00Z")],
                                    [sell("2026-04-26T00:00:00Z", commodity="Painite", count=50)], [])
        self.assertEqual(out["overview"]["unattributed_sold_tons"], 50)
        self.assertEqual(out["sessions"][0]["sold_tons"], 0)

    def test_sale_venues_rolled_up_per_station(self):
        log = [refined(f"2026-04-27T01:0{i}:00Z") for i in range(4)]
        trading = [sell("2026-04-28T00:00:00Z", count=2, price=60000, station="A", system="Sol"),
                   sell("2026-04-28T01:00:00Z", count=2, price=70000, station="B", system="Lave")]
        out = mining_sessions.build(log, trading, [])
        venues = out["sessions"][0]["sale_venues"]
        self.assertEqual(len(venues), 2)
        self.assertEqual({v["station"] for v in venues}, {"A", "B"})
        self.assertEqual(sum(v["tons"] for v in venues), 4)

    def test_a_ton_mined_and_sold_in_the_same_second_is_mined_first(self):
        out = mining_sessions.build([refined("2026-04-27T01:00:00Z")],
                                    [sell("2026-04-27T01:00:00Z", count=1, price=60000)], [])
        self.assertEqual(out["sessions"][0]["sold_tons"], 1)

    def test_fifo_splits_one_sale_across_two_sessions(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-28T01:00:00Z")]
        out = mining_sessions.build(log, [sell("2026-04-29T00:00:00Z", count=2, price=60000)], [])
        self.assertEqual(len(out["sessions"]), 2)
        self.assertEqual(sum(s["sold_tons"] for s in out["sessions"]), 2)
        for s in out["sessions"]:
            self.assertEqual(s["sold_tons"], 1)


class TestLabels(unittest.TestCase):
    """Following chosen tons, which is how a deposit gets its credits."""

    LOG = [refined_surface(f"2026-12-26T14:45:{i:02d}Z", "Gold") for i in range(4)]

    def test_each_label_gets_its_own_sales(self):
        sales = [sell("2026-12-26T16:00:00Z", "gold", 2, 50000), sell("2026-12-26T17:00:00Z", "gold", 1, 10000)]
        out = mining_sessions.build(self.LOG, sales, labels={0: "a", 2: "b", 3: "b"})["by_label"]
        self.assertEqual((out["a"]["sold_value"], out["a"]["unsold_tons"]), (50000, 0))
        self.assertEqual((out["b"]["tons"], out["b"]["sold_value"], out["b"]["unsold_tons"]), (2, 10000, 1))

    def test_lost_with_the_ship(self):
        out = mining_sessions.build(self.LOG, labels={3: "a"},
                                    deaths=[{"timestamp": "2026-12-26T16:00:00Z", "aboard": 4}])["by_label"]
        self.assertEqual((out["a"]["lost_tons"], out["a"]["unsold_tons"]), (1, 0))

    def test_labels_change_nothing_else(self):
        sales = [sell("2026-12-26T16:00:00Z", "gold", 2, 50000)]
        plain, labelled = mining_sessions.build(self.LOG, sales), mining_sessions.build(self.LOG, sales, labels={0: "a"})
        self.assertEqual(plain.pop("by_label"), {})
        labelled.pop("by_label")
        self.assertEqual(plain, labelled)


class TestBuildOverview(unittest.TestCase):

    def test_overview_excludes_limpet_only_groups_from_every_rate(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:30:00Z"),
               drone("2026-05-01T00:00:00Z"), drone("2026-05-01T00:10:00Z")]
        o = mining_sessions.build(log, [], [])["overview"]
        self.assertEqual(o["sessions"], 1)
        self.assertEqual(o["limpet_only_sessions"], 1)
        self.assertEqual(o["limpets"], 0)          # the mining session launched none
        self.assertEqual(o["limpet_only_limpets"], 2)
        self.assertAlmostEqual(o["tons_per_hour"], 4.0)  # 2 t over 30 min, salvage excluded

    def test_surface_sites_counted_separately_from_rings(self):
        log = [refined("2026-04-27T01:00:00Z", ring=RING),
               refined_surface("2026-09-02T02:00:00Z", body="Colonia 3 c a")]
        o = mining_sessions.build(log, [], [])["overview"]
        self.assertEqual(o["rings"], 1)
        self.assertEqual(o["surface_sites"], 1)

    def test_sessions_are_newest_first(self):
        log = [refined("2026-04-01T01:00:00Z"), refined("2026-06-01T01:00:00Z")]
        out = mining_sessions.build(log, [], [])
        self.assertEqual(out["sessions"][0]["started_at"], "2026-06-01T01:00:00Z")

    def test_total_value_is_revenue_plus_avoided_fuel_cost(self):
        log = [refined("2026-04-27T01:00:00Z"), refined("2026-04-27T01:01:00Z")]
        trading = [buy("2026-04-01T00:00:00Z", count=10, price=50000),
                   sell("2026-04-27T03:00:00Z", count=1, price=60000)]
        out = mining_sessions.build(log, trading, [deposit("2026-04-27T04:00:00Z", amount=1)])
        o = out["overview"]
        # 1 t sold at 60,000 + 1 t of fuel valued at the 50,000/t basis. The
        # purchased 10 t is chronologically first, so FIFO consumes it before
        # any mined ton — leaving the mined tons for the later disposals.
        self.assertEqual(o["sold_tons"] + o["fuel_tons"] + o["unsold_tons"], 2)
        self.assertEqual(o["total_value"], o["sold_value"] + o["fuel_value"])

    def test_log_range_is_the_exact_slice_of_the_log(self):
        log = [refined("2026-04-01T01:00:00Z"), drone("2026-04-01T01:01:00Z"),
               refined("2026-04-01T01:02:00Z", ring=OTHER_RING),
               refined("2026-06-01T01:00:00Z")]
        out = mining_sessions.build(log, [], [])
        ranges = sorted(s["log_range"] for s in out["sessions"])
        self.assertEqual(ranges, [[0, 2], [2, 3], [3, 4]])
        for s in out["sessions"]:
            a, b = s["log_range"]
            self.assertEqual(b - a, s["event_count"])
            self.assertEqual(log[a]["timestamp"], s["started_at"])

    def test_empty_everything(self):
        out = mining_sessions.build([], [], [])
        self.assertEqual(out["sessions"], [])
        self.assertEqual(out["overview"]["sessions"], 0)
        self.assertEqual(out["overview"]["tons"], 0)
        self.assertIsNone(out["overview"]["tons_per_hour"])
        self.assertIsNone(out["fuel_value_basis"])

    def test_gap_echoed_back_for_the_caller(self):
        self.assertEqual(mining_sessions.build([], [], [], gap_minutes=90)["gap_minutes"], 90)




class TestLostWithTheShip(unittest.TestCase):
    """A death writes off ore aboard (ship or SRV) and leaves carrier cargo
    alone. Without it, the author's 2026-12-18 Synuefai monazite — 206 t aboard, then
    a Died nine minutes later — took 206 t of the next session's sale."""

    MON = "Monazite"

    def mined(self, day, n, ring, start_hour=1):
        return [refined(f"2026-12-{day}T{start_hour:02d}:{m // 60:02d}:{m % 60:02d}Z", commodity=self.MON, ring=ring)
                for m in range(n)]

    def test_death_loses_aboard_ore_and_the_sale_goes_to_the_next_session(self):
        log = self.mined(18, 3, RING) + self.mined(21, 5, OTHER_RING)
        out = mining_sessions.build(log, [sell("2026-12-21T09:00:00Z", commodity="monazite", count=5, price=833112)],
                                    [], deaths=[{"timestamp": "2026-12-18T05:00:00Z", "aboard": 3}])
        new, old = out["sessions"]
        self.assertEqual(old["lost_tons"], 3)
        self.assertEqual(old["sold_tons"], 0)
        self.assertEqual(old["unsold_tons"], 0)
        self.assertEqual(new["sold_tons"], 5)
        self.assertEqual(new["sold_value"], 5 * 833112)
        self.assertEqual(out["overview"]["lost_tons"], 3)

    def test_carrier_cargo_survives_a_death(self):
        log = [refined(f"2026-04-27T01:0{i}:00Z") for i in range(4)]
        transfers = [{"timestamp": "2026-04-27T02:00:00Z", "commodity": "tritium", "count": 3, "direction": "tocarrier"},
                     {"timestamp": "2026-04-29T00:00:00Z", "commodity": "tritium", "count": 3, "direction": "toship"}]
        out = mining_sessions.build(log, [sell("2026-04-29T01:00:00Z", count=3)], [],
                                    transfers=transfers, deaths=[{"timestamp": "2026-04-28T00:00:00Z", "aboard": 1}])
        s = out["sessions"][0]
        self.assertEqual(s["lost_tons"], 1)
        self.assertEqual(s["sold_tons"], 3)

    def test_srv_unload_toship_is_not_a_carrier_move(self):
        """The Rhino unloading into the ship is also `toship`; with nothing in
        the carrier it must change nothing, and the ore is still lost on death."""
        log = self.mined(18, 2, RING)
        transfers = [{"timestamp": "2026-12-18T02:00:00Z", "commodity": "monazite", "count": 2, "direction": "toship"}]
        out = mining_sessions.build(log, [], [], transfers=transfers, deaths=[{"timestamp": "2026-12-18T03:00:00Z", "aboard": 2}])
        self.assertEqual(out["sessions"][0]["lost_tons"], 2)

    def test_loss_is_capped_at_the_hold_newest_first(self):
        """Ore with no recorded fate stays "aboard" in the model; a death with
        an empty hold must not write it off, and a part-full hold loses its
        newest lots, not the oldest."""
        log = self.mined(10, 2, RING) + self.mined(18, 3, OTHER_RING)
        empty = mining_sessions.build(log, [], [], deaths=[{"timestamp": "2026-12-19T00:00:00Z", "aboard": 0}])
        self.assertEqual(sum(s["lost_tons"] for s in empty["sessions"]), 0)
        unknown = mining_sessions.build(log, [], [], deaths=[{"timestamp": "2026-12-19T00:00:00Z", "aboard": None}])
        self.assertEqual(sum(s["lost_tons"] for s in unknown["sessions"]), 0)
        part = mining_sessions.build(log, [], [], deaths=[{"timestamp": "2026-12-19T00:00:00Z", "aboard": 3}])
        new, old = part["sessions"]
        self.assertEqual((new["lost_tons"], old["lost_tons"]), (3, 0))

    def test_no_deaths_no_transfers_behaves_as_before(self):
        log = self.mined(18, 2, RING)
        out = mining_sessions.build(log, [sell("2026-12-19T00:00:00Z", commodity="monazite", count=2)], [])
        self.assertEqual(out["sessions"][0]["sold_tons"], 2)
        self.assertEqual(out["sessions"][0]["lost_tons"], 0)


if __name__ == "__main__":
    unittest.main()
