"""Galactic regions, and biology per region.

Organising idea: **Elite logs exobiology per region, so the galaxy-wide count is
the wrong unit for planning.** Logging a species you already have, in a region you
don't, fires a fresh codex entry — which is why "what have I not found *here*?"
is a real question and why the Biology tab needs a region axis at all.

Two things these tests protect.

**Regions are resolved the way the game resolves them.** Elite assigns a codex
entry's region from the system's *boxel* coordinates, not its exact position.
Measured against 128 systems the game itself labelled: boxel 128/128, exact
coordinates 127/128. So `region_for_id64` must be preferred over `region_for_pos`
wherever an id64 exists — matching the game beats being geometrically right,
because the game decides whether the codex entry counts. A refactor that
"simplifies" to plain coordinate lookup would silently reintroduce that miss.

**"Remaining in this region" has no complete denominator.** Nobody publishes which
species occur in which region, so the app must never present a number as "all
that's left here". What it CAN say honestly — and what these tests pin — is
"you've logged this elsewhere but never here": proof the species exists, proof you
have no record of it on this side of the galaxy.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bio_conditions
import regions
from tests.support import no_network, system_record


class TestTheRegionMap(unittest.TestCase):

    def test_map_is_available(self):
        self.assertIsNotNone(regions._rm,
                             "vendor/regionmap missing — region lookup degrades to None")

    def test_sol_is_in_the_inner_orion_spur(self):
        self.assertEqual(regions.region_for_pos([0, 0, 0]), "Inner Orion Spur")

    def test_boxel_lookup_matches_the_game_where_coordinates_do_not(self):
        """The real disagreement from a live save, frozen.

        Byua Auwsy EL-P e5-31: Elite files it under Formorian Frontier, but its
        true position falls inside The Veils. The game goes by boxel, so we do.
        """
        addr, pos = 134714756596, [10002.03125, 66.03125, 47304.46875]
        self.assertEqual(regions.region_for_id64(addr), "Formorian Frontier")
        self.assertEqual(regions.region_for_pos(pos), "The Veils")

    def test_lookup_is_offline(self):
        """The vendored module has an EDSM helper we must never reach for."""
        with no_network():
            self.assertEqual(regions.region_for_pos([0, 0, 0]), "Inner Orion Spur")
            self.assertTrue(regions.region_for_id64(134714756596))

    def test_bad_input_yields_none_rather_than_raising(self):
        for bad in (None, [], [1, 2], "nope"):
            self.assertIsNone(regions.region_for_pos(bad), bad)
        for bad in (None, "nope"):
            self.assertIsNone(regions.region_for_id64(bad), bad)


class TestResolutionOrder(unittest.TestCase):

    def test_a_codex_region_is_authoritative(self):
        systems = {"A": system_record("A", star_pos=[0.0, 0.0, 0.0])}
        r = regions.Resolver(systems, [{"system": "A", "region": "Some Region"}])
        self.assertEqual(r.region_of("A", [0, 0, 0]),
                         {"region": "Some Region", "source": "codex"})

    def test_stated_region_beats_the_map(self):
        """The game's own word wins even when the map would say otherwise."""
        systems = {"A": system_record("A", star_pos=[0.0, 0.0, 0.0])}
        r = regions.Resolver(systems, [{"system": "A", "region": "Norma Expanse"}])
        self.assertNotEqual(regions.region_for_pos([0, 0, 0]), "Norma Expanse")
        self.assertEqual(r.region_of("A", [0, 0, 0])["region"], "Norma Expanse")

    def test_unstated_systems_fall_through_to_the_map(self):
        systems = {"B": system_record("B", star_pos=[0.0, 0.0, 0.0])}
        got = regions.Resolver(systems, []).region_of("B", [0, 0, 0])
        self.assertEqual(got, {"region": "Inner Orion Spur", "source": "map"})

    def test_boxel_is_preferred_over_exact_position(self):
        """Pin the ordering itself, not just its effect on one system."""
        addr = 134714756596
        systems = {"X": system_record("X", system_address=addr,
                                      star_pos=[10002.03125, 66.03125, 47304.46875])}
        got = regions.Resolver(systems, []).region_of("X")
        self.assertEqual(got["region"], regions.region_for_id64(addr))
        self.assertEqual(got["source"], "map")

    def test_nothing_to_go_on_yields_no_region(self):
        r = regions.Resolver({}, [])
        self.assertEqual(r.region_of("Nowhere", None),
                         {"region": None, "source": None})


class TestBiologyByRegion(unittest.TestCase):
    """The roll-up behind the Biology tab's Regions view."""

    def _log(self):
        import app
        from tests.support import fixture_model

        body = {"name": "A 1", "planet_class": "High metal content body",
                "biological_count": 1, "genera_present": ["Bacterium"],
                "organic": {"Bacterium": {"analyse": 1, "species": ["Bacterium Aurasus"]}}}
        far = {"name": "B 1", "planet_class": "Icy body",
               "biological_count": 1, "genera_present": ["Tussock"],
               "organic": {"Tussock": {"analyse": 1, "species": ["Tussock Pennata"]}}}
        systems = {
            "Here": system_record("Here", star_pos=[0.0, 0.0, 0.0], bodies={1: body}),
            "Yonder": system_record("Yonder", star_pos=[0.0, 0.0, 5000.0], bodies={1: far}),
        }
        model = fixture_model(systems)
        model["codex_entries"] = [
            {"system": "Here", "region": "Inner Orion Spur",
             "category": "Biological and Geological", "name": "Bacterium Aurasus - Green"},
            {"system": "Yonder", "region": "Norma Expanse",
             "category": "Biological and Geological", "name": "Tussock Pennata - Teal"},
        ]
        return app._biology_log(model)

    def test_each_region_reports_its_own_species(self):
        by_region = {r["region"]: r for r in self._log()["by_region"]}
        self.assertEqual(by_region["Inner Orion Spur"]["species"], ["Bacterium Aurasus"])
        self.assertEqual(by_region["Norma Expanse"]["species"], ["Tussock Pennata"])

    def test_the_gap_is_the_whole_known_zoo_not_just_what_you_found_elsewhere(self):
        """The region gap is measured against the full species catalogue.

        This replaced an earlier `elsewhere_not_here` (species you'd logged in
        some *other* region but not this one) in 4b27fbe. Species aren't
        region-locked, so "found elsewhere" was never the denominator that
        mattered — anything in the zoo could turn up here, and the honest gap is
        everything you haven't personally confirmed in this region.
        """
        known = {sp for gdef in bio_conditions.GENUS.values() if not gdef.get("special")
                 for sp in gdef.get("species", {})}
        by_region = {r["region"]: r for r in self._log()["by_region"]}
        here = by_region["Inner Orion Spur"]

        # The species found only in the other region is in the gap...
        self.assertIn("Tussock Pennata", here["not_found_here"])
        # ...but so is the rest of the zoo, which is the point of the change.
        self.assertEqual(here["not_found_here_count"], len(known) - 1)
        self.assertEqual(set(here["not_found_here"]), known - {"Bacterium Aurasus"})

    def test_a_species_never_counts_as_missing_from_its_own_region(self):
        for r in self._log()["by_region"]:
            self.assertFalse(set(r["species"]) & set(r["not_found_here"]),
                             r["region"])

    def test_species_rows_carry_their_regions(self):
        by_sp = {s["species"]: s for s in self._log()["by_species"]}
        self.assertEqual(by_sp["Bacterium Aurasus"]["region_count"], 1)
        self.assertEqual(by_sp["Bacterium Aurasus"]["regions"],
                         [{"region": "Inner Orion Spur", "bodies": 1}])

    def test_bodies_carry_region_and_its_source(self):
        for b in self._log()["bodies"]:
            self.assertTrue(b["region"])
            self.assertIn(b["region_source"], ("codex", "map"))

    def test_regions_partition_the_bodies(self):
        """A system sits in exactly one region, so the parts sum to the whole."""
        log = self._log()
        self.assertEqual(sum(r["bodies"] for r in log["by_region"]),
                         log["totals"]["bodies"])

    def test_every_body_gets_a_region(self):
        """The map covers the whole galaxy, so an unplaced body means a bug."""
        for b in self._log()["bodies"]:
            self.assertIsNotNone(b["region"], b.get("body"))


if __name__ == "__main__":
    unittest.main()
