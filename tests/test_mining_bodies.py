"""mining_bodies.py and /api/mining/bodies — candidate, surveyed or proven."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mining_bodies
from tests.support import fixture_model, isolated_app, no_network, system_record


def body(name, locations=10, planet_class="Rocky body", volcanism="", **over):
    return {"name": name, "mining_location_count": locations, "planet_class": planet_class,
            "volcanism": volcanism, "gravity": 0.981, "distance_ls": 100.0, **over}


def session(name, tons, system="S", **over):
    return {"system": system, "body": name, "surface": True, "tons": tons,
            "duration_minutes": 30, "sold_value": tons * 1000, "fuel_value": None,
            "total_value": tons * 1000, "lost_tons": 0, "tons_by_commodity": {"Monazite": tons},
            "started_at": "2026-12-01T00:00:00Z", **over}


def deployed(name, system="S", ts="2026-12-01T00:00:00Z"):
    return {"kind": "srv_deployed", "system": system, "surface_body": name, "timestamp": ts}


def by_name(out):
    return {r["body"]: r for r in out["bodies"]}


class TestBuild(unittest.TestCase):

    def test_status_follows_what_the_journal_shows(self):
        systems = {"S": system_record("S", bodies={
            1: body("S 1"), 2: body("S 2"), 3: body("S 3"), 4: body("S 4", locations=0)})}
        rows = by_name(mining_bodies.build(
            systems, [session("S 3", 5)], [deployed("S 2"), deployed("S 3")]))
        self.assertEqual({k: v["status"] for k, v in rows.items()},
                         {"S 1": "candidate", "S 2": "surveyed", "S 3": "proven"})
        self.assertNotIn("result", rows["S 2"])

    def test_results_add_up_over_sessions(self):
        systems = {"S": system_record("S", bodies={1: body("S 1")})}
        out = mining_bodies.build(systems, [
            session("S 1", 5), session("S 1", 7, started_at="2026-12-09T00:00:00Z",
                                       tons_by_commodity={"Alexandrite": 7})], [])
        r = by_name(out)["S 1"]
        self.assertEqual((r["result"]["tons"], r["result"]["sessions"]), (12, 2))
        self.assertEqual(r["result"]["tons_by_commodity"], {"Monazite": 5, "Alexandrite": 7})
        self.assertEqual(r["last_visit"], "2026-12-09T00:00:00Z")
        self.assertEqual(out["summary"]["total_value"], 12000)

    def test_ring_sessions_and_empty_surface_sessions_prove_nothing(self):
        systems = {"S": system_record("S", bodies={1: body("S 1")})}
        rows = by_name(mining_bodies.build(systems, [
            session("S 1", 0), session("S 1", 50, surface=False)], []))
        self.assertEqual(rows["S 1"]["status"], "candidate")

    def test_mined_but_never_scanned_body_is_kept(self):
        rows = by_name(mining_bodies.build({}, [session("X 1", 5, system="X")], []))
        self.assertEqual(rows["X 1"]["status"], "proven")
        self.assertIsNone(rows["X 1"]["planet_class"])

    def test_lead_ranks_metallic_magma_and_hides_nothing(self):
        self.assertEqual(mining_bodies.lead("Rocky body", "minor metallic magma volcanism"), 2)
        self.assertEqual(mining_bodies.lead("High metal content body", "metallic magma volcanism"), 1)
        self.assertEqual(mining_bodies.lead("Rocky body", "major rocky magma volcanism"), 0)
        self.assertEqual(mining_bodies.lead(None, None), 0)
        systems = {"S": system_record("S", bodies={
            1: body("S 1", volcanism="metallic magma volcanism"),
            2: body("S 2", planet_class="Icy body")})}
        out = mining_bodies.build(systems, [], [])
        self.assertEqual(len(out["bodies"]), 2)
        self.assertEqual(out["summary"]["metallic_rocky_untried"], 1)

    def test_unknown_distance_is_none_not_zero(self):
        systems = {"S": system_record("S", star_pos=None, bodies={1: body("S 1")}),
                   "T": system_record("T", star_pos=[3.0, 4.0, 0.0], bodies={1: body("T 1")})}
        rows = by_name(mining_bodies.build(systems, [], [], [0.0, 0.0, 0.0]))
        self.assertIsNone(rows["S 1"]["distance_ly"])
        self.assertEqual(rows["T 1"]["distance_ly"], 5.0)
        self.assertEqual(rows["T 1"]["gravity_g"], 0.1)


class TestRoute(unittest.TestCase):

    def test_joins_the_log_to_the_bodies_without_the_network(self):
        model = fixture_model({"S": system_record("S", bodies={1: body("S 1"), 2: body("S 2")})})
        model["mining_log"] = [
            {**deployed("S 1"), "ring": None},
            {"timestamp": "2026-12-01T00:05:00Z", "kind": "refined", "commodity": "Monazite",
             "system": "S", "ring": None, "surface_body": "S 1"}]
        with isolated_app(model) as (client, _tmp), no_network():
            out = client.get("/api/mining/bodies").get_json()
        self.assertEqual(by_name(out)["S 1"]["status"], "proven")
        self.assertEqual(by_name(out)["S 1"]["result"]["tons"], 1)
        self.assertEqual(by_name(out)["S 2"]["status"], "candidate")
        self.assertEqual(out["from"], "S")

    def test_empty_model(self):
        with isolated_app(fixture_model()) as (client, _tmp):
            out = client.get("/api/mining/bodies").get_json()
        self.assertEqual(out["bodies"], [])


if __name__ == "__main__":
    unittest.main()
