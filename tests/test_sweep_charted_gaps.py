"""An uncharted system you have flown to must show up as a real row.

The Spiral Sweep's known-system list is EDSM's coordinate-indexed sphere. A
system you visited but never uploaded (and that the local Spansh dump doesn't
carry either) is absent from it — so without this it would vanish from the
sweep entirely, even though your journals hold it with an exact StarPos and full
scan detail.

There is deliberately NO boxel-inference guessing any more: the sweep never
invents never-visited systems at approximate boxel centres. An empty shell just
means EDSM has no coverage of the area. The only "uncharted" rows are places you
have actually charted yourself, rendered exactly like an EDSM row — journal name
(ground truth, not an id64 guess), exact StarPos distance, and live scan/map
progress that moves as you work.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import id64
import sweep
from tests.support import no_network


ANCHOR = 82443277330               # mass code c → 40 LY boxel
BASE = id64.boxel_base(ANCHOR)
GAP_ID = id64.sibling_id64(BASE, 0)
CX, CY, CZ = id64.decode_coords(GAP_ID)   # boxel centre
CENTRE_NAME = "Test Centre"
RADIUS = 50                        # > the cube's 34.6 LY half-diagonal


def _sphere():
    """EDSM's view: a handful of known siblings, none of them slot 0."""
    return [{"id64": id64.sibling_id64(BASE, k),
             "name": CENTRE_NAME if k == 1 else f"Sib {k}",
             "distance": 0.0,
             "coords": {"x": CX, "y": CY, "z": CZ}}
            for k in (1, 2, 3, 4, 5)]


def _journal_record(name="Thailooe SL-Q c7-1", **over):
    rec = {
        "name": name,
        "system_address": GAP_ID,
        "star_pos": [CX, CY, CZ],
        "visits": 1,
        "in_journals": True,
        "in_visited_cache": False,
        "honked": True,
        "fully_fss": True,
        "honk_progress": 1.0,
        "first_discovery": False,
        "first_disc_bodies": 16,
        "codex": [],
        "signals": [],
        "bodies": {
            "0": {"id": 0, "name": name, "star_type": "K", "distance_ls": 0.0},
            "1": {"id": 1, "name": name + " 1", "planet_class": "Icy body",
                  "distance_ls": 900.0, "mapped": True},
            "2": {"id": 2, "name": name + " 2", "planet_class": "Icy body",
                  "distance_ls": 950.0, "mapped": False},
        },
    }
    rec.update(over)
    return rec


class TestChartedUncharted(unittest.TestCase):
    """Everything here runs offline — the sphere and Spansh index are injected."""

    def setUp(self):
        for name, value in (
                ("CACHE_DIR", Path(tempfile.mkdtemp(prefix="rh-sweep-charted-"))),
                ("_edsm_sphere", lambda *a: _sphere()),
                ("_fetch_spansh_range", lambda *a: {"systems": {}, "state": "complete", "failed": False})):
            p = mock.patch.object(sweep, name, value)
            p.start()
            self.addCleanup(p.stop)

    def _build(self, local_systems, known_addrs=None):
        with no_network() as attempts:
            out = sweep.build_sweep(CENTRE_NAME, RADIUS, local_systems,
                                    known_addrs=known_addrs)
        self.assertEqual(attempts, [], "the sweep must not reach the network here")
        return out

    def _rows(self, d):
        return [s for sh in d["shells"] for s in sh["systems"]]

    # -- no more guessing --------------------------------------------------

    def test_an_unvisited_slot_is_never_invented(self):
        """The boxel-inference guessing is gone: a slot EDSM lacks and you've
        never been to simply isn't in the sweep. No 'gaps' key at all."""
        d = self._build({})
        self.assertNotIn("gap_total", d)
        self.assertEqual(d["gaps_charted"], 0)
        self.assertFalse(any(sh.get("gaps") for sh in d["shells"]))
        self.assertFalse(any(s.get("uncharted") for s in self._rows(d)))

    # -- your own uncharted systems ----------------------------------------

    def test_a_system_you_have_flown_to_appears_as_a_real_row(self):
        d = self._build({"Thailooe SL-Q c7-1": _journal_record()})
        self.assertEqual(d["gaps_charted"], 1)
        row = next(s for s in self._rows(d) if s.get("uncharted"))
        self.assertEqual(row["name"], "Thailooe SL-Q c7-1")
        self.assertEqual(row["id64"], GAP_ID)

    def test_your_progress_is_carried(self):
        """The whole point: these numbers move as you fly."""
        d = self._build({"Thailooe SL-Q c7-1": _journal_record()})
        row = next(s for s in self._rows(d) if s.get("uncharted"))
        self.assertEqual(row["status"], "fully_fss")
        self.assertEqual((row["bodies_mapped"], row["bodies_mappable"]), (1, 2))
        self.assertEqual(row["your_bodies"], 2)
        self.assertEqual(row["first_disc_bodies"], 16)
        self.assertEqual(row["primary_star"], "K",
                         "arrival star class comes from your own scan")

    def test_distance_is_the_exact_starpos_not_a_boxel_centre(self):
        offset = [CX + 3.0, CY - 4.0, CZ]
        d = self._build({"X": _journal_record(star_pos=offset)})
        row = next(s for s in self._rows(d) if s.get("uncharted"))
        self.assertAlmostEqual(row["dist_from_center"], 5.0, places=3)
        self.assertNotIn("dist_approx", row)

    def test_the_charted_count_matches_the_rows(self):
        d = self._build({"X": _journal_record()})
        self.assertEqual(sum(sh["charted"] for sh in d["shells"]), 1)
        self.assertEqual(d["gaps_charted"], 1)

    # -- the limits --------------------------------------------------------

    def test_a_visited_cache_only_row_is_not_surfaced(self):
        """A lost id with no journal coverage has no scans to show and no exact
        position — there's nothing to render as a real row, so it's left out."""
        rec = _journal_record(in_journals=False, in_visited_cache=True,
                              visits=0, star_pos=None, bodies={})
        d = self._build({"X": rec})
        self.assertEqual(d["gaps_charted"], 0)
        self.assertFalse(any(s.get("uncharted") for s in self._rows(d)))

    def test_a_journal_system_in_the_community_dump_is_not_uncharted(self):
        """If it's in the local Spansh dump, the community has it — so it's a
        known system, not one of your uncharted finds."""
        d = self._build({"X": _journal_record()}, known_addrs={GAP_ID})
        self.assertEqual(d["gaps_charted"], 0)
        self.assertFalse(any(s.get("uncharted") for s in self._rows(d)))

    def test_a_journal_system_outside_the_radius_is_not_pulled_in(self):
        far = [CX + RADIUS + 10, CY, CZ]
        d = self._build({"X": _journal_record(star_pos=far)})
        self.assertFalse(any(s.get("uncharted") for s in self._rows(d)))

    def test_a_journal_system_edsm_already_has_is_not_double_listed(self):
        """A visited system that IS in EDSM's sphere is enriched once, from the
        EDSM row — never added a second time as an 'uncharted' one."""
        rec = _journal_record(name="Sib 2", system_address=id64.sibling_id64(BASE, 2))
        d = self._build({"Sib 2": rec})
        rows = [s for s in self._rows(d) if s["name"] == "Sib 2"]
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0].get("uncharted"))


if __name__ == "__main__":
    unittest.main()
