"""The places the Raxxla story points to (raxxla_story.py)."""

import math
import unittest

import raxxla_story
from tests.support import isolated_app, system_record


def body(name, cls=None, parents=None, mapped=False):
    return {"name": name, "planet_class": cls, "parents": parents, "mapped": mapped}


class TestPlaces(unittest.TestCase):
    def test_old_worlds_are_all_near_lave(self):
        lave = raxxla_story.FROM_1984["Lave"]
        for name, pos in raxxla_story.FROM_1984.items():
            self.assertLess(math.dist(lave, pos), 35, name)

    def test_been_there_counts_a_visit_or_the_visited_cache(self):
        out = raxxla_story.build({"Lave": system_record("Lave", fully_fss=True),
                                  "Diso": system_record("Diso", visits=0, in_visited_cache=True),
                                  "Leesti": system_record("Leesti", visits=0)})
        rows = {p["name"]: p for p in out["old_worlds"]}
        self.assertEqual([rows[n]["been"] for n in ("Lave", "Diso", "Leesti", "Zaonce")], [True, True, False, False])
        self.assertTrue(rows["Lave"]["all_found"])


class TestEighthMoons(unittest.TestCase):
    def moons(self, bodies, **over):
        return raxxla_story.eighth_moons({"Test": system_record("Test", bodies=bodies, **over)})

    def test_only_moons_of_gas_giants(self):
        got = self.moons({
            5: body("Test 5", "Sudarsky class III gas giant"), 6: body("Test 6", "Rocky body"), 7: body("Test 7", "Water giant"),
            10: body("Test 5 h", parents=[{"Planet": 5}, {"Star": 0}], mapped=True),
            11: body("Test 5 g", parents=[{"Planet": 5}]),
            12: body("Test 6 h", parents=[{"Planet": 6}]),
            13: body("Test 7 h", parents=[{"Null": 40}, {"Planet": 7}]),
            14: body("Test 5 h a", parents=[{"Planet": 10}, {"Planet": 5}]),
            15: body("Test 9 h"),
        })
        self.assertEqual([(m["name"], m["mapped"]) for m in got], [("Test 5 h", True), ("Test 7 h", False)])

    def test_a_system_with_no_position_is_left_out(self):
        self.assertEqual(self.moons({5: body("T 5", "gas giant"), 6: body("T 5 h", parents=[{"Planet": 5}])}, star_pos=None), [])


class TestRoute(unittest.TestCase):
    def test_the_route_answers_from_the_journals(self):
        with isolated_app({"systems": {"Lave": system_record("Lave")}}) as (client, _tmp):
            out = client.get("/api/raxxla-story").get_json()
        self.assertEqual(len(out["old_worlds"]), 29)
        self.assertEqual([p["name"] for p in out["codex"]], ["Tau Ceti", "Shinrarta Dezhra"])
        self.assertEqual(out["moons"], [])
        self.assertEqual([p["name"] for p in out["toast"]], ["27 Gamma Cassiopeiae", "Sol", "Stuemeae JM-W c1-5825"])
        self.assertEqual([p["name"] for p in out["clues"]], ["Alpheratz", "Artemis", "Delphi", "Pareco"])
        self.assertTrue(all(p["why"] and not p["been"] for p in out["toast"] + out["clues"]))


if __name__ == "__main__":
    unittest.main()
