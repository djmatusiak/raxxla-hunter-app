"""trading_reference.py — the high-value commodity catalog behind the Ores
ledger: shape completeness and alias matching, not a content review."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import trading_reference


class TestHighValueCommodities(unittest.TestCase):

    def test_the_commodities_the_ledger_was_asked_for_are_present(self):
        for name in ("Tritium", "Platinum", "Osmium", "Painite", "Gold", "Silver"):
            self.assertIn(name, trading_reference.HIGH_VALUE_COMMODITIES)

    def test_every_entry_has_a_known_category_and_at_least_one_alias(self):
        for name, info in trading_reference.HIGH_VALUE_COMMODITIES.items():
            self.assertIn(info["category"], trading_reference.CATEGORY_ORDER, name)
            self.assertTrue(info["aliases"], f"{name} has no aliases")

    def test_no_alias_claimed_by_two_commodities(self):
        seen: dict[str, str] = {}
        for name, info in trading_reference.HIGH_VALUE_COMMODITIES.items():
            for alias in info["aliases"]:
                key = trading_reference.commodity_key(alias)
                self.assertNotIn(key, seen, f"{alias!r} claimed by both {seen.get(key)} and {name}")
                seen[key] = name

    def test_display_name_matches_its_own_entry(self):
        """A catalog whose display names don't round-trip would silently split
        one commodity into two rows in the ledger."""
        for name in trading_reference.HIGH_VALUE_COMMODITIES:
            self.assertEqual(trading_reference.canonical_commodity(name), name)


class TestCanonicalCommodity(unittest.TestCase):

    def test_journal_symbol_and_localised_name_agree(self):
        """The two spellings the journal actually emits — see the module
        docstring. These are the exact strings from a real journal."""
        self.assertEqual(trading_reference.canonical_commodity("tritium"), "Tritium")
        self.assertEqual(trading_reference.canonical_commodity("Tritium"), "Tritium")
        self.assertEqual(trading_reference.canonical_commodity("lowtemperaturediamond"),
                         "Low Temp. Diamonds")
        self.assertEqual(trading_reference.canonical_commodity("Low Temp. Diamonds"),
                         "Low Temp. Diamonds")
        self.assertEqual(trading_reference.canonical_commodity("opal"), "Void Opals")
        self.assertEqual(trading_reference.canonical_commodity("Void Opals"), "Void Opals")

    def test_non_ore_commodity_is_not_matched(self):
        self.assertIsNone(trading_reference.canonical_commodity("Power Generators"))
        self.assertIsNone(trading_reference.canonical_commodity("Diso Ma Corn"))

    def test_empty_and_none_are_safe(self):
        self.assertIsNone(trading_reference.canonical_commodity(None))
        self.assertIsNone(trading_reference.canonical_commodity(""))
        self.assertEqual(trading_reference.commodity_key(None), "")

    def test_category_of_unknown_is_none_not_an_error(self):
        self.assertIsNone(trading_reference.category_of(None))
        self.assertIsNone(trading_reference.category_of("Power Generators"))
        self.assertEqual(trading_reference.category_of("Tritium"), "Fuel")


if __name__ == "__main__":
    unittest.main()
