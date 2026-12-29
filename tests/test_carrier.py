"""Carrier position must track YOUR carrier, not any carrier you can see.

Being in a squadron means the journal also carries `CarrierLocation` events for
the **squadron** carrier, interleaved with your own — often seconds apart. Taking
whichever event is newest therefore parks your carrier wherever the squadron's
happens to be.

`CarrierStats` is emitted only for the carrier you own, so its `CarrierID` is the
authoritative identity; `CarrierType` distinguishes `FleetCarrier` from
`SquadronCarrier` for events seen before the first `CarrierStats`.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parser as parser_mod

MINE = 3706922240
SQUADRON = 3713404672


def _events(*evs):
    saved = (parser_mod.journal_files, parser_mod.iter_events,
             parser_mod.merge_visited_cache)
    parser_mod.journal_files = lambda: []
    parser_mod.iter_events = lambda paths: [("Journal.test.log", e) for e in evs]
    parser_mod.merge_visited_cache = lambda systems: 0
    try:
        return parser_mod.parse_all()
    finally:
        (parser_mod.journal_files, parser_mod.iter_events,
         parser_mod.merge_visited_cache) = saved


def stats(ts="2026-07-20T03:00:00Z", cid=MINE, finance=None):
    ev = {"timestamp": ts, "event": "CarrierStats", "CarrierID": cid,
          "CarrierType": "FleetCarrier", "Callsign": "C3C-D4D",
          "Name": "[T3ST] NORTH STAR"}
    if finance is not None:
        ev["Finance"] = finance
    return ev


def location(system, addr, ts, cid=MINE, ctype="FleetCarrier"):
    return {"timestamp": ts, "event": "CarrierLocation", "CarrierType": ctype,
            "CarrierID": cid, "StarSystem": system, "SystemAddress": addr,
            "BodyID": 0}


class TestCarrierIdentity(unittest.TestCase):

    def test_squadron_carrier_does_not_hijack_position(self):
        """The exact real-world sequence: yours reports, then the squadron's
        reports 7 seconds later with a newer timestamp."""
        d = _events(
            stats(),
            location("Bleae Thua AA-A g1", 87163206, "2026-07-20T06:02:18Z", cid=MINE),
            location("California Sector JH-V c2-7", 2007460844066,
                     "2026-07-20T06:02:25Z", cid=SQUADRON, ctype="SquadronCarrier"),
        )
        self.assertEqual(d["carrier"]["system"], "Bleae Thua AA-A g1",
                         "a squadron carrier must not move your carrier")

    def test_your_own_moves_are_still_tracked(self):
        d = _events(
            stats(),
            location("Pru Euq ZC-W b43-2", 5058800723833, "2026-07-20T01:41:00Z"),
            location("Bleae Thua AA-A g1", 87163206, "2026-07-20T03:43:10Z"),
        )
        self.assertEqual(d["carrier"]["system"], "Bleae Thua AA-A g1")

    def test_squadron_location_before_any_stats_is_ignored(self):
        """CarrierType alone must be enough before the first CarrierStats."""
        d = _events(
            location("California Sector JH-V c2-7", 2007460844066,
                     "2026-07-20T01:00:00Z", cid=SQUADRON, ctype="SquadronCarrier"),
            location("Bleae Thua AA-A g1", 87163206, "2026-07-20T02:00:00Z"),
            stats(ts="2026-07-20T03:00:00Z"),
        )
        self.assertEqual(d["carrier"]["system"], "Bleae Thua AA-A g1")

    def test_out_of_order_events_keep_the_newest_of_yours(self):
        d = _events(
            stats(),
            location("Bleae Thua AA-A g1", 87163206, "2026-07-20T06:00:00Z"),
            location("Pru Euq ZC-W b43-2", 5058800723833, "2026-07-20T01:00:00Z"),
        )
        self.assertEqual(d["carrier"]["system"], "Bleae Thua AA-A g1")

    def test_identity_fields_survive(self):
        d = _events(stats(), location("Bleae Thua AA-A g1", 87163206,
                                      "2026-07-20T06:00:00Z"))
        self.assertEqual(d["carrier"]["callsign"], "C3C-D4D")
        self.assertEqual(d["carrier"]["name"], "[T3ST] NORTH STAR")

    def test_no_carrier_at_all(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music",
                     "MusicTrack": "MainMenu"})
        self.assertIsNone(d["carrier"])


class TestCarrierFinance(unittest.TestCase):
    """Money on the carrier is just as spendable as personal credits (transfer
    it back any time) — the Profile page's "Credits (liquid)" figure folds it
    in, so this has to actually be captured, not just position/identity."""

    def test_balance_captured(self):
        d = _events(stats(finance={"CarrierBalance": 4913093213, "ReserveBalance": 0}))
        self.assertEqual(d["carrier"]["balance"], 4913093213)
        self.assertEqual(d["carrier"]["reserve_balance"], 0)

    def test_no_finance_block_leaves_balance_unset(self):
        d = _events(stats())
        self.assertNotIn("balance", d["carrier"])

    def test_later_stats_event_updates_balance(self):
        d = _events(
            stats(ts="2026-07-20T01:00:00Z", finance={"CarrierBalance": 1000}),
            stats(ts="2026-07-21T01:00:00Z", finance={"CarrierBalance": 2000}),
        )
        self.assertEqual(d["carrier"]["balance"], 2000)


if __name__ == "__main__":
    unittest.main()
