"""Canon Codex 'Materials' cards: two bugs, both the same shape as the
signal-attribution fixes in parser.py — a detector that can never fire on the
real thing.

* **Crystalline Shards** was matched by ``{"kind": "named", "names":
  ["Outotz LS-K d8-3"]}`` — a single hardcoded example system rather than a
  real detector. Every OTHER Crystalline Shards find in the galaxy silently
  scored zero.
* **Bark Mounds & Amphora Plants** was matched by ``{"kind": "genus",
  "contains": "bark"}`` alone — an Amphora Plant with no Bark Mound anywhere
  in the save never marked the card found, despite being named right there in
  the title.

Both are genus-based like Brain Trees (which was already correct), reading
``genera_present`` — see body_features.py / rarity_detectors.py for why these
four are BIOLOGICAL genera, not geological signals.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import canon
from tests.support import system_record


def _materials(systems):
    return canon.catalog(systems, "materials")["entries"]["materials"]


def _entry(systems, entry_id):
    return next(e for e in _materials(systems) if e["id"] == entry_id)


class TestCrystallineShards(unittest.TestCase):
    def test_a_crystalline_shards_find_anywhere_counts(self):
        """Not just the one hardcoded example system."""
        systems = {"Somewhere Else": system_record(
            "Somewhere Else",
            bodies={"1": {"genera_present": ["Crystalline Shards"]}})}
        self.assertTrue(_entry(systems, "crystalline_shards")["you"]["has"])

    def test_no_crystalline_shards_is_not_found(self):
        systems = {"Empty": system_record("Empty", bodies={"1": {"genera_present": []}})}
        self.assertFalse(_entry(systems, "crystalline_shards")["you"]["has"])


class TestBarkMoundsAndAmphoraPlants(unittest.TestCase):
    def test_bark_mound_alone_is_found(self):
        systems = {"A": system_record(
            "A", bodies={"1": {"genera_present": ["Bark Mound"]}})}
        self.assertTrue(_entry(systems, "bark_mounds")["you"]["has"])

    def test_amphora_plant_alone_is_found(self):
        """The exact bug: an Amphora Plant with no Bark Mound must still count."""
        systems = {"B": system_record(
            "B", bodies={"1": {"genera_present": ["Amphora Plant"]}})}
        self.assertTrue(_entry(systems, "bark_mounds")["you"]["has"])

    def test_neither_is_not_found(self):
        systems = {"C": system_record("C", bodies={"1": {"genera_present": ["Bacterium"]}})}
        self.assertFalse(_entry(systems, "bark_mounds")["you"]["has"])


if __name__ == "__main__":
    unittest.main()
