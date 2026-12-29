"""Sold vs unsold exploration data.

`was_discovered` is locked to the first scan (it has to be — a later scan reports
true once anyone sells, including you). That makes it the answer to *"was anyone
ahead of me"*, not *"have I cashed this in"*. Reporting unsold value from it alone
counts credits already banked, permanently.

`MultiSellExplorationData` names every system in the sale, so the two questions
can be answered separately.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parser as parser_mod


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


SYS = "Test Sys"


def jump(ts="2026-01-01T00:00:00Z"):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": SYS,
            "SystemAddress": 1234567890, "StarPos": [1.0, 2.0, 3.0]}


def scan(body_id, ts, was_discovered=False, was_mapped=False):
    return {"timestamp": ts, "event": "Scan", "StarSystem": SYS,
            "SystemAddress": 1234567890, "BodyName": f"{SYS} {body_id}",
            "BodyID": body_id, "PlanetClass": "Icy body",
            "DistanceFromArrivalLS": 100 + body_id,
            "WasDiscovered": was_discovered, "WasMapped": was_mapped,
            "ScanType": "Detailed"}


def multisell(ts, systems=(SYS,), earnings=1000):
    return {"timestamp": ts, "event": "MultiSellExplorationData",
            "Discovered": [{"SystemName": s, "NumBodies": 3} for s in systems],
            "BaseValue": earnings, "Bonus": 0, "TotalEarnings": earnings}


class TestSoldMarking(unittest.TestCase):

    def _rec(self, d):
        return d["systems"][SYS]

    def test_unsold_before_any_sale(self):
        d = _events(jump(), scan(1, "2026-01-01T01:00:00Z"))
        rec = self._rec(d)
        self.assertEqual(rec["first_disc_bodies"], 1)
        self.assertEqual(rec["unsold_first_disc_bodies"], 1)
        self.assertIsNone(rec["data_sold_at"])

    def test_selling_marks_earlier_scans_sold(self):
        d = _events(jump(),
                    scan(1, "2026-01-01T01:00:00Z"),
                    multisell("2026-01-01T02:00:00Z"))
        rec = self._rec(d)
        self.assertEqual(rec["first_disc_bodies"], 1,
                         "the historical claim must survive — you WERE first")
        self.assertEqual(rec["unsold_first_disc_bodies"], 0,
                         "but it is no longer bankable")
        self.assertTrue(next(iter(rec["bodies"].values()))["sold"])

    def test_scans_after_a_sale_are_unsold_again(self):
        d = _events(jump(),
                    scan(1, "2026-01-01T01:00:00Z"),
                    multisell("2026-01-01T02:00:00Z"),
                    scan(2, "2026-01-01T03:00:00Z"))
        rec = self._rec(d)
        self.assertEqual(rec["first_disc_bodies"], 2)
        self.assertEqual(rec["unsold_first_disc_bodies"], 1,
                         "only the body scanned after the sale is still bankable")

    def test_a_sale_for_another_system_does_not_mark_this_one(self):
        d = _events(jump(),
                    scan(1, "2026-01-01T01:00:00Z"),
                    multisell("2026-01-01T02:00:00Z", systems=("Somewhere Else",)))
        self.assertEqual(self._rec(d)["unsold_first_disc_bodies"], 1)

    def test_first_mapped_is_tracked_separately(self):
        """Scan, map and footfall are distinct claims with distinct bonuses."""
        d = _events(jump(),
                    scan(1, "2026-01-01T01:00:00Z", was_discovered=True, was_mapped=False))
        rec = self._rec(d)
        self.assertEqual(rec["first_disc_bodies"], 0, "someone scanned it first")
        self.assertEqual(rec["first_mapped_bodies"], 1, "but nobody had mapped it")
        self.assertEqual(rec["unsold_first_mapped_bodies"], 1)

    def test_single_system_sell_event_shape(self):
        """SellExplorationData uses `Systems` (names) rather than `Discovered`."""
        d = _events(jump(),
                    scan(1, "2026-01-01T01:00:00Z"),
                    {"timestamp": "2026-01-01T02:00:00Z",
                     "event": "SellExplorationData", "Systems": [SYS],
                     "BaseValue": 500, "Bonus": 0, "TotalEarnings": 500})
        self.assertEqual(self._rec(d)["unsold_first_disc_bodies"], 0)

    def test_sale_earnings_still_recorded(self):
        d = _events(jump(), scan(1, "2026-01-01T01:00:00Z"),
                    multisell("2026-01-01T02:00:00Z", earnings=8256189))
        expl = [s for s in d["sales"] if s["kind"] == "exploration"]
        self.assertEqual(expl[0]["earnings"], 8256189)


if __name__ == "__main__":
    unittest.main()
