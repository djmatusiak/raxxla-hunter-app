"""An install without data/id64_names.json (every copy but its author's) must
say "unknown" about community coverage, never "uncharted" or "to claim"."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import boxel
import naming
import parser as journal_parser
from tests.support import isolated_app, system_record

A = 10477373803  # Sol


class TestNoNameIndex(unittest.TestCase):
    def test_new_records_start_unknown(self):
        self.assertIsNone(journal_parser.blank_record("X")["in_dump"])

    def test_boxel_claims_nothing(self):
        systems = {"Sol": system_record("Sol", system_address=A, visits=1, in_dump=None)}
        out = boxel.explore(A, systems, set(), limit=int(boxel.id64.boxel_n2(A)))
        self.assertEqual(out["to_claim"], 0)
        self.assertEqual({r["in_dump"] for r in out["siblings"]}, {None})
        out = boxel.explore(A, systems, {1}, limit=int(boxel.id64.boxel_n2(A)))
        self.assertEqual(out["to_claim"], 1)

    def test_nearby_counts_are_null_not_zero(self):
        for in_dump, want in ((None, None), (False, 1), (True, 0)):
            model = {"systems": {"Sol": system_record(
                "Sol", star_pos=[0.0, 0.0, 0.0], visits=1, in_dump=in_dump)},
                "current_system": "Sol", "commander": "Tester"}
            with isolated_app(model) as (client, _tmp):
                r = client.get("/api/claim-nearby?center=Sol").get_json()
            self.assertEqual((r["total"], r["to_claim"]), (1, want))

    def test_naming_keeps_unknown(self):
        rows = naming.hand_placed({"Sol": system_record("Sol", system_address=A, visits=1, in_dump=None)})
        self.assertEqual([r["in_dump"] for r in rows if r["name"] == "Sol"], [None])


if __name__ == "__main__":
    unittest.main()
