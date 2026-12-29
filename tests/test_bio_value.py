"""Exobiology value, checked against a real Vista Genomics sale.

These species values and the ×5 first-log multiplier are GROUND TRUTH, read off
the commander's own Vista Genomics sale of Bleae Thua NU-R b4-1 and cross-checked
against the journal's SellOrganicData. The whole-system estimate matched the game
to the credit — base 16,857,600 and first-log total 84,288,000 — so a failure
here means the value table has drifted from the game.

Do not adjust a value to make a number look right; the numbers are Frontier's.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bio_values

# (species, base value) as sold at Vista Genomics — and confirmed in the journal
# SellOrganicData `Value` field.
GROUND_TRUTH = [
    ("Bacterium Cerbrus", 1_689_800),
    ("Bacterium Informem", 8_418_000),
    ("Bacterium Tela", 1_949_000),
    ("Fonticulua Lapida", 3_111_000),
]


class TestBioValueGroundTruth(unittest.TestCase):

    def test_base_values_match_the_game(self):
        for species, expected in GROUND_TRUTH:
            with self.subTest(species=species):
                self.assertEqual(bio_values.species_value(species), expected)

    def test_first_log_is_exactly_five_times_base(self):
        """The sale showed base + a 4× discovery bonus = 5× total, on every
        species — e.g. Informem 8,418,000 + 33,672,000 = 42,090,000."""
        self.assertEqual(bio_values.FIRST_FOOTFALL_MULT, 5)
        for species, base in GROUND_TRUTH:
            with self.subTest(species=species):
                self.assertEqual(
                    bio_values.species_value(species, first_footfall=True),
                    base * 5)

    def test_the_whole_system_estimate_matched_to_the_credit(self):
        """Bleae Thua NU-R b4-1, as actually sold: base 16,857,600, and every
        species first-logged for a page total of 84,288,000."""
        # The system's organics, one row per (body, species) as scanned.
        sold = [
            "Bacterium Cerbrus",     # A 7
            "Bacterium Informem",    # AB 1 f
            "Fonticulua Lapida",     # AB 1 f
            "Bacterium Cerbrus",     # B 4
            "Bacterium Tela",        # B 6
        ]
        base = sum(bio_values.species_value(s) for s in sold)
        first_log = sum(bio_values.species_value(s, first_footfall=True) for s in sold)
        # This exact set summed to the two numbers Vista showed on screen.
        self.assertEqual(base, 16_857_600)
        self.assertEqual(first_log, 84_288_000)


class TestFallbacks(unittest.TestCase):

    def test_unknown_species_falls_back_to_its_genus(self):
        v = bio_values.species_value("Bacterium Notarealspecies")
        self.assertEqual(v, bio_values.GENUS_FALLBACK["Bacterium"])

    def test_totally_unknown_uses_the_default(self):
        self.assertEqual(bio_values.species_value("Zorp Zorpington"),
                         bio_values.DEFAULT_VALUE)


if __name__ == "__main__":
    unittest.main()
