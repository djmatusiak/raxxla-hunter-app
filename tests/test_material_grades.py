"""Body material composition + grade — known exactly from the Scan event's
Materials[] array, no DSS or landing required.

Per Canonn's own description of fumaroles/geysers: "the materials which drop
are the ones listed on the planet's details in the system map" — so this isn't
a prediction, it's surfacing data the game already handed over. The grade
table itself (the author, 2026) is the real one: Raw Materials cap at Grade 4 (Rare) —
there is no Grade 5 raw material, that's Encoded/Manufactured materials, a
separate pool.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import parser as parser_mod


def _events(*evs):
    saved = (parser_mod.journal_files, parser_mod.iter_events,
              parser_mod.merge_visited_cache)
    parser_mod.journal_files = lambda: []
    parser_mod.iter_events = lambda paths: [("Journal.test.log", e) for e in evs]
    parser_mod.merge_visited_cache = lambda systems: 0
    try:
        return parser_mod.parse_all()
    finally:
        (parser_mod.journal_files, parser_mod.iter_events,
         parser_mod.merge_visited_cache) = saved


def jump(name, addr, ts):
    return {"timestamp": ts, "event": "FSDJump", "StarSystem": name,
            "SystemAddress": addr, "StarPos": [1.0, 2.0, 3.0]}


def scan(addr, body_id, body_name, ts, materials):
    return {"timestamp": ts, "event": "Scan", "ScanType": "Detailed",
            "BodyName": body_name, "SystemAddress": addr, "BodyID": body_id,
            "PlanetClass": "Rocky body", "Landable": True,
            "Materials": [{"Name": n, "Percent": p} for n, p in materials]}


class TestGradeTable(unittest.TestCase):
    def test_every_grade_has_exactly_seven_elements(self):
        """28 raw materials, 7 trade categories × 4 grades — the game's own
        structure, not a coincidence. A wrong entry would throw this off."""
        from collections import Counter
        counts = Counter(parser_mod.RAW_MATERIAL_GRADES.values())
        self.assertEqual(counts, {1: 7, 2: 7, 3: 7, 4: 7})

    def test_spot_check_known_grades(self):
        self.assertEqual(parser_mod.material_grade("carbon"), 1)
        self.assertEqual(parser_mod.material_grade("Iron"), 1)
        self.assertEqual(parser_mod.material_grade("Yttrium"), 4)
        self.assertEqual(parser_mod.material_grade("Antimony"), 4)
        self.assertEqual(parser_mod.material_grade("Technetium"), 4)
        self.assertEqual(parser_mod.material_grade("Chromium"), 2)
        self.assertEqual(parser_mod.material_grade("Tin"), 3)

    def test_unknown_material_is_none(self):
        self.assertIsNone(parser_mod.material_grade("Unobtainium"))
        self.assertIsNone(parser_mod.material_grade(None))

    def test_case_and_whitespace_insensitive(self):
        self.assertEqual(parser_mod.material_grade("  YTTRIUM  "), 4)


class TestScanCapturesMaterials(unittest.TestCase):
    def test_materials_are_captured_with_grade_sorted_richest_first(self):
        d = _events(
            jump("X", 1, "2026-01-01T00:00:00Z"),
            scan(1, 1, "X 1", "2026-01-01T00:01:00Z",
                 [("iron", 20.0), ("yttrium", 1.2), ("nickel", 15.0)]),
        )
        mats = d["systems"]["X"]["bodies"][1]["materials"]
        self.assertEqual([m["name"] for m in mats], ["iron", "nickel", "yttrium"])
        self.assertEqual(mats[0]["grade"], 1)
        self.assertEqual(mats[2]["grade"], 4)

    def test_no_materials_event_leaves_empty_list(self):
        d = _events(
            jump("Y", 2, "2026-01-01T00:00:00Z"),
            {"timestamp": "2026-01-01T00:01:00Z", "event": "Scan", "ScanType": "Detailed",
             "BodyName": "Y 1", "SystemAddress": 2, "BodyID": 1, "StarType": "G"},
        )
        self.assertEqual(d["systems"]["Y"]["bodies"][1]["materials"], [])

    def test_first_scan_wins_materials_are_not_overwritten(self):
        """Mirrors the atmosphere/volcanism 'if not b[...]' pattern — a body is
        re-scanned across visits and the first read should stick."""
        d = _events(
            jump("Z", 3, "2026-01-01T00:00:00Z"),
            scan(3, 1, "Z 1", "2026-01-01T00:01:00Z", [("carbon", 30.0)]),
            scan(3, 1, "Z 1", "2026-01-02T00:01:00Z", [("iron", 99.0)]),
        )
        mats = d["systems"]["Z"]["bodies"][1]["materials"]
        self.assertEqual([m["name"] for m in mats], ["carbon"])


if __name__ == "__main__":
    unittest.main()
