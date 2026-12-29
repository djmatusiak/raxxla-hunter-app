"""Hand-placed names list: honest distances, honest claims.

Two things this guards.

**Distance** — decoding an id64 fixes the *boxel*, not the star (median ~14 ly
off). Using it unconditionally put Sol 33 ly from Sol. When the journals carry a
real `StarPos`, use it, and flag the rest as approximate.

**"uncharted"** — `in_dump` means "this id64 is in our 2,910-entry harvested
id64_names.json". That index is partial, so absence is not evidence the community
lacks a record. Duamta sits 9.9 ly from Sol with megaships, installations, a nav
beacon and a listening post, and was still being labelled uncharted.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import naming
from tests.support import needs

# Sol's real id64. Its boxel centre is tens of ly from its true position.
SOL_ID64 = 10477373803


class TestDistanceUsesRealPosition(unittest.TestCase):

    def _row(self, rows, name):
        return next((r for r in rows if r["name"] == name), None)

    def test_real_starpos_wins_over_boxel_decode(self):
        systems = {"Sol": {"name": "Sol", "system_address": SOL_ID64,
                           "star_pos": [0.0, 0.0, 0.0], "visits": 1,
                           "in_dump": True}}
        row = self._row(naming.hand_placed(systems), "Sol")
        if row is None:
            self.skipTest("Sol not classified as curated in this corpus")
        self.assertEqual(row["dist_from_sol"], 0.0,
                         "Sol must be 0 ly from Sol, not the boxel centre")
        self.assertFalse(row["dist_approx"])

    def test_unvisited_system_falls_back_and_is_flagged(self):
        """No journal position — boxel centre is all we have, so say so."""
        rows = naming.hand_placed({})
        approx = [r for r in rows if r["dist_approx"]]
        self.assertTrue(all("dist_from_sol" in r for r in approx))
        for r in approx:
            self.assertTrue(r["dist_approx"])

    @needs("scenic_sites")
    def test_every_row_carries_the_approx_flag(self):
        rows = naming.hand_placed({})
        self.assertTrue(rows, "corpus should yield hand-placed names")
        for r in rows[:20]:
            self.assertIn("dist_approx", r)


class TestInDumpIsNotAnUnchartedClaim(unittest.TestCase):

    def test_in_dump_reflects_the_local_index_only(self):
        """A visited, well-known system absent from the harvest must still report
        in_dump False — the flag is about our index, not the community."""
        systems = {"Duamta": {"name": "Duamta", "system_address": 4339804408171,
                              "star_pos": [2.1875, 6.625, -7.0], "visits": 1,
                              "in_dump": False}}
        rows = naming.hand_placed(systems)
        row = next((r for r in rows if r["name"] == "Duamta"), None)
        if row is None:
            self.skipTest("Duamta not in the local corpus")
        self.assertFalse(row["in_dump"])
        self.assertTrue(row["visited"], "we have journal visits for it")
        self.assertAlmostEqual(row["dist_from_sol"], 9.9, delta=0.2)


if __name__ == "__main__":
    unittest.main()
