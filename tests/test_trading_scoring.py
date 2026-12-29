"""trading_scoring.py — pure aggregation over an already-parsed trading_log,
independent of trading_events.py's parsing (Phase 9, see
plans/combat-trading-mining-tabs.md)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import trading_scoring


def buy(commodity, count, price, system="Sol", station=None, ts="2026-07-20T01:00:00Z", total=None):
    return {"kind": "buy", "commodity": commodity, "count": count,
            "unit_price": price, "system": system, "station": station, "timestamp": ts,
            "total": count * price if total is None else total}


def sell(commodity, count, price, system="Lave", station=None, ts="2026-07-20T02:00:00Z", total=None):
    return {"kind": "sell", "commodity": commodity, "count": count,
            "unit_price": price, "system": system, "station": station, "timestamp": ts,
            "total": count * price if total is None else total}


class TestRoundTrips(unittest.TestCase):

    def test_simple_buy_then_sell_matches_fully(self):
        log = [buy("Gold", 10, 100), sell("Gold", 10, 150)]
        trips = trading_scoring.round_trips(log)
        self.assertEqual(len(trips), 1)
        t = trips[0]
        self.assertEqual(t["quantity"], 10)
        self.assertEqual(t["buy_system"], "Sol")
        self.assertEqual(t["sell_system"], "Lave")
        self.assertEqual(t["profit"], 500)

    def test_station_carried_through(self):
        log = [buy("Gold", 10, 100, station="Farseer Inc"), sell("Gold", 10, 150, station="Ryman Enterprise")]
        t = trading_scoring.round_trips(log)[0]
        self.assertEqual(t["buy_station"], "Farseer Inc")
        self.assertEqual(t["sell_station"], "Ryman Enterprise")

    def test_partial_sell_leaves_remainder_in_the_buy_queue(self):
        log = [buy("Gold", 10, 100), sell("Gold", 4, 150)]
        trips = trading_scoring.round_trips(log)
        self.assertEqual(len(trips), 1)
        self.assertEqual(trips[0]["quantity"], 4)
        self.assertEqual(trips[0]["profit"], 200)

    def test_sell_with_no_prior_buy_produces_no_trip(self):
        """Nothing to match against — e.g. cargo acquired via mining or a
        mission, not a MarketBuy. Not fabricated as a zero-cost trip."""
        log = [sell("Gold", 10, 150)]
        self.assertEqual(trading_scoring.round_trips(log), [])

    def test_buy_with_no_matching_sell_produces_no_trip(self):
        """Still in the hold (or sold via a route this scoring can't see) —
        excluded from profit, not guessed at."""
        log = [buy("Gold", 10, 100)]
        self.assertEqual(trading_scoring.round_trips(log), [])

    def test_fifo_order_across_multiple_buys(self):
        log = [
            buy("Gold", 5, 100, system="Sol", ts="2026-07-20T01:00:00Z"),
            buy("Gold", 5, 120, system="Lave", ts="2026-07-20T01:30:00Z"),
            sell("Gold", 6, 150),
        ]
        trips = trading_scoring.round_trips(log)
        self.assertEqual(len(trips), 2)
        self.assertEqual(trips[0]["buy_system"], "Sol")
        self.assertEqual(trips[0]["quantity"], 5)
        self.assertEqual(trips[1]["buy_system"], "Lave")
        self.assertEqual(trips[1]["quantity"], 1)

    def test_different_commodities_never_cross_match(self):
        log = [buy("Gold", 10, 100), sell("Silver", 10, 150)]
        self.assertEqual(trading_scoring.round_trips(log), [])

    def test_loss_making_trip_has_negative_profit(self):
        log = [buy("Gold", 10, 200), sell("Gold", 10, 150)]
        trips = trading_scoring.round_trips(log)
        self.assertEqual(trips[0]["profit"], -500)

    def test_records_missing_commodity_name_are_skipped(self):
        log = [{"kind": "buy", "commodity": None, "count": 5, "unit_price": 100}]
        self.assertEqual(trading_scoring.round_trips(log), [])


class TestRepeatedRoutes(unittest.TestCase):

    def test_single_trip_on_a_pair_is_not_a_route(self):
        """A pair traded only once isn't 'repeated' — must not fabricate a
        route out of a single lucky run."""
        log = [buy("Gold", 10, 100), sell("Gold", 10, 150)]
        self.assertEqual(trading_scoring.repeated_routes(log), [])

    def test_two_trips_on_the_same_pair_becomes_a_route(self):
        log = [
            buy("Gold", 10, 100), sell("Gold", 10, 150),
            buy("Gold", 10, 100), sell("Gold", 10, 150),
        ]
        routes = trading_scoring.repeated_routes(log)
        self.assertEqual(len(routes), 1)
        r = routes[0]
        self.assertEqual(r["buy_system"], "Sol")
        self.assertEqual(r["sell_system"], "Lave")
        self.assertEqual(r["trips"], 2)
        self.assertEqual(r["total_profit"], 1000)
        self.assertEqual(r["total_quantity"], 20)
        self.assertEqual(r["commodities"], ["Gold"])

    def test_unprofitable_repeated_pair_is_not_a_route(self):
        log = [
            buy("Gold", 10, 200), sell("Gold", 10, 150),
            buy("Gold", 10, 200), sell("Gold", 10, 150),
        ]
        self.assertEqual(trading_scoring.repeated_routes(log), [])

    def test_different_system_pairs_kept_separate(self):
        log = [
            buy("Gold", 10, 100, system="Sol"), sell("Gold", 10, 150, system="Lave"),
            buy("Gold", 10, 100, system="Sol"), sell("Gold", 10, 150, system="Lave"),
            buy("Silver", 5, 50, system="Lave"), sell("Silver", 5, 80, system="Sol"),
            buy("Silver", 5, 50, system="Lave"), sell("Silver", 5, 80, system="Sol"),
        ]
        routes = trading_scoring.repeated_routes(log)
        pairs = {(r["buy_system"], r["sell_system"]) for r in routes}
        self.assertEqual(pairs, {("Sol", "Lave"), ("Lave", "Sol")})

    def test_routes_sorted_by_total_profit_descending(self):
        log = [
            buy("Gold", 10, 100), sell("Gold", 10, 110),
            buy("Gold", 10, 100), sell("Gold", 10, 110),
            buy("Silver", 10, 100, system="Sol", ts="2026-07-20T03:00:00Z"),
            sell("Silver", 10, 300, system="HIP 1", ts="2026-07-20T04:00:00Z"),
            buy("Silver", 10, 100, system="Sol", ts="2026-07-20T05:00:00Z"),
            sell("Silver", 10, 300, system="HIP 1", ts="2026-07-20T06:00:00Z"),
        ]
        routes = trading_scoring.repeated_routes(log)
        self.assertEqual(routes[0]["sell_system"], "HIP 1")

    def test_no_data_at_all(self):
        self.assertEqual(trading_scoring.repeated_routes([]), [])


class TestSummary(unittest.TestCase):

    def test_summary_totals(self):
        log = [buy("Gold", 10, 100), sell("Gold", 10, 150)]
        out = trading_scoring.summary(log)
        self.assertEqual(out["total_profit"], 500)
        self.assertEqual(out["trip_count"], 1)
        self.assertEqual(out["total_quantity"], 10)
        self.assertEqual(out["avg_margin_per_unit"], 50.0)

    def test_no_trips_gives_none_avg_margin_not_divide_by_zero(self):
        out = trading_scoring.summary([])
        self.assertEqual(out["total_profit"], 0)
        self.assertIsNone(out["avg_margin_per_unit"])

    def test_no_community_goals_passed_skips_tagging(self):
        log = [buy("Gold", 10, 100), sell("Gold", 10, 150)]
        out = trading_scoring.summary(log)
        self.assertNotIn("community_goal", out["round_trips"][0])
        self.assertNotIn("community_goal_totals", out)


CG = {
    1: {"cgid": 1, "name": "Lhou Mans Evacuation", "system": "Lhou Mans", "market": "Ryman Enterprise",
        "joined_at": "2026-05-02T06:18:28Z", "expiry": "2026-05-14T08:00:00Z"},
}


class TestTagCommunityGoals(unittest.TestCase):

    def test_matching_system_station_and_window_tags_the_trip(self):
        trips = [{"sell_system": "Lhou Mans", "sell_station": "Ryman Enterprise",
                  "sold_at": "2026-05-05T00:00:00Z", "quantity": 10, "profit": 500}]
        tagged = trading_scoring.tag_community_goals(trips, CG)
        self.assertEqual(tagged[0]["community_goal"], {"cgid": 1, "name": "Lhou Mans Evacuation"})

    def test_wrong_station_not_tagged(self):
        trips = [{"sell_system": "Lhou Mans", "sell_station": "Some Other Station",
                  "sold_at": "2026-05-05T00:00:00Z"}]
        self.assertIsNone(trading_scoring.tag_community_goals(trips, CG)[0]["community_goal"])

    def test_outside_active_window_not_tagged(self):
        trips = [{"sell_system": "Lhou Mans", "sell_station": "Ryman Enterprise",
                  "sold_at": "2026-06-01T00:00:00Z"}]  # after expiry
        self.assertIsNone(trading_scoring.tag_community_goals(trips, CG)[0]["community_goal"])

    def test_before_joining_not_tagged(self):
        trips = [{"sell_system": "Lhou Mans", "sell_station": "Ryman Enterprise",
                  "sold_at": "2026-04-01T00:00:00Z"}]  # before joined_at
        self.assertIsNone(trading_scoring.tag_community_goals(trips, CG)[0]["community_goal"])

    def test_no_community_goals_at_all(self):
        trips = [{"sell_system": "Lhou Mans", "sell_station": "Ryman Enterprise", "sold_at": "t"}]
        self.assertIsNone(trading_scoring.tag_community_goals(trips, {})[0]["community_goal"])

    def test_summary_tags_and_rolls_up_when_community_goals_given(self):
        log = [buy("Void Opals", 10, 100, system="Sol", station="A",
                    ts="2026-05-01T00:00:00Z"),
               sell("Void Opals", 10, 200, system="Lhou Mans", station="Ryman Enterprise",
                    ts="2026-05-05T00:00:00Z")]
        out = trading_scoring.summary(log, CG)
        self.assertEqual(out["round_trips"][0]["community_goal"]["cgid"], 1)
        self.assertEqual(out["community_goal_totals"][1]["quantity"], 10)
        self.assertEqual(out["community_goal_totals"][1]["profit"], 1000)


class TestOreLedger(unittest.TestCase):

    def _row(self, out, commodity):
        for r in out["rows"]:
            if r["commodity"] == commodity:
                return r
        self.fail(f"no {commodity} row in {[r['commodity'] for r in out['rows']]}")

    def test_buys_and_sells_of_one_ore_combine_into_a_single_row(self):
        log = [buy("tritium", 100, 2000), sell("tritium", 40, 50000)]
        r = self._row(trading_scoring.ore_ledger(log), "Tritium")
        self.assertEqual(r["bought_units"], 100)
        self.assertEqual(r["bought_cost"], 200_000)
        self.assertEqual(r["sold_units"], 40)
        self.assertEqual(r["sold_revenue"], 2_000_000)
        self.assertEqual(r["net_cr"], 1_800_000)
        self.assertEqual(r["buy_trades"], 1)
        self.assertEqual(r["sell_trades"], 1)

    def test_journal_symbol_and_localised_name_land_on_one_row(self):
        """The whole reason the catalog exists — 'lowtemperaturediamond' and
        'Low Temp. Diamonds' are the same commodity and must not split."""
        log = [buy("lowtemperaturediamond", 10, 100), sell("Low Temp. Diamonds", 10, 900)]
        out = trading_scoring.ore_ledger(log)
        self.assertEqual(len(out["rows"]), 1)
        r = out["rows"][0]
        self.assertEqual(r["commodity"], "Low Temp. Diamonds")
        self.assertEqual(r["bought_units"], 10)
        self.assertEqual(r["sold_units"], 10)

    def test_non_ore_commodities_excluded_by_default(self):
        log = [buy("Power Generators", 100, 100), sell("Power Generators", 100, 200)]
        out = trading_scoring.ore_ledger(log)
        self.assertEqual(out["rows"], [])
        self.assertEqual(out["totals"]["bought_units"], 0)

    def test_include_all_returns_non_ores_tagged_as_such(self):
        log = [buy("Power Generators", 100, 100), buy("gold", 10, 5000)]
        out = trading_scoring.ore_ledger(log, include_all=True)
        by_name = {r["commodity"]: r for r in out["rows"]}
        self.assertFalse(by_name["Power Generators"]["high_value"])
        self.assertEqual(by_name["Power Generators"]["category"], "Other")
        self.assertTrue(by_name["Gold"]["high_value"])

    def test_mined_ore_sold_with_no_purchase_is_reported_as_unbought(self):
        """Platinum you mined has no MarketBuy — round_trips drops it entirely,
        which is exactly what this ledger exists to avoid."""
        log = [sell("platinum", 34, 200_000)]
        self.assertEqual(trading_scoring.round_trips(log), [])
        r = self._row(trading_scoring.ore_ledger(log), "Platinum")
        self.assertEqual(r["bought_units"], 0)
        self.assertIsNone(r["avg_buy_price"])
        self.assertEqual(r["unbought_units"], 34)
        self.assertEqual(r["unsold_units"], 0)
        self.assertEqual(r["net_cr"], 6_800_000)

    def test_fuel_bought_and_never_sold_is_reported_as_unsold(self):
        log = [buy("tritium", 1236, 2565)]
        r = self._row(trading_scoring.ore_ledger(log), "Tritium")
        self.assertEqual(r["unsold_units"], 1236)
        self.assertEqual(r["unbought_units"], 0)
        self.assertIsNone(r["avg_sell_price"])
        self.assertEqual(r["net_cr"], -3_170_340)

    def test_avg_price_is_weighted_by_tonnage_not_a_mean_of_prices(self):
        log = [buy("gold", 100, 1000), buy("gold", 1, 50_000)]
        r = self._row(trading_scoring.ore_ledger(log), "Gold")
        self.assertEqual(r["bought_cost"], 150_000)
        self.assertAlmostEqual(r["avg_buy_price"], 150_000 / 101)

    def test_journal_total_is_trusted_over_count_times_unit_price(self):
        """TotalCost is what the game actually charged; a discount or rounding
        in-game must not be recomputed away."""
        log = [buy("gold", 10, 100, total=950)]
        r = self._row(trading_scoring.ore_ledger(log), "Gold")
        self.assertEqual(r["bought_cost"], 950)

    def test_missing_total_falls_back_to_count_times_unit_price(self):
        log = [{"kind": "buy", "commodity": "gold", "count": 10, "unit_price": 100}]
        r = self._row(trading_scoring.ore_ledger(log), "Gold")
        self.assertEqual(r["bought_cost"], 1000)

    def test_venues_rolled_up_per_system_and_station(self):
        log = [
            buy("tritium", 1236, 2565, system="Athaiwyg GY-Z d13-8", station="G7G-H8H"),
            buy("tritium", 1236, 2565, system="Athaiwyg GY-Z d13-8", station="G7G-H8H"),
            buy("tritium", 1280, 53416, system="LHS 2429", station="Acaba Dock"),
        ]
        r = self._row(trading_scoring.ore_ledger(log), "Tritium")
        self.assertEqual(len(r["buy_venues"]), 2)
        top = r["buy_venues"][0]  # sorted by units, biggest first
        self.assertEqual(top["station"], "G7G-H8H")
        self.assertEqual(top["units"], 2472)
        self.assertEqual(top["trades"], 2)
        self.assertEqual(r["sell_venues"], [])

    def test_best_price_is_cheapest_when_buying_and_dearest_when_selling(self):
        log = [
            buy("gold", 10, 500, station="A"), buy("gold", 10, 300, station="A"),
            sell("gold", 10, 900, station="B"), sell("gold", 10, 1100, station="B"),
        ]
        r = self._row(trading_scoring.ore_ledger(log), "Gold")
        self.assertEqual(r["buy_venues"][0]["best_price"], 300)
        self.assertEqual(r["buy_venues"][0]["worst_price"], 500)
        self.assertEqual(r["sell_venues"][0]["best_price"], 1100)
        self.assertEqual(r["sell_venues"][0]["worst_price"], 900)

    def test_first_and_last_traded_span_buys_and_sells(self):
        log = [
            sell("gold", 1, 100, ts="2026-05-01T00:00:00Z"),
            buy("gold", 1, 100, ts="2026-01-01T00:00:00Z"),
            buy("gold", 1, 100, ts="2026-09-01T00:00:00Z"),
        ]
        r = self._row(trading_scoring.ore_ledger(log), "Gold")
        self.assertEqual(r["first_traded"], "2026-01-01T00:00:00Z")
        self.assertEqual(r["last_traded"], "2026-09-01T00:00:00Z")

    def test_rows_sorted_by_turnover_descending(self):
        log = [buy("silver", 1, 100), buy("platinum", 100, 10_000)]
        out = trading_scoring.ore_ledger(log)
        self.assertEqual([r["commodity"] for r in out["rows"]], ["Platinum", "Silver"])

    def test_totals_sum_the_rows(self):
        log = [buy("tritium", 100, 2000), sell("platinum", 10, 200_000)]
        t = trading_scoring.ore_ledger(log)["totals"]
        self.assertEqual(t["commodities"], 2)
        self.assertEqual(t["bought_units"], 100)
        self.assertEqual(t["bought_cost"], 200_000)
        self.assertEqual(t["sold_units"], 10)
        self.assertEqual(t["sold_revenue"], 2_000_000)
        self.assertEqual(t["net_cr"], 1_800_000)

    def test_records_with_no_commodity_or_unknown_kind_are_skipped(self):
        log = [{"kind": "buy", "commodity": None, "count": 5, "unit_price": 100},
               {"kind": "transfer", "commodity": "gold", "count": 5, "unit_price": 100}]
        out = trading_scoring.ore_ledger(log)
        self.assertEqual(out["totals"]["bought_units"], 0)

    def test_empty_log(self):
        out = trading_scoring.ore_ledger([])
        self.assertEqual(out["rows"], [])
        self.assertEqual(out["totals"]["net_cr"], 0)
        self.assertEqual(out["totals"]["commodities"], 0)

    def test_category_order_shipped_for_the_frontend_grouping(self):
        out = trading_scoring.ore_ledger([])
        self.assertEqual(out["category_order"][0], "Fuel")
        self.assertIn("Precious metals", out["category_order"])


if __name__ == "__main__":
    unittest.main()
