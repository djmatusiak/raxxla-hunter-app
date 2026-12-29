"""The community xeno catalogue: placed, and grouped by system.

Two complaints, one root cause each.

**"loc unknown" everywhere.** The Canonn Guardian export ships no id64 and no
coordinates, so 332 of its 335 sites had no position — unsortable by distance and
unroutable — until you had already visited them, which is backwards for a list of
places to go. But those systems are procedurally named, and a procedural name
encodes its own cube: 328 of the 332 place offline. Boxel centre, so every such
position is flagged `pos_approx` and rendered with a leading ≈. Catalogue names
(2MASS, HIP) encode no position and must stay unplaced rather than be guessed.

**Apparent duplication.** A Guardian system appeared three times because it
genuinely holds three ruins. Flat that reads as a bug; grouped by system — the
unit you actually fly to — "Guardian Ruins ×3" is the useful sentence. 2,454
structures across 554 systems. The multiplicity is preserved in the counts, never
discarded.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import canonn
import procgen
from tests.support import no_network, needs


class TestProceduralNamePlacement(unittest.TestCase):

    def test_a_procedural_name_resolves_offline(self):
        with no_network():
            pos = procgen.position_for_name("BLAA HYPAI EU-D C13-0")
        self.assertIsNotNone(pos)
        self.assertEqual(len(pos), 3)

    def test_catalogue_names_stay_unplaced_rather_than_guessed(self):
        """These encode no position. A wrong coordinate is worse than none —
        it would sort into the 'nearest' list and send you somewhere empty."""
        for name in ("2MASS J10444160-5947046", "HIP 39768", "Sol"):
            self.assertIsNone(procgen.position_for_name(name), name)

    def test_junk_input_returns_none_rather_than_raising(self):
        for bad in (None, "", "nonsense", 12345):
            self.assertIsNone(procgen.position_for_name(bad), repr(bad))


class TestGroupingBySystem(unittest.TestCase):

    def _rows(self, sites):
        real = canonn.xeno_catalog
        canonn.xeno_catalog = lambda known=None: sites
        try:
            return canonn.xeno_systems({})
        finally:
            canonn.xeno_catalog = real

    def _site(self, system, **over):
        s = {"system": system, "body": None, "category": "Guardian",
             "entry_name": "Guardian Ruins", "site_type": "Alpha",
             "visited": False, "star_pos": [1.0, 2.0, 3.0],
             "pos_approx": True, "dist_from_sol": 10.0}
        s.update(over)
        return s

    def test_three_ruins_in_one_system_are_one_row(self):
        rows = self._rows([self._site("A", site_type="Alpha"),
                           self._site("A", site_type="Gamma"),
                           self._site("A", site_type="Gamma")])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["site_count"], 3)

    def test_multiplicity_is_kept_not_discarded(self):
        """Two Gamma ruins really are two structures; the row must say so."""
        rows = self._rows([self._site("A", site_type="Gamma"),
                           self._site("A", site_type="Gamma")])
        self.assertIn("×2", rows[0]["summary"])

    def test_a_single_structure_claims_no_count(self):
        rows = self._rows([self._site("A")])
        self.assertNotIn("×", rows[0]["summary"])

    def test_distinct_systems_stay_distinct(self):
        rows = self._rows([self._site("A"), self._site("B")])
        self.assertEqual(len(rows), 2)

    def test_rows_carry_position_so_the_ui_can_measure_from_you(self):
        """The tab honours the global Sol/you toggle, which needs star_pos —
        a Sol-distance alone cannot answer 'how far is that from me'."""
        rows = self._rows([self._site("A")])
        self.assertEqual(rows[0]["star_pos"], [1.0, 2.0, 3.0])
        self.assertTrue(rows[0]["pos_approx"])

    def test_categories_are_collected(self):
        rows = self._rows([self._site("A", category="Guardian"),
                           self._site("A", category="Thargoid")])
        self.assertEqual(sorted(rows[0]["categories"]), ["Guardian", "Thargoid"])

    def test_unplaced_systems_sort_last_not_first(self):
        """A missing distance must never masquerade as zero."""
        rows = self._rows([self._site("far", dist_from_sol=None, star_pos=None),
                           self._site("near", dist_from_sol=5.0)])
        self.assertEqual([r["system"] for r in rows], ["near", "far"])


class TestAgainstTheRealCatalogue(unittest.TestCase):

    @needs("xeno_sites")
    def test_almost_everything_is_placed_now(self):
        with no_network():
            rows = canonn.xeno_systems({})
        self.assertGreater(len(rows), 400)
        unplaced = [r for r in rows if r["dist_from_sol"] is None]
        self.assertLess(len(unplaced), 10,
                        f"expected nearly all placed, {len(unplaced)} unplaced")

    @needs("xeno_sites")
    def test_grouping_actually_collapses_the_list(self):
        with no_network():
            sites = canonn.xeno_catalog({})
            rows = canonn.xeno_systems({})
        self.assertLess(len(rows), len(sites) / 2)
        self.assertEqual(sum(r["site_count"] for r in rows), len(sites),
                         "grouping must not lose or invent structures")


if __name__ == "__main__":
    unittest.main()


class TestCatalogPois(unittest.TestCase):
    """One row per POI, for the Catalogued POI table.

    `catalog_systems` is right for a denominator and wrong for a table: type,
    community rating and description belong to the POI, so a system holding a
    tourist beacon and a 5-star scenic site cannot honestly report one of each.
    """

    def test_row_count_matches_the_per_system_totals(self):
        """The flattening must not lose or invent a POI."""
        with no_network():
            pois = canonn.catalog_pois({})
            systems = canonn.catalog_systems({})
        self.assertEqual(len(pois), sum(s["poi_count"] for s in systems))

    def test_every_row_carries_its_own_type_and_system(self):
        with no_network():
            pois = canonn.catalog_pois({})
        for r in pois[:50]:
            self.assertTrue(r["system"])
            self.assertTrue(r["kind"])
            self.assertIn("stars", r)
            self.assertIn("detail", r)

    @needs("scenic_sites")
    def test_scenic_rows_carry_the_community_rating_and_description(self):
        """The GEC rating is the catalogue's whole value — it must survive."""
        with no_network():
            scenic = [r for r in canonn.catalog_pois({}) if r["kind"] == "scenic"]
        self.assertTrue(scenic)
        self.assertTrue(any(r["stars"] for r in scenic))
        self.assertTrue(any(r["detail"] for r in scenic))

    def test_unplaceable_pois_keep_a_null_distance(self):
        """Never guessed to zero — that would put them atop a nearest-first sort."""
        with no_network():
            pois = canonn.catalog_pois({})
        for r in pois:
            if r["star_pos"] is None:
                self.assertIsNone(r["dist_from_sol"])

    @needs("scenic_sites")
    def test_a_multi_poi_system_appears_once_per_poi(self):
        with no_network():
            pois = canonn.catalog_pois({})
        import collections
        counts = collections.Counter(r["system"] for r in pois)
        self.assertTrue(any(v > 1 for v in counts.values()))
