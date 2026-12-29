"""Architect pay: readings, tick attribution, and exact learning of facility points."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import colonisation_architect as ca


def fac(key, at, label=None):
    return {"key": key, "label": label or key, "name": key, "completed_at": at}


def system(readings, facilities):
    return {"readings": [{"date": d, "score": s} for d, s in readings], "facilities": facilities}


class Ticks(unittest.TestCase):
    def test_build_before_the_tick_counts_after_does_not(self):
        f = [fac("a", "2026-11-18T23:47:00Z"), fac("b", "2026-11-19T08:00:00Z"), fac("c", None)]
        counted, _ = ca.counted_at(f, "2026-11-19")
        self.assertEqual([x["key"] for x in counted], ["a", "c"],
                         "no completion time = assumed long built")

    def test_builds_near_the_tick_are_flagged(self):
        f = [fac("a", "2026-11-19T05:00:00Z"), fac("b", "2026-11-18T12:00:00Z")]
        _, near = ca.counted_at(f, "2026-11-19")
        self.assertEqual([x["key"] for x in near], ["a"])

    def test_next_tick_is_the_coming_thursday(self):
        mon = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
        self.assertEqual(ca._next_tick(mon).strftime("%Y-%m-%d %H"), "2026-11-26 07")
        thu_late = datetime(2026, 11, 26, 9, tzinfo=timezone.utc)
        self.assertEqual(ca._next_tick(thu_late).strftime("%Y-%m-%d"), "2026-12-03")


class Learning(unittest.TestCase):
    def test_one_new_type_per_week_pins_each(self):
        facs = [fac("port (primary)", "2026-10-01T00:00:00Z"),
                fac("set_s", "2026-10-07T00:00:00Z"),
                fac("inst", "2026-10-14T00:00:00Z")]
        out = ca.learn({"X": system([("2026-10-02", 10), ("2026-10-08", 13), ("2026-10-15", 14)], facs)})
        pts = {k: v["points"] for k, v in out["types"].items()}
        self.assertEqual(pts, {"port (primary)": 10, "set_s": 3, "inst": 1})
        self.assertEqual(out["conflicts"], [])

    def test_a_mixed_week_stays_a_combo_not_a_guess(self):
        facs = [fac("port (primary)", "2026-10-01T00:00:00Z"),
                fac("set_m", "2026-10-07T00:00:00Z"), fac("set_s", "2026-10-07T01:00:00Z")]
        out = ca.learn({"X": system([("2026-10-02", 10), ("2026-10-08", 17)], facs)})
        self.assertEqual(out["types"]["port (primary)"]["points"], 10)
        self.assertIsNone(out["types"]["set_m"]["points"])
        self.assertIsNone(out["types"]["set_s"]["points"])
        self.assertEqual([(sorted(c["keys"]), c["points"]) for c in out["combos"]],
                         [(["set_m", "set_s"], 7)])

    def test_two_systems_solve_together(self):
        a = system([("2026-10-08", 17)], [fac("set_m", "2026-10-01T00:00:00Z"), fac("set_s", "2026-10-01T00:00:00Z"),
                                          fac("hub", "2026-10-01T00:00:00Z")])
        b = system([("2026-10-08", 9)], [fac("set_m", "2026-10-01T00:00:00Z"), fac("hub", "2026-10-01T00:00:00Z")])
        c = system([("2026-10-08", 5)], [fac("hub", "2026-10-01T00:00:00Z")])
        out = ca.learn({"A": a, "B": b, "C": c})
        self.assertEqual({k: v["points"] for k, v in out["types"].items()}, {"hub": 5, "set_m": 4, "set_s": 8})

    def test_counts_of_the_same_type_and_fractional_scores(self):
        facs = [fac("set_l", "2026-10-01T00:00:00Z"), fac("set_l", "2026-10-01T00:00:00Z")]
        out = ca.learn({"X": system([("2026-10-08", 7.5)], facs)})
        self.assertEqual(out["types"]["set_l"]["points"], 3.75)

    def test_contradicting_readings_are_reported(self):
        facs = [fac("a", "2026-10-01T00:00:00Z")]
        out = ca.learn({"X": system([("2026-10-08", 5), ("2026-10-15", 6)], facs)})
        self.assertEqual(len(out["conflicts"]), 1)

    def test_primary_is_its_own_type(self):
        rows = [{"facility": "ocellus", "facility_name": "Ocellus", "primary": True, "state": "built"},
                {"facility": "ocellus", "facility_name": "Ocellus", "primary": False, "state": "built"}]
        self.assertEqual({f["key"] for f in ca.built_facilities(rows)}, {"ocellus (primary)", "ocellus"})


class Store(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="rh-arch-"))
        p = mock.patch.object(ca, "STORE", tmp / "userdata" / "colonisation_architect.json")
        p.start()
        self.addCleanup(p.stop)

    def test_add_replace_delete(self):
        ca.add_reading("Sys", "2026-11-19", "99.00", "0", "991,817")
        ca.add_reading("Sys", "2026-11-19", 100, 0, 1000000)          # same date replaces
        ca.add_reading("Sys", "2026-11-12", 80)
        rs = ca.readings("Sys")
        self.assertEqual([(r["date"], r["score"], r["payout"]) for r in rs],
                         [("2026-11-12", 80.0, None), ("2026-11-19", 100.0, 1000000)])
        self.assertTrue(ca.delete_reading("Sys", "2026-11-12"))
        self.assertFalse(ca.delete_reading("Sys", "2026-11-12"))
        self.assertEqual(len(ca.readings("Sys")), 1)

    def test_bad_input_is_refused(self):
        for args in [("", "2026-11-19", 1), ("S", "19 Nov 3312", 1), ("S", "2026-02-30", 1),
                     ("S", "2026-11-19", "lots"), ("S", "2026-11-19", -1), ("S", "2026-11-19", 1, 150)]:
            with self.assertRaises(ValueError, msg=str(args)):
                ca.add_reading(*args)


class Summary(unittest.TestCase):
    def test_pending_next_and_plan_estimates(self):
        rows = [
            {"facility": "port", "facility_name": "Port", "primary": True, "state": "built",
             "journal": {"completed_at": "2026-10-01T00:00:00Z"}},
            {"facility": "set_s", "facility_name": "Small", "primary": False, "state": "built",
             "journal": {"completed_at": "2026-10-07T00:00:00Z", "name": "Site A"}},
            {"facility": "set_s", "facility_name": "Small", "primary": False, "state": "built",
             "journal": {"completed_at": "2026-10-09T00:00:00Z", "name": "Site B"}},   # after the last tick
            {"facility": "hub", "facility_name": "Hub", "primary": False, "state": "planned", "journal": None},
        ]
        readings = [{"date": "2026-10-02", "score": 10, "payout": 100180},
                    {"date": "2026-10-08", "score": 13, "payout": 130239}]
        facs = ca.built_facilities(rows)
        learned = ca.learn({"X": {"readings": readings, "facilities": facs}})
        s = ca.summary("X", readings, rows, learned, ca.pay_rate(readings),
                       now=datetime(2026, 10, 10, tzinfo=timezone.utc))
        self.assertEqual(s["weekly_cr"], 130239, "the real payout, not score x rate")
        self.assertEqual([p["name"] for p in s["pending"]], ["Site B"])
        self.assertEqual(s["next"]["score"], 16)                 # 13 + a priced Small (3)
        self.assertEqual(s["next"]["unknown"], [])
        self.assertEqual(s["plan"]["score"], 16)                 # the Hub isn't priced
        self.assertEqual(s["plan"]["unknown"], ["Hub"])
        self.assertEqual(s["paid_to_date"], 230419)
        self.assertAlmostEqual(s["rate"]["cr_per_point"], 230419 / 23, places=2)


class Routes(unittest.TestCase):
    def test_log_a_payment_through_the_api(self):
        from tests.support import isolated_app
        import colonisation_plans
        with isolated_app() as (client, _tmp):
            colonisation_plans.put("Sol", {"system": "Sol", "sites": []})
            r = client.post("/api/colonisation/architect/Sol/reading",
                            json={"date": "2026-11-19", "score": 99, "happiness": 0, "payout": "991,817"})
            self.assertEqual(r.status_code, 200, r.get_json())
            body = r.get_json()
            self.assertEqual(body["weekly_cr"], 991817)
            self.assertTrue(body["has_plan"])
            bad = client.post("/api/colonisation/architect/Sol/reading", json={"date": "nope", "score": 1})
            self.assertEqual(bad.status_code, 400)
            self.assertEqual(client.delete("/api/colonisation/architect/Sol/reading/2026-11-19").status_code, 200)
            self.assertEqual(client.delete("/api/colonisation/architect/Sol/reading/2026-11-19").status_code, 404)


if __name__ == "__main__":
    unittest.main()
