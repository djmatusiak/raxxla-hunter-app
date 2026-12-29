"""colonisation_scoring.py — projects, claims and totals from colonisation_log."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_data
import colonisation_scoring as cs


def depot(ts, provided, progress, station="Site A", mid=1, kind="surface", complete=False,
          required=1000, system="HIP 17468"):
    return {"kind": "depot", "timestamp": ts, "market_id": mid, "system": system,
            "station": station, "site_kind": kind, "progress": progress,
            "complete": complete, "failed": False,
            "resources": [{"key": "steel", "name": "Steel", "required": required,
                           "provided": provided, "payment": 100}]}


def contrib(ts, amount, station="Site A", mid=1, kind="surface"):
    return {"kind": "contribution", "timestamp": ts, "market_id": mid, "system": "HIP 17468",
            "station": station, "site_kind": kind,
            "items": [{"key": "steel", "name": "Steel", "amount": amount}]}


class TestProjects(unittest.TestCase):

    def test_renamed_depot_is_one_project_with_alias(self):
        log = [depot("2026-09-28T16:00:00Z", 100, 0.1, station="Oluwusi Venture"),
               depot("2026-10-05T12:00:00Z", 450, 0.45, station="Nightingale Prospect")]
        [p] = cs.projects(log)
        self.assertEqual(p["name"], "Nightingale Prospect")
        self.assertEqual(p["aliases"], ["Oluwusi Venture"])

    def test_remaining_subtracts_deliveries_after_last_snapshot(self):
        log = [depot("2026-09-15T00:00:00Z", 400, 0.4),
               contrib("2026-09-15T00:01:00Z", 100),   # after the snapshot
               ]
        [p] = cs.projects(log)
        self.assertEqual(p["remaining"], 500)
        self.assertEqual(p["mine"], 100)
        self.assertAlmostEqual(p["progress"], 0.5)
        self.assertEqual(p["earned"], 100 * 100)

    def test_delivery_before_snapshot_not_double_counted(self):
        log = [contrib("2026-09-15T00:00:00Z", 100),
               depot("2026-09-15T00:00:01Z", 500, 0.5)]
        [p] = cs.projects(log)
        self.assertEqual(p["remaining"], 500)
        self.assertAlmostEqual(p["share"], 100 / 500)
        self.assertEqual(p["others"], 400)       # squad etc.: depot total less yours

    def test_complete_project_has_nothing_remaining(self):
        log = [depot("2026-09-15T00:00:00Z", 1000, 1.0, complete=True)]
        [p] = cs.projects(log)
        self.assertEqual(p["status"], "complete")
        self.assertEqual(p["remaining"], 0)

    def test_active_sorts_before_complete(self):
        log = [depot("2026-09-15T00:00:00Z", 100, 0.1, mid=1),
               depot("2026-09-16T00:00:00Z", 1000, 1.0, mid=2, complete=True)]
        self.assertEqual([p["market_id"] for p in cs.projects(log)], [1, 2])

    def test_guess_from_tonnage(self):
        log = [depot("2026-09-15T00:00:00Z", 0, 0.0, kind="primary", required=242742)]
        [p] = cs.projects(log)
        self.assertEqual(p["guess"]["tonclass"], "t3orb")
        self.assertTrue(p["guess"]["exact"])


class TestClaims(unittest.TestCase):

    def test_deadline_and_days_left(self):
        log = [{"kind": "claim", "timestamp": "2026-10-01T00:00:00Z", "system": "X", "system_address": 1}]
        now = datetime(2026, 10, 15, tzinfo=timezone.utc)
        [c] = cs.claims(log, now)
        self.assertEqual(c["status"], "active")
        self.assertAlmostEqual(c["days_left"], 14.0)

    def test_release_closes_claim(self):
        log = [{"kind": "claim", "timestamp": "2026-10-01T00:00:00Z", "system": "X"},
               {"kind": "release", "timestamp": "2026-10-02T00:00:00Z", "system": "X"}]
        [c] = cs.claims(log)
        self.assertEqual(c["status"], "released")

    def test_completed_primary_establishes_claim(self):
        log = [{"kind": "claim", "timestamp": "2026-10-01T00:00:00Z", "system": "HIP 17468"},
               depot("2026-10-05T00:00:00Z", 1000, 1.0, kind="primary", complete=True)]
        s = cs.summary(log, datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(s["claims"][0]["status"], "established")


class TestBecame(unittest.TestCase):

    def dock(self, ts, name, stype, mid, system="HIP 17468"):
        return {"kind": "dock", "timestamp": ts, "market_id": mid, "station": name,
                "station_type": stype, "system": system}

    def test_colonisation_ship_completed_by_new_port(self):
        # HIP 17468: the ship's last depot read 99.6%; a new market appeared.
        log = [depot("2026-09-15T00:00:00Z", 900, 0.9, station="Boscovich Territory",
                     mid=3955432706, kind="primary", required=242742),
               self.dock("2026-09-16T02:01:02Z", "Neilson Point", "SurfaceStation", 4390234371),
               self.dock("2026-09-18T23:29:29Z", "Tamara Elizabeth", "Ocellus", 4390234371)]
        [p] = cs.projects(log)
        self.assertEqual(p["status"], "complete")
        self.assertEqual(p["became"]["name"], "Tamara Elizabeth")
        # The station's name leads; the construction-site name is the alias.
        self.assertEqual(p["name"], "Tamara Elizabeth")
        self.assertEqual(p["aliases"], ["Boscovich Territory"])
        self.assertEqual(p["guess"]["facilities"], ["ocellus"])

    def test_planetary_site_becomes_port_at_same_market(self):
        log = [depot("2026-10-13T05:41:22Z", 999, 0.99, station="Nightingale Prospect", mid=7,
                     required=216030),
               self.dock("2026-10-13T05:53:20Z", "Nightingale Prospect", "CraterPort", 7)]
        [p] = cs.projects(log)
        self.assertEqual(p["status"], "complete")
        self.assertEqual(p["became"]["station_type"], "CraterPort")

    def test_port_that_existed_before_the_ship_is_not_its_successor(self):
        log = [self.dock("2026-09-01T00:00:00Z", "Old Port", "Coriolis", 99),
               depot("2026-09-15T00:00:00Z", 100, 0.1, mid=5, kind="primary", required=242742),
               self.dock("2026-09-20T00:00:00Z", "Old Port", "Coriolis", 99)]
        [p] = cs.projects(log)
        self.assertEqual(p["status"], "active")
        self.assertIsNone(p["became"])


class TestCatalogue(unittest.TestCase):

    def test_ids_unique_and_prereqs_resolve(self):
        ids = [f["id"] for f in colonisation_data.facilities()]
        self.assertEqual(len(ids), len(set(ids)))
        for f in colonisation_data.facilities():
            if f["prereq"]:
                self.assertIn(f["prereq"], ids, f["id"])

    def test_verified_tonnages(self):
        self.assertEqual(colonisation_data.guess_class(216030, "surface")["tonclass"], "lpp")
        self.assertEqual(colonisation_data.guess_class(6721, "orbital")["tonclass"], "inst1")
        self.assertEqual(colonisation_data.guess_class(8538, "surface")["facilities"], ["set_tourism_large"])
        self.assertEqual(colonisation_data.guess_class(209122, "orbital")["facilities"], ["orbis", "ocellus"])
        self.assertIsNone(colonisation_data.guess_class(123, "surface"))


if __name__ == "__main__":
    unittest.main()
