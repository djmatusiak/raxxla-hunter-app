"""The carrier hop log — proving movement you weren't present for.

The whole point of this module is that ``CarrierJump`` is not enough: it only
fires when you're docked aboard, so a log built from it alone silently loses
every hop you sat out (62 of 224 for one real commander). ``CarrierLocation``
fills the gap but is emitted for *every* carrier you can see, so these tests pin
both halves — the off-board hops must appear, and the squadron's carrier must
not.

The other costly mistake is counting intent as movement: a ``CarrierJumpRequest``
can be cancelled or simply lapse, so it must never create a hop on its own.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import carrier_log

MINE = 3706922240
THEIRS = 3999999999


def records(*events) -> list[dict]:
    out: list[dict] = []
    for ev in events:
        carrier_log.append(out, ev)
    return out


def location(ts, system, address=None, carrier_id=MINE, carrier_type="FleetCarrier"):
    return {"timestamp": ts, "event": "CarrierLocation", "CarrierID": carrier_id,
            "CarrierType": carrier_type, "StarSystem": system,
            "SystemAddress": address}


def jump(ts, system, pos, address=None, carrier_id=MINE):
    return {"timestamp": ts, "event": "CarrierJump", "CarrierID": carrier_id,
            "CarrierType": "FleetCarrier", "StarSystem": system,
            "SystemAddress": address, "StarPos": pos, "Docked": True}


def request(ts, system, departure, carrier_id=MINE):
    return {"timestamp": ts, "event": "CarrierJumpRequest", "CarrierID": carrier_id,
            "CarrierType": "FleetCarrier", "SystemName": system,
            "DepartureTime": departure}


def cancel(ts, carrier_id=MINE):
    return {"timestamp": ts, "event": "CarrierJumpCancelled", "CarrierID": carrier_id,
            "CarrierType": "FleetCarrier"}


class TestHops(unittest.TestCase):
    def test_off_board_movement_is_still_a_hop(self):
        """The reason this module exists: CarrierLocation alone must produce a
        hop, because no CarrierJump fires when you aren't aboard."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            location("2026-07-31T02:00:00Z", "Beta"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha", "Beta"])
        self.assertEqual(log["totals"]["hops"], 1)
        self.assertEqual(log["totals"]["off_board"], 1)
        self.assertEqual(log["totals"]["aboard"], 0)

    def test_repeated_reports_of_one_system_are_one_hop(self):
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            location("2026-07-31T01:10:00Z", "Alpha"),
            location("2026-07-31T01:20:00Z", "Alpha"),
            location("2026-07-31T02:00:00Z", "Beta"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha", "Beta"])

    def test_there_and_back_is_not_collapsed(self):
        """Only *adjacent* reports collapse — a genuine return trip has a
        different system in between and must survive as two hops."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            location("2026-07-31T02:00:00Z", "Beta"),
            location("2026-07-31T03:00:00Z", "Alpha"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha", "Beta", "Alpha"])

    def test_aboard_flag_and_exact_coordinates_come_from_carrier_jump(self):
        log = carrier_log.build(records(
            jump("2026-07-31T01:00:00Z", "Alpha", [0.0, 0.0, 0.0]),
            jump("2026-07-31T02:00:00Z", "Beta", [0.0, 0.0, 300.0]),
        ), MINE)
        self.assertTrue(all(h["aboard"] for h in log["hops"]))
        self.assertTrue(all(h["coords_exact"] for h in log["hops"]))
        self.assertAlmostEqual(log["hops"][1]["distance"], 300.0)

    def test_aboard_report_upgrades_a_bare_location_for_the_same_system(self):
        """A CarrierLocation and a CarrierJump can both describe one arrival. The
        jump carries exact coordinates, so it must win without adding a hop."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            jump("2026-07-31T01:00:30Z", "Alpha", [1.0, 2.0, 3.0]),
        ), MINE)
        self.assertEqual(len(log["hops"]), 1)
        self.assertTrue(log["hops"][0]["aboard"])
        self.assertEqual(log["hops"][0]["star_pos"], [1.0, 2.0, 3.0])

    def test_distance_is_none_not_zero_when_coordinates_are_unresolvable(self):
        """A bare location with no SystemAddress can't be placed. Reporting 0 ly
        would quietly understate the total."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            location("2026-07-31T02:00:00Z", "Beta"),
        ), MINE)
        self.assertIsNone(log["hops"][1]["distance"])
        self.assertEqual(log["totals"]["distance"], 0)
        self.assertEqual(log["totals"]["measured_hops"], 0)

    def test_first_entry_is_where_we_found_it_not_a_jump(self):
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
        ), MINE)
        self.assertEqual(len(log["hops"]), 1)
        self.assertEqual(log["totals"]["hops"], 0)


class TestOwnCarrierFilter(unittest.TestCase):
    def test_another_carrier_never_enters_the_log(self):
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            location("2026-07-31T01:30:00Z", "Elsewhere", carrier_id=THEIRS),
            location("2026-07-31T02:00:00Z", "Beta"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha", "Beta"])

    def test_squadron_carrier_excluded_even_when_owner_is_unknown(self):
        """CarrierStats may appear later in the journal than the first position
        report, so CarrierType has to stand on its own."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            location("2026-07-31T01:30:00Z", "Squadron Space",
                     carrier_id=THEIRS, carrier_type="SquadronCarrier"),
        ), None)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha"])

    def test_unknown_owner_still_yields_a_log(self):
        """A commander whose journals contain no CarrierStats must not get an
        empty page — unknown on both signals is treated as theirs."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha", carrier_id=None),
            location("2026-07-31T02:00:00Z", "Beta", carrier_id=None),
        ), None)
        self.assertEqual(log["totals"]["hops"], 1)


class TestRequestsAreNotMovement(unittest.TestCase):
    def test_a_request_alone_creates_no_hop(self):
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            request("2026-07-31T01:05:00Z", "Beta", "2026-07-31T01:20:00Z"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha"])

    def test_cancelled_request_is_counted_but_moves_nothing(self):
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            request("2026-07-31T01:05:00Z", "Beta", "2026-07-31T01:20:00Z"),
            cancel("2026-07-31T01:10:00Z"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Alpha"])
        self.assertEqual(log["cancelled_requests"], 1)

    def test_request_annotates_only_the_arrival_it_named(self):
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            request("2026-07-31T01:05:00Z", "Beta", "2026-07-31T01:20:00Z"),
            location("2026-07-31T01:25:00Z", "Beta"),
        ), MINE)
        self.assertEqual(log["hops"][1]["departure_at"], "2026-07-31T01:20:00Z")

    def test_request_for_somewhere_else_does_not_annotate(self):
        """Arriving somewhere other than the requested system says nothing about
        when this hop departed."""
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha"),
            request("2026-07-31T01:05:00Z", "Beta", "2026-07-31T01:20:00Z"),
            location("2026-07-31T01:25:00Z", "Gamma"),
        ), MINE)
        self.assertIsNone(log["hops"][1]["departure_at"])


class TestForeignCarriers(unittest.TestCase):
    """``CarrierJump`` fires when you're docked aboard *any* carrier, and it
    identifies the carrier by MarketID rather than CarrierID. Riding someone
    else's therefore writes jumps into your journal that aren't your carrier's
    movement — in one real log that put two 36,000 ly hops in and inflated the
    total by 72,000 ly."""

    def foreign_jump(self, ts, system, pos, market_id):
        return {"timestamp": ts, "event": "CarrierJump", "MarketID": market_id,
                "StationName": "Q6Q-R7R", "StarSystem": system, "StarPos": pos}

    def test_jump_aboard_another_carrier_is_not_your_movement(self):
        log = carrier_log.build(records(
            location("2026-04-13T19:40:00Z", "Home"),
            self.foreign_jump("2026-04-13T20:03:00Z", "Far Away", [0, 0, 36000], 3708671488),
            location("2026-04-13T23:02:00Z", "Home"),
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Home"])

    def test_unidentifiable_jump_is_rejected_once_the_owned_id_is_known(self):
        """A CarrierJump with no MarketID, StationName or CarrierID can't be
        attributed. With a positive test available, unattributable means not
        ours — treating it as ours is what produced the 36,000 ly hop."""
        log = carrier_log.build(records(
            location("2026-04-13T19:40:00Z", "Home"),
            {"timestamp": "2026-04-13T20:03:00Z", "event": "CarrierJump",
             "StarSystem": "Far Away", "StarPos": [0, 0, 36000]},
        ), MINE)
        self.assertEqual([h["system"] for h in log["hops"]], ["Home"])

    def test_unidentifiable_jump_still_counts_when_no_carrier_stats_exist(self):
        """The permissive fallback survives for commanders whose journals never
        name an owned carrier — otherwise they'd get an empty page."""
        log = carrier_log.build(records(
            {"timestamp": "2026-04-13T19:40:00Z", "event": "CarrierJump",
             "StarSystem": "Alpha", "StarPos": [0, 0, 0]},
            {"timestamp": "2026-04-13T20:03:00Z", "event": "CarrierJump",
             "StarSystem": "Beta", "StarPos": [0, 0, 300]},
        ), None)
        self.assertEqual(log["totals"]["hops"], 1)


class TestArrivalTiming(unittest.TestCase):
    """CarrierLocation fires when the game feels like it — often when you next
    open the carrier panel — so it can trail the real arrival by hours. The
    request's DepartureTime is when the carrier actually goes."""

    def test_arrival_is_dated_by_departure_not_by_the_report(self):
        log = carrier_log.build(records(
            location("2026-07-31T06:00:00Z", "Alpha"),
            request("2026-07-31T06:47:01Z", "Beta", "2026-07-31T07:03:10Z"),
            location("2026-07-31T17:40:22Z", "Beta"),   # heard about it 10h late
        ), MINE)
        beta = log["hops"][1]
        self.assertEqual(beta["arrived_at"], "2026-07-31T07:03:10Z")
        self.assertEqual(beta["reported_at"], "2026-07-31T17:40:22Z")
        self.assertTrue(beta["arrival_from_departure"])

    def test_cancelled_request_never_dates_an_arrival(self):
        """Arriving somewhere that was also the target of a cancelled plot must
        not borrow that plot's departure time."""
        log = carrier_log.build(records(
            location("2026-07-31T06:00:00Z", "Alpha"),
            request("2026-07-31T06:10:00Z", "Beta", "2026-07-31T06:30:00Z"),
            cancel("2026-07-31T06:15:00Z"),
            location("2026-07-31T09:00:00Z", "Beta"),
        ), MINE)
        beta = log["hops"][1]
        self.assertEqual(beta["arrived_at"], "2026-07-31T09:00:00Z")
        self.assertFalse(beta["arrival_from_departure"])

    def test_a_later_replot_dates_the_arrival_not_the_abandoned_one(self):
        """Real case: a jump was plotted, cancelled, re-plotted to the same
        system, and only the second departure actually happened."""
        log = carrier_log.build(records(
            location("2026-07-31T19:00:00Z", "Alpha"),
            request("2026-07-31T19:04:20Z", "Beta", "2026-07-31T19:32:10Z"),
            cancel("2026-07-31T19:10:13Z"),
            request("2026-07-31T20:05:03Z", "Beta", "2026-07-31T20:34:10Z"),
            location("2026-07-31T20:55:00Z", "Beta"),
        ), MINE)
        self.assertEqual(log["hops"][1]["arrived_at"], "2026-07-31T20:34:10Z")

    def test_a_departure_still_in_the_future_is_not_used(self):
        log = carrier_log.build(records(
            location("2026-07-31T06:00:00Z", "Alpha"),
            request("2026-07-31T06:10:00Z", "Beta", "2026-07-31T09:00:00Z"),
            location("2026-07-31T06:20:00Z", "Beta"),   # reported before departure
        ), MINE)
        self.assertEqual(log["hops"][1]["arrived_at"], "2026-07-31T06:20:00Z")


class TestCoordinateSources(unittest.TestCase):
    def test_your_own_visit_beats_the_id64_decode(self):
        """The commander usually flies the same systems the carrier does, and
        their FSDJump states the position exactly. The decode lands on the boxel
        origin — 8-45 ly out on real data, enough to push a legitimate 499 ly hop
        over a carrier's 500 ly maximum."""
        known = {"Alpha": [0.0, 0.0, 0.0], "Beta": [0.0, 0.0, 499.0]}
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha", address=1000),
            location("2026-07-31T02:00:00Z", "Beta", address=2000),
        ), MINE, known)
        self.assertTrue(log["hops"][1]["coords_exact"])
        self.assertAlmostEqual(log["hops"][1]["distance"], 499.0)
        self.assertLessEqual(log["hops"][1]["distance"], 500.0)

    def test_distance_is_exact_only_when_both_ends_are(self):
        """One decoded endpoint is enough to skew the distance, so a hop with
        exact coordinates of its own still can't claim an exact distance."""
        known = {"Beta": [0.0, 0.0, 499.0]}   # Alpha only has a decode
        log = carrier_log.build(records(
            location("2026-07-31T01:00:00Z", "Alpha", address=1000),
            location("2026-07-31T02:00:00Z", "Beta", address=2000),
        ), MINE, known)
        self.assertTrue(log["hops"][1]["coords_exact"])
        self.assertFalse(log["hops"][1]["distance_exact"])


class TestCollect(unittest.TestCase):
    def test_irrelevant_events_are_ignored(self):
        self.assertIsNone(carrier_log.collect({"event": "FSDJump", "timestamp": "t"}))

    def test_event_without_timestamp_is_ignored(self):
        self.assertIsNone(carrier_log.collect({"event": "CarrierLocation"}))

    def test_records_stay_small(self):
        """These live in the parsed model permanently — the raw CarrierJump, with
        its full station-services block, must not be retained."""
        rec = carrier_log.collect(jump("2026-07-31T01:00:00Z", "Alpha", [0, 0, 0]))
        self.assertNotIn("StationServices", rec)
        self.assertLessEqual(len(rec), 8)


if __name__ == "__main__":
    unittest.main()
