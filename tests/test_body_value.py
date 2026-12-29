"""Exploration value, to the credit.

The old estimate was a flat per-class number that ignored mass, first-discovery,
and first-mapped — the three things that actually move a body's worth. In a
seven-year-old high-traffic region that made it systematically wrong: it valued
already-claimed bodies as if the first-discovery bonus were still available.

These cases are GROUND TRUTH read from EDDiscovery's Estimated Values screen for
Bleae Thua NU-R b4-2, cross-checked against the in-game Universal Cartographics
values. The formula is EDSM's, plus the current in-game 1.3× payout rebalance
and credit truncation, both of which were derived by making these numbers match
— so if a future edit breaks them, the formula has drifted from the game.

Do not "fix" a failure here by tuning a constant. The constants are Frontier's;
verify against the game.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import body_value


def body(planet_class, mass_em, *, terraform=None, mapped=True,
         was_discovered=True, was_mapped=False):
    return {"planet_class": planet_class, "mass_em": mass_em,
            "terraform": terraform, "mapped": mapped,
            "was_discovered": was_discovered, "was_mapped": was_mapped}


def _b(pc, m, tf, mp, wd, wm):
    return body(pc, m, terraform=tf, mapped=mp, was_discovered=wd, was_mapped=wm)


# (body, EDDiscovery "Current Value"). Masses are the exact MassEM values from
# this commander's journal Scan events for Bleae Thua NU-R b4-2; the values are
# read from the EDDiscovery Estimated Values screen and match Universal
# Cartographics in-game. One body (the first) is the commander's own first
# discovery and first map; the rest were already discovered by others, first
# mapped by the commander — the ordinary state of a high-traffic region.
GROUND_TRUTH = [
    (_b('High metal content body', 0.554661, 'Terraformable', True, False, False), 2592016),
    (_b('High metal content body', 5.882967, None, True, True, False), 229444),
    (_b('High metal content body', 4.356499, None, True, True, False), 223471),
    (_b('High metal content body', 0.350468, None, True, True, False), 185278),
    (_b('High metal content body', 0.064936, None, True, True, False), 168598),
    (_b('High metal content body', 0.063363, None, True, True, False), 168395),
    (_b('High metal content body', 0.001781, None, True, True, False), 147264),
    (_b('Sudarsky class I gas giant', 520.467712, None, True, True, False), 64857),
    (_b('Sudarsky class I gas giant', 141.225204, None, True, True, False), 54966),
    (_b('Sudarsky class I gas giant', 67.606445, None, True, True, False), 50421),
    (_b('Sudarsky class I gas giant', 3.470671, None, True, True, False), 37597),
    (_b('Gas giant with water based life', 664.876648, None, True, True, False), 12141),
    (_b('Gas giant with water based life', 485.447449, None, True, True, False), 11641),
]


class TestAgainstEDDiscovery(unittest.TestCase):

    def test_every_ground_truth_body_matches_to_the_credit(self):
        for b, expected in GROUND_TRUTH:
            with self.subTest(cls=b["planet_class"], expected=expected):
                self.assertEqual(body_value.body_value(b), expected)

    def test_the_ground_truth_bodies_sum_correctly(self):
        """The 13 spot-checked bodies must total exactly their EDD sum — proof
        the credit truncation accumulates correctly, not just per body."""
        total = sum(body_value.body_value(b) for b, _ in GROUND_TRUTH)
        self.assertEqual(total, sum(v for _, v in GROUND_TRUTH))


class TestFirstBonusLogic(unittest.TestCase):
    """The point of the whole exercise: the first-discovery and first-mapped
    bonuses depend on flags the old flat estimate ignored."""

    def test_first_discovery_is_worth_far_more(self):
        mine = body("High metal content body", 0.06, was_discovered=False)
        theirs = body("High metal content body", 0.06, was_discovered=True)
        self.assertGreater(body_value.body_value(mine),
                           body_value.body_value(theirs))

    def test_already_mapped_by_someone_else_loses_the_first_map_bonus(self):
        first = body("High metal content body", 0.06, was_mapped=False)
        already = body("High metal content body", 0.06, was_mapped=True)
        self.assertGreater(body_value.body_value(first),
                           body_value.body_value(already))

    def test_unmapped_is_worth_less_than_mapped(self):
        unmapped = body("Water world", 0.9, mapped=False)
        mapped = body("Water world", 0.9, mapped=True)
        self.assertGreater(body_value.body_value(mapped),
                           body_value.body_value(unmapped))

    def test_assume_mapped_answers_what_if_i_probe_it(self):
        b = body("High metal content body", 0.06, mapped=False)
        self.assertGreater(body_value.body_value(b, assume_mapped=True),
                           body_value.body_value(b))


class TestEdges(unittest.TestCase):

    def test_barycentre_and_belt_have_no_value(self):
        self.assertEqual(body_value.body_value({"name": "A B"}), 0)

    def test_unknown_planet_class_uses_the_default_base(self):
        self.assertGreater(body_value.body_value(body("Some New Class", 1.0)), 0)

    def test_low_value_body_floors_before_the_map_multiplier(self):
        """An icy moon's base is under 500 cr; the floor lifts it there before
        the mapping bonus multiplies, not after — the reverse understates it."""
        icy = body("Icy body", 0.004, was_discovered=True, was_mapped=False)
        # 500 (floor) × 8.0956 × 1.25 (first-map + efficiency) × 1.3
        self.assertEqual(body_value.body_value(icy), 6577)


if __name__ == "__main__":
    unittest.main()
