"""Carrier finances — and the hard limit on what a balance can tell you.

The journal reports a *balance*, never a cashflow. Upkeep is charged weekly with
no event of any kind, and market income is invisible for the same reason the
tritium reserve is: when another commander trades at your carrier, your journal
records nothing. Over one real four-month history, exactly **one** money event
was individually attributable.

So these tests pin the honesty properties rather than a ledger:

* a window's ``net`` and ``unexplained`` are facts and must be exact;
* upkeep is a weekly *lump*, so its cost over a window is a **range**, never a
  prorated figure — one real 0.39-week window absorbed 51.8M, which no
  per-week proration can produce;
* an inferred rate is offered, never applied on its own.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import carrier_finance

MINE = 3706922240
THEIRS = 3999999999


def records(*events) -> list[dict]:
    out: list[dict] = []
    for ev in events:
        carrier_finance.append(out, ev)
    return out


def stats(ts, balance, carrier_id=MINE, reserve=0, available=None, crew=None):
    return {"timestamp": ts, "event": "CarrierStats", "CarrierID": carrier_id,
            "CarrierType": "FleetCarrier",
            "Finance": {"CarrierBalance": balance, "ReserveBalance": reserve,
                        "AvailableBalance": available if available is not None else balance,
                        "ReservePercent": 0, "TaxRate_refuel": 5},
            "Crew": crew or [{"CrewRole": "Refuel", "Activated": True}]}


def transfer(ts, deposit=0, withdraw=0, balance=0, carrier_id=MINE):
    ev = {"timestamp": ts, "event": "CarrierBankTransfer", "CarrierID": carrier_id,
          "CarrierType": "FleetCarrier", "CarrierBalance": balance}
    if deposit:
        ev["Deposit"] = deposit
    if withdraw:
        ev["Withdraw"] = withdraw
    return ev


class TestWindows(unittest.TestCase):
    def test_net_change_between_snapshots_is_exact(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 972_050_000),
        ), MINE)
        w = f["windows"][0]
        self.assertEqual(w["net"], -27_950_000)
        self.assertEqual(w["unexplained"], -27_950_000)

    def test_a_logged_transfer_is_labelled_and_removed_from_unexplained(self):
        """The one thing the journal does state exactly must not be left sitting
        in the residual as though it were a mystery."""
        f = carrier_finance.build(records(
            stats("2026-06-19T09:00:00Z", 2_979_455_447),
            transfer("2026-06-19T09:54:15Z", deposit=2_020_550_000, balance=5_000_005_447),
            stats("2026-06-19T10:00:00Z", 5_000_005_447),
        ), MINE)
        w = f["windows"][0]
        self.assertEqual(w["net"], 2_020_550_000)
        self.assertEqual(w["attributed"], 2_020_550_000)
        self.assertEqual(w["unexplained"], 0)
        self.assertEqual(w["entries"][0]["label"], "Your deposit/withdrawal")
        self.assertEqual(f["totals"]["deposited"], 2_020_550_000)

    def test_withdrawals_are_negative(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            transfer("2026-07-01T01:00:00Z", withdraw=500_000_000, balance=500_000_000),
            stats("2026-07-01T02:00:00Z", 500_000_000),
        ), MINE)
        self.assertEqual(f["windows"][0]["attributed"], -500_000_000)
        self.assertEqual(f["totals"]["withdrawn"], 500_000_000)

    def test_repeated_snapshots_of_one_balance_do_not_make_empty_windows(self):
        """CarrierStats fires several times per panel visit."""
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-01T00:00:05Z", 1_000_000_000),
            stats("2026-07-01T00:00:09Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 900_000_000),
        ), MINE)
        self.assertEqual(len(f["windows"]), 1)

    def test_another_carrier_is_excluded(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-02T00:00:00Z", 5, carrier_id=THEIRS),
            stats("2026-07-08T00:00:00Z", 900_000_000),
        ), MINE)
        self.assertEqual(len(f["windows"]), 1)
        self.assertEqual(f["balance"], 900_000_000)


class TestUpkeepIsARangeNotAFigure(unittest.TestCase):
    def test_no_rate_means_no_upkeep_claim_at_all(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 972_050_000),
        ), MINE)
        self.assertFalse(f["upkeep_known"])
        self.assertIsNone(f["windows"][0]["expected_upkeep"])
        self.assertIsNone(f["windows"][0]["residual"])
        self.assertIsNone(f["weeks_of_runway"])

    def test_cost_is_a_range_because_the_charge_phase_is_unknown(self):
        """A 1.5-week window holds either 1 or 2 weekly charges depending on when
        in the week the bill lands. Prorating to 1.5 charges would invent
        precision the journal cannot support."""
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-11T12:00:00Z", 900_000_000),
        ), MINE, {"weekly": 27_950_000})
        w = f["windows"][0]
        self.assertEqual(w["upkeep_charges"], [1, 2])
        self.assertEqual(w["expected_upkeep"], [-55_900_000, -27_950_000])

    def test_a_short_window_can_still_hold_a_full_charge(self):
        """The real 0.39-week window that absorbed 51.8M — proration would have
        expected 0.39 x rate and called the rest a mystery."""
        f = carrier_finance.build(records(
            stats("2026-07-14T00:00:00Z", 1_000_000_000),
            stats("2026-07-16T18:00:00Z", 948_221_531),
        ), MINE, {"weekly": 27_950_000})
        w = f["windows"][0]
        self.assertEqual(w["upkeep_charges"], [0, 1])
        self.assertEqual(w["expected_upkeep"][0], -27_950_000)

    def test_money_missing_beyond_the_most_upkeep_possible_is_flagged(self):
        """Frontier's Operations update shipped a spell of double charging; this
        is its signature, and it must not hide inside a wide residual band."""
        f = carrier_finance.build(records(
            stats("2026-07-14T00:00:00Z", 1_000_000_000),
            stats("2026-07-16T18:00:00Z", 948_221_531),   # ~51.8M gone in 0.39 wk
        ), MINE, {"weekly": 27_950_000})
        self.assertTrue(f["windows"][0]["beyond_upkeep"])

    def test_an_ordinary_week_is_not_flagged(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 972_050_000),
        ), MINE, {"weekly": 27_950_000})
        self.assertFalse(f["windows"][0]["beyond_upkeep"])

    def test_runway_is_reported_once_a_rate_is_known(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 279_500_000),
            stats("2026-07-08T00:00:00Z", 279_500_000),
        ), MINE, {"weekly": 27_950_000})
        self.assertEqual(f["weeks_of_runway"], 10.0)


class TestJumpsAreContext(unittest.TestCase):
    def test_hops_inside_a_window_are_counted(self):
        """Jumping bills on top of the flat upkeep and isn't logged, so the count
        is what separates an expensive window from a suspicious one."""
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 900_000_000),
        ), MINE, None, ["2026-06-30T00:00:00Z", "2026-07-02T00:00:00Z",
                        "2026-07-03T00:00:00Z", "2026-07-09T00:00:00Z"])
        self.assertEqual(f["windows"][0]["hops"], 2)

    def test_hops_are_none_when_no_log_is_supplied(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 900_000_000),
        ), MINE)
        self.assertIsNone(f["windows"][0]["hops"])


class TestActivityAtYourCarrier(unittest.TestCase):
    """Answers the question a balance can't: a commander sold 4.1 *billion* of
    data at their own carrier and the carrier's balance never moved. Universal
    Cartographics and Vista Genomics pay the commander and levy no tariff — the
    Finance block prices tariffs for shipyard/rearm/refuel/repair/pioneer
    supplies only — so data sales must land under "earned", not carrier income."""

    def docked(self, ts, market):
        return {"timestamp": ts, "event": "Docked", "MarketID": market}

    def undocked(self, ts):
        return {"timestamp": ts, "event": "Undocked"}

    def test_data_sales_aboard_are_attributed_by_docking_state(self):
        """MultiSellExplorationData carries no MarketID at all, so only the
        docking state can place it."""
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            self.docked("2026-07-01T01:00:00Z", MINE),
            {"timestamp": "2026-07-01T02:00:00Z", "event": "MultiSellExplorationData",
             "TotalEarnings": 7_397_812},
            self.undocked("2026-07-01T03:00:00Z"),
            stats("2026-07-08T00:00:00Z", 1_000_000_000),
        ), MINE)
        earned = f["activity"]["earned"]
        self.assertEqual([r["label"] for r in earned], ["Exploration data"])
        self.assertEqual(earned[0]["value"], 7_397_812)

    def test_a_sale_docked_elsewhere_is_not_counted(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            self.docked("2026-07-01T01:00:00Z", THEIRS),
            {"timestamp": "2026-07-01T02:00:00Z", "event": "MultiSellExplorationData",
             "TotalEarnings": 7_397_812},
            stats("2026-07-08T00:00:00Z", 1_000_000_000),
        ), MINE)
        self.assertEqual(f["activity"]["earned"], [])

    def test_undocking_clears_the_location(self):
        """A sale after undocking didn't happen aboard, even though the last
        Docked was your carrier."""
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            self.docked("2026-07-01T01:00:00Z", MINE),
            self.undocked("2026-07-01T02:00:00Z"),
            {"timestamp": "2026-07-01T03:00:00Z", "event": "MultiSellExplorationData",
             "TotalEarnings": 7_397_812},
            stats("2026-07-08T00:00:00Z", 1_000_000_000),
        ), MINE)
        self.assertEqual(f["activity"]["earned"], [])

    def test_biology_value_sums_value_plus_bonus(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            {"timestamp": "2026-07-01T02:00:00Z", "event": "SellOrganicData",
             "MarketID": MINE, "BioData": [{"Value": 1_000_000, "Bonus": 50_000},
                                           {"Value": 2_000_000, "Bonus": 0}]},
            stats("2026-07-08T00:00:00Z", 1_000_000_000),
        ), MINE)
        self.assertEqual(f["activity"]["earned"][0]["value"], 3_050_000)

    def test_services_are_spend_not_earnings(self):
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            self.docked("2026-07-01T01:00:00Z", MINE),
            {"timestamp": "2026-07-01T02:00:00Z", "event": "RepairAll", "Cost": 11_969},
            stats("2026-07-08T00:00:00Z", 1_000_000_000),
        ), MINE)
        self.assertEqual(f["activity"]["spent_total"], 11_969)
        self.assertEqual(f["activity"]["earned_total"], 0)

    def test_held_in_services_is_balance_minus_available(self):
        """The game splits this across Commodity Trading / Concourse Bar / Secure
        Warehouse; the journal only gives the total, and that much is exact."""
        f = carrier_finance.build(records(
            stats("2026-07-31T00:00:00Z", 4_873_952_855, available=4_870_391_955),
        ), MINE)
        self.assertEqual(f["held_in_services"], 3_560_900)


class TestHullMaintenance(unittest.TestCase):
    def test_jumps_are_priced_at_the_rate_the_game_states(self):
        """The finance panel states it outright: 2,200,000 over 22 jumps."""
        f = carrier_finance.build(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 900_000_000),
        ), MINE, {"weekly": 30_081_621},
            ["2026-07-02T00:00:00Z", "2026-07-03T00:00:00Z", "2026-07-04T00:00:00Z"])
        w = f["windows"][0]
        self.assertEqual(w["hops"], 3)
        self.assertEqual(w["hull_maintenance"], -300_000)

    def test_hull_cost_widens_the_upkeep_band_rather_than_the_residual(self):
        base = records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            stats("2026-07-08T00:00:00Z", 900_000_000),
        )
        without = carrier_finance.build(base, MINE, {"weekly": 30_081_621}, [])
        with_jumps = carrier_finance.build(
            base, MINE, {"weekly": 30_081_621},
            ["2026-07-02T00:00:00Z"] * 10)
        self.assertLess(with_jumps["windows"][0]["expected_upkeep"][0],
                        without["windows"][0]["expected_upkeep"][0])


class TestInference(unittest.TestCase):
    def test_a_quiet_run_of_weeks_reveals_the_rate(self):
        """The real case: 4.61 quiet weeks came to -111,800,076, which is
        4 x 27,950,019 — the inference landed within 19 credits of the figure the
        game's own panel shows."""
        s = carrier_finance.suggest_upkeep(records(
            stats("2026-03-07T00:00:00Z", 3_403_415_119),
            stats("2026-04-09T00:00:00Z", 3_291_615_043),
        ), MINE)
        self.assertIsNotNone(s)
        self.assertAlmostEqual(s["weekly"], 27_950_019, delta=200_000)

    def test_inference_needs_a_quiet_window(self):
        """A window containing a logged transfer says nothing about upkeep."""
        s = carrier_finance.suggest_upkeep(records(
            stats("2026-07-01T00:00:00Z", 1_000_000_000),
            transfer("2026-07-02T00:00:00Z", withdraw=100_000_000, balance=900_000_000),
            stats("2026-07-11T00:00:00Z", 900_000_000),
        ), MINE)
        self.assertIsNone(s)

    def test_no_history_infers_nothing(self):
        self.assertIsNone(carrier_finance.suggest_upkeep([], MINE))

    def test_inference_is_never_applied_on_its_own(self):
        """It's evidence, not a statement — build() must still report the rate as
        unknown until the commander sets one."""
        recs = records(
            stats("2026-03-07T00:00:00Z", 3_403_415_119),
            stats("2026-04-09T00:00:00Z", 3_291_615_043),
        )
        self.assertIsNotNone(carrier_finance.suggest_upkeep(recs, MINE))
        self.assertFalse(carrier_finance.build(recs, MINE)["upkeep_known"])


class TestCollect(unittest.TestCase):
    def test_irrelevant_events_ignored(self):
        self.assertIsNone(carrier_finance.collect({"event": "Music", "timestamp": "t"}))

    def test_jumping_away_clears_the_docking_state(self):
        """FSDJump is relevant here purely as an undock: without it, a sale made
        after flying off would still be credited to the carrier you last sat in."""
        self.assertEqual(carrier_finance.collect(
            {"event": "FSDJump", "timestamp": "t"})["kind"], "undock")

    def test_stats_without_a_balance_is_ignored(self):
        self.assertIsNone(carrier_finance.collect(
            {"event": "CarrierStats", "timestamp": "t", "Finance": {}}))

    def test_activated_services_are_captured(self):
        rec = carrier_finance.collect(stats("t", 1, crew=[
            {"CrewRole": "Refuel", "Activated": True},
            {"CrewRole": "BlackMarket", "Activated": False},
        ]))
        self.assertEqual(rec["services"], ["Refuel"])


if __name__ == "__main__":
    unittest.main()
