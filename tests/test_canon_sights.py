"""The Canon Codex's "Notable Sights" category.

Organising idea: **notable is one definition, surfaced twice.** The codex entries
do not re-implement "is this striking?" — every one of them carries a
``{"kind": "detector"}`` match that delegates to rarity_detectors. So the count
on a codex card and the notable chip on a system can never disagree, because
there is only one rule.

The other thing these tests protect is the honesty of an *empty* category. "A
World Racing a Dead Star" currently matches nothing in a real 3,468-system log,
and that is the correct, useful answer — it is a hunting target. A category that
quietly hid its zero rows, or a detector that fired on something ordinary just to
avoid showing a zero, would both be worse than useless here.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import canon
import dashboard
import rarity_detectors as rd
from tests.support import fixture_model, no_network, system_record


def _sights(systems):
    return canon.catalog(systems, "sights")["entries"]["sights"]


class TestDetectorMatchKind(unittest.TestCase):

    def test_every_sight_delegates_to_a_real_detector(self):
        """No codex entry may invent its own notion of notable, and no entry may
        point at a detector category that doesn't exist (a silent always-zero)."""
        known = set(rd.W) | set(rd.LOOKS_RARE_BUT_ISNT)
        for e in canon.SIGHTS:
            spec = e.get("match") or {}
            self.assertEqual(spec.get("kind"), "detector", e["id"])
            self.assertIn(spec["category"], known, e["id"])

    def test_a_matching_system_is_counted_and_located(self):
        systems = {"Twins": system_record(
            "Twins", dist_from_sol=42.0,
            bodies={"1": {"planet_class": "Earthlike body"},
                    "2": {"planet_class": "Earthlike body"}})}
        # multi_elw moved from a standalone "Twin Earths" sight into the
        # tabbed "earthlike" Stellar Objects card's "Multiple" subtab.
        stellar = canon.catalog(systems, "stellar")["entries"]["stellar"]
        entry = next(e for e in stellar if e["id"] == "earthlike")
        multiple = next(t for t in entry["subtabs"] if t["key"] == "multiple")
        self.assertEqual(multiple["you"]["count"], 1)
        self.assertEqual(multiple["you"]["nearest"][0]["name"], "Twins")

    def test_a_non_matching_system_counts_zero(self):
        systems = {"Dull": system_record(
            "Dull", bodies={"1": {"planet_class": "Icy body"}})}
        for entry in _sights(systems):
            self.assertEqual(entry["you"]["count"], 0, entry["id"])

    def test_unfound_sights_are_reported_not_hidden(self):
        """A zero is the whole point — it's the to-do list."""
        entries = _sights({"Dull": system_record("Dull")})
        self.assertTrue(entries, "the category must still render with no finds")
        self.assertTrue(all(e["you"]["has"] is False for e in entries))

    def test_detector_scan_is_shared_across_entries(self):
        """Guard the performance shape: one whole-save scan per catalog() call,
        not one per entry. A regression here is invisible until the save is big."""
        calls = {"n": 0}
        real = rd.scan_record

        def counting(rec):
            calls["n"] += 1
            return real(rec)

        rd.scan_record = counting
        try:
            canon.catalog({f"S{i}": system_record(f"S{i}") for i in range(5)}, "sights")
        finally:
            rd.scan_record = real
        self.assertEqual(calls["n"], 5,
                         "expected one scan per system, not per system per entry")

    def test_categories_without_detectors_skip_the_scan_entirely(self):
        calls = {"n": 0}
        real = rd.scan_record
        rd.scan_record = lambda rec: (calls.__setitem__("n", calls["n"] + 1), real(rec))[1]
        try:
            canon.catalog({"Sol": system_record("Sol")}, "guardian")
        finally:
            rd.scan_record = real
        self.assertEqual(calls["n"], 0)


class TestSightsAreOffline(unittest.TestCase):

    def test_building_the_category_touches_no_network(self):
        """Notability is computed from parsed journals — see [[api-frugality]]."""
        systems = {"Sol": system_record("Sol", bodies={"1": {"star_type": "N"}})}
        with no_network():
            entries = _sights(systems)
        self.assertEqual(len(entries), len(canon.SIGHTS))


class TestSightsDashboardCard(unittest.TestCase):

    def test_denominator_is_the_checklist_and_says_so(self):
        """Unusually for this dashboard the total is honest and COMPLETE — but
        only because it counts *this app's checklist*, not the galaxy. The note
        has to make that distinction or the number is a lie by implication."""
        card = self._card(fixture_model())
        self.assertEqual(card["total"], len(canon.SIGHTS))
        self.assertEqual(card["denominator"], dashboard.COMPLETE)
        self.assertIn("checklist", (card["note"] or "").lower())
        self.assertIn("not a count of what the galaxy holds", card["note"])

    def test_headline_matches_the_rows(self):
        """The card's 'have' must equal the number of found rows behind it."""
        model = fixture_model({"Twins": system_record(
            "Twins", bodies={"1": {"planet_class": "Earthlike body"},
                             "2": {"planet_class": "Earthlike body"}})})
        card = self._card(model)
        rows = dashboard.rows("sights", model)
        self.assertEqual(card["have"], sum(1 for r in rows if r["have"]))
        self.assertEqual(card["total"], len(rows))

    def test_still_to_find_lists_exactly_the_unfound_kinds(self):
        model = fixture_model()
        card = self._card(model)
        rows = dashboard.rows("sights", model)
        self.assertEqual(sorted(card["detail"]["still_to_find"]),
                         sorted(r["name"] for r in rows if not r["have"]))

    def test_unfound_rows_carry_no_location(self):
        """An unfound sight has no nearest example, so it must not borrow one —
        a distance here would be fabricated."""
        rows = dashboard.rows("sights", fixture_model())
        for r in rows:
            if not r["have"]:
                self.assertIsNone(r["system"], r["name"])
                self.assertIsNone(r["dist_from_sol"], r["name"])

    def test_card_points_at_the_canon_tab(self):
        self.assertEqual(self._card(fixture_model())["tab"], "canon")

    def test_distance_meaning_is_documented(self):
        """Every category that shows a distance must explain what it measures."""
        self.assertIn("sights", dashboard.DIST_MEANS)

    def _card(self, model):
        return next(c for c in dashboard.build(model)["cards"] if c["key"] == "sights")


if __name__ == "__main__":
    unittest.main()
