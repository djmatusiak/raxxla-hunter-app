"""Odd orbits — bodies that leave the neighbourhood and come back.

Organising idea: **eccentricity measures the thing the hypothesis is about.** The
premise ("Raxxla could be in a place that's not a place — a planet whose orbit
takes it outside the system at times") is testable from geometry the parser
already stores, so it costs nothing to look.

The most important test here is `test_a_wide_companion_star_is_not_an_anomaly`.
The obvious first implementation — flag whatever orbits furthest out relative to
its siblings — finds only wide binary companions. Measured on a real save: 14
systems have a body orbiting 100x beyond the next widest, and in *every one* that
body is a star. The far-flung-planet count is zero. One of those 14 is Proxima
Centauri, which genuinely orbits Alpha Centauri at ~13,000 AU. That is ordinary
astronomy, and flagging it would repeat the `shared_barycentre` mistake of
dressing a normal multi-star system up as a find.

The other anchor is Sol. Elite models the real outer solar system, so a correct
implementation must surface **Sedna** and **Persephone** — which makes them a
regression test nobody has to invent fixtures for.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import orbits

LS = orbits.LS


def _body(name, sma_ls, ecc, **over):
    b = {"name": name, "semi_major": sma_ls * LS, "eccentricity": ecc}
    b.update(over)
    return b


def _sys(*bodies):
    return {"bodies": {i: b for i, b in enumerate(bodies)}}


class TestWhatIsNotAnAnomaly(unittest.TestCase):

    def test_a_wide_companion_star_is_not_an_anomaly(self):
        """Proxima Centauri orbits Alpha Centauri at ~13,000 AU. Real, and
        entirely ordinary — every far-flung body in a real save is a star."""
        rec = _sys(_body("A", 1, 0.0, star_type="G"),
                   _body("Proxima", 100_000, 0.9, star_type="M"))
        self.assertEqual(orbits.odd_orbits(rec), [])

    def test_a_circular_planet_is_not_flagged(self):
        rec = _sys(_body("1", 500, 0.01), _body("2", 900, 0.0))
        self.assertEqual(orbits.odd_orbits(rec), [])

    def test_a_merely_distant_planet_is_not_flagged(self):
        """Distance alone says nothing — an outer planet on a round orbit is
        just an outer planet. Eccentricity is the signal."""
        rec = _sys(_body("1", 10, 0.0), _body("2", 500_000, 0.02))
        self.assertEqual(orbits.odd_orbits(rec), [])

    def test_bad_geometry_is_ignored_rather_than_crashing(self):
        for bad in (None, 0, -5):
            self.assertEqual(orbits.odd_orbits(_sys(_body("x", 1, 0.9,
                                                          semi_major=bad))), [])
        # e >= 1 is not a closed orbit; treat as bad data
        self.assertEqual(orbits.odd_orbits(_sys(_body("x", 100, 1.0))), [])
        self.assertEqual(orbits.odd_orbits({}), [])
        self.assertEqual(orbits.odd_orbits({"bodies": {}}), [])


class TestWhatIsFlagged(unittest.TestCase):

    def test_an_extremely_eccentric_planet_is_flagged(self):
        rec = _sys(_body("1", 1000, 0.9), _body("2", 50_000, 0.0))
        got = orbits.odd_orbits(rec)
        self.assertEqual([o.kind for o in got], ["eccentric"])
        self.assertIn("eccentricity", got[0].detail)

    def test_a_body_swinging_past_every_sibling_is_a_wanderer(self):
        """The literal 'outside the system at times' case, and scored higher."""
        rec = _sys(_body("inner", 100, 0.0), _body("wanderer", 5_000, 0.6))
        got = orbits.odd_orbits(rec)
        self.assertEqual([o.kind for o in got], ["wanderer"])
        self.assertGreater(got[0].weight,
                           orbits.odd_orbits(_sys(_body("1", 1000, 0.9),
                                                  _body("2", 90_000, 0.0)))[0].weight)

    def test_swing_is_apoapsis_over_periapsis(self):
        got = orbits.odd_orbits(_sys(_body("1", 1000, 0.8),
                                     _body("2", 90_000, 0.0)))[0]
        self.assertAlmostEqual(got.swing, 1.8 / 0.2, places=6)
        self.assertAlmostEqual(got.apoapsis_ls, 1800.0, places=3)
        self.assertAlmostEqual(got.periapsis_ls, 200.0, places=3)

    def test_threshold_sits_where_it_was_calibrated(self):
        """p99.9 of a real save is 0.798, so 0.8 keeps this genuinely rare."""
        self.assertEqual(orbits.ECCENTRIC, 0.8)
        just_under = _sys(_body("1", 1000, 0.79), _body("2", 90_000, 0.0))
        self.assertEqual(orbits.odd_orbits(just_under), [])


class TestSolIsTheGroundTruth(unittest.TestCase):
    """Elite models the real outer solar system. If these stop being found, the
    detector is broken — no invented fixture required."""

    def _sol(self):
        import app
        rec = (app.data().get("systems") or {}).get("Sol")
        if not rec:
            self.skipTest("no Sol in the parsed save")
        return {o.body: o for o in orbits.odd_orbits(rec)}

    def test_sedna_is_found(self):
        got = self._sol().get("Sedna")
        self.assertIsNotNone(got, "Sedna is the canonical eccentric body")
        self.assertGreater(got.eccentricity, 0.8)

    def test_persephone_swings_outside_everything(self):
        got = self._sol().get("Persephone")
        self.assertIsNotNone(got)
        self.assertEqual(got.kind, "wanderer")

    def test_the_inner_planets_are_not_flagged(self):
        found = self._sol()
        for ordinary in ("Earth", "Mars", "Jupiter", "Neptune"):
            self.assertNotIn(ordinary, found)


class TestFeedsTheAnomalyChannel(unittest.TestCase):

    def test_odd_orbits_score_as_anomaly_not_notable(self):
        """A wildly eccentric world is a Raxxla-relevant oddity, not a
        sightseeing tip. The three channels are never blended."""
        import system_channels

        rec = _sys(_body("inner", 100, 0.0), _body("wanderer", 5_000, 0.6))
        rec["name"] = "Test"
        rep = system_channels.scan("Byua Auwsy EL-P e5-31", rec)
        self.assertGreater(rep.anomaly_score, 0)
        self.assertTrue(any("swings from" in f for f in rep.anomaly_flags))
        self.assertEqual(rep.notable_score, 0)


if __name__ == "__main__":
    unittest.main()
