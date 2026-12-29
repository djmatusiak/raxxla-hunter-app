"""Current-ship tracking from the journal's `Loadout` event.

`Loadout` fires on load, on dock, and after every module/ship change, so the
most-recent-by-timestamp one is the ship the commander is standing in right
now — same "latest wins" pattern as Statistics/credits in parser.py.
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


def loadout(ship="krait_mkii", name="ENIGMA", ident="CMDR-1", ts="2026-07-20T03:00:00Z",
            jump_range=45.6, cargo=64, hull_value=1_000_000, modules_value=2_000_000,
            rebuy=150_000):
    return {"timestamp": ts, "event": "Loadout", "Ship": ship, "ShipID": 1,
            "ShipName": name, "ShipIdent": ident, "HullValue": hull_value,
            "ModulesValue": modules_value, "MaxJumpRange": jump_range,
            "CargoCapacity": cargo, "Rebuy": rebuy, "Modules": []}


class TestShipLoadout(unittest.TestCase):
    def test_no_loadout_at_all(self):
        d = _events({"timestamp": "2026-07-20T00:00:00Z", "event": "Music",
                     "MusicTrack": "MainMenu"})
        self.assertIsNone(d["ship"])

    def test_identity_and_type_survive(self):
        d = _events(loadout())
        self.assertEqual(d["ship"]["type"], "krait_mkii")
        self.assertEqual(d["ship"]["type_name"], "Krait Mk II")
        self.assertEqual(d["ship"]["name"], "ENIGMA")
        self.assertEqual(d["ship"]["ident"], "CMDR-1")

    def test_most_recent_loadout_wins(self):
        """Swap ships mid-session — the later Loadout is the current one."""
        d = _events(
            loadout(ship="sidewinder", name="STARTER", ts="2026-07-19T00:00:00Z"),
            loadout(ship="krait_mkii", name="ENIGMA", ts="2026-07-20T03:00:00Z"),
        )
        self.assertEqual(d["ship"]["type"], "krait_mkii")
        self.assertEqual(d["ship"]["name"], "ENIGMA")

    def test_out_of_order_events_keep_the_newest(self):
        d = _events(
            loadout(ship="krait_mkii", name="ENIGMA", ts="2026-07-20T06:00:00Z"),
            loadout(ship="sidewinder", name="STARTER", ts="2026-07-19T00:00:00Z"),
        )
        self.assertEqual(d["ship"]["type"], "krait_mkii")

    def test_unrecognised_ship_key_falls_back_to_humanized_name(self):
        """A ship SHIP_NAMES hasn't caught up with yet must not crash or
        disappear — it degrades to a readable guess instead."""
        d = _events(loadout(ship="brand_new_hotness"))
        self.assertEqual(d["ship"]["type"], "brand_new_hotness")
        self.assertEqual(d["ship"]["type_name"], "Brand New Hotness")

    def test_value_and_capability_fields(self):
        d = _events(loadout(jump_range=45.6, cargo=64, hull_value=1_000_000,
                            modules_value=2_000_000, rebuy=150_000))
        s = d["ship"]
        self.assertEqual(s["jump_range"], 45.6)
        self.assertEqual(s["cargo_capacity"], 64)
        self.assertEqual(s["hull_value"], 1_000_000)
        self.assertEqual(s["modules_value"], 2_000_000)
        self.assertEqual(s["rebuy"], 150_000)

    def test_unnamed_ship_has_no_placeholder_name(self):
        """A commander who never renamed their ship gets an empty ShipName in
        the journal — that must surface as None, not an empty string a UI
        would render as a blank label."""
        d = _events(loadout(name="", ident=""))
        self.assertIsNone(d["ship"]["name"])
        self.assertIsNone(d["ship"]["ident"])

    def test_missing_hull_value_is_none_not_zero(self):
        """A real-world Loadout event for at least one ship type omits
        HullValue entirely. Defaulting that to 0 would understate the ship's
        value as a lie; it must stay None so the UI can say 'not reported'."""
        ev = loadout()
        del ev["HullValue"]
        d = _events(ev)
        self.assertIsNone(d["ship"]["hull_value"])
        self.assertEqual(d["ship"]["modules_value"], 2_000_000)


if __name__ == "__main__":
    unittest.main()
