"""colonisation_finder.py — ranking scanned systems and the live claim check."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_data
import colonisation_finder as cf
from tests.support import fake_network, fixture_model, isolated_app, no_network, system_record

ECON = colonisation_data.load()["body_economies"]


def planet(bid, cls, landable=False, parent=None, **over):
    b = {"id": bid, "name": f"Test {bid}", "planet_class": cls, "landable": landable,
         "atmosphere": "None", "parents": [{"Planet": parent}] if parent is not None else [{"Star": 0}],
         "biological_count": 0, "geological_count": 0, "distance_ls": 500}
    b.update(over)
    return b


def system(name, bodies, **over):
    fields = {"bodies": {b["id"]: b for b in bodies}, "population": 0,
              "fully_fss": True, "body_count": len(bodies), **over}
    return system_record(name, **fields)


class TestScore(unittest.TestCase):

    def test_elw_with_landable_moon_beats_plain_rocks(self):
        good = system("Good", [planet(1, "Earthlike body"),
                               planet(2, "Rocky body", landable=True, parent=1)])
        plain = system("Plain", [planet(1, "Icy body"), planet(2, "Rocky body", landable=True)])
        sg, sp = cf.score_system(good, ECON), cf.score_system(plain, ECON)
        self.assertGreater(sg["score"], sp["score"])
        self.assertIn("Agriculture", sg["economies"])
        self.assertTrue(sg["highlights"])

    def test_airless_string_none_is_not_an_atmosphere(self):
        rec = system("A", [planet(1, "Rocky body", landable=True, atmosphere="None")])
        labels = [b["label"] for b in cf.score_system(rec, ECON)["breakdown"]]
        self.assertFalse(any("atmosphere" in l for l in labels))

    def test_partial_scan_is_discounted_and_flagged(self):
        full = system("F", [planet(1, "Water world")])
        part = system("P", [planet(1, "Water world")], fully_fss=False)
        self.assertLess(cf.score_system(part)["score"], cf.score_system(full)["score"])
        self.assertIn("partial scan", cf.score_system(part)["flags"])

    def test_white_dwarf_and_neutron_detected(self):
        self.assertTrue(cf.is_exotic_star("DA"))
        self.assertTrue(cf.is_exotic_star("N"))
        self.assertFalse(cf.is_exotic_star("M"))


class TestRank(unittest.TestCase):

    def test_populated_and_cache_only_excluded_and_range_found(self):
        systems = {
            "Cand": system("Cand", [planet(1, "Water world")], star_pos=[0, 0, 0]),
            "Town": system("Town", [], star_pos=[10, 0, 0], population=5000),
            "Cached": system("Cached", [planet(1, "Water world")], cache_only=True),
            "Far": system("Far", [planet(1, "Rocky body")], star_pos=[100, 0, 0]),
        }
        rows = cf.rank(systems, origin=[0, 0, 0], body_economies=ECON)
        self.assertEqual([r["system"] for r in rows], ["Cand", "Far"])
        self.assertEqual(rows[0]["near_populated"], {"system": "Town", "dist": 10.0})
        self.assertIsNone(rows[1]["near_populated"])

    def test_populated_index_respects_range(self):
        idx = cf.PopulatedIndex({"T": {"name": "T", "population": 1, "star_pos": [15.5, 0, 0]}})
        self.assertIsNone(idx.nearest([0, 0, 0]))
        self.assertEqual(idx.nearest([1, 0, 0])["system"], "T")


class TestClassify(unittest.TestCase):

    def sphere(self, *rows):
        return [{"name": n, "distance": d, "information": {"population": p} if p else {}}
                for n, d, p in rows]

    def test_claimable(self):
        r = cf.classify_check("X", [0, 0, 0], self.sphere(("X", 0, 0), ("Town", 9.5, 1000)),
                              {"population": 0, "stations": [], "bodies": []})
        self.assertEqual(r["status"], "claimable")
        self.assertEqual(r["nearest_populated"]["system"], "Town")

    def test_carrier_only_is_still_claimable_construction_is_not(self):
        sph = self.sphere(("Town", 5, 100))
        carriers = {"population": 0, "stations": [{"name": "K6K", "type": "Drake-Class Carrier"}]}
        self.assertEqual(cf.classify_check("X", None, sph, carriers)["status"], "claimable")
        built = {"population": 0, "stations": [], "bodies": [
            {"stations": [{"name": "Planetary Construction Site: Y", "type": "Settlement"}]}]}
        self.assertEqual(cf.classify_check("X", None, sph, built)["status"], "claimed")

    def test_populated_and_out_of_range(self):
        self.assertEqual(cf.classify_check("X", None, [], {"population": 7})["status"], "populated")
        self.assertEqual(cf.classify_check("X", None, [], None)["status"], "out-of-range")
        self.assertEqual(cf.classify_check("X", None, None, None)["status"], "unknown")


class TestRoutes(unittest.TestCase):

    def model(self):
        return fixture_model({"Cand": system("Cand", [planet(1, "Water world")],
                                             star_pos=[1.0, 2.0, 3.0], system_address=123)})

    def test_candidates_route(self):
        with isolated_app(self.model()) as (client, _tmp):
            with no_network():
                d = client.get("/api/colonisation/candidates").get_json()
        self.assertEqual([c["system"] for c in d["candidates"]], ["Cand"])
        self.assertEqual(d["checks"], {})

    def test_check_is_cache_only_without_intent(self):
        with isolated_app(self.model()) as (client, _tmp):
            with no_network() as attempts:
                d = client.get("/api/colonisation/check?system=Cand").get_json()
        self.assertEqual(attempts, [])
        self.assertEqual(d["status"], "unchecked")

    def test_check_fetches_and_is_remembered(self):
        with isolated_app(self.model()) as (client, _tmp):
            with fake_network(b"[]") as attempts:
                d = client.get("/api/colonisation/check?system=Cand&fetch=1").get_json()
            self.assertEqual(len(attempts), 2)  # one EDSM sphere, one Spansh dump
            self.assertEqual(d["status"], "out-of-range")
            with no_network():
                checks = client.get("/api/colonisation/candidates").get_json()["checks"]
        self.assertEqual(checks["Cand"]["status"], "out-of-range")


if __name__ == "__main__":
    unittest.main()
