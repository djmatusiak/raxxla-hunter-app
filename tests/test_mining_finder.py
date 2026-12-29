"""mining_finder.py — pure ranking/merging logic over already-fetched
candidates, independent of the network orchestration in app.py's route."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mining_finder

SOL = [0.0, 0.0, 0.0]


class TestNormalizeCommodity(unittest.TestCase):
    """Canonical form is whatever the journal itself emits — confirmed
    against a live journal, where MiningRefined/SAASignalsFound both use
    'Low Temp. Diamonds' and 'Void Opal' (singular), not the community-
    standard full names Spansh's dump and reference docs use."""

    def test_spansh_internal_keys_translated(self):
        self.assertEqual(mining_finder.normalize_commodity("LowTemperatureDiamond"),
                          "Low Temp. Diamonds")
        self.assertEqual(mining_finder.normalize_commodity("Opal"), "Void Opal")

    def test_community_standard_full_names_also_translated(self):
        """The bug this guards: a Finder search for 'Low Temperature
        Diamonds' (the dropdown's old value) must still match a journal
        hotspot recorded as 'Low Temp. Diamonds', not silently miss it."""
        self.assertEqual(mining_finder.normalize_commodity("Low Temperature Diamonds"),
                          "Low Temp. Diamonds")
        self.assertEqual(mining_finder.normalize_commodity("Void Opals"), "Void Opal")

    def test_already_canonical_form_passed_through(self):
        self.assertEqual(mining_finder.normalize_commodity("Low Temp. Diamonds"), "Low Temp. Diamonds")
        self.assertEqual(mining_finder.normalize_commodity("Void Opal"), "Void Opal")

    def test_case_insensitive(self):
        self.assertEqual(mining_finder.normalize_commodity("low temperature diamonds"),
                          "Low Temp. Diamonds")

    def test_lowercase_raw_type_fallback_normalized(self):
        """Seen in the wild: a MiningRefined event missing Type_Localised
        falls back to the raw lowercase Type ('tritium')."""
        self.assertEqual(mining_finder.normalize_commodity("tritium"), "Tritium")

    def test_unaliased_name_passed_through(self):
        self.assertEqual(mining_finder.normalize_commodity("Platinum"), "Platinum")

    def test_none_passed_through(self):
        self.assertIsNone(mining_finder.normalize_commodity(None))


class TestRingsFromDump(unittest.TestCase):

    def test_ring_with_signals_extracted(self):
        bodies = [{
            "name": "Borann A 2", "rings": [{
                "name": "Borann A 2 A Ring", "type": "Metal Rich",
                "signals": {"signals": {"Platinum": 3, "Painite": 10},
                            "updateTime": "2026-07-26 19:20:48+00"},
            }],
        }]
        rows = mining_finder.rings_from_dump(bodies)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["body"], "Borann A 2 A Ring")
        self.assertEqual(row["ring_type"], "Metal Rich")
        self.assertEqual(row["updated_at"], "2026-07-26 19:20:48+00")
        self.assertEqual({h["commodity"] for h in row["hotspots"]}, {"Platinum", "Painite"})

    def test_ring_without_signals_block_yields_no_row(self):
        bodies = [{"name": "Jupiter", "rings": [{"name": "Jupiter Halo Ring", "type": "Rocky"}]}]
        self.assertEqual(mining_finder.rings_from_dump(bodies), [])

    def test_body_without_rings_ignored(self):
        self.assertEqual(mining_finder.rings_from_dump([{"name": "Earth"}]), [])

    def test_commodity_keys_normalized(self):
        bodies = [{"rings": [{"name": "R", "type": "Icy",
                               "signals": {"signals": {"LowTemperatureDiamond": 1, "Opal": 2}}}]}]
        commodities = {h["commodity"] for h in mining_finder.rings_from_dump(bodies)[0]["hotspots"]}
        self.assertEqual(commodities, {"Low Temp. Diamonds", "Void Opal"})

    def test_empty_bodies(self):
        self.assertEqual(mining_finder.rings_from_dump([]), [])
        self.assertEqual(mining_finder.rings_from_dump(None), [])


class TestRank(unittest.TestCase):

    def _c(self, system, body, pos, hotspots, source="journal", **extra):
        return {"system": system, "body": body, "star_pos": pos,
                "hotspots": hotspots, "source": source, **extra}

    def test_sorted_nearest_first(self):
        candidates = [
            self._c("Far", "Far Ring", [100, 0, 0], [{"commodity": "Platinum", "count": 1}]),
            self._c("Near", "Near Ring", [10, 0, 0], [{"commodity": "Platinum", "count": 1}]),
        ]
        ranked = mining_finder.rank(candidates, SOL)
        self.assertEqual([r["system"] for r in ranked], ["Near", "Far"])
        self.assertEqual(ranked[0]["distance_ly"], 10.0)

    def test_commodity_filter_drops_non_matching_rows(self):
        candidates = [
            self._c("A", "A Ring", [10, 0, 0], [{"commodity": "Platinum", "count": 1}]),
            self._c("B", "B Ring", [5, 0, 0], [{"commodity": "Tritium", "count": 1}]),
        ]
        ranked = mining_finder.rank(candidates, SOL, commodity="Platinum")
        self.assertEqual(len(ranked), 1)
        self.assertEqual(ranked[0]["system"], "A")

    def test_commodity_filter_case_insensitive(self):
        candidates = [self._c("A", "A Ring", [10, 0, 0], [{"commodity": "Platinum", "count": 1}])]
        ranked = mining_finder.rank(candidates, SOL, commodity="platinum")
        self.assertEqual(len(ranked), 1)

    def test_commodity_filter_normalizes_both_sides(self):
        """The real bug: a journal hotspot recorded as 'Low Temp. Diamonds'
        must still match a filter of 'Low Temperature Diamonds' (the old
        dropdown value) — an exact-string filter silently dropped it."""
        candidates = [self._c("A", "A Ring", [10, 0, 0],
                               [{"commodity": "Low Temp. Diamonds", "count": 1}])]
        ranked = mining_finder.rank(candidates, SOL, commodity="Low Temperature Diamonds")
        self.assertEqual(len(ranked), 1)

    def test_candidates_without_position_dropped(self):
        candidates = [self._c("A", "A Ring", None, [{"commodity": "Platinum", "count": 1}])]
        self.assertEqual(mining_finder.rank(candidates, SOL), [])

    def test_same_ring_from_both_sources_merged_not_duplicated(self):
        candidates = [
            self._c("A", "A Ring", [10, 0, 0], [{"commodity": "Platinum", "count": 1}],
                    source="journal", timestamp="2026-01-01T00:00:00Z"),
            self._c("A", "A Ring", [10, 0, 0], [{"commodity": "Painite", "count": 2}],
                    source="spansh", updated_at="2026-07-01T00:00:00Z"),
        ]
        ranked = mining_finder.rank(candidates, SOL)
        self.assertEqual(len(ranked), 1)
        row = ranked[0]
        self.assertEqual(set(row["sources"]), {"journal", "spansh"})
        self.assertEqual({h["commodity"] for h in row["hotspots"]}, {"Platinum", "Painite"})
        self.assertEqual(row["journal_seen"], "2026-01-01T00:00:00Z")
        self.assertEqual(row["spansh_updated_at"], "2026-07-01T00:00:00Z")

    def test_limit_truncates(self):
        candidates = [self._c(f"S{i}", f"R{i}", [i, 0, 0],
                               [{"commodity": "Platinum", "count": 1}]) for i in range(10)]
        ranked = mining_finder.rank(candidates, SOL, limit=3)
        self.assertEqual(len(ranked), 3)
        self.assertEqual([r["system"] for r in ranked], ["S0", "S1", "S2"])

    def test_empty_candidates(self):
        self.assertEqual(mining_finder.rank([], SOL), [])


if __name__ == "__main__":
    unittest.main()
