"""Green Gas Giant prediction from Scan data (ggg_predict).

The expected values are the video's own: the Naina worked example, the
"Every Always-Green Surface Temperature" tables (with their minimum
densities), and the ladder graphics. The real-scan cases are the catalogued
GGGs a live save held, copied verbatim from their Scan events.
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ggg_predict as g

RADIUS = 7.0e7  # metres; any value works, mass is derived to hit a density


def mass_for(rho: float) -> float:
    return rho * (4 / 3 * math.pi * RADIUS ** 3) / g.EARTH_MASS_KG


def at(planet_class, t, rho):
    return g.predict(planet_class, t, mass_for(rho), RADIUS)


def min_lock_density(t, ceiling=340):
    """Density at which the ladder just reaches the ceiling."""
    return ((ceiling - t) / g.depth(t, 1.0)) ** 5


class TestFormulas(unittest.TestCase):

    def test_naina_density(self):
        self.assertAlmostEqual(g.density(18.154175, 17025.02e3), 5245.2, delta=0.5)

    def test_water_life_minimum_densities_match_the_video_table(self):
        for t, expected in ((158.0, 315), (176.666672, 94), (188.333328, 44), (217.5, 6)):
            self.assertAlmostEqual(min_lock_density(t), expected, delta=1, msg=t)

    def test_float32_ulp_grain(self):
        self.assertAlmostEqual(g.ulp(200.0), 2 ** -16)
        self.assertAlmostEqual(g.ulp(1150.0), 2 ** -13)


class TestAlwaysGreenTables(unittest.TestCase):
    """Every always-green temperature for the ladder-model classes. Dense
    enough to sit at the ceiling, so density must not matter."""

    TABLES = {
        g.WATER_LIFE: (158.0, 176.666641, 176.666656, 176.666672, 176.666687,
                       176.666702, 188.333328, 210.0, 217.499985, 217.5,
                       217.500015, 241.999985, 242.0, 242.000015),
        g.CLASS_III: (520.0, 550.0, 580.0, 610.0, 640.0, 670.0, 700.0, 780.0),
        g.CLASS_IV: (850.0, 900.0, 1149.999878, 1150.0,
                     1200.0, 1250.0, 1300.0, 1350.0, 1400.0),
    }

    def test_every_listed_temperature_is_predicted(self):
        for cls, temps in self.TABLES.items():
            for t in temps:
                with self.subTest(cls=cls, t=t):
                    p = at(cls, t, 5000)
                    self.assertIsNotNone(p)
                    self.assertEqual(p.confidence, "predicted")

    def test_neighbours_well_off_the_border_are_not(self):
        for cls, temps in self.TABLES.items():
            for t in temps:
                for off in (-20, 20):
                    with self.subTest(cls=cls, t=t, off=off):
                        self.assertIsNone(at(cls, t + off * g.ulp(t), 5000))

    def test_rungs_match_the_video(self):
        cases = ((g.WATER_LIFE, 158.0, 3, 210), (g.WATER_LIFE, 176.666672, 5, 270),
                 (g.WATER_LIFE, 188.333328, 2, 210), (g.WATER_LIFE, 210.0, 1, 210),
                 (g.WATER_LIFE, 217.5, 4, 270), (g.WATER_LIFE, 242.0, 3, 270),
                 (g.CLASS_III, 520.0, 7, 700), (g.CLASS_III, 670.0, 2, 700),
                 (g.CLASS_III, 780.0, 3, 900), (g.CLASS_IV, 850.0, 2, 900),
                 (g.CLASS_IV, 1150.0, 6, 1400), (g.CLASS_IV, 1400.0, 1, 1400))
        for cls, t, rung, border in cases:
            with self.subTest(cls=cls, t=t):
                p = at(cls, t, 5000)
                self.assertEqual((p.rung, p.border), (rung, border))

    def test_water_life_below_its_minimum_density_is_not_green(self):
        self.assertIsNotNone(at(g.WATER_LIFE, 158.0, 320))
        self.assertIsNone(at(g.WATER_LIFE, 158.0, 300))


class TestDensityDecides(unittest.TestCase):
    """The video's headline pair: same 130.000015 K, different density."""

    def test_nyuena_is_green(self):
        p = g.predict(g.CLASS_I, 130.000015, 18.154175, 17025.02e3)
        self.assertEqual((p.confidence, p.rung, p.border, p.locked),
                         ("predicted", 5, 250, True))

    def test_flyae_flyi_is_not(self):
        self.assertIsNone(at(g.CLASS_I, 130.000015, 597))


class TestRealScans(unittest.TestCase):
    """Catalogued GGGs (edGGG #5, #21, #47), Scan values verbatim."""

    def test_catalogued_giants_are_predicted(self):
        for body, cls, t, mass, radius in (
            ("Eol Prou KW-L c8-32 4", g.WATER_LIFE, 158.0, 389.048157, 74427544.0),
            ("Praea Euq VP-M c21-1 1", g.CLASS_III, 610.0, 2205.038086, 72668688.0),
            ("Pyroifoea SS-Y b15-0 11", g.WATER_LIFE, 176.666656, 570.863342, 76344032.0),
        ):
            with self.subTest(body=body):
                p = g.predict(cls, t, mass, radius)
                self.assertIsNotNone(p)
                self.assertEqual(p.confidence, "predicted")

    def test_class_ii_is_unpredictable_not_negative(self):
        # edGGG #52, Blu Thua IS-B c13-6 2 — green, but Class II is always nudged.
        self.assertIsNone(g.predict(g.CLASS_II, 228.357773, 890.243042, 76686416.0))
        self.assertFalse(g.predictable(g.CLASS_II, 228.357773))


class TestListedOnly(unittest.TestCase):

    def test_helium_rich_listed_temps_are_possible(self):
        for t in (370.0, 700.0, 780.0, 850.0, 1150.0, 1325.0, 1400.0):
            with self.subTest(t=t):
                self.assertEqual(g.predict(g.HELIUM_RICH, t).confidence, "possible")

    def test_class_iii_370_is_possible_because_it_can_be_nudged(self):
        self.assertEqual(at(g.CLASS_III, 370.0, 5000).confidence, "possible")
        self.assertFalse(g.predictable(g.CLASS_III, 370.0))

    def test_water_giant_and_class_v(self):
        self.assertEqual(g.predict(g.WATER_GIANT, 158.0).confidence, "possible")
        self.assertEqual(g.predict(g.CLASS_V, 1400.0).confidence, "possible")
        self.assertIsNone(g.predict(g.CLASS_V, 1300.0))


class TestDashboardPredicted(unittest.TestCase):
    """dashboard.green_predicted over a parsed model: catalogue join, counts."""

    def setUp(self):
        import dashboard
        from tests.support import system_record
        self.dashboard = dashboard

        def body(name, cls, t, mass, radius):
            return {"name": name, "planet_class": cls, "temperature": t,
                    "mass_em": mass, "radius": radius}

        self.data = {"systems": {
            "Eol Prou KW-L c8-32": system_record("Eol Prou KW-L c8-32", bodies={
                4: body("Eol Prou KW-L c8-32 4", g.WATER_LIFE, 158.0, 389.048157, 74427544.0)}),
            # edGGG #52 Rose Quartz — catalogued, but Class II can't be predicted.
            "Blu Thua IS-B c13-6": system_record("Blu Thua IS-B c13-6", bodies={
                2: body("Blu Thua IS-B c13-6 2", g.CLASS_II, 228.357773, 890.243042, 76686416.0)}),
            "Nowhere": system_record("Nowhere", bodies={
                1: body("Nowhere 1", g.CLASS_III, 640.0, 2000.0, 7.0e7),
                2: body("Nowhere 2", g.CLASS_I, 140.0, 300.0, 7.0e7),
                3: body("Nowhere 3", g.CLASS_II, 228.357773, 890.0, 7.0e7),
                4: {"name": "Nowhere 4", "planet_class": "Icy body", "temperature": 40.0}}),
        }}

    def test_rows_counts_and_catalogue_join(self):
        out = self.dashboard.green_predicted(self.data)
        by_body = {r["body"]: r for r in out["rows"]}
        self.assertEqual((out["checked"], out["unpredictable"]), (3, 2))
        self.assertEqual(out["predicted"], 2)
        self.assertIsNone(by_body["Nowhere 1"]["catalogue_number"])
        self.assertNotIn("Nowhere 3", by_body)  # uncatalogued Class II: not shown
        if not (self.dashboard.canonn.green_gas_giants({})):
            self.skipTest("green_gas_giants table not imported")
        # A prediction with no catalogue row is the possible rediscovery, listed first.
        self.assertEqual(by_body["Eol Prou KW-L c8-32 4"]["catalogue_number"], 5)
        self.assertEqual(out["new"], 1)
        self.assertEqual(out["rows"][0]["body"], "Nowhere 1")
        # A catalogued giant the model can't call is listed as such, last.
        rq = by_body["Blu Thua IS-B c13-6 2"]
        self.assertEqual((rq["confidence"], rq["catalogue_number"]), ("unpredictable", 52))
        self.assertEqual(out["rows"][-1]["body"], "Blu Thua IS-B c13-6 2")


if __name__ == "__main__":
    unittest.main()
