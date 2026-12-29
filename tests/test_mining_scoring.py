"""mining_scoring.py — pure aggregation over already-structured mining/sale
records, independent of mining_events.py's parsing (Phase 2, see
plans/combat-trading-mining-tabs.md)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mining_scoring


class TestTonnageByCommodity(unittest.TestCase):

    def test_counts_refined_events_per_commodity(self):
        log = [
            {"kind": "refined", "commodity": "Alexandrite"},
            {"kind": "refined", "commodity": "Alexandrite"},
            {"kind": "refined", "commodity": "Platinum"},
            {"kind": "prospected", "content": "High"},
        ]
        self.assertEqual(mining_scoring.tonnage_by_commodity(log),
                          {"Alexandrite": 2, "Platinum": 1})

    def test_empty_log(self):
        self.assertEqual(mining_scoring.tonnage_by_commodity([]), {})

    def test_refined_without_commodity_name_ignored(self):
        log = [{"kind": "refined", "commodity": None}]
        self.assertEqual(mining_scoring.tonnage_by_commodity(log), {})


class TestProspectingHitRate(unittest.TestCase):

    def test_high_and_medium_count_as_hits_low_does_not(self):
        log = [
            {"kind": "prospected", "content": "Material Content: High"},
            {"kind": "prospected", "content": "Material Content: Medium"},
            {"kind": "prospected", "content": "Material Content: Low"},
        ]
        out = mining_scoring.prospecting_hit_rate(log)
        self.assertEqual(out, {"total": 3, "hits": 2, "rate": 2 / 3})

    def test_missing_content_counts_toward_total_not_hits(self):
        log = [{"kind": "prospected", "content": None}]
        out = mining_scoring.prospecting_hit_rate(log)
        self.assertEqual(out, {"total": 1, "hits": 0, "rate": 0.0})

    def test_no_prospected_events_gives_none_rate_not_divide_by_zero(self):
        out = mining_scoring.prospecting_hit_rate([{"kind": "refined", "commodity": "Gold"}])
        self.assertEqual(out, {"total": 0, "hits": 0, "rate": None})

    def test_raw_unlocalised_content_string_also_recognised(self):
        log = [{"kind": "prospected", "content": "$AsteroidMaterialContent_Low;"}]
        out = mining_scoring.prospecting_hit_rate(log)
        self.assertEqual(out["hits"], 0)


class TestMiningSaleProfit(unittest.TestCase):

    def test_only_sales_of_refined_commodities_counted(self):
        log = [{"kind": "refined", "commodity": "Alexandrite"}]
        sells = [
            {"commodity": "Alexandrite", "total_sale": 195000},
            {"commodity": "Tritium", "total_sale": 50000},  # never refined — excluded
        ]
        out = mining_scoring.mining_sale_profit(log, sells)
        self.assertEqual(out["total"], 195000)
        self.assertEqual(out["by_commodity"], {"Alexandrite": 195000})
        self.assertEqual(out["commodities_considered"], ["Alexandrite"])

    def test_multiple_sales_of_the_same_commodity_summed(self):
        log = [{"kind": "refined", "commodity": "Painite"}]
        sells = [
            {"commodity": "Painite", "total_sale": 100000},
            {"commodity": "Painite", "total_sale": 50000},
        ]
        out = mining_scoring.mining_sale_profit(log, sells)
        self.assertEqual(out["total"], 150000)

    def test_no_refined_commodities_means_no_sales_counted(self):
        out = mining_scoring.mining_sale_profit([], [{"commodity": "Gold", "total_sale": 1000}])
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["commodities_considered"], [])

    def test_sale_missing_total_treated_as_zero_not_a_crash(self):
        log = [{"kind": "refined", "commodity": "Silver"}]
        sells = [{"commodity": "Silver", "total_sale": None}]
        out = mining_scoring.mining_sale_profit(log, sells)
        self.assertEqual(out["total"], 0)


class TestSummary(unittest.TestCase):

    def test_summary_bundles_all_three(self):
        log = [
            {"kind": "prospected", "content": "High"},
            {"kind": "refined", "commodity": "Osmium"},
        ]
        sells = [{"commodity": "Osmium", "total_sale": 30000}]
        out = mining_scoring.summary(log, sells)
        self.assertEqual(set(out.keys()), {"tonnage_by_commodity", "prospecting", "sales"})
        self.assertEqual(out["tonnage_by_commodity"], {"Osmium": 1})
        self.assertEqual(out["sales"]["total"], 30000)


if __name__ == "__main__":
    unittest.main()
