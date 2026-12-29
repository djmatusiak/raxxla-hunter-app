"""Signals belong to the system whose id64 they carry.

Elite writes a destination's `FSSSignalDiscovered` events **before** the
`FSDJump` that names that system — same timestamp, wrong order. So attributing
signals to "whatever system we currently think we're in" files them under the
*previous* one. In real journals that put Sol's tourist beacons (Cradle of
Humanity, Federal Congress, Europa Ice Geyser) onto Barnard's Star, six light
years away, and the system detail happily rendered them.

Every FSSSignalDiscovered carries its own SystemAddress — verified across all
30,882 in the reference journals — so the fix is to buffer by address and
resolve names once every event has been read. That is order-independent, which
no amount of current-system tracking can be.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parser as parser_mod

SOL = 10477373803
BARNARDS = 18263140541865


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


def jump(name, addr, ts):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": name,
            "SystemAddress": addr, "StarPos": [1.0, 2.0, 3.0]}


def signal(name, addr, ts, stype="Generic", uss=None):
    ev = {"timestamp": ts, "event": "FSSSignalDiscovered", "SignalName": name,
          "SystemAddress": addr, "SignalType": stype}
    if uss:
        ev["USSType"] = uss
    return ev


def names_in(d, system):
    rec = d["systems"].get(system) or {}
    return {s.get("signal_name") for s in (rec.get("signals") or [])}


class TestOutOfOrderSignals(unittest.TestCase):

    def test_signals_written_before_the_jump_that_names_them(self):
        """The exact real-world sequence that caused the bug."""
        d = _events(
            jump("Barnard's Star", BARNARDS, "2026-05-18T02:00:00Z"),
            # Sol's signals arrive BEFORE the FSDJump to Sol, same second:
            signal("Cradle of Humanity", SOL, "2026-05-18T02:25:26Z"),
            signal("Federal Congress", SOL, "2026-05-18T02:25:26Z"),
            jump("Sol", SOL, "2026-05-18T02:25:26Z"),
        )
        self.assertEqual(names_in(d, "Sol"),
                         {"Cradle of Humanity", "Federal Congress"})
        self.assertEqual(names_in(d, "Barnard's Star"), set(),
                         "Sol's beacons must not land on Barnard's Star")

    def test_signals_after_the_jump_still_work(self):
        d = _events(
            jump("Sol", SOL, "2026-05-18T02:00:00Z"),
            signal("Cradle of Humanity", SOL, "2026-05-18T02:01:00Z"),
        )
        self.assertEqual(names_in(d, "Sol"), {"Cradle of Humanity"})

    def test_interleaved_systems_stay_separate(self):
        d = _events(
            jump("Sol", SOL, "2026-05-18T02:00:00Z"),
            signal("Sol thing", SOL, "2026-05-18T02:01:00Z"),
            signal("Barnard thing", BARNARDS, "2026-05-18T02:01:01Z"),
            jump("Barnard's Star", BARNARDS, "2026-05-18T02:02:00Z"),
            signal("Another Sol thing", SOL, "2026-05-18T02:03:00Z"),
        )
        self.assertEqual(names_in(d, "Sol"), {"Sol thing", "Another Sol thing"})
        self.assertEqual(names_in(d, "Barnard's Star"), {"Barnard thing"})

    def test_no_signal_is_lost(self):
        d = _events(
            jump("Sol", SOL, "2026-05-18T02:00:00Z"),
            *[signal(f"sig {i}", SOL, "2026-05-18T02:01:00Z") for i in range(20)],
        )
        self.assertEqual(len(d["systems"]["Sol"]["signals"]), 20)

    def test_unresolved_uss_follows_the_right_system(self):
        """The awaiting-USS count drives an anomaly, so it must not drift."""
        d = _events(
            jump("Barnard's Star", BARNARDS, "2026-05-18T02:00:00Z"),
            signal("USS", SOL, "2026-05-18T02:25:26Z", stype="USS",
                   uss="$USS_Type_Anomaly;"),
            jump("Sol", SOL, "2026-05-18T02:25:26Z"),
        )
        self.assertEqual(d["systems"]["Sol"]["unresolved_uss"], 1)
        self.assertEqual(d["systems"]["Barnard's Star"]["unresolved_uss"], 0)


class TestUssDropsCancelAfterResolution(unittest.TestCase):
    """Signals resolve in a post-pass, so a SupercruiseDestinationDrop seen
    during the event pass has nothing to cancel yet. Drops are counted and
    applied afterwards; otherwise every investigated USS would still be
    reported as outstanding."""

    def test_dropping_into_a_uss_clears_it(self):
        d = _events(
            jump("Sol", SOL, "2026-05-18T02:00:00Z"),
            signal("USS", SOL, "2026-05-18T02:01:00Z", stype="USS",
                   uss="$USS_Type_Anomaly;"),
            {"timestamp": "2026-05-18T02:02:00Z",
             "event": "SupercruiseDestinationDrop", "Type": "USS"},
        )
        self.assertEqual(d["systems"]["Sol"]["unresolved_uss"], 0)

    def test_a_station_drop_does_not_clear_a_uss(self):
        """Dropping at a carrier or station must not decrement the count."""
        d = _events(
            jump("Sol", SOL, "2026-05-18T02:00:00Z"),
            signal("USS", SOL, "2026-05-18T02:01:00Z", stype="USS",
                   uss="$USS_Type_Anomaly;"),
            {"timestamp": "2026-05-18T02:02:00Z",
             "event": "SupercruiseDestinationDrop", "Type": "Abraham Lincoln"},
        )
        self.assertEqual(d["systems"]["Sol"]["unresolved_uss"], 1)


if __name__ == "__main__":
    unittest.main()
