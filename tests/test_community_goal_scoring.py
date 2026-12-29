"""community_goal_scoring.py — pure system+station+time-window matching,
independent of parsing. Same contract as trading_scoring.tag_community_goals,
generalized for organic (exobiology) sales."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import community_goal_scoring

CG = {
    1: {"cgid": 1, "name": "Lhou Mans Evacuation", "system": "Lhou Mans", "market": "Ryman Enterprise",
        "joined_at": "2026-05-02T06:18:28Z", "expiry": "2026-05-14T08:00:00Z"},
}


class TestMatch(unittest.TestCase):

    def test_matching_system_station_and_window(self):
        m = community_goal_scoring.match("Lhou Mans", "Ryman Enterprise", "2026-05-05T00:00:00Z", CG)
        self.assertEqual(m, {"cgid": 1, "name": "Lhou Mans Evacuation"})

    def test_wrong_station(self):
        self.assertIsNone(community_goal_scoring.match("Lhou Mans", "Somewhere Else", "2026-05-05T00:00:00Z", CG))

    def test_outside_window(self):
        self.assertIsNone(community_goal_scoring.match("Lhou Mans", "Ryman Enterprise", "2026-06-01T00:00:00Z", CG))

    def test_no_system_or_station_given(self):
        self.assertIsNone(community_goal_scoring.match(None, None, "t", CG))

    def test_no_community_goals(self):
        self.assertIsNone(community_goal_scoring.match("Lhou Mans", "Ryman Enterprise", "t", {}))

    def test_cg_missing_system_or_market_is_unmatchable(self):
        broken = {1: {"cgid": 1, "name": "X", "system": None, "market": "Ryman Enterprise",
                      "joined_at": "t1", "expiry": "t9"}}
        self.assertIsNone(community_goal_scoring.match("Lhou Mans", "Ryman Enterprise", "t2", broken))


class TestOrganicSaleTotals(unittest.TestCase):

    def test_matching_sales_rolled_up(self):
        sales = [
            {"kind": "organic", "system": "Lhou Mans", "station": "Ryman Enterprise",
             "timestamp": "2026-05-05T00:00:00Z", "earnings": 1000000},
            {"kind": "organic", "system": "Lhou Mans", "station": "Ryman Enterprise",
             "timestamp": "2026-05-06T00:00:00Z", "earnings": 500000},
        ]
        out = community_goal_scoring.organic_sale_totals(sales, CG)
        self.assertEqual(out[1], {"name": "Lhou Mans Evacuation", "sale_count": 2, "total_earnings": 1500000})

    def test_non_organic_sales_ignored(self):
        sales = [{"kind": "exploration", "system": "Lhou Mans", "station": "Ryman Enterprise",
                  "timestamp": "2026-05-05T00:00:00Z", "earnings": 1000000}]
        self.assertEqual(community_goal_scoring.organic_sale_totals(sales, CG), {})

    def test_non_matching_sale_excluded(self):
        sales = [{"kind": "organic", "system": "Sol", "station": "Some Station",
                  "timestamp": "2026-05-05T00:00:00Z", "earnings": 1000000}]
        self.assertEqual(community_goal_scoring.organic_sale_totals(sales, CG), {})

    def test_empty_inputs(self):
        self.assertEqual(community_goal_scoring.organic_sale_totals([], {}), {})


def delivery(count, price, ts="2026-05-05T00:00:00Z", commodity="Curated Commodity Package",
             system="Lhou Mans", station="Ryman Enterprise"):
    return {"kind": "sell", "commodity": commodity, "count": count, "unit_price": price,
            "total": count * price, "system": system, "station": station, "timestamp": ts}


def purchase(count, price, ts="2026-05-03T00:00:00Z", commodity="Curated Commodity Package",
             system="Colonia", station="Jaques Station"):
    return {"kind": "buy", "commodity": commodity, "count": count, "unit_price": price,
            "total": count * price, "system": system, "station": station, "timestamp": ts}


class TestTradeTotals(unittest.TestCase):

    def test_deliveries_rolled_up_gross(self):
        log = [purchase(1280, 347), delivery(1280, 15750), delivery(1280, 15750, ts="2026-05-06T00:00:00Z")]
        out = community_goal_scoring.trade_totals(log, CG)
        self.assertEqual(out[1]["name"], "Lhou Mans Evacuation")
        self.assertEqual(out[1]["delivery_count"], 2)
        self.assertEqual(out[1]["units"], 2560)
        self.assertEqual(out[1]["revenue"], 2 * 1280 * 15750)
        self.assertEqual(out[1]["commodities"], ["Curated Commodity Package"])

    def test_purchases_are_not_contributions(self):
        """The buy that stocked your hold happened somewhere else. Only a sale
        at the CG's own market is a delivery."""
        log = [purchase(1280, 347, system="Lhou Mans", station="Ryman Enterprise")]
        self.assertEqual(community_goal_scoring.trade_totals(log, CG), {})

    def test_profit_matched_from_fifo_when_the_purchase_is_in_the_log(self):
        log = [purchase(1280, 347), delivery(1280, 15750)]
        out = community_goal_scoring.trade_totals(log, CG)
        self.assertEqual(out[1]["profit"], 1280 * (15750 - 347))
        self.assertEqual(out[1]["profit_units"], 1280)
        self.assertTrue(out[1]["profit_complete"])

    def test_mined_cargo_keeps_its_tonnage_but_reports_no_profit(self):
        """The reason this counts gross: a CG fed with mined cargo has no
        purchase to FIFO against, and a round-trip view would show nothing."""
        log = [delivery(340, 200_000, commodity="Platinum")]
        out = community_goal_scoring.trade_totals(log, CG)
        self.assertEqual(out[1]["units"], 340)
        self.assertEqual(out[1]["revenue"], 68_000_000)
        self.assertEqual(out[1]["profit"], 0)
        self.assertEqual(out[1]["profit_units"], 0)
        self.assertFalse(out[1]["profit_complete"])

    def test_partial_profit_coverage_is_flagged_not_hidden(self):
        log = [purchase(500, 347), delivery(1280, 15750)]
        out = community_goal_scoring.trade_totals(log, CG)
        self.assertEqual(out[1]["units"], 1280)
        self.assertEqual(out[1]["profit_units"], 500)
        self.assertFalse(out[1]["profit_complete"])

    def test_deliveries_outside_the_window_excluded(self):
        log = [delivery(1280, 15750, ts="2026-06-01T00:00:00Z")]
        self.assertEqual(community_goal_scoring.trade_totals(log, CG), {})

    def test_deliveries_at_another_station_in_the_same_system_excluded(self):
        log = [delivery(1280, 15750, station="Some Other Port")]
        self.assertEqual(community_goal_scoring.trade_totals(log, CG), {})

    def test_multiple_commodities_listed_once_each_and_sorted(self):
        log = [delivery(10, 100, commodity="Painite"), delivery(10, 100, commodity="Gold"),
               delivery(10, 100, commodity="Painite")]
        out = community_goal_scoring.trade_totals(log, CG)
        self.assertEqual(out[1]["commodities"], ["Gold", "Painite"])

    def test_first_and_last_delivery_span_the_run(self):
        log = [delivery(10, 100, ts="2026-05-09T00:00:00Z"),
               delivery(10, 100, ts="2026-05-03T00:00:00Z")]
        out = community_goal_scoring.trade_totals(log, CG)
        self.assertEqual(out[1]["first_delivery"], "2026-05-03T00:00:00Z")
        self.assertEqual(out[1]["last_delivery"], "2026-05-09T00:00:00Z")

    def test_two_goals_kept_separate(self):
        cgs = {
            1: CG[1],
            2: {"cgid": 2, "name": "Carcosa Calls", "system": "Carcosa", "market": "Robardin Rock",
                "joined_at": "2026-05-01T00:00:00Z", "expiry": "2026-05-14T08:00:00Z"},
        }
        log = [delivery(100, 100), delivery(200, 100, system="Carcosa", station="Robardin Rock")]
        out = community_goal_scoring.trade_totals(log, cgs)
        self.assertEqual(out[1]["units"], 100)
        self.assertEqual(out[2]["units"], 200)
        self.assertEqual(out[2]["name"], "Carcosa Calls")

    def test_empty_inputs(self):
        self.assertEqual(community_goal_scoring.trade_totals([], {}), {})
        self.assertEqual(community_goal_scoring.trade_totals([], CG), {})


if __name__ == "__main__":
    unittest.main()


REDONESSES = {
    860: {"cgid": 860, "name": "Defeat Criminal Pilots in Redonesses", "system": "Redonesses",
          "market": "Sword of Iustitia", "joined_at": "2026-10-01T17:50:03Z",
          "expiry": "2026-10-08T10:00:00Z"},
}


def voucher(vtype, amount, ts="2026-10-02T00:43:14Z", system="Redonesses", station="Sword of Iustitia"):
    return {"timestamp": ts, "type": vtype, "amount": amount, "system": system, "station": station}


class TestVoucherTotals(unittest.TestCase):

    def test_split_by_type(self):
        out = community_goal_scoring.voucher_totals([
            voucher("combatbond", 2454231), voucher("combatbond", 4089663),
            voucher("bounty", 3339874),
        ], REDONESSES)
        self.assertEqual(out[860]["by_type"], {
            "combatbond": {"count": 2, "amount": 6543894},
            "bounty": {"count": 1, "amount": 3339874},
        })

    def test_non_combat_vouchers_ignored(self):
        self.assertEqual(community_goal_scoring.voucher_totals([voucher("codex", 2500)], REDONESSES), {})

    def test_other_station_or_outside_window_excluded(self):
        self.assertEqual(community_goal_scoring.voucher_totals([
            voucher("bounty", 65050, station="Ellern Orbital"),
            voucher("combatbond", 100, ts="2026-09-30T00:00:00Z"),
        ], REDONESSES), {})


def accepted(mid, reward, pax=None, name="Mission_PassengerBulk_Evacuation_name",
             system="Lhou Mans", station="Ryman Enterprise"):
    return {"kind": "accepted", "mission_id": mid, "reward": reward, "passenger_count": pax,
            "category": "passenger" if "Passenger" in name else "donation",
            "system": system, "station": station, "timestamp": "2026-05-02T06:55:50Z"}


def completed(mid, reward, ts="2026-05-02T07:01:31Z"):
    return {"kind": "completed", "mission_id": mid, "reward": reward,
            "system": "Cephei Sector DQ-Y b2", "timestamp": ts}


class TestMissionTotals(unittest.TestCase):

    def test_credited_is_larger_of_offered_and_paid(self):
        # Real Lhou Mans steps: a late cut (offered 2,111,932, paid 667,728)
        # still credited the offer; a bonus (offered 17,372,216, paid
        # 17,612,216) credited the payout.
        out = community_goal_scoring.mission_totals([
            accepted(1, 2111932, 126), completed(1, 667728),
            accepted(2, 17372216, 117), completed(2, 17612216),
        ], CG)
        e = out[1]
        self.assertEqual(e["credited"], 2111932 + 17612216)
        self.assertEqual(e["paid"], 667728 + 17612216)
        self.assertEqual(e["passengers"], 243)
        self.assertEqual(e["mission_count"], 2)
        self.assertEqual(e["categories"], ["passenger"])

    def test_accepted_elsewhere_excluded(self):
        out = community_goal_scoring.mission_totals([
            accepted(1, 5000, station="Somewhere Else"), completed(1, 5000)], CG)
        self.assertEqual(out, {})

    def test_uncompleted_mission_excluded(self):
        self.assertEqual(community_goal_scoring.mission_totals([accepted(1, 5000, 10)], CG), {})

    def test_zero_credit_donation_missions_skipped(self):
        out = community_goal_scoring.mission_totals([
            accepted(1, 0, name="Mission_AltruismCredits_name"), completed(1, 0)], CG)
        self.assertEqual(out, {})
