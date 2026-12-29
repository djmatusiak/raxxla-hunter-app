"""Personal records in EDAstro's categories — and the two ways they mislead.

The point of this table is that a row can be quoted straight against EDAstro's
published record. That only works if two things hold, and both are easy to get
wrong:

* **Units must match EDAstro's, not the journal's.** The journal stores SI and
  radians; EDAstro quotes solar radii, g, atmospheres, AU, days, degrees and —
  for rings — kilometres. Reading EDAstro's ring widths as light-seconds makes a
  4.9-sigma ring look ordinary, which is exactly the mistake this exists to stop.
* **Belts must not be counted as rings.** Both arrive in the same journal array
  and only the *name* distinguishes them. On one real save the widest "ring" was
  an 842,000,000 km belt cluster — 174x the widest actual ring.
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import superlative_records as SR


def system(name, bodies=None, star_pos=(0.0, 0.0, 0.0), **extra):
    return {name: {"name": name, "star_pos": list(star_pos),
                   "bodies": bodies or {}, **extra}}


def planet(name, **fields):
    return {"name": name, **fields}


def star(name, **fields):
    return {"name": name, "star_type": fields.pop("star_type", "G"), **fields}


def ring(name, inner, outer, mass=None, cls="Rocky"):
    return {"name": name, "class": cls, "inner_rad": inner, "outer_rad": outer,
            "mass_mt": mass, "width": outer - inner}


def attr_of(payload, key):
    for g in payload["groups"]:
        for a in g["attributes"]:
            if a["key"] == key:
                return a
    return None


class TestUnitsMatchEdastro(unittest.TestCase):
    def test_star_radius_is_solar_radii_not_metres(self):
        systems = system("S", {1: star("S A", radius=SR.SOLAR_RADIUS_M * 47.97)})
        self.assertAlmostEqual(attr_of(SR.records(systems), "solar_radius")["highest"][0]["value"],
                               47.97, places=2)

    def test_gravity_is_g_not_metres_per_second_squared(self):
        systems = system("S", {1: planet("S 1", gravity=SR.G_MS2 * 13.86)})
        self.assertAlmostEqual(attr_of(SR.records(systems), "gravity")["highest"][0]["value"],
                               13.86, places=2)

    def test_pressure_is_atmospheres_not_pascals(self):
        systems = system("S", {1: planet("S 1", surface_pressure=SR.ATM_PA * 250)})
        self.assertAlmostEqual(attr_of(SR.records(systems), "surface_pressure")["highest"][0]["value"],
                               250, places=3)

    def test_ring_width_is_kilometres(self):
        """The unit that started all this: EDAstro's ring records are in km."""
        systems = system("S", {1: planet("S 1", rings=[
            ring("S 1 B Ring", 909_700_000, 5_776_200_000)])})
        got = attr_of(SR.records(systems), "ring_width")["highest"][0]["value"]
        self.assertAlmostEqual(got, 4_866_500, places=0)

    def test_axial_tilt_is_degrees_not_radians(self):
        systems = system("S", {1: planet("S 1", axial_tilt=math.pi)})
        self.assertAlmostEqual(attr_of(SR.records(systems), "axial_tilt")["highest"][0]["value"],
                               180.0, places=6)

    def test_periods_are_days_not_seconds(self):
        systems = system("S", {1: planet("S 1", orbital_period=SR.DAY_S * 365,
                                         rotation_period=SR.DAY_S * 2)})
        p = SR.records(systems)
        self.assertAlmostEqual(attr_of(p, "orbital_period")["highest"][0]["value"], 365, places=6)
        self.assertAlmostEqual(attr_of(p, "rotation_period")["highest"][0]["value"], 2, places=6)

    def test_semi_major_axis_is_au(self):
        systems = system("S", {1: planet("S 1", semi_major=SR.AU_M * 5.2)})
        self.assertAlmostEqual(attr_of(SR.records(systems), "semi_major")["highest"][0]["value"],
                               5.2, places=6)


class TestBeltsAreNotRings(unittest.TestCase):
    def test_a_belt_never_wins_the_ring_record(self):
        systems = system("S", {
            1: planet("S 1", rings=[ring("S 1 A Ring", 0, 4_866_500_000)]),
            2: planet("S 2", rings=[ring("S A Belt", 0, 842_123_000_000)]),
        })
        p = SR.records(systems)
        self.assertEqual(attr_of(p, "ring_width")["highest"][0]["body"], "S 1 A Ring")
        self.assertEqual(attr_of(p, "ring_width")["count"], 1)

    def test_the_belt_still_gets_its_own_record(self):
        systems = system("S", {
            1: planet("S 1", rings=[ring("S 1 A Ring", 0, 4_866_500_000)]),
            2: planet("S 2", rings=[ring("S A Belt", 0, 842_123_000_000)]),
        })
        p = SR.records(systems)
        self.assertEqual(attr_of(p, "belt_width")["highest"][0]["body"], "S A Belt")

    def test_belt_detection_is_by_name_because_class_cannot_tell(self):
        """A belt's RingClass is an ordinary composition, identical to a ring's."""
        self.assertTrue(SR.is_belt({"name": "Sol A Belt", "class": "Rocky"}))
        self.assertFalse(SR.is_belt({"name": "Sol 1 A Ring", "class": "Rocky"}))


class TestPerCompositionRecords(unittest.TestCase):
    def test_each_ring_class_gets_its_own_record(self):
        """EDAstro's Rocky Ring page is a different record from its Icy Ring
        page, so a personal best has to be split the same way to be comparable."""
        systems = system("S", {
            1: planet("S 1", rings=[ring("Rocky one", 0, 4_000_000_000, cls="Rocky")]),
            2: planet("S 2", rings=[ring("Icy one", 0, 12_000_000_000, cls="Icy")]),
        })
        p = SR.records(systems)
        self.assertEqual(attr_of(p, "ring_width_rocky")["highest"][0]["body"], "Rocky one")
        self.assertEqual(attr_of(p, "ring_width_icy")["highest"][0]["body"], "Icy one")
        # The overall record is the icy one; the rocky row must not inherit it.
        self.assertAlmostEqual(attr_of(p, "ring_width_rocky")["highest"][0]["value"], 4_000_000)


class TestHonesty(unittest.TestCase):
    def test_an_attribute_with_nothing_measured_is_omitted_not_zeroed(self):
        """A record over zero bodies is not a record. Real case: a commander with
        no Earth-like world scanned must get no ELW row at all."""
        systems = system("S", {1: planet("S 1", gravity=10.0)})
        self.assertIsNone(attr_of(SR.records(systems), "earthlikes"))

    def test_every_row_carries_its_denominator(self):
        systems = system("S", {1: planet("S 1", gravity=10.0), 2: planet("S 2", gravity=20.0)})
        self.assertEqual(attr_of(SR.records(systems), "gravity")["count"], 2)

    def test_a_single_sample_reports_no_standard_deviation(self):
        """Reporting 0 would imply a spread was measured."""
        systems = system("S", {1: planet("S 1", gravity=10.0)})
        self.assertIsNone(attr_of(SR.records(systems), "gravity")["stdev"])

    def test_non_finite_values_are_dropped(self):
        systems = system("S", {1: planet("S 1", gravity=float("inf")),
                               2: planet("S 2", gravity=SR.G_MS2)})
        a = attr_of(SR.records(systems), "gravity")
        self.assertEqual(a["count"], 1)
        self.assertAlmostEqual(a["highest"][0]["value"], 1.0)

    def test_lowest_is_ordered_smallest_first(self):
        systems = system("S", {i: planet(f"S {i}", gravity=float(i)) for i in range(1, 6)})
        a = attr_of(SR.records(systems), "gravity")
        self.assertLess(a["lowest"][0]["value"], a["lowest"][-1]["value"])
        self.assertGreater(a["highest"][0]["value"], a["highest"][-1]["value"])


class TestDiscordExport(unittest.TestCase):
    def _payload(self):
        systems = {}
        for i in range(1, 40):
            systems.update(system(f"System number {i}", {
                1: planet(f"System number {i} 1", gravity=float(i), mass_em=float(i),
                          temperature=float(i * 100), surface_pressure=SR.ATM_PA * i),
                2: star(f"System number {i} A", radius=SR.SOLAR_RADIUS_M * i,
                        mass_em=float(i), age_my=float(i * 100),
                        absolute_magnitude=float(i)),
            }, star_pos=(float(i), 0.0, 0.0)))
        return SR.records(systems)

    def test_every_message_fits_discords_limit(self):
        """Discord hard-caps a message at 2,000 characters and silently rejects
        anything longer, so this is the constraint that makes the export usable
        at all rather than a nicety."""
        for m in SR.to_discord(self._payload(), commander="TEST"):
            self.assertLessEqual(len(m), SR.DISCORD_LIMIT, m[:200])

    def test_rows_are_in_fenced_blocks_because_discord_has_no_tables(self):
        msgs = SR.to_discord(self._payload())
        self.assertTrue(any("```" in m for m in msgs))
        for m in msgs:
            self.assertEqual(m.count("```") % 2, 0, "every fence must be closed")

    def test_the_paste_carries_the_record_only(self):
        """Lowest, average and sample size belong on screen, not in a quote —
        and leaving them out is what keeps the sheet inside Discord's cap."""
        body = "\n".join(SR.to_discord(self._payload()))
        self.assertNotIn("n=", body)
        self.assertNotIn("lowest", body.lower())

    def test_the_commander_is_named_when_known(self):
        self.assertIn("CMDR TEST", SR.to_discord(self._payload(), commander="TEST")[0])

    def test_export_survives_an_empty_corpus(self):
        msgs = SR.to_discord(SR.records({}))
        self.assertEqual(len(msgs), 1)
        self.assertIn("records", msgs[0])


if __name__ == "__main__":
    unittest.main()
