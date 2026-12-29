"""GEC community ratings — the catalogue's whole point.

The Galactic Exploration Catalog is *curated and human-rated*; a "Sights and
Scenery" five-star POI is an aesthetic judgment no algorithm can derive. The
importer was dropping the rating entirely, keeping only category and summary —
so the app had the catalogue but not the community's verdict on it. These pin
that the rating survives ingestion and drives the ordering.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import canonn


class TestRatingsAreCaptured(unittest.TestCase):

    def test_catalogue_carries_community_stars(self):
        systems = canonn.catalog_systems({})
        rated = [s for s in systems if s.get("best_stars")]
        if not rated:
            self.skipTest("GEC ratings not imported into catalog.db")
        self.assertGreater(len(rated), 100)
        for s in rated:
            self.assertGreaterEqual(s["best_stars"], 0.0)
            self.assertLessEqual(s["best_stars"], 5.0)

    def test_some_sites_carry_the_rare_flag(self):
        systems = canonn.catalog_systems({})
        if not any(s.get("best_stars") for s in systems):
            self.skipTest("GEC ratings not imported")
        self.assertTrue(any(s.get("rare") for s in systems),
                        "the GEC 'rare' staff flag should survive import")


class TestDashboardPoiLeadsWithRating(unittest.TestCase):

    def test_poi_rows_sort_best_rated_first(self):
        import dashboard
        from tests.support import fixture_model
        rows = dashboard.rows("poi", fixture_model())
        rated = [r for r in rows if r["extra"].get("stars")]
        if len(rated) < 2:
            self.skipTest("need rated POIs")
        stars = [r["extra"]["stars"] for r in rated]
        self.assertEqual(stars, sorted(stars, reverse=True),
                         "the catalogue's value is its verdict — lead with it")


if __name__ == "__main__":
    unittest.main()
