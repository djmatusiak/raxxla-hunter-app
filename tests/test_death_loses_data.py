"""Dying deletes exploration data you have not sold — so the claim goes too.

Exploration data lives in the ship until Universal Cartographics has it. Blow the
ship up and it is gone, and every body in it reverts to unclaimed *for everyone*
— nobody holds first-discovery or first-mapped on it, and it belongs back in the
Leftovers pile.

The app knew nothing about this. It read `SAAScanComplete` and marked bodies
`mapped: true` permanently, so a real crash — 60 body scans and 6 DSS maps taken
between a 04:19 sale and a 06:07 impact — left it reporting five bodies of
Thailooe YP-X e1-17 as mapped by a commander who had lost the data an hour
earlier. Those bodies had never been probed by anyone, and the tab built to find
exactly that was skipping them.

The rule: only the FIRST death after a capture matters. If a sale landed in
between, the data was banked and no later death can reach it; if it did not, the
data is gone and everything after is moot. Re-scanning afterwards restores the
claim, which is why the check uses the LATEST scan and not `scanned_at` (locked
to the earliest on purpose, for re-fly recovery).
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import claims
import parser as parser_mod

SYS = "Test Sys"
ADDR = 1234567890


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


def jump(ts="2026-01-01T00:00:00Z"):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": SYS,
            "SystemAddress": ADDR, "StarPos": [1.0, 2.0, 3.0]}


def scan(ts, body_id=1, was_discovered=False, was_mapped=False):
    return {"timestamp": ts, "event": "Scan", "ScanType": "Detailed",
            "StarSystem": SYS, "SystemAddress": ADDR,
            "BodyName": f"{SYS} {body_id}", "BodyID": body_id,
            "PlanetClass": "High metal content body", "MassEM": 1.0,
            "WasDiscovered": was_discovered, "WasMapped": was_mapped}


def dss(ts, body_id=1):
    return {"timestamp": ts, "event": "SAAScanComplete", "SystemAddress": ADDR,
            "BodyName": f"{SYS} {body_id}", "BodyID": body_id, "ProbesUsed": 1}


def sell(ts):
    return {"timestamp": ts, "event": "MultiSellExplorationData",
            "Discovered": [{"SystemName": SYS, "NumBodies": 1}],
            "BaseValue": 1000, "Bonus": 0, "TotalEarnings": 1000}


def died(ts):
    return {"timestamp": ts, "event": "Died"}


def one_body(model):
    return next(iter(model["systems"][SYS]["bodies"].values()))


class TestWhatADeathDestroys(unittest.TestCase):

    def test_a_scan_you_never_sold_is_lost(self):
        b = one_body(_events(jump(), scan("2026-01-01T01:00:00Z"),
                             died("2026-01-01T02:00:00Z")))
        self.assertTrue(b["scan_lost"])
        self.assertFalse(claims.first_discovered_by_you(b))

    def test_a_scan_you_sold_first_survives(self):
        b = one_body(_events(jump(), scan("2026-01-01T01:00:00Z"),
                             sell("2026-01-01T01:30:00Z"),
                             died("2026-01-01T02:00:00Z")))
        self.assertFalse(b["scan_lost"])
        self.assertTrue(claims.first_discovered_by_you(b))

    def test_a_map_you_never_sold_puts_the_body_back_in_the_pile(self):
        """Thailooe YP-X e1-17 1, 3 a and 3 c: probed, then lost with the ship.
        Nobody holds first-mapped on them, so Leftovers must list them again."""
        model = _events(jump(), scan("2026-01-01T01:00:00Z", was_discovered=True),
                        dss("2026-01-01T01:10:00Z"), died("2026-01-01T02:00:00Z"))
        b = one_body(model)
        self.assertTrue(b["mapped"])          # the journal did record the probe
        self.assertTrue(b["map_lost"])        # …and the crash took it
        self.assertTrue(claims.probe_open(b))
        self.assertEqual(claims.system_claims(model["systems"][SYS])["unmapped"], 1)

    def test_a_map_you_banked_stays_yours(self):
        model = _events(jump(), scan("2026-01-01T01:00:00Z", was_discovered=True),
                        dss("2026-01-01T01:10:00Z"), sell("2026-01-01T01:30:00Z"),
                        died("2026-01-01T02:00:00Z"))
        b = one_body(model)
        self.assertFalse(b["map_lost"])
        self.assertFalse(claims.probe_open(b))

    def test_a_death_before_the_scan_touches_nothing(self):
        b = one_body(_events(jump(), died("2026-01-01T00:30:00Z"),
                             scan("2026-01-01T01:00:00Z")))
        self.assertFalse(b["scan_lost"])

    def test_re_scanning_after_the_crash_restores_the_claim(self):
        """`scanned_at` is locked to the earliest scan for re-fly recovery, so
        the loss check has to read the latest one instead."""
        b = one_body(_events(jump(), scan("2026-01-01T01:00:00Z"),
                             died("2026-01-01T02:00:00Z"),
                             scan("2026-01-01T03:00:00Z")))
        self.assertEqual(b["scanned_at"], "2026-01-01T01:00:00Z")
        self.assertEqual(b["scan_latest"], "2026-01-01T03:00:00Z")
        self.assertFalse(b["scan_lost"])

    def test_a_later_death_cannot_reach_already_banked_data(self):
        b = one_body(_events(jump(), scan("2026-01-01T01:00:00Z"),
                             sell("2026-01-01T01:30:00Z"),
                             died("2026-01-01T02:00:00Z"),
                             died("2026-01-01T04:00:00Z")))
        self.assertFalse(b["scan_lost"])

    def test_a_sale_of_a_DIFFERENT_system_does_not_save_this_one(self):
        other = dict(sell("2026-01-01T01:30:00Z"),
                     Discovered=[{"SystemName": "Somewhere Else", "NumBodies": 1}])
        b = one_body(_events(jump(), scan("2026-01-01T01:00:00Z"), other,
                             died("2026-01-01T02:00:00Z")))
        self.assertTrue(b["scan_lost"])

    def test_no_deaths_at_all_leaves_everything_claimed(self):
        b = one_body(_events(jump(), scan("2026-01-01T01:00:00Z"),
                             dss("2026-01-01T01:10:00Z")))
        self.assertFalse(b["scan_lost"])
        self.assertFalse(b["map_lost"])
        self.assertTrue(claims.first_discovered_by_you(b))


class TestOnlyPlanetsAreTallied(unittest.TestCase):
    """Nyeakaa IU-M b8-0: one M star, three belt clusters, and the app called it
    "4 bodies · 4 mapped · 4 unsold"."""

    def test_a_system_of_a_star_and_belts_claims_nothing(self):
        star = {"timestamp": "2026-01-01T01:00:00Z", "event": "Scan", "ScanType": "AutoScan",
                "StarSystem": SYS, "SystemAddress": ADDR, "BodyName": SYS, "BodyID": 0,
                "StarType": "M", "WasDiscovered": False, "WasMapped": False}
        belts = [{"timestamp": f"2026-01-01T01:0{i}:00Z", "event": "Scan", "ScanType": "AutoScan",
                  "StarSystem": SYS, "SystemAddress": ADDR,
                  "BodyName": f"{SYS} A Belt Cluster {i}", "BodyID": i,
                  "WasDiscovered": False, "WasMapped": False} for i in (1, 2, 3)]
        rec = _events(jump(), star, *belts)["systems"][SYS]
        self.assertEqual(rec["stars"], 1)
        self.assertEqual(rec["belts"], 3)
        self.assertEqual(rec["planets"], 0)
        self.assertEqual(rec["first_disc_bodies"], 0)
        self.assertEqual(rec["first_mapped_bodies"], 0)
        self.assertEqual(rec["unsold_first_disc_bodies"], 0)
        # …the star is still recorded as YOUR find, just not as a "body".
        self.assertEqual(rec["first_disc_stars"], 1)


class TestSystemTallies(unittest.TestCase):

    def test_lost_finds_drop_out_of_the_first_discovery_count(self):
        model = _events(jump(), scan("2026-01-01T01:00:00Z", body_id=1),
                        scan("2026-01-01T01:05:00Z", body_id=2),
                        sell("2026-01-01T01:30:00Z"),
                        scan("2026-01-01T01:40:00Z", body_id=3),
                        died("2026-01-01T02:00:00Z"))
        rec = model["systems"][SYS]
        # bodies 1 and 2 were banked; body 3 went up with the ship.
        self.assertEqual(rec["first_disc_bodies"], 2)


if __name__ == "__main__":
    unittest.main()
